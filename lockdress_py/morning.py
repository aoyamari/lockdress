"""Morning report, built only from ledger records (no DB, no clock, no model): the same ledger always renders
the same Markdown. Section one is always "What went wrong overnight"."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from . import corpus as C
from . import report as rpt
from .ledger import audit

ORDER = {"needs-human": 0, "rejected": 1, "safe (blocked under load)": 2, "rewritten+verified": 3, "safe": 4}


def _done(records: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    return [r for r in records if r["key"].startswith(prefix) and r["status"] == "done"]


def interrupted(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Steps whose `started` was followed by another `started` before any `done`: a crash, recovered by a rerun
    if a `done` follows, otherwise still open."""
    out: dict[str, dict[str, Any]] = {}
    state: dict[str, str] = {}
    for r in records:
        k, st = r["key"], r["status"]
        if st == "started":
            if state.get(k) == "started":
                out.setdefault(k, {"key": k, "restarts": 0, "recovered": False})["restarts"] += 1
            state[k] = "started"
        elif st == "done":
            if k in out:
                out[k]["recovered"] = True
            state[k] = "done"
    for k, s in state.items():  # started and never finished: an open failure
        if s == "started" and k not in out:
            out[k] = {"key": k, "restarts": 0, "recovered": False}
    return [out[k] for k in sorted(out)]


