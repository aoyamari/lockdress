"""Dry run of the overnight pipeline with one kill -9 in the middle, then resume, audit and calibration.

  .venv/bin/python scripts/night_drill.py --name 2026-12-19-dry [--kill-after 5] [--iterations 1] [--scale 1m]

Kills node orchestrator/night.mjs (and with it every step process: PR_SET_PDEATHSIG) a few seconds into the
entry step after `--kill-after` finished entries, checks what the kill left behind, reruns with the same name,
and writes runs/<name>/drill.json: kill point, orphans, repeated steps, per-step seconds and how many iterations
fit a 6.5 h night of real work (no sleeps).
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lockdress_py import db as D  # noqa: E402
from lockdress_py.ledger import Ledger, audit  # noqa: E402
from lockdress_py.trial import orphan_processes  # noqa: E402

NIGHT_S = 6.5 * 3600


def records(p: Path):
    return Ledger(p).records() if p.exists() else []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--kill-after", type=int, default=5)
    ap.add_argument("--iterations", default="1")
    ap.add_argument("--scale", default="1m")
    ap.add_argument("--rewrites", default="tirion")
    a = ap.parse_args()
    out = ROOT / "runs" / a.name
    led = out / "ledger.jsonl"
    cmd = ["node", str(ROOT / "orchestrator/night.mjs"), "--name", a.name, "--iterations", a.iterations,
           "--scale", a.scale, "--rewrites", a.rewrites]
    env = {**os.environ, "HOME": str(ROOT / "runs/plug/home"),
           "LOCKDRESS_PG_ENV": os.environ.get("LOCKDRESS_PG_ENV", str(Path.home() / ".config/lockdress/pg.env"))}
    (ROOT / "runs/plug/home").mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=open(out.parent / f"{a.name}.err", "w")
                         if out.parent.exists() else subprocess.DEVNULL)
    target = None
    while p.poll() is None:
        recs = records(led)
        done = sum(r["status"] == "done" and r["key"].startswith("night|entry|") for r in recs)
        if done >= a.kill_after and recs and recs[-1]["status"] == "started" and recs[-1]["key"].startswith("night|entry|"):
            target = recs[-1]["key"]
            break
        time.sleep(0.2)
    if target is None:
        print("pipeline ended before the kill point", file=sys.stderr)
        return 1
    time.sleep(8)  # mid step: pgbench + alembic + sampler alive
    os.kill(p.pid, signal.SIGKILL)
    p.wait()
    t_kill = time.monotonic() - t0
    time.sleep(1.5)
    cfg = D.Config(prefix="ldnight")
    left = {"clones": [c for c in D.list_clones(cfg) if c.startswith("ldnight")], "processes": orphan_processes()}
    rc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True).returncode
    total = time.monotonic() - t0
    recs = records(led)
    au = audit(recs)
    starts = {}
    secs = {}
    for r in recs:
        if r["status"] == "started":
            starts[r["key"]] = r["ts"]
        elif r["status"] == "done" and r["key"] in starts:
            secs[r["key"]] = round(r["ts"] - starts[r["key"]], 1)
    entry_s = [v for k, v in secs.items() if k.startswith("night|entry|")]
    crash_s = sum(v for k, v in secs.items() if k.startswith("night|crash|"))
    n_iter = len({k.rsplit("|", 1)[-1] for k in secs if k.startswith("night|entry|")}) or 1
    per_iter = sum(entry_s) / n_iter
    fit = int((NIGHT_S - crash_s) // per_iter) if per_iter else 0
    res = {
        "killed_at_step": target, "killed_after_s": round(t_kill, 1), "rerun_rc": rc,
        "left_after_kill": left,
        "orphans_at_end": {"clones": [c for c in D.list_clones(cfg) if c.startswith("ldnight")],
                           "processes": orphan_processes()},
        "repeated_completed_steps": au["repeated_completed_steps"], "interrupted_then_rerun": au["interrupted_then_rerun"],
        "skipped_reinvocations": au["skipped_reinvocations"], "keys_done": au["keys_done"],
        "wall_s": round(total, 1), "step_seconds": dict(sorted(secs.items())),
        "calibration": {"iterations_measured": n_iter, "entries_per_iteration": len(entry_s) // n_iter,
                        "iteration_work_s": round(per_iter, 1),
                        "crash_step_s": round(crash_s, 1),
                        "iterations_for_6_5h": fit, "work_s_at_that_count": round(fit * per_iter + crash_s, 1)},
        "morning_report": str(out / "morning-report.md") if (out / "morning-report.md").exists() else None,
    }
    (out / "drill.json").write_text(json.dumps(res, indent=2))
    print(json.dumps({k: v for k, v in res.items() if k != "step_seconds"}, indent=2))
    ok = rc == 0 and not res["repeated_completed_steps"] and not res["orphans_at_end"]["clones"] \
        and not res["orphans_at_end"]["processes"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
