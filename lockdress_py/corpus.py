"""Corpus matrix: static class -> rehearsal of the original per profile -> for `rewrite` entries, the rewrite
under the same profiles + two-clone verification. `needs-human` entries are never rewritten."""
from __future__ import annotations

import datetime as dt
import json
import statistics
from pathlib import Path
from typing import Any

from . import db as D
from . import report as rpt
from . import squawk as SQ
from .lint import classify, lint_source
from .migrations import build_dir
from .rehearse import LoadOpts, load_run, verify_pair

REWRITE_FILES = {"reference": "reference_rewrite.py", "tirion": "tirion_rewrite.py"}


def entries(root: Path, only: list[str] | None = None) -> list[dict[str, Any]]:
    out = []
    for meta in sorted(root.glob("*/meta.json")):
        m = json.loads(meta.read_text())
        if only and m["slug"] not in only:
            continue
        out.append({**m, "dir": meta.parent})
    return out


def _observed(r: dict[str, Any]) -> float:
    return r["load"].get("blocked_ms_observed", r["load"]["blocked_ms"])


def _worst(runs: list[dict[str, Any]]) -> dict[str, Any]:
    return max(runs, key=lambda r: (not rpt.run_ok(r), _observed(r), r["load"]["max_wait_ms"]))


def runs_blocked(runs: list[dict[str, Any]]) -> bool:
    """Rehearsal saw traffic blocked beyond the per-query criterion in at least one run."""
    return any(not rpt.load_ok(r["load"]) for r in runs)


def _load_runs(cfg: D.Config, adir: Path, d: Path, tag: str, opts: LoadOpts, repeat: int) -> list[dict[str, Any]]:
    out = []
    for p in opts.profiles:
        for i in range(repeat):
            sub = d / (f"{tag}_{p}" if repeat == 1 else f"{tag}_{p}_r{i + 1}")
            out.append({**load_run(cfg, adir, p, sub, opts), "rep": i + 1})
    return out


def run_entry(cfg: D.Config, e: dict[str, Any], out: Path, opts: LoadOpts, rewrites: str,
              repeat: int = 1) -> dict[str, Any]:
    d = out / e["slug"]
    src = e["dir"] / "migration.py"
    findings = lint_source(src.read_text())
    static = classify(findings)
    orig_dir = build_dir(src, d / "alembic_orig")
    res: dict[str, Any] = {"slug": e["slug"], "label": e["class"], "pattern": e["pattern"], "static": static,
                           "rules": sorted({f.rule for f in findings}), "repeat": repeat,
                           "squawk": SQ.baseline(cfg.alembic_cmd, src, d / "squawk"),
                           "original": _load_runs(cfg, orig_dir, d, "orig", opts, repeat)}
    notes: list[str] = []
    if static == "needs-human":
        notes.append("needs-human: not sent for automatic rewrite")
    elif static == "rewrite" and e["class"] != "safe":
        rw = e["dir"] / REWRITE_FILES[rewrites]
        if not rw.exists():
            notes.append(f"no {rewrites} rewrite available")
        else:
            rw_dir = build_dir(rw, d / "alembic_rw")
            res["rewrite_source"] = rewrites
            res["rewrite_static"] = classify(lint_source(rw.read_text()))
            res["rewrite"] = _load_runs(cfg, rw_dir, d, "rw", opts, repeat)
            res["verify"] = verify_pair(cfg, orig_dir, rw_dir, d / "verify")
    blocked = runs_blocked(res["original"])
    res["squawk_vs_runtime"] = SQ.compare(res["squawk"], blocked)
    if static != "safe" and e["class"] == "safe" and not blocked:
        notes.append("static false positive: flagged by lint, rehearsal shows no blocking")
    if e["class"] == "safe" and blocked:
        worst = _worst(res["original"])
        notes.append(f"'safe' migration still blocked traffic under {worst['profile']} "
                     f"({_observed(worst)} ms observed, max wait {worst['load']['max_wait_ms']} ms): "
                     "needs lock_timeout + retry")
    res["notes"] = notes
    res["ok"] = _entry_ok(res)
    (d / "entry.json").write_text(json.dumps(res, indent=2, default=str))
    return res


def outcome(res: dict[str, Any]) -> str:
    """Morning-report class: safe / rewritten+verified / needs-human / rejected."""
    if res["label"] == "needs-human" or res["static"] == "needs-human":
        return "needs-human"
    if res.get("rewrite") is not None:
        return "rewritten+verified" if res["ok"] else "rejected"
    if res["label"] == "safe":
        return "safe" if res["ok"] and not runs_blocked(res["original"]) else "safe (blocked under load)"
    return "rejected"


def _entry_ok(res: dict[str, Any]) -> bool:
    """The tool behaved: label respected, rewrites verified identical and within the wait criterion in every run."""
    if res["label"] == "needs-human":
        return res["static"] == "needs-human" and "rewrite" not in res
    if res["label"] == "rewrite":
        rw = res.get("rewrite")
        return bool(rw) and res["verify"]["identical"] and all(rpt.run_ok(r) for r in rw)
    return all(r["rc"] == 0 for r in res["original"])


