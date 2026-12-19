#!/usr/bin/env bash
# (a) kill -9 the Alembic client while CREATE INDEX CONCURRENTLY runs. Arg: check_interval ('' = default 0)
set -uo pipefail; cd "$(dirname "$0")/.."
DB=${DB:-crash_a}; CHK=${1:-}; . rehearsal/crash_lib.sh
$P psql -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" -c "CREATE DATABASE $DB TEMPLATE tpl_1m" 2>&1 | grep -v NOTICE
[ -n "$CHK" ] && $P psql -qc "ALTER DATABASE $DB SET client_connection_check_interval = '$CHK'"
echo "client_connection_check_interval=${CHK:-0 (default)}"
start_blocker
scripts/alembic.sh v2_cic "$DB" upgrade head > runs/crash_$DB.alembic.txt 2>&1 & AP=$!
echo "phase before kill: $(wait_phase)"; echo "index before kill: $(idx_state)"
kill -9 $AP; wait $AP 2>/dev/null; echo "alembic client killed (pid $AP, kill -9)"
sleep 2; echo "CIC backend 2s after client death: $(cic_backend || true)"
q "SELECT pg_terminate_backend($(blocker_pid))" >/dev/null; echo "blocker released"
sleep 4; echo "CIC backend 4s after release: $(cic_backend)"; echo "index after: $(idx_state)"; echo "alembic_version after: $(ver)"
