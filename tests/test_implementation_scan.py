"""Regression for the fail-closed offline ownership gate."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import implementation_scan as scanner


def setup_repo(tmp_path):
    root = tmp_path / "repo"
    (root / "vendor").mkdir(parents=True)
    (root / "src").mkdir()
    payload = b"def canonical():\n    return 1\n"
    (root / "vendor/source.py").write_bytes(payload)
    (root / "vendor.lock.json").write_text(json.dumps({"schema": "vendor-lock/1", "files": [
        {"repository": "owner/shared", "source": "source.py", "destination": "vendor/source.py",
         "commit": "a" * 40, "sha256": hashlib.sha256(payload).hexdigest()}
    ]}))
    policy = {"consumer": "user/repo", "owners": [{
        "owner": "owner/shared", "source": "source.py", "vendor": "vendor/source.py",
        "canonical_symbols": ["canonical"], "retired_paths": ["**/old.py"],
        "retired_symbols": [{"glob": "src/*.py", "kind": "function", "name": "canonical"}]
    }]}
    contract = tmp_path / "rules.json"
    contract.write_text(json.dumps({"schema": scanner.SCHEMA, "policies": [policy]}))
    return root, contract, policy


def test_parent_contract_is_valid_and_passes():
    policies = scanner.read_contract(ROOT / "docs/implementation-ownership.json")["policies"]
    current = next(p for p in policies if p["consumer"] == "myon-bioinformatics/myon-bioinformatics")
    assert scanner.scan(ROOT, current) == []
    assert len(policies) >= 5


def test_locked_vendor_and_cli(tmp_path, capsys):
    root, contract, policy = setup_repo(tmp_path)
    assert scanner.scan(root, policy) == []
    assert scanner.main(["--contract", str(contract), "--checkout", f"user/repo={root}"]) == 0
    assert '"status": "pass"' in capsys.readouterr().out


def test_retired_path_and_duplicated_implementation_fail(tmp_path, capsys):
    root, contract, policy = setup_repo(tmp_path)
    (root / "src/old.py").write_text("pass\n")
    (root / "src/rogue.py").write_text("def canonical():\n    return 5\n")
    kinds = {finding["kind"] for finding in scanner.scan(root, policy)}
    assert kinds == {"retired-path", "independent-implementation"}
    assert scanner.main(["--contract", str(contract), "--checkout", f"user/repo={root}"]) == 1
    assert '"status": "fail"' in capsys.readouterr().out


def test_mutated_or_unpinned_vendor_fails(tmp_path):
    root, _, policy = setup_repo(tmp_path)
    (root / "vendor/source.py").write_text("def canonical(): return 2\n")
    assert "modified-vendor-bytes" in {f["kind"] for f in scanner.scan(root, policy)}
    lock = json.loads((root / "vendor.lock.json").read_text())
    lock["files"][0]["source"] = "wrong.py"
    (root / "vendor.lock.json").write_text(json.dumps(lock))
    assert "wrong-vendor-owner-or-pin" in {f["kind"] for f in scanner.scan(root, policy)}


def test_invalid_contract_and_missing_checkout_fail_closed(tmp_path, capsys):
    root, contract, policy = setup_repo(tmp_path)
    policy["owners"][0]["retired_paths"] = ["../bad.py"]
    contract.write_text(json.dumps({"schema": scanner.SCHEMA, "policies": [policy]}))
    assert scanner.main(["--contract", str(contract), "--checkout", f"user/repo={root}"]) == 2
    assert "unsafe relative" in capsys.readouterr().err
    assert scanner.main(["--contract", str(ROOT / "docs/implementation-ownership.json")]) == 2


def test_discovery_is_nonblocking(tmp_path, capsys):
    root, contract, _ = setup_repo(tmp_path)
    code = ("    first = [i for i in range(20)]\n"
            "    second = [i * i for i in first if i > 4]\n"
            "    return sum(second) + len(first)\n")
    (root / "src/a.py").write_text("def alpha():\n" + code)
    (root / "src/b.py").write_text("def beta():\n" + code)
    assert scanner.main(["--contract", str(contract), "--checkout", f"user/repo={root}", "--discover"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert any({row["symbol"] for row in entry["locations"]} == {"alpha", "beta"}
               and entry["nonblocking"] for entry in data["candidate_clones"])


def test_does_not_execute_target_sources(tmp_path):
    root, _, policy = setup_repo(tmp_path)
    (root / "src/other.py").write_text("raise RuntimeError('should never execute')\n")
    assert scanner.scan(root, policy) == []


def test_canonical_scanner_is_in_existing_ci_job():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "python -S scripts/implementation_scan.py --checkout myon-bioinformatics/myon-bioinformatics=." in workflow
    assert workflow.count('"docs/implementation-ownership.json"') == 2


def test_current_checkout_mode_distinguishes_unenrolled_from_pass(tmp_path, capsys):
    root, contract, _ = setup_repo(tmp_path)
    args = ["--contract", str(contract)]
    assert scanner.main(args + ["--current-checkout", f"user/other={root}"]) == 0
    assert json.loads(capsys.readouterr().out)["checked"]["user/other"]["status"] == "not-enrolled"
    assert scanner.main(args + ["--checkout", f"user/other={root}"]) == 2
    capsys.readouterr()
    (root / "src/old.py").write_text("pass\n")
    assert scanner.main(args + ["--current-checkout", f"user/repo={root}"]) == 1
    assert json.loads(capsys.readouterr().out)["checked"]["user/repo"]["status"] == "fail"


def test_ownership_gate_runs_for_code_only_changes_in_existing_actionlint_job():
    import yaml
    workflow = yaml.safe_load((ROOT / ".github/workflows/reusable-actionlint.yml").read_text())
    steps = workflow["jobs"]["actionlint"]["steps"]
    checkout = next(s for s in steps if s.get("name") == "Checkout workflow adapter at the calling workflow revision")
    assert "/scripts/implementation_scan.py" in checkout["with"]["sparse-checkout"]
    assert "/docs/implementation-ownership.json" in checkout["with"]["sparse-checkout"]
    gate = next(s for s in steps if s.get("name") == "Enforce registered implementation ownership")
    assert '--current-checkout "$GITHUB_REPOSITORY=."' in gate["run"]
    assert "if" not in gate and "continue-on-error" not in gate
    assert steps.index(checkout) < steps.index(gate) < next(i for i, s in enumerate(steps) if s.get("id") == "files")


def test_dependency_checkout_is_not_scanned_as_consumer(tmp_path):
    root, _, policy = setup_repo(tmp_path)
    dependency = root / ".rfp-deps/parent/src"
    dependency.mkdir(parents=True)
    (dependency / "other.py").write_text("def canonical(): return 42\n")
    assert not any(name.startswith(".rfp-deps/") for name, _ in scanner.python_files(root))
    assert scanner.scan(root, policy) == []

def test_queryu_retired_archive_implementations_use_locked_cccc(tmp_path):
    policies = scanner.read_contract(ROOT / "docs/implementation-ownership.json")["policies"]
    queryu = next(p for p in policies if p["consumer"] == "myon-bioinformatics/QueRyu")
    owner = next(o for o in queryu["owners"] if o["owner"] == "myon-bioinformatics/CaChereCyCle")
    assert owner["source"] == "cacherecycle.py"
    assert owner["vendor"] == "vendor/cacherecycle.py"
    root = tmp_path / "queryu"
    (root / "vendor").mkdir(parents=True)
    payload = "".join(f"def {name}(): pass\n" for name in owner["canonical_symbols"]).encode()
    (root / owner["vendor"]).write_bytes(payload)
    (root / "vendor.lock.json").write_text(json.dumps({"schema": "vendor-lock/1", "files": [{
        "repository": owner["owner"], "source": owner["source"], "destination": owner["vendor"],
        "commit": "a" * 40, "sha256": hashlib.sha256(payload).hexdigest(),
    }]}))
    # The acquisition API and bundle-specific member adapter remain local.
    source = root / "queryu.py"
    kept = "def _share_query(): pass\ndef _bundle_members(archive): pass\nclass Cache:\n    def get(self): pass\n"
    source.write_text(kept)
    assert scanner.scan(root, queryu) == []
    for entry in owner["retired_symbols"]:
        declaration = (f"class {entry['name']}: pass\n" if entry["kind"] == "class"
                       else f"def {entry['name']}(): pass\n")
        source.write_text(kept + declaration)
        findings = scanner.scan(root, queryu)
        assert [(f["kind"], f["symbol"]) for f in findings] == [
            ("independent-implementation", entry["name"])]
    source.write_text(kept)
    (root / owner["vendor"]).write_bytes(payload + b"# tampered\n")
    assert "modified-vendor-bytes" in {f["kind"] for f in scanner.scan(root, queryu)}


def test_self_owned_canonical_function_is_not_falsely_flagged(tmp_path):
    root = tmp_path / "owner"
    (root / "pythlib").mkdir(parents=True)
    (root / "pythlib/bit_representation.py").write_text("def row_offsets(w, h): return ([], 0)\n")
    policy = {"consumer": "user/repo", "owners": [{
        "owner": "user/repo", "source": "pythlib/bit_representation.py",
        "canonical_symbols": ["row_offsets"],
        "retired_symbols": [{"glob": "pythlib/*.py", "kind": "function", "name": "row_offsets"}]
    }]}
    assert scanner.scan(root, policy) == []
    (root / "pythlib/duplicate.py").write_text("def row_offsets(w, h): return None\n")
    assert [f["path"] for f in scanner.scan(root, policy)] == ["pythlib/duplicate.py"]


def test_retired_symbol_reintroduced_in_canonical_file_is_rejected(tmp_path, capsys):
    policies = scanner.read_contract(ROOT / "docs/implementation-ownership.json")["policies"]
    policy = next(p for p in policies if p["consumer"] == "myon-bioinformatics/Ironmate")
    rule = next(r for r in policy["owners"] if r["source"] == "ironlib/pptx_mapping.py")
    root = tmp_path / "ironmate"
    source = root / rule["source"]
    source.parent.mkdir(parents=True)
    kept = "".join(f"def {name}(): pass\n" for name in rule["canonical_symbols"])
    source.write_text(kept)
    assert scanner.scan(root, policy) == []
    contract = tmp_path / "rules.json"
    contract.write_text(json.dumps({"schema": scanner.SCHEMA, "policies": [policy]}))
    args = ["--contract", str(contract), "--current-checkout", f"{policy['consumer']}={root}"]
    assert scanner.main(args) == 0
    capsys.readouterr()
    # Inject a real registered retired symbol into the allowed provider file.
    source.write_text(kept + "def _write_connector(): pass\n")
    assert scanner.main(args) == 1
    findings = json.loads(capsys.readouterr().out)["checked"][policy["consumer"]]["findings"]
    assert [(f["kind"], f["path"], f["symbol"]) for f in findings] == [
        ("independent-implementation", rule["source"], "_write_connector")]
    source.write_text(kept)
    assert scanner.main(args) == 0


def test_canonical_file_does_not_exempt_repeated_definition(tmp_path):
    source = tmp_path / "provider.py"
    policy = {"consumer": "user/repo", "owners": [{
        "owner": "user/repo", "source": "provider.py", "canonical_symbols": ["compute"],
        "retired_symbols": [{"glob": "*.py", "kind": "function", "name": "compute"}]
    }]}
    source.write_text("def compute(): return 1\n")
    assert scanner.scan(tmp_path, policy) == []
    source.write_text("def compute(): return 1\ndef compute(): return 2\n")
    findings = scanner.scan(tmp_path, policy)
    assert [(f["kind"], f["symbol"], f["line"]) for f in findings] == [
        ("independent-implementation", "compute", 1),
        ("independent-implementation", "compute", 2)]
