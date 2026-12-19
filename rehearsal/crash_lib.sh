# sourced by crash tests
P=scripts/pg.sh
q() { $P psql -d "$DB" -AtX -c "$1"; }
idx_state() { q "SELECT coalesce((SELECT format('present valid=%s ready=%s', indisvalid, indisready) FROM pg_index WHERE indexrelid = to_regclass('ix_orders_customer_created')), 'absent')"; }
ver() { q "SELECT coalesce((SELECT string_agg(version_num, ',') FROM alembic_version), '<empty>')" 2>/dev/null || echo '<no table>'; }
start_blocker() {  # open writer txn so CIC parks in 'waiting for writers before build'
  ( $P psql -d "$DB" -X -q -c "BEGIN" -c "UPDATE orders SET amount_cents = amount_cents WHERE id = 1" -c "SELECT pg_sleep(600)" >/dev/null 2>&1 & )
  sleep 0.5
}
blocker_pid() { q "SELECT pid FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'SELECT pg_sleep(600)%' LIMIT 1"; }
wait_phase() {  # wait until CIC reports a phase
  for _ in $(seq 1 100); do ph=$(q "SELECT phase FROM pg_stat_progress_create_index WHERE datname = current_database() LIMIT 1"); [ -n "$ph" ] && { echo "$ph"; return; }; sleep 0.1; done; echo none
}
cic_backend() { q "SELECT pid || ' state=' || state || ' wait=' || coalesce(wait_event_type,'-') || ':' || coalesce(wait_event,'-') FROM pg_stat_activity WHERE datname = current_database() AND query ILIKE 'CREATE INDEX CONCURRENTLY%'"; }
