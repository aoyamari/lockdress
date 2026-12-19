# Lockdress corpus matrix — 6/6 entries ok

template `lockdress_tpl_1m` · profiles oltp / longread / idle · rewrites: **tirion** · 3 run(s) per cell · started 2026-12-19T06:57:07+00:00

Cells, one line per profile (oltp / longread / idle): **observed wait ms** (sum over blocked traffic queries of each query's longest observed lock wait; median [min–max] over runs) / **worst single-query wait ms**. Pass = every run ≤ 500 ms observed and ≤ 250 ms per query (sampler every 50 ms). `✗` fails, `!` alembic rc != 0. Coarse = Day 1 metric (waiters × interval, worst run).

| migration | label | lockdress lint | squawk (lock rules) | original | rewrite | coarse orig → rw | 2-clone verify | squawk vs runtime | outcome |
|---|---|---|---|---|---|---|---|---|---|
| c01_index_plain | rewrite | rewrite LD001 | require-concurrent-index-creation | 6460.3 [6335.5–7662.9] / 960✗<br>6480.3 [6444–6925.6] / 867.8✗<br>7020.7 [6198–8014.4] / 1004✗ | 0 [0–0] / 0<br>0 [0–0] / 0<br>0 [0–0] / 0 | 8150 → 0 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |
| c02_unique_index_sql | rewrite | rewrite LD001 | require-concurrent-index-creation | 450.9 [442.2–596.6] / 76.4✗<br>866.7 [597.9–2267.7] / 285✗<br>683 [305.4–698.4] / 88.7✗ | 0 [0–0] / 0<br>0 [0–0] / 0<br>0 [0–0] / 0 | 2400 → 0 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |
| c03_fk_validate | rewrite | rewrite LD003 | adding-foreign-key-constraint, constraint-missing-not-valid | 4655.2 [4400.6–4800.9] / 601.1✗<br>4921.8 [4257.3–5482.2] / 688✗<br>4634.4 [4339.5–4995.6] / 625.3✗ | 0 [0–0] / 0<br>0 [0–0] / 0<br>0 [0–0] / 0 | 5600 → 0 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |
| c04_check_validate | rewrite | rewrite LD003 | constraint-missing-not-valid | 1398.3 [1330.5–1636.1] / 205.7✗<br>20701.3 [20430.6–21253.5] / 2658.4✗<br>19051 [17011.4–20558.3] / 2570.5✗ | 0 [0–0] / 0<br>0 [0–0] / 0<br>0 [0–0] / 0 | 21300 → 0 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |
| c05_set_not_null | rewrite | rewrite LD004 | adding-not-nullable-field | 1750.5 [1679.3–1861.7] / 235.7✗<br>21779.1 [21323–21964.2] / 2745.8✗<br>19951.7 [19864.5–21973.8] / 2747.4✗ | 0 [0–0] / 0<br>0 [0–0] / 0<br>0 [0–26.6] / 10.4 | 22000 → 400 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |
| c06_set_not_null_sql | rewrite | rewrite LD004 | adding-not-nullable-field | 0 [0–203.6] / 26.8<br>19676.5 [19276.7–20487.4] / 2561.5✗<br>18109.4 [17371–18114.1] / 2264.9✗ | 0 [0–0] / 0<br>0 [0–2] / 2<br>0 [0–0] / 0 | 20800 → 50 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |

## Details

- **c01_index_plain**: worst original run `idle` r2: 8014.4 ms observed over 8 queries, max wait 1004.0 ms, coarse 8150 ms, max latency 1032.2 ms, migration 2798 ms, rewritten tables: -; rewrite worst `oltp` r1: 0 ms observed, max wait 0.0 ms, migration 3446 ms
- **c02_unique_index_sql**: worst original run `longread` r2: 2267.7 ms observed over 8 queries, max wait 285.0 ms, coarse 2400 ms, max latency 303.9 ms, migration 1941 ms, rewritten tables: -; rewrite worst `oltp` r1: 0 ms observed, max wait 0.0 ms, migration 2037 ms
- **c03_fk_validate**: worst original run `longread` r2: 5482.2 ms observed over 8 queries, max wait 688.0 ms, coarse 5600 ms, max latency 720.3 ms, migration 2235 ms, rewritten tables: -; rewrite worst `oltp` r1: 0 ms observed, max wait 0.0 ms, migration 2239 ms
- **c04_check_validate**: worst original run `longread` r3: 21253.5 ms observed over 8 queries, max wait 2658.4 ms, coarse 21300 ms, max latency 2670.6 ms, migration 4154 ms, rewritten tables: -; rewrite worst `oltp` r1: 0 ms observed, max wait 0.0 ms, migration 1837 ms
- **c05_set_not_null**: worst original run `idle` r1: 21973.8 ms observed over 8 queries, max wait 2747.4 ms, coarse 22000 ms, max latency 2752.4 ms, migration 4093 ms, rewritten tables: -; rewrite worst `idle` r1: 26.6 ms observed, max wait 10.4 ms, migration 4154 ms
- **c06_set_not_null_sql**: worst original run `longread` r1: 20487.4 ms observed over 8 queries, max wait 2561.5 ms, coarse 20800 ms, max latency 2571.9 ms, migration 3894 ms, rewritten tables: -; rewrite worst `longread` r2: 2.0 ms observed, max wait 2.0 ms, migration 3958 ms
