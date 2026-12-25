#!/usr/bin/env bash
# Actions owns scheduling, permissions and artifacts.
set -euo pipefail

prepare() {
  git rev-parse HEAD > "$RUNNER_TEMP/follow-main-source.txt"
  local tool_sha
  tool_sha=$(git -C "$FOLLOW_MAIN_TOOLS" rev-parse HEAD)
  printf '%s\n' "$tool_sha" > "$RUNNER_TEMP/follow-main-tool-sha.txt"
  # Stage one trusted parent revision, including its locked observation
  # provider. Candidate vendor updates must not replace the gate executing them.
  local tool_root="$RUNNER_TEMP/follow-main-tools"
  mkdir -p "$tool_root"
  # Provider admission reads fleet-conventions.toon via the locked Ironmate
  # reader and its complete codec; extract those from the same Git revision.
  git -C "$FOLLOW_MAIN_TOOLS" archive "$tool_sha" -- \
    tools/vendor_sync.py tools/ci_status.py tools/repo_cli.py \
    vendor/gh_identity.py vendor/cli_args.py vendor/json_structure.py \
    vendor/toon_format docs/fleet-conventions.toon | tar -x -C "$tool_root"
  git -C "$FOLLOW_MAIN_TOOLS" show "$tool_sha:tools/vendor_stage.py" > "$RUNNER_TEMP/vendor_stage.py"
  git -C "$FOLLOW_MAIN_TOOLS" show "$tool_sha:scripts/follow_main_guard.py" > "$RUNNER_TEMP/follow_main_guard.py"
  git -C "$FOLLOW_MAIN_TOOLS" show "$tool_sha:scripts/follow_main_workflow.sh" > "$RUNNER_TEMP/follow-main-regenerate.sh"
  bash -euo pipefail "$RUNNER_TEMP/follow-main-regenerate.sh"
}

regenerate() {
  # History-bearing work must start from the clean event checkout, before vendor edits.
  if [[ -n "${BEFORE:-}" ]]; then bash -euo pipefail -c "$BEFORE"; fi
  python -E -S "$RUNNER_TEMP/follow-main-tools/tools/vendor_sync.py" follow-main --root . > "$RUNNER_TEMP/follow.json"
  mapfile -t upgrade < <(python -S -c '
  import json,os
  doc=json.load(open(os.path.join(os.environ["RUNNER_TEMP"],"follow.json")))
  for name in doc["uv_upgrade"]: print(name)
  ')
  if [[ -f uv.lock && ${#upgrade[@]} -gt 0 ]]; then
    options=()
    for name in "${upgrade[@]}"; do options+=(--upgrade-package "$name"); done
    uv lock "${options[@]}"
  fi
  if [[ -n "$AFTER" ]]; then bash -euo pipefail -c "$AFTER"; fi
}

stage() {
  # Use the normal CI staging contract only where the caller declares it.
  if git grep -q -E -e '^[[:space:]]*(run:[[:space:]]+)?python -S \.vendor-sync-tools/tools/vendor_stage\.py([[:space:]]|$)' -- .github/workflows; then
    git check-ignore -q -- .vendor-sync-tools/tools/vendor_stage.py
    git check-ignore -q -- .vendor-sync-tools/tools/vendor_sync.py
    test ! -e .vendor-sync-tools
    test ! -L .vendor-sync-tools
    mkdir -p .vendor-sync-tools/tools
    cp "$RUNNER_TEMP/follow-main-tools/tools/vendor_sync.py" .vendor-sync-tools/tools/vendor_sync.py
    cp "$RUNNER_TEMP/vendor_stage.py" .vendor-sync-tools/tools/vendor_stage.py
  else
    # git grep: 1 means no matching staging contract; other errors are fatal.
    status=$?
    [[ "$status" == 1 ]]
  fi
}

gate() {
  python -S "$RUNNER_TEMP/follow_main_guard.py" \
    --audit "$RUNNER_TEMP/follow-main-audit.json" \
    --regenerate "$RUNNER_TEMP/follow-main-regenerate.sh" \
    --source-sha "$(cat "$RUNNER_TEMP/follow-main-source.txt")" \
    --tool-sha "$(cat "$RUNNER_TEMP/follow-main-tool-sha.txt")" \
    --follow-json "$RUNNER_TEMP/follow.json" \
    --vendor-sync "$RUNNER_TEMP/follow-main-tools/tools/vendor_sync.py"
  # A missing successor remains pinned; other verified updates may land first.
  python -S - "$RUNNER_TEMP/follow.json" <<'PY'
import json, sys
stuck = json.load(open(sys.argv[1], encoding="utf-8")).get("stuck", [])
sys.exit("🧊 source gone from main, re-point it: " + ", ".join(stuck) if stuck else 0)
PY
}

evidence() {
python -S - <<'PY'
import json, os
from pathlib import Path
dest = Path(os.environ["RUNNER_TEMP"]) / "follow-main-audit.json"
if not dest.exists():
    dest.write_text(json.dumps({
        "schema": "follow-main/1", "status": "failed",
        "pushed": False, "check_runs": 0,
        "follow_outcome": os.environ["FOLLOW_OUTCOME"],
        "gate_outcome": os.environ["GATE_OUTCOME"],
        "staging_outcome": os.environ["STAGING_OUTCOME"]
    }, sort_keys=True) + "\n")
PY
}

agents_drift() {
  # 📜 On the caller's agents-check-cron, follow only when the parent's template for this repository moved.
  local follow=true
  if [[ "${GITHUB_EVENT_NAME:-}" == schedule && -n "${CHECK_CRON:-}" && "${SCHEDULE:-}" == "$CHECK_CRON" ]] &&
     cmp -s "$FOLLOW_MAIN_TOOLS/templates/agents/$REPO_NAME.md" AGENTS.md; then
    follow=false
    # Report the unchanged checkout like a daily run with nothing to follow, so callers' result gates skip.
    { echo "result_commit_sha=$(git rev-parse HEAD)"; echo "result_tree_sha=$(git rev-parse 'HEAD^{tree}')"; } >> "$GITHUB_OUTPUT"
  fi
  echo "follow=$follow" >> "$GITHUB_OUTPUT"
  echo "📜 follow=$follow" >> "$GITHUB_STEP_SUMMARY"
}

case "${1:-regenerate}" in
  agents-drift) agents_drift ;;
  prepare) prepare ;;
  regenerate) regenerate ;;
  stage) stage ;;
  gate) gate ;;
  evidence) evidence ;;
  *) exit 2 ;;
esac
