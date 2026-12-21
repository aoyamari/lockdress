# Short live run · c02 unique index

[Generated report](report.md) · [Migration PR #7](https://github.com/aoyamari/lockdress/pull/7) · [Actions](https://github.com/aoyamari/lockdress/actions/runs/50841878794) · [Sonar check](https://github.com/aoyamari/lockdress/runs/156918162442)

`2026-12-22-closed-loop` is a run label, not a timestamp. The live events are from **21 Dec 2026 UTC**.
This is not the [6.61-hour overnight rehearsal](../2026-12-20/morning-report.md) or the [PR #5 mutation test](../../notes/raw/day2/sonar-lane-pr5.json).

## What actually ran

- [Events](events.jsonl), lines 1–3: both models returned text without a tool call. Omega finished its steps, but the application rejected the attempt. No Tirion job, PostgreSQL work or PR resulted. A workflow status alone is not a passing verdict.
- Lines 4–11: with the scoped tools required (orchestrator source in `7265747`), Publisher called `rehearse_publish` and Watcher called `watch_gate`. From the first recorded tool request to confirmed success: **4 min 43 s**. The live run used the working tree; the target application's base was `86fc8cf`.
- [Ledger](ledger.jsonl): one fresh Tirion candidate, two-clone comparison, traffic measurements, deterministic publication and gate verdict. The publisher pins Git author/committer dates to the base for replay. Use event timestamps and GitHub check times for elapsed time.
- [Tirion receipts](tirion-receipts.jsonl) are a field-filtered extract containing timestamps, model, completed tool names, usage and outcome. Raw stream SHA-256: `258b9a56f68124d7c94a0e09d20f9e436ce5996dc006b1d6a2031b8cb26a511f`. Raw model payloads and private Omega state are not published.
- [Handoff](handoff.json) binds the verified candidate digest to the PR, commit and replay key. [Gate result](lane.json) records the same SHA from GitHub and SonarCloud: green on round 0, **no fixer invoked**, no automatic merge. This check is for the sample migration PR only, not the separate `main` scan.

## PostgreSQL 16 · 1M rows

[Verifier output](pg/c02_unique_index_sql/entry.json) · [Candidate](candidate/tirion_rewrite.py)

Profile | Transactions before → after | Aggregate observed wait (ms) | Max individual wait (ms)
---|---:|---:|---:
oltp | 10152 → 12988 | 542.5 → 0 | 68.8 → 0.0
longread | 10684 → 17353 | 445.5 → 0 | 56.9 → 0.0
idle | 12090 → 14279 | 605.6 → 0 | 76.5 → 0.0

All six runs returned 0, with no sampler errors or invalid indexes. Schema and data fingerprints matched. Transaction totals are not throughput comparisons: the measurement windows differ. Zero observed wait is not a guarantee for other workloads. This short run did not test a process restart.

To verify the candidate against GitHub, fetch the PR head and compare the digest to `candidate_sha256` in `handoff.json`:

```sh
git fetch origin refs/pull/7/head
git show FETCH_HEAD:examples/target_app/versions/c02_unique_index_sql.py | sha256sum
sha256sum runs/2026-12-22-closed-loop/candidate/tirion_rewrite.py
```
