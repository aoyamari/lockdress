# Lockdress rehearsal: **PASS**

- migrations: `/root/lockdress/rehearsal/migrations/v2_cic`
- template: `lockdress_tpl_1m`
- started: 2026-12-19T05:32:14+00:00

## Preflight

- invalid indexes before: none

## Under load (`load` clone per profile)

| profile | rc | migration ms | blocked ms | blocked queries | max wait ms | p99 ms (window) | rewritten | strong locks |
|---|---|---|---|---|---|---|---|---|
| oltp | 0 | 3450 | 0 | 0 | 0.0 | 8.0 (8.9) | - | - |

## `correct` clone (no traffic)

schema `f89725d0551b` · data `fd1dd8203a2b` · version `0001`

## Crash rehearsals

| mode | phase at crash | orphan CIC backend | invalid after crash | naive retry (IF NOT EXISTS) | recovery | fingerprint = clean |
|---|---|---|---|---|---|---|
| createdb | CREATE DATABASE ... TEMPLATE (FILE_COPY) | none | none | - | converged | - |
| postmaster | waiting for writers before build | none | ix_orders_customer_created | rc=0, invalid left: ix_orders_customer_created | converged | yes |

**createdb**: client kill: hit mid copy=True, db after kill=present, orphan base dirs=none; postmaster kill: hit mid copy=True, db after kill=absent, orphan base dirs=['57369']; restart incl. WAL replay 331 ms; log: database system was interrupted; last known up at 2026-12-19 05:32:30 UTC; log: database system was not properly shut down; automatic recovery in progress; log: database system is ready to accept connections; reclaimed orphan base/57369 (3.1 MB)

**postmaster**: alembic client rc=1 after stop -m immediate; restart incl. WAL replay 332 ms; log: database system was interrupted; last known up at 2026-12-19 05:32:38 UTC; log: database system was not properly shut down; automatic recovery in progress; log: redo starts at 0/D81E7400; log: redo done at 0/D820C3B0 system usage: CPU: user: 0.00 s, system: 0.00 s, elapsed: 0.00 s; log: database system is ready to accept connections
