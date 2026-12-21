#!/usr/bin/env bash
# Gate 3a runner: headless Tirion -> DeepSeek V4.1 Flash via Surplus Intelligence (OpenAI-compatible chat API), clean env.
# Only DEEPSEEK_API_KEY is loaded (from ~/.config/night-shift/deepseek.env, never printed); no GITHUB_TOKEN/SONAR_TOKEN.
# Usage: scripts/tirion-deepseek.sh <corpus slug> [model]     -> corpus/<slug>/tirion_rewrite.py + runs/tirion/<slug>.jsonl
# Overnight candidates (never touch corpus/): LOCKDRESS_TIRION_OUT=<candidate.py> LOCKDRESS_TIRION_LOGDIR=<dir>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; slug="$1"; model="${2:-${DEEPSEEK_MODEL:-deepseek-v4.1-flash-1214}}"
case "$slug" in *[!a-z0-9_]*|"") echo "bad slug" >&2; exit 2;; esac
tirion_bin=$(type -P -- "${TIRION_BIN:-tirion}") || {
  echo 'Tirion not found: set TIRION_BIN or put tirion on PATH' >&2; exit 127
}
[[ $tirion_bin == /* ]] || tirion_bin="$PWD/$tirion_bin"
ENVF="$HOME/.config/night-shift/deepseek.env"
out="${LOCKDRESS_TIRION_OUT:-$ROOT/corpus/$slug/tirion_rewrite.py}"
logdir="${LOCKDRESS_TIRION_LOGDIR:-$ROOT/runs/tirion}"
ws="$logdir/ws-$slug"; rm -rf "$ws"; mkdir -p "$ws" "$ROOT/runs/tirion/fakehome" "$(dirname "$out")"
cp "$ROOT/corpus/$slug/migration.py" "$ws/migration.py"
( cd "$ws" && git init -q && git add migration.py && git -c user.email=x@x -c user.name=x commit -qm base )
PROMPT="Rewrite migration.py (an Alembic migration for Postgres 16) so it does not block application traffic, keeping the
final schema byte-identical: same object names, same definitions, same column types and nullability.
Rules: CREATE INDEX -> CREATE INDEX CONCURRENTLY inside op.get_context().autocommit_block(), and before it drop an
INVALID leftover of the same index (query pg_index.indisvalid) because IF NOT EXISTS silently keeps an invalid index.
FOREIGN KEY / CHECK -> ADD ... NOT VALID then VALIDATE CONSTRAINT. SET NOT NULL -> add CHECK (col IS NOT NULL) NOT VALID,
VALIDATE it, SET NOT NULL, drop the CHECK. Every statement that needs ACCESS EXCLUSIVE or SHARE ROW EXCLUSIVE (ADD
CONSTRAINT ... NOT VALID, SET NOT NULL, DROP CONSTRAINT) must first wait without taking a lock until pg_locks shows no
long transaction (idle in transaction, or running > 200 ms) on the table, then run with SET lock_timeout = '100ms' and
retry on lock timeout. Never put a lock_timeout on CREATE INDEX CONCURRENTLY. If the change is an ALTER COLUMN TYPE, a volatile default or a data backfill,
do NOT rewrite: leave the file unchanged and answer NEEDS-HUMAN. Edit only migration.py. Do not run any command."
set -a; . "$ENVF"; set +a
cd "$ws"
env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$ROOT/runs/tirion/fakehome" LANG=C.UTF-8 \
  TIRION_HOME="$ROOT/tirion-home" TIRION_INSTALL_NO_SHELL_UPDATE=1 DEEPSEEK_API_KEY="$DEEPSEEK_API_KEY" \
  TMPDIR="$ROOT/runs/tirion/fakehome" timeout 330 "$tirion_bin" --build-provider-profile openai_compatible --build-base-model "$model" \
    --access workspace --prompt-permission-mode fail-on-ask --shell-sandbox required --no-subagents --no-memory-auto-save \
    --timeout 300 --max-model-requests 12 --format jsonl -p "$PROMPT" \
    > "$logdir/$slug.jsonl" 2> "$logdir/$slug.err" || true
outcome=$(grep -o '"type":"run_outcome","data":{"outcome":{"status":"[a-z_]*"' "$logdir/$slug.jsonl" | grep -o '[a-z_]*"$' | tr -d '"' || true)
echo "run_outcome=${outcome:-none}"
git -C "$ws" diff --stat
if ! git -C "$ws" diff --quiet; then cp "$ws/migration.py" "$out"; echo "wrote ${out#"$ROOT"/}"; fi
