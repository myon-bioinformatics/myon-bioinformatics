#!/usr/bin/env python3
"""Read-only post-deployment link checks for every active public Pages root."""
import json
import sys
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ci_status import OWNER, ghi
from scripts.build_audit_pages import load_vendored

github_links = load_vendored("myon_bioinformatics_cli_args", "vendor/cli_args.py").github_links

NAMES = ("BlueProbe", "BrowserTestKit", "Err-o-RoadRunner", "PythDRagoras",
         "QueRyu", "SakAnalytics", "SciSeqInfSuites",
         "TalkCompress", "TaxOntOy", "TopOntoLogy")
BASE = f"https://{OWNER}.github.io/"
WIDTHS = (390, 1200)


def pages_targets(repositories):
    """Select active public Pages repositories from the complete GitHub inventory."""
    targets = {}
    for row in repositories:
        if not isinstance(row, dict):
            raise ValueError("invalid repository inventory row")
        if row.get("private") is not False or row.get("archived") is not False:
            continue
        full = row.get("full_name")
        if not isinstance(full, str) or full.partition("/")[0].lower() != OWNER.lower():
            raise ValueError("unexpected repository identity")
        if type(row.get("has_pages")) is not bool:
            raise ValueError("missing has_pages: " + full)
        if row["has_pages"]:
            name = full.partition("/")[2]
            targets[name] = github_links(full)["pages"]
    if BASE not in targets.values():
        raise ValueError("portfolio Pages root missing from inventory")
    return [*sorted(targets.items(), key=lambda pair: pair[0].lower()), ("portfolio-tools", BASE + "tools/")]


def discover_targets():
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    with ghi.operation(timeout=30):
        return pages_targets(ghi.pages(f"users/{OWNER}/repos?type=owner", transport="urllib", timeout=30))


def check_links(hrefs, request, cache):
    """HTTP status is shared across fragments and across pages, not anchor validation."""
    checks = {}
    problems = []
    for href in dict.fromkeys(hrefs):
        parsed = urlsplit(href)
        if parsed.scheme not in ("https", "http") or parsed.netloc != urlsplit(BASE).netloc:
            continue
        url = urldefrag(href).url
        if url not in cache:
            try:
                res = request.get(url, max_redirects=5)
                try:
                    cache[url] = res.status
                finally:
                    res.dispose()
            except Exception as exc:
                cache[url] = str(exc)
        status = cache[url]
        checks[href] = status
        if not isinstance(status, int):
            problems.append("internal link unavailable: " + href)
        elif status >= 400:
            problems.append("broken internal link: " + href)
    return checks, problems


def main():
    output = Path("pages-smoke-results")
    output.mkdir(exist_ok=True)
    failures = []
    results = []
    cache = {}
    try:
        targets = discover_targets()
    except Exception as exc:
        error = {"inventory_error": type(exc).__name__, "code": getattr(exc, "code", None)}
        (output / "results.json").write_text(json.dumps(error), encoding="utf-8")
        print(json.dumps(error))
        return 1
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        request = p.request.new_context(timeout=20000)
        for name, url in targets:
            # Keep both existing guide viewports; new sites need only one for link coverage.
            for width in WIDTHS if name in NAMES else WIDTHS[:1]:
                item = {"site": name, "width": width, "url": url}
                page = browser.new_page(viewport={"width": width, "height": 850})
                try:
                    response = page.goto(url, wait_until="networkidle", timeout=30000)
                    item["status"] = response.status if response else None
                    item["title"] = page.title()
                    item["body_length"] = len(page.locator("body").inner_text().strip())
                    item["document_width"] = page.evaluate("document.documentElement.scrollWidth")
                    item["viewport_width"] = page.evaluate("document.documentElement.clientWidth")
                    item["broken_images"] = page.locator("img").evaluate_all(
                        "(xs) => xs.filter(x => !x.complete || x.naturalWidth === 0).map(x => x.src)")
                    item["favicon"] = page.locator("link[rel~='icon']").count() > 0
                    item["links"] = page.locator("a[href]").count()
                    item["code_blocks"] = page.locator("pre, code").count()
                    item["code_overflow"] = page.locator("pre").evaluate_all(
                        "(xs) => xs.filter(x => x.scrollWidth > x.clientWidth + 2 && getComputedStyle(x).overflowX === 'visible').length")
                    page.screenshot(path=str(output / f"{name}-{width}.png"), full_page=True)
                    problems = []
                    if not response or response.status >= 400: problems.append("HTTP error")
                    if name in NAMES:
                        if item["body_length"] < 40: problems.append("missing body text")
                        if item["document_width"] > item["viewport_width"] + 2: problems.append("horizontal overflow")
                        if item["broken_images"]: problems.append("broken images")
                        if item["code_overflow"]: problems.append("uncontained code overflow")
                        if not item["favicon"]: problems.append("favicon declaration missing")
                    if width == 390:
                        hrefs = page.locator("a[href]").evaluate_all("(xs) => [...new Set(xs.map(x => x.href))]")
                        item["link_checks"], link_problems = check_links(hrefs, request, cache)
                        problems.extend(link_problems)
                    item["problems"] = problems
                    if problems: failures.append(f"{name} {width}px: {', '.join(problems)}")
                except Exception as exc:
                    item["error"] = str(exc)
                    failures.append(f"{name} {width}px: {exc}")
                finally:
                    results.append(item)
                    page.close()
        request.dispose()
        browser.close()
    (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"checked": len(results), "sites": len(targets), "unique_http_urls": len(cache), "failures": failures}, ensure_ascii=False, indent=2))
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
