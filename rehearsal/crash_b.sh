#!/usr/bin/env bash
# (b) pg_ctl stop -m immediate (postmaster crash) while CIC runs, restart, then recover.
# Arg: waiting|building — crash while CIC waits for writers (blocker held) or while it scans the table.
set -uo pipefail; cd "$(dirname "$0")/.."
DB=${DB:-crash_b}; MODE=${1:-waiting}; . rehearsal/crash_lib.sh
$P psql -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" -c "CREATE DATABASE $DB TEMPLATE tpl_1m" 2>&1 | grep -v NOTICE
[ "$MODE" = waiting ] && start_blocker
[ "$MODE" = building ] && q "ALTER DATABASE $DB SET maintenance_work_mem = '1MB'" >/dev/null  # slow the build a bit
scripts/alembic.sh v2_cic "$DB" upgrade head > runs/crash_$DB.alembic.txt 2>&1 & AP=$!
if [ "$MODE" = building ]; then
  for _ in $(seq 1 200); do ph=$(q "SELECT phase FROM pg_stat_progress_create_index WHERE datname = current_database()"); case "$ph" in building*) break;; esac; sleep 0.02; done
  echo "phase at crash: $ph"
else echo "phase at crash: $(wait_phase)"; fi
echo "index before crash: $(idx_state)"
s=$(date +%s%3N); $P pg_ctl stop -m immediate >/dev/null; echo "postmaster stopped -m immediate"
wait $AP; echo "alembic client exit rc=$? ($(tail -1 runs/crash_$DB.alembic.txt | cut -c1-120))"
$P pg_ctl -l pg/server.log -w start >/dev/null; e=$(date +%s%3N); echo "restart incl. crash recovery: $((e-s)) ms"
grep -E 'database system was interrupted|redo done|ready to accept' pg/server.log | tail -3 | sed 's/^/  log: /'
echo "index after restart: $(idx_state)"; echo "alembic_version after restart: $(ver)"
DB=$DB rehearsal/recover.sh
