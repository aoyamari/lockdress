import json
from pathlib import Path

import pytest

from lockdress_py import squawk as SQ
from lockdress_py.db import Config

ROOT = Path(__file__).resolve().parents[1]


def test_strip_bookkeeping_and_parse():
    sql = ("BEGIN;\nCREATE TABLE alembic_version (\n version_num VARCHAR(32) NOT NULL\n);\n"
           "CREATE INDEX ix ON orders (a);\nINSERT INTO alembic_version (version_num) VALUES ('c01');\nCOMMIT;\n")
    out = SQ.strip_bookkeeping(sql)
    assert "alembic_version" not in out and "CREATE INDEX ix" in out
    assert SQ.parse_report("") == []
    rep = json.dumps([{"rule_name": "require-concurrent-index-creation", "line": 3, "message": " m "}])
    assert SQ.parse_report(rep) == [{"rule": "require-concurrent-index-creation", "line": 3, "message": "m"}]


def test_compare():
    flagged = {"available": True, "rc": 0, "hazard_rules": ["x"]}
    clean = {"available": True, "rc": 0, "hazard_rules": []}
    assert SQ.compare(flagged, True).startswith("agree")
    assert SQ.compare(clean, False).startswith("agree")
    assert "missed" in SQ.compare(clean, True)
    assert "false positive" in SQ.compare(flagged, False)
    assert SQ.compare({"available": False}, True) == "n/a"


def test_baseline_without_binary(tmp_path):
    r = SQ.baseline(["true"], ROOT / "corpus/c01_index_plain/migration.py", tmp_path / "w", binary=tmp_path / "nope")
    assert r["available"] is False


@pytest.mark.skipif(not SQ.SQUAWK_BIN.exists(), reason="squawk not installed (scripts/get-squawk.sh)")
def test_baseline_on_corpus(tmp_path):
    cmd = Config().alembic_cmd
    r = SQ.baseline(cmd, ROOT / "corpus/c01_index_plain/migration.py", tmp_path / "c01")
    assert r["rc"] == 0 and "require-concurrent-index-creation" in r["hazard_rules"]
    assert "prefer-text-field" not in r["rules"]  # alembic_version VARCHAR stripped
    r = SQ.baseline(cmd, ROOT / "corpus/c12_safe_index_new_table/migration.py", tmp_path / "c12")
    assert r["hazard_rules"] == []  # squawk knows the table is new; lockdress LD001 does not
    r = SQ.baseline(cmd, ROOT / "corpus/c09_backfill_update/migration.py", tmp_path / "c09")
    assert r["hazard_rules"] == []  # a full-table UPDATE has no squawk lock rule
