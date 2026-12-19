import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lockdress_py import publisher as P
from lockdress_py.ledger import Ledger

ROOT = Path(__file__).resolve().parents[1]
TARGET = "examples/target_app/versions/c01_index_plain.py"


class FileForge:
    """Fake GitHub: open PRs live in a JSON file, so state survives a kill -9 of the publishing process."""

    def __init__(self, path: Path):
        self.path = path

    def _load(self):
        return json.loads(self.path.read_text()) if self.path.exists() else []

    def open_prs(self):
        return self._load()

    def create_pr(self, base, head, title, body):
        prs = self._load()
        pr = {"number": len(prs) + 1, "url": f"https://example.invalid/pr/{len(prs) + 1}", "headRefName": head,
              "body": body, "base": base, "title": title}
        self.path.write_text(json.dumps(prs + [pr]))
        return pr


def _run(profile, observed, wait=0.0, rep=1, modes=()):
    return {"profile": profile, "rc": 0, "rep": rep, "invalid_after": [], "rewritten": [],
            "load": {"blocked_ms": observed, "blocked_ms_observed": observed, "max_wait_ms": wait, "blocked_queries": 1,
                     "strong_locks": list(modes), "p99_ms": 1, "max_latency_ms": 1, "migration_ms": 5}}


def entry(ok=True):
    return {"slug": "c01_index_plain", "label": "rewrite", "static": "rewrite", "rules": ["LD001"], "pattern": "x",
            "repeat": 1, "rewrite_source": "tirion", "rewrite_static": "safe", "ok": ok, "notes": [],
            "original": [_run("oltp", 7662.9, 960, modes=["orders ShareLock"]), _run("idle", 6198.0, 781.3)],
            "rewrite": [_run("oltp", 0), _run("idle", 0)],
            "verify": {"identical": True, "schema_diff": [], "data_diff": [], "schema_sha": ["abc123def456ff", "abc123def456ff"]},
            "squawk": {"available": True, "rc": 0, "hazard_rules": ["require-concurrent-index-creation"]},
            "squawk_vs_runtime": "agree (flagged, blocked)"}


def g(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / TARGET).parent.mkdir(parents=True)
    (work / TARGET).write_text((ROOT / "corpus/c01_index_plain/migration.py").read_text())
    g(work, "add", ".")
    g(work, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "base")
    g(work, "remote", "add", "origin", str(remote))
    g(work, "push", "-q", "origin", "main")
    g(work, "fetch", "-q", "origin")
    return work, remote, tmp_path


def test_names_and_key_are_deterministic():
    k1 = P.replay_key("c01", "a" * 40, b"x", b"y")
    assert k1 == P.replay_key("c01", "a" * 40, b"x", b"y") and k1 != P.replay_key("c01", "a" * 40, b"x", b"z")
    assert P.branch_name("c01_index_plain", "0123456789") == "lockdress/c01-index-plain-0123456"
    with pytest.raises(P.PublishError):
        P.branch_name("../evil", "0" * 40)


def test_evidence_table_has_before_after_numbers():
    md = P.evidence_table(entry(), {"verdict": "PASS", "crashes": [{"mode": "client-check", "recovery": {"converged": True}}]})
    assert "| observed traffic wait ms, worst of 1 run(s) | oltp 7662.9 · idle 6198 | oltp 0 · idle 0 |" in md
    assert "| 2-clone schema diff / data diff | - | 0 / 0 |" in md and "ShareLock" in md
    assert "1/1 crash modes converged (client-check)" in md and "require-concurrent-index-creation" in md
    assert "Outcome: **rewritten+verified**" in md


def test_unverified_rewrite_is_never_published(repos):
    work, _, tmp = repos
    with pytest.raises(P.PublishError, match="not publishable"):
        P.make_plan(work, entry(ok=False), ROOT / "corpus/c01_index_plain/tirion_rewrite.py", TARGET)
    with pytest.raises(P.PublishError, match="bad target"):
        P.make_plan(work, entry(), ROOT / "corpus/c01_index_plain/reference_rewrite.py", "../x.py")


def test_publish_then_rerun_reuses(repos):
    work, remote, tmp = repos
    forge, led = FileForge(tmp / "prs.json"), Ledger(tmp / "ledger.jsonl")
    rw = ROOT / "corpus/c01_index_plain/reference_rewrite.py"
    first = P.publish(work, forge, led, entry(), rw, TARGET)
    assert first["action"] == "created-pr" and first["pr"] == 1
    assert g(remote, "rev-parse", f"refs/heads/{first['branch']}") == first["commit"]
    again = P.publish(work, forge, led, entry(), rw, TARGET)
    assert again["action"] == "reused-pr" and again["commit"] == first["commit"] and len(forge.open_prs()) == 1
    body = forge.open_prs()[0]["body"]
    assert f"Replay-Key: {first['replay_key']}" in body and "| evidence | before (original) | after (rewrite) |" in body
    assert "Replay-Key: " + first["replay_key"] in g(remote, "log", "-1", "--format=%B", first["branch"])
    statuses = [r["status"] for r in led.records()]
    assert statuses.count("pushed") == 1 and statuses.count("pr-created") == 1


