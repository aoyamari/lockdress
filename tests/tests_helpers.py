"""Synthetic overnight ledger used by the morning-report tests."""


def _run(profile, observed, wait, rep=1, rc=0):
    return {"profile": profile, "rc": rc, "rep": rep, "invalid_after": [], "rewritten": [],
            "load": {"blocked_ms": observed, "blocked_ms_observed": observed, "max_wait_ms": wait, "blocked_queries": 1,
                     "strong_locks": [], "p99_ms": 1, "max_latency_ms": 1, "migration_ms": 5}}


def _entry(slug, label, static, it, orig, rw=None, verify=True, ok=True, squawk=("x",), vs="agree (flagged, blocked)",
           notes=(), rules=("LD001",)):
    e = {"slug": slug, "label": label, "static": static, "rules": list(rules), "pattern": "p", "iteration": it,
         "original": orig, "notes": list(notes), "ok": ok, "squawk_vs_runtime": vs,
         "squawk": {"available": True, "rc": 0, "hazard_rules": list(squawk)}}
    if rw is not None:
        e["rewrite"] = rw
        e["verify"] = {"identical": verify, "schema_diff": [] if verify else ["-x"], "data_diff": []}
    return e


def night_records():
    recs = []

    def step(key, result, killed=False):
        recs.append({"key": key, "status": "started"})
        if killed:
            recs.append({"key": key, "status": "started"})
        recs.append({"key": key, "status": "done", "result": result})

    for it in (1, 2):
        step(f"night|entry|c01_index_plain|1m|tirion|i{it}",
             _entry("c01_index_plain", "rewrite", "rewrite", it, [_run("oltp", 6000 + 2000 * (it - 1), 800 + 100 * (it - 1))],
                    [_run("oltp", 0, 0)]), killed=(it == 2))
        bad = it == 2
        step(f"night|entry|c06_set_not_null_sql|1m|tirion|i{it}",
             _entry("c06_set_not_null_sql", "rewrite", "rewrite", it, [_run("idle", 16000, 4000)],
                    [_run("idle", 900 if bad else 10, 300 if bad else 10)], ok=not bad))
        step(f"night|entry|c07_alter_type|1m|tirion|i{it}",
             _entry("c07_alter_type", "needs-human", "needs-human", it, [_run("oltp", 12000, 3000)], rules=("LD005",)))
        step(f"night|entry|c09_backfill_update|1m|tirion|i{it}",
             _entry("c09_backfill_update", "needs-human", "needs-human", it, [_run("oltp", 60000, 9000)], squawk=(),
                    vs="**squawk missed it** (no lock rule, rehearsal blocked)", rules=("LD007",)))
    step("night|crash|c01_index_plain|1m|tirion",
         {"slug": "c01_index_plain", "rewrites": "tirion", "verdict": "PASS", "reasons": [],
          "crashes": [{"mode": "client-check", "phase_at_crash": "building index", "invalid_after_crash": ["ix"],
                       "naive_retry": None, "converged": True, "fingerprint_equal": True, "notes": []}]})
    return recs
