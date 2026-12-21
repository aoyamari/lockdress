#!/usr/bin/env bash
# Sonar fix lane: headless Tirion (DeepSeek V4.1 Flash via Surplus Intelligence) patches one migration file.
# Clean env: only DEEPSEEK_API_KEY (from ~/.config/night-shift/deepseek.env, never printed); no GitHub/Sonar token.
# Usage: scripts/tirion-fix.sh <in.py> <prompt file> <out.py> [tag]   -> exit 0 and <out.py> written only if Tirion changed it
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; in="$1"; promptf="$2"; out="$3"; tag="${4:-fix}"
model="${DEEPSEEK_MODEL:-deepseek-v4.1-flash-1214}"
case "$tag" in *[!a-zA-Z0-9_-]*) echo "bad tag" >&2; exit 2;; esac
tirion_bin=$(type -P -- "${TIRION_BIN:-tirion}") || {
  echo 'Tirion not found: set TIRION_BIN or put tirion on PATH' >&2; exit 127
}
[[ $tirion_bin == /* ]] || tirion_bin="$PWD/$tirion_bin"
ws="$ROOT/runs/tirion/ws-$tag"; rm -rf "$ws"; mkdir -p "$ws" "$ROOT/runs/tirion/fakehome"
cp "$in" "$ws/migration.py"
( cd "$ws" && git init -q && git add migration.py && git -c user.email=x@x -c user.name=x commit -qm base )
set -a; . "$HOME/.config/night-shift/deepseek.env"; set +a
cd "$ws"
env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$ROOT/runs/tirion/fakehome" LANG=C.UTF-8 \
  TIRION_HOME="$ROOT/tirion-home" TIRION_INSTALL_NO_SHELL_UPDATE=1 DEEPSEEK_API_KEY="$DEEPSEEK_API_KEY" \
  TMPDIR="$ROOT/runs/tirion/fakehome" timeout 330 "$tirion_bin" --build-provider-profile openai_compatible --build-base-model "$model" \
    --access workspace --prompt-permission-mode fail-on-ask --shell-sandbox required --no-subagents --no-memory-auto-save \
    --timeout 300 --max-model-requests 12 --format jsonl -p "$(cat "$promptf")" \
    > "$ROOT/runs/tirion/$tag.jsonl" 2> "$ROOT/runs/tirion/$tag.err" || true
outcome=$(grep -o '"type":"run_outcome","data":{"outcome":{"status":"[a-z_]*"' "$ROOT/runs/tirion/$tag.jsonl" | grep -o '[a-z_]*"$' | tr -d '"' || true)
echo "run_outcome=${outcome:-none}"
if [ "${outcome:-}" = completed ] && ! git -C "$ws" diff --quiet; then cp "$ws/migration.py" "$out"; echo "wrote $out"; exit 0; fi
exit 1
