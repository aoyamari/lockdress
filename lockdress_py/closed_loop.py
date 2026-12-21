"""Scoped operations for the two Omega agents. Only the c02 sample PR is writable."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from . import db
from .corpus import entries, run_entry
from .ledger import Ledger
from .night import call_tirion
from .paths import safe_path
from .prflow import lane_verifier, tirion_fixer
from .publisher import GhForge, blob_at, git, publish
from .rehearse import LoadOpts
from .sonar_lane import GhChecks, SonarCloud, gate_state, run_lane

REPO = "aoyamari/lockdress"
SLUG = "c02_unique_index_sql"
ORIGINAL = db.ROOT / "corpus" / SLUG / "migration.py"
TARGET = f"examples/target_app/versions/{SLUG}.py"
PROFILES = ["oltp", "longread", "idle"]


def config():
    return db.Config(template=db.TEMPLATES["1m"][0], prefix="ld_loop")


def save(path: Path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def generate(candidate):
    candidate.unlink(missing_ok=True)
    usage = call_tirion(SLUG, candidate, candidate.parent / "log")
    if usage.get("outcome") != "completed" or usage.get("rc") != 0 or not candidate.is_file():
        raise ValueError("Tirion did not complete a rewrite")
    return {**usage, "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()}


def measurable(run):
    load = run["load"]
    return (load["samples"] > 0 and load["txns"] > 0 and not load["sampler_errors"]
            and not run.get("holder_error"))


def publisher(out: Path, ledger: Ledger):
    base = git(db.ROOT, "rev-parse", "origin/main")
    source = ORIGINAL.read_bytes()
    if blob_at(db.ROOT, base, TARGET) != source:
        raise ValueError("target differs from the corpus original")
    stage = out / "candidate"
    stage.mkdir(exist_ok=True)
    (stage / "migration.py").write_bytes(source)
    candidate = stage / "tirion_rewrite.py"
    usage, _ = ledger.run("loop|tirion", lambda: generate(candidate))
    if hashlib.sha256(candidate.read_bytes()).hexdigest() != usage["sha256"]:
        raise ValueError("candidate changed after generation")
    spec = {**entries(db.ROOT / "corpus", [SLUG])[0], "dir": stage}
    opts = LoadOpts(rows=1_000_000, profiles=PROFILES)
    entry, _ = ledger.run("loop|verify", lambda: run_entry(config(), spec, out / "pg", opts, "tirion"))
    runs = entry.get("rewrite", [])
    if not entry["ok"] or entry.get("rewrite_static") != "safe" or not entry["verify"]["identical"]:
        raise ValueError("rewrite rejected")
    if [r["profile"] for r in runs] != PROFILES or not all(map(measurable, runs)):
        raise ValueError("missing traffic or incomplete measurement")
    if hashlib.sha256(candidate.read_bytes()).hexdigest() != usage["sha256"]:
        raise ValueError("candidate changed during verification")
    pr, _ = ledger.run("loop|publish", lambda: publish(db.ROOT, GhForge(REPO), ledger, entry, candidate, TARGET))
    ticket = {"pr": pr["pr"], "branch": pr["branch"], "url": pr["url"], "replay": pr["replay_key"],
              "sha": pr["commit"], "verified": True, "base": base, "candidate_sha256": usage["sha256"]}
    save(out / "handoff.json", ticket)
    return ticket


def watcher(out: Path, ledger: Ledger, number: int):
    ticket = json.loads((out / "handoff.json").read_text())
    checks, sonar = GhChecks(REPO), SonarCloud("aoyamari_lockdress")
    if number != ticket["pr"] or checks.pr_head(number) != ticket["sha"]:
        raise ValueError("handoff no longer matches the PR head")
    lane = run_lane(db.ROOT, checks, sonar, ledger, number, ticket["branch"], TARGET, ticket["replay"],
                    tirion_fixer, lane_verifier(config(), ORIGINAL, out / "fix-pg", PROFILES), out / "fix")
    sha = lane["head_sha"]
    check = checks.check_run(sha)
    analysis = sonar.pr_analysis_sha(number)
    if (gate_state(check) != "pass" or check["app"] != "sonarqubecloud" or analysis != sha
            or checks.pr_head(number) != sha):
        lane["state"] = "needs-human"
    save(out / "lane.json", {**lane, "check": check, "analysis_sha": analysis})
    state = lane["state"]
    fixes = len(lane["rounds"]) - 1
    (out / "report.md").write_text(
        f"# Lockdress · short closed loop · {SLUG}\n\n"
        f"Publisher: fresh Tirion rewrite, PostgreSQL 16 / 1M rows, two clones, three traffic profiles. "
        f"[PR #{number}]({ticket['url']}) at `{ticket['sha']}`.\n\n"
        f"Watcher: SonarQube **{state}** on `{sha}`. Fix rounds: {fixes}. "
        "No automatic merge. See ledger.jsonl, handoff.json and lane.json.\n")
    return {"pr": number, "state": state, "sha": sha, "fixes": fixes}


def main(name, role, *args):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-closed-loop(?:-[a-z0-9]+)?", name):
        raise ValueError("invalid run name")
    out = safe_path(db.ROOT / "runs" / name)
    if out != db.ROOT / "runs" / name:
        raise ValueError("run directory must not be a symlink")
    ledger = Ledger(out / "ledger.jsonl")
    result = publisher(out, ledger) if role == "publisher" else watcher(out, ledger, int(args[0]))
    print(json.dumps(result))


if __name__ == "__main__":
    db.set_pdeathsig()
    main(*sys.argv[1:])
