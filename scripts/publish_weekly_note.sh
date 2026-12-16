#!/usr/bin/env bash
set -euo pipefail

git add -- docs/weekly-view.md
if git diff --cached --quiet -- docs/weekly-view.md; then
  echo "The weekly note is already current."
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "🗓️ Refresh the weekly note"
git push
