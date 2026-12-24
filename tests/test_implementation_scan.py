"""Regression for the fail-closed offline ownership gate."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import implementation_scan as scanner
sys.path.insert(0, str(ROOT / "tools"))
from repo_cli import load_json_structure

TOON = load_json_structure()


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
    contract = tmp_path / "rules.toon"
    contract.write_text(TOON.dump_toon({"schema": scanner.SCHEMA, "policies": [policy]}), encoding="utf-8")
    return root, contract, policy


def test_parent_contract_is_valid_and_passes():
    policies = scanner.read_contract(ROOT / "docs/implementation-ownership.toon")["policies"]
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
    contract.write_text(TOON.dump_toon({"schema": scanner.SCHEMA, "policies": [policy]}), encoding="utf-8")
    assert scanner.main(["--contract", str(contract), "--checkout", f"user/repo={root}"]) == 2
    assert "unsafe relative" in capsys.readouterr().err
    assert scanner.main(["--contract", str(ROOT / "docs/implementation-ownership.toon")]) == 2


def test_discovery_is_nonblocking(tmp_path, capsys):
    provider = ROOT / ".rfp-deps/xprobe/xprobe.py"
    if not provider.is_file():
        pytest.skip("explicit xprobe checkout not available outside provider-enabled CI")
    root, contract, _ = setup_repo(tmp_path)
    first = ("def alpha(values):\n    result = [v * 2 for v in values]\n"
             "    return sum(result)\n")
    second = ("def beta(items):\n    terms = [i * 2 for i in items]\n"
              "    return sum(terms)\n")
    (root / "src/a.py").write_text(first, encoding="utf-8")
    (root / "src/b.py").write_text(second, encoding="utf-8")
    (root / "src/different.py").write_text(second.replace("sum(terms)", "max(terms)"), encoding="utf-8")
    args = ["--contract", str(contract), "--checkout", f"user/repo={root}", "--discover", str(provider)]
    assert scanner.main(args) == 0
    report = json.loads(capsys.readouterr().out)["candidate_clones"]
    assert report["complete"] and report["fingerprint_mode"] == "renamed"
    assert [{row["name"] for row in group["definitions"]} for group in report["groups"]] == [
        {"alpha", "beta"}
    ]
    (root / "broken.py").write_text("def broken(", encoding="utf-8")
    assert scanner.main(args) == 2
    assert not json.loads(capsys.readouterr().out)["candidate_clones"]["complete"]


def test_discovery_requires_explicit_existing_provider(tmp_path, capsys):
    root, contract, _ = setup_repo(tmp_path)
    args = ["--contract", str(contract), "--checkout", f"user/repo={root}"]
    assert scanner.main(args) == 0
    capsys.readouterr()
    assert scanner.main(args + ["--discover", str(tmp_path / "missing.py")]) == 2
    assert "implementation ownership:" in capsys.readouterr().err


def test_does_not_execute_target_sources(tmp_path):
    root, _, policy = setup_repo(tmp_path)
    (root / "src/other.py").write_text("raise RuntimeError('should never execute')\n")
    assert scanner.scan(root, policy) == []


def test_canonical_scanner_is_in_existing_ci_job():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "python -S scripts/implementation_scan.py --checkout myon-bioinformatics/myon-bioinformatics=." in workflow
    assert workflow.count('"docs/implementation-ownership.toon"') == 2
    assert "repository: myon-bioinformatics/xprobe" in workflow
    assert "ref: main" in workflow
    assert "--discover .rfp-deps/xprobe/xprobe.py" in workflow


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
    assert "/docs/implementation-ownership.toon" in checkout["with"]["sparse-checkout"]
    assert {"/tools/repo_cli.py", "/vendor/cli_args.py", "/vendor/json_structure.py", "/vendor/toon_format/"} <= set(
        checkout["with"]["sparse-checkout"].split())  # 📜 the pinned TOON reader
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
    # A provider's own file under a retired name is not this consumer's copy; the consumer's own still is.
    (dependency / "old.py").write_text("VALUE = 1\n")
    (root / ".test-deps/provider").mkdir(parents=True)
    (root / ".test-deps/provider/old.py").write_text("VALUE = 1\n")
    assert scanner.scan(root, policy) == []
    (root / "src/old.py").write_text("VALUE = 1\n")
    assert scanner.scan(root, policy) == [{"kind": "retired-path", "owner": "owner/shared", "path": "src/old.py"}]


def test_explicit_test_retirement_keeps_unregistered_and_dependency_sources_excluded(tmp_path):
    root, _, policy = setup_repo(tmp_path)
    selected = "tests/test_widgets.py"
    policy["owners"][0]["retired_symbols"].append(
        {"glob": selected, "kind": "class", "name": "LocalParser"})
    policy["owners"][0]["retired_symbols"].append(
        {"glob": "*.py", "kind": "function", "name": "canonical"})
    for rel in (selected, "tests/unregistered.py", ".rfp-deps/parent/tests/test_widgets.py",
                "vendor/dependency/tests/test_widgets.py", "docs/tests/test_widgets.py"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("class LocalParser: pass\ndef canonical(): return 99\n", encoding="utf-8")
    findings = scanner.scan(root, policy)
    assert [(row["kind"], row["path"], row["symbol"]) for row in findings] == [
        ("independent-implementation", selected, "LocalParser")]
    assert not any(name.startswith("tests/") for name, _ in scanner.python_files(root))


def test_queryu_retired_archive_implementations_use_locked_cccc(tmp_path):
    policies = scanner.read_contract(ROOT / "docs/implementation-ownership.toon")["policies"]
    queryu = next(p for p in policies if p["consumer"] == "myon-bioinformatics/QueRyu")
    owner = next(o for o in queryu["owners"] if o["owner"] == "myon-bioinformatics/CaChereCyCle")
    assert owner["source"] == "cccc.py"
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


def _retirement_cases():
    """Every registered prohibition gets a separate JUnit case."""
    policies = scanner.read_contract(ROOT / "docs/implementation-ownership.toon")["policies"]
    for policy in policies:
        for owner in policy["owners"]:
            prefix = f"{policy['consumer']}:{owner['owner']}:{owner['source']}"
            for pattern in owner.get("retired_paths", []):
                yield pytest.param(policy, owner, "retired-path", pattern, None,
                                   id=f"{prefix}:path:{pattern}")
            for symbol in owner.get("retired_symbols", []):
                yield pytest.param(policy, owner, "independent-implementation", symbol["glob"], symbol,
                                   id=f"{prefix}:{symbol['kind']}:{symbol['glob']}:{symbol['name']}")


@pytest.mark.parametrize("policy,owner,kind,pattern,symbol", list(_retirement_cases()))
def test_each_registered_retirement_rejects_recurrence(tmp_path, capsys, policy, owner, kind, pattern, symbol):
    # Build a minimal clean checkout for the entire real policy, including
    # required vendor identities. No actual repository source is executed.
    root = tmp_path / "repo"
    root.mkdir()
    rows = []
    for rule in policy["owners"]:
        path = root / (rule.get("vendor") or rule["source"])
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = ("# fixture\n" + "".join(f"def {name}(): pass\n"
                   for name in rule.get("canonical_symbols", []))).encode()
        assert not path.exists(), f"overlapping provider fixture: {path}"
        path.write_bytes(payload)
        if rule.get("vendor"):
            rows.append({"repository": rule["owner"], "source": rule["source"],
                         "destination": rule["vendor"], "commit": "a" * 40,
                         "sha256": hashlib.sha256(payload).hexdigest()})
    (root / "vendor.lock.json").write_text(json.dumps({"schema": "vendor-lock/1", "files": rows}))
    contract = tmp_path / "contract.toon"
    contract.write_text(TOON.dump_toon({"schema": scanner.SCHEMA, "policies": [policy]}), encoding="utf-8")
    args = ["--contract", str(contract), "--current-checkout", f"{policy['consumer']}={root}"]

    def observe():
        rc = scanner.main(args)
        report = json.loads(capsys.readouterr().out)["checked"][policy["consumer"]]
        return rc, report

    # Only the glob forms in the actual registry are used here. An unsupported
    # future pattern must receive an explicit witness, never a silent skip.
    assert not any(char in pattern for char in "?[]"), f"provide a witness for {pattern}"
    rel = pattern.replace("**", "probe_scope").replace("*", "probe_copy")
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    original = target.read_bytes() if target.is_file() else None
    assert observe() == (0, {"status": "pass", "findings": []})

    if symbol is None:
        assert original is None, f"retired path overlaps a fixture: {rel}"
        target.write_bytes(b"# deliberately resurrected path\n")
    else:
        definition = (f"class {symbol['name']}: pass\n" if symbol["kind"] == "class"
                      else f"def {symbol['name']}(): pass\n")
        target.write_bytes((original or b"") + b"\n" + definition.encode())

    rc, report = observe()
    assert rc == 1 and report["status"] == "fail"
    expected = {"kind": kind, "owner": owner["owner"], "path": rel}
    if symbol is not None:
        expected["symbol"] = symbol["name"]
    assert any(all(f.get(key) == value for key, value in expected.items())
               for f in report["findings"]), (expected, report)

    # Removal must restore the clean control, then recurrence must fail again.
    mutant = target.read_bytes()
    if original is None:
        target.unlink()
    else:
        target.write_bytes(original)
    assert observe() == (0, {"status": "pass", "findings": []})
    target.write_bytes(mutant)
    assert observe() == (rc, report)


def test_ownership_sources_follow_the_catalogued_source_paths():
    """A rule whose owner is catalogued must name a source path the catalog lists for that owner.

    The scanner compares a consumer's lock row with the rule, so a rule left on a path the owner has since moved
    fails every consumer's offline check (TalkCompress, after ONTO moved typed_graph.py to ontolib/).
    """
    policy = scanner.read_contract(ROOT / "docs/implementation-ownership.toon")
    import vendor_catalog
    catalog = vendor_catalog.load(ROOT / "vendor-catalog.toon")
    listed = {(tool["repository"], tool["source"]) for tool in catalog["tools"]}
    catalogued = {repository for repository, _ in listed}
    stale = sorted((rule["owner"], rule["source"]) for entry in policy["policies"] for rule in entry["owners"]
                   if rule.get("vendor") and rule["owner"] in catalogued
                   and (rule["owner"], rule["source"]) not in listed)
    assert not stale
