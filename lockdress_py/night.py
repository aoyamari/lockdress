"""Overnight run steps, called one at a time by orchestrator/night.mjs (Omega, checkpoint per step).

  python -m lockdress_py.night entry  --ledger L --out D --slug c01_index_plain --iter 1 [--scale 1m] [--profiles ...]
  python -m lockdress_py.night crash  --ledger L --out D --slug c01_index_plain [--scale 1m] [--modes client-check,postmaster]
  python -m lockdress_py.night sweep                       # drop orphan ldnight_* clones (every orchestrator start)
  python -m lockdress_py.night report --ledger L --out D   # morning-report.md from the ledger alone

Every step is ledger-guarded (JSONL + fsync): a finished step is never redone after a kill -9; the step that was
running when the kill landed is the only one redone.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import db as D
from .ledger import Ledger

PREFIX = "ldnight"
REWRITES = ("tirion", "reference")


def _cfg(scale: str) -> D.Config:
    return D.Config(template=D.TEMPLATES[scale][0], prefix=PREFIX)


def entry_key(slug: str, scale: str, rewrites: str, it: int) -> str:
    return f"night|entry|{slug}|{scale}|{rewrites}|i{it}"


def crash_key(slug: str, scale: str, rewrites: str) -> str:
    return f"night|crash|{slug}|{scale}|{rewrites}"


def do_entry(ledger: Ledger, out: Path, corpus_dir: Path, slug: str, it: int, scale: str, profiles: list[str],
             rewrites: str) -> dict[str, Any]:
    from .corpus import entries, run_entry
    from .rehearse import LoadOpts
    cfg = _cfg(scale)

    def fn() -> dict[str, Any]:
        es = entries(corpus_dir, [slug])
        if not es:
            raise SystemExit(f"unknown corpus slug {slug}")
        t0 = time.monotonic()
        res = run_entry(cfg, es[0], out / f"i{it}", LoadOpts(rows=D.TEMPLATES[scale][1], profiles=profiles), rewrites)
        return {**res, "iteration": it, "scale": scale, "seconds": round(time.monotonic() - t0, 1)}

    result, ran = ledger.run(entry_key(slug, scale, rewrites, it), fn)
    return {"key": entry_key(slug, scale, rewrites, it), "ran": ran, "ok": result["ok"]}


def do_crash(ledger: Ledger, out: Path, corpus_dir: Path, slug: str, scale: str, rewrites: str, modes: list[str],
             pg_ctl: list[str] | None) -> dict[str, Any]:
    from .corpus import REWRITE_FILES
    from .migrations import build_dir
    from .rehearse import LoadOpts, rehearse
    cfg = _cfg(scale)
    cfg.pg_ctl_cmd = pg_ctl or cfg.pg_ctl_cmd

    def fn() -> dict[str, Any]:
        src = corpus_dir / slug / REWRITE_FILES[rewrites]
        adir = build_dir(src, out / "crash" / slug / "alembic")
        t0 = time.monotonic()
        rep = rehearse(cfg, adir, out / "crash" / slug, LoadOpts(rows=D.TEMPLATES[scale][1], profiles=[]), modes)
        crashes = [{"mode": c["mode"], "phase_at_crash": c.get("phase_at_crash"),
                    "invalid_after_crash": c.get("invalid_after_crash", []),
                    "naive_retry": c.get("naive_retry"), "converged": bool(c.get("recovery", {}).get("converged")),
                    "fingerprint_equal": ((c.get("recovery", {}).get("fingerprint") or {}).get("schema_sha")
                                          == (rep.get("correct") or {}).get("schema_sha")),
                    "notes": c.get("notes", [])} for c in rep["crashes"]]
        return {"slug": slug, "rewrites": rewrites, "verdict": rep["verdict"], "reasons": rep["reasons"],
                "crashes": crashes, "seconds": round(time.monotonic() - t0, 1)}

    result, ran = ledger.run(crash_key(slug, scale, rewrites), fn)
    return {"key": crash_key(slug, scale, rewrites), "ran": ran, "verdict": result["verdict"]}


def sweep() -> list[str]:
    cfg = _cfg("100k")
    gone = [c for c in D.list_clones(cfg) if c.startswith(PREFIX)]
    for c in gone:
        D.drop(cfg, c)
    return gone


def main(argv: list[str] | None = None) -> None:
    """Prints one JSON line per step; step failures raise (non-zero exit), findings are data in the ledger."""
    D.set_pdeathsig()
    ap = argparse.ArgumentParser(prog="lockdress.night")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("entry", "crash"):
        s = sub.add_parser(name)
        s.add_argument("--ledger", type=Path, required=True)
        s.add_argument("--out", type=Path, required=True)
        s.add_argument("--corpus", type=Path, default=D.ROOT / "corpus")
        s.add_argument("--slug", required=True)
        s.add_argument("--scale", default="1m", choices=sorted(D.TEMPLATES))
        s.add_argument("--rewrites", default="tirion", choices=REWRITES)
        if name == "entry":
            s.add_argument("--iter", type=int, default=1)
            s.add_argument("--profiles", default="oltp,longread,idle")
        else:
            s.add_argument("--modes", default="client-check,postmaster")
            s.add_argument("--pg-ctl", default="scripts/pg.sh pg_ctl")
    sub.add_parser("sweep")
    r = sub.add_parser("report")
    r.add_argument("--ledger", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    from .paths import safe_path
    if args.cmd == "sweep":
        print(json.dumps({"swept_clones": sweep()}))
        return
    led, out = Ledger(safe_path(args.ledger)), safe_path(args.out)
    if args.cmd == "report":
        from .morning import write_report
        print(json.dumps({"report": str(write_report(led.records(), out))}))
        return
    corpus_dir = safe_path(args.corpus)
    if args.cmd == "entry":
        prof = [p for p in args.profiles.split(",") if p]
        res = do_entry(led, out, corpus_dir, args.slug, args.iter, args.scale, prof, args.rewrites)
    else:
        import shlex
        from .cli import _checked_cmd
        res = do_crash(led, out, corpus_dir, args.slug, args.scale, args.rewrites,
                       [m for m in args.modes.split(",") if m], _checked_cmd(shlex.split(args.pg_ctl)))
    print(json.dumps(res))


if __name__ == "__main__":
    main()
