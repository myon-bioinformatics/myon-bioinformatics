"""Live Pages discovery, HTTP deduplication and optional real-browser image checks."""
from pathlib import Path
from shutil import which
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import check_live_pages as smoke


def repo(name, **overrides):
    return {"full_name": f"{smoke.OWNER}/{name}", "private": False,
            "archived": False, "has_pages": True, **overrides}


def test_discovery_uses_active_pages_inventory_and_portfolio_tools():
    owner_site = f"{smoke.OWNER}.github.io"
    targets = dict(smoke.pages_targets([
        repo(owner_site), repo("NewGuide"),
        repo("Retired", archived=True), repo("Private", private=True),
        repo("NoPages", has_pages=False),
    ]))
    assert targets == {owner_site: smoke.BASE, "NewGuide": smoke.BASE + "NewGuide/",
                       "portfolio-tools": smoke.BASE + "tools/"}
    with pytest.raises(ValueError, match="portfolio Pages root"):
        smoke.pages_targets([repo("NewGuide")])
    with pytest.raises(ValueError, match="has_pages"):
        smoke.pages_targets([repo(owner_site), repo("Unknown", has_pages=None)])


def test_http_link_checks_share_fragmentless_requests_but_keep_source_evidence():
    request = Mock()
    good = SimpleNamespace(status=200, dispose=Mock())
    missing = SimpleNamespace(status=404, dispose=Mock())
    request.get.side_effect = [good, missing, TimeoutError("offline")]
    cache = {}
    root = smoke.BASE + "tools/"
    bad = smoke.BASE + "missing/"
    offline = smoke.BASE + "offline/"
    first, errors = smoke.check_links(
        [root + "#chat", root + "#maps", bad, "https://example.org/"], request, cache)
    assert first == {root + "#chat": 200, root + "#maps": 200, bad: 404}
    assert errors == ["broken internal link: " + bad]
    second, errors = smoke.check_links([root + "#world", bad + "#section", offline], request, cache)
    assert second == {root + "#world": 200, bad + "#section": 404, offline: "offline"}
    assert errors == ["broken internal link: " + bad + "#section", "internal link unavailable: " + offline]
    assert request.get.call_count == 3
    assert [call.args[0] for call in request.get.call_args_list] == [root, bad, offline]
    good.dispose.assert_called_once()
    missing.dispose.assert_called_once()


def test_guides_share_one_header_and_a_stale_one_is_named():
    shared = "🏠 🐙 ⭐ 📤 ⚙️ | ☰ 📂 💾 📋 ⋯"
    stale = "🏠 🐙 📂 💾 ⭐ ⚙️ | ☰ ⋯"
    results = [{"site": "A", "chrome": shared}, {"site": "B", "chrome": shared}, {"site": "C", "chrome": stale},
               {"site": "portfolio-tools", "chrome": None}, {"site": "A", "width": 1200}]
    assert smoke.chrome_drift(results) == [f"C: header {stale} differs from {shared}"]
    assert smoke.chrome_drift(results[:2]) == []
    assert smoke.chrome_drift([{"site": "x"}]) == []


@pytest.mark.parametrize("width", smoke.WIDTHS)
def test_lazy_images_settle_without_hiding_broken_or_pending_images(width):
    playwright = pytest.importorskip("playwright.sync_api")
    good = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    bad = "data:image/gif;base64,AAAA"
    with playwright.sync_playwright() as p:
        options = {}
        if not Path(p.chromium.executable_path).is_file():
            executable = which("chromium") or which("chromium-browser") or which("google-chrome")
            if not executable:
                pytest.skip("Chromium not installed")
            options["executable_path"] = executable
        browser = p.chromium.launch(**options)
        try:
            page = browser.new_page(viewport={"width": width, "height": 850})
            page.set_content(
                '<div style="height:8000px"></div>'
                f'<img id="good" width="720" height="512" loading="lazy" src="{good}">'
                f'<img width="720" height="512" loading="lazy" src="{bad}">',
                wait_until="networkidle",
            )
            assert page.locator("#good").evaluate("(x) => !x.complete")
            assert page.locator("img").evaluate_all(smoke.IMAGE_STATUS, 10000) == {
                "broken": [bad], "pending": [],
            }
            assert page.locator("#good").evaluate("(x) => x.naturalWidth") == 1
            # A never-settling decode must still fail the guide check, not vanish.
            assert page.evaluate(
                "async () => { const inspect = " + smoke.IMAGE_STATUS
                + "; return inspect([{complete:false,loading:'lazy',src:'pending',"
                  "decode:()=>new Promise(()=>{})}], 20); }"
            ) == {"broken": [], "pending": ["pending"]}
        finally:
            browser.close()
