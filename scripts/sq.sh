#!/usr/bin/env bash
# Usage: scripts/sq.sh <path+query> — SonarCloud API call; token read from env file, never printed (curl -K - from stdin).
set -euo pipefail
set -a; . "$HOME/.config/night-shift/sonar.env"; set +a
printf 'header = "Authorization: Bearer %s"\n' "$SONAR_TOKEN" | curl -sS -K - -w '\nHTTP %{http_code}\n' "https://sonarcloud.io/$1" "${@:2}"
