"""Read-only placement inventory checks without fetching or importing child source."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Fixed pre-migration JSON at commit 6d00941abe9ece658661d41137021f060ae70c04.
# Canonical JSON bytes preserve all values, absent vs. present keys, number/string
# types and the historical observation order, without retaining another document.
OBSERVATION_DIGEST = "f7364c94c22aee1852d07d459f328eda63d13cba8aae00e43c8557a90bf7eb43"


sys.path.insert(0, str(ROOT / "scripts"))
import check_module_placement as placement


def test_inventory_is_valid_and_has_no_size_based_policy():
    data = placement.read_inventory(ROOT / "docs/module-placement-inventory.toon")
    assert data["schema"] == placement.SCHEMA
    repos = {item["name"]: item for item in data["repositories"]}
    assert {"QueRyu", "BlueProbe", "NagoyAction", "DRAgoWing",
            "FluidFullSpeedSimulation", "CaChereCyCle", "SciSeqInfSuites"} <= set(repos)
    assert repos["CaChereCyCle"]["layout"] == "core-plus-specialists"
    assert repos["CaChereCyCle"]["entries"] == ["cccc.py"]
    assert "ci" in repos["CaChereCyCle"]["specialists"]
    assert repos["SciSeqInfSuites"]["layout"] == "core-plus-specialists"
    assert repos["SciSeqInfSuites"]["entries"] == ["ssis.py"]
    assert "ssislib.sequence_service" in repos["SciSeqInfSuites"]["avoid_eager"]
    assert repos["QueRyu"]["entries"] == ["queryu.py"]
    assert "queryulib.emoji" in repos["QueRyu"]["avoid_eager"]
    assert repos["OneLaunchNumerousModules"]["entries"] == ["olnm.py"]
    assert repos["TalkCompress"]["layout"] == "core-plus-specialists"
    assert repos["TalkCompress"]["entries"] == ["talkcompress.py"]
    assert "RulePeerCodec" in repos["TalkCompress"]["specialists"]
    assert "talklib" in repos["TalkCompress"]["specialists"]
    assert {"talklib.compare_spell_alphabets", "talklib.snapshot_session", "talklib.tokenizer"} <= set(repos["TalkCompress"]["avoid_eager"])
    assert not any(name.startswith("scripts.") for name in repos["TalkCompress"]["avoid_eager"])
    assert repos["Ironmate"]["entries"] == ["ironmate.py"]
    assert repos["Ironmate"]["specialists"] == ["ironlib"]
    assert "fluidlib" in repos["FluidFullSpeedSimulation"]["specialists"]
    assert all(item.get("reason") for item in repos.values())
    assert all("max_lines" not in item and "min_calls" not in item for item in repos.values())


def test_optional_import_boundary_detected_but_lazy_call_allowed(tmp_path):
    (tmp_path / "ownerlib").mkdir()
    source = tmp_path / "owner.py"
    record = dict(name="owner", entries=["owner.py"], specialists=["ownerlib"],
                  avoid_eager=["ownerlib.feature"])
    source.write_text("def run():\n    from ownerlib.feature import perform\n    return perform()\n")
    assert placement.audit(record, tmp_path) == []
    source.write_text("from ownerlib.feature import perform\n")
    assert placement.audit(record, tmp_path) == ["owner.py: eager import of optional ownerlib.feature"]


def test_size_of_coherent_source_has_no_impact(tmp_path):
    source = tmp_path / "big.py"
    source.write_text("def run(): return 1\n" * 20000, encoding="utf-8")
    record = dict(entries=["big.py"], specialists=[], avoid_eager=[])
    assert placement.audit(record, tmp_path) == []


def test_missing_and_escaped_source_fail_closed(tmp_path):
    record = dict(entries=["entry.py"], specialists=["domain"], avoid_eager=[])
    assert placement.audit(record, tmp_path)
    (tmp_path / "entry.py").write_text("pass\n")
    (tmp_path / "domain").mkdir()
    assert placement.audit(record, tmp_path) == []
    record["entries"] = ["../escape.py"]
    assert placement.audit(record, tmp_path)


def test_invalid_inventory_rejected(tmp_path):
    from repo_cli import load_json_structure
    toon = load_json_structure()
    data = toon.parse_toon((ROOT / "docs/module-placement-inventory.toon").read_bytes())
    data["repositories"].append(data["repositories"][0])
    source = tmp_path / "inventory.toon"
    source.write_text(toon.dump_toon(data), encoding="utf-8")
    try:
        placement.read_inventory(source)
    except ValueError as e:
        assert "duplicate" in str(e)
    else:
        raise AssertionError("duplicate repository accepted")


def test_cli_reports_checked_repo_and_missing_repo(tmp_path):
    source = tmp_path / "single.py"
    source.write_text("print('not imported')\n")
    sys.path.insert(0, str(ROOT / "tools"))
    from repo_cli import load_json_structure
    inventory = tmp_path / "inventory.toon"
    inventory.write_text(load_json_structure().dump_toon({
        "schema": placement.SCHEMA,
        "repositories": [dict(name="Synthetic", layout="canonical-single-file",
                              entries=["single.py"], specialists=[], avoid_eager=[],
                              reason="one coherent entry")]
    }))
    cmd = [sys.executable, "-S", str(ROOT / "scripts/check_module_placement.py"),
           "--inventory", str(inventory), "--checkout", f"Synthetic={tmp_path}"]
    proc = subprocess.run(cmd, text=True, capture_output=True, check=False)
    assert proc.returncode == 0 and json.loads(proc.stdout)["checked"]["Synthetic"]["status"] == "pass"
    proc = subprocess.run(cmd[:-1] + [f"Synthetic={tmp_path / 'missing'}"],
                          text=True, capture_output=True, check=False)
    assert proc.returncode == 1 and "missing checkout" in proc.stdout


def _document_providers():
    sys.path.insert(0, str(ROOT / "tools"))
    from repo_cli import load_cli_args
    load = load_cli_args().load_vendored
    markdown = load("myon_bioinformatics_markdown", ROOT / "vendor/markdown.py")
    toon = load("myon_bioinformatics_json_structure", ROOT / "vendor/json_structure.py")
    return markdown, toon


def _use_cases():
    """Read the sole TOON fence through the locked Markdown and Ironmate providers."""
    markdown, toon = _document_providers()
    prose = (ROOT / "docs/cross-repository-use-cases.md").read_text(encoding="utf-8")
    blocks = [block["code"] for block in markdown.extract_code_blocks(prose) if block["language"] == "toon"]
    assert len(blocks) == 1
    return prose, blocks[0], toon


def test_use_cases_are_one_lossless_toon_document():
    """23 entries, the union of 22 keys and the five top-level fields read back unchanged."""
    _prose, block, toon = _use_cases()
    data = toon.parse_toon(block)
    assert list(data) == ["schema", "observed_date", "scope", "entries", "verification_scope"]
    assert data["schema"] == "cross-repository-use-cases/1"
    assert len(data["entries"]) == 23
    assert len({row["repository"] for row in data["entries"]}) == 23
    assert len(set().union(*data["entries"])) == 22
    assert toon.parse_toon(toon.dump_toon(data)) == data
    assert _observation_digest(data) == OBSERVATION_DIGEST
    assert toon.dump_toon(data) == block + "\n"
    assert not (ROOT / "docs/cross-repository-use-cases.json").exists()


def test_quer_yu_use_case_retires_missing_cache_share_entrypoint():
    """The historical inventory keeps evidence, but advertises the current CLI."""
    prose, block, toon = _use_cases()
    data = toon.parse_toon(block)
    items = [row for row in data["entries"]
             if row["repository"] == "myon-bioinformatics/QueRyu"]
    assert len(items) == 1
    item = items[0]
    expected = "python queryu.py share --cache <CACHE> query --group <GROUP>"
    assert item["entrypoint"] == expected
    assert item["entrypoint_checked_at"] == "2026-12-04"
    assert item["entrypoint_source_sha"] == "22fee9ced062c723dc717053f60c6a6c002ff9a2"
    assert data["observed_date"] == "2026-10-21"
    assert item["observed_head"] != item["entrypoint_source_sha"]
    # The navigation prose must not restate or drift from the authoritative command.
    assert prose.count(expected) == 1
    assert "cache_share.py" not in prose

def _observation_digest(data):
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def test_observation_digest_rejects_changed_historical_values():
    _prose, block, toon = _use_cases()
    # These are valid TOON/JSON values, but cannot be substituted for evidence.
    for update in (
        {"entrypoint_source_sha": None},  # absent is not null
        {"focused_tests_passed": "8"},    # integer is not a string
        {"observed_head": "0" * 40},
        {"source_url": "https://example.invalid/README.md"},
    ):
        data = toon.parse_toon(block)
        data["entries"][0].update(update)
        assert _observation_digest(toon.parse_toon(toon.dump_toon(data))) != OBSERVATION_DIGEST


def test_use_case_links_are_readable_and_toon_is_strict():
    prose, block, toon = _use_cases()
    markdown, _ = _document_providers()
    urls = {link["url"] for link in markdown.extract_links(prose)}
    data = toon.parse_toon(block)
    assert {row["source_url"] for row in data["entries"]} <= urls
    assert "#machine-readable-observations" in urls
    # A malformed declared length must not be silently accepted.
    for invalid in (block.replace("entries[23]:", "entries[24]:", 1), "a: 1\na: 2"):
        try:
            toon.parse_toon(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("corrupt TOON was accepted")


def test_tooling_policy_is_one_linked_document():
    markdown, _ = _document_providers()
    target = ROOT / "docs/tooling-policy.md"
    text = target.read_text(encoding="utf-8")
    sections = {
        "git-inspector": "shared-git-observations",
        "preflight": "repository-prerequisites",
        "convention-discovery": "discover-files-and-production-entry-points-by-convention",
        "pytest-brief": "pytest_briefpy",
        "typescript-native-policy": "shared-typescript-compiler-direction",
        "npm-git-source-migration": "npm-git-distribution-for-shared-node-tools",
        "browser-evidence": "browser-evidence-parent-owned-contract-issue-56",
    }
    toc = markdown.table_of_contents(text, min_level=2, max_level=2)
    anchors = {link["url"] for link in markdown.extract_links(toc)}
    assert {"#" + anchor for anchor in sections.values()} <= anchors
    rendered = markdown.markdown_to_html(text, heading_ids=True)
    for anchor in sections.values():
        assert rendered.count(f'id="{anchor}"') == 1
    assert all(not (target.parent / (name + ".md")).exists() for name in sections)
    # All seven section destinations are linked by the existing parent docs.
    referrers = {
        "README.md": ("git-inspector", "preflight", "convention-discovery", "pytest-brief",
                      "typescript-native-policy", "browser-evidence"),
        "docs/gh-ops.md": ("git-inspector",),
        "docs/cross-repository-use-cases.md": ("preflight",),
        "docs/development-roadmap.md": ("browser-evidence",),
        "docs/uv-git-source-migration.md": ("npm-git-source-migration",),
    }
    for source, names in referrers.items():
        urls = {link["url"] for link in markdown.extract_links((ROOT / source).read_text(encoding="utf-8"))}
        prefix = "docs/" if source == "README.md" else ""
        assert {prefix + target.name + "#" + sections[name] for name in names} <= urls
        assert not any(name + ".md" in url for name in sections for url in urls)


def test_github_write_overlap_audit_has_one_canonical_document():
    markdown, _ = _document_providers()
    root = ROOT / "docs"
    assert not (root / "gh-ops-write-overlap.md").exists()
    manuscript = (root / "gh-ops.md").read_text(encoding="utf-8")
    links = {link["url"] for link in markdown.extract_links(manuscript)}
    assert "#github-write-overlap-audit" in links
    assert "tooling-policy.md#shared-git-observations" in links
    html = markdown.markdown_to_html(manuscript, heading_ids=True)
    assert html.count('id="github-write-overlap-audit"') == 1
    assert "gh-ops-write-overlap.md" not in manuscript
