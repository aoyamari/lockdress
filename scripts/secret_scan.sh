#!/usr/bin/env bash
# Secret scan of the working tree and the whole git history. Prints file:line only, never the match.
# Exit 1 on any hit. Also checks that the literal values of local env files never appear (compared by hash).
set -uo pipefail
cd "$(dirname "$0")/.."
PAT='(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|squ_[a-f0-9]{30,}|sqp_[a-f0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[bap]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|"private_key":)'
hits=0
tree=$(git grep --untracked -nIE "$PAT" -- . ':!scripts/secret_scan.sh' | cut -d: -f1,2)
[ -n "$tree" ] && { echo "tree hits:"; echo "$tree"; hits=1; }
hist=$(git log --all -p --no-color -- . ':!scripts/secret_scan.sh' | grep -cE "^\+.*$PAT" | grep -v '^0$' || true)
[ -n "$hist" ] && { echo "history: $hist added lines match a secret pattern"; hits=1; }
# literal values of the local env files (never printed): search tree + history for each value
for f in "$HOME/.config/night-shift/sonar.env" "$HOME/.config/night-shift/deepseek.env"; do
  [ -r "$f" ] || continue
  while IFS='=' read -r k v; do
    [ -z "${v:-}" ] && continue
    case "$k" in *TOKEN*|*KEY*|*SECRET*|*PASSWORD*) ;; *) continue ;; esac
    v="${v%\"}"; v="${v#\"}"
    if git grep --untracked -qF -- "$v" -- . 2>/dev/null || git log --all -p --no-color | grep -qF -- "$v"; then
      echo "literal value of $k from $(basename "$f") found in repo/history"; hits=1
    fi
  done < "$f"
done
[ "$hits" = 0 ] && echo "secret scan: 0 hits (tree + history + env literal values)"
exit $hits
