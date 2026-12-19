#!/usr/bin/env bash
# Usage: scripts/alembic.sh <variant v1_plain|v2_cic> <db> <alembic args...>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
v="$1"; db="$2"; shift 2
export LOCKDRESS_DB_URL="postgresql+psycopg://postgres@127.0.0.1:55432/$db"
exec "$ROOT/.venv/bin/alembic" -c "$ROOT/rehearsal/migrations/$v/alembic.ini" "$@"
