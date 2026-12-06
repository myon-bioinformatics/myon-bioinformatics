"""📒 vendor-consumers.json against each child's reviewed lock: one section per consumer (what is registered, what is deliberately not proposed)."""

import json
from pathlib import Path

import vendor_consumers
import vendor_fleet_plan

ROOT = Path(__file__).resolve().parents[1]


# ═══ ⌨️ cli_args ═════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows cli_args PR #28 vendor.lock.json snapshot.

CLI_ARGS = "myon-bioinformatics/cli_args"


def load(path):
    return json.loads((ROOT / path).read_text())


def test_py_launch_is_registered_for_cli_args_not_auto_proposed():
    result = vendor_fleet_plan.plan(
        load("vendor-catalog.json"),
        load("vendor-consumers.json"),
        active_consumers=[CLI_ARGS],
    )
    py_launch = [x for x in result["rows"] if x["source"] == "py_launch.cjs"]
    assert len(py_launch) == 1
    assert py_launch[0]["action"] == "registered"
    assert py_launch[0]["destination"] == "vendor/py_launch.cjs"
    fleet = [x for x in result["rows"] if x["source"] == "fleet_check.py"]
    assert [(x["action"], x["destination"]) for x in fleet] == [("registered", "vendor/fleet_check.py")]
    xprobe = [x for x in result["rows"] if x["source"] == "xprobe.py"]
    assert [(x["action"], x["destination"]) for x in xprobe] == [("registered", "vendor/xprobe.py")]
    assert result["counts"]["registered"] == 3


# ═══ 🪡 Ironmate ══════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows Ironmate's locked flow snapshot: the flow code and its sample now come from ascii_artist.

IRONMATE = 'myon-bioinformatics/Ironmate'


def test_current_ironmate_has_only_cccc_nano_apt_owner_and_license():
    registry = load("vendor-consumers.json")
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
    row = vendor_consumers.get_consumer(load('vendor-consumers.json'), IRONMATE)
    retired = ["myon-bioinformatics/LINENotifyAPI_Template","myon-bioinformatics/niconicoSearchAPI_Template","myon-bioinformatics/scapy_GUI_for_Beginners","myon-bioinformatics/python3nmap_GUI_for_Beginners","myon-bioinformatics/GitHub_api_Template","myon-bioinformatics/Qiita_API_Template","myon-bioinformatics/cumlative_usage","myon-bioinformatics/image_ext_converter_gui","myon-bioinformatics/video2audio_gui","myon-bioinformatics/audio_any2any_gui","myon-bioinformatics/video_to_image_gui"]
    retired += ["myon-bioinformatics/convert_img_fmt_to_webp-CUI-","myon-bioinformatics/convert_img_fmt_to_webp-GUI-","myon-bioinformatics/HelpYouBuildServer","myon-bioinformatics/oci-cost-analysis"]
    assert not any(entry['repository'] in retired for entry in row['entries'])


def test_retired_sources_are_not_proposed_for_reenrollment():
    result = vendor_fleet_plan.plan(load('vendor-catalog.json'), load('vendor-consumers.json'),
                                   active_consumers=[IRONMATE])
    assert not (ROOT / 'git_inspector.py').exists()
    assert not [x for x in result['rows'] if x['tool_repository'] ==
                'myon-bioinformatics/myon-bioinformatics' and x['source'] == 'git_inspector.py']
    rows = [x for x in result['rows'] if x['tool_repository'] ==
            'myon-bioinformatics/myon-bioinformatics' and x['source'] == 'vendor_sync.py']
    assert len(rows) == 1 and rows[0]['action'] == 'skipped'
    retired = ["myon-bioinformatics/convert_img_fmt_to_webp-CUI-","myon-bioinformatics/convert_img_fmt_to_webp-GUI-","myon-bioinformatics/HelpYouBuildServer","myon-bioinformatics/oci-cost-analysis"]
    for repository in retired:
        rows = [row for row in result['rows'] if row['tool_repository'] == repository]
        assert rows and all(row['action'] == 'skipped' for row in rows)
    # Check policy and identities instead of totals that change with unrelated catalog additions.
    py_launch = [x for x in result['rows'] if x['source'] == 'py_launch.cjs']
    assert len(py_launch) == 1
    assert py_launch[0]['action'] == 'registered'
    assert py_launch[0]['destination'] == 'vendor/py_launch.cjs'


