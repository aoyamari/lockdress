"""Independent check of an overnight run, from its files alone: runs/<name>/{events.jsonl,ledger.jsonl}.

  python scripts/verify-run.py runs/<name> [--strict]      -> prints and writes runs/<name>/verify.json

Checks (targets are fixed here, before the run):
  - busy ratio  = sum(step ms) / wall clock (first `start` event to last event)          >= 0.95
  - largest gap between the end of one step and the start of the next (or from `start`)  < 120 s
  - duplicate `done` records for one ledger key                                           == 0
  - no sleep/timer call in orchestrator/*.mjs and lockdress_py/night.py                   == 0
Also reported: unique steps, injected crash steps, deadline skips, Tirion-in-the-loop outcomes and cost,
heartbeat pushes, and the git HEAD + corpus hashes recorded at start.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

MIN_BUSY_RATIO = 0.95
MAX_GAP_S = 120.0
SLEEP_RE = re.compile(r"\bsleep\b|\bsetTimeout\b|\bsetInterval\b")


def _jsonl(p: Path) -> list[dict[str, Any]]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a torn last line from a kill -9
    return out


def sleep_uses(root: Path) -> list[str]:
    files = sorted((root / "orchestrator").glob("*.mjs")) + [root / "lockdress_py" / "night.py"]
    hits = []
    for f in files:
        if not f.exists():
            continue
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if SLEEP_RE.search(line):
                hits.append(f"{f.relative_to(root)}:{i}")
    return hits


def timing(events: list[dict[str, Any]]) -> dict[str, Any]:
    starts = [e["ts"] for e in events if e.get("event") == "start"]
    # failed steps (rc != 0, then resumed by the supervisor) were work too: they count as busy time
    steps = [e for e in events if e.get("event") in ("step", "step_failed") and isinstance(e.get("ms"), (int, float))]
    if not starts or not events:
        return {"wall_seconds": 0.0, "step_seconds": 0.0, "busy_ratio": 0.0, "max_gap_seconds": None, "steps": 0}
    t0 = min(starts)
    t1 = max(e["ts"] for e in events)
    wall = max((t1 - t0) / 1000, 1e-9)
    busy = sum(e["ms"] for e in steps) / 1000
    spans = sorted((e["ts"] - e["ms"], e["ts"], e.get("key")) for e in steps)
    max_gap, at, cursor = 0.0, None, t0
    for s, end, key in spans:
        gap = (s - cursor) / 1000
        if gap > max_gap:
            max_gap, at = gap, key
        cursor = max(cursor, end)
    return {"wall_seconds": round(wall, 1), "step_seconds": round(busy, 1), "busy_ratio": round(busy / wall, 4),
            "max_gap_seconds": round(max_gap, 2), "max_gap_before": at, "steps": len(steps)}


def duplicate_done(records: list[dict[str, Any]]) -> list[str]:
    c = Counter(r["key"] for r in records if r.get("status") == "done")
    return sorted(k for k, n in c.items() if n > 1)


def tirion_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    done = [r["result"] for r in records if r.get("status") == "done" and r["key"].startswith("night|tirion|")]
    real = [t for t in done if "skipped" not in t]
    return {"steps": len(done), "skipped_deadline": len(done) - len(real),
            "status": dict(sorted(Counter(t.get("status") for t in real).items())),
            "diagnose": dict(sorted(Counter(t.get("diagnose") for t in real if t.get("diagnose")).items())),
            "verified_ok": sum(1 for t in real if (t.get("verify") or {}).get("ok")),
            "input_tokens": sum(t.get("input_tokens") or 0 for t in real),
            "output_tokens": sum(t.get("output_tokens") or 0 for t in real),
            "est_usd": round(sum(t.get("est_usd") or 0 for t in real), 6)}


def verify(run_dir: Path, root: Path) -> dict[str, Any]:
    events = _jsonl(run_dir / "events.jsonl")
    records = _jsonl(run_dir / "ledger.jsonl")
    t = timing(events)
    dups = duplicate_done(records)
    sleeps = sleep_uses(root)
    step_keys = [e.get("key") for e in events if e.get("event") == "step"]
    start = next((e for e in events if e.get("event") == "start"), {})
    beats = [e for e in events if e.get("event") == "heartbeat"]
    checks = {
        "busy_ratio": {"value": t["busy_ratio"], "target": f">= {MIN_BUSY_RATIO}", "ok": t["busy_ratio"] >= MIN_BUSY_RATIO},
        "max_gap_seconds": {"value": t["max_gap_seconds"], "target": f"< {MAX_GAP_S:g}",
                            "ok": t["max_gap_seconds"] is not None and t["max_gap_seconds"] < MAX_GAP_S},
        "duplicate_done_keys": {"value": len(dups), "keys": dups, "target": "== 0", "ok": not dups},
        "sleep_uses": {"value": len(sleeps), "where": sleeps, "target": "== 0", "ok": not sleeps},
    }
    return {
        "run": run_dir.name, "ok": all(c["ok"] for c in checks.values()), "checks": checks, "timing": t,
        "unique_steps": len(set(step_keys)), "step_events": len(step_keys),
        "starts": sum(1 for e in events if e.get("event") == "start"),
        "end_status": next((e.get("status") for e in reversed(events) if e.get("event") == "end"), None),
        "failed_steps": sum(1 for e in events if e.get("event") == "step_failed"),
        "supervisor_restarts": sum(1 for e in events if e.get("event") == "supervisor" and e.get("what") == "restart"),
        "injected_crash_steps": sum(1 for e in events if e.get("event") == "step" and e.get("injected_crash")),
        "deadline_skips": sum(1 for r in records if r.get("status") == "done"
                              and (r.get("result") or {}).get("skipped") == "deadline"),
        "tirion": tirion_summary(records),
        "heartbeats": {"attempts": len(beats), "pushed": sum(1 for b in beats if b.get("pushed")),
                       "replayed_labels": sorted(k for k, n in Counter(b.get("label") for b in beats).items() if n > 1),
                       "failed": sum(1 for b in beats if not b.get("pushed"))},
        "provenance": {"git_head": start.get("git_head"), "git_dirty": start.get("git_dirty"),
                       "corpus_files": len(start.get("corpus_sha256") or {}),
                       "tirion_rewrites": len(start.get("tirion_rewrite_sha256") or {})},
    }


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    ap = argparse.ArgumentParser(prog="verify-run")
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--strict", action="store_true", help="exit 1 when a check fails")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    from .paths import safe_path
    run_dir = safe_path(a.run_dir)
    root = root or Path(__file__).resolve().parent.parent
    res = verify(run_dir, root)
    (run_dir / "verify.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))
    # last line: one compact JSON record (orchestrator/night.mjs parses the last stdout line of every step)
    print(json.dumps({"key": "verify_run", "ran": True, "ok": res["ok"],
                      "failed": sorted(k for k, c in res["checks"].items() if not c["ok"])}))
    return 1 if a.strict and not res["ok"] else 0


if __name__ == "__main__":
    sys.exit(main())
