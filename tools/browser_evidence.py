#!/usr/bin/env python3
"""📸 Screenshot evidence: ``capture`` shoots a page with one engine, ``record`` writes its manifest using BrowserTestKit.

Engines stay independent: Playwright and Stagehand are their own Python packages, imported only by ``capture``.
"""
from __future__ import annotations

import argparse, asyncio, json, os, shutil, subprocess, tempfile
from pathlib import Path

ENGINES = frozenset({"playwright", "stagehand"})


async def _shoot(engine: str, url: str, png: Path, ready: str | None) -> None:
    """One headless screenshot with ``engine``'s own SDK; ``CHROME_BIN`` picks the browser binary when set."""
    chrome = os.environ.get("CHROME_BIN")

    async def shoot(page):
        await page.goto(url)
        if ready and not await page.wait_for_selector(ready):
            raise RuntimeError("capture page did not become ready")
        await page.screenshot(path=str(png))

    if engine == "stagehand":
        from stagehand import Stagehand, local_browser
        browser = await local_browser.launch(headless=True, executable_path=chrome)
        try:
            sdk = await Stagehand.create(browser=browser)                   # 🔑 a local session: no model credentials
            try:
                await shoot(await browser.context.new_page())
            finally:
                await sdk.close()
        finally:
            await browser.close()
    else:
        from playwright.async_api import async_playwright
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(executable_path=chrome)
            try:
                await shoot(await browser.new_page())
            finally:
                await browser.close()


def capture(engine: str, url: str, root: Path, *, run_id: str, ready: str | None = None, head_sha: str | None = None) -> Path:
    """📸 ``url`` with ``engine`` into ``root/<engine>/`` (screenshot.png + evidence.json); the folder appears only after both validate.
    ``ready`` waits for a selector first; ``head_sha`` defaults to this checkout's HEAD."""
    if engine not in ENGINES:
        raise ValueError("unsupported browser engine")
    from btk import record_screenshot

    head_sha = head_sha or subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=Path(__file__).resolve().parent,
                                          capture_output=True, text=True, check=True).stdout.strip()
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{engine}-", dir=root))
    try:
        png = work / "screenshot.png"
        asyncio.run(_shoot(engine, url, png, ready))
        manifest = record_screenshot(engine, png, work, run_id=run_id, head_sha=head_sha)
        (work / "evidence.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return work.rename(root / engine)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def capture_and_verify_directory(
    engine: str,
    site_dir: Path,
    root: Path,
    *,
    run_id: str,
    expected_sha: str,
    path_fragment: str = "/index.html#queue",
    ready: str | None = "#queue-list > article:not([hidden])",
) -> dict:
    """Serve site_dir on localhost, capture a screenshot with engine, and verify evidence.json matches the canonical BTK receipt."""
    from btk import record_screenshot, serve_static

    with serve_static(site_dir) as origin:
        capture(engine, origin + path_fragment, root, run_id=run_id, ready=ready, head_sha=expected_sha)
    out = Path(root) / engine
    manifest = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
    expected = record_screenshot(engine, out / "screenshot.png", out, run_id=run_id, head_sha=expected_sha)
    if manifest != expected:
        raise ValueError("recorded browser evidence manifest does not match recomputed record")
    return expected


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="📸 Capture or record one engine's screenshot evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    shoot = commands.add_parser("capture", help="📸 screenshot a page into ROOT/ENGINE/ with its manifest")
    shoot.add_argument("--engine", choices=sorted(ENGINES), required=True, help="browser engine (its Python SDK must be installed)")
    shoot.add_argument("--url", required=True, help="page to capture")
    shoot.add_argument("--root", type=Path, required=True, help="evidence directory; ENGINE/ appears inside it")
    shoot.add_argument("--run-id", required=True, help="Actions run ID of the capture")
    shoot.add_argument("--ready", help="CSS selector to wait for before the screenshot")
    shoot.add_argument("--head-sha", help="lowercase 40-hex commit SHA (default: this checkout's HEAD)")
    note = commands.add_parser("record", help="🧾 write the manifest of an existing screenshot")
    note.add_argument("--engine", choices=sorted(ENGINES), required=True, help="browser engine that took the screenshot")
    note.add_argument("--root", type=Path, required=True, help="evidence directory that contains the screenshot")
    note.add_argument("--screenshot", type=Path, required=True, help="PNG inside --root")
    note.add_argument("--run-id", required=True, help="Actions run ID of the capture")
    note.add_argument("--head-sha", required=True, help="lowercase 40-hex commit SHA that was captured")
    note.add_argument("--output", type=Path, required=True, help="manifest JSON to write")
    verify = commands.add_parser("capture-site", help="📸 serve a static site on localhost, capture, and verify manifest")
    verify.add_argument("--engine", choices=sorted(ENGINES), required=True)
    verify.add_argument("--site", type=Path, default=Path("evidence-site"))
    verify.add_argument("--root", type=Path, default=Path("evidence"))
    verify.add_argument("--run-id", required=True)
    verify.add_argument("--head-sha", required=True)
    verify.add_argument("--path", default="/index.html#queue")
    verify.add_argument("--ready", default="#queue-list > article:not([hidden])")
    args = parser.parse_args(argv)
    try:
        if args.command == "capture":
            print(capture(args.engine, args.url, args.root, run_id=args.run_id, ready=args.ready, head_sha=args.head_sha))
            return 0
        if args.command == "capture-site":
            print(json.dumps(capture_and_verify_directory(
                args.engine, args.site, args.root,
                run_id=args.run_id, expected_sha=args.head_sha,
                path_fragment=args.path, ready=args.ready,
            )))
            return 0
        from btk import record_screenshot

        result = record_screenshot(args.engine, args.screenshot, args.root, run_id=args.run_id, head_sha=args.head_sha)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, "browser-evidence: " + str(exc) + "\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
