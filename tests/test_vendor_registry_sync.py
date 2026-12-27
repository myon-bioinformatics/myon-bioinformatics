"""📒 vendor-consumers.jsonl against each child's reviewed lock: one section per consumer (what is registered, what is deliberately not proposed)."""

import json
from pathlib import Path

import vendor_catalog
import vendor_consumers
import vendor_fleet_plan

ROOT = Path(__file__).resolve().parents[1]


# ═══ ⌨️ cli_args ═════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows cli_args PR #28 vendor.lock.json snapshot.

CLI_ARGS = "myon-bioinformatics/cli_args"


def load(path):
    if path.endswith(".toon"):  # 📜 the catalog original
        return vendor_catalog.load(ROOT / path)
    return json.loads((ROOT / path).read_text())


def load_registry():
    return vendor_consumers.load_registry(ROOT / vendor_consumers.REGISTRY_PATH)


def test_py_launch_is_registered_for_cli_args_not_auto_proposed():
    result = vendor_fleet_plan.plan(
        load("vendor-catalog.toon"),
        load_registry(),
        active_consumers=[CLI_ARGS],
    )
    py_launch = [x for x in result["rows"] if x["source"] == "tools/py_launch.cjs"]
    assert len(py_launch) == 1
    assert py_launch[0]["action"] == "registered"
    assert py_launch[0]["destination"] == "vendor/py_launch.cjs"
    fleet = [x for x in result["rows"] if x["source"] == "tools/fleet_check.py"]
    assert [(x["action"], x["destination"]) for x in fleet] == [("registered", "vendor/fleet_check.py")]
    xprobe = [x for x in result["rows"] if x["source"] == "xprobe.py"]
    assert [(x["action"], x["destination"]) for x in xprobe] == [("registered", "vendor/xprobe.py")]


# ═══ 🪡 Ironmate ══════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows Ironmate's locked flow snapshot: the flow code and its sample now come from ascii_artist.

IRONMATE = 'myon-bioinformatics/Ironmate'


def test_current_ironmate_has_only_cccc_nano_apt_owner_and_license():
    registry = load_registry()
    row = vendor_consumers.get_consumer(registry, IRONMATE)
    entries = {item["destination"]: (item["repository"], item["source"])
               for item in row["entries"]}
    assert entries["vendor/nano_apt.py"] == ("myon-bioinformatics/CaChereCyCle", "ci/nano_apt.py")
    assert entries["vendor/CaChereCyCle-LICENSE"] == ("myon-bioinformatics/CaChereCyCle", "LICENSE")
    assert ("myon-bioinformatics/myon-bioinformatics", "tools/nano_apt.py") not in entries.values()
    observed = load("child-heads.json")["heads"][IRONMATE]
    assert observed["repository_id"] == 1181998414
    assert len(observed["sha"]) == 40 and set(observed["sha"]) <= set("0123456789abcdef")
    assert observed["sha"] != "ec04f97ef96eb091130e1d2bb456926c3d3ce075"


def test_archived_ironmate_vendor_sources_are_not_in_live_registry():
    row = vendor_consumers.get_consumer(load_registry(), IRONMATE)
    retired = ["myon-bioinformatics/LINENotifyAPI_Template","myon-bioinformatics/niconicoSearchAPI_Template","myon-bioinformatics/scapy_GUI_for_Beginners","myon-bioinformatics/python3nmap_GUI_for_Beginners","myon-bioinformatics/GitHub_api_Template","myon-bioinformatics/Qiita_API_Template","myon-bioinformatics/cumlative_usage","myon-bioinformatics/image_ext_converter_gui","myon-bioinformatics/video2audio_gui","myon-bioinformatics/audio_any2any_gui","myon-bioinformatics/video_to_image_gui"]
    retired += ["myon-bioinformatics/convert_img_fmt_to_webp-CUI-","myon-bioinformatics/convert_img_fmt_to_webp-GUI-","myon-bioinformatics/HelpYouBuildServer","myon-bioinformatics/oci-cost-analysis"]
    assert not any(entry['repository'] in retired for entry in row['entries'])


