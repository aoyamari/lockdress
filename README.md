# Lockdress

[Demo video](https://youtu.be/V-YWnv-SUIY) · [SonarCloud dashboard](https://sonarcloud.io/dashboard?id=aoyamari_lockdress&branch=main)

Overnight Postgres migration dress-rehearsal and lock/crash prover. Engine target v1: Alembic (Python).

## AI & Tooling Disclosure

Tirion generated the six checked-in migration rewrites, the overnight candidates and the PR #5 repair.
The live runs used a DeepSeek model through Tirion; the early Vertex/Gemini experiment is documented in
[the spike report](notes/SPIKE-REPORT.md). Reference rewrites are hand-written, not Tirion output.
Hermes Agent with OpenAI Codex assisted with the audit, implementation of the two-agent integration,
tests and documentation. We do not attribute the entire codebase to Tirion.

## Two-agent closed loop (separate from the overnight run)

[Live run evidence](runs/2026-12-22-closed-loop/README.md) · [PR #7](https://github.com/aoyamari/lockdress/pull/7) · [Sonar check](https://github.com/aoyamari/lockdress/runs/156918162442)

The c02 rewrite matched schema and data on 1M rows. Worst aggregate observed wait across three
profiles fell from **605.6 ms to 0 ms**. The gate passed on the first analysis (zero repairs).
An earlier no-tool attempt was rejected; both attempts are in the event log. PR #5 is the separate repair drill.

`orchestrator/closed-loop.mjs` runs two model-backed Omega `agentStep`s. **Publisher** requests a fresh
Tirion rewrite of c02, compares two PostgreSQL clones and tests three traffic profiles before opening a PR.
**Watcher** receives the PR number, SHA and replay key, then checks the same SHA in GitHub and SonarCloud.
On a repairable red gate it invokes the Tirion fix lane and repeats verification. A green gate requires no fix.
Neither agent merges. `main` requires SonarCloud Code Analysis, including for administrators.

This is a live publisher for this repository, not the offline judge command. It needs the original c02 on
`origin/main`, the seeded 1M template, GitHub write access, a configured SonarCloud project and the existing
Tirion OpenAI-compatible profile. Set `TIRION_BIN` to an executable or put `tirion` on PATH. With the model
credential loaded into the environment, use `node orchestrator/closed-loop.mjs YYYY-MM-DD-closed-loop`
with a fresh date label. This writes to the configured GitHub project; it is not a dry run.
Keep private profiles and model transcripts out of Git.

## Real overnight result: `runs/2026-12-20`

One supervised run on the build VPS, 1M-row Postgres 16, live pgbench traffic, 19 Dec 13:42 → 20:19 UTC
([`verify.json`](runs/2026-12-20/verify.json) `ok: true`):

- **6.61 h** wall clock, **99.73%** busy, largest gap between steps **0.67 s**, **0** supervisor restarts,
  **0** failed steps, 0 duplicate `done` keys, 843 unique steps (364 skipped by the deadline, by design).
- **32 live Tirion rewrites** (one per completed iteration): **25 verified OK / 7 rejected** by the two-clone +
  3-profile verifier, **$0.4582** total (1.44M tokens in / 0.77M out).
- Squawk reported no violations on `c09_backfill_update` (47.5–185.7 s aggregate observed wait).
  On `c11_safe_nullable_column` it **did warn** (`require-lock-timeout`, `require-statement-timeout`).
  The archived report filters these generic rules; “clean” there does not mean zero warnings.
  The worst longread/idle run per iteration measured **17–71 s aggregate observed wait** (sum across
  blocked queries), not an outage of that length. Maximum wait for **one query: 8.85 s**.
- Morning report: [`runs/2026-12-20/morning-report.md`](runs/2026-12-20/morning-report.md). Heartbeat branch with
  60/60 pushed commits: [`night/2026-12-20`](https://github.com/aoyamari/lockdress/tree/night/2026-12-20).

## For judges: one command (tested path first)

**Tested:** `scripts/judge-run.sh` passed from scratch on the build VPS in **54 s**
([`notes/raw/day2/plug-test-judge-run.json`](notes/raw/day2/plug-test-judge-run.json)). Needs Postgres 16 server
binaries, python3 >= 3.11, node >= 22.18:

```sh
LOCKDRESS_PG_BIN=/usr/lib/postgresql/16/bin scripts/judge-run.sh          # plug-test: Omega pipeline, kill -9 mid step, resume, audit
LOCKDRESS_PG_BIN=/usr/lib/postgresql/16/bin scripts/judge-run.sh test     # pytest + npm test
```

It creates a throwaway scram-auth cluster under `runs/judge/` (random password in a 0600 file), installs deps, seeds the
100k template and runs the chosen target. Use `PGPORT=55433` if 55432 is taken.

**Docker (included, not yet built):** `docker/Dockerfile` runs exactly `scripts/judge-run.sh`, but the build VPS has no
Docker, so the image has **never been built or run**. Treat it as a convenience, not as tested:

```sh
docker build -f docker/Dockerfile -t lockdress . && docker run --rm lockdress        # untested
```

## Honest notes

- Sonar scans `orchestrator/`, `src/`, `lockdress_py/` and `examples/`. The 6.61 h run predates the
  two-agent publisher and produced no PR. Its database crash rehearsal is separate from the
  [Omega kill-and-resume drill](notes/raw/day2/night-drill-2026-12-19-dry2.json).
- **`pgbench -d` means `--debug`**, not "database". Day 2 passed it by mistake; at 1M rows that wrote ~10 MB of debug log
  per run (±33 GB over a night). Fixed in `3f301a6`.
- **PR #1** is the Day 0 spike PR with an intentional code smell, kept open on purpose as evidence that the Sonar gate
  goes red (its CI job is green while the Sonar check-run is red). It will not be merged.
- **PR #5 is a controlled mutation test**, not an organic bug: Tirion's real rewrites (PR #2–#4) were already clean, so
  one Sonar-detectable defect (python:S1764) was seeded on purpose to prove the red → Tirion fix → green loop.
  The **organic** red → green on `main` is real: `68a61bd` turned the `main` gate red (pythonsecurity:S8705, python:S3516)
  and `5b49c53` fixed both in code (none accepted):
  [68a61bd](https://github.com/aoyamari/lockdress/commit/68a61bd) → [5b49c53](https://github.com/aoyamari/lockdress/commit/5b49c53).
- **Merge gate, positive case:** PR #2 (Tirion rewrite of c01) was merged into `main` only after its
  `SonarCloud Code Analysis` check-run on head `cb8574b` read `success` / Quality Gate passed
  ([`notes/raw/pre-night/pr2-gate-before-merge.json`](notes/raw/pre-night/pr2-gate-before-merge.json)). PR #3–#5 stay open as evidence.

## Quick start (local Postgres 16 on 55432)

```sh
make pg-start
.venv/bin/python -m lockdress_py.cli seed                       # lockdress_tpl_100k + lockdress_tpl_1m (generate_series + ANALYZE)
.venv/bin/python -m lockdress_py.cli rehearse rehearsal/migrations/v2_cic --scale 1m \
    --profiles oltp,longread,idle --crash client-check,client,postmaster,createdb --pg-ctl "scripts/pg.sh pg_ctl"
make corpus                                                      # 12-migration corpus matrix -> runs/corpus/report.md
make plug-test                                                   # Omega pipeline, kill -9 mid step, rerun, audit
.venv/bin/python -m lockdress_py.cli preflight --db mydb          # exit 3 while an invalid index exists: do not upgrade/stamp
.venv/bin/python -m lockdress_py.cli lint migrations/versions/*.py
```

The Alembic `env.py` must read its URL from `LOCKDRESS_DB_URL`. Every run works on throwaway clones
(`CREATE DATABASE … TEMPLATE … STRATEGY = FILE_COPY`, names `ld_*` / `ldtest_*` / `ldplug_*`), dropped with
`DROP DATABASE … WITH (FORCE)` right after each trial. A disk watermark guard drops every clone and stops the run when
free disk falls under 1.5 GB (`LOCKDRESS_MIN_FREE_GB`). Seeding is capped at 1M rows.

## What a rehearsal measures

- **`load` clone per traffic profile**: `oltp` (pgbench SELECT/UPDATE on orders + customers), `longread` (+ one query
  holding ACCESS SHARE for 4 s), `idle` (+ one idle-in-transaction session for 4 s). A 50 ms sampler of
  `pg_locks` + `pg_stat_activity` records, per blocked traffic query, its longest observed lock wait. **Pass
  criterion** (every run): summed observed wait ≤ 500 ms and no single query waiting > 250 ms. The coarse Day 1
  metric (waiters × interval) is still reported. `--repeat N` reruns each cell and reports median [min–max].
  Also: the migration's own wait, p99/max latency, strong locks; `relfilenode` before/after shows table rewrites.
- **`correct` clone (no traffic)**: catalog fingerprint (columns, indexes with validity, constraints) + per-table data
  checksums. The two-clone verifier runs an original and its rewrite on two separate clones and requires 0 diff.
- **Crash matrix**: `client-check` / `client` (kill -9 of Alembic mid CREATE INDEX CONCURRENTLY, with and without
  `client_connection_check_interval`; orphan CIC backends detected), `postmaster` (`pg_ctl stop -m immediate`, restart,
  WAL replay), `createdb` (kill mid `CREATE DATABASE … TEMPLATE`; orphan `base/<oid>` dirs detected and reclaimed).
  After an index crash a naive retry runs on a copy to show the `IF NOT EXISTS` trap (rc 0 over an INVALID index), then
  recovery drops invalid indexes concurrently and retries twice.
- **Lint** (LD001–LD007) classifies a migration as `rewrite`, `needs-human` (ALTER TYPE, volatile default, backfill:
  never rewritten automatically) or `safe`.

## Corpus and rewrites

`corpus/cNN_*/` holds 12 Alembic migrations with `meta.json` labels. `reference_rewrite.py` files are **hand-written
references**, not model output; `tirion_rewrite.py` files (when present) come from `scripts/tirion-deepseek.sh`.
Strong-lock DDL in a rewrite goes through `_ddl()`: wait lock-free until no long transaction holds the table, then
`lock_timeout = 100ms` with retry. CONCURRENTLY builds never get a `lock_timeout` (it would leave an INVALID index).

**Static baseline**: every corpus entry is also rendered to SQL (`alembic upgrade --sql`, bookkeeping stripped) and
linted by [squawk](https://squawkhq.com) 2.75.0 (`scripts/get-squawk.sh`, pinned sha256). The matrix shows where squawk
and the rehearsal disagree (e.g. a full-table `UPDATE` has no squawk lock rule; a "safe" nullable column still queues
behind a long transaction).

## Publisher and Sonar fix lane

`lockdress publish` turns one verified corpus entry into one PR: deterministic branch `lockdress/<slug>-<base sha>`,
commit pinned to the base commit's author date (same sha on every rerun), `Replay-Key:` trailer in commit and PR body.
Before pushing or opening anything it reconciles with the remote (`git ls-remote` + open PRs carrying the key), so a
kill -9 after the push or after the PR never yields a duplicate. The PR body is a before/after evidence table built
from the entry JSON (lock modes, observed/max wait, 2-clone diff, crash results, squawk).

`lockdress sonar-lane` reads the gate from the **SonarCloud check-run on the PR head SHA** (fail-closed; the CI job can
be green while the gate is red) and the analysis SHA from `api/project_pull_requests/list`. Red gate → PR issues and
hotspots → headless Tirion patch (`scripts/tirion-fix.sh`) → Lockdress re-verifies the patch (lint, two-clone verify,
load runs) → fast-forward push → wait for the new head's check-run. At most 2 rounds, then `needs-human`.

## Overnight run and morning report

Replace `YYYY-MM-DD-new` with a fresh run name; do not reuse an archived evidence directory.

```sh
LOCKDRESS_NIGHT_DEADLINE_EPOCH=$(( $(date +%s) + 23400 )) \
  scripts/run-night-supervised.sh --name YYYY-MM-DD-new --iterations 60 --scale 1m --heartbeat-branch night/YYYY-MM-DD-new
```

`orchestrator/night.mjs` runs, per iteration, every corpus entry, one fresh **Tirion rewrite** (rotating c01..c06,
written to `runs/<name>/tirion/i<N>/<slug>.py`, never over `corpus/`; diagnosed as identical to the accepted rewrite or
different → two-clone + 3-profile verifier; an API failure is recorded as `tirion_unavailable` and the night goes on),
then a **heartbeat** that commits `runs/<name>/{ledger,events}.jsonl` to the branch `night/<name>` with git plumbing and
pushes it (never forced, the checked-out branch is untouched; a failed push is an event, the next heartbeat catches up).
Iteration 1 also runs a crash rehearsal (`injected_crash: true` in `events.jsonl`). Every step is an Omega step over the
fsync ledger: rerun with the same name to resume.

- **Deadline:** past `LOCKDRESS_NIGHT_DEADLINE_EPOCH`, the remaining entry/Tirion steps record `{"skipped": "deadline"}`
  in the ledger, so the morning report, `verify-run` and the final heartbeat still run and the workflow ends `succeeded`.
- **Supervisor:** `scripts/run-night-supervised.sh` detaches with `setsid` and resumes after a non-zero exit (max 5
  restarts, 15 s apart; restarts Postgres first if it stopped answering).
- **Provenance:** the `start` event records `git rev-parse HEAD` and the sha256 of every `corpus/*/*.py`; each step
  event records `ms` and `disk_free_gb`.
- **Verify:** `python scripts/verify-run.py runs/<name>` writes `verify.json`: wall clock, busy ratio
  (sum of step time / wall, target ≥ 95%), largest gap between steps (< 120 s), unique steps, duplicate `done` keys
  (must be 0), no sleep/timer in `orchestrator/` or `lockdress_py/night.py`, Tirion cost, heartbeats.
- **Morning report:** `runs/<name>/morning-report.md`, rendered from the ledger alone: "What went wrong overnight" first,
  then the per-migration table, Tirion in the loop, crash recovery and the Sonar PR gate per head SHA.
- **Evidence in git:** `scripts/commit-run-summary.sh <name>` force-adds only
  `runs/<name>/{ledger.jsonl,events.jsonl,morning-report.md,night.json,verify.json}` (never the heavy `i<N>/` folders).

## Durable pipeline (Omega)

`orchestrator/pipeline.mjs` runs each trial step (`lint → load → correct → report`) as an `@future-agi/omega-core`
1.5.0 tool step with a `FileWorkflowRunStore` checkpointer (durability `sync`); `lockdress_py/ledger.py` keeps an
fsync'd JSONL ledger keyed by `(migration, scale, profile, step)` so a finished step is never redone. Step processes
die with the orchestrator (`PR_SET_PDEATHSIG`) and every start sweeps orphan `ldplug_*` clones.

## Dev

```sh
npm ci && npm run typecheck && mkdir -p coverage && npm test
uv venv .venv && uv pip install --python .venv/bin/python -e . pytest pytest-cov
.venv/bin/python -m pytest --cov --cov-report=xml:coverage/coverage.xml
```

License: MIT.
