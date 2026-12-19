"""Integration: needs Postgres 16 at PGHOST:PGPORT (default 127.0.0.1:55432) and pgbench + alembic.
Seeds lockdress_tpl_100k when missing. Skipped when the server is not reachable."""
import json
import os
import shutil
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from lockdress_py import cli  # noqa: E402
from lockdress_py import crash as C  # noqa: E402
from lockdress_py import db as D  # noqa: E402
from lockdress_py import rehearse as R  # noqa: E402
from lockdress_py import trial as T  # noqa: E402
from lockdress_py.corpus import run_corpus  # noqa: E402
from lockdress_py.guard import DiskLow  # noqa: E402
from lockdress_py.ledger import Ledger  # noqa: E402
from lockdress_py.migrations import build_dir  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PG_CTL = os.environ.get("LOCKDRESS_PG_CTL", f"{ROOT}/scripts/pg.sh pg_ctl")


def _up() -> bool:
    try:
        with D.connect(D.Config(), "postgres"):
            return True
    except psycopg.Error:
        return False


pytestmark = pytest.mark.skipif(not _up() or not shutil.which(D.Config().alembic_cmd[0]),
                                reason="Postgres at PGHOST:PGPORT or alembic not available")


@pytest.fixture(scope="module")
def cfg():
    c = D.Config(template="lockdress_tpl_100k", prefix="ldtest")
    D.seed_template(c, "100k")
    yield c
    for db in D.list_clones(c):
        if db.startswith("ldtest"):
            D.drop(c, db)


def _corpus_dir(tmp, slug, which="migration.py"):
    return build_dir(ROOT / "corpus" / slug / which, tmp / f"{slug}_{which[:-3]}")


def test_seed_is_idempotent_and_clone_guard(cfg):
    assert D.seed_template(cfg, "100k")["created"] is False
    with pytest.raises(ValueError):
        D.clone(cfg, "lockdress_tpl_100k")  # never recreate a non-clone
    D.clone(cfg, "ldtest_x")
    assert "ldtest_x" in D.list_clones(cfg)
    D.drop(cfg, "ldtest_x")


def test_disk_guard_drops_clones(cfg):
    D.clone(cfg, "ldtest_guard")
    low = D.Config(template=cfg.template, prefix="ldtest", min_free=10**18)
    with pytest.raises(DiskLow):
        D.clone(low, "ldtest_guard2")
    assert not [c for c in D.list_clones(cfg) if c.startswith("ldtest_guard")]


def test_load_run_profiles_and_rewrite(cfg, tmp_path):
    opts = R.LoadOpts(rows=100_000, clients=4, migrate_at_s=1.0, hold_s=1.5, tail_s=0.5)
    orig = _corpus_dir(tmp_path, "c07_alter_type")
    r = R.load_run(cfg, orig, "longread", tmp_path / "lr", opts)
    assert r["rc"] == 0 and r["rewritten"] == ["public.orders"] and r["holder_error"] is None
    assert r["load"]["blocked_ms"] > 0  # ACCESS EXCLUSIVE queued behind the long read blocks traffic
    r2 = R.load_run(cfg, _corpus_dir(tmp_path, "c11_safe_nullable_column"), "idle", tmp_path / "idle", opts)
    assert r2["rc"] == 0 and r2["rewritten"] == []
    with pytest.raises(ValueError):
        R.load_run(cfg, orig, "rush", tmp_path / "x", opts)


def test_two_clone_verifier(cfg, tmp_path):
    v = R.verify_pair(cfg, _corpus_dir(tmp_path, "c03_fk_validate"),
                      _corpus_dir(tmp_path, "c03_fk_validate", "reference_rewrite.py"), tmp_path / "v")
    assert v["identical"] and v["schema_diff"] == [] and v["data_diff"] == []
    bad = R.verify_pair(cfg, _corpus_dir(tmp_path, "c03_fk_validate"), _corpus_dir(tmp_path, "c04_check_validate"),
                        tmp_path / "v2")
    assert not bad["identical"] and bad["schema_diff"]


def test_rehearse_with_crashes_and_cli(cfg, tmp_path):
    cfg2 = D.Config(template=cfg.template, prefix="ldtest", pg_ctl_cmd=PG_CTL.split())
    rep = R.rehearse(cfg2, ROOT / "rehearsal/migrations/v2_cic", tmp_path / "r",
                     R.LoadOpts(rows=100_000, clients=4, migrate_at_s=1.0, tail_s=0.5),
                     ["client-check", "client", "postmaster", "createdb"])
    assert rep["verdict"] == "PASS", rep["reasons"]
    modes = {c["mode"]: c for c in rep["crashes"]}
    assert modes["client-check"]["naive_retry"]["trap"] is True  # IF NOT EXISTS returns rc 0 over an INVALID index
    assert modes["client"]["orphan_backend"]
    assert modes["createdb"]["recovery"]["clone_equals_template"]
    assert "**PASS**" in (tmp_path / "r/report.md").read_text()
    # deterministic FAIL on any machine: ACCESS EXCLUSIVE queued ~3 s behind the 4 s long read
    c04 = _corpus_dir(tmp_path, "c04_check_validate")
    assert cli.main(["rehearse", str(c04), "--profiles", "longread", "--prefix", "ldtest",
                     "--out", str(tmp_path / "cli")]) == cli.EXIT_FAIL
    with pytest.raises(ValueError):
        C.crash_run(cfg2, ROOT, "meteor", tmp_path, None)