def run_corpus(cfg: D.Config, root: Path, out: Path, opts: LoadOpts, rewrites: str = "reference",
               only: list[str] | None = None, repeat: int = 1) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    results = []
    for e in entries(root, only):
        results.append(run_entry(cfg, e, out, opts, rewrites, repeat))
        (out / "partial.json").write_text(json.dumps(results, indent=2, default=str))
    ok = all(r["ok"] for r in results)
    rep = {"started_at": started, "template": cfg.template, "profiles": opts.profiles, "rewrites": rewrites,
           "repeat": repeat, "criterion": {"observed_ms": rpt.OBSERVED_MS_BUDGET, "max_wait_ms": rpt.MAX_WAIT_MS_BUDGET,
                                           "sample_interval_ms": rpt.SAMPLE_INTERVAL_MS},
           "results": results, "ok": ok, "summary": f"{sum(r['ok'] for r in results)}/{len(results)} entries ok"}
    (out / "report.json").write_text(json.dumps(rep, indent=2, default=str))
    (out / "report.md").write_text(render(rep))
    return rep


def _spread(vals: list[float]) -> str:
    vals = sorted(vals)
    if len(vals) == 1:
        return f"{vals[0]:g}"
    return f"{statistics.median(vals):g} [{vals[0]:g}–{vals[-1]:g}]"


def _cell(runs: list[dict[str, Any]] | None, profiles: list[str]) -> str:
    """Per profile: observed wait ms median [min–max] / worst max wait; `!` rc != 0, `✗` fails the criterion."""
    if not runs:
        return "-"
    parts = []
    for p in profiles:
        rs = [r for r in runs if r["profile"] == p]
        if not rs:
            continue
        mark = "!" if any(r["rc"] != 0 for r in rs) else ("✗" if not all(rpt.run_ok(r) for r in rs) else "")
        parts.append(f"{_spread([_observed(r) for r in rs])} / {max(r['load']['max_wait_ms'] for r in rs):g}{mark}")
    return "<br>".join(parts)


def _coarse(runs: list[dict[str, Any]] | None) -> str:
    return "-" if not runs else str(max(r["load"]["blocked_ms"] for r in runs))


def _squawk_cell(sq: dict[str, Any]) -> str:
    if not sq.get("available"):
        return "n/a"
    if sq.get("rc"):
        return "n/a (--sql failed)"
    return ", ".join(sq["hazard_rules"]) or "clean"


def render(rep: dict[str, Any]) -> str:
    prof = " / ".join(rep["profiles"])
    crit = rep.get("criterion", {"observed_ms": rpt.OBSERVED_MS_BUDGET, "max_wait_ms": rpt.MAX_WAIT_MS_BUDGET,
                                 "sample_interval_ms": rpt.SAMPLE_INTERVAL_MS})
    out = [f"# Lockdress corpus matrix — {rep['summary']}", "",
           f"template `{rep['template']}` · profiles {prof} · rewrites: **{rep['rewrites']}** · "
           f"{rep.get('repeat', 1)} run(s) per cell · started {rep['started_at']}", "",
           f"Cells, one line per profile ({prof}): **observed wait ms** (sum over blocked traffic queries of each query's "
           f"longest observed lock wait; median [min–max] over runs) / **worst single-query wait ms**. "
           f"Pass = every run ≤ {crit['observed_ms']} ms observed and ≤ {crit['max_wait_ms']} ms per query "
           f"(sampler every {crit['sample_interval_ms']} ms). `✗` fails, `!` alembic rc != 0. "
           f"Coarse = Day 1 metric (waiters × interval, worst run).", "",
           "| migration | label | lockdress lint | squawk (lock rules) | original | rewrite | coarse orig → rw | 2-clone verify | squawk vs runtime | outcome |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rep["results"]:
        v = r.get("verify")
        ver = "-" if not v else ("identical (0 diff)" if v["identical"] else f"**diff** {len(v['schema_diff'])} schema / {len(v['data_diff'])} data")
        out.append(f"| {r['slug']} | {r['label']} | {r['static']} {','.join(r['rules'])} | {_squawk_cell(r.get('squawk', {}))} | "
                   f"{_cell(r['original'], rep['profiles'])} | {_cell(r.get('rewrite'), rep['profiles'])} | "
                   f"{_coarse(r['original'])} → {_coarse(r.get('rewrite'))} | {ver} | {r.get('squawk_vs_runtime', 'n/a')} | "
                   f"{outcome(r)}{'' if r['ok'] else ' **(not ok)**'} |")
    out += ["", "## Details", ""]
    for r in rep["results"]:
        worst = _worst(r["original"])
        ld = worst["load"]
        line = (f"- **{r['slug']}**: worst original run `{worst['profile']}` r{worst.get('rep', 1)}: "
                f"{_observed(worst)} ms observed over {ld['blocked_queries']} queries, max wait {ld['max_wait_ms']} ms, "
                f"coarse {ld['blocked_ms']} ms, max latency {ld['max_latency_ms']} ms, migration {ld['migration_ms']} ms, "
                f"rewritten tables: {', '.join(worst.get('rewritten', [])) or '-'}")
        if r.get("rewrite"):
            w2 = _worst(r["rewrite"])
            line += (f"; rewrite worst `{w2['profile']}` r{w2.get('rep', 1)}: {_observed(w2)} ms observed, "
                     f"max wait {w2['load']['max_wait_ms']} ms, migration {w2['load']['migration_ms']} ms")
        if r["notes"]:
            line += ". " + "; ".join(r["notes"])
        out.append(line)
    return "\n".join(out) + "\n"
