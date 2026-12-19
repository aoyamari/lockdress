#!/usr/bin/env bash
# Detect invalid indexes on public tables, DROP INDEX CONCURRENTLY each, then retry the migration
# and re-run it once more to prove idempotence. Usage: DB=<db> rehearsal/recover.sh
set -uo pipefail; cd "$(dirname "$0")/.."; . rehearsal/crash_lib.sh
inv=$(q "SELECT string_agg(i.indexrelid::regclass::text, ' ') FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND NOT i.indisvalid")
echo "invalid indexes detected: ${inv:-none}"
for ix in $inv; do q "DROP INDEX CONCURRENTLY IF EXISTS $ix" && echo "dropped concurrently: $ix"; done
echo "index after drop: $(idx_state)"
scripts/alembic.sh v2_cic "$DB" upgrade head > runs/recover_$DB.1.txt 2>&1; echo "retry #1 rc=$? index=$(idx_state) version=$(ver)"
scripts/alembic.sh v2_cic "$DB" upgrade head > runs/recover_$DB.2.txt 2>&1; echo "retry #2 (idempotent) rc=$? index=$(idx_state) version=$(ver)"
echo "fingerprint: $($P psql -d "$DB" -AtX -F' ' -f rehearsal/fingerprint.sql | head -1)"
