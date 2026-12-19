import subprocess
from pathlib import Path

import pytest

from lockdress_py import sonar_lane as S
from lockdress_py.ledger import Ledger
from lockdress_py.morning import interrupted, render

TARGET = "examples/target_app/versions/m.py"


def test_gate_state_is_fail_closed():
    assert S.gate_state(None) == "pending"
    assert S.gate_state({"status": "in_progress"}) == "pending"
    assert S.gate_state({"status": "completed", "conclusion": "success"}) == "pass"
    for c in ("failure", "neutral", "cancelled", "timed_out", "action_required", None):
        assert S.gate_state({"status": "completed", "conclusion": c}) == "fail"


class FakeChecks:
    def __init__(self, repo):
        self.repo, self.runs = repo, {}

    def check_run(self, sha):
        return self.runs.get(sha)

    def pr_head(self, number):
        return subprocess.run(["git", "-C", str(self.repo), "ls-remote", "origin", "refs/heads/br"], capture_output=True,
                              text=True, check=True).stdout.split()[0]


class FakeSonar:
    def __init__(self, checks, issues):
        self.checks, self.issues = checks, issues

    def pr_analysis_sha(self, number):
        return next(iter(reversed(list(self.checks.runs))), None)

    def pr_issues(self, number):
        return self.issues


def test_wait_gate_needs_analysis_of_the_same_sha():
    class C:
        def check_run(self, sha):
            return {"status": "completed", "conclusion": "success"}

    class Stale:
        def pr_analysis_sha(self, n):
            return "old"

    slept = []
    g = S.wait_gate(C(), Stale(), 1, "new", timeout_s=30, poll_s=15, sleep=slept.append)
    assert g["state"] == "fail" and "fail-closed" in g["reason"] and slept == [15, 15]


@pytest.fixture
def repo(tmp_path):
    remote = tmp_path / "r.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    w = tmp_path / "w"
    subprocess.run(["git", "init", "-q", "-b", "main", str(w)], check=True)
    (w / TARGET).parent.mkdir(parents=True)
    (w / TARGET).write_text("x = 1\n")
    for a in (["add", "."], ["-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "b"],
              ["remote", "add", "origin", str(remote)], ["push", "-q", "origin", "HEAD:refs/heads/br"]):
        subprocess.run(["git", "-C", str(w), *a], check=True, capture_output=True)
    return w


def _wait(checks, sonar, number, sha):
    return {"state": S.gate_state(checks.check_run(sha)), "check_run": checks.check_run(sha)}


def _issue():
    return {"kind": "SECURITY_HOTSPOT", "rule": "python:S2077", "severity": "MEDIUM", "file": TARGET, "line": 1, "message": "m"}


def test_red_then_fix_then_green(repo, tmp_path):
    checks = FakeChecks(repo)
    head = checks.pr_head(1)
    checks.runs[head] = {"status": "completed", "conclusion": "failure", "title": "Quality Gate failed"}
    sonar = FakeSonar(checks, [_issue()])
    prompts = []

    def fixer(cur, prompt, out):
        prompts.append(prompt)
        out.write_text(cur.read_text() + "y = 2\n")
        return True

    def verifier(f):
        return {"ok": True}

    orig_push = S.push_fix

    def push_and_mark(*a, **k):
        sha = orig_push(*a, **k)
        checks.runs[sha] = {"status": "completed", "conclusion": "success", "title": "Quality Gate passed"}
        return sha

    S.push_fix = push_and_mark
    try:
        led = Ledger(tmp_path / "l.jsonl")
        res = S.run_lane(repo, checks, sonar, led, 1, "br", TARGET, "k1", fixer, verifier, tmp_path / "work", wait=_wait)
    finally:
        S.push_fix = orig_push
    assert res["state"] == "pass" and [r["gate"] for r in res["rounds"]] == ["fail", "pass"]
    assert res["head_sha"] != head and "python:S2077" in prompts[0]
    msg = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%B", res["head_sha"]], capture_output=True,
                         text=True, check=True).stdout
    assert "Replay-Key: k1" in msg and "Sonar-Fix-Round: 1" in msg
    md = render(led.records())
    assert "gate **fail**" in md and "gate **pass**" in md and "fix round 1 pushed" in md


def test_rejected_fix_and_round_limit_end_in_needs_human(repo, tmp_path):
    checks = FakeChecks(repo)
    checks.runs[checks.pr_head(1)] = {"status": "completed", "conclusion": "failure"}
    sonar = FakeSonar(checks, [_issue()])

    def fixer(cur, prompt, out):
        out.write_text(cur.read_text() + "#\n")
        return True

    res = S.run_lane(repo, checks, sonar, Ledger(tmp_path / "a.jsonl"), 1, "br", TARGET, "k", fixer,
                     lambda f: {"ok": False}, tmp_path / "w1", wait=_wait)
    assert res["state"] == "needs-human" and "verifier rejected" in res["reason"]

    orig_push = S.push_fix
    S.push_fix = lambda *a, **k: (sha := orig_push(*a, **k), checks.runs.__setitem__(sha, {"status": "completed", "conclusion": "failure"}))[0]
    try:
        led = Ledger(tmp_path / "b.jsonl")
        res = S.run_lane(repo, checks, sonar, led, 1, "br", TARGET, "k", fixer, lambda f: {"ok": True},
                         tmp_path / "w2", wait=_wait)
    finally:
        S.push_fix = orig_push
    assert res["state"] == "needs-human" and len(res["rounds"]) == 3  # red, fix 1 red, fix 2 red -> stop
    assert sum(r["status"] == "pushed" for r in led.records()) == 2
    assert "Sonar fix lane needs-human" in render(led.records())


