import json
from pathlib import Path

import pytest

from lockdress_py import cli
from lockdress_py.corpus import outcome, runs_blocked, _spread, _entry_ok, entries, render
from lockdress_py.migrations import build_dir

ROOT = Path(__file__).resolve().parent.parent


def test_lint_exit_codes(tmp_path, capsys):
    bad = tmp_path / "m.py"
    bad.write_text("from alembic import op\ndef upgrade():\n    op.create_index('i', 't', ['c'])\n")
    good = tmp_path / "ok.py"
    good.write_text("x = 1\n")
    assert cli.main(["lint", str(bad)]) == cli.EXIT_FAIL
    out = capsys.readouterr().out
    assert "LD001" in out and "rewrite" in out
    assert cli.main(["lint", str(good)]) == 0


def test_unknown_crash_mode_or_profile(capsys):
    assert cli.main(["rehearse", "somedir", "--crash", "client,meteor"]) == 2
    assert "meteor" in capsys.readouterr().err
    assert cli.main(["rehearse", "somedir", "--profiles", "rush"]) == 2


def test_parse_defaults():
    a = cli.parse(["rehearse", "d"])
    assert a.scale == "100k" and a.profiles == "oltp" and a.crash == ""
    assert cli.parse(["corpus"]).scale == "1m"
    with pytest.raises(SystemExit):
        cli.parse(["preflight"])  # --db is required


def test_cfg_and_split():
    from lockdress_py.rehearse import rows_of, split_cmd
    cfg = cli._cfg(cli.parse(["rehearse", "d", "--scale", "1m", "--pg-ctl", "scripts/pg.sh pg_ctl", "--prefix", "ldx"]))
    assert cfg.template == "lockdress_tpl_1m" and cfg.prefix == "ldx"
    assert cfg.pg_ctl_cmd == [str(ROOT / "scripts/pg.sh"), "pg_ctl"]
    assert split_cmd(None) is None
    assert rows_of("lockdress_tpl_1m") == 1_000_000 and rows_of("other") == 100_000


def test_build_dir(tmp_path):
    d = build_dir(ROOT / "corpus/c01_index_plain/migration.py", tmp_path / "a")
    assert (d / "alembic.ini").exists() and (d / "env.py").exists() and (d / "versions/migration.py").exists()
    build_dir(ROOT / "corpus/c01_index_plain/migration.py", tmp_path / "a")  # idempotent rebuild


def test_corpus_labels_match_static_class():
    from lockdress_py.lint import classify, lint_source
    es = entries(ROOT / "corpus")
    assert len(es) == 12
    assert sorted({e["class"] for e in es}) == ["needs-human", "rewrite", "safe"]
    for e in es:
        static = classify(lint_source((e["dir"] / "migration.py").read_text()))
        if e["slug"] == "c12_safe_index_new_table":
            assert static == "rewrite"  # the deliberate static false positive
        else:
            assert static == e["class"], e["slug"]
        ref = e["dir"] / "reference_rewrite.py"
        if e["class"] == "rewrite":
            assert classify(lint_source(ref.read_text())) == "safe"
    assert len(entries(ROOT / "corpus", ["c01_index_plain"])) == 1


def _r(blocked=0, rc=0, profile="oltp", rep=1, wait=None):
    return {"profile": profile, "rc": rc, "invalid_after": [], "rewritten": [], "rep": rep,
            "load": {"blocked_ms": blocked, "blocked_ms_observed": blocked, "blocked_queries": 0,
                     "max_wait_ms": blocked if wait is None else wait, "p99_ms": 1, "max_latency_ms": 1, "migration_ms": 5}}


def test_entry_ok_and_render():
    human = {"slug": "c07", "label": "needs-human", "static": "needs-human", "rules": ["LD005"], "original": [_r(900)], "notes": []}
    rw = {"slug": "c01", "label": "rewrite", "static": "rewrite", "rules": ["LD001"], "original": [_r(8000)],
          "rewrite": [_r(0)], "verify": {"identical": True, "schema_diff": [], "data_diff": []}, "notes": []}
    bad = {**rw, "slug": "c02", "verify": {"identical": False, "schema_diff": ["-x"], "data_diff": []}}
    safe = {"slug": "c10", "label": "safe", "static": "safe", "rules": [], "original": [_r(0)], "notes": ["n"]}
    assert _entry_ok(human) and _entry_ok(rw) and not _entry_ok(bad) and _entry_ok(safe)
    rep = {"summary": "3/4", "template": "t", "profiles": ["oltp"], "rewrites": "reference", "started_at": "now",
           "results": [{**x, "ok": _entry_ok(x)} for x in (human, rw, bad, safe)]}
    md = render(rep)
    assert "identical (0 diff)" in md and "**diff** 1 schema" in md and "| c07 |" in md and json.dumps(rep)
    assert [outcome(x) for x in rep["results"]] == ["needs-human", "rewritten+verified", "rejected", "safe"]


def test_repeats_render_spread_and_worst_run_decides():
    runs = [_r(0, rep=1), _r(100, rep=2, wait=40), _r(900, rep=3, wait=300)]
    rw = {"slug": "c06", "label": "rewrite", "static": "rewrite", "rules": ["LD004"], "original": [_r(9000, profile="idle")],
          "rewrite": runs, "verify": {"identical": True, "schema_diff": [], "data_diff": []}, "notes": [],
          "squawk": {"available": True, "rc": 0, "hazard_rules": ["adding-not-nullable-field"]},
          "squawk_vs_runtime": "agree (flagged, blocked)"}
    assert not _entry_ok(rw)  # one run out of three over budget -> the cell fails
    assert runs_blocked(rw["original"]) and not runs_blocked(runs[:2])
    rep = {"summary": "0/1", "template": "t", "profiles": ["oltp", "idle"], "rewrites": "tirion", "started_at": "now",
           "repeat": 3, "results": [{**rw, "ok": False}]}
    md = render(rep)
    assert "100 [0–900] / 300✗" in md and "adding-not-nullable-field" in md and "rejected **(not ok)**" in md
    assert _spread([5.0]) == "5"
