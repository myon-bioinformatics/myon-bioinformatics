#!/usr/bin/env bash
# 📤 Commit and push PATH... with MESSAGE when anything under them changed (new files included); otherwise do nothing.
# Usage: bash scripts/publish_changes.sh MESSAGE PATH...
set -euo pipefail

message=$1
shift
git add -A -- "$@"
if git diff --cached --quiet -- "$@"; then
  echo "Already current: $*"
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "$message"
git push
