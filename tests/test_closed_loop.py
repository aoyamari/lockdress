import json

import pytest
from lockdress_py import closed_loop as loop
from lockdress_py.ledger import Ledger


@pytest.fixture
def crew(tmp_path, monkeypatch):
    calls = []
    def generate(slug, candidate, logs):
        calls.append("Tirion")
        candidate.write_text("# verified bytes")
        return {"outcome": "completed", "rc": 0, "tool_calls": 2}

    def trial(cfg, entry, out, opts, rewrites):
        calls.append("PG")
        assert (entry["dir"] / "tirion_rewrite.py").read_text() == "# verified bytes"
        return {"slug": entry["slug"], "ok": True, "rewrite_static": "safe", "rewrite": [
            {"profile": p, "rc": 0, "load": {"samples": 12, "txns": 20, "sampler_errors": 0,
             "blocked_ms": 0, "blocked_ms_observed": 0, "max_wait_ms": 0}} for p in opts.profiles],
            "verify": {"identical": True}}

    def publish(*args, **kw):
        calls.append("PR")
        assert args[4].read_text() == "# verified bytes"
        return {"pr": 42, "commit": "a" * 40, "replay_key": "key", "branch": "br", "url": "https://example.org"}

    monkeypatch.setattr(loop, "call_tirion", generate)
    monkeypatch.setattr(loop, "run_entry", trial)
    monkeypatch.setattr(loop, "publish", publish)
    monkeypatch.setattr(loop, "blob_at", lambda *a: loop.ORIGINAL.read_bytes())
    monkeypatch.setattr(loop, "git", lambda *a: "b" * 40)
    return tmp_path, Ledger(tmp_path / "ledger.jsonl"), calls


def test_crew_receipt_reuse_and_gate(crew, monkeypatch):
    out, ledger, calls = crew
    t = loop.publisher(out, ledger)
    assert t["verified"] and t["pr"] == 42 and calls == ["Tirion", "PG", "PR"]
    assert loop.publisher(out, ledger) == t and len(calls) == 3
    with pytest.raises(ValueError):
        loop.watcher(out, ledger, 12)
    monkeypatch.setattr(loop.GhChecks, "pr_head", lambda self, n: "c" * 40)
    with pytest.raises(ValueError):
        loop.watcher(out, ledger, 42)
    monkeypatch.setattr(loop.GhChecks, "pr_head", lambda self, n: t["sha"])
    monkeypatch.setattr(loop.GhChecks, "check_run", lambda self, sha: {"status": "completed", "conclusion": "success",
                        "app": "sonarqubecloud", "head_sha": sha, "url": "https://example.org/check"})
    monkeypatch.setattr(loop.SonarCloud, "pr_analysis_sha", lambda self, n: t["sha"])
    assert loop.watcher(out, ledger, 42)["state"] == "pass"
    assert json.loads((out / "lane.json").read_text())["head_sha"] == t["sha"]
    assert "pass" in (out / "report.md").read_text()


def test_no_publish_after_unsafe_result_or_changed_bytes(crew, monkeypatch):
    out, ledger, calls = crew
    trial = loop.run_entry
    def empty(*a):
        entry = trial(*a)
        entry["rewrite"][0]["load"]["txns"] = 0
        return entry
    monkeypatch.setattr(loop, "run_entry", empty)
    with pytest.raises(ValueError):
        loop.publisher(out, ledger)
    assert calls == ["Tirion", "PG"]
    (out / "candidate" / "tirion_rewrite.py").write_text("changed")
    with pytest.raises(ValueError, match="changed"):
        loop.publisher(out, ledger)
    assert len(calls) == 2


def test_tirion_must_complete_and_original_must_match(crew, monkeypatch):
    out, ledger, calls = crew
    monkeypatch.setattr(loop, "call_tirion", lambda *a: {"outcome": "failed"})
    with pytest.raises(ValueError, match="Tirion"):
        loop.publisher(out, ledger)
    monkeypatch.setattr(loop, "blob_at", lambda *a: b"other")
    with pytest.raises(ValueError, match="original"):
        loop.publisher(out, ledger)
    assert not calls
