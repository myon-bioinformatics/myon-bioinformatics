"""Catalog pin of the launcher tools/py_launch.cjs (the commit that moved it into tools/)."""
import hashlib, json
from pathlib import Path

import pytest

import vendor_sync

ROOT = Path(__file__).resolve().parents[1]
# One row per launcher (py_launch.cjs; Python starts Node through cli_args). The catalog pin stays the accepted main merge until a reviewed promotion.
LAUNCHERS = pytest.mark.parametrize("pin", [
    {"source": "tools/py_launch.cjs", "commit": "779f46fad20c34d65563d68587644f23fa00b2da",
     "fixture": "py-launch-catalog-pin.lock.json",
     "pin_blob": "28cb9335886aba665592ad249d720956e4072a28", "pin_sha256": "871fddf6af631d307d07f195ec49618c4db5cd78d54b60ccfbe563ad96283021"},
], ids=["py_launch"])


def _catalog_tool(pin):
    import vendor_catalog
    catalog = vendor_catalog.load(ROOT / "vendor-catalog.toon")
    return next(tool for tool in catalog["tools"] if tool["source"] == pin["source"])


@LAUNCHERS
def test_catalog_entry_metadata(pin):
    tool = _catalog_tool(pin)
    assert tool["repository"] == "myon-bioinformatics/myon-bioinformatics"
    assert tool["commit"] == pin["commit"]
    assert tool["source"] == pin["source"]


@LAUNCHERS
def test_catalog_pin_digests_match_fixture_record(pin):
    lock = json.loads((ROOT / "tests" / "fixtures" / pin["fixture"]).read_text(encoding="utf-8"))
    entry = next(item for item in lock["files"] if item.get("source") == pin["source"])
    assert entry["commit"] == pin["commit"]
    assert entry["blob_sha"] == pin["pin_blob"]
    assert entry["sha256"] == pin["pin_sha256"]


@pytest.mark.network
@LAUNCHERS
def test_catalog_entry_uses_accepting_merge_commit(pin):
    tool = _catalog_tool(pin)
    vendor_sync.public_commit_exists(tool["repository"], tool["commit"], entry_label=pin["source"])


@pytest.mark.network
@LAUNCHERS
def test_catalog_pin_contains_matching_bytes(pin):
    tool = _catalog_tool(pin)
    at_pin = vendor_sync.public_raw_bytes(tool["repository"], tool["commit"], tool["source"])
    assert at_pin is not None
    inspected = vendor_sync.inspect_source(tool["repository"], tool["commit"], tool["source"])
    assert hashlib.sha256(at_pin).hexdigest() == inspected["sha256"] == pin["pin_sha256"]
    assert vendor_sync.git_blob(at_pin) == inspected["blob_sha"] == pin["pin_blob"]
