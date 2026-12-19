from lockdress_py import report as rpt


def _s(waiters=(), strong=()):
    return {"ts": "t", "waiters": list(waiters), "strong": list(strong)}


def _w(pid, qs="q", ms=10.0, app="pgbench"):
    return {"pid": pid, "qs": qs, "wait_ms": ms, "app": app}


def test_parse_pgbench_log_skips_bad_lines():
    lines = ["0 1 2500 0 1700000000 250000", "garbage", "1 2 600000 0 1700000001 0", "0 3 x 0 1 2"]
    assert rpt.parse_pgbench_log(lines) == [(1700000000250, 2.5), (1700000001000, 600.0)]


def test_percentile():
    assert rpt.percentile([], 0.99) == 0.0
    assert rpt.percentile(list(range(1, 101)), 0.99) == 99
    assert rpt.percentile([5.0], 0.99) == 5.0


def test_summarize_separates_traffic_from_migration():
    samples = [_s(), _s([_w(1, ms=100), _w(2, ms=300), _w(9, app="lockdress-migration")], ["orders ShareLock"]),
               _s([_w(1, ms=200)]), {"ts": 1, "error": "lock timeout"}]
    lat = [(1000, 5.0), (1500, 700.0), (9000, 120.0)]
    s = rpt.summarize(lat, samples, (1000, 2000))
    assert s["blocked_ms"] == 300 and s["blocked_queries"] == 2 and s["max_wait_ms"] == 300
    assert s["blocked_ms_observed"] == 500.0  # pid 1: max(100, 200) + pid 2: 300
    assert s["max_concurrent_blocked"] == 2 and s["migration_wait_ms"] == 100
    assert s["txns_in_window"] == 2 and s["max_latency_ms"] == 700.0
    assert s["sampler_errors"] == 1 and s["strong_locks"] == ["orders ShareLock"]


def _run(profile="oltp", rc=0, blocked=0, invalid=()):
    load = {"migration_ms": 10, "blocked_ms": blocked, "blocked_queries": 1 if blocked else 0, "max_wait_ms": 1.0,
            "p99_ms": 1.0, "p99_window_ms": 1.0, "strong_locks": []}
    return {"profile": profile, "rc": rc, "load": load, "invalid_after": list(invalid), "rewritten": []}


def _report(**kw):
    base = {"alembic_dir": "m", "template": "tpl", "started_at": "now", "preflight": {"invalid_indexes": []},
            "runs": [_run()], "correct": {"schema_sha": "aaaa", "data_sha": "dddd", "alembic_version": "0001"}, "crashes": []}
    base.update(kw)
    return base


def test_run_ok():
    assert rpt.run_ok(_run())
    assert not rpt.run_ok(_run(blocked=9000))
    assert not rpt.run_ok(_run(rc=1))
    assert not rpt.run_ok(_run(invalid=["ix"]))


def test_verdict_pass_and_fail():
    assert rpt.verdict(_report()) == ("PASS", [])
    r = _report(preflight={"invalid_indexes": ["ix_bad"]}, runs=[_run(rc=1, blocked=6400, invalid=["ix_x"])])
    r["crashes"] = [{"mode": "client", "recovery": {"converged": False, "note": "rc=1", "fingerprint": {"schema_sha": "bbbb"}}}]
    v, reasons = rpt.verdict(r)
    joined = "\n".join(reasons)
    assert v == "FAIL"
    for needle in ("ix_bad", "rc=1", "ix_x", "6400", "did not converge", "bbbb != clean aaaa"):
        assert needle in joined


def test_markdown():
    r = _report()
    r["crashes"] = [{"mode": "client-check", "phase_at_crash": "waiting", "orphan_backend": None, "invalid_after_crash": ["ix"],
                     "naive_retry": {"rc": 0, "invalid_after": ["ix"]}, "notes": ["gone"],
                     "recovery": {"converged": True, "fingerprint": {"schema_sha": "aaaa"}}}]
    r["verdict"], r["reasons"] = rpt.verdict(r)
    md = rpt.render_markdown(r)
    assert "**PASS**" in md and "| client-check |" in md and "rc=0, invalid left: ix" in md and "gone" in md
    r2 = _report(preflight={"invalid_indexes": ["ix_bad"]}, runs=[])
    del r2["correct"]
    r2["verdict"], r2["reasons"] = rpt.verdict(r2)
    md2 = rpt.render_markdown(r2)
    assert "**FAIL**" in md2 and "Why it failed" in md2
