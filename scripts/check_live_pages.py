#!/usr/bin/env python3
"""Read-only post-deployment link checks for every active public Pages root."""
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from ci_status import OWNER, ghi
from repo_cli import load_cli_args

github_links = load_cli_args().github_links

NAMES = ("BlueProbe", "BrowserTestKit", "Err-o-RoadRunner", "PythDRagoras",
         "QueRyu", "SakAnalytics", "SciSeqInfSuites",
         "TalkCompress", "TaxOntOy", "TopOntoLogy")
BASE = f"https://{OWNER}.github.io/"
WIDTHS = (390, 1200)
# 🧰 A usage guide's shared header (PySaiyanWeBoo's chrome behind nav[data-ui-back]): the header's emoji, then the side's.
CHROME_MARKS = """() => { const nav = document.querySelector('nav[data-ui-back]'); if (!nav) return null;
  const side = nav.parentElement && nav.parentElement.querySelector(':scope > .ui-world-side');
  const marks = root => root ? [...root.children].map(c => c.matches('details') ? c.querySelector(':scope > summary') : c)
    .map(c => c ? c.textContent.trim() : '').filter(Boolean) : [];
  return [...marks(nav), '|', ...marks(side)].join(' '); }"""


# Follow the BrowserTestKit distinction between pending and completed broken images.
# A full-guide check must also activate lazy images, without treating an unresolved load as success.
IMAGE_STATUS = """async (xs, timeoutMs) => {
  for (const x of xs) if (!x.complete && x.loading === 'lazy') x.loading = 'eager';
  let timer;
  try {
    await Promise.race([
      Promise.allSettled(xs.filter(x => !x.complete).map(x => x.decode())),
      new Promise(resolve => { timer = setTimeout(resolve, timeoutMs); })
    ]);
  } finally { clearTimeout(timer); }
  const src = x => x.currentSrc || x.src;
  return {
    broken: xs.filter(x => x.complete && x.naturalWidth === 0).map(src),
    pending: xs.filter(x => !x.complete).map(src)
  };
}"""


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


def chrome_drift(results):
    """🧰 Every usage guide carries PySaiyanWeBoo's one shared header, so their emoji agree; a guide whose header differs
    from most guides' was deployed with an older renderer (it rebuilds daily) or adds its own."""
    seen = [item for item in results if item.get("chrome")]
    if not seen:
        return []
    common = Counter(item["chrome"] for item in seen).most_common(1)[0][0]
    return [f"{item['site']}: header {item['chrome']} differs from {common}" for item in seen if item["chrome"] != common]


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
                    images = page.locator("img").evaluate_all(IMAGE_STATUS, 10000)
                    item["broken_images"] = images["broken"]
                    item["pending_images"] = images["pending"]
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
                        if item["pending_images"]: problems.append("images still pending")
                        if item["code_overflow"]: problems.append("uncontained code overflow")
                        if not item["favicon"]: problems.append("favicon declaration missing")
                    if width == 390:
                        item["chrome"] = page.evaluate(CHROME_MARKS)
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
    failures.extend(chrome_drift(results))
    (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"checked": len(results), "sites": len(targets), "unique_http_urls": len(cache), "failures": failures}, ensure_ascii=False, indent=2))
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
