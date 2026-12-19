"""lockdress CLI.

  lockdress seed [--scale 100k|1m] [--force]                     -> template DBs lockdress_tpl_100k / lockdress_tpl_1m
  lockdress rehearse <alembic dir> [--profiles oltp,longread,idle] [--crash client-check,client,postmaster,createdb]
                                                                  -> report.json + report.md, exit 1 on FAIL
  lockdress corpus [--scale 1m] [--rewrites reference|tirion]     -> corpus matrix report
  lockdress preflight --db <name>                                 -> exit 3 if any invalid index
  lockdress lint <migration.py>...                                -> exit 1 on findings
  lockdress clean                                                 -> drop every throwaway clone
  lockdress publish --entry E --rewrite R --target T --github O/R --ledger L   -> deterministic branch + one PR
  lockdress sonar-lane --pr N --branch B --target T --replay K --original M ... -> gate red -> Tirion fix -> green
  lockdress morning-report --ledger L --out DIR                   -> DIR/morning-report.md from the ledger alone
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

EXIT_FAIL = 1
EXIT_INVALID_INDEX = 3
EXIT_DISK = 4


def _conn_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--user")


def _scale_template(scale: str) -> str:
    from .db import TEMPLATES
    return TEMPLATES[scale][0]


def _cfg(args: argparse.Namespace):
    from .db import Config
    from .rehearse import split_cmd
    cfg = Config()
    for k in ("host", "port", "user"):
        if getattr(args, k, None):
            setattr(cfg, k, getattr(args, k))
    if getattr(args, "scale", None):
        cfg.template = _scale_template(args.scale)
    if getattr(args, "template", None):
        cfg.template = args.template
    if getattr(args, "pg_ctl", None):
        cfg.pg_ctl_cmd = _checked_cmd(split_cmd(args.pg_ctl))
    if getattr(args, "prefix", None):
        from .paths import safe_ident
        cfg.prefix = safe_ident(args.prefix)
    return cfg


def _checked_cmd(cmd: list[str]) -> list[str]:
    """The executable must exist: a path inside the allowed roots, or a name found on PATH."""
    import os
    import shutil
    from .paths import safe_path
    exe = str(safe_path(cmd[0])) if os.sep in cmd[0] else shutil.which(cmd[0])
    if not exe:
        raise ValueError(f"executable not found: {cmd[0]}")
    return [exe, *cmd[1:]]


def _csv(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="lockdress")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("seed", help="create the template DBs (generate_series + ANALYZE)")
    s.add_argument("--scale", choices=["100k", "1m"], action="append", dest="scales")
    s.add_argument("--force", action="store_true")
    _conn_args(s)

    r = sub.add_parser("rehearse", help="dress-rehearse an Alembic dir on clones of a template DB")
    r.add_argument("alembic_dir", type=Path)
    r.add_argument("--scale", choices=["100k", "1m"], default="100k")
    r.add_argument("--template", help="template DB (overrides --scale)")
    r.add_argument("--profiles", default="oltp", help="comma list: oltp, longread, idle")
    r.add_argument("--crash", default="", help="comma list: client-check, client, postmaster, createdb")
    r.add_argument("--pg-ctl", help="command that runs pg_ctl for this server, e.g. 'scripts/pg.sh pg_ctl'")
    r.add_argument("--out", type=Path)
    r.add_argument("--prefix", default="ld")
    _conn_args(r)

    c = sub.add_parser("corpus", help="run the curated corpus matrix")
    c.add_argument("--dir", type=Path, default=Path("corpus"))
    c.add_argument("--scale", choices=["100k", "1m"], default="1m")
    c.add_argument("--profiles", default="oltp,longread,idle")
    c.add_argument("--rewrites", choices=["reference", "tirion"], default="reference")
    c.add_argument("--only", default="", help="comma list of corpus slugs")
    c.add_argument("--out", type=Path, default=Path("runs/corpus"))
    c.add_argument("--repeat", type=int, default=1, help="load runs per (migration, profile); verdict = worst run")
    c.add_argument("--prefix", default="ld")
    _conn_args(c)

    f = sub.add_parser("preflight", help="refuse to migrate/stamp while invalid indexes exist")
    f.add_argument("--db", required=True)
    _conn_args(f)

    lt = sub.add_parser("lint", help="static check of Alembic migration files")
    lt.add_argument("files", nargs="+", type=Path)

    cl = sub.add_parser("clean", help="drop every throwaway clone (ld_*, ldtest_*, ldplug_*)")
    _conn_args(cl)

    pb = sub.add_parser("publish", help="open (or reuse) the PR for one verified rewrite")
    pb.add_argument("--entry", type=Path, required=True, help="corpus entry.json of the rewrite")
    pb.add_argument("--rewrite", type=Path, required=True)
    pb.add_argument("--target", required=True, help="repo-relative path the rewrite replaces")
    pb.add_argument("--github", required=True, help="owner/repo")
    pb.add_argument("--ledger", type=Path, required=True)
    pb.add_argument("--repo", type=Path, default=Path("."))
    pb.add_argument("--base", default="origin/main")
    pb.add_argument("--crash", type=Path, help="rehearse report.json with crash results")

    sl = sub.add_parser("sonar-lane", help="drive a PR's SonarCloud gate to green with Tirion fixes (max 2 rounds)")
    sl.add_argument("--pr", type=int, required=True)
    sl.add_argument("--branch", required=True)
    sl.add_argument("--target", required=True)
    sl.add_argument("--replay", required=True)
    sl.add_argument("--original", type=Path, required=True, help="original migration (for the two-clone verifier)")
    sl.add_argument("--github", required=True)
    sl.add_argument("--project", required=True, help="SonarCloud project key")
    sl.add_argument("--ledger", type=Path, required=True)
    sl.add_argument("--work", type=Path, required=True)
    sl.add_argument("--repo", type=Path, default=Path("."))
    sl.add_argument("--scale", choices=["100k", "1m"], default="1m")
    sl.add_argument("--profiles", default="oltp,longread,idle")
    sl.add_argument("--max-rounds", type=int, default=2)
    sl.add_argument("--prefix", default="ld")
    _conn_args(sl)

    mr = sub.add_parser("morning-report", help="render the morning report from a ledger")
    mr.add_argument("--ledger", type=Path, required=True)
    mr.add_argument("--out", type=Path, required=True)
    return ap.parse_args(argv)


def _lint(args) -> int:
    from .lint import classify, lint_source
    n = 0
    from .paths import safe_path
    for raw in args.files:
        fp = safe_path(raw)
        found = lint_source(fp.read_text())
        for x in found:
            print(f"{fp}:{x.line}: {x.rule} {x.message}")
        print(f"{fp}: {classify(found)}")
        n += len(found)
    return EXIT_FAIL if n else 0


def _preflight(args) -> int:
    from .rehearse import preflight
    inv = preflight(_cfg(args), args.db)
    if inv:
        print(f"REFUSE: invalid index(es) in {args.db}: {', '.join(inv)}. "
              "DROP INDEX CONCURRENTLY them (or REINDEX CONCURRENTLY) before upgrade/stamp.")
        return EXIT_INVALID_INDEX
    print(f"ok: no invalid indexes in {args.db}")
    return 0


def _rehearse(args) -> int:
    from .crash import CRASH_MODES
    from .rehearse import LoadOpts, rehearse, rows_of
    from .workload import PROFILES
    crashes, profiles = _csv(args.crash), _csv(args.profiles)
    bad = [x for x in crashes if x not in CRASH_MODES] + [x for x in profiles if x not in PROFILES]
    if bad:
        print(f"unknown crash mode/profile: {', '.join(bad)}; crash modes {', '.join(CRASH_MODES)}; "
              f"profiles {', '.join(PROFILES)}", file=sys.stderr)
        return 2
    from .paths import safe_path
    cfg = _cfg(args)
    alembic_dir = safe_path(args.alembic_dir)
    out = safe_path(args.out or Path("runs/rehearse") / alembic_dir.name)
    report = rehearse(cfg, alembic_dir, out, LoadOpts(rows=rows_of(cfg.template), profiles=profiles), crashes)
    print(f"{report['verdict']}  {out / 'report.md'}")
    for r in report["reasons"]:
        print(f"  - {r}")
    return 0 if report["verdict"] == "PASS" else EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    if args.cmd == "lint":
        return _lint(args)
    from .guard import DiskLow
    try:
        if args.cmd == "preflight":
            return _preflight(args)  # --db is checked by safe_ident when the conninfo is built
        if args.cmd == "seed":
            from .db import seed_template
            for scale in args.scales or ["100k", "1m"]:
                print(seed_template(_cfg(args), scale, force=args.force))
            return 0
        if args.cmd == "clean":
            from .db import drop_all_clones
            print("dropped:", ", ".join(drop_all_clones(_cfg(args))) or "none")
            return 0
        if args.cmd == "publish":
            from .prflow import cmd_publish
            return cmd_publish(args)
        if args.cmd == "sonar-lane":
            from .prflow import cmd_sonar_lane
            return cmd_sonar_lane(args, _cfg(args))
        if args.cmd == "morning-report":
            from .ledger import Ledger
            from .morning import write_report
            from .paths import safe_path
            print(write_report(Ledger(safe_path(args.ledger)).records(), safe_path(args.out)))
            return 0
        if args.cmd == "corpus":
            from .corpus import run_corpus
            from .rehearse import LoadOpts, rows_of
            cfg = _cfg(args)
            from .paths import safe_path
            rep = run_corpus(cfg, safe_path(args.dir), safe_path(args.out),
                             LoadOpts(rows=rows_of(cfg.template), profiles=_csv(args.profiles)), args.rewrites, _csv(args.only),
                             repeat=max(1, args.repeat))
            print(f"{rep['summary']}  {args.out / 'report.md'}")
            return 0 if rep["ok"] else EXIT_FAIL
        return _rehearse(args)
    except DiskLow as e:
        print(f"DISK GUARD: {e}", file=sys.stderr)
        return EXIT_DISK


if __name__ == "__main__":
    sys.exit(main())
