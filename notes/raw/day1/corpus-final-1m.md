# Lockdress corpus matrix — 11/12 entries ok

template `lockdress_tpl_1m` · profiles oltp / longread / idle · rewrites: **reference** · started 2026-12-19T05:49:09+00:00

Cells: traffic blocked ms per profile (oltp / longread / idle); `!` = alembic rc != 0. Budget 500 ms.

| migration | label | static | original blocked ms | rewrite blocked ms | 2-clone verify | rewritten tables (orig) | ok |
|---|---|---|---|---|---|---|---|
| c01_index_plain | rewrite | rewrite LD001 | 7600 / 7200 / 12000 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c02_unique_index_sql | rewrite | rewrite LD001 | 800 / 1600 / 800 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c03_fk_validate | rewrite | rewrite LD003 | 4800 / 4800 / 4100 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c04_check_validate | rewrite | rewrite LD003 | 1600 / 21600 / 20000 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c05_set_not_null | rewrite | rewrite LD004 | 3100 / 21600 / 20800 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c06_set_not_null_sql | rewrite | rewrite LD004 | 0 / 18400 / 16800 | 0 / 0 / 800 | identical (0 diff) | - | **no** |
| c07_alter_type | needs-human | needs-human LD005 | 12800 / 30400 / 32800 | - | - | public.orders | yes |
| c08_volatile_default | needs-human | needs-human LD006 | 37600 / 53600 / 55200 | - | - | public.orders | yes |
| c09_backfill_update | needs-human | needs-human LD007 | 61600 / 60500 / 60900 | - | - | - | yes |
| c10_safe_cic | safe | safe  | 0 / 0 / 0 | - | - | - | yes |
| c11_safe_nullable_column | safe | safe  | 0 / 16800 / 16800 | - | - | - | yes |
| c12_safe_index_new_table | safe | rewrite LD001 | 0 / 0 / 0 | - | - | - | yes |

## Details

- **c01_index_plain**: worst original profile `idle`: 12000 blocked ms, 8 queries blocked, max wait 1513.1 ms, p99 24.9 ms, max latency 1607.8 ms, migration 4120 ms; rewrite worst `oltp`: 0 blocked ms, migration 5701 ms
- **c02_unique_index_sql**: worst original profile `longread`: 1600 blocked ms, 8 queries blocked, max wait 116.3 ms, p99 9.0 ms, max latency 132.0 ms, migration 1652 ms; rewrite worst `oltp`: 0 blocked ms, migration 1632 ms
- **c03_fk_validate**: worst original profile `oltp`: 4800 blocked ms, 8 queries blocked, max wait 572.8 ms, p99 7.9 ms, max latency 616.0 ms, migration 2091 ms; rewrite worst `oltp`: 0 blocked ms, migration 2406 ms
- **c04_check_validate**: worst original profile `longread`: 21600 blocked ms, 8 queries blocked, max wait 2676.1 ms, p99 10.6 ms, max latency 2721.3 ms, migration 4196 ms; rewrite worst `oltp`: 0 blocked ms, migration 1737 ms
- **c05_set_not_null**: worst original profile `longread`: 21600 blocked ms, 8 queries blocked, max wait 2661.0 ms, p99 8.2 ms, max latency 2766.9 ms, migration 4149 ms; rewrite worst `oltp`: 0 blocked ms, migration 2395 ms
- **c06_set_not_null_sql**: worst original profile `longread`: 18400 blocked ms, 8 queries blocked, max wait 2229.6 ms, p99 10.7 ms, max latency 2259.0 ms, migration 4060 ms; rewrite worst `idle`: 800 blocked ms, migration 4077 ms
- **c07_alter_type**: worst original profile `idle`: 32800 blocked ms, 8 queries blocked, max wait 4107.3 ms, p99 9.7 ms, max latency 4137.7 ms, migration 5756 ms. needs-human: not sent for automatic rewrite
- **c08_volatile_default**: worst original profile `idle`: 55200 blocked ms, 8 queries blocked, max wait 6822.9 ms, p99 8.3 ms, max latency 6877.4 ms, migration 8562 ms. needs-human: not sent for automatic rewrite
- **c09_backfill_update**: worst original profile `oltp`: 61600 blocked ms, 8 queries blocked, max wait 7791.4 ms, p99 9.3 ms, max latency 7869.1 ms, migration 9279 ms. needs-human: not sent for automatic rewrite
- **c10_safe_cic**: worst original profile `oltp`: 0 blocked ms, 0 queries blocked, max wait 0.0 ms, p99 12.0 ms, max latency 31.6 ms, migration 3603 ms
- **c11_safe_nullable_column**: worst original profile `longread`: 16800 blocked ms, 8 queries blocked, max wait 2062.1 ms, p99 13.8 ms, max latency 2168.6 ms, migration 4106 ms. 'safe' migration still blocked traffic under longread (16800 ms): needs lock_timeout + retry
- **c12_safe_index_new_table**: worst original profile `oltp`: 0 blocked ms, 0 queries blocked, max wait 0.0 ms, p99 10.3 ms, max latency 27.8 ms, migration 1690 ms. static false positive: flagged by lint, rehearsal shows no blocking
