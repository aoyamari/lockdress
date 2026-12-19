"""Overnight run steps, called one at a time by orchestrator/night.mjs (Omega, checkpoint per step).

  python -m lockdress_py.night entry  --ledger L --out D --slug c01_index_plain --iter 1 [--scale 1m] [--profiles ...]
  python -m lockdress_py.night crash  --ledger L --out D --slug c01_index_plain [--scale 1m] [--modes client-check,postmaster]
  python -m lockdress_py.night tirion --ledger L --out D --slug c01_index_plain --iter 1 [--scale 1m] [--profiles ...]
  python -m lockdress_py.night sweep                       # drop orphan ldnight_* clones (every orchestrator start)
  python -m lockdress_py.night report --ledger L --out D   # morning-report.md from the ledger alone
  python -m lockdress_py.night heartbeat --branch night/<name> --name <name> --run-dir runs/<name> --label i3

Every step is ledger-guarded (JSONL + fsync): a finished step is never redone after a kill -9; the step that was
running when the kill landed is the only one redone.

Deadline: when LOCKDRESS_NIGHT_DEADLINE_EPOCH (Unix seconds) has passed, `entry` and `tirion` steps record
{"skipped": "deadline"} in the ledger instead of working, so the run still reaches the report, verify and heartbeat.

`tirion` runs headless Tirion once (fresh rewrite of one corpus migration) into runs/<name>/tirion/i<N>/<slug>.py,
never into corpus/. A Tirion/API failure or timeout is recorded as `tirion_unavailable` and the step still succeeds.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from . import db as D
from .ledger import Ledger

PREFIX = "ldnight"
REWRITES = ("tirion", "reference")
DEADLINE_ENV = "LOCKDRESS_NIGHT_DEADLINE_EPOCH"
TIRION_SCRIPT = D.ROOT / "scripts" / "tirion-deepseek.sh"
TIRION_TIMEOUT_S = 400


def deadline_passed(now: float | None = None) -> bool:
    raw = os.environ.get(DEADLINE_ENV, "").strip()
    if not raw:
        return False
    return (time.time() if now is None else now) >= float(raw)


def _cfg(scale: str) -> D.Config:
    return D.Config(template=D.TEMPLATES[scale][0], prefix=PREFIX)


def entry_key(slug: str, scale: str, rewrites: str, it: int) -> str:
    return f"night|entry|{slug}|{scale}|{rewrites}|i{it}"


def crash_key(slug: str, scale: str, rewrites: str) -> str:
    return f"night|crash|{slug}|{scale}|{rewrites}"


def tirion_key(slug: str, scale: str, it: int) -> str:
    return f"night|tirion|{slug}|{scale}|i{it}"


def _deadline_skip(ledger: Ledger, k: str, **meta: Any) -> dict[str, Any] | None:
    """Finished steps keep their result; an unstarted step after the deadline is recorded as skipped."""
    if ledger.done(k) is not None or not deadline_passed():
        return None
    ledger.append({"key": k, "status": "done", "result": {"skipped": "deadline", **meta}})
    return {"key": k, "ran": False, "skipped": "deadline"}


def do_entry(ledger: Ledger, out: Path, corpus_dir: Path, slug: str, it: int, scale: str, profiles: list[str],
             rewrites: str) -> dict[str, Any]:
    from .corpus import entries, run_entry
    from .rehearse import LoadOpts
    cfg = _cfg(scale)
    k = entry_key(slug, scale, rewrites, it)
    if (skip := _deadline_skip(ledger, k, slug=slug, iteration=it)) is not None:
        return skip

    def fn() -> dict[str, Any]:
        es = entries(corpus_dir, [slug])
        if not es:
            raise SystemExit(f"unknown corpus slug {slug}")
        t0 = time.monotonic()
        res = run_entry(cfg, es[0], out / f"i{it}", LoadOpts(rows=D.TEMPLATES[scale][1], profiles=profiles), rewrites)
        return {**res, "iteration": it, "scale": scale, "seconds": round(time.monotonic() - t0, 1)}

    result, ran = ledger.run(k, fn)
    if "skipped" in result:
        return {"key": k, "ran": False, "skipped": result["skipped"]}
    return {"key": k, "ran": ran, "ok": result["ok"]}


def parse_tirion_log(p: Path) -> dict[str, Any]:
    """run_outcome status + token/cost totals from a Tirion --format jsonl stream (missing fields stay None)."""
    out: dict[str, Any] = {"outcome": None, "input_tokens": None, "output_tokens": None, "est_usd": None,
                           "model": None, "tool_calls": 0}
    if not p.exists():
        return out
    for line in p.read_text(errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t, d = ev.get("type"), ev.get("data") or {}
        if t == "stream_header":
            out["model"] = d.get("model")
        elif t == "tool_call_completed":
            out["tool_calls"] += 1
        elif t == "run_outcome":
            out["outcome"] = (d.get("outcome") or {}).get("status")
        elif t == "session_usage":
            c = d.get("cost") or {}
            out["input_tokens"], out["output_tokens"] = c.get("input_tokens"), c.get("output_tokens")
            if c.get("estimated_usd_micros") is not None:
                out["est_usd"] = c["estimated_usd_micros"] / 1e6
    return out


def call_tirion(slug: str, candidate: Path, logdir: Path) -> dict[str, Any]:
    """One headless Tirion run (scripts/tirion-deepseek.sh, key loaded inside the script, never here)."""
    logdir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "LOCKDRESS_TIRION_OUT": str(candidate), "LOCKDRESS_TIRION_LOGDIR": str(logdir)}
    p = subprocess.run([str(TIRION_SCRIPT), slug], capture_output=True, text=True, timeout=TIRION_TIMEOUT_S,
                       env=env, check=False)
    (logdir / f"{slug}.runner.txt").write_text(p.stdout + p.stderr[-2000:])
    return {"rc": p.returncode, **parse_tirion_log(logdir / f"{slug}.jsonl")}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def do_tirion(ledger: Ledger, out: Path, corpus_dir: Path, slug: str, it: int, scale: str, profiles: list[str],
              caller=call_tirion, verifier_factory=None) -> dict[str, Any]:
    """Fresh Tirion rewrite of `slug`, diagnosed against the accepted corpus/<slug>/tirion_rewrite.py: identical,
    or different and then verified (lint + two clones + load runs under every profile). Never raises for a
    Tirion, API or verifier failure: that is recorded and the night goes on."""
    k = tirion_key(slug, scale, it)
    if (skip := _deadline_skip(ledger, k, slug=slug, iteration=it)) is not None:
        return skip
    d = out / "tirion" / f"i{it}"
    candidate = d / f"{slug}.py"
    accepted = corpus_dir / slug / "tirion_rewrite.py"

    def fn() -> dict[str, Any]:
        t0 = time.monotonic()
        res: dict[str, Any] = {"slug": slug, "iteration": it, "scale": scale, "candidate": None}
        d.mkdir(parents=True, exist_ok=True)
        candidate.unlink(missing_ok=True)  # a resumed step must not read the previous attempt's file
        try:
            res |= caller(slug, candidate, d / "log")
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            res |= {"status": "tirion_unavailable", "error": f"{type(e).__name__}: {str(e)[-300:]}"}
            return res | {"seconds": round(time.monotonic() - t0, 1)}
        if res.get("outcome") != "completed":
            res["status"] = "tirion_unavailable"
        elif not candidate.exists():
            res["status"] = "no_change"
        else:
            res |= {"status": "candidate", "candidate": str(candidate.relative_to(out)), "candidate_sha256": _sha(candidate)}
            same = accepted.exists() and candidate.read_bytes() == accepted.read_bytes()
            res["diagnose"] = "identical" if same else "different"
            if not same:
                res["verify"] = _verify_candidate(corpus_dir, slug, candidate, d / f"verify-{slug}", scale, profiles,
                                                  verifier_factory)
        return res | {"seconds": round(time.monotonic() - t0, 1)}

    result, ran = ledger.run(k, fn)
    if "skipped" in result:
        return {"key": k, "ran": False, "skipped": result["skipped"]}
    return {"key": k, "ran": ran, "tirion": result["status"], "diagnose": result.get("diagnose"),
            "verify_ok": (result.get("verify") or {}).get("ok")}


def _verify_candidate(corpus_dir: Path, slug: str, candidate: Path, work: Path, scale: str, profiles: list[str],
                      verifier_factory) -> dict[str, Any]:
    if verifier_factory is None:
        from .prflow import lane_verifier as verifier_factory
    try:
        work.mkdir(parents=True, exist_ok=True)
        return verifier_factory(_cfg(scale), corpus_dir / slug / "migration.py", work, profiles)(candidate)
    except Exception as e:  # noqa: BLE001 - a candidate that breaks the verifier is a rejected candidate, not a dead night
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[-300:]}"}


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


def heartbeat_key(label: str) -> str:
    return f"night|heartbeat|{label}"


def do_heartbeat(ledger: Ledger, repo: Path, branch: str, name: str, run_dir: Path, label: str,
                 beat=None) -> dict[str, Any]:
    """Ledger-guarded heartbeat: Omega re-invokes finished tool steps on resume, and a heartbeat that is already
    `done` must not commit + push again. A failed push is still `done` (the next heartbeat pushes the backlog)."""
    if beat is None:
        from .heartbeat import safe_heartbeat as beat
    k = heartbeat_key(label)
    result, ran = ledger.run(k, lambda: beat(repo, branch, name, run_dir, label))
    return {**result, "key": k, "ran": ran}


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
    for name in ("entry", "crash", "tirion"):
        s = sub.add_parser(name)
        s.add_argument("--ledger", type=Path, required=True)
        s.add_argument("--out", type=Path, required=True)
        s.add_argument("--corpus", type=Path, default=D.ROOT / "corpus")
        s.add_argument("--slug", required=True)
        s.add_argument("--scale", default="1m", choices=sorted(D.TEMPLATES))
        s.add_argument("--rewrites", default="tirion", choices=REWRITES)
        if name in ("entry", "tirion"):
            s.add_argument("--iter", type=int, default=1)
            s.add_argument("--profiles", default="oltp,longread,idle")
        else:
            s.add_argument("--modes", default="client-check,postmaster")
            s.add_argument("--pg-ctl", default="scripts/pg.sh pg_ctl")
    sub.add_parser("sweep")
    h = sub.add_parser("heartbeat")
    h.add_argument("--branch", required=True)
    h.add_argument("--name", required=True)
    h.add_argument("--run-dir", type=Path, required=True)
    h.add_argument("--label", default="beat")
    h.add_argument("--ledger", type=Path, required=True)
    r = sub.add_parser("report")
    r.add_argument("--ledger", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    from .paths import safe_path
    if args.cmd == "sweep":
        print(json.dumps({"swept_clones": sweep()}))
        return
    if args.cmd == "heartbeat":
        print(json.dumps(do_heartbeat(Ledger(safe_path(args.ledger)), D.ROOT, args.branch, args.name,
                                      safe_path(args.run_dir), args.label)))
        return
    led, out = Ledger(safe_path(args.ledger)), safe_path(args.out)
    if args.cmd == "report":
        from .morning import write_report
        print(json.dumps({"report": str(write_report(led.records(), out))}))
        return
    corpus_dir = safe_path(args.corpus)
    if args.cmd in ("entry", "tirion"):
        prof = [p for p in args.profiles.split(",") if p]
        res = (do_entry(led, out, corpus_dir, args.slug, args.iter, args.scale, prof, args.rewrites)
               if args.cmd == "entry" else do_tirion(led, out, corpus_dir, args.slug, args.iter, args.scale, prof))
    else:
        import shlex
        from .cli import _checked_cmd
        res = do_crash(led, out, corpus_dir, args.slug, args.scale, args.rewrites,
                       [m for m in args.modes.split(",") if m], _checked_cmd(shlex.split(args.pg_ctl)))
    print(json.dumps(res))


if __name__ == "__main__":
    main()
