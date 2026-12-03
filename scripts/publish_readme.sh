#!/usr/bin/env bash
set -euo pipefail

if git diff --quiet -- README.md; then
  echo "README already matches canonical SSOT."
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add README.md
git commit -m "Sync README from canonical SSOT"
git push
