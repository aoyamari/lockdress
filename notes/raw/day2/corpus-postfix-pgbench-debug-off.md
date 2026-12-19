# Lockdress corpus matrix — 2/2 entries ok

template `lockdress_tpl_1m` · profiles oltp / longread / idle · rewrites: **tirion** · 1 run(s) per cell · started 2026-12-19T08:24:56+00:00

Cells, one line per profile (oltp / longread / idle): **observed wait ms** (sum over blocked traffic queries of each query's longest observed lock wait; median [min–max] over runs) / **worst single-query wait ms**. Pass = every run ≤ 500 ms observed and ≤ 250 ms per query (sampler every 50 ms). `✗` fails, `!` alembic rc != 0. Coarse = Day 1 metric (waiters × interval, worst run).

| migration | label | lockdress lint | squawk (lock rules) | original | rewrite | coarse orig → rw | 2-clone verify | squawk vs runtime | outcome |
|---|---|---|---|---|---|---|---|---|---|
| c01_index_plain | rewrite | rewrite LD001 | require-concurrent-index-creation | 7915.9 / 990.9✗<br>7357.5 / 921.1✗<br>8622.7 / 1079.6✗ | 0 / 0<br>0 / 0<br>2.2 / 2.2 | 8800 → 50 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |
| c04_check_validate | rewrite | rewrite LD003 | constraint-missing-not-valid | 1093.7 / 138✗<br>19616.1 / 2452.7✗<br>19230.5 / 2404.3✗ | 0 / 0<br>0 / 0<br>0 / 0 | 19600 → 0 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |

## Details

- **c01_index_plain**: worst original run `idle` r1: 8622.7 ms observed over 8 queries, max wait 1079.6 ms, coarse 8800 ms, max latency 1110.8 ms, migration 2738 ms, rewritten tables: -; rewrite worst `idle` r1: 2.2 ms observed, max wait 2.2 ms, migration 3344 ms
- **c04_check_validate**: worst original run `longread` r1: 19616.1 ms observed over 8 queries, max wait 2452.7 ms, coarse 19600 ms, max latency 2460.3 ms, migration 4046 ms, rewritten tables: -; rewrite worst `oltp` r1: 0 ms observed, max wait 0.0 ms, migration 1844 ms
