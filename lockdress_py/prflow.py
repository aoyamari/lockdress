"""CLI glue for `lockdress publish` and `lockdress sonar-lane` (real git/gh/Sonar/Tirion/Postgres wiring)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from . import db as D
from . import report as rpt
from .ledger import Ledger
from .lint import classify, lint_source
from .migrations import build_dir

FIX_SCRIPT = D.ROOT / "scripts" / "tirion-fix.sh"


def lane_verifier(cfg: D.Config, original: Path, work: Path, profiles: list[str]):
    """A Sonar fix is pushed only if the patched migration still lints safe, is identical to the original on two
    clones (schema + data) and stays within the wait criterion under every profile."""
    from .rehearse import LoadOpts, load_run, rows_of, verify_pair

    def verify(fixed: Path) -> dict[str, Any]:
        static = classify(lint_source(fixed.read_text()))
        tag = fixed.stem
        orig_dir = build_dir(original, work / f"{tag}_orig")
        fix_dir = build_dir(fixed, work / f"{tag}_fix")
        v = verify_pair(cfg, orig_dir, fix_dir, work / f"{tag}_verify")
        opts = LoadOpts(rows=rows_of(cfg.template), profiles=profiles)
        runs = [load_run(cfg, fix_dir, p, work / f"{tag}_load_{p}", opts) for p in profiles]
        ok = static == "safe" and v["identical"] and all(rpt.run_ok(r) for r in runs)
        return {"ok": ok, "static": static, "identical": v["identical"],
                "schema_diff": len(v["schema_diff"]), "data_diff": len(v["data_diff"]),
                "runs": [{"profile": r["profile"], "rc": r["rc"], "observed_ms": r["load"]["blocked_ms_observed"],
                          "max_wait_ms": r["load"]["max_wait_ms"]} for r in runs]}
    return verify


def tirion_fixer(cur: Path, prompt: str, out: Path) -> bool:
    pf = out.with_suffix(".prompt.txt")
    pf.write_text(prompt)
    tag = "sonarfix-" + out.stem.replace("_", "-")
    p = subprocess.run([str(FIX_SCRIPT), str(cur), str(pf), str(out), tag], capture_output=True, text=True,
                       timeout=400, check=False)
    (out.with_suffix(".tirion.txt")).write_text(p.stdout + p.stderr)
    return p.returncode == 0 and out.exists()


def cmd_publish(args) -> int:
    from .paths import safe_path
    from .publisher import GhForge, publish
    entry = json.loads(safe_path(args.entry).read_text())
    crash = json.loads(safe_path(args.crash).read_text()) if args.crash else None
    res = publish(safe_path(args.repo), GhForge(args.github), Ledger(safe_path(args.ledger)), entry,
                  safe_path(args.rewrite), args.target, args.base, crash=crash)
    print(json.dumps(res, indent=2))
    return 0 if res["action"] != "needs-human" else 1


def cmd_sonar_lane(args, cfg: D.Config) -> int:
    from .paths import safe_path
    from .sonar_lane import GhChecks, SonarCloud, run_lane
    work = safe_path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    profiles = [p for p in args.profiles.split(",") if p]
    res = run_lane(safe_path(args.repo), GhChecks(args.github), SonarCloud(args.project), Ledger(safe_path(args.ledger)),
                   args.pr, args.branch, args.target, args.replay, tirion_fixer,
                   lane_verifier(cfg, safe_path(args.original), work, profiles), work, max_rounds=args.max_rounds)
    (work / "lane.json").write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps({k: res[k] for k in ("state", "head_sha")} | {"rounds": len(res["rounds"])}, indent=2))
    return 0 if res["state"] == "pass" else 1
