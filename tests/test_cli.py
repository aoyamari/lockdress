import pytest

from lockdress_py import cli


def test_lint_exit_codes(tmp_path, capsys):
    bad = tmp_path / "m.py"
    bad.write_text("from alembic import op\ndef upgrade():\n    op.create_index('i', 't', ['c'])\n")
    good = tmp_path / "ok.py"
    good.write_text("x = 1\n")
    assert cli.main(["lint", str(bad)]) == cli.EXIT_FAIL
    assert "LD001" in capsys.readouterr().out
    assert cli.main(["lint", str(good)]) == 0


def test_unknown_crash_mode(capsys):
    assert cli.main(["rehearse", "somedir", "--crash", "client,meteor"]) == 2
    assert "meteor" in capsys.readouterr().err


def test_parse_defaults():
    a = cli.parse(["rehearse", "d"])
    assert a.template == "tpl_1m" and a.table == "orders" and a.crash == ""
    with pytest.raises(SystemExit):
        cli.parse(["preflight"])  # --db is required


def test_split_cmd():
    from lockdress_py.rehearse import split_cmd
    assert split_cmd("scripts/pg.sh pg_ctl") == ["scripts/pg.sh", "pg_ctl"]
    assert split_cmd(None) is None
