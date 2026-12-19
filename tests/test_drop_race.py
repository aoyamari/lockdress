"""DROP DATABASE race (ObjectInUse from straggling traffic sessions), clone protection, traffic quiesce, and
heartbeat idempotency on resume."""
import subprocess
import sys

import psycopg
import pytest

from lockdress_py import db as D
from lockdress_py import night as N
from lockdress_py import workload as W
from lockdress_py.ledger import Ledger


class FakeConn:
    """Records SQL; raises the queued exception for statements that start with a given verb."""

    def __init__(self, fail=None):
        self.sql, self.fail = [], dict(fail or {})

    def execute(self, stmt, params=None):
        text = stmt if isinstance(stmt, str) else stmt.as_string(None)
        self.sql.append((text, params))
        for verb, errs in self.fail.items():
            if text.startswith(verb) and errs:
                raise errs.pop(0)


def in_use():
    return psycopg.errors.ObjectInUse('database "ldnight_load_idle" is being accessed by other users')


def test_drop_retries_object_in_use_then_succeeds():
    c, slept = FakeConn({"DROP DATABASE": [in_use(), in_use()]}), []
    assert D.drop_on(c, "ldnight_load_idle", sleep=slept.append) == 3
    assert slept == [D.RETRY_PAUSE_S, D.RETRY_PAUSE_S] and 0.5 <= D.RETRY_PAUSE_S <= 1
    verbs = [t.split(" ")[0] + " " + t.split(" ")[1] if not t.startswith("SELECT") else "SELECT" for t, _ in c.sql]
    assert verbs[:3] == ["ALTER DATABASE", "SELECT", "DROP DATABASE"] and len(c.sql) == 9
    assert 'ALLOW_CONNECTIONS false' in c.sql[0][0] and '"ldnight_load_idle"' in c.sql[0][0]
    assert c.sql[1] == (D.TERMINATE_SQL, (D.TERMINATE_WAIT_MS, "ldnight_load_idle"))
    assert "WITH (FORCE)" in c.sql[2][0]


def test_drop_gives_up_after_max_attempts():
    c, slept = FakeConn({"DROP DATABASE": [in_use() for _ in range(10)]}), []
    with pytest.raises(psycopg.errors.ObjectInUse):
        D.drop_on(c, "ldnight_load_oltp", sleep=slept.append)
    assert len(slept) == D.DROP_ATTEMPTS - 1 == 5
    assert sum(t.startswith("DROP DATABASE") for t, _ in c.sql) == D.DROP_ATTEMPTS


def test_drop_of_missing_db_and_other_errors():
    c = FakeConn({"ALTER DATABASE": [psycopg.errors.InvalidCatalogName("no such db")]})
    assert D.drop_on(c, "ldnight_gone", sleep=pytest.fail) == 1 and len(c.sql) == 1  # nothing to terminate or drop
    c2 = FakeConn({"DROP DATABASE": [psycopg.errors.InsufficientPrivilege("no")]})
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # only ObjectInUse is retried
        D.drop_on(c2, "ldnight_x", sleep=pytest.fail)
    with pytest.raises(ValueError):
        D._retry_in_use(lambda: None, 0, 0, pytest.fail)


def test_clone_create_retries_when_template_busy():
    c, slept = FakeConn({"CREATE DATABASE": [in_use()]}), []
    assert D.create_clone_on(c, "ldnight_load_oltp", "lockdress_tpl_1m", sleep=slept.append) == 2
    assert slept == [D.RETRY_PAUSE_S]
    assert [p for t, p in c.sql if t.startswith("SELECT")] == [(D.TERMINATE_WAIT_MS, "lockdress_tpl_1m")] * 2
    assert 'TEMPLATE "lockdress_tpl_1m" STRATEGY = FILE_COPY' in c.sql[-1][0]


def test_stop_terminate_then_kill():
    stubborn = subprocess.Popen([sys.executable, "-c", "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                                 "print('up', flush=True); time.sleep(60)"], stdout=subprocess.PIPE)
    assert stubborn.stdout.readline().strip() == b"up"  # handler installed before we signal
    W.stop(stubborn, grace_s=0.5)
    assert stubborn.returncode == -9
    polite = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    W.stop(polite)
    assert polite.returncode == -15
    W.stop(polite)  # already gone: no-op
    W.stop(None)


def test_quiesce_stops_everything_and_tolerates_half_started_runs():
    class T:
        def __init__(self, alive):
            self.alive, self.calls = alive, []

        def is_alive(self):
            return self.alive

        def finish(self):
            self.calls.append("finish")

        def join(self, t):
            self.calls.append(("join", t))

    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    s, h = T(True), T(True)
    W.quiesce(p, s, h, 4.0)
    assert p.poll() is not None and s.calls == ["finish"] and h.calls == [("join", 9.0)]
    dead_s, dead_h = T(False), T(False)
    W.quiesce(None, dead_s, dead_h, 4.0)
    W.quiesce(None, None, None, 4.0)
    assert dead_s.calls == dead_h.calls == []


def test_heartbeat_is_idempotent_on_resume(tmp_path):
    led, calls = Ledger(tmp_path / "ledger.jsonl"), []

    def beat(repo, branch, name, run_dir, label):
        calls.append(label)
        return {"branch": branch, "label": label, "pushed": True, "commit": f"c{len(calls)}"}

    args = (tmp_path, "night/x", "2026-12-20", tmp_path)
    first = N.do_heartbeat(led, *args, "i1", beat=beat)
    assert first["ran"] and first["pushed"] and first["key"] == "night|heartbeat|i1"
    # supervisor resume: Omega re-invokes heartbeat__i1 .. i4; finished ones must not commit + push again
    for _ in range(3):
        again = N.do_heartbeat(led, *args, "i1", beat=beat)
        assert again["ran"] is False and again["commit"] == "c1"
    led.append({"key": N.heartbeat_key("i2"), "status": "started"})  # killed mid push: redone once
    assert N.do_heartbeat(led, *args, "i2", beat=beat)["ran"]
    assert N.do_heartbeat(led, *args, "i2", beat=beat)["ran"] is False
    assert calls == ["i1", "i2"]
    down = N.do_heartbeat(led, *args, "i3", beat=lambda *a: {"pushed": False, "error": "net"})
    assert down["ran"] and N.do_heartbeat(led, *args, "i3", beat=beat)["ran"] is False  # backlog goes with the next beat