# ═══ 📝 markdown ══════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows markdown PR #125 vendor.lock.json snapshot.

MARKDOWN = "myon-bioinformatics/markdown"


def test_njs_launch_is_registered_for_markdown_not_auto_proposed():
    result = vendor_fleet_plan.plan(
        load("vendor-catalog.json"),
        load("vendor-consumers.json"),
        active_consumers=[MARKDOWN],
    )
    njs_launch = [x for x in result["rows"] if x["source"] == "njs_launch.py"]
    assert len(njs_launch) == 1
    assert njs_launch[0]["action"] == "registered"
    assert njs_launch[0]["destination"] == "vendor/njs_launch.py"
    assert result["counts"]["registered"] == 4
    assert not [x for x in result["rows"] if x["action"] == "needs_registration"]


# ═══ 🧪 mcp-toolcall-lab ══════════════════════════════════════════════════════════════════════════════════
# Parent topology includes the reviewed mcp-toolcall-lab lock plus web_ui enrollment.

MCP_TOOLCALL_LAB = "myon-bioinformatics/mcp-toolcall-lab"


def test_njs_launch_is_registered_for_mcp_toolcall_lab_not_auto_proposed():
    result = vendor_fleet_plan.plan(
        load("vendor-catalog.json"),
        load("vendor-consumers.json"),
        active_consumers=[MCP_TOOLCALL_LAB],
    )
    njs_launch = [x for x in result["rows"] if x["source"] == "njs_launch.py"]
    assert len(njs_launch) == 1
    assert njs_launch[0]["action"] == "registered"
    assert njs_launch[0]["destination"] == "vendor/njs_launch.py"
    web_ui = [x for x in result["rows"] if x["source"] == "web_ui.py"]
    assert len(web_ui) == 1
    assert web_ui[0]["action"] == "needs_registration"
    # The old catalog recommendation is not the desired canonical-module contract.
    assert web_ui[0]["destination"] is None
    assert result["counts"]["registered"] == 7
    assert [x for x in result["rows"] if x["action"] == "needs_registration"] == web_ui


# ═══ 🔬 xprobe ════════════════════════════════════════════════════════════════════════════════════════════
# Parent topology follows xprobe PR #33 vendor.lock.json snapshot.

XPROBE = "myon-bioinformatics/xprobe"


def test_njs_launch_is_registered_for_xprobe_not_auto_proposed():
    # The current contract: node_launch.py left the catalog once xprobe adopted njs_launch.py (#56).
    result = vendor_fleet_plan.plan(load("vendor-catalog.json"), load("vendor-consumers.json"), active_consumers=[XPROBE])
    njs_launch = [x for x in result["rows"] if x["source"] == "njs_launch.py"]
    assert len(njs_launch) == 1
    assert njs_launch[0]["action"] == "registered"
    assert njs_launch[0]["destination"] == "vendor/njs_launch.py"
    assert not [x for x in result["rows"] if x["source"] == "node_launch.py"]


# ═══ 🦋 flutter_navigation_basic ══════════════════════════════════════════════════════════════════════════
# Regression for the parent-approved Flutter vendor and workflow baseline.
#
# Lock snapshot comes from Flutter #207 bounded-candidate repair, adopting browser-test-kit #85
# main merge 8d8512fe. This historical lock still checks catalog behavior.
# The approved Non-Dart workflow at Flutter #210 adds the existing Ironmate handoff
# portable case; its immutable head also records the fetch-guard vendor rollout.

GH_OPS_CATALOG_COMMIT = "09831b992dc91d83b15c44861a788e03b1e654c4"


