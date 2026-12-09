# Browser evidence: parent-owned contract (Issue #56)

The `Browser capture evidence` workflow draws the 🛰️ dashboard from the checked-in
`site/evidence/observations.json.gz` (`scripts/unified_operations.py`, the Pages build's own `write_workspace`),
captures it with each SDK, waits for its open records to render and publishes separate PNG
and manifest pairs. Both engines are Python SDKs (`playwright`, `stagehand`), imported only by
`browser_evidence.capture`; the Stagehand lane uses a local SDK browser session and
requires no model credentials. Run either engine locally with its SDK over the pages group,
after starting the page you want to capture (`CHROME_BIN` picks the browser binary):

```sh
uv run --locked --only-group pages --with stagehand==4.2.0 python tools/browser_evidence.py capture --engine stagehand \
  --url 'http://localhost:8000/index.html#queue' --root build/browser --run-id run-123 --ready '#queue-list > article:not([hidden])'
```

For a local static site, the existing `capture-site` command uses BrowserTestKit's
`serve_static()` from the locked `observe` dependency group, rather than its
own HTTP server. Use the same groups as the browser evidence workflow:

```sh
uv run --locked --only-group pages --only-group observe --with playwright==1.64.0 \
  python tools/browser_evidence.py capture-site --engine playwright --site evidence-site \
  --root build/browser --run-id 123 --head-sha "$GITHUB_SHA"
```

The `record` command still works without site packages.

Use a new output directory per run. `--ready` waits for a page-specific selector.
Each engine publishes its subdirectory only after the PNG and the manifest
validate. The manifest records the actual local checkout SHA (`--head-sha` overrides it).

- 🧾 `record` (and the `record()` function) is stdlib-only, accepts one existing PNG screenshot
  produced by either engine, and records engine, run ID, checkout SHA, relative
  path, size and SHA-256 in `browser-screenshot-evidence/1`.
- 📸 `capture` (and `capture()`) shoots with the engine's own SDK and calls `record`; Node callers reach it through `py_launch.cjs`.
- Playwright and Stagehand run **independently**. Neither is a prerequisite for
  the other; no paired screenshots, visual equivalence or double-pass gate.
- Engine-specific dependencies, prompts and launch options remain separate.
- The shared contract owns metadata and safe root-relative evidence paths, not
  visual assertions.
- Flutter/Dart/navigation behavior stays in the Flutter consumer.
- Do not delete consumer implementations until a parent engine runner exists,
  equivalent tests pass and the actual screenshot artifacts are inspected.

Example (after an engine produced `build/browser/shot.png`):

```sh
python -S tools/browser_evidence.py record --engine playwright --root build/browser \
  --screenshot build/browser/shot.png --run-id 123 --head-sha "$GITHUB_SHA" \
  --output build/browser/evidence.json
```