def test_issue_outside_target_is_not_sent_to_tirion(repo, tmp_path):
    checks = FakeChecks(repo)
    checks.runs[checks.pr_head(1)] = {"status": "completed", "conclusion": "failure"}
    sonar = FakeSonar(checks, [{**_issue(), "file": "lockdress_py/db.py"}])
    res = S.run_lane(repo, checks, sonar, Ledger(tmp_path / "c.jsonl"), 1, "br", TARGET, "k",
                     lambda *a: pytest.fail("fixer must not run"), lambda f: {"ok": True}, tmp_path / "w", wait=_wait)
    assert res["state"] == "needs-human" and "outside" in res["reason"]
    assert "S2077" in S.issues_prompt([_issue()], TARGET)


def test_sonarcloud_parsing(tmp_path):
    sq = tmp_path / "sq.sh"
    sq.write_text("#!/bin/sh\ncase \"$1\" in\n"
                  " api/project_pull_requests/*) printf '{\"pullRequests\":[{\"key\":\"7\",\"commit\":{\"sha\":\"abc\"}}]}\\nHTTP 200\\n';;\n"
                  " api/issues/*) printf '{\"issues\":[{\"rule\":\"python:S1\",\"type\":\"CODE_SMELL\",\"severity\":\"MAJOR\",\"component\":\"p:a.py\",\"line\":3,\"message\":\"m\"}]}\\nHTTP 200\\n';;\n"
                  " api/hotspots/*) printf '{\"hotspots\":[{\"ruleKey\":\"python:S2077\",\"vulnerabilityProbability\":\"HIGH\",\"component\":\"p:a.py\",\"line\":1,\"message\":\"h\"}]}\\nHTTP 200\\n';;\n"
                  " *) printf '{}\\nHTTP 404\\n';;\nesac\n")
    sq.chmod(0o755)
    s = S.SonarCloud("p", sq=sq)
    assert s.pr_analysis_sha(7) == "abc" and s.pr_analysis_sha(8) is None
    assert [i["rule"] for i in s.pr_issues(7)] == ["python:S2077", "python:S1"]
    with pytest.raises(S.PublishError, match="HTTP 404"):
        s.get("api/nope")


def test_interrupted_steps():
    recs = [{"key": "a", "status": "started"}, {"key": "a", "status": "started"}, {"key": "a", "status": "done"},
            {"key": "b", "status": "started"}]
    assert interrupted(recs) == [{"key": "a", "restarts": 1, "recovered": True},
                                 {"key": "b", "restarts": 0, "recovered": False}]


def test_morning_report_from_ledger(tmp_path):
    from tests_helpers import night_records
    md = render(night_records())
    assert md.index("## What went wrong overnight") < md.index("## Per migration")
    assert "crash recovered" in md and "needs-human: `c07_alter_type`" in md
    assert "rejected by Verifier: `c06_set_not_null_sql` iteration 2" in md and "squawk passes `c09_backfill_update`" in md
    assert "| c01_index_plain | rewritten+verified | 2 + 2 | 6000–8000 / 800–900 | 0 / 0 | 0 diff |" in md
    assert "client-check" in md and md == render(night_records())  # deterministic
    assert render([]).count("nothing: no failed step") == 1


def test_inputs_are_validated(tmp_path):
    with pytest.raises(S.PublishError):
        S.GhChecks("--evil")
    with pytest.raises(S.PublishError):
        S.GhChecks("o/r").check_run("--output=x")
    with pytest.raises(S.PublishError):
        S.SonarCloud("a b")


def test_publish_crash_detection():
    from lockdress_py.morning import publish_crashes
    k = "publish|c03|key"
    recs = [{"key": k, "status": "reconciled"}, {"key": k, "status": "pushed"}, {"key": k, "status": "reconciled"},
            {"key": k, "status": "pr-created"},
            {"key": k, "status": "done", "result": {"action": "created-pr", "branch": "b", "pr": 1, "replay_key": "key"}},
            {"key": "publish|c05|k2", "status": "reconciled"}]
    assert publish_crashes(recs) == [{"key": k, "last": "pushed", "recovered": True},
                                     {"key": "publish|c05|k2", "last": "reconciled", "recovered": False}]
    md = render(recs)
    assert "publisher crash recovered" in md and "open publisher failure" in md
