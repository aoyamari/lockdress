# Lockdress

Overnight Postgres migration dress-rehearsal and lock/crash prover. Engine target v1: Alembic (Python).

Status: Day 2 build (Night Shift hackathon). See `notes/DAY2-REPORT.md`, `notes/DAY1-REPORT.md`, `notes/SPIKE-REPORT.md`.

## For judges: one command

```sh
docker build -f docker/Dockerfile -t lockdress . && docker run --rm lockdress        # make plug-test
docker run --rm lockdress test                                                         # pytest + npm test
```

Without Docker (Postgres 16 server binaries, python3 >= 3.11, node >= 22.18):
`LOCKDRESS_PG_BIN=/usr/lib/postgresql/16/bin scripts/judge-run.sh` creates a throwaway scram-auth cluster under
`runs/judge/`, installs deps, seeds the 100k template and runs `make plug-test` (kill -9 mid step, resume, audit).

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

`node orchestrator/night.mjs --name 2026-12-19 --iterations N` runs every corpus entry (× N) plus a crash rehearsal
as Omega steps over the fsync ledger; rerun with the same name after a kill -9 to resume. The last step writes
`runs/<name>/morning-report.md`, rendered from the ledger alone: "What went wrong overnight" first, then the
per-migration table, crash recovery and the Sonar PR gate per head SHA (`lockdress morning-report` re-renders it).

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
