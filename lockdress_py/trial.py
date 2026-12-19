"""One pipeline step, called by the Omega orchestrator (orchestrator/pipeline.mjs) as a tool.

  python -m lockdress_py.trial step --ledger L --out DIR --migration corpus/c01_index_plain --scale 100k --profile oltp --step load
  python -m lockdress_py.trial sweep                     # drop orphan ldplug_* clones (run at every pipeline start)
  python -m lockdress_py.trial audit --ledger L --out DIR  # ledger audit + orphan check, JSON
Steps: lint -> load -> correct -> report, then `summary` over every trial.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import db as D
from .ledger import Ledger, audit, key

PREFIX = "ldplug"
STEPS = ("lint", "load", "correct", "report")


def _cfg(scale: str) -> D.Config:
    return D.Config(template=D.TEMPLATES[scale][0], prefix=PREFIX)


def _slug(migration: Path) -> str:
    return migration.name


def do_step(ledger: Ledger, out: Path, migration: Path, scale: str, profile: str, step: str) -> dict[str, Any]:
    from .lint import classify, lint_source
    from .migrations import build_dir
    from .rehearse import LoadOpts, correct_run, load_run
    slug = _slug(migration)
    d = out / f"{slug}_{scale}_{profile}"
    cfg = _cfg(scale)

    def lint() -> dict[str, Any]:
        f = lint_source((migration / "migration.py").read_text())
        return {"static": classify(f), "rules": sorted({x.rule for x in f})}

    def load() -> dict[str, Any]:
        adir = build_dir(migration / "migration.py", d / "alembic")
        r = load_run(cfg, adir, profile, d / "load", LoadOpts(rows=D.TEMPLATES[scale][1], profiles=[profile]),
                     db=f"{PREFIX}_{slug}_{profile}")
        ld = r["load"]
        return {"rc": r["rc"], "blocked_ms": ld["blocked_ms"], "blocked_queries": ld["blocked_queries"],
                "blocked_ms_observed": ld["blocked_ms_observed"], "max_wait_ms": ld["max_wait_ms"],
                "invalid_after": r["invalid_after"], "rewritten": r["rewritten"]}

    def correct() -> dict[str, Any]:
        adir = build_dir(migration / "migration.py", d / "alembic")
        r = correct_run(cfg, adir, d / "correct", f"{PREFIX}_{slug}_correct")
        return {k: r[k] for k in ("rc", "schema_sha", "data_sha", "alembic_version", "invalid_after")}

    def report() -> dict[str, Any]:
        parts = {s: (ledger.done(key(slug, scale, profile, s)) or {}).get("result") for s in STEPS[:-1]}
        d.mkdir(parents=True, exist_ok=True)
        (d / "trial.json").write_text(json.dumps(parts, indent=2))
        return {"trial": f"{slug}|{scale}|{profile}", "complete": all(parts.values())}

    fns = {"lint": lint, "load": load, "correct": correct, "report": report}
    result, ran = ledger.run(key(slug, scale, profile, step), fns[step])
    return {"key": key(slug, scale, profile, step), "ran": ran, "result": result}


def stable_summary(ledger: Ledger) -> dict[str, Any]:
    """What must match between an interrupted and an uninterrupted run: durable state only. Lock-wait verdicts are
    timing and vary between two independent runs (c03 at 100k: 182.6 vs 616.2 ms observed); corpus --repeat
    measures that variance, the plug-test does not compare it."""
    out: dict[str, Any] = {}
    for r in ledger.records():
        if r["status"] != "done":
            continue
        slug, scale, profile, step = r["key"].split("|")
        t = out.setdefault(f"{slug}|{scale}|{profile}", {})
        res = r["result"]
        if step == "lint":
            t["static"] = res["static"]
        elif step == "load":
            t |= {"load_rc": res["rc"], "rewritten": res["rewritten"]}
        elif step == "correct":
            t |= {"correct_rc": res["rc"], "schema_sha": res["schema_sha"], "data_sha": res["data_sha"],
                  "version": res["alembic_version"], "invalid_after": res["invalid_after"]}
    return dict(sorted(out.items()))


def sweep(cfg: D.Config) -> list[str]:
    gone = [c for c in D.list_clones(cfg) if c.startswith(PREFIX)]
    for c in gone:
        D.drop(cfg, c)
    return gone


def orphan_processes() -> list[str]:
    """Live processes carrying the plug-test marker (inherited env), other than ourselves."""
    found = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) == os.getpid():
            continue
        try:
            if b"LOCKDRESS_PLUG=1" in (p / "environ").read_bytes().split(b"\0"):
                found.append(f"{p.name} {(p / 'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='ignore')[:120]}")
        except OSError:
            continue
    return found


def orphan_backends(cfg: D.Config) -> list[str]:
    with D.connect(cfg, "postgres") as c:
        rows = c.execute("SELECT pid, datname, application_name FROM pg_stat_activity WHERE datname LIKE %s",
                         (f"{PREFIX}%",)).fetchall()
    return [f"{p} {d} {a}" for p, d, a in rows]


def main(argv: list[str] | None = None) -> int:
    D.set_pdeathsig()  # die with the orchestrator: no orphan step processes
    ap = argparse.ArgumentParser(prog="lockdress.trial")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("step")
    s.add_argument("--ledger", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--migration", type=Path, required=True)
    s.add_argument("--scale", default="100k", choices=sorted(D.TEMPLATES))
    s.add_argument("--profile", default="oltp", choices=["oltp", "longread", "idle"])
    s.add_argument("--step", choices=STEPS, required=True)
    sub.add_parser("sweep")
    a = sub.add_parser("audit")
    a.add_argument("--ledger", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    from .paths import safe_path
    if args.cmd == "step":
        ledger, out, migration = safe_path(args.ledger), safe_path(args.out), safe_path(args.migration)
        print(json.dumps(do_step(Ledger(ledger), out, migration, args.scale, args.profile, args.step)))
    elif args.cmd == "sweep":
        print(json.dumps({"swept_clones": sweep(_cfg("100k"))}))
    else:
        ledger, out = safe_path(args.ledger), safe_path(args.out)
        led = Ledger(ledger)
        cfg = _cfg("100k")
        res = {**audit(led.records()), "orphan_clones": [c for c in D.list_clones(cfg) if c.startswith(PREFIX)],
               "orphan_processes": orphan_processes(), "orphan_backends": orphan_backends(cfg),
               "stable": stable_summary(led)}
        out.mkdir(parents=True, exist_ok=True)
        (out / "audit.json").write_text(json.dumps(res, indent=2))
        print(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
