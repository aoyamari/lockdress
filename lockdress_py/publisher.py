"""PR publisher: one verified rewrite -> one deterministic branch + one PR, safe to kill -9 at any point.

  branch      lockdress/<slug>-<short base sha>
  replay key  sha256(slug, base sha, original bytes, rewrite bytes)[:16], written as a `Replay-Key:` trailer in the
              commit message and the PR body
  commit      author/committer and dates pinned to the base commit, so a rerun builds the *same* commit sha

Every run reconciles with the remote before acting: an open PR carrying the trailer is reused, a remote branch
that already contains the deterministic commit is not pushed again, and a remote branch with foreign content
stops the run (`needs-human`, never a force push). Each step is a ledger record (fsync), so a morning report
can be built from the ledger alone.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from . import corpus as C
from . import report as rpt
from .ledger import Ledger

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,62}$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,200}$")
CRASH_ENV = "LOCKDRESS_PUBLISH_CRASH_AT"  # test hook: kill -9 ourselves right after the named step


class PublishError(RuntimeError):
    pass


def _exe(name: str) -> str:
    """Absolute path of a required tool, resolved once (never a bare name for subprocess)."""
    return shutil.which(name) or f"/usr/bin/{name}"


GIT = _exe("git")
GH = _exe("gh")


def git(repo: Path, *args: str, env: dict[str, str] | None = None, check: bool = True) -> str:
    p = subprocess.run([GIT, "-C", str(repo), *args], capture_output=True, text=True, timeout=120,
                       env={**os.environ, **(env or {})}, check=False)
    if check and p.returncode != 0:
        raise PublishError(f"git {args[0]} failed: {p.stderr.strip()[:300]}")
    return p.stdout.strip()


def _crash_point(name: str) -> None:
    if os.environ.get(CRASH_ENV) == name:
        os.kill(os.getpid(), signal.SIGKILL)


def blob_at(repo: Path, rev: str, path: str) -> bytes:
    """Bytes of `rev:path` (b"" when absent). The object name goes through stdin, never argv."""
    p = subprocess.run([GIT, "-C", str(repo), "cat-file", "--batch"], input=f"{rev}:{path}\n".encode(),
                       capture_output=True, timeout=60, check=False)
    header, _, rest = p.stdout.partition(b"\n")
    if p.returncode != 0 or header.endswith(b" missing") or not header:
        return b""
    size = int(header.split()[2])
    return rest[:size]


def replay_key(slug: str, base_sha: str, original: bytes, rewrite: bytes) -> str:
    h = hashlib.sha256()
    for part in (slug.encode(), base_sha.encode(), hashlib.sha256(original).digest(), hashlib.sha256(rewrite).digest()):
        h.update(part + b"\0")
    return h.hexdigest()[:16]


def branch_name(slug: str, base_sha: str) -> str:
    if not SLUG_RE.match(slug):
        raise PublishError(f"bad slug {slug!r}")
    return f"lockdress/{slug.replace('_', '-')}-{base_sha[:7]}"


class Forge(Protocol):
    def open_prs(self) -> list[dict[str, Any]]: ...
    def create_pr(self, base: str, head: str, title: str, body: str) -> dict[str, Any]: ...


class GhForge:
    """GitHub through the `gh` CLI (its own auth; no token passes through lockdress)."""

    def __init__(self, repo: str):
        if not re.match(r"^[\w.-]+/[\w.-]+$", repo):
            raise PublishError(f"bad repo {repo!r}")
        self.repo = repo

    def _gh(self, *args: str) -> str:
        p = subprocess.run([GH, *args, "-R", self.repo], capture_output=True, text=True, timeout=120, check=False)
        if p.returncode != 0:
            raise PublishError(f"gh {args[0]} {args[1]} failed: {p.stderr.strip()[:300]}")
        return p.stdout

    def open_prs(self) -> list[dict[str, Any]]:
        return json.loads(self._gh("pr", "list", "--state", "open", "--limit", "200",
                                   "--json", "number,url,headRefName,headRefOid,body"))

    def create_pr(self, base: str, head: str, title: str, body: str) -> dict[str, Any]:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(body)
        try:
            url = self._gh("pr", "create", "--base", base, "--head", head, "--title", title, "--body-file", f.name).strip()
        finally:
            os.unlink(f.name)
        return {"number": int(url.rstrip("/").rsplit("/", 1)[-1]), "url": url}


@dataclass
class Plan:
    slug: str
    base_ref: str
    base_sha: str
    target_path: str
    branch: str
    key: str
    title: str
    body: str
    message: str


def _fmt_runs(runs: list[dict[str, Any]] | None, profiles: list[str]) -> tuple[str, str, str]:
    """(strong lock modes, observed wait ms per profile (worst run), max wait ms per profile (worst run))."""
    if not runs:
        return "-", "-", "-"
    modes = sorted({m.split(" ", 1)[1] for r in runs for m in r["load"].get("strong_locks", [])})
    obs, mw = [], []
    for p in profiles:
        rs = [r for r in runs if r["profile"] == p]
        if rs:
            obs.append(f"{p} {max(C._observed(r) for r in rs):g}")
            mw.append(f"{p} {max(r['load']['max_wait_ms'] for r in rs):g}")
    return ", ".join(modes) or "none", " · ".join(obs), " · ".join(mw)


def evidence_table(entry: dict[str, Any], crash: dict[str, Any] | None = None) -> str:
    """Deterministic Markdown evidence: every number comes from the corpus entry (and crash report) JSON."""
    profiles = sorted({r["profile"] for r in entry["original"]}, key=lambda p: ("oltp", "longread", "idle").index(p)
                      if p in ("oltp", "longread", "idle") else 9)
    reps = entry.get("repeat", 1)
    om, oo, ow = _fmt_runs(entry["original"], profiles)
    rm, ro, rw = _fmt_runs(entry.get("rewrite"), profiles)
    v = entry.get("verify") or {}
    sq = entry.get("squawk") or {}
    sq_orig = ", ".join(sq.get("hazard_rules", [])) or ("clean" if sq.get("available") else "n/a")
    rw_static = entry.get("rewrite_static", "-")
    crash_cell = "not run"
    if crash:
        modes = crash.get("crashes", [])
        conv = sum(1 for c in modes if c.get("recovery", {}).get("converged"))
        crash_cell = (f"{conv}/{len(modes)} crash modes converged ({', '.join(c['mode'] for c in modes)}); "
                      f"verdict {crash.get('verdict', '-')}")
    rows = [
        ("strong lock modes taken (sampled)", om, rm),
        (f"observed traffic wait ms, worst of {reps} run(s)", oo, ro),
        ("max single-query wait ms", ow, rw),
        ("coarse blocked ms (Day 1 metric, worst run)", C._coarse(entry["original"]), C._coarse(entry.get("rewrite"))),
        ("alembic rc (all runs)", ",".join(sorted({str(r["rc"]) for r in entry["original"]})),
         ",".join(sorted({str(r["rc"]) for r in entry.get("rewrite") or []})) or "-"),
        ("2-clone schema diff / data diff", "-", f"{len(v.get('schema_diff', []))} / {len(v.get('data_diff', []))}"
         if v else "-"),
        ("schema sha (original = rewrite)", (v.get("schema_sha") or ["-"])[0][:12],
         (v.get("schema_sha") or ["-", "-"])[-1][:12]),
        ("crash rehearsal", "-", crash_cell),
        ("squawk lock rules (original)", sq_orig, "-"),
        ("squawk vs rehearsal", entry.get("squawk_vs_runtime", "n/a"), "-"),
        ("lockdress lint", f"{entry['static']} {','.join(entry.get('rules', []))}".strip(), rw_static),
    ]
    crit = (f"Pass = every run ≤ {rpt.OBSERVED_MS_BUDGET} ms observed wait and ≤ {rpt.MAX_WAIT_MS_BUDGET} ms per query, "
            f"rc 0, no invalid index, 0 schema/data diff.")
    out = ["| evidence | before (original) | after (rewrite) |", "|---|---|---|"]
    out += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    return "\n".join(out) + f"\n\n{crit} Outcome: **{C.outcome(entry)}**.\n"


def make_plan(repo: Path, entry: dict[str, Any], rewrite: Path, target_path: str, base_ref: str = "origin/main",
              crash: dict[str, Any] | None = None) -> Plan:
    slug = entry["slug"]
    if not entry.get("ok") or C.outcome(entry) != "rewritten+verified":
        raise PublishError(f"{slug}: not publishable (outcome {C.outcome(entry)}, ok={entry.get('ok')})")
    if not REF_RE.match(target_path) or ".." in Path(target_path).parts:
        raise PublishError(f"bad target path {target_path!r}")
    if not REF_RE.match(base_ref):
        raise PublishError(f"bad base ref {base_ref!r}")
    base_sha = git(repo, "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}")
    original = blob_at(repo, base_sha, target_path)
    rw_bytes = rewrite.read_bytes()
    k = replay_key(slug, base_sha, original, rw_bytes)
    br = branch_name(slug, base_sha)
    title = f"lockdress: lock-safe rewrite of {slug}"
    body = (f"Lockdress rehearsed `{target_path}` on a 1M-row clone under traffic and proposes this rewrite.\n\n"
            f"{evidence_table(entry, crash)}\n"
            f"Rewrite source: `{entry.get('rewrite_source', '-')}`. Base `{base_sha[:12]}`. "
            f"Branch `{br}` is deterministic; reruns reuse this PR.\n\nReplay-Key: {k}\n")
    msg = f"lockdress: lock-safe rewrite of {slug}\n\nOutcome: {C.outcome(entry)}\nReplay-Key: {k}\n"
    return Plan(slug, base_ref, base_sha, target_path, br, k, title, body, msg)


def _commit_env(repo: Path, base_sha: str) -> dict[str, str]:
    date = git(repo, "show", "-s", "--format=%cI", base_sha)
    return {"GIT_AUTHOR_NAME": "lockdress", "GIT_AUTHOR_EMAIL": "lockdress@users.noreply.github.com",
            "GIT_COMMITTER_NAME": "lockdress", "GIT_COMMITTER_EMAIL": "lockdress@users.noreply.github.com",
            "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}


def build_commit(repo: Path, plan: Plan, rewrite: Path) -> str:
    """Create (or recreate, byte-identically) the publish commit on a throwaway worktree; returns its sha."""
    wt = Path(tempfile.mkdtemp(prefix="ldpub-"))
    try:
        git(repo, "worktree", "add", "--detach", str(wt), plan.base_sha)
        dest = wt / plan.target_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rewrite, dest)
        git(wt, "add", "-A")  # the throwaway worktree holds only this change
        git(wt, "commit", "--no-verify", "--no-gpg-sign", "-q", "-m", plan.message, env=_commit_env(repo, plan.base_sha))
        return git(wt, "rev-parse", "HEAD")
    finally:
        git(repo, "worktree", "remove", "--force", str(wt), check=False)
        shutil.rmtree(wt, ignore_errors=True)


def remote_head(repo: Path, remote: str, branch: str) -> str | None:
    out = git(repo, "ls-remote", "--heads", remote, f"refs/heads/{branch}")
    return out.split()[0] if out else None


def find_pr(forge: Forge, key: str) -> dict[str, Any] | None:
    hits = [p for p in forge.open_prs() if f"Replay-Key: {key}" in (p.get("body") or "")]
    if len(hits) > 1:
        raise PublishError(f"{len(hits)} open PRs carry Replay-Key {key}: duplicates, needs-human")
    return hits[0] if hits else None


def reconcile(repo: Path, forge: Forge, plan: Plan, commit: str, remote: str = "origin") -> dict[str, Any]:
    pr = find_pr(forge, plan.key)
    head = remote_head(repo, remote, plan.branch)
    state = {"pr": pr, "remote_head": head, "commit": commit, "pushed": False, "foreign": False}
    if head:
        if head == commit:
            state["pushed"] = True
        else:  # later commits on top (e.g. Sonar fix rounds) still count as published
            git(repo, "fetch", "-q", remote, f"refs/heads/{plan.branch}")
            anc = subprocess.run([GIT, "-C", str(repo), "merge-base", "--is-ancestor", commit, "FETCH_HEAD"],
                                 capture_output=True, timeout=60, check=False).returncode == 0
            state["pushed"], state["foreign"] = anc, not anc
    return state


def publish(repo: Path, forge: Forge, ledger: Ledger, entry: dict[str, Any], rewrite: Path, target_path: str,
            base_ref: str = "origin/main", remote: str = "origin", crash: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = make_plan(repo, entry, rewrite, target_path, base_ref, crash)
    k = f"publish|{plan.slug}|{plan.key}"
    commit = build_commit(repo, plan, rewrite)
    st = reconcile(repo, forge, plan, commit, remote)
    ledger.append({"key": k, "status": "reconciled", "result": {"branch": plan.branch, "commit": commit,
                   "remote_head": st["remote_head"], "pr": (st["pr"] or {}).get("number")}})
    if st["foreign"]:
        res = {"action": "needs-human", "reason": f"remote {plan.branch} holds commits not built from this plan",
               "branch": plan.branch}
        ledger.append({"key": k, "status": "done", "result": res})
        return res
    if not st["pushed"]:
        git(repo, "push", "-q", remote, f"{commit}:refs/heads/{plan.branch}")  # plain push: never forced
        ledger.append({"key": k, "status": "pushed", "result": {"branch": plan.branch, "commit": commit}})
    _crash_point("after_push")
    pr, action = st["pr"], "reused-pr"
    if pr is None:
        pr = forge.create_pr(plan.base_ref.split("/", 1)[-1], plan.branch, plan.title, plan.body)
        action = "created-pr"
        ledger.append({"key": k, "status": "pr-created", "result": {"number": pr["number"], "url": pr.get("url")}})
        _crash_point("after_pr")
    final = find_pr(forge, plan.key)  # exactly one open PR must carry the key
    if final is None or final["number"] != pr["number"]:
        raise PublishError(f"reconcile after publish: expected PR #{pr['number']} to carry Replay-Key {plan.key}")
    res = {"action": action, "branch": plan.branch, "commit": commit, "pr": pr["number"], "url": final.get("url"),
           "replay_key": plan.key, "base": plan.base_sha}
    ledger.append({"key": k, "status": "done", "result": res})
    return res
