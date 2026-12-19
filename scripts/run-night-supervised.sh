#!/usr/bin/env bash
# Supervisor for the overnight run: detaches with setsid (survives the SSH session), then reruns
# `node orchestrator/night.mjs <args>` after a non-zero exit, at most 5 restarts, 15 s apart. Every rerun is a resume:
# Omega checkpoints + the ledger mean finished steps are not redone, only the interrupted one.
# If Postgres stopped answering, it is started again (scripts/pg.sh) before the rerun.
#
#   LOCKDRESS_NIGHT_DEADLINE_EPOCH=$(( $(date +%s) + 23400 )) \
#     scripts/run-night-supervised.sh --name 2026-12-20 --iterations 60 --scale 1m --heartbeat-branch night/2026-12-20
#   scripts/run-night-supervised.sh --foreground --name ...     # stay attached (smoke tests)
#
# Log: runs/<name>/supervisor.log   PID: runs/<name>/supervisor.pid   stop: kill -TERM "$(cat runs/<name>/supervisor.pid)"
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
MAX_RESTARTS="${LOCKDRESS_MAX_RESTARTS:-5}"; BACKOFF_S="${LOCKDRESS_RESTART_BACKOFF_S:-15}"
fg=0
if [ "${1:-}" = "--foreground" ]; then fg=1; shift; fi
name=""; prev=""
for a in "$@"; do [ "$prev" = "--name" ] && name="$a"; prev="$a"; done
case "$name" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*) ;; *) echo "usage: $0 [--foreground] --name YYYY-MM-DD[-tag] [night.mjs options]" >&2; exit 2;; esac
case "$name" in *[!A-Za-z0-9_.-]*) echo "bad --name" >&2; exit 2;; esac
dir="$ROOT/runs/$name"; mkdir -p "$dir"; log="$dir/supervisor.log"

if [ "$fg" = 0 ] && [ -z "${LOCKDRESS_SUPERVISED:-}" ]; then
  LOCKDRESS_SUPERVISED=1 setsid nohup "$0" --foreground "$@" >> "$log" 2>&1 < /dev/null &
  echo "supervisor started (pid $!), log: runs/$name/supervisor.log"
  exit 0
fi

echo $$ > "$dir/supervisor.pid"
child=""
trap 'echo "[$(date -u +%FT%TZ)] supervisor: TERM, stopping night run"; [ -n "$child" ] && kill -TERM "$child" 2>/dev/null; exit 143' TERM INT
say() { echo "[$(date -u +%FT%TZ)] supervisor: $*"; }
event() { printf '{"event":"supervisor","what":"%s","attempt":%s,"rc":%s,"ts":%s,"pid":%s}\n' "$1" "$2" "$3" "$(date +%s%3N)" "$$" >> "$dir/events.jsonl"; }

say "night $name, deadline epoch ${LOCKDRESS_NIGHT_DEADLINE_EPOCH:-none}, max restarts $MAX_RESTARTS"
attempt=0
while :; do
  attempt=$((attempt + 1))
  if ! scripts/pg.sh pg_isready -q -t 5; then
    say "postgres not ready, starting it"; scripts/pg.sh pg_ctl -l pg/server.log -w start || say "pg start failed"
  fi
  say "attempt $attempt: node orchestrator/night.mjs $*"
  node orchestrator/night.mjs "$@" &
  child=$!; wait "$child"; rc=$?; child=""
  if [ "$rc" = 0 ]; then say "attempt $attempt succeeded"; event done "$attempt" 0; exit 0; fi
  event restart "$attempt" "$rc"
  if [ "$attempt" -gt "$MAX_RESTARTS" ]; then say "attempt $attempt failed rc=$rc, restart budget spent"; exit "$rc"; fi
  say "attempt $attempt failed rc=$rc, resuming in ${BACKOFF_S}s"
  sleep "$BACKOFF_S"
done
