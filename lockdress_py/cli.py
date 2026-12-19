"""lockdress CLI.

  lockdress rehearse <alembic dir> [--crash client,client-check,postmaster] ...   -> report.json + report.md, exit 1 on FAIL
  lockdress preflight --db <name>                                                -> exit 3 if any invalid index
  lockdress lint <migration.py>...                                               -> exit 1 on findings
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

EXIT_FAIL = 1
EXIT_INVALID_INDEX = 3


def _conn_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--user")


def _cfg(args: argparse.Namespace, alembic_dir: Path):
    from .rehearse import Config
    cfg = Config(alembic_dir=alembic_dir)
    for k in ("host", "port", "user"):
        if getattr(args, k, None):
            setattr(cfg, k, getattr(args, k))
    return cfg


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="lockdress")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("rehearse", help="dress-rehearse an Alembic dir on clones of a template DB")
    r.add_argument("alembic_dir", type=Path)
    r.add_argument("--template", default="tpl_1m")
    r.add_argument("--table", default="orders", help="table the workload hits and the sampler watches")
    r.add_argument("--schema", action="append", dest="schemas", help="schema(s) to fingerprint (default public)")
    r.add_argument("--workload", type=Path, help="pgbench script (default rehearsal/pgbench_orders.sql)")
    r.add_argument("--clients", type=int, default=8)
    r.add_argument("--duration", type=int, default=14, help="seconds of pgbench traffic")
    r.add_argument("--migrate-at", type=float, default=3.0, help="seconds into the traffic the migration starts")
    r.add_argument("--crash", default="", help="comma list: client, client-check, postmaster")
    r.add_argument("--pg-ctl", help="command that runs pg_ctl for this server (postmaster crash), e.g. 'scripts/pg.sh pg_ctl'")
    r.add_argument("--alembic", help="alembic command (default .venv/bin/alembic)")
    r.add_argument("--pgbench", help="pgbench command (default scripts/pg.sh pgbench)")
    r.add_argument("--out", type=Path, help="report dir (default runs/rehearse/<alembic dir name>)")
    r.add_argument("--prefix", default="ld", help="prefix of the throwaway DB names")
    r.add_argument("--keep", action="store_true", help="keep throwaway DBs")
    _conn_args(r)

    f = sub.add_parser("preflight", help="refuse to migrate/stamp while invalid indexes exist")
    f.add_argument("--db", required=True)
    _conn_args(f)

    lt = sub.add_parser("lint", help="static check of Alembic migration files")
    lt.add_argument("files", nargs="+", type=Path)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    if args.cmd == "lint":
        from .lint import lint_source
        n = 0
        for fp in args.files:
            for x in lint_source(fp.read_text()):
                print(f"{fp}:{x.line}: {x.rule} {x.message}")
                n += 1
        return EXIT_FAIL if n else 0

    if args.cmd == "preflight":
        from .rehearse import preflight
        inv = preflight(_cfg(args, Path(".")), args.db)
        if inv:
            print(f"REFUSE: invalid index(es) in {args.db}: {', '.join(inv)}. "
                  "DROP INDEX CONCURRENTLY them (or REINDEX CONCURRENTLY) before upgrade/stamp.")
            return EXIT_INVALID_INDEX
        print(f"ok: no invalid indexes in {args.db}")
        return 0

    from .rehearse import CRASH_MODES, rehearse, split_cmd
    cfg = _cfg(args, args.alembic_dir.resolve())
    crashes = [c.strip() for c in args.crash.split(",") if c.strip()]
    bad = [c for c in crashes if c not in CRASH_MODES]
    if bad:
        print(f"unknown crash mode(s): {', '.join(bad)}; pick from {', '.join(CRASH_MODES)}", file=sys.stderr)
        return 2
    cfg.template, cfg.table, cfg.crashes = args.template, args.table, crashes
    cfg.clients, cfg.duration_s, cfg.migrate_at_s, cfg.prefix, cfg.keep = (
        args.clients, args.duration, args.migrate_at, args.prefix, args.keep)
    if args.schemas:
        cfg.schemas = args.schemas
    if args.workload:
        cfg.workload = args.workload
    cfg.pg_ctl_cmd = split_cmd(args.pg_ctl)
    cfg.alembic_cmd = split_cmd(args.alembic) or cfg.alembic_cmd
    cfg.pgbench_cmd = split_cmd(args.pgbench) or cfg.pgbench_cmd
    cfg.out = (args.out or cfg.out / cfg.alembic_dir.name).resolve()
    report = rehearse(cfg)
    print(f"{report['verdict']}  {cfg.out / 'report.md'}")
    for r in report["reasons"]:
        print(f"  - {r}")
    return 0 if report["verdict"] == "PASS" else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