def test_retired_sources_are_not_proposed_for_reenrollment():
    result = vendor_fleet_plan.plan(load('vendor-catalog.toon'), load_registry(),
                                   active_consumers=[IRONMATE])
    assert not [x for x in result['rows'] if x['tool_repository'] ==
                'myon-bioinformatics/myon-bioinformatics' and x['source'] == 'git_inspector.py']
    rows = [x for x in result['rows'] if x['tool_repository'] ==
            'myon-bioinformatics/myon-bioinformatics' and x['source'] == 'tools/vendor_sync.py']
    assert len(rows) == 1 and rows[0]['action'] == 'skipped'
    retired = ["myon-bioinformatics/convert_img_fmt_to_webp-CUI-","myon-bioinformatics/convert_img_fmt_to_webp-GUI-","myon-bioinformatics/HelpYouBuildServer","myon-bioinformatics/oci-cost-analysis"]
    for repository in retired:
        rows = [row for row in result['rows'] if row['tool_repository'] == repository]
        assert rows and all(row['action'] == 'skipped' for row in rows)
    # Check policy and identities instead of totals that change with unrelated catalog additions.
    py_launch = [x for x in result['rows'] if x['source'] == 'tools/py_launch.cjs']
    assert len(py_launch) == 1
    assert py_launch[0]['action'] == 'registered'
    assert py_launch[0]['destination'] == 'vendor/py_launch.cjs'


# ═══ 📝 markdown ══════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows markdown PR #125 vendor.lock.json snapshot.

MARKDOWN = "myon-bioinformatics/markdown"


def test_markdown_topology_needs_no_auto_registration():
    result = vendor_fleet_plan.plan(
        load("vendor-catalog.toon"),
        load_registry(),
        active_consumers=[MARKDOWN],
    )
    assert not [x for x in result["rows"] if x["action"] == "needs_registration"]


# ═══ 🧪 MAKIMONO ══════════════════════════════════════════════════════════════════════════════════
# Parent topology includes the reviewed MAKIMONO lock plus web_ui enrollment.

MAKIMONO = "myon-bioinformatics/MAKIMONO"


def test_makimono_web_ui_is_the_only_needed_registration():
    result = vendor_fleet_plan.plan(
        load("vendor-catalog.toon"),
        load_registry(),
        active_consumers=[MAKIMONO],
    )
    web_ui = [x for x in result["rows"] if x["source"] == "web_ui.py"]
    assert len(web_ui) == 1
    assert web_ui[0]["action"] == "needs_registration"
    # The old catalog recommendation is not the desired canonical-module contract.
    assert web_ui[0]["destination"] is None
    assert [x for x in result["rows"] if x["action"] == "needs_registration"] == web_ui


# ═══ 🔬 xprobe ════════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows xprobe PR #33 vendor.lock.json snapshot.

XPROBE = "myon-bioinformatics/xprobe"


def test_xprobe_topology_needs_no_auto_registration():
    result = vendor_fleet_plan.plan(load("vendor-catalog.toon"), load_registry(), active_consumers=[XPROBE])
    assert not [x for x in result["rows"] if x["action"] == "needs_registration"]


# ═══ 🦋 flutter_navigation_basic ══════════════════════════════════════════════════════════════════════════
# Regression for the parent-approved Flutter vendor and workflow baseline.
#
# Lock snapshot comes from Flutter #207 bounded-candidate repair, adopting browser-test-kit #85
# main merge 8d8512fe. This historical lock still checks catalog behavior.
# The approved Non-Dart workflow at Flutter #210 adds the existing Ironmate handoff
# portable case; its immutable head also records the fetch-guard vendor rollout.

GH_OPS_CATALOG_COMMIT = "09831b992dc91d83b15c44861a788e03b1e654c4"


def test_heartbeat_sources_have_only_reviewed_consumer_enrollments():
    registry, catalog = load_registry(), load("vendor-catalog.toon")
    parent = "myon-bioinformatics/myon-bioinformatics"
    keys = {("QueRyu", "queryu.py"), ("OnTautoLogy", "ontautology.py"),
            ("PythDRagoras", "pythlib/conditions.py")}
    rows = vendor_fleet_plan.plan(catalog, registry)["rows"]
    selected = [row for row in rows if (row["tool_repository"].split("/")[-1], row["source"]) in keys]
    parent_rows = [row for row in selected if row["consumer"] == parent]
    assert len(parent_rows) == len(keys)
    assert all(row["action"] == "registered" for row in parent_rows)
    nagoya = "myon-bioinformatics/NagoyAction"
    ssis = "myon-bioinformatics/SciSeqInfSuites"
    # 2026-12-08: the portfolio (#393 line) and OnTautoLogy (9289f96) adopted conditions.py in their own locks.
    # 2026-12-09: ONTO's lock (vendor/pythdragoras_conditions.py) joined the registry with its five unaudited siblings.
    # 2026-12-12: SakAnalytics' existing vendor/conditions.py adoption (3f93cc6c) is now registered.
    # 2026-12-27: TopOntoLogy #125/#126 moved the canonical conditions.py into its own package lock.
    conditions = {ssis, "myon-bioinformatics/myon-bioinformatics.github.io", "myon-bioinformatics/OnTautoLogy",
                  "myon-bioinformatics/ONTO", "myon-bioinformatics/SakAnalytics", "myon-bioinformatics/TopOntoLogy"}
    # 2026-12-09: the portfolio's composer orders a song's parts with queryu.arrange_text (its lock, 6d6e586).
    # 2026-12-25: TalkCompress reads its shorthand concept corpus through ontautology.py (TalkCompress #356, 9ae7dbb).
    explicit = [row for row in selected if (row["consumer"], row["tool_repository"]) in {
        (nagoya, "myon-bioinformatics/QueRyu"), ("myon-bioinformatics/myon-bioinformatics.github.io", "myon-bioinformatics/QueRyu"),
        ("myon-bioinformatics/TalkCompress", "myon-bioinformatics/OnTautoLogy"),
        *((consumer, "myon-bioinformatics/PythDRagoras") for consumer in conditions)}]
    assert len(explicit) == 9 and all(row["action"] == "registered" for row in explicit)
    assert all(row["action"] == "skipped"
               for row in selected if row["consumer"] != parent and row not in explicit)
    queryu = next(tool for tool in catalog["tools"]
                  if tool["repository"] == "myon-bioinformatics/QueRyu" and tool["source"] == "queryu.py")
    assert queryu["default_enrollment"]["enrollment"] == "skipped"
    assert queryu["consumers"][nagoya] == {"enrollment": "enrolled", "reason": "reviewed_consumer_use"}
    assert vendor_consumers.compare(registry, load("vendor.lock.json"), parent)["matches"]

