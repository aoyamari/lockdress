#!/usr/bin/env bash
# Run a Postgres 16 binary from the local extract. Server-side tools run inside a user namespace
# (ns uid 1000 -> real root) because postgres refuses to start as root and /root is 0700.
# Usage: scripts/pg.sh <binary> [args...]   e.g. scripts/pg.sh pg_ctl start | scripts/pg.sh psql -c 'select 1'
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
B="$ROOT/pg/root/usr/lib/postgresql/16/bin"
export LD_LIBRARY_PATH="$ROOT/pg/root/usr/lib/x86_64-linux-gnu"
export PGDATA="$ROOT/pgdata" PGHOST=127.0.0.1 PGPORT=55432 PGUSER=postgres
bin="$1"; shift
case "$bin" in
  postgres|pg_ctl|initdb|pg_controldata|pg_resetwal)
    exec unshare --user --map-user=1000 --map-group=1000 "$B/$bin" "$@" ;;
  *) exec "$B/$bin" "$@" ;;
esac
