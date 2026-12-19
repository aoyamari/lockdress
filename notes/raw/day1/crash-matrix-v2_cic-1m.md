# Lockdress rehearsal: **FAIL**

- migrations: `/root/lockdress/rehearsal/migrations/v2_cic`
- template: `lockdress_tpl_1m`
- started: 2026-12-19T05:31:05+00:00

## Why it failed

- crash createdb: recovery did not converge (clone==template True, orphan dirs ['49163'])
- crash createdb: schema fingerprint dd10208e != clean f89725d0

## Preflight

- invalid indexes before: none

## Under load (`load` clone per profile)

| profile | rc | migration ms | blocked ms | blocked queries | max wait ms | p99 ms (window) | rewritten | strong locks |
|---|---|---|---|---|---|---|---|---|
| oltp | 0 | 3498 | 0 | 0 | 0.0 | 8.5 (8.9) | - | orders ExclusiveLock |

## `correct` clone (no traffic)

schema `f89725d0551b` · data `fd1dd8203a2b` · version `0001`

## Crash rehearsals

| mode | phase at crash | orphan CIC backend | invalid after crash | naive retry (IF NOT EXISTS) | recovery | fingerprint = clean |
|---|---|---|---|---|---|---|
| client-check | waiting for writers before build | none | ix_orders_customer_created | rc=0, invalid left: ix_orders_customer_created | converged | yes |
| client | waiting for writers before build | pid 267272 state=active wait=Lock:virtualxid | none | - | converged | yes |
| postmaster | waiting for writers before build | none | ix_orders_customer_created | rc=0, invalid left: ix_orders_customer_created | converged | yes |
| createdb | CREATE DATABASE ... TEMPLATE (FILE_COPY) | none | none | - | **not converged** | **no** |

**client-check**: CIC backend 2 s after client kill -9: gone

**client**: CIC backend 2 s after client kill -9: pid 267272 state=active wait=Lock:virtualxid; orphan CIC backend kept running and finished after the blocker released; index built while alembic_version is empty: the retry must be idempotent

**postmaster**: alembic client rc=1 after stop -m immediate; restart incl. WAL replay 332 ms; log: database system was interrupted; last known up at 2026-12-19 05:15:27 UTC; log: database system was not properly shut down; automatic recovery in progress; log: redo starts at 0/70089228; log: redo done at 0/70800838 system usage: CPU: user: 0.00 s, system: 0.01 s, elapsed: 0.02 s; log: database system is ready to accept connections; log: database system was interrupted; last known up at 2026-12-19 05:31:34 UTC; log: database system was not properly shut down; automatic recovery in progress; log: redo starts at 0/CB856198; log: redo done at 0/CB87B130 system usage: CPU: user: 0.00 s, system: 0.00 s, elapsed: 0.00 s; log: database system is ready to accept connections

**createdb**: client kill: hit mid copy=True, db after kill=present, orphan base dirs=none; postmaster kill: hit mid copy=True, db after kill=absent, orphan base dirs=['49163']; restart incl. WAL replay 331 ms; log: database system was interrupted; last known up at 2026-12-19 05:31:42 UTC; log: database system was not properly shut down; automatic recovery in progress; log: database system is ready to accept connections
