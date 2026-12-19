"""Integration: needs the local PG at 127.0.0.1:55432 with tpl_100k (scripts/pg.sh). Skipped otherwise."""
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from lockdress_py import cli  # noqa: E402
from lockdress_py.rehearse import Config, connect  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MIG = ROOT / "rehearsal" / "migrations"


def _pg_up() -> bool:
    try:
        with connect(Config(alembic_dir=MIG), "tpl_100k"):
            return True
    except psycopg.Error:
        return False


pytestmark = pytest.mark.skipif(not _pg_up() or not (ROOT / ".venv/bin/alembic").exists(),
                                reason="local Postgres 55432 / tpl_100k / .venv alembic not available")


def _run(variant, tmp_path, *extra):
    return cli.main(["rehearse", str(MIG / variant), "--template", "tpl_100k", "--duration", "6",
                     "--migrate-at", "1", "--clients", "4", "--prefix", "ldtest", "--out", str(tmp_path), *extra])


def test_cic_passes_with_client_crashes(tmp_path):
    assert _run("v2_cic", tmp_path, "--crash", "client,client-check") == 0
    md = (tmp_path / "report.md").read_text()
    assert "**PASS**" in md and "| client-check |" in md


def test_preflight_refuses_invalid_index():
    cfg = Config(alembic_dir=MIG)
    with connect(cfg, "postgres") as c:
        c.execute("DROP DATABASE IF EXISTS ldtest_pf WITH (FORCE)")
        c.execute("CREATE DATABASE ldtest_pf TEMPLATE tpl_100k")
    try:
        with connect(cfg, "ldtest_pf") as c, pytest.raises(psycopg.Error):
            c.execute("CREATE UNIQUE INDEX CONCURRENTLY ix_bad ON orders (status)")
        assert cli.main(["preflight", "--db", "ldtest_pf"]) == cli.EXIT_INVALID_INDEX
    finally:
        with connect(cfg, "postgres") as c:
            c.execute("DROP DATABASE IF EXISTS ldtest_pf WITH (FORCE)")