def test_heartbeat_sources_have_only_reviewed_consumer_enrollments():
    registry, catalog = load("vendor-consumers.json"), load("vendor-catalog.json")
    parent = "myon-bioinformatics/myon-bioinformatics"
    keys = {("QueRyu", "queryu.py"), ("OnTautoLogy", "ontautology.py"),
            ("PythDRagoras", "pythlib/conditions.py")}
    rows = vendor_fleet_plan.plan(catalog, registry)["rows"]
    selected = [row for row in rows if (row["tool_repository"].split("/")[-1], row["source"]) in keys]
    parent_rows = [row for row in selected if row["consumer"] == parent]
    assert len(parent_rows) == len(keys)
    assert all(row["action"] == "registered" for row in parent_rows)
    nagoya = "myon-bioinformatics/NagoyAction"
    explicit = [row for row in selected if row["consumer"] == nagoya
                and row["tool_repository"] == "myon-bioinformatics/QueRyu"]
    assert len(explicit) == 1 and explicit[0]["action"] == "registered"
    assert all(row["action"] in ("skipped", "legacy_consumer_review")
               for row in selected if row["consumer"] != parent and row not in explicit)
    queryu = next(tool for tool in catalog["tools"]
                  if tool["repository"] == "myon-bioinformatics/QueRyu" and tool["source"] == "queryu.py")
    assert queryu["default_enrollment"]["enrollment"] == "skipped"
    assert queryu["consumers"][nagoya] == {"enrollment": "enrolled", "reason": "reviewed_consumer_use"}
    assert vendor_consumers.compare(registry, load("vendor.lock.json"), parent)["matches"]

def test_ironmate_unconsumed_environment_inventory_is_not_enrolled():
    row = vendor_consumers.get_consumer(load("vendor-consumers.json"), IRONMATE)
    assert not any(entry["repository"] == "myon-bioinformatics/yourself" for entry in row["entries"])
    result = vendor_fleet_plan.plan(load("vendor-catalog.json"), load("vendor-consumers.json"),
                                   active_consumers=[IRONMATE])
    rows = [entry for entry in result["rows"] if entry["tool_repository"] == "myon-bioinformatics/yourself"]
    assert len(rows) == 1 and rows[0]["action"] == "skipped"


def test_ironmate_unused_parent_cli_copies_are_not_enrolled():
    retired = {"ci_status.py", "vendor_stage.py"}
    registry = load("vendor-consumers.json")
    row = vendor_consumers.get_consumer(registry, IRONMATE)
    assert not any(entry["repository"] == "myon-bioinformatics/myon-bioinformatics"
                   and entry["source"] in retired for entry in row["entries"])
    result = vendor_fleet_plan.plan(load("vendor-catalog.json"), registry,
                                   active_consumers=[IRONMATE])
    rows = [entry for entry in result["rows"]
            if entry["tool_repository"] == "myon-bioinformatics/myon-bioinformatics"
            and entry["source"] in retired]
    assert {entry["source"] for entry in rows} == retired
    assert all(entry["action"] == "skipped" for entry in rows)


def test_ironmate_retired_nvd_and_git_ops_do_not_reenroll():
    registry = load("vendor-consumers.json")
    row = vendor_consumers.get_consumer(registry, IRONMATE)
    retired = {"vendor/nvd_nist_known_vulns.py", "vendor/nvd_nist_known_vulns-LICENSE", "vendor/gh_ops.py"}
    assert retired.isdisjoint(entry["destination"] for entry in row["entries"])
    assert sum(entry["destination"] == "vendor/myon-bioinformatics-LICENSE"
               for entry in row["entries"]) == 1
    result = vendor_fleet_plan.plan(load("vendor-catalog.json"), registry, active_consumers=[IRONMATE])
    skipped = [item for item in result["rows"] if (item["tool_repository"], item["source"]) in {
        ("myon-bioinformatics/myon-bioinformatics", "gh_ops.py"),
        ("myon-bioinformatics/nvd_nist_known_vulns", "nvd_nist_known_vulns.py")}]
    assert len(skipped) == 2 and all(item["action"] == "skipped" for item in skipped)
