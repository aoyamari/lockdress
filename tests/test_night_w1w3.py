"""Pre-night hardening: heartbeat branch, verify-run, Tirion in the loop, deadline guard, morning report sections."""
import json
import subprocess
from pathlib import Path

import pytest

from lockdress_py import heartbeat as H
from lockdress_py import morning as M
from lockdress_py import night as N
from lockdress_py import verify_run as V
from lockdress_py.ledger import Ledger


def _git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    r = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    (r / "README").write_text("x\n")
    _git(r, "add", "README")
    _git(r, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    _git(r, "remote", "add", "origin", str(remote))
    run = r / "runs" / "2026-12-20-t"
    run.mkdir(parents=True)
    (run / "ledger.jsonl").write_text('{"key":"a","status":"done"}\n')
    (run / "events.jsonl").write_text('{"event":"start","ts":1}\n')
    (run / "i1").mkdir()
    (run / "i1" / "heavy.log").write_text("big\n")
    return r, remote, run


def test_heartbeat_pushes_branch_without_touching_main(repo):
    r, remote, run = repo
    head = _git(r, "rev-parse", "HEAD")
    a = H.heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "i1")
    assert a["pushed"] and a["changed"] and a["files"] == ["ledger.jsonl", "events.jsonl"]
    files = _git(remote, "ls-tree", "-r", "--name-only", "night/2026-12-20-t").splitlines()
    assert files == ["runs/2026-12-20-t/events.jsonl", "runs/2026-12-20-t/ledger.jsonl"]  # never i1/
    assert _git(r, "rev-parse", "HEAD") == head and _git(r, "status", "--porcelain", "--untracked-files=no") == ""
    assert _git(r, "symbolic-ref", "--short", "HEAD") == "main"
    same = H.heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "i1-again")
    assert same["changed"] is False and same["commit"] == a["commit"] and same["pushed"]
    (run / "verify.json").write_text("{}\n")
    b = H.heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "final")
    assert b["changed"] and _git(remote, "rev-parse", "night/2026-12-20-t^") == a["commit"]  # fast-forward only
    off = H.heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "x", push=False)
    assert off["pushed"] is False


def test_heartbeat_push_failure_is_data_and_fresh_clone_continues(repo, tmp_path):
    r, remote, run = repo
    first = H.heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "i1")
    _git(r, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    (run / "ledger.jsonl").write_text('{"key":"a","status":"done"}\n{"key":"b","status":"done"}\n')
    down = H.safe_heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "i2")
    assert down["pushed"] is False and down["error"] and down["changed"]
    _git(r, "remote", "set-url", "origin", str(remote))
    up = H.heartbeat(r, "night/2026-12-20-t", "2026-12-20-t", run, "i3")
    assert up["pushed"] and _git(remote, "rev-parse", "night/2026-12-20-t") == down["commit"]
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    run2 = clone / "runs" / "2026-12-20-t"
    run2.mkdir(parents=True)
    (run2 / "ledger.jsonl").write_text("{}\n")
    c = H.heartbeat(clone, "night/2026-12-20-t", "2026-12-20-t", run2, "i4")
    assert c["pushed"] and _git(remote, "rev-parse", "night/2026-12-20-t^") == down["commit"] != first["commit"]


def test_heartbeat_rejects_bad_input(repo, tmp_path):
    r, _, run = repo
    for branch, name in (("main", "2026-12-20-t"), ("night/--x", "n"), ("night/ok", "-n")):
        with pytest.raises(H.HeartbeatError):
            H.heartbeat(r, branch, name, run, "x")
    empty = tmp_path / "empty"
    empty.mkdir()
    res = H.safe_heartbeat(r, "night/e", "e", empty, "x")
    assert res["pushed"] is False and "nothing to commit" in res["error"]


def test_night_cli_heartbeat_never_raises(capsys, tmp_path):
    assert N.main(["heartbeat", "--branch", "main", "--name", "x", "--run-dir", str(tmp_path), "--label", "t",
                   "--ledger", str(tmp_path / "ledger.jsonl")]) is None
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["pushed"] is False and "bad heartbeat branch" in out["error"]


