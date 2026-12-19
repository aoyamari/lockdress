"""Active Sonar fix lane for a Lockdress PR.

Gate source of truth: the SonarCloud GitHub check-run on the PR's *head SHA* (fail-closed: missing, stale, neutral,
cancelled or timed out = not passed). The CI job status is never read: the scan job can be green while the gate is red.
Issue source: SonarCloud `api/project_pull_requests/list` (analysis must be of the head SHA) + `api/issues/search`
and `api/hotspots/search` for that pull request.

Loop (max 2 fix rounds): gate red -> PR issues -> headless Tirion patch -> Lockdress re-verifies the patched migration
(lint + two-clone verify + load runs) -> fast-forward push -> wait for the check-run of the new head SHA.
Anything else ends in `needs-human`.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from .db import ROOT
from .ledger import Ledger
from .publisher import GH, PublishError, blob_at, git

CHECK_NAME = "SonarCloud Code Analysis"
MAX_ROUNDS = 2


class Checks(Protocol):
    def check_run(self, sha: str) -> dict[str, Any] | None: ...
    def pr_head(self, number: int) -> str: ...


class Sonar(Protocol):
    def pr_analysis_sha(self, number: int) -> str | None: ...
    def pr_issues(self, number: int) -> list[dict[str, Any]]: ...


SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
PROJECT_RE = re.compile(r"^[\w.:-]+$")


class GhChecks:
    def __init__(self, repo: str, check_name: str = CHECK_NAME):
        if not REPO_RE.match(repo):
            raise PublishError(f"bad repo {repo!r}")
        self.repo, self.check_name = repo, check_name

    def _api(self, path: str) -> Any:
        p = subprocess.run([GH, "api", path], capture_output=True, text=True, timeout=60, check=False)
        if p.returncode != 0:
            raise PublishError(f"gh api {path}: {p.stderr.strip()[:200]}")
        return json.loads(p.stdout)

    def check_run(self, sha: str) -> dict[str, Any] | None:
        if not SHA_RE.match(sha):
            raise PublishError(f"bad sha {sha!r}")
        runs = self._api(f"repos/{self.repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
        mine = [r for r in runs if r["name"] == self.check_name and r["head_sha"] == sha]
        if not mine:
            return None
        r = max(mine, key=lambda x: x.get("started_at") or "")
        return {"status": r["status"], "conclusion": r.get("conclusion"), "title": (r.get("output") or {}).get("title"),
                "app": (r.get("app") or {}).get("slug"), "head_sha": r["head_sha"], "url": r.get("html_url")}

    def pr_head(self, number: int) -> str:
        return self._api(f"repos/{self.repo}/pulls/{number}")["head"]["sha"]


class SonarCloud:
    """SonarCloud Web API through scripts/sq.sh (token stays in its env file, never in argv or logs)."""

    def __init__(self, project: str, sq: Path = ROOT / "scripts" / "sq.sh"):
        if not PROJECT_RE.match(project):
            raise PublishError(f"bad project key {project!r}")
        self.project, self.sq = project, sq

    def get(self, path: str) -> Any:
        p = subprocess.run([str(self.sq), path], capture_output=True, text=True, timeout=60, check=False)
        body, _, status = p.stdout.rstrip().rpartition("\nHTTP ")
        if p.returncode != 0 or status.strip() != "200":
            raise PublishError(f"sonar {path.split('?')[0]}: HTTP {status.strip() or '?'}")
        return json.loads(body)

    def pr_analysis_sha(self, number: int) -> str | None:
        prs = self.get(f"api/project_pull_requests/list?project={self.project}")["pullRequests"]
        hit = next((p for p in prs if p["key"] == str(number)), None)
        return (hit or {}).get("commit", {}).get("sha")

    def pr_issues(self, number: int) -> list[dict[str, Any]]:
        iss = self.get(f"api/issues/search?componentKeys={self.project}&pullRequest={number}&resolved=false&ps=100")
        hot = self.get(f"api/hotspots/search?projectKey={self.project}&pullRequest={number}&status=TO_REVIEW&ps=100")
        out = [{"kind": i.get("type", "ISSUE"), "rule": i["rule"], "severity": i.get("severity"),
                "file": i["component"].split(":", 1)[-1], "line": i.get("line"), "message": i.get("message", "")}
               for i in iss.get("issues", [])]
        out += [{"kind": "SECURITY_HOTSPOT", "rule": h.get("ruleKey"), "severity": h.get("vulnerabilityProbability"),
                 "file": h["component"].split(":", 1)[-1], "line": h.get("line"), "message": h.get("message", "")}
                for h in hot.get("hotspots", [])]
        return sorted(out, key=lambda x: (x["file"], x["line"] or 0, x["rule"] or ""))


def gate_state(run: dict[str, Any] | None) -> str:
    """pass / fail / pending. Fail-closed: only a completed check-run with conclusion success passes."""
    if run is None or run.get("status") != "completed":
        return "pending"
    return "pass" if run.get("conclusion") == "success" else "fail"


def wait_gate(checks: Checks, sonar: Sonar, number: int, sha: str, timeout_s: float = 1200, poll_s: float = 15,
              sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Wait for the check-run on `sha` AND a Sonar PR analysis of that same sha. Timeout = fail (closed)."""
    waited = 0.0
    while True:
        run = checks.check_run(sha)
        st = gate_state(run)
        if st != "pending":
            analysed = sonar.pr_analysis_sha(number)
            if analysed == sha:
                return {"state": st, "sha": sha, "check_run": run, "waited_s": waited}
        if waited >= timeout_s:
            return {"state": "fail", "sha": sha, "check_run": run, "waited_s": waited,
                    "reason": "timed out waiting for the head-SHA check-run / analysis (fail-closed)"}
        sleep(poll_s)
        waited += poll_s


