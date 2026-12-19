#!/usr/bin/env bash
# One command for judges: a throwaway Postgres 16 cluster (scram auth, random password kept in a 0600 file),
# Python venv + npm deps, the 100k template, then `make plug-test` (Omega pipeline, kill -9 mid step, resume, audit).
#   scripts/judge-run.sh                # plug-test
#   scripts/judge-run.sh test           # full pytest + npm test instead
#   scripts/judge-run.sh corpus         # 12-migration corpus at 100k rows, 3 profiles
# Needs: Postgres 16 server binaries (LOCKDRESS_PG_BIN, e.g. /usr/lib/postgresql/16/bin), python3 >= 3.11, node >= 22.18.
# The Docker image (docker/Dockerfile) runs exactly this script.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
what="${1:-plug-test}"
JD="${LOCKDRESS_JUDGE_DIR:-$ROOT/runs/judge}"; mkdir -p "$JD"
export PGDATA="$JD/pgdata" PGHOST=127.0.0.1 PGPORT="${PGPORT:-55432}" PGUSER=postgres LOCKDRESS_PG_ENV="$JD/pg.env"
if [ ! -s "$LOCKDRESS_PG_ENV" ]; then
  ( umask 077; printf 'PGPASSWORD=%s\n' "$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')" > "$LOCKDRESS_PG_ENV" )
fi
set -a; . "$LOCKDRESS_PG_ENV"; set +a
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  pw="$JD/.pw"; ( umask 077; printf '%s\n' "$PGPASSWORD" > "$pw" )
  scripts/pg.sh initdb -U postgres --auth-host=scram-sha-256 --auth-local=scram-sha-256 --pwfile="$pw" --no-sync >/dev/null
  rm -f "$pw"
  mkdir -p "$JD/run"
  printf "port = %s\nlisten_addresses = '127.0.0.1'\nunix_socket_directories = '%s'\nwal_level = minimal\nmax_wal_senders = 0\narchive_mode = off\nmax_wal_size = 256MB\nmin_wal_size = 64MB\njit = off\n" \
    "$PGPORT" "$JD/run" >> "$PGDATA/postgresql.conf"
fi
if ! scripts/pg.sh pg_ctl status >/dev/null 2>&1; then scripts/pg.sh pg_ctl -l "$JD/pg.log" -w start >/dev/null; fi
trap 'scripts/pg.sh pg_ctl stop -m fast >/dev/null 2>&1 || true' EXIT
if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; .venv/bin/pip install -q -e . pytest pytest-cov; fi
[ -d node_modules/@future-agi ] || npm ci --no-audit --no-fund
scripts/get-squawk.sh >/dev/null || echo "squawk unavailable: squawk baseline columns will read n/a"
.venv/bin/python -m lockdress_py.cli seed --scale 100k
case "$what" in
  plug-test) .venv/bin/python scripts/plug_test.py ;;
  test) npm run typecheck && mkdir -p coverage && npm test && .venv/bin/python -m pytest -q ;;
  corpus) .venv/bin/python -m lockdress_py.cli corpus --scale 100k --out runs/judge/corpus ;;
  *) echo "unknown: $what (plug-test | test | corpus)" >&2; exit 2 ;;
esac
