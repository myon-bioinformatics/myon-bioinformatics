#!/usr/bin/env python3
"""Parent-site helpers for browser-evidence.yml: phone navigation contract and dashboard rendering."""
from __future__ import annotations

import argparse
import gzip
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / "tools")):  # scripts.* and the parent tools it imports
    if path not in sys.path:
        sys.path.insert(0, path)


def run_phone_contract() -> None:
    """Run the existing real phone navigation and offline Format Lab tests; fail closed on skips."""
    targets = (
        "tests.test_audit_pages.PublicationTests.test_btk_walks_every_site_page_in_a_phone_browser",
        "tests.test_format_lab_pptx.PptxBenchmarkTests.test_format_lab_in_a_phone_browser",
    )
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(targets))
    if result.testsRun != len(targets) or result.skipped or not result.wasSuccessful():
        raise RuntimeError("The phone navigation and Format Lab offline contracts must both run and pass without skips.")


def render_dashboard_site(observations_gz: Path, site_dir: Path, repo_root: Path) -> Path:
    """Render checked-in dashboard observations into site_dir using pinned PySaiyanWeBoo."""
    import pysaiyanweboo as ui
    from scripts.unified_operations import write_workspace

    with gzip.open(observations_gz, "rb") as handle:
        evidence = json.loads(handle.read().decode("utf-8"))
    site = Path(site_dir)
    site.mkdir(parents=True, exist_ok=True)
    write_workspace(
        {"generated_at": evidence["built_at"], "records": [{"id": r["id"]} for r in evidence["records"]]},
        evidence,
        {"weeks": []},
        site,
        Path(repo_root),
        ui=ui,
    )
    (site / "pswb-records.js").write_text(ui.js_source("records.js"), encoding="utf-8")
    return site


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("phone-contract", help="exercise the site navigation and offline Format Lab phone contracts (fail on skip)")
    dash = sub.add_parser("render-dashboard", help="render checked-in observations into a static site directory")
    dash.add_argument("--observations", type=Path, default=Path("site/evidence/observations.json.gz"))
    dash.add_argument("--site", type=Path, default=Path("evidence-site"))
    dash.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        if args.command == "phone-contract":
            run_phone_contract()
            return 0
        print(render_dashboard_site(args.observations, args.site, args.repo_root))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, "browser-evidence-site: " + str(exc) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
