#!/usr/bin/env bash
# After the morning report: commit ONLY the small run summaries of runs/<name>/ to the current branch
# (runs/ stays gitignored; the heavy i<N>/, tirion/, crash/ folders are never added). Local commit, no push.
#   scripts/commit-run-summary.sh 2026-12-20
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
name="${1:?usage: $0 <run name>}"
case "$name" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*) ;; *) echo "bad run name" >&2; exit 2;; esac
case "$name" in *[!A-Za-z0-9_.-]*) echo "bad run name" >&2; exit 2;; esac
files=()
for f in ledger.jsonl events.jsonl morning-report.md night.json verify.json; do
  [ -f "runs/$name/$f" ] && files+=("runs/$name/$f")
done
[ "${#files[@]}" -gt 0 ] || { echo "no summary files in runs/$name" >&2; exit 1; }
git add -f -- "${files[@]}"
staged=$(git diff --cached --name-only)
extra=$(printf '%s\n' "$staged" | grep -vxF -f <(printf '%s\n' "${files[@]}") || true)
[ -z "$extra" ] || { echo "refusing: other files are staged:" >&2; echo "$extra" >&2; exit 1; }
du -ch "${files[@]}" | tail -1
git commit -q -m "Night run $name: ledger, events, morning report, verify" && git log --oneline -1
