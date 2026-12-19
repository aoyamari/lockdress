"""Corpus matrix: static class -> rehearsal of the original per profile -> for `rewrite` entries, the rewrite
under the same profiles + two-clone verification. `needs-human` entries are never rewritten."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from . import db as D
from . import report as rpt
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


def _max_blocked(runs: list[dict[str, Any]]) -> int:
    return max((r["load"]["blocked_ms"] for r in runs), default=0)


def run_entry(cfg: D.Config, e: dict[str, Any], out: Path, opts: LoadOpts, rewrites: str) -> dict[str, Any]:
    d = out / e["slug"]
    src = e["dir"] / "migration.py"
    findings = lint_source(src.read_text())
    static = classify(findings)
    orig_dir = build_dir(src, d / "alembic_orig")
    res: dict[str, Any] = {"slug": e["slug"], "label": e["class"], "pattern": e["pattern"], "static": static,
                           "rules": sorted({f.rule for f in findings}),
                           "original": [load_run(cfg, orig_dir, p, d / f"orig_{p}", opts) for p in opts.profiles]}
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
            res["rewrite"] = [load_run(cfg, rw_dir, p, d / f"rw_{p}", opts) for p in opts.profiles]
            res["verify"] = verify_pair(cfg, orig_dir, rw_dir, d / "verify")
    budget = rpt.BLOCKED_MS_BUDGET
    if static != "safe" and e["class"] == "safe" and _max_blocked(res["original"]) <= budget:
        notes.append("static false positive: flagged by lint, rehearsal shows no blocking")
    if e["class"] == "safe" and _max_blocked(res["original"]) > budget:
        worst = max(res["original"], key=lambda r: r["load"]["blocked_ms"])
        notes.append(f"'safe' migration still blocked traffic under {worst['profile']} "
                     f"({worst['load']['blocked_ms']} ms): needs lock_timeout + retry")
    res["notes"] = notes
    res["ok"] = _entry_ok(res)
    (d / "entry.json").write_text(json.dumps(res, indent=2, default=str))
    return res


def _entry_ok(res: dict[str, Any]) -> bool:
    """The tool behaved: label respected, rewrites verified identical and under budget in every profile."""
    if res["label"] == "needs-human":
        return res["static"] == "needs-human" and "rewrite" not in res
    if res["label"] == "rewrite":
        rw = res.get("rewrite")
        return bool(rw) and res["verify"]["identical"] and all(rpt.run_ok(r) for r in rw)
    return all(r["rc"] == 0 for r in res["original"])


def run_corpus(cfg: D.Config, root: Path, out: Path, opts: LoadOpts, rewrites: str = "reference",
               only: list[str] | None = None) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    results = []
    for e in entries(root, only):
        results.append(run_entry(cfg, e, out, opts, rewrites))
        (out / "partial.json").write_text(json.dumps(results, indent=2, default=str))
    ok = all(r["ok"] for r in results)
    rep = {"started_at": started, "template": cfg.template, "profiles": opts.profiles, "rewrites": rewrites,
           "results": results, "ok": ok, "summary": f"{sum(r['ok'] for r in results)}/{len(results)} entries ok"}
    (out / "report.json").write_text(json.dumps(rep, indent=2, default=str))
    (out / "report.md").write_text(render(rep))
    return rep


def _cell(runs: list[dict[str, Any]] | None) -> str:
    if not runs:
        return "-"
    return " / ".join(f"{r['load']['blocked_ms']}" + ("!" if r["rc"] != 0 else "") for r in runs)


def render(rep: dict[str, Any]) -> str:
    prof = " / ".join(rep["profiles"])
    out = [f"# Lockdress corpus matrix — {rep['summary']}", "",
           f"template `{rep['template']}` · profiles {prof} · rewrites: **{rep['rewrites']}** · started {rep['started_at']}", "",
           f"Cells: traffic blocked ms per profile ({prof}); `!` = alembic rc != 0. Budget {rpt.BLOCKED_MS_BUDGET} ms.", "",
           "| migration | label | static | original blocked ms | rewrite blocked ms | 2-clone verify | rewritten tables (orig) | ok |",
           "|---|---|---|---|---|---|---|---|"]
    for r in rep["results"]:
        v = r.get("verify")
        ver = "-" if not v else ("identical (0 diff)" if v["identical"] else f"**diff** {len(v['schema_diff'])} schema / {len(v['data_diff'])} data")
        rw_tables = sorted({t for x in r["original"] for t in x.get("rewritten", [])})
        out.append(f"| {r['slug']} | {r['label']} | {r['static']} {','.join(r['rules'])} | {_cell(r['original'])} | "
                   f"{_cell(r.get('rewrite'))} | {ver} | {', '.join(rw_tables) or '-'} | {'yes' if r['ok'] else '**no**'} |")
    out += ["", "## Details", ""]
    for r in rep["results"]:
        worst = max(r["original"], key=lambda x: x["load"]["blocked_ms"])
        ld = worst["load"]
        line = (f"- **{r['slug']}**: worst original profile `{worst['profile']}`: {ld['blocked_ms']} blocked ms, "
                f"{ld['blocked_queries']} queries blocked, max wait {ld['max_wait_ms']} ms, p99 {ld['p99_ms']} ms, "
                f"max latency {ld['max_latency_ms']} ms, migration {ld['migration_ms']} ms")
        if r.get("rewrite"):
            w2 = max(r["rewrite"], key=lambda x: x["load"]["blocked_ms"])
            line += (f"; rewrite worst `{w2['profile']}`: {w2['load']['blocked_ms']} blocked ms, "
                     f"migration {w2['load']['migration_ms']} ms")
        if r["notes"]:
            line += ". " + "; ".join(r["notes"])
        out.append(line)
    return "\n".join(out) + "\n"