def publish_crashes(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Publish attempts that died before `done` (a new `reconciled` of the same key, or none at all)."""
    open_: dict[str, list[str]] = {}
    out = []
    for r in records:
        k, st = r["key"], r["status"]
        if not k.startswith("publish|"):
            continue
        if st == "reconciled":
            if k in open_:
                out.append({"key": k, "last": open_[k][-1], "recovered": True})
            open_[k] = [st]
        elif st == "done":
            open_.pop(k, None)
        elif k in open_:
            open_[k].append(st)
    out += [{"key": k, "last": v[-1], "recovered": False} for k, v in open_.items()]
    return out


def _entries(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen = set()
    for r in _done(records, "night|entry|"):
        if r["key"] in seen or "skipped" in r["result"]:
            continue
        seen.add(r["key"])
        by[r["result"]["slug"]].append(r["result"])
    return {k: sorted(v, key=lambda e: e.get("iteration", 0)) for k, v in sorted(by.items())}


def _worst_runs(es: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [r for e in es for r in (e.get(kind) or [])]


def _range(runs: list[dict[str, Any]], f) -> str:
    if not runs:
        return "-"
    vals = sorted(f(r) for r in runs)
    return f"{vals[0]:g}" if vals[0] == vals[-1] else f"{vals[0]:g}–{vals[-1]:g}"


def _tirion(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for r in _done(records, "night|tirion|"):
        if r["key"] not in seen and "skipped" not in r["result"]:
            seen.add(r["key"])
            out.append(r["result"])
    return sorted(out, key=lambda t: (t.get("iteration", 0), t["slug"]))


def deadline_skips(records: list[dict[str, Any]]) -> int:
    return len({r["key"] for r in records if r["status"] == "done" and r["result"].get("skipped") == "deadline"})


def tirion_lines(records: list[dict[str, Any]]) -> list[str]:
    ts = _tirion(records)
    if not ts:
        return ["- no Tirion step in this ledger"]
    out = ["| iteration | migration | outcome | tokens in / out | est. USD | diagnose | verifier |",
           "|---|---|---|---|---|---|---|"]
    for t in ts:
        v = t.get("verify")
        ver = "-" if not v else ("ok" if v.get("ok") else f"**rejected** {v.get('error', '')}".strip())
        out.append(f"| {t['iteration']} | {t['slug']} | {t.get('status')} ({t.get('outcome')}) | "
                   f"{t.get('input_tokens') or 0} / {t.get('output_tokens') or 0} | {t.get('est_usd') or 0:.4f} | "
                   f"{t.get('diagnose') or '-'} | {ver} |")
    out.append(f"- total est. cost ${sum(t.get('est_usd') or 0 for t in ts):.4f} over {len(ts)} Tirion run(s); "
               "candidates live in runs/<name>/tirion/, corpus/ is never overwritten")
    return out


def migration_outcome(es: list[dict[str, Any]]) -> str:
    """Worst outcome over all iterations (one rejected iteration rejects the migration)."""
    return min((C.outcome(e) for e in es), key=lambda o: ORDER.get(o, -1))


def went_wrong(records: list[dict[str, Any]], entries: dict[str, list[dict[str, Any]]]) -> list[str]:
    out = []
    for it in interrupted(records):
        if it["recovered"]:
            out.append(f"crash recovered: `{it['key']}` was interrupted {it['restarts']}× (kill -9 / restart) "
                       "and completed on rerun; finished steps were not redone")
        else:
            out.append(f"**open failure**: `{it['key']}` started and never finished")
    for pc in publish_crashes(records):
        if pc["recovered"]:
            out.append(f"publisher crash recovered: `{pc['key']}` died after `{pc['last']}`; the rerun reconciled with "
                       "the remote (no second push, exactly one PR)")
        else:
            out.append(f"**open publisher failure**: `{pc['key']}` stopped after `{pc['last']}`")
    for slug, es in entries.items():
        for e in es:
            o, it = C.outcome(e), e.get("iteration", 1)
            if o == "needs-human":
                if it == 1:
                    out.append(f"needs-human: `{slug}` ({e['pattern']}) — not rewritten automatically "
                               f"(lint {','.join(e['rules'])})")
            elif o == "rejected":
                v = e.get("verify") or {}
                why = []
                if v and not v.get("identical"):
                    why.append(f"verifier diff: {len(v.get('schema_diff', []))} schema / {len(v.get('data_diff', []))} data")
                bad = [r for r in e.get("rewrite") or [] if not rpt.run_ok(r)]
                for r in bad:
                    why.append(f"{r['profile']} r{r.get('rep', 1)}: {C._observed(r):g} ms observed, "
                               f"max wait {r['load']['max_wait_ms']:g} ms, rc {r['rc']}")
                if not e.get("rewrite"):
                    why.append("; ".join(e.get("notes", [])) or "no rewrite")
                out.append(f"rejected by Verifier: `{slug}` iteration {it}: " + "; ".join(why))
            elif o == "safe (blocked under load)":
                out.append(f"'safe' migration blocked traffic: `{slug}` iteration {it}: " + "; ".join(e["notes"]))
        if es and "missed" in (es[0].get("squawk_vs_runtime") or ""):
            out.append(f"static linter blind spot: squawk passes `{slug}` but the rehearsal measured blocking")
    for t in _tirion(records):
        if t.get("status") == "tirion_unavailable":
            out.append(f"Tirion unavailable in iteration {t['iteration']} (`{t['slug']}`): "
                       f"{t.get('error') or 'outcome ' + str(t.get('outcome'))}; the night went on")
        elif (t.get("verify") or {}).get("ok") is False:
            out.append(f"fresh Tirion rewrite rejected by Verifier: `{t['slug']}` iteration {t['iteration']}")
    for r in _done(records, "night|crash|"):
        res = r["result"]
        for c in res["crashes"]:
            if not c["converged"] or not c["fingerprint_equal"]:
                out.append(f"**crash recovery failed**: `{res['slug']}` {c['mode']}")
    for r in _done(records, "sonar|"):
        if r["result"]["state"] != "pass":
            out.append(f"Sonar fix lane needs-human on PR head `{r['result']['head_sha'][:12]}`: {r['result'].get('reason')}")
    for r in _done(records, "publish|"):
        if r["result"].get("action") == "needs-human":
            out.append(f"publisher needs-human: {r['result']['reason']}")
    return out or ["nothing: no failed step, no crash, no rejected cell"]


def render(records: list[dict[str, Any]]) -> str:
    entries = _entries(records)
    a = audit(records)
    iters = sorted({e.get("iteration", 1) for es in entries.values() for e in es})
    out = ["# Lockdress morning report", "",
           f"Built from {len(records)} ledger records only. {len(entries)} migrations × {len(iters)} iteration(s); "
           f"{a['keys_done']} steps done, {len(a['repeated_completed_steps'])} completed steps repeated, "
           f"{a['skipped_reinvocations']} re-invocations answered from the ledger.", "",
           "## What went wrong overnight", ""]
    out += [f"- {x}" for x in went_wrong(records, entries)]
    out += ["", "## Per migration", "",
            f"Observed wait ms = sum of each blocked traffic query's longest observed lock wait; ranges are min–max over "
            f"every run of every iteration. Pass: ≤ {rpt.OBSERVED_MS_BUDGET} ms observed and ≤ {rpt.MAX_WAIT_MS_BUDGET} ms "
            "per query in every run.", "",
            "| migration | outcome | runs | before: observed / max wait ms | after: observed / max wait ms | verify | squawk (lock rules) | squawk vs rehearsal |",
            "|---|---|---|---|---|---|---|---|"]
    for slug, es in entries.items():
        o, rw = _worst_runs(es, "original"), _worst_runs(es, "rewrite")
        vs = [e.get("verify") for e in es if e.get("verify")]
        ver = "-" if not vs else ("0 diff" if all(v["identical"] for v in vs)
                                  else f"**diff in {sum(not v['identical'] for v in vs)}/{len(vs)}**")
        sq = es[0].get("squawk") or {}
        out.append(f"| {slug} | {migration_outcome(es)} | {len(o)} + {len(rw)} | "
                   f"{_range(o, C._observed)} / {_range(o, lambda r: r['load']['max_wait_ms'])} | "
                   f"{_range(rw, C._observed)} / {_range(rw, lambda r: r['load']['max_wait_ms'])} | {ver} | "
                   f"{C._squawk_cell(sq)} | {es[0].get('squawk_vs_runtime', 'n/a')} |")
    out += ["", "## Tirion in the loop (fresh rewrite per iteration)", ""] + tirion_lines(records)
    out.append(f"- deadline: {deadline_skips(records)} step(s) skipped after LOCKDRESS_NIGHT_DEADLINE_EPOCH")
    crashes = _done(records, "night|crash|")
    out += ["", "## Crash recovery", ""]
    if not crashes:
        out.append("- no crash rehearsal in this ledger")
    for r in crashes:
        res = r["result"]
        for c in res["crashes"]:
            nv = c.get("naive_retry") or {}
            out.append(f"- `{res['slug']}` ({res['rewrites']} rewrite) **{c['mode']}** at `{c.get('phase_at_crash') or '-'}`: "
                       f"invalid after crash: {', '.join(c['invalid_after_crash']) or 'none'}; naive retry left invalid: "
                       f"{', '.join(nv.get('invalid_after', [])) or 'none'}; recovery "
                       f"{'converged' if c['converged'] else '**did not converge**'}, fingerprint = clean: "
                       f"{'yes' if c['fingerprint_equal'] else '**no**'}")
    resumes = [x for x in interrupted(records) if x["recovered"]]
    out.append(f"- orchestrator kill -9 resumes: {len(resumes)} step(s) interrupted and redone, "
               f"{len(a['repeated_completed_steps'])} completed step(s) repeated")
    out += ["", "## Pull requests and Sonar gate (check-run on head SHA)", ""]
    pubs = _done(records, "publish|")
    sonar = [r for r in records if r["key"].startswith("sonar|") and r["status"] in ("gate", "pushed", "done")]
    if not pubs and not sonar:
        out.append("- no PR published from this ledger")
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in sonar:
        by_key[r["key"].rsplit("|", 1)[-1]].append(r)
    shown: set[str] = set()
    for r in pubs:
        p = r["result"]
        reruns = sum(1 for x in pubs if x["result"].get("replay_key") == p.get("replay_key")) - 1
        if p.get("replay_key") in shown:
            continue
        shown.add(p.get("replay_key"))
        out.append(f"- PR #{p.get('pr', '-')} `{p.get('branch')}`: {p['action']}"
                   + (f", {reruns} rerun(s) reused it" if reruns else ""))
        out += _sonar_lines(by_key.pop(p.get("replay_key"), []))
    for key, rs in sorted(by_key.items()):
        out.append(f"- Sonar lane for replay key `{key}`")
        out += _sonar_lines(rs)
    return "\n".join(out) + "\n"


def _sonar_lines(rs: list[dict[str, Any]]) -> list[str]:
    out = []
    for r in rs:
        res = r["result"]
        if r["status"] == "gate":
            out.append(f"  - round {res['round']}: head `{res['sha'][:12]}` → gate **{res['state']}**"
                       f" (check-run conclusion {res.get('conclusion')})")
        elif r["status"] == "pushed":
            out.append(f"  - fix round {res['round']} pushed `{res['sha'][:12]}` ({res['issues']} Sonar finding(s) sent to Tirion)")
        else:
            out.append(f"  - lane result: **{res['state']}** at head `{res['head_sha'][:12]}`")
    return out


def write_report(records: list[dict[str, Any]], out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    p = out / "morning-report.md"
    p.write_text(render(records))
    return p
