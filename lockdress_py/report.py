"""Pure helpers (no DB, no I/O): pgbench parsing, load summaries, verdicts, Markdown."""
from __future__ import annotations

import math
from typing import Any

# Day 2 pass criterion (fixed before any Day 2 run): per-query waits, not sample counts.
OBSERVED_MS_BUDGET = 500  # sum over blocked traffic queries of each query's longest observed lock wait
MAX_WAIT_MS_BUDGET = 250  # no single traffic query may wait longer (rewrites retry with lock_timeout 100ms)
BLOCKED_MS_BUDGET = 500  # Day 1 coarse metric (waiters x sample interval); still reported, no longer decides
SAMPLE_INTERVAL_MS = 50
OWN_APPS = ("lockdress-migration", "lockdress-sampler", "lockdress")


def parse_pgbench_log(lines: list[str]) -> list[tuple[int, float]]:
    """pgbench -l lines -> [(end_epoch_ms, latency_ms)]. Format: client txn latency_us script epoch_s epoch_us."""
    out = []
    for line in lines:
        p = line.split()
        if len(p) < 6 or not all(x.isdigit() for x in (p[2], p[4], p[5])):
            continue
        out.append((int(p[4]) * 1000 + int(p[5]) // 1000, int(p[2]) / 1000))
    return out


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return round(s[max(0, math.ceil(q * len(s)) - 1)], 1)


def summarize(lat: list[tuple[int, float]], samples: list[dict[str, Any]], window: tuple[int, int],
              interval_ms: int = SAMPLE_INTERVAL_MS) -> dict[str, Any]:
    s_ms, e_ms = window
    ok = [x for x in samples if "waiters" in x]
    traffic = [[w for w in x["waiters"] if w.get("app") not in OWN_APPS] for x in ok]
    flat = [w for t in traffic for w in t]
    in_win = [v for t, v in lat if s_ms <= t <= e_ms + 1000]
    per_query: dict[tuple, float] = {}
    for w in flat:
        k = (w["pid"], str(w.get("qs")))
        per_query[k] = max(per_query.get(k, 0.0), float(w["wait_ms"]))
    return {
        "migration_ms": e_ms - s_ms,
        "blocked_ms": sum(len(t) for t in traffic) * interval_ms,  # sample count x interval (coarse, conservative)
        "blocked_ms_observed": round(sum(per_query.values()), 1),  # sum of each blocked query's longest observed wait
        # upper bound for the observed queries: each one may have waited up to one interval after its last sample
        "blocked_ms_bound": round(sum(per_query.values()) + len(per_query) * interval_ms, 1),
        "sample_interval_ms": interval_ms,
        "max_wait_ms": max((float(w["wait_ms"]) for w in flat), default=0.0),
        "blocked_queries": len({(w["pid"], str(w.get("qs"))) for w in flat}),
        "max_concurrent_blocked": max((len(t) for t in traffic), default=0),
        "migration_wait_ms": sum(1 for x in ok if any(w.get("app") == "lockdress-migration" for w in x["waiters"])) * interval_ms,
        "txns": len(lat),
        "txns_in_window": len(in_win),
        "p99_ms": percentile([v for _, v in lat], 0.99),
        "p99_window_ms": percentile(in_win, 0.99),
        "max_latency_ms": round(max((v for _, v in lat), default=0.0), 1),
        "samples": len(samples),
        "sampler_errors": len(samples) - len(ok),
        "strong_locks": sorted({m for x in ok for m in x.get("strong", [])}),
    }


def load_ok(load: dict[str, Any]) -> bool:
    """Traffic criterion: summed per-query wait and the single longest wait both within budget."""
    observed = load.get("blocked_ms_observed", load.get("blocked_ms", 0))
    return observed <= OBSERVED_MS_BUDGET and load.get("max_wait_ms", 0) <= MAX_WAIT_MS_BUDGET


def run_ok(run: dict[str, Any]) -> bool:
    return run.get("rc") == 0 and not run.get("invalid_after") and load_ok(run["load"])


def legacy_ok(run: dict[str, Any]) -> bool:
    """Day 1 criterion (coarse sample count), kept to show what changed."""
    return run.get("rc") == 0 and not run.get("invalid_after") and run["load"]["blocked_ms"] <= BLOCKED_MS_BUDGET


def verdict(report: dict[str, Any]) -> tuple[str, list[str]]:
    """Rehearsal of one Alembic dir: FAIL on invalid index before/after, Alembic error, lock budget exceeded
    in any profile, crash recovery not converging, or schema fingerprint drift after a crash."""
    reasons: list[str] = []
    if report.get("preflight", {}).get("invalid_indexes"):
        reasons.append(f"preflight: invalid index before migration: {', '.join(report['preflight']['invalid_indexes'])}")
    for r in report.get("runs", []):
        tag = f"{r['profile']}"
        if r.get("rc") != 0:
            reasons.append(f"{tag}: alembic exited rc={r.get('rc')}")
        if r.get("invalid_after"):
            reasons.append(f"{tag}: invalid index after migration: {', '.join(r['invalid_after'])}")
        ld = r.get("load", {})
        if ld and not load_ok(ld):
            reasons.append(f"{tag}: {ld.get('blocked_ms_observed', ld.get('blocked_ms'))} ms observed wait over "
                           f"{ld.get('blocked_queries', 0)} queries, max wait {ld.get('max_wait_ms', 0)} ms "
                           f"(budget {OBSERVED_MS_BUDGET} ms total, {MAX_WAIT_MS_BUDGET} ms per query)")
    want = report.get("correct", {}).get("schema_sha")
    for c in report.get("crashes", []):
        rec = c.get("recovery", {})
        if not rec.get("converged"):
            reasons.append(f"crash {c['mode']}: recovery did not converge ({rec.get('note') or 'see log'})")
        got = (rec.get("fingerprint") or {}).get("schema_sha")
        if want and got and got != want:
            reasons.append(f"crash {c['mode']}: schema fingerprint {got[:8]} != clean {want[:8]}")
    return ("FAIL" if reasons else "PASS"), reasons


def _runs_table(runs: list[dict[str, Any]]) -> list[str]:
    out = ["| profile | rc | migration ms | observed wait ms | max wait ms (per query) | blocked queries | coarse blocked ms | p99 ms (window) | rewritten | strong locks |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        ld = r["load"]
        out.append(f"| {r['profile']} | {r['rc']} | {ld['migration_ms']} | {ld.get('blocked_ms_observed', '-')} | "
                   f"{ld['max_wait_ms']} | {ld['blocked_queries']} | {ld['blocked_ms']} | "
                   f"{ld['p99_ms']} ({ld['p99_window_ms']}) | {', '.join(r.get('rewritten', [])) or '-'} | "
                   f"{', '.join(ld['strong_locks']) or '-'} |")
    return out


def render_markdown(report: dict[str, Any]) -> str:
    out = [f"# Lockdress rehearsal: **{report['verdict']}**", "",
           f"- migrations: `{report['alembic_dir']}`", f"- template: `{report['template']}`",
           f"- started: {report['started_at']}", ""]
    if report["reasons"]:
        out += ["## Why it failed", ""] + [f"- {r}" for r in report["reasons"]] + [""]
    out += ["## Preflight", "", f"- invalid indexes before: {', '.join(report['preflight']['invalid_indexes']) or 'none'}", ""]
    if report.get("runs"):
        out += ["## Under load (`load` clone per profile)", ""] + _runs_table(report["runs"]) + [""]
    if report.get("correct"):
        c = report["correct"]
        out += ["## `correct` clone (no traffic)", "",
                f"schema `{c['schema_sha'][:12]}` · data `{(c.get('data_sha') or '-')[:12]}` · version `{c.get('alembic_version') or '-'}`", ""]
    crashes = report.get("crashes", [])
    if crashes:
        out += ["## Crash rehearsals", "",
                "| mode | phase at crash | orphan CIC backend | invalid after crash | naive retry (IF NOT EXISTS) | recovery | fingerprint = clean |",
                "|---|---|---|---|---|---|---|"]
        want = (report.get("correct") or {}).get("schema_sha")
        for x in crashes:
            rec = x.get("recovery", {})
            got = (rec.get("fingerprint") or {}).get("schema_sha")
            match = "-" if not (want and got) else ("yes" if got == want else "**no**")
            nv = x.get("naive_retry")
            naive = "-" if not nv else f"rc={nv['rc']}, invalid left: {', '.join(nv['invalid_after']) or 'none'}"
            out.append(f"| {x['mode']} | {x.get('phase_at_crash') or '-'} | {x.get('orphan_backend') or 'none'} | "
                       f"{', '.join(x.get('invalid_after_crash', [])) or 'none'} | {naive} | "
                       f"{'converged' if rec.get('converged') else '**not converged**'} | {match} |")
        out.append("")
        out += [f"**{x['mode']}**: " + "; ".join(x["notes"]) + "\n" for x in crashes if x.get("notes")]
    return "\n".join(out).rstrip() + "\n"
