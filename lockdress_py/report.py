"""Pure helpers for a rehearsal: load summary, verdict and Markdown rendering (no DB, no I/O)."""
from __future__ import annotations

from typing import Any

BLOCKED_MS_BUDGET = 500  # blocked backend-ms allowed during the migration window before we call it a lock risk


def parse_pgbench_log(lines: list[str]) -> list[tuple[int, float]]:
    """pgbench -l lines -> [(end_epoch_ms, latency_ms)]. Format: client txn latency_us script epoch_s epoch_us."""
    out = []
    for line in lines:
        p = line.split()
        if len(p) < 6:
            continue
        out.append((int(p[4]) * 1000 + int(p[5]) // 1000, int(p[2]) / 1000))
    return out


def summarize_load(lat: list[tuple[int, float]], samples: list[dict[str, Any]],
                   window: tuple[int, int], interval_ms: int = 100) -> dict[str, Any]:
    s_ms, e_ms = window
    ok = [x for x in samples if "waiting" in x]
    return {
        "migration_ms": e_ms - s_ms,
        "txns_total": len(lat),
        "txns_in_window": sum(1 for t, _ in lat if s_ms <= t <= e_ms + 2000),
        "max_latency_ms": round(max((v for _, v in lat), default=0.0), 1),
        "txns_over_100ms": sum(1 for _, v in lat if v > 100),
        "txns_over_500ms": sum(1 for _, v in lat if v > 500),
        "samples": len(samples),
        "sampler_errors": len(samples) - len(ok),
        "samples_with_waiters": sum(1 for x in ok if x["waiting"] > 0),
        "blocked_backend_ms": sum(x["waiting"] for x in ok) * interval_ms,
        "max_waiters": max((x["waiting"] for x in ok), default=0),
        "max_single_wait_ms": max((x["max_wait_ms"] for x in ok), default=0),
        "strong_lock_modes_seen": sorted({m["mode"] for x in ok for m in x.get("strong_locks", [])}),
    }


def verdict(report: dict[str, Any]) -> tuple[str, list[str]]:
    """PASS / FAIL with reasons. FAIL on: preflight invalid index, migration error, invalid index after,
    lock budget exceeded, crash recovery not converging, fingerprint drift vs clean run."""
    reasons: list[str] = []
    pre = report.get("preflight", {})
    if pre.get("invalid_indexes"):
        reasons.append(f"preflight: invalid index before migration: {', '.join(pre['invalid_indexes'])}")
    clean = report.get("clean", {})
    if clean.get("rc", 0) != 0:
        reasons.append(f"clean run: alembic exited rc={clean['rc']}")
    if clean.get("invalid_indexes_after"):
        reasons.append(f"clean run: invalid index after migration: {', '.join(clean['invalid_indexes_after'])}")
    load = clean.get("load") or {}
    if load.get("blocked_backend_ms", 0) > BLOCKED_MS_BUDGET:
        reasons.append(f"lock: {load['blocked_backend_ms']} blocked backend-ms during migration "
                       f"(budget {BLOCKED_MS_BUDGET}); modes {', '.join(load.get('strong_lock_modes_seen', [])) or '-'}")
    want = (clean.get("fingerprint") or {}).get("schema_md5")
    for c in report.get("crashes", []):
        rec = c.get("recovery", {})
        if not rec.get("converged"):
            reasons.append(f"crash {c['mode']}: recovery did not converge ({rec.get('note', 'see log')})")
        got = (rec.get("fingerprint") or {}).get("schema_md5")
        if want and got and got != want:
            reasons.append(f"crash {c['mode']}: schema fingerprint {got[:8]} != clean {want[:8]}")
    return ("FAIL" if reasons else "PASS"), reasons


def _fp(fp: dict[str, Any] | None) -> str:
    if not fp:
        return "-"
    return f"schema `{fp.get('schema_md5', '-')[:12]}` · data `{fp.get('data_md5', '-')[:12]}` · version `{fp.get('alembic_version') or '-'}`"


def render_markdown(report: dict[str, Any]) -> str:
    v, reasons = report["verdict"], report["reasons"]
    out = [f"# Lockdress rehearsal: **{v}**", "",
           f"- migrations: `{report['alembic_dir']}`",
           f"- template: `{report['template']}` · table watched: `{report['table']}`",
           f"- started: {report['started_at']}", ""]
    if reasons:
        out += ["## Why it failed", ""] + [f"- {r}" for r in reasons] + [""]
    pre = report.get("preflight", {})
    out += ["## Preflight", "", f"- invalid indexes before: {', '.join(pre.get('invalid_indexes', [])) or 'none'}", ""]
    c = report.get("clean", {})
    load = c.get("load") or {}
    out += ["## Clean run under load", "",
            "| metric | value |", "|---|---|",
            f"| alembic rc | {c.get('rc')} |",
            f"| migration ms | {load.get('migration_ms', '-')} |",
            f"| blocked backend-ms | {load.get('blocked_backend_ms', '-')} |",
            f"| max waiters | {load.get('max_waiters', '-')} |",
            f"| max single wait ms | {load.get('max_single_wait_ms', '-')} |",
            f"| txns total / >500 ms | {load.get('txns_total', '-')} / {load.get('txns_over_500ms', '-')} |",
            f"| max txn latency ms | {load.get('max_latency_ms', '-')} |",
            f"| strong lock modes | {', '.join(load.get('strong_lock_modes_seen', [])) or '-'} |",
            f"| invalid indexes after | {', '.join(c.get('invalid_indexes_after', [])) or 'none'} |",
            "", f"Fingerprint: {_fp(c.get('fingerprint'))}", ""]
    crashes = report.get("crashes", [])
    if crashes:
        out += ["## Crash rehearsals", "",
                "| mode | phase at crash | orphan CIC backend | invalid after crash | recovery | fingerprint matches clean |",
                "|---|---|---|---|---|---|"]
        want = (c.get("fingerprint") or {}).get("schema_md5")
        for x in crashes:
            rec = x.get("recovery", {})
            got = (rec.get("fingerprint") or {}).get("schema_md5")
            match = "-" if not (want and got) else ("yes" if got == want else "**no**")
            out.append(f"| {x['mode']} | {x.get('phase_at_crash') or '-'} | {x.get('orphan_backend') or 'none'} | "
                       f"{', '.join(x.get('invalid_after_crash', [])) or 'none'} | "
                       f"{'converged' if rec.get('converged') else '**not converged**'} | {match} |")
        out.append("")
        for x in crashes:
            if x.get("notes"):
                out += [f"**{x['mode']}**: " + "; ".join(x["notes"]), ""]
    return "\n".join(out).rstrip() + "\n"