def test_foreign_branch_content_stops(repos):
    work, remote, tmp = repos
    plan = P.make_plan(work, entry(), ROOT / "corpus/c01_index_plain/reference_rewrite.py", TARGET)
    (work / "other.txt").write_text("x")
    g(work, "add", "other.txt")
    g(work, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "foreign")
    g(work, "push", "-q", "origin", f"HEAD:refs/heads/{plan.branch}")
    res = P.publish(work, FileForge(tmp / "prs.json"), Ledger(tmp / "l.jsonl"), entry(),
                    ROOT / "corpus/c01_index_plain/reference_rewrite.py", TARGET)
    assert res["action"] == "needs-human" and not FileForge(tmp / "prs.json").open_prs()


def test_duplicate_prs_are_refused(tmp_path):
    f = FileForge(tmp_path / "p.json")
    f.create_pr("main", "a", "t", "Replay-Key: k1")
    f.create_pr("main", "b", "t", "Replay-Key: k1")
    with pytest.raises(P.PublishError, match="duplicates"):
        P.find_pr(f, "k1")


CHILD = """
import json, sys
sys.path.insert(0, {tests!r}); sys.path.insert(0, {root!r})
from pathlib import Path
from test_publisher import FileForge, entry, TARGET
from lockdress_py import publisher as P
from lockdress_py.ledger import Ledger
r = P.publish(Path({work!r}), FileForge(Path({prs!r})), Ledger(Path({led!r})), entry(), Path({rw!r}), TARGET)
print(json.dumps(r))
"""


@pytest.mark.parametrize("crash_at", ["after_push", "after_pr"])
def test_kill9_never_duplicates_pr(repos, crash_at):
    work, remote, tmp = repos
    code = CHILD.format(tests=str(ROOT / "tests"), root=str(ROOT), work=str(work), prs=str(tmp / "prs.json"),
                        led=str(tmp / "ledger.jsonl"), rw=str(ROOT / "corpus/c01_index_plain/reference_rewrite.py"))
    killed = subprocess.run([sys.executable, "-c", code], env={**os.environ, P.CRASH_ENV: crash_at},
                            capture_output=True, text=True, check=False)
    assert killed.returncode == -9
    assert len(FileForge(tmp / "prs.json").open_prs()) == (1 if crash_at == "after_pr" else 0)
    rerun = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    res = json.loads(rerun.stdout.strip().splitlines()[-1])
    assert res["action"] == ("reused-pr" if crash_at == "after_pr" else "created-pr")
    assert len(FileForge(tmp / "prs.json").open_prs()) == 1
    pushes = [r for r in Ledger(tmp / "ledger.jsonl").records() if r["status"] == "pushed"]
    assert len(pushes) == 1  # the rerun saw the deterministic commit on the remote and did not push again


def test_cli_publish_wiring(repos, monkeypatch):
    from lockdress_py import cli
    work, remote, tmp = repos
    monkeypatch.setattr(P, "GhForge", lambda repo: FileForge(tmp / "prs.json"))
    monkeypatch.setenv("LOCKDRESS_WORKDIR", str(tmp))
    (tmp / "entry.json").write_text(json.dumps(entry()))
    args = ["publish", "--entry", str(tmp / "entry.json"), "--rewrite", str(ROOT / "corpus/c01_index_plain/reference_rewrite.py"),
            "--target", TARGET, "--github", "o/r", "--ledger", str(tmp / "l.jsonl"), "--repo", str(work)]
    assert cli.main(args) == 0 and cli.main(args) == 0
    assert len(FileForge(tmp / "prs.json").open_prs()) == 1


def test_gh_forge_rejects_bad_repo():
    with pytest.raises(P.PublishError):
        P.GhForge("not a repo")


def test_blob_at_and_bad_base(repos):
    work, _, _ = repos
    head = g(work, "rev-parse", "HEAD")
    assert P.blob_at(work, head, TARGET).startswith(b'"""')
    assert P.blob_at(work, head, "nope.py") == b""
    with pytest.raises(P.PublishError, match="bad base"):
        P.make_plan(work, entry(), ROOT / "corpus/c01_index_plain/reference_rewrite.py", TARGET, base_ref="--upload-pack=x")
