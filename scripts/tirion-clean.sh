#!/usr/bin/env bash
# Run Tirion headless in a clean env: no GITHUB_TOKEN/SONAR_TOKEN/etc, private HOME + TIRION_HOME.
# Usage: scripts/tirion-clean.sh <workspace> <tirion args...>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; ws="$1"; shift
cd "$ws"
exec env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$ROOT/runs/tirion/fakehome" \
  TIRION_HOME="$ROOT/tirion-home" TIRION_INSTALL_NO_SHELL_UPDATE=1 LANG=C.UTF-8 \
  GOOGLE_APPLICATION_CREDENTIALS="/root/.config/gcloud/application_default_credentials.json" \
  /root/night-shift-stage0/bin/tirion "$@"