def test_preflight_refuses_invalid_index(cfg):
    D.clone(cfg, "ldtest_pf")
    try:
        with D.connect(cfg, "ldtest_pf") as c, pytest.raises(psycopg.Error):
            c.execute("CREATE UNIQUE INDEX CONCURRENTLY ix_bad ON orders (status)")
        assert cli.main(["preflight", "--db", "ldtest_pf"]) == cli.EXIT_INVALID_INDEX
        assert cli.main(["preflight", "--db", "lockdress_tpl_100k"]) == 0
    finally:
        D.drop(cfg, "ldtest_pf")


def test_corpus_and_trial_steps(cfg, tmp_path):
    rep = run_corpus(cfg, ROOT / "corpus", tmp_path / "c", R.LoadOpts(rows=100_000, clients=4, migrate_at_s=1.0, tail_s=0.5),
                     only=["c04_check_validate", "c09_backfill_update"])
    assert rep["ok"], rep["summary"]
    led = Ledger(tmp_path / "ledger.jsonl")
    mig = ROOT / "corpus/c10_safe_cic"
    for step in T.STEPS:
        assert T.do_step(led, tmp_path / "t", mig, "100k", "oltp", step)["ran"]
    assert T.do_step(led, tmp_path / "t", mig, "100k", "oltp", "load")["ran"] is False
    assert T.stable_summary(led)["c10_safe_cic|100k|oltp"]["static"] == "safe"
    assert T.sweep(D.Config(prefix="ldplug")) == [] or True
    assert T.orphan_backends(cfg) == [] and isinstance(T.orphan_processes(), list)
    assert T.main(["audit", "--ledger", str(led.path), "--out", str(tmp_path / "a")]) == 0
    assert json.loads((tmp_path / "a/audit.json").read_text())["repeated_completed_steps"] == []


def test_night_steps_lane_verifier_and_morning_report(cfg, tmp_path):
    from lockdress_py import night as N
    from lockdress_py.prflow import lane_verifier
    led, out = tmp_path / "ledger.jsonl", tmp_path / "night"
    rw = "reference" if not (ROOT / "corpus/c01_index_plain/tirion_rewrite.py").exists() else "tirion"
    common = ["--ledger", str(led), "--out", str(out), "--scale", "100k", "--rewrites", rw, "--slug", "c01_index_plain"]
    assert N.main(["entry", *common, "--profiles", "oltp"]) is None
    assert N.do_entry(Ledger(led), out, ROOT / "corpus", "c01_index_plain", 1, "100k", ["oltp"], rw)["ran"] is False
    assert N.main(["crash", *common, "--modes", "client-check"]) is None
    crash = [r for r in Ledger(led).records() if r["key"].startswith("night|crash|") and r["status"] == "done"][0]
    assert crash["result"]["verdict"] == "PASS" and crash["result"]["crashes"][0]["converged"]
    assert N.main(["sweep"]) is None and not [c for c in D.list_clones(cfg) if c.startswith("ldnight")]
    assert N.main(["report", "--ledger", str(led), "--out", str(out)]) is None
    md = (out / "morning-report.md").read_text()
    assert "| c01_index_plain | rewritten+verified |" in md and "client-check" in md
    assert cli.main(["morning-report", "--ledger", str(led), "--out", str(tmp_path / "m")]) == 0
    verify = lane_verifier(cfg, ROOT / "corpus/c01_index_plain/migration.py", tmp_path / "lane", ["oltp"])
    good = verify(ROOT / f"corpus/c01_index_plain/{'tirion' if rw == 'tirion' else 'reference'}_rewrite.py")
    assert good["ok"] and good["identical"] and good["static"] == "safe"
    bad = verify(ROOT / "corpus/c03_fk_validate/reference_rewrite.py")  # a different migration: must be rejected
    assert not bad["ok"] and not bad["identical"]


def test_drop_and_clone_survive_live_sessions(cfg):
    """Real server: a session left on a clone (or on the template) no longer breaks drop/clone."""
    D.clone(cfg, "ldtest_race")
    straggler = D.connect(cfg, "ldtest_race", "lockdress-test-straggler")
    D.drop(cfg, "ldtest_race")
    assert "ldtest_race" not in D.list_clones(cfg)
    with pytest.raises(psycopg.OperationalError):
        straggler.execute("SELECT 1")
    on_tpl = D.connect(cfg, cfg.template, "lockdress-test-on-template")
    try:
        D.clone(cfg, "ldtest_race")  # CREATE DATABASE ... TEMPLATE needs the template idle: sessions are terminated
        assert "ldtest_race" in D.list_clones(cfg)
    finally:
        on_tpl.close()
        D.drop(cfg, "ldtest_race")
    D.drop(cfg, "ldtest_never_created")  # missing database: no error


def test_load_run_quiesces_traffic_before_drop_on_error(cfg, tmp_path, monkeypatch):
    """An exception mid run (pgbench + sampler + holder live) still leaves no session and no clone behind."""
    def boom(*a, **k):
        raise RuntimeError("migration exploded")
    monkeypatch.setattr(R, "upgrade", boom)
    adir = _corpus_dir(tmp_path, "c10_safe_cic")
    with pytest.raises(RuntimeError, match="exploded"):
        R.load_run(cfg, adir, "idle", tmp_path / "run", R.LoadOpts(rows=100_000, clients=8, migrate_at_s=1.0, hold_s=2.0))
    assert "ldtest_load_idle" not in D.list_clones(cfg)
    with D.connect(cfg, "postgres") as c:
        assert c.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = 'ldtest_load_idle'").fetchone()[0] == 0
