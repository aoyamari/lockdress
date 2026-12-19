from lockdress_py import report as rpt


def _sample(waiting, mx=0.0, modes=()):
    return {"waiting": waiting, "max_wait_ms": mx, "strong_locks": [{"mode": m} for m in modes]}


def test_parse_pgbench_log_skips_short_lines():
    lines = ["0 1 2500 0 1700000000 250000", "garbage", "1 2 600000 0 1700000001 0"]
    assert rpt.parse_pgbench_log(lines) == [(1700000000250, 2.5), (1700000001000, 600.0)]


def test_summarize_load_counts_blocked_ms_and_modes():
    lat = [(1000, 5.0), (2500, 700.0), (9000, 120.0)]
    samples = [_sample(0), _sample(3, 450.0, ["ShareLock"]), {"ts": 1, "error": "lock timeout"}]
    s = rpt.summarize_load(lat, samples, (1000, 2000))
    assert s["migration_ms"] == 1000
    assert s["txns_in_window"] == 2
    assert s["txns_over_100ms"] == 2 and s["txns_over_500ms"] == 1
    assert s["blocked_backend_ms"] == 300 and s["max_waiters"] == 3
    assert s["sampler_errors"] == 1 and s["strong_lock_modes_seen"] == ["ShareLock"]


def test_summarize_load_empty():
    s = rpt.summarize_load([], [], (0, 0))
    assert s["max_latency_ms"] == 0 and s["max_waiters"] == 0


def _report(**kw):
    base = {"alembic_dir": "m", "template": "tpl", "table": "orders", "started_at": "now",
            "preflight": {"invalid_indexes": []},
            "clean": {"rc": 0, "invalid_indexes_after": [], "load": {"blocked_backend_ms": 0},
                      "fingerprint": {"schema_md5": "aaaa", "data_md5": "d", "alembic_version": "0001"}},
            "crashes": []}
    base.update(kw)
    return base


def test_verdict_pass():
    assert rpt.verdict(_report()) == ("PASS", [])


def test_verdict_fail_reasons():
    r = _report(preflight={"invalid_indexes": ["ix_bad"]})
    r["clean"].update(rc=1, invalid_indexes_after=["ix_x"], load={"blocked_backend_ms": 6400, "strong_lock_modes_seen": ["ShareLock"]})
    r["crashes"] = [{"mode": "client", "recovery": {"converged": False, "note": "rc=1",
                                                    "fingerprint": {"schema_md5": "bbbb"}}}]
    v, reasons = rpt.verdict(r)
    assert v == "FAIL"
    joined = "\n".join(reasons)
    for needle in ("ix_bad", "rc=1", "ix_x", "6400", "ShareLock", "did not converge", "bbbb != clean aaaa"):
        assert needle in joined


def test_markdown_has_sections():
    r = _report()
    r["crashes"] = [{"mode": "client", "phase_at_crash": "waiting for writers before build",
                     "orphan_backend": "pid 1", "invalid_after_crash": [], "notes": ["kept running"],
                     "recovery": {"converged": True, "fingerprint": {"schema_md5": "aaaa"}}}]
    r["verdict"], r["reasons"] = rpt.verdict(r)
    md = rpt.render_markdown(r)
    assert "**PASS**" in md and "## Crash rehearsals" in md and "| client |" in md and "kept running" in md
    assert "Why it failed" not in md


def test_markdown_fail_and_no_clean():
    r = _report(preflight={"invalid_indexes": ["ix_bad"]})
    del r["clean"]
    r["verdict"], r["reasons"] = rpt.verdict(r)
    md = rpt.render_markdown(r)
    assert "**FAIL**" in md and "ix_bad" in md and "Fingerprint: -" in md
