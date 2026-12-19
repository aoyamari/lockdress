"""make plug-test: run the Omega pipeline once uninterrupted (ref), once with kill -9 mid step + rerun (kill),
then prove: 0 completed steps repeated, 0 orphan processes / clones / backends, same stable result as ref."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUG = ROOT / "runs/plug"
PY = str(ROOT / ".venv/bin/python")
MIGS = [str(ROOT / "corpus" / m) for m in ("c01_index_plain", "c03_fk_validate")]
HOME = PLUG / "home"  # Omega keeps its store key under $HOME/.omega: keep it inside runs/
# HOME moves for Omega, so point the Postgres password file at the real one explicitly
ENV = {**os.environ, "HOME": str(HOME), "PYTHONPATH": str(ROOT),
       "LOCKDRESS_PG_ENV": os.environ.get("LOCKDRESS_PG_ENV", str(Path.home() / ".config/lockdress/pg.env"))}


def pipeline(name, **kw):
    return subprocess.Popen(["node", str(ROOT / "orchestrator/pipeline.mjs"), "--name", name, *MIGS],
                            cwd=ROOT, env=ENV, **kw)


def audit(name):
    out = subprocess.run([PY, "-m", "lockdress_py.trial", "audit", "--ledger", str(PLUG / name / "ledger.jsonl"),
                          "--out", str(PLUG / name)], cwd=ROOT, env=ENV, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def records(name):
    p = PLUG / name / "ledger.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def main():
    for n in ("ref", "kill"):
        shutil.rmtree(PLUG / n, ignore_errors=True)
    HOME.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    assert pipeline("ref").wait(600) == 0, "reference run failed"
    ref = audit("ref")
    t_ref = time.monotonic() - t0

    p = pipeline("kill", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    target = None
    for _ in range(3000):  # wait until the 2nd trial's load step has started (>= 4 steps already done)
        recs = records("kill")
        done = sum(r["status"] == "done" for r in recs)
        if recs and done >= 4 and recs[-1]["status"] == "started" and recs[-1]["key"].endswith("|load"):
            target = recs[-1]["key"]
            break
        time.sleep(0.1)
    assert target, "never reached a load step to kill"
    time.sleep(3.0)  # mid load: pgbench + alembic + sampler alive
    os.kill(p.pid, signal.SIGKILL)
    p.wait()
    time.sleep(1.5)
    after_kill = audit("kill")  # before the rerun: what did the kill leave behind?
    assert pipeline("kill").wait(600) == 0, "rerun failed"
    final = audit("kill")
    events = [json.loads(x) for x in (PLUG / "kill/events.jsonl").read_text().splitlines()]
    swept = [e["sweep"]["swept_clones"] for e in events if e["event"] == "start"]

    checks = {
        "killed_mid_step": target,
        "kill_left_clones_before_rerun": after_kill["orphan_clones"],
        "kill_left_processes_after_1.5s": after_kill["orphan_processes"],
        "sweep_at_restart_dropped": swept[-1] if swept else [],
        "repeated_completed_steps": final["repeated_completed_steps"],
        "interrupted_then_rerun": final["interrupted_then_rerun"],
        "skipped_reinvocations": final["skipped_reinvocations"],
        "orphan_clones": final["orphan_clones"],
        "orphan_processes": final["orphan_processes"],
        "orphan_backends": final["orphan_backends"],
        "keys_done": [ref["keys_done"], final["keys_done"]],
        "stable_equal_to_ref": final["stable"] == ref["stable"],
        "ref_seconds": round(t_ref, 1),
    }
    ok = (not final["repeated_completed_steps"] and not final["orphan_clones"] and not final["orphan_processes"]
          and not final["orphan_backends"] and final["stable"] == ref["stable"] and final["keys_done"] == ref["keys_done"])
    checks["verdict"] = "PASS" if ok else "FAIL"
    (PLUG / "plug-test.json").write_text(json.dumps({"checks": checks, "ref_stable": ref["stable"],
                                                     "kill_stable": final["stable"]}, indent=2))
    print(json.dumps(checks, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