def issues_prompt(issues: list[dict[str, Any]], target: str) -> str:
    lines = [f"- {i['kind']} {i['rule']} ({i['severity']}) line {i['line']}: {i['message']}" for i in issues]
    return (f"SonarCloud reported these findings on {target} in a pull request:\n" + "\n".join(lines) +
            "\nFix every finding in migration.py without changing what the migration does: same SQL statements, "
            "same object names, same lock-avoidance logic (wait without a lock, lock_timeout + retry, CONCURRENTLY). "
            "Edit only migration.py. Do not run any command.")


def push_fix(repo: Path, branch: str, target: str, fixed: Path, message: str, remote: str = "origin") -> str:
    """Commit `fixed` at `target` on top of the remote branch tip and fast-forward push it. Returns the new sha."""
    git(repo, "fetch", "-q", remote, f"refs/heads/{branch}")
    tip = git(repo, "rev-parse", "FETCH_HEAD")
    wt = Path(tempfile.mkdtemp(prefix="ldfix-"))
    try:
        git(repo, "worktree", "add", "--detach", str(wt), tip)
        shutil.copyfile(fixed, wt / target)
        git(wt, "add", "-A")  # the throwaway worktree holds only this change
        if not git(wt, "status", "--porcelain"):
            raise PublishError("fixer produced no change")
        env = {"GIT_AUTHOR_NAME": "lockdress", "GIT_AUTHOR_EMAIL": "lockdress@users.noreply.github.com",
               "GIT_COMMITTER_NAME": "lockdress", "GIT_COMMITTER_EMAIL": "lockdress@users.noreply.github.com"}
        git(wt, "commit", "--no-verify", "--no-gpg-sign", "-q", "-m", message, env=env)
        new = git(wt, "rev-parse", "HEAD")
        git(repo, "push", "-q", remote, f"{new}:refs/heads/{branch}")  # fast-forward only (no --force)
        return new
    finally:
        git(repo, "worktree", "remove", "--force", str(wt), check=False)
        shutil.rmtree(wt, ignore_errors=True)


def run_lane(repo: Path, checks: Checks, sonar: Sonar, ledger: Ledger, number: int, branch: str, target: str,
             replay: str, fixer: Callable[[Path, str, Path], bool], verifier: Callable[[Path], dict[str, Any]],
             work: Path, remote: str = "origin", max_rounds: int = MAX_ROUNDS,
             wait: Callable[..., dict[str, Any]] = wait_gate) -> dict[str, Any]:
    """fixer(current_file, prompt, out_file) -> produced?  verifier(file) -> {"ok": bool, ...}."""
    k = f"sonar|{number}|{replay}"
    rounds: list[dict[str, Any]] = []
    sha = checks.pr_head(number)
    for rnd in range(max_rounds + 1):
        g = wait(checks, sonar, number, sha)
        ledger.append({"key": k, "status": "gate", "result": {"round": rnd, "sha": sha, "state": g["state"],
                       "conclusion": (g.get("check_run") or {}).get("conclusion"), "reason": g.get("reason")}})
        rec: dict[str, Any] = {"round": rnd, "sha": sha, "gate": g["state"],
                               "check_run_title": (g.get("check_run") or {}).get("title")}
        rounds.append(rec)
        if g["state"] == "pass":
            res = {"state": "pass", "rounds": rounds, "head_sha": sha}
            ledger.append({"key": k, "status": "done", "result": res})
            return res
        if g.get("reason") or rnd == max_rounds:
            break
        issues = sonar.pr_issues(number)
        rec["issues"] = issues
        outside = [i for i in issues if i["file"] != target]
        if not issues or outside:
            rec["stop"] = "no PR issues to fix" if not issues else f"{len(outside)} finding(s) outside {target}"
            break
        cur = work / f"round{rnd + 1}_in.py"
        git(repo, "fetch", "-q", remote, f"refs/heads/{branch}")
        cur.parent.mkdir(parents=True, exist_ok=True)
        cur.write_bytes(blob_at(repo, git(repo, "rev-parse", "FETCH_HEAD"), target))
        out = work / f"round{rnd + 1}_out.py"
        if not fixer(cur, issues_prompt(issues, target), out):
            rec["stop"] = "fixer produced no patch"
            break
        ver = verifier(out)
        rec["verify"] = ver
        if not ver.get("ok"):
            rec["stop"] = "Lockdress verifier rejected the Sonar fix"
            break
        sha = push_fix(repo, branch, target, out,
                       f"lockdress: Sonar fix round {rnd + 1}\n\nSonar-Fix-Round: {rnd + 1}\nReplay-Key: {replay}\n", remote)
        ledger.append({"key": k, "status": "pushed", "result": {"round": rnd + 1, "sha": sha, "issues": len(issues)}})
    res = {"state": "needs-human", "rounds": rounds, "head_sha": sha,
           "reason": rounds[-1].get("stop") or rounds[-1].get("gate")}
    ledger.append({"key": k, "status": "done", "result": res})
    return res