def _ev(event, ts, **kw):
    return {"event": event, "ts": ts, **kw}


def _write_run(d, events, records):
    d.mkdir(parents=True, exist_ok=True)
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events) + '{"torn')
    (d / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))


def test_verify_run_checks(tmp_path):
    root = tmp_path / "root"
    (root / "orchestrator").mkdir(parents=True)
    (root / "lockdress_py").mkdir()
    (root / "orchestrator" / "night.mjs").write_text("const x = 1;\n")
    (root / "lockdress_py" / "night.py").write_text("import time\n")
    good = tmp_path / "runs" / "good"
    _write_run(good, [
        _ev("start", 0, git_head="abc", git_dirty=False, corpus_sha256={"a": "1", "b": "2"}, tirion_rewrite_sha256={"b": "2"}),
        _ev("step", 50_000, key="k1", ms=49_500, injected_crash=True),
        _ev("step", 100_000, key="k2", ms=49_800),
        _ev("heartbeat", 100_500, label="i1", pushed=True), _ev("heartbeat", 100_700, label="final", pushed=False),
        _ev("step", 101_000, key="heartbeat|i1", ms=1_000),
        _ev("end", 101_000, status="succeeded"),
    ], [{"key": "k1", "status": "started"}, {"key": "k1", "status": "done", "result": {}},
        {"key": "night|tirion|c01|1m|i1", "status": "done",
         "result": {"status": "candidate", "diagnose": "different", "verify": {"ok": True}, "input_tokens": 10,
                    "output_tokens": 2, "est_usd": 0.001}},
        {"key": "night|tirion|c02|1m|i2", "status": "done", "result": {"skipped": "deadline"}},
        {"key": "night|entry|c03|1m|tirion|i2", "status": "done", "result": {"skipped": "deadline"}}])
    res = V.verify(good, root)
    assert res["ok"], res["checks"]
    assert res["timing"]["busy_ratio"] >= 0.99 and res["timing"]["max_gap_seconds"] == 0.5
    assert res["unique_steps"] == 3 and res["injected_crash_steps"] == 1 and res["end_status"] == "succeeded"
    assert res["deadline_skips"] == 2 and res["tirion"]["skipped_deadline"] == 1 and res["tirion"]["verified_ok"] == 1
    assert res["heartbeats"] == {"attempts": 2, "pushed": 1, "replayed_labels": [], "failed": 1}
    assert res["provenance"] == {"git_head": "abc", "git_dirty": False, "corpus_files": 2, "tirion_rewrites": 1}

    bad = tmp_path / "runs" / "bad"
    _write_run(bad, [_ev("start", 0), _ev("step", 10_000, key="k", ms=10_000), _ev("step_failed", 200_000, key="x", ms=1_000),
                     _ev("step", 400_000, key="k2", ms=10_000), _ev("supervisor", 400_001, what="restart"),
                     _ev("heartbeat", 400_002, label="i1", pushed=True), _ev("heartbeat", 400_003, label="i1", pushed=True)],
               [{"key": "k", "status": "done", "result": {}}, {"key": "k", "status": "done", "result": {}}])
    (root / "lockdress_py" / "night.py").write_text("import time\ntime.sleep(1)\n")
    r2 = V.verify(bad, root)
    assert not r2["ok"] and r2["checks"]["duplicate_done_keys"]["keys"] == ["k"]
    assert r2["checks"]["sleep_uses"]["where"] == ["lockdress_py/night.py:2"]
    assert r2["checks"]["max_gap_seconds"]["value"] > 120 and r2["checks"]["busy_ratio"]["ok"] is False
    assert r2["failed_steps"] == 1 and r2["supervisor_restarts"] == 1 and r2["heartbeats"]["replayed_labels"] == ["i1"]
    assert V.timing([])["busy_ratio"] == 0.0
    assert V.verify(tmp_path / "runs" / "none", root)["checks"]["max_gap_seconds"]["ok"] is False


