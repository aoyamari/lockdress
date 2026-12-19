"""Overnight heartbeat: commit the small run summaries to a separate branch `night/<name>` and push it.

Pure git plumbing (hash-object, mktree, commit-tree, update-ref): the index and the working tree of the
checked-out branch are never touched, so `main` stays clean while the night runs. The branch only ever moves
forward (each commit's parent is the previous heartbeat); there is no force push. A failed push is data, not an
error: the local commit stays and the next heartbeat pushes it along with its own.

Values that come from the command line (branch, run name, label) never reach git's argv: refs and the commit
message go through stdin (cat-file --batch-check, hash-object -t commit, update-ref --stdin), the push/fetch refspec
through GIT_CONFIG_* environment entries, and the remote is always `origin`.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

BRANCH_RE = re.compile(r"^night/[A-Za-z0-9][\w.-]*$")
NAME_RE = re.compile(r"^[A-Za-z0-9][\w.-]*$")
SUMMARY_FILES = ("ledger.jsonl", "events.jsonl", "morning-report.md", "night.json", "verify.json")
IDENTITY = "lockdress-night <lockdress-night@users.noreply.github.com>"


class HeartbeatError(RuntimeError):
    pass


def _git(repo: Path, args: list[str], data: bytes | None = None, timeout: int = 60, env: dict | None = None,
         check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, timeout=timeout, check=False,
                       env={**os.environ, **(env or {}), "GIT_TERMINAL_PROMPT": "0"})
    if check and p.returncode != 0:
        raise HeartbeatError(f"git {args[0]}: {p.stderr.decode(errors='replace').strip()[-300:]}")
    return p


def _mktree(repo: Path, entries: list[tuple[str, str, str, str]]) -> str:
    lines = "".join(f"{mode} {kind} {sha}\t{name}\n" for mode, kind, sha, name in sorted(entries, key=lambda e: e[3]))
    return _git(repo, ["mktree"], lines.encode()).stdout.decode().strip()


def build_tree(repo: Path, name: str, run_dir: Path, files: tuple[str, ...] = SUMMARY_FILES) -> tuple[str, list[str]]:
    """Tree with only runs/<name>/<file> for the summary files that exist (never the heavy i<N>/ folders)."""
    blobs = []
    for f in files:
        p = run_dir / f
        if p.is_file():
            sha = _git(repo, ["hash-object", "-w", "--stdin"], p.read_bytes()).stdout.decode().strip()
            blobs.append(("100644", "blob", sha, f))
    if not blobs:
        raise HeartbeatError(f"nothing to commit in {run_dir}")
    leaf = _mktree(repo, blobs)
    runs = _mktree(repo, [("040000", "tree", leaf, name)])
    return _mktree(repo, [("040000", "tree", runs, "runs")]), [b[3] for b in blobs]


REMOTE = "origin"


def _local_tip(repo: Path, ref: str) -> str | None:
    p = _git(repo, ["cat-file", "--batch-check"], f"{ref}^{{commit}}\n".encode(), check=False)
    head = p.stdout.decode().split()
    return head[0] if len(head) == 3 and head[1] == "commit" else None


def _tree_of(repo: Path, commit: str) -> str | None:
    p = _git(repo, ["cat-file", "--batch-check"], f"{commit}^{{tree}}\n".encode(), check=False)
    head = p.stdout.decode().split()
    return head[0] if len(head) == 3 and head[1] == "tree" else None


def _refspec_env(kind: str, ref: str) -> dict[str, str]:
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"remote.{REMOTE}.{kind}", "GIT_CONFIG_VALUE_0": f"{ref}:{ref}"}


def heartbeat(repo: Path, branch: str, name: str, run_dir: Path, label: str, push: bool = True) -> dict[str, Any]:
    if not BRANCH_RE.match(branch):
        raise HeartbeatError(f"bad heartbeat branch {branch!r} (want night/<name>)")
    if not NAME_RE.match(name):
        raise HeartbeatError(f"bad run name {name!r}")
    ref = f"refs/heads/{branch}"
    parent = _local_tip(repo, ref)
    if parent is None:  # fresh clone: continue the remote branch if it exists (fast-forward only, never forced)
        _git(repo, ["fetch", "-q", REMOTE], timeout=90, env=_refspec_env("fetch", ref), check=False)
        parent = _local_tip(repo, ref)
    tree, files = build_tree(repo, name, run_dir)
    res: dict[str, Any] = {"branch": branch, "files": files, "label": label}
    if parent and _tree_of(repo, parent) == tree:
        res |= {"commit": parent, "changed": False}
    else:
        stamp = f"{int(time.time())} +0000"
        body = (f"tree {tree}\n" + (f"parent {parent}\n" if parent else "")
                + f"author {IDENTITY} {stamp}\ncommitter {IDENTITY} {stamp}\n\nheartbeat {name}: {label}\n")
        commit = _git(repo, ["hash-object", "-t", "commit", "-w", "--stdin"], body.encode()).stdout.decode().strip()
        _git(repo, ["update-ref", "--stdin"], f"update {ref} {commit} {parent or '0' * 40}\n".encode())
        res |= {"commit": commit, "changed": True}
    if not push:
        return res | {"pushed": False, "error": "push disabled"}
    p = _git(repo, ["push", "-q", "--porcelain", REMOTE], timeout=120, env=_refspec_env("push", ref), check=False)
    if p.returncode != 0:
        return res | {"pushed": False, "error": p.stderr.decode(errors="replace").strip()[-300:]}
    return res | {"pushed": True}


def safe_heartbeat(repo: Path, branch: str, name: str, run_dir: Path, label: str) -> dict[str, Any]:
    """Never raises: the overnight run must not die because GitHub (or git) is briefly unavailable."""
    try:
        return heartbeat(repo, branch, name, run_dir, label)
    except (HeartbeatError, OSError, subprocess.SubprocessError) as e:
        return {"branch": branch, "label": label, "pushed": False, "error": str(e)[-300:]}