def test_ironmate_unconsumed_environment_inventory_is_not_enrolled():
    row = vendor_consumers.get_consumer(load_registry(), IRONMATE)
    assert not any(entry["repository"] == "myon-bioinformatics/yourself" for entry in row["entries"])
    result = vendor_fleet_plan.plan(load("vendor-catalog.toon"), load_registry(),
                                   active_consumers=[IRONMATE])
    rows = [entry for entry in result["rows"] if entry["tool_repository"] == "myon-bioinformatics/yourself"]
    assert len(rows) == 1 and rows[0]["action"] == "skipped"


def test_ironmate_unused_parent_cli_copies_are_not_enrolled():
    retired = {"tools/ci_status.py", "tools/vendor_stage.py"}
    registry = load_registry()
    row = vendor_consumers.get_consumer(registry, IRONMATE)
    assert not any(entry["repository"] == "myon-bioinformatics/myon-bioinformatics"
                   and entry["source"] in retired for entry in row["entries"])
    result = vendor_fleet_plan.plan(load("vendor-catalog.toon"), registry,
                                   active_consumers=[IRONMATE])
    rows = [entry for entry in result["rows"]
            if entry["tool_repository"] == "myon-bioinformatics/myon-bioinformatics"
            and entry["source"] in retired]
    assert {entry["source"] for entry in rows} == retired
    assert all(entry["action"] == "skipped" for entry in rows)


def test_ironmate_retired_nvd_and_git_ops_do_not_reenroll():
    registry = load_registry()
    row = vendor_consumers.get_consumer(registry, IRONMATE)
    retired = {"vendor/nvd_nist_known_vulns.py", "vendor/nvd_nist_known_vulns-LICENSE", "vendor/gh_ops.py"}
    assert retired.isdisjoint(entry["destination"] for entry in row["entries"])
    assert sum(entry["destination"] == "vendor/myon-bioinformatics-LICENSE"
               for entry in row["entries"]) == 1
    result = vendor_fleet_plan.plan(load("vendor-catalog.toon"), registry, active_consumers=[IRONMATE])
    skipped = [item for item in result["rows"] if (item["tool_repository"], item["source"]) in {
        ("myon-bioinformatics/myon-bioinformatics", "tools/gh_ops.py"),
        ("myon-bioinformatics/nvd_nist_known_vulns", "nvd_nist_known_vulns.py")}]
    assert len(skipped) == 2 and all(item["action"] == "skipped" for item in skipped)


def test_retired_empty_pkgmin_sources_are_not_distributed():
    retired = {f"tools/stdlib_min/{name}_min.py" for name in ("requests", "tqdm", "biopython")}
    registry, catalog = load_registry(), load("vendor-catalog.toon")
    assert not any(entry["source"] in retired for row in registry["consumers"] for entry in row["entries"])
    assert not any(tool["source"] in retired for tool in catalog["tools"])
    assert not any((ROOT / path).exists() for path in retired)


def test_retired_gh_identity_is_not_reenrolled():
    registry, catalog = load_registry(), load("vendor-catalog.toon")
    consumers = ["myon-bioinformatics/yourself", "myon-bioinformatics/nvd_nist_known_vulns"]
    result = vendor_fleet_plan.plan(catalog, registry, active_consumers=consumers)
    for consumer in consumers:
        entries = vendor_consumers.get_consumer(registry, consumer)["entries"]
        assert not any(entry["repository"] == "myon-bioinformatics/gh_identity" for entry in entries)
        rows = [row for row in result["rows"]
                if row["consumer"] == consumer and row["tool_repository"] == "myon-bioinformatics/gh_identity"]
        assert len(rows) == 1 and rows[0]["action"] == "skipped"
        assert rows[0]["destination"] is None


