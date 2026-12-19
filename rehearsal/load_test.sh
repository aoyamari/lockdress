#!/usr/bin/env bash
# Usage: rehearsal/load_test.sh <variant v1_plain|v2_cic> <outdir>
# Fresh clone of tpl_1m, pgbench (8 clients, SELECT+UPDATE on orders) + 100 ms lock sampler,
# migration starts at t=3s, traffic runs 14s total.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
v="$1"; out="$2"; db="load_$v"; P=scripts/pg.sh
mkdir -p "$out"; rm -f "$out"/pgbench_log*
$P psql -qc "DROP DATABASE IF EXISTS $db WITH (FORCE)" -c "CREATE DATABASE $db TEMPLATE tpl_1m" 2>&1 | grep -v NOTICE || true
.venv/bin/python rehearsal/sampler.py "$db" "$out/locks.jsonl" & SP=$!
( cd "$out" && "$ROOT/scripts/pg.sh" pgbench -n -c 8 -j 4 -T 14 -f "$ROOT/rehearsal/pgbench_orders.sql" -l --log-prefix=pgbench_log -d "$db" > pgbench.txt 2>&1 ) & BP=$!
sleep 3
s=$(date +%s%3N); scripts/alembic.sh "$v" "$db" upgrade head > "$out/alembic.txt" 2>&1; e=$(date +%s%3N)
echo "$s $e" > "$out/migration_window_ms"
wait $BP; kill $SP; wait $SP || true
.venv/bin/python rehearsal/summarize_load.py "$out"
