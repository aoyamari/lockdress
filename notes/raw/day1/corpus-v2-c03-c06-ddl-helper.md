# Lockdress corpus matrix — 4/4 entries ok

template `lockdress_tpl_1m` · profiles oltp / longread / idle · rewrites: **reference** · started 2026-12-19T05:42:59+00:00

Cells: traffic blocked ms per profile (oltp / longread / idle); `!` = alembic rc != 0. Budget 500 ms.

| migration | label | static | original blocked ms | rewrite blocked ms | 2-clone verify | rewritten tables (orig) | ok |
|---|---|---|---|---|---|---|---|
| c03_fk_validate | rewrite | rewrite LD003 | 4000 / 4000 / 3200 | 0 / 0 / 300 | identical (0 diff) | - | yes |
| c04_check_validate | rewrite | rewrite LD003 | 1600 / 19200 / 20000 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c05_set_not_null | rewrite | rewrite LD004 | 2400 / 21600 / 21600 | 0 / 0 / 0 | identical (0 diff) | - | yes |
| c06_set_not_null_sql | rewrite | rewrite LD004 | 0 / 19200 / 46400 | 0 / 0 / 0 | identical (0 diff) | - | yes |

## Details

- **c03_fk_validate**: worst original profile `oltp`: 4000 blocked ms, 8 queries blocked, max wait 472.8 ms, p99 8.8 ms, max latency 530.7 ms, migration 2039 ms; rewrite worst `idle`: 300 blocked ms, migration 4600 ms
- **c04_check_validate**: worst original profile `idle`: 20000 blocked ms, 8 queries blocked, max wait 2500.4 ms, p99 6.8 ms, max latency 2598.0 ms, migration 4142 ms; rewrite worst `oltp`: 0 blocked ms, migration 1631 ms
- **c05_set_not_null**: worst original profile `longread`: 21600 blocked ms, 8 queries blocked, max wait 2684.0 ms, p99 7.6 ms, max latency 2718.0 ms, migration 4044 ms; rewrite worst `oltp`: 0 blocked ms, migration 1593 ms
- **c06_set_not_null_sql**: worst original profile `idle`: 46400 blocked ms, 8 queries blocked, max wait 5774.4 ms, p99 8.0 ms, max latency 5892.2 ms, migration 7254 ms; rewrite worst `oltp`: 0 blocked ms, migration 1488 ms
