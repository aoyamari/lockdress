#!/usr/bin/env bash
# Run a Postgres 16 binary. Local VPS: the .deb extract in pg/, server tools inside a user namespace
# (ns uid 1000 -> real root) because postgres refuses to start as root and /root is 0700.
# CI / elsewhere: set LOCKDRESS_PG_BIN (e.g. /usr/lib/postgresql/16/bin) and PGDATA; no namespace when not root.
# Usage: scripts/pg.sh <binary> [args...]   e.g. scripts/pg.sh pg_ctl start | scripts/pg.sh psql -c 'select 1'
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -n "${LOCKDRESS_PG_BIN:-}" ]; then
  B="$LOCKDRESS_PG_BIN"
else
  B="$ROOT/pg/root/usr/lib/postgresql/16/bin"
  export LD_LIBRARY_PATH="$ROOT/pg/root/usr/lib/x86_64-linux-gnu"
fi
# rehearsal cluster uses scram auth: PGPASSWORD from the env, else from the local env file (never printed)
if [ -z "${PGPASSWORD:-}" ] && [ -r "${LOCKDRESS_PG_ENV:-$HOME/.config/lockdress/pg.env}" ]; then
  set -a; . "${LOCKDRESS_PG_ENV:-$HOME/.config/lockdress/pg.env}"; set +a
fi
export PGDATA="${PGDATA:-$ROOT/pgdata}" PGHOST="${PGHOST:-127.0.0.1}" PGPORT="${PGPORT:-55432}" PGUSER="${PGUSER:-postgres}"
bin="$1"; shift
case "$bin" in
  postgres|pg_ctl|initdb|pg_controldata|pg_resetwal)
    if [ "$(id -u)" = 0 ]; then exec unshare --user --map-user=1000 --map-group=1000 "$B/$bin" "$@"; fi
    exec "$B/$bin" "$@" ;;
  *) exec "$B/$bin" "$@" ;;
esac
