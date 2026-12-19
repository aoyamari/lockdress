# Lockdress corpus matrix — 8/12 entries ok

template `lockdress_tpl_1m` · profiles oltp / longread / idle · rewrites: **reference** · started 2026-12-19T05:33:17+00:00

Cells: traffic blocked ms per profile (oltp / longread / idle); `!` = alembic rc != 0. Budget 500 ms.

| migration | label | static | original blocked ms | rewrite blocked ms | 2-clone verify | rewritten tables (orig) | ok |
|---|---|---|---|---|---|---|---|
| c01_index_plain | rewrite | rewrite LD001 | 8000 / 7200 / 8000 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c02_unique_index_sql | rewrite | rewrite LD001 | 800 / 800 / 800 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c03_fk_validate | rewrite | rewrite LD003 | 4800 / 3200 / 3200 | 0 / 700 / 0 | identical (0 diff) | - | **no** |
| c04_check_validate | rewrite | rewrite LD003 | 1600 / 20000 / 21600 | 0 / 19200 / 37500 | identical (0 diff) | - | **no** |
| c05_set_not_null | rewrite | rewrite LD004 | 6200 / 20000 / 21600 | 0 / 20000 / 19200 | identical (0 diff) | - | **no** |
| c06_set_not_null_sql | rewrite | rewrite LD004 | 0 / 19200 / 20800 | 0 / 20000 / 20800 | identical (0 diff) | - | **no** |
| c07_alter_type | needs-human | needs-human LD005 | 12800 / 32000 / 32800 | - | - | public.orders | yes |
| c08_volatile_default | needs-human | needs-human LD006 | 35200 / 52000 / 52800 | - | - | public.orders | yes |
| c09_backfill_update | needs-human | needs-human LD007 | 55000 / 54200 / 55500 | - | - | - | yes |
| c10_safe_cic | safe | safe  | 0 / 0 / 100 | - | - | - | yes |
| c11_safe_nullable_column | safe | safe  | 0 / 20000 / 20000 | - | - | - | yes |
| c12_safe_index_new_table | safe | rewrite LD001 | 0 / 0 / 0 | - | - | - | yes |

## Details

- **c01_index_plain**: worst original profile `oltp`: 8000 blocked ms, 8 queries blocked, max wait 915.3 ms, p99 7.9 ms, max latency 990.7 ms, migration 2552 ms; rewrite worst `oltp`: 0 blocked ms, migration 4310 ms
- **c02_unique_index_sql**: worst original profile `oltp`: 800 blocked ms, 8 queries blocked, max wait 69.9 ms, p99 6.4 ms, max latency 96.9 ms, migration 1434 ms; rewrite worst `oltp`: 0 blocked ms, migration 1534 ms
- **c03_fk_validate**: worst original profile `oltp`: 4800 blocked ms, 8 queries blocked, max wait 504.5 ms, p99 7.8 ms, max latency 511.5 ms, migration 1781 ms; rewrite worst `longread`: 700 blocked ms, migration 2293 ms
- **c04_check_validate**: worst original profile `idle`: 21600 blocked ms, 8 queries blocked, max wait 2692.0 ms, p99 7.4 ms, max latency 2765.7 ms, migration 4004 ms; rewrite worst `idle`: 37500 blocked ms, migration 6495 ms
- **c05_set_not_null**: worst original profile `idle`: 21600 blocked ms, 8 queries blocked, max wait 2627.3 ms, p99 7.3 ms, max latency 2719.1 ms, migration 4146 ms; rewrite worst `longread`: 20000 blocked ms, migration 4145 ms
- **c06_set_not_null_sql**: worst original profile `idle`: 20800 blocked ms, 8 queries blocked, max wait 2602.3 ms, p99 7.4 ms, max latency 2635.5 ms, migration 3843 ms; rewrite worst `idle`: 20800 blocked ms, migration 3850 ms
- **c07_alter_type**: worst original profile `idle`: 32800 blocked ms, 8 queries blocked, max wait 4016.4 ms, p99 7.3 ms, max latency 4109.0 ms, migration 5357 ms. needs-human: not sent for automatic rewrite
- **c08_volatile_default**: worst original profile `idle`: 52800 blocked ms, 8 queries blocked, max wait 6603.9 ms, p99 7.1 ms, max latency 6626.3 ms, migration 8065 ms. needs-human: not sent for automatic rewrite
- **c09_backfill_update**: worst original profile `idle`: 55500 blocked ms, 8 queries blocked, max wait 7016.9 ms, p99 7.9 ms, max latency 7102.8 ms, migration 8419 ms. needs-human: not sent for automatic rewrite
- **c10_safe_cic**: worst original profile `idle`: 100 blocked ms, 1 queries blocked, max wait 1.5 ms, p99 7.5 ms, max latency 15.3 ms, migration 2942 ms
- **c11_safe_nullable_column**: worst original profile `longread`: 20000 blocked ms, 8 queries blocked, max wait 2441.9 ms, p99 7.5 ms, max latency 2457.9 ms, migration 3745 ms. 'safe' migration still blocked traffic under longread (20000 ms): needs lock_timeout + retry
- **c12_safe_index_new_table**: worst original profile `oltp`: 0 blocked ms, 0 queries blocked, max wait 0.0 ms, p99 6.9 ms, max latency 13.7 ms, migration 1334 ms. no reference rewrite available; static false positive: flagged by lint, rehearsal shows no blocking