def test_verify_run_main_writes_json(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    d = tmp_path / "runs" / "x"
    _write_run(d, [_ev("start", 0), _ev("step", 1000, key="k", ms=1000)], [])
    assert V.main([str(d)], root=tmp_path) == 0
    assert json.loads((d / "verify.json").read_text())["ok"] is True
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {"key": "verify_run", "ran": True, "ok": True, "failed": []}
    _write_run(d, [_ev("start", 0), _ev("step", 1000, key="k", ms=10)], [])
    assert V.main([str(d), "--strict"], root=tmp_path) == 1


def test_deadline_guard(monkeypatch, tmp_path):
    monkeypatch.delenv(N.DEADLINE_ENV, raising=False)
    assert N.deadline_passed() is False
    monkeypatch.setenv(N.DEADLINE_ENV, "100")
    assert N.deadline_passed(now=99) is False and N.deadline_passed(now=100) and N.deadline_passed()
    led = Ledger(tmp_path / "l.jsonl")
    done_k = N.entry_key("c02", "100k", "tirion", 1)
    led.append({"key": done_k, "status": "done", "result": {"ok": True}})
    r = N.do_entry(led, tmp_path, tmp_path, "c02", 1, "100k", ["oltp"], "tirion")
    assert r == {"key": done_k, "ran": False, "ok": True}  # finished before the deadline: result kept
    s = N.do_entry(led, tmp_path, tmp_path, "c01", 2, "100k", ["oltp"], "tirion")
    assert s["skipped"] == "deadline" and s["ran"] is False
    assert N.do_entry(led, tmp_path, tmp_path, "c01", 2, "100k", ["oltp"], "tirion")["skipped"] == "deadline"
    t = N.do_tirion(led, tmp_path, tmp_path, "c01", 3, "100k", ["oltp"], caller=lambda *a: pytest.fail("ran"))
    assert t["skipped"] == "deadline"
    keys = [x["key"] for x in led.records() if x["status"] == "done"]
    assert len(keys) == len(set(keys)) == 3  # no duplicate done
    assert M.deadline_skips(led.records()) == 2


def _corpus(tmp_path):
    c = tmp_path / "corpus" / "c01_index_plain"
    c.mkdir(parents=True)
    (c / "migration.py").write_text("orig\n")
    (c / "tirion_rewrite.py").write_text("accepted\n")
    return tmp_path / "corpus"


def test_do_tirion_outcomes(tmp_path, monkeypatch):
    monkeypatch.delenv(N.DEADLINE_ENV, raising=False)
    corpus, out = _corpus(tmp_path), tmp_path / "run"
    led = Ledger(out / "ledger.jsonl")

    def caller(text, outcome="completed"):
        def f(slug, cand, logdir):
            if text is not None:
                cand.write_text(text)
            return {"rc": 0, "outcome": outcome, "input_tokens": 100, "output_tokens": 20, "est_usd": 0.002}
        return f

    def boom(*a):
        raise subprocess.TimeoutExpired("tirion", 400)

    seen = []

    def vf(cfg, original, work, profiles):
        seen.append((original.name, cfg.prefix, profiles))
        return lambda p: {"ok": p.read_text() == "good\n"}

    def vf_broken(*a):
        raise RuntimeError("pg down")

    r1 = N.do_tirion(led, out, corpus, "c01_index_plain", 1, "100k", ["oltp"], caller=boom)
    assert r1["tirion"] == "tirion_unavailable" and r1["ran"]
    r2 = N.do_tirion(led, out, corpus, "c01_index_plain", 2, "100k", ["oltp"], caller=caller(None, "failed"))
    assert r2["tirion"] == "tirion_unavailable"
    r3 = N.do_tirion(led, out, corpus, "c01_index_plain", 3, "100k", ["oltp"], caller=caller(None))
    assert r3["tirion"] == "no_change"
    r4 = N.do_tirion(led, out, corpus, "c01_index_plain", 4, "100k", ["oltp"], caller=caller("accepted\n"))
    assert r4["diagnose"] == "identical" and r4["verify_ok"] is None
    r5 = N.do_tirion(led, out, corpus, "c01_index_plain", 5, "100k", ["oltp"], caller=caller("good\n"), verifier_factory=vf)
    assert r5["diagnose"] == "different" and r5["verify_ok"] is True
    assert seen == [("migration.py", "ldnight", ["oltp"])]
    r6 = N.do_tirion(led, out, corpus, "c01_index_plain", 6, "100k", ["oltp"], caller=caller("bad\n"), verifier_factory=vf_broken)
    assert r6["verify_ok"] is False
    again = N.do_tirion(led, out, corpus, "c01_index_plain", 6, "100k", ["oltp"], caller=boom)
    assert again["ran"] is False and again["verify_ok"] is False
    assert (corpus / "c01_index_plain" / "tirion_rewrite.py").read_text() == "accepted\n"  # corpus never overwritten
    assert (out / "tirion" / "i5" / "c01_index_plain.py").read_text() == "good\n"
    recs = {r["key"]: r["result"] for r in led.records() if r["status"] == "done"}
    first = recs[N.tirion_key("c01_index_plain", "100k", 1)]
    assert "TimeoutExpired" in first["error"] and first["status"] == "tirion_unavailable"
    five = recs[N.tirion_key("c01_index_plain", "100k", 5)]
    assert five["candidate"] == "tirion/i5/c01_index_plain.py" and five["input_tokens"] == 100 and len(five["candidate_sha256"]) == 64
    assert "pg down" in recs[N.tirion_key("c01_index_plain", "100k", 6)]["verify"]["error"]
    md = M.render(led.records())
    assert "## Tirion in the loop" in md and "| 5 | c01_index_plain | candidate (completed) | 100 / 20 | 0.0020 | different | ok |" in md
    assert "Tirion unavailable in iteration 1" in md and "fresh Tirion rewrite rejected by Verifier" in md
    assert "total est. cost $0.0100 over 6 Tirion run(s)" in md
    assert M.tirion_lines([]) == ["- no Tirion step in this ledger"]


def test_parse_tirion_log_and_call(tmp_path, monkeypatch):
    log = tmp_path / "x.jsonl"
    log.write_text("\n".join([
        json.dumps({"type": "stream_header", "data": {"model": "m1"}}), "not json",
        json.dumps({"type": "tool_call_completed", "data": {}}),
        json.dumps({"type": "session_usage", "data": {"cost": {"input_tokens": 5, "output_tokens": 6, "estimated_usd_micros": 1500}}}),
        json.dumps({"type": "run_outcome", "data": {"outcome": {"status": "completed"}}})]))
    p = N.parse_tirion_log(log)
    assert p == {"outcome": "completed", "input_tokens": 5, "output_tokens": 6, "est_usd": 0.0015, "model": "m1", "tool_calls": 1}
    assert N.parse_tirion_log(tmp_path / "missing")["outcome"] is None
    fake = tmp_path / "fake-tirion.sh"
    fake.write_text('#!/bin/sh\nprintf \'{"type":"run_outcome","data":{"outcome":{"status":"completed"}}}\\n\' > "$LOCKDRESS_TIRION_LOGDIR/$1.jsonl"\n'
                    'echo changed > "$LOCKDRESS_TIRION_OUT"\necho run_outcome=completed\n')
    fake.chmod(0o755)
    monkeypatch.setattr(N, "TIRION_SCRIPT", fake)
    cand = tmp_path / "cand" / "c01.py"
    cand.parent.mkdir()
    r = N.call_tirion("c01", cand, tmp_path / "logs")
    assert r["rc"] == 0 and r["outcome"] == "completed" and cand.read_text() == "changed\n"
    assert "run_outcome=completed" in (tmp_path / "logs" / "c01.runner.txt").read_text()


def test_repo_has_no_sleep_in_night_path():
    root = Path(__file__).resolve().parent.parent
    assert V.sleep_uses(root) == []
