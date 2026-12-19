"""Rehearse an Alembic dir: preflight, `load` clone per traffic profile, `correct` clone without traffic,
two-clone verification of an original against its rewrite, plus optional crash rehearsals (see crash.py).
The Alembic env must read its URL from LOCKDRESS_DB_URL."""
from __future__ import annotations

import datetime as dt
import difflib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import db as D
from . import report as rpt
from . import workload as W
from .migrations import upgrade


@dataclass
class LoadOpts:
    rows: int = 100_000
    clients: int = 8
    migrate_at_s: float = 2.0
    hold_s: float = 4.0
    tail_s: float = 1.5
    profiles: list[str] = field(default_factory=lambda: ["oltp"])


def rows_of(template: str) -> int:
    for name, rows in D.TEMPLATES.values():
        if name == template:
            return rows
    return 100_000


def preflight(cfg: D.Config, db: str) -> list[str]:
    """Invalid indexes on a live DB; callers refuse to upgrade/stamp while this is non-empty."""
    with D.connect(cfg, db) as c:
        return D.invalid_indexes(c)


def load_run(cfg: D.Config, alembic_dir: Path, profile: str, d: Path, opts: LoadOpts, db: str | None = None) -> dict[str, Any]:
    """One migration on a fresh `load` clone under one traffic profile. The clone is dropped afterwards."""
    if profile not in W.PROFILES:
        raise ValueError(f"unknown profile {profile!r}; pick from {W.PROFILES}")
    d.mkdir(parents=True, exist_ok=True)
    db = db or f"{cfg.prefix}_load_{profile}"
    D.clone(cfg, db)
    sampler = bench = holder = None
    try:
        with D.connect(cfg, db) as c:
            nodes_before = D.relfilenodes(cfg, c)
        sampler = W.Sampler(cfg, db, d / "locks.jsonl")
        sampler.start()
        bench = W.pgbench(cfg, db, d, opts.rows, opts.clients)
        holder = None
        time.sleep(max(0.0, opts.migrate_at_s - 0.5))
        if profile != "oltp":
            holder = W.Holder(cfg, db, profile, opts.hold_s)
            holder.start()
            holder.ready.wait(5)
        time.sleep(0.5 if holder else min(0.5, opts.migrate_at_s))
        s = int(time.time() * 1000)
        rc = upgrade(cfg, alembic_dir, db, d / "alembic.txt")
        e = int(time.time() * 1000)
        time.sleep(opts.tail_s)
        W.stop(bench)
        samples = sampler.finish()
        if holder:
            holder.join(opts.hold_s + 5)
        load = rpt.summarize(rpt.parse_pgbench_log(W.read_pgbench_logs(d)), samples, (s, e))
        with D.connect(cfg, db) as c:
            res = {"profile": profile, "rc": rc, "load": load, "invalid_after": D.invalid_indexes(c),
                   "rewritten": D.rewritten_tables(nodes_before, D.relfilenodes(cfg, c)),
                   "holder_error": holder.error if holder else None}
        (d / "run.json").write_text(json.dumps(res, indent=2))
        return res
    finally:
        W.quiesce(bench, sampler, holder, opts.hold_s)  # no traffic left on the clone, even after an exception
        D.drop(cfg, db)


def correct_run(cfg: D.Config, alembic_dir: Path, d: Path, db: str) -> dict[str, Any]:
    """Migration on a `correct` clone with no traffic: catalog fingerprint + per-table data checksums."""
    d.mkdir(parents=True, exist_ok=True)
    D.clone(cfg, db)
    try:
        rc = upgrade(cfg, alembic_dir, db, d / f"{db}.alembic.txt")
        with D.connect(cfg, db) as c:
            return {"rc": rc, "invalid_after": D.invalid_indexes(c), "lines": D.schema_lines(cfg, c), **D.fingerprint(cfg, c)}
    finally:
        D.drop(cfg, db)


def verify_pair(cfg: D.Config, original: Path, rewrite: Path, d: Path) -> dict[str, Any]:
    """Two-clone verifier: original and rewrite on two separate `correct` clones; 0 diff required."""
    a = correct_run(cfg, original, d, f"{cfg.prefix}_correct_a")
    b = correct_run(cfg, rewrite, d, f"{cfg.prefix}_correct_b")
    schema_diff = [ln for ln in difflib.unified_diff(a["lines"], b["lines"], "original", "rewrite", lineterm="", n=0)
                   if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    data_diff = sorted(t for t in set(a["data"]) | set(b["data"]) if a["data"].get(t) != b["data"].get(t))
    res = {"rc": [a["rc"], b["rc"]], "schema_sha": [a["schema_sha"], b["schema_sha"]], "data_sha": [a["data_sha"], b["data_sha"]],
           "schema_diff": schema_diff, "data_diff": data_diff, "invalid_after": [a["invalid_after"], b["invalid_after"]],
           "identical": a["rc"] == 0 and b["rc"] == 0 and not schema_diff and not data_diff}
    (d / "verify.json").write_text(json.dumps(res, indent=2))
    return res


def rehearse(cfg: D.Config, alembic_dir: Path, out: Path, opts: LoadOpts, crashes: list[str] | None = None) -> dict[str, Any]:
    from .crash import crash_run
    out.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    pre_db = f"{cfg.prefix}_preflight"
    D.clone(cfg, pre_db)
    try:
        pre = {"invalid_indexes": preflight(cfg, pre_db)}
    finally:
        D.drop(cfg, pre_db)
    report: dict[str, Any] = {"alembic_dir": str(alembic_dir), "template": cfg.template, "started_at": started,
                              "preflight": pre, "runs": [], "crashes": []}
    if not pre["invalid_indexes"]:
        for p in opts.profiles:
            report["runs"].append(load_run(cfg, alembic_dir, p, out / f"load_{p}", opts))
        cor = correct_run(cfg, alembic_dir, out / "correct", f"{cfg.prefix}_correct")
        cor.pop("lines")
        report["correct"] = cor
        for mode in crashes or []:
            report["crashes"].append(crash_run(cfg, alembic_dir, mode, out / f"crash_{mode}", cor.get("alembic_version")))
    report["verdict"], report["reasons"] = rpt.verdict(report)
    (out / "report.json").write_text(json.dumps(report, indent=2))
    (out / "report.md").write_text(rpt.render_markdown(report))
    return report


def split_cmd(s: str | None) -> list[str] | None:
    import shlex
    return shlex.split(s) if s else None
