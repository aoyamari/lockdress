import json

import pytest

from lockdress_py import guard
from lockdress_py.ledger import Ledger, audit, key


def test_guard_raises_and_cleans_below_floor(tmp_path):
    called = []
    with pytest.raises(guard.DiskLow):
        guard.check(tmp_path, floor=10**18, on_low=lambda: called.append(1))
    assert called == [1]
    assert guard.check(tmp_path, floor=0) > 0
    assert guard.is_clone("ld_load") and guard.is_clone("ldplug_x") and not guard.is_clone("lockdress_tpl_1m")


def test_ledger_skips_done_and_audits(tmp_path):
    led = Ledger(tmp_path / "l.jsonl")
    calls = []
    k = key("c01", "100k", "oltp", "load")
    assert led.run(k, lambda: calls.append(1) or {"x": 1}) == ({"x": 1}, True)
    assert led.run(k, lambda: calls.append(1) or {"x": 2}) == ({"x": 1}, False)
    assert calls == [1]
    led.append({"key": "k2", "status": "started"})  # interrupted, then rerun to completion
    with open(led.path, "a") as f:
        f.write('{"torn": ')  # kill -9 mid write
    led.append({"key": "k2", "status": "started"})
    led.append({"key": "k2", "status": "done", "result": None})
    a = audit(led.records())
    assert a["repeated_completed_steps"] == [] and a["skipped_reinvocations"] == 1
    assert a["interrupted_then_rerun"] == ["k2"] and a["keys_done"] == 2


def test_audit_flags_repeats():
    recs = [{"key": "a", "status": "started"}, {"key": "a", "status": "done"}, {"key": "a", "status": "started"},
            {"key": "a", "status": "done"}]
    assert audit(recs)["repeated_completed_steps"] == ["a"]
    assert json.dumps(audit([]))


def test_safe_path_and_ident(tmp_path, monkeypatch):
    from lockdress_py.paths import safe_ident, safe_path
    assert safe_path(tmp_path) == tmp_path.resolve()
    with pytest.raises(ValueError):
        safe_path("/etc/passwd")
    monkeypatch.setenv("LOCKDRESS_WORKDIR", "/etc")
    assert str(safe_path("/etc/hostname")) == "/etc/hostname"
    assert safe_ident("ld_load_oltp") == "ld_load_oltp"
    for bad in ("X", "a-b", "a;drop", "", "1abc"):
        with pytest.raises(ValueError):
            safe_ident(bad)


def test_checked_cmd():
    from lockdress_py import cli
    assert cli._checked_cmd(["sh", "-c"])[0].endswith("/sh")
    with pytest.raises(ValueError):
        cli._checked_cmd(["no-such-binary-xyz"])


def test_pg_password_sources(tmp_path, monkeypatch):
    from lockdress_py import db as D
    monkeypatch.delenv("PGPASSWORD", raising=False)
    monkeypatch.setattr(D, "PG_ENV", tmp_path / "missing.env")
    with pytest.raises(D.NoPassword):
        D.pg_password()
    f = tmp_path / "pg.env"
    f.write_text("# local\nPGPASSWORD=from-file\n")
    monkeypatch.setattr(D, "PG_ENV", f)
    assert D.pg_password() == "from-file"
    monkeypatch.setenv("PGPASSWORD", "from-env")
    assert D.pg_password() == "from-env"
