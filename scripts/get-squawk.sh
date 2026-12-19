#!/usr/bin/env bash
# Install the pinned squawk binary (static baseline linter) into tools/bin/squawk (gitignored).
# The sha256 was recorded on first download of the v2.75.0 linux-x64 release asset (the release publishes no checksum file).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION=2.75.0
SHA256=def514307e277cb4cd3a9de2c5c7b8eb1b600d02466afe45266b55737a2d6cc0
dest="$ROOT/tools/bin/squawk"
if [ -x "$dest" ] && echo "$SHA256  $dest" | sha256sum -c --quiet - 2>/dev/null; then echo "squawk $VERSION already installed"; exit 0; fi
mkdir -p "$(dirname "$dest")"
tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
curl -fsSL --retry 3 -o "$tmp" "https://github.com/sbdchd/squawk/releases/download/v$VERSION/squawk-linux-x64"
echo "$SHA256  $tmp" | sha256sum -c --quiet -
install -m 0755 "$tmp" "$dest"
"$dest" --version
