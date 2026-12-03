#!/usr/bin/env python3
"""📸 Screenshot evidence: ``capture`` shoots a page with one engine, ``record`` writes its stdlib-only manifest.

Engines stay independent: Playwright and Stagehand are their own Python packages, imported only by ``capture``.
"""
from __future__ import annotations

import argparse, asyncio, hashlib, json, os, shutil, struct, subprocess, tempfile, zlib
from pathlib import Path

SCHEMA = "browser-screenshot-evidence/1"
ENGINES = frozenset({"playwright", "stagehand"})


def validate_png(data: bytes) -> None:
    """Check PNG chunk framing, CRC and required chunks (not pixel decoding)."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG signature")
    offset = 8
    seen_ihdr = seen_idat = seen_iend = False
    while offset < len(data):
        if len(data) - offset < 12:
            raise ValueError("truncated PNG chunk")
        size = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4:offset + 8]
        end = offset + 12 + size
        if end > len(data):
            raise ValueError("truncated PNG chunk")
        body = data[offset + 8:offset + 8 + size]
        expected_crc = struct.unpack_from(">I", data, offset + 8 + size)[0]
        if zlib.crc32(kind + body) != expected_crc:
            raise ValueError("PNG chunk CRC mismatch")
        if not seen_ihdr:
            if kind != b"IHDR" or size != 13:
                raise ValueError("missing PNG IHDR")
            width, height = struct.unpack_from(">II", body)
            if width == 0 or height == 0:
                raise ValueError("invalid PNG dimensions")
            seen_ihdr = True
        elif kind == b"IHDR":
            raise ValueError("duplicate PNG IHDR")
        if kind == b"IDAT":
            seen_idat = True
        if kind == b"IEND":
            if size != 0 or not seen_idat or end != len(data):
                raise ValueError("invalid PNG IEND")
            seen_iend = True
            break
        offset = end
    if not (seen_ihdr and seen_idat and seen_iend):
        raise ValueError("incomplete PNG")


def record(engine: str, screenshot: Path, root: Path, *, run_id: str, head_sha: str) -> dict:
    if engine not in ENGINES:
        raise ValueError("unsupported browser engine")
    if not run_id or not run_id.strip():
        raise ValueError("run_id is required")
    if len(head_sha) != 40 or any(c not in "0123456789abcdef" for c in head_sha):
        raise ValueError("head_sha must be a lowercase 40-character Git SHA")
    base = root.resolve(strict=True)
    image = screenshot.resolve(strict=True)
    if not image.is_relative_to(base) or not image.is_file() or image.suffix.lower() != ".png":
        raise ValueError("screenshot must be a PNG file within the evidence root")
    data = image.read_bytes()
    validate_png(data)
    return {
        "schema": SCHEMA,
        "engine": engine,
        "run_id": run_id,
        "head_sha": head_sha,
        "screenshot": image.relative_to(base).as_posix(),
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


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
    head_sha = head_sha or subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=Path(__file__).resolve().parent,
                                          capture_output=True, text=True, check=True).stdout.strip()
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{engine}-", dir=root))
    try:
        png = work / "screenshot.png"
        asyncio.run(_shoot(engine, url, png, ready))
        manifest = record(engine, png, work, run_id=run_id, head_sha=head_sha)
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
    """Serve site_dir on localhost, capture a screenshot with engine, and verify evidence.json matches record()."""
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    import threading

    class _QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            return

    bound = functools.partial(_QuietHandler, directory=str(Path(site_dir).resolve()))
    server = ThreadingHTTPServer(("127.0.0.1", 0), bound)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}{path_fragment}"
        capture(engine, url, root, run_id=run_id, ready=ready, head_sha=expected_sha)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    out = Path(root) / engine
    manifest = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
    expected = record(engine, out / "screenshot.png", out, run_id=run_id, head_sha=expected_sha)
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
        result = record(args.engine, args.screenshot, args.root, run_id=args.run_id, head_sha=args.head_sha)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, "browser-evidence: " + str(exc) + "\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
