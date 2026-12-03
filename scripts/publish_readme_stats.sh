#!/usr/bin/env bash
set -euo pipefail

# Stage first so the initial, previously-untracked SVG files are included
# in the change check as well as later updates to tracked assets.
git add -A -- assets/readme/
if git diff --cached --quiet -- assets/readme/; then
  echo "README stats cards are already current."
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Refresh README stats cards"
git push