def test_json_structure_reader_matches_both_adopted_packages():
    targets = {
        "myon-bioinformatics/PySaiyanWeBoo": "vendor/ironlib/json_structure.py",
        "myon-bioinformatics/DRAgoWing": "vendor/ironmate/ironlib/json_structure.py",
    }
    plan = vendor_fleet_plan.plan(load("vendor-catalog.toon"), load_registry(),
                                  active_consumers=list(targets))
    rows = [row for row in plan["rows"] if row["tool_repository"] == IRONMATE
            and row["source"] == "ironlib/json_structure.py"]
    assert {row["consumer"]: row["destination"] for row in rows} == targets
    assert all((row["action"], row["enrollment"]) == ("registered", "enrolled") for row in rows)


def test_ironmate_screenshot_receipt_uses_canonical_btk_registration():
    registry, catalog = load_registry(), load("vendor-catalog.toon")
    entries = vendor_consumers.get_consumer(registry, IRONMATE)["entries"]
    assert not any(row["source"] == "tools/browser_evidence.py" for row in entries)
    btk = [row for row in entries if row["repository"] == "myon-bioinformatics/BrowserTestKit"]
    assert {(row["source"], row["destination"]) for row in btk} == {
        ("btk.py", "vendor/btk.py"), ("LICENSE", "vendor/BrowserTestKit-LICENSE")}
    rows = vendor_fleet_plan.plan(catalog, registry, active_consumers=[IRONMATE])["rows"]
    assert next(row for row in rows if row["source"] == "tools/browser_evidence.py")["action"] == "skipped"
    assert next(row for row in rows if row["tool_repository"] == "myon-bioinformatics/BrowserTestKit"
                and row["source"] == "btk.py")["action"] == "registered"


def test_adopted_portfolio_office_placements_are_registered():
    entries = vendor_consumers.get_consumer(
        load_registry(), "myon-bioinformatics/myon-bioinformatics.github.io"
    )["entries"]
    # 2026-12-09: the portfolio's document tool also writes decks through the page writer (its lock: pptx_mapping, slide_shell).
    sources = {"ironlib/page_ooxml.py", "ironlib/xlsx_ooxml.py", "ironlib/xlsx_spec.py",
               "ironlib/pptx_mapping.py", "ironlib/slide_shell.json"}
    actual = {(entry["repository"], entry["source"], entry["destination"])
              for entry in entries if entry["destination"] in {"vendor/" + path for path in sources}}
    assert actual == {("myon-bioinformatics/Ironmate", path, "vendor/" + path)
                      for path in sources}


def test_dragowing_rss_provider_placements_are_registered():
    # DRAgoWing #183, merged at e6cba579735670f93c8cd76e4f3c448c7e8961b8.
    consumer = "myon-bioinformatics/DRAgoWing"
    source = "myon-bioinformatics/yourself"
    registry = load_registry()
    entries = vendor_consumers.get_consumer(registry, consumer)["entries"]
    assert {(row["source"], row["destination"])
            for row in entries if row["repository"] == source} == {
        ("yourself.py", "vendor/yourself/yourself.py"),
        ("LICENSE", "vendor/yourself/LICENSE"),
    }
    result = vendor_fleet_plan.plan(load("vendor-catalog.toon"), registry,
                                   active_consumers=[consumer])
    rows = [row for row in result["rows"]
            if row["tool_repository"] == source and row["source"] == "yourself.py"]
    assert [(row["action"], row["destination"]) for row in rows] == [
        ("registered", "vendor/yourself/yourself.py")]


def test_ascii_artist_render_table_placements_are_registered():
    # MAKIMONO #430 (0688252) and PySaiyanWeBoo #693 (baeeb48) take ascii_artist at d5d716c.
    targets = {"myon-bioinformatics/MAKIMONO": "vendor/ascii_artist.py",
               "myon-bioinformatics/PySaiyanWeBoo": "pswlib/ascii_artist.py"}
    plan = vendor_fleet_plan.plan(load("vendor-catalog.toon"), load_registry(),
                                  active_consumers=list(targets))
    rows = [row for row in plan["rows"] if row["tool_repository"] == "myon-bioinformatics/ascii_artist"
            and row["source"] == "ascii_artist.py"]
    assert {row["consumer"]: row["destination"] for row in rows} == targets
    assert all(row["action"] == "registered" for row in rows)
