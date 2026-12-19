# Lockdress corpus matrix — 1/1 entries ok

template `lockdress_tpl_1m` · profiles oltp / longread / idle · rewrites: **tirion** · 1 run(s) per cell · started 2026-12-19T08:08:25+00:00

Cells, one line per profile (oltp / longread / idle): **observed wait ms** (sum over blocked traffic queries of each query's longest observed lock wait; median [min–max] over runs) / **worst single-query wait ms**. Pass = every run ≤ 500 ms observed and ≤ 250 ms per query (sampler every 50 ms). `✗` fails, `!` alembic rc != 0. Coarse = Day 1 metric (waiters × interval, worst run).

| migration | label | lockdress lint | squawk (lock rules) | original | rewrite | coarse orig → rw | 2-clone verify | squawk vs runtime | outcome |
|---|---|---|---|---|---|---|---|---|---|
| c13_fixlane_drill | rewrite | rewrite LD001 | require-concurrent-index-creation | 8460.2 / 1058.7✗<br>7450.8 / 932.2✗<br>7983.5 / 998.9✗ | 0 / 0<br>0 / 0<br>0 / 0 | 8800 → 0 | identical (0 diff) | agree (flagged, blocked) | rewritten+verified |

## Details

- **c13_fixlane_drill**: worst original run `oltp` r1: 8460.2 ms observed over 8 queries, max wait 1058.7 ms, coarse 8800 ms, max latency 1144.9 ms, migration 2696 ms, rewritten tables: -; rewrite worst `oltp` r1: 0 ms observed, max wait 0.0 ms, migration 4700 ms
