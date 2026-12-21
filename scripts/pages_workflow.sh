#!/usr/bin/env bash
# Pages-specific runner adapter; Actions retains scheduling, permissions and artifacts.
# PSWB renders, BrowserTestKit verifies, pages_guide_cache owns cache semantics.
set -e -o pipefail

case "${1:-}" in
  guide)
# BEGIN guide
GUIDE_BUILD_STARTED_NS=$(date +%s%N)
export GUIDE_BUILD_STARTED_NS
# 📘 guide_dir keeps a Pages' own front page: the guide and everything next to it go one folder down.
case "$GUIDE_DIR" in
  /* | *..*) echo "::error::guide_dir is a folder inside artifact_path" >&2; exit 1 ;;
esac
site="$ARTIFACT_PATH${GUIDE_DIR:+/$GUIDE_DIR}"
mkdir -p "$site"
read -r -a pairs <<< "$GUIDE_ASSETS"
for pair in "${pairs[@]}"; do
  target="$site/${pair#*=}"
  mkdir -p "$(dirname "$target")"
  cp -R "${pair%%=*}" "$target"
done
if [ -n "$GUIDE_BRAND" ]; then
  # ♻️ The icon and favicon from the store; sizes are made there (averaged when shrinking) and kept as they are.
  store_root=.cacherecycle
  if [ "$GUIDE_REPOSITORY" = "myon-bioinformatics/CaChereCyCle" ]; then
    store_root=.
  fi
  # Resolve the one declared console entry of the checked-out provider, not a filename alias.
  python3 -S -c '
from pathlib import Path
from importlib import import_module
import sys, tomllib
root = Path(sys.argv.pop(1)).resolve()
with (root / "pyproject.toml").open("rb") as config:
    entry = tomllib.load(config)["project"]["scripts"]["cacherecycle"]
module, function = entry.split(":", 1)
if not module.isidentifier() or not function.isidentifier():
    raise ValueError("Invalid CaChereCyCle console entry")
script = root / (module + ".py")
if not script.is_file():
    raise FileNotFoundError(script)
sys.path.insert(0, str(root))
sys.argv[0] = str(script)
sys.exit(getattr(import_module(module), function)())
' "$store_root" sync "icon.png=$GUIDE_BRAND.icon" "favicon.png=$GUIDE_BRAND.favicon" \
    "icon-180.png=$GUIDE_BRAND.icon@180:opaque" "icon-192.png=$GUIDE_BRAND.icon@192:opaque" \
    "icon-512.png=$GUIDE_BRAND.icon@512:opaque" --cache "$site"
  rm -f "$site/.cacherecycle.json"
fi
# 📘 The guide as PySaiyanWeBoo builds it (guide_site; the same command builds it on a laptop): 🧩 the 機能全一覧 from the
# repository's own module unless guide_features (- for none) or guide_features_config name others, 🤖 the runbook steps
# marked "run": true run in the checkout, 📲 a spec with an icon gets icon-180/192/512.png, the manifest and its Base64
# cache, and 🏠 portfolio · 🐙 repository come first. index.html and guide.page.json land in the site.
features=()
if [ -n "$GUIDE_FEATURES_CONFIG" ]; then
  if [ -n "$GUIDE_FEATURES" ]; then
    echo "::error::Specify only one of guide_features_config and guide_features" >&2
    exit 1
  fi
  features=(--features-config "$GUIDE_FEATURES_CONFIG")
fi
read -r -a modules <<< "$GUIDE_FEATURES"
for module in "${modules[@]}"; do
  features+=(--features "$module")
done
# Use the installed renderer even in PSWB's own checkout (-P excludes the working directory).
# Capture its revision in the same interpreter, so verification and retries use exactly this PSWB.
renderer=(uv run --no-project --with "$PSWB" python)
if [ -n "${GUIDE_PYTHON:-}" ]; then
  renderer=("$GUIDE_PYTHON")
  guide_bin=$(dirname "$GUIDE_PYTHON")
  export PATH="$guide_bin:$PATH"
fi
"${renderer[@]}" -P -c '
import json, os, re, sys
from importlib.metadata import distribution
source = json.loads(distribution("pysaiyanweboo").read_text("direct_url.json") or "{}")
vcs = source.get("vcs_info", {})
commit = vcs.get("commit_id", "")
if (source.get("url", "").removesuffix(".git") != "https://github.com/myon-bioinformatics/PySaiyanWeBoo"
    or vcs.get("vcs") != "git" or not re.fullmatch(r"[0-9a-f]{40}", commit)):
    raise SystemExit("PSWB renderer must have an exact Git source revision")
from pysaiyanweboo import main
code = main(sys.argv[1:])
if not code:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("pswb_commit=" + commit, file=output)
raise SystemExit(code)
' --page "$GUIDE_PAGE" --site "$site" "${features[@]}" --repository "$GUIDE_REPOSITORY"
grep -qF 'data-ui-back' "$site/index.html"
if [ -n "${GUIDE_PYTHON:-}" ]; then
  python3 -S .pages-verifier/scripts/pages_guide_cache.py record \
    --plan "$RUNNER_TEMP/guide-plan.json" --generation-dir "$RUNNER_TEMP/guide-generation"
fi
# END guide
    ;;
  compare)
# BEGIN compare
generation=()
if [ "$GUIDE_REUSED" != 'true' ]; then
  # A job output naming an artifact does not prove its download succeeded.
  # Missing or invalid fresh-generation evidence leaves the browser check enabled.
  generation=(--plan "$RUNNER_TEMP/guide-generation/cache-plan.json" --input-key "$INPUT_KEY")
fi
python3 -S .pages-verifier/scripts/pages_guide_cache.py compare \
  --archive .downloaded-pages/artifact.tar --inventory-sha "$INVENTORY_SHA" "${generation[@]}"
# END compare
    ;;
  verify)
# BEGIN verify
if [ -n "$GUIDE_PAGE" ] && [ -z "${REUSED_RUN:-}" ]; then
  if [[ ! "$PSWB_COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
    echo "::error::Missing or invalid PSWB renderer revision from build" >&2
    exit 1
  fi
  # Only the downloaded final artifact is served; guide_site is never rerun here.
  PSWB_CHROME="$(command -v google-chrome || command -v chromium || true)"
  export PSWB_CHROME
  pinned_pswb="pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@$PSWB_COMMIT"
  verifier=(uv run --no-project --with playwright --with "$BTK" --with "$pinned_pswb" python)
  if [ -f "${GUIDE_RECORDED_PLAN:-}" ]; then
    # A uv overlay can include packages from the base interpreter. Use the
    # same isolated environment construction as the measured generation.
    if runtime=$(cd .pages-verifier/scripts && python3 -B -S -c \
      'import sys; from pages_guide_cache import prepare_verification_runtime; print(*prepare_verification_runtime(*sys.argv[1:]), sep=chr(10))' \
      "$GUIDE_RECORDED_PLAN" "$BTK" "$pinned_pswb"); then
      mapfile -t prepared <<< "$runtime"
      verifier=("${prepared[0]}")
      if [ -n "${prepared[1]:-}" ]; then
        PSWB_CHROME="${prepared[1]}"
        export PSWB_CHROME
      fi
    fi
  fi
  "${verifier[@]}" .pages-verifier/scripts/verify_pages_artifact.py .downloaded-pages/artifact.tar \
    --report pages-inspection.json --guide-dir "$GUIDE_DIR" \
    --overlay "$GUIDE_OVERLAY" --output-dir "$RUNNER_TEMP/guide-overlay"
else
  if [ -n "${REUSED_RUN:-}" ]; then
    echo "Final file hashes and modes match browser evidence from run $REUSED_RUN. Static inspection runs on this upload." >> "$GITHUB_STEP_SUMMARY"
  fi
  python3 -S .pages-verifier/scripts/verify_pages_artifact.py .downloaded-pages/artifact.tar --report pages-inspection.json
fi
# END verify
    ;;
  overlay)
# BEGIN overlay
if [ -f "$OVERLAY_DIR/overlay.md" ]; then cat "$OVERLAY_DIR/overlay.md" >> "$GITHUB_STEP_SUMMARY"; fi
# END overlay
    ;;
  save)
# BEGIN save
if [ -f "$RUNNER_TEMP/guide-generation/cache-plan.json" ]; then
  cp "$RUNNER_TEMP/guide-generation/cache-plan.json" "$RUNNER_TEMP/guide-overlay/"
  python3 -S .pages-verifier/scripts/pages_guide_cache.py save \
    --archive .downloaded-pages/artifact.tar --inspection pages-inspection.json \
    --overlay "$RUNNER_TEMP/guide-overlay" --cache "$RUNNER_TEMP/guide-cache"
fi
# END save
    ;;
  measure)
# BEGIN measure
python3 -B -S - <<'PY'
import json, math, os, shutil, subprocess, sys, time
from pathlib import Path

tools = Path('.pages-verifier').resolve()
fixture = Path('.guide-cache-fixture').resolve()
sys.path.insert(0, str(tools / 'scripts'))
import pages_guide_cache as cache

measurement = {'schema': 'pages-guide-cache-measurement/1', 'mode': 'pr-local-roundtrip',
               'same_run': True, 'status': 'unmeasured', 'run_id': os.environ['GITHUB_RUN_ID'],
               'measurement_attempt': os.environ['GITHUB_RUN_ATTEMPT'], 'times_seconds': {},
               'scope': 'Local restore of this PR build after uploaded-tar verification; no second browser run or Actions output-cache transfer.'}
def seconds(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError('missing or invalid phase timing')
    return value

try:
    key = os.environ['GUIDE_CACHE_KEY']
    if not key:
        raise ValueError('guide plan unavailable: ' + os.environ['PLAN_REASON'])
    if os.environ['GUIDE_CACHE_SAVED'] != 'true' or os.environ['SAVED_CACHE_KEY'] != key:
        raise ValueError('verified local bundle unavailable: ' + os.environ['SAVE_REASON'])
    plan_path = Path(os.environ['RUNNER_TEMP']) / 'guide-generation/cache-plan.json'
    measured = cache.read_json(plan_path)
    if measured['key'] != key or measured['provenance']['run_id'] != os.environ['GITHUB_RUN_ID']:
        raise ValueError('measurement must use this build and run')
    measurement.update(key=key, source_sha=measured['manifest']['source']['head'],
                       workflow_sha=measured['provenance']['workflow_sha'],
                       generation_attempt=measured['provenance']['run_attempt'])
    measurement['times_seconds'].update(plan=seconds(os.environ['PLAN_SECONDS']),
        generation=seconds(measured['generation_seconds']), save=seconds(os.environ['SAVE_SECONDS']))
    measurement['times_seconds']['final_overlay'] = seconds(cache.read_json('pages-inspection.json')['overlay_seconds'])
    for name in cache.TOOL_FILES:
        destination = fixture / '.pages-verifier' / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tools / name, destination)
    # Keep the measurement's outputs separate from production step outputs.
    child_env = {key: value for key, value in os.environ.items() if key not in ('GITHUB_OUTPUT', 'GITHUB_ENV')}
    started = time.monotonic()
    restored = subprocess.run([sys.executable, '-S', str(tools / 'scripts/pages_guide_cache.py'), 'restore',
        '--plan', str(plan_path), '--cache', str(Path(os.environ['RUNNER_TEMP']) / 'guide-cache'),
        '--workspace', str(fixture), '--overlay', str(Path(os.environ['RUNNER_TEMP']) / 'guide-cache-restored-overlay')],
        env=child_env, check=True, capture_output=True, text=True, timeout=120)
    measurement['times_seconds']['restore_process'] = time.monotonic() - started
    result = json.loads(restored.stdout)
    measurement['restore'] = result
    if result.get('hit') is not True or str(result.get('previous_run_id')) != os.environ['GITHUB_RUN_ID']:
        raise ValueError('verified fixture restore was not measured: ' + str(result.get('reason', 'missing result')))
    measurement['times_seconds']['restore'] = seconds(result['restore_seconds'])
    started = time.monotonic()
    compared = subprocess.run([sys.executable, '-S', str(tools / 'scripts/pages_guide_cache.py'),
        'compare', '--archive', str(Path('.downloaded-pages/artifact.tar').resolve()),
        '--inventory-sha', result['inventory_sha']], env=child_env, check=True,
        capture_output=True, text=True, timeout=120)
    measurement['times_seconds']['compare_process'] = time.monotonic() - started
    if json.loads(compared.stdout).get('match') is not True:
        raise ValueError('previous browser receipt does not cover the final upload')
    measurement['status'] = 'success'
except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
    measurement['reason'] = str(error)
Path('guide-cache-measurement.json').write_text(json.dumps(measurement, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps(measurement, ensure_ascii=False, sort_keys=True))
with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
    summary.write('\n## Parent PR guide cache measurement\n\n')
    summary.write('Mode: `pr-local-roundtrip`; generation and restore belong to this run.\n\n')
    summary.write('| Measured phase | Seconds |\n| --- | ---: |\n')
    for phase, elapsed in measurement['times_seconds'].items():
        summary.write(f'| {phase} | {elapsed:.6f} |\n')
    summary.write('\nGeneration time excludes the final browser inspection. One fresh browser validation; restore checks its existing bytes and evidence. '
                  'Checkout, Actions cache transfer and total job time are outside these phase values. '
                  'This is not a cache hit between two workflow runs.\n')
    if measurement['status'] != 'success':
        summary.write('\nMeasurement failed: ' + measurement.get('reason', 'incomplete evidence').replace('\n', ' ') + '\n')
if measurement['status'] != 'success':
    raise SystemExit('parent PR guide cache measurement is incomplete')
PY
# END measure
    ;;
  bundle)
# BEGIN bundle
echo "key=$INPUT_KEY-site-$SITE_SHA-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" >> "$GITHUB_OUTPUT"
# END bundle
    ;;
  receipt)
# BEGIN receipt
printf '%s\n' "$BUNDLE" > "$RUNNER_TEMP/guide-publication"
# END receipt
    ;;
  parent-tests)
# BEGIN parent-tests
# tools/ holds the parent tools these tests import (pytest.ini declares the same pythonpath)
PYTHONPATH=tools uv run --locked --only-group pages python -m unittest discover -s tests -p test_ci_status.py
PYTHONPATH=tools uv run --locked --only-group pages --only-group observe python -m unittest discover -s tests -p test_audit_pages.py
PYTHONPATH=tools uv run --locked --only-group pages python -m unittest discover -s tests -p test_unified_operations.py
# END parent-tests
    ;;
  parent-smoke)
# BEGIN parent-smoke
tar -cf "$RUNNER_TEMP/audit-live-smoke.tar" -C /tmp/audit-live-smoke .
python3 -S scripts/verify_pages_artifact.py "$RUNNER_TEMP/audit-live-smoke.tar"
PYTHONPATH=tools python3 -S - <<'PY'
from pathlib import Path
from scripts.unified_operations import read_audit_markdown

out = Path("/tmp/audit-live-smoke")
md = (out / "audit.md").read_text(encoding="utf-8")
data = read_audit_markdown(md)
assert not (out / "unified-data.json").exists() and not (out / "integration-audit.md").exists()
c004 = data["c004_producer_steps"]
assert c004["archive_verification"] == "not_checked", c004
state = c004["state"]
scopes = c004["scopes"]
assert "成果物ZIPの取得・原本の独立照合は未実施" in md
assert state in ("observed", "unknown"), c004
if "run_id" in c004:
    main = next(row for row in data["integrations"] if row["repository"] == "Aoi")
    assert c004["head_sha"] == main["head_sha"], c004
    assert type(c004["run_id"]) is int and c004["run_id"] > 0, c004
    assert type(c004["attempt"]) is int and c004["attempt"] > 0, c004
    base = f"https://github.com/myon-bioinformatics/Aoi/actions/runs/{c004['run_id']}"
    assert c004["url"] == f"{base}/attempts/{c004['attempt']}" and c004["url"] in md, c004
    rows = [r for r in data["main_workflows"]["runs"] if
            (r["repository"], r["workflow_id"], r["event"], r["run_id"], r["attempt"], r["head_sha"]) ==
            ("Aoi", 373831807, "push", c004["run_id"], c004["attempt"], c004["head_sha"])]
    assert len(rows) == 1 and rows[0]["current_main"] is True, c004
else:
    assert state == "unknown" and not any(k in c004 for k in ("url", "head_sha", "attempt")), c004
if state == "unknown":
    assert scopes == [] and c004["reason"] and c004["reason"] in md, c004
else:
    assert "run_id" in c004 and [row["python"] for row in scopes] == ["3.12", "3.15"], c004
    for scope in scopes:
        assert scope["state"] in ("producer_steps_succeeded", "producer_steps_not_successful", "unknown"), scope
        if "job_url" in scope or scope["state"] != "unknown":
            assert scope["job_url"].startswith(f"{base}/job/"), scope
            job_id = scope["job_url"].removeprefix(f"{base}/job/")
            assert job_id.isascii() and job_id.isdecimal() and int(job_id) > 0, scope
        assert f"Python {scope['python']}: {scope['state']}" in md, scope
print(f"Live Pages C004: {state}; disclosure matches TOON and archive not verified")
PY
# END parent-smoke
    ;;
  *) echo "Unknown Pages stage" >&2; exit 2 ;;
esac
