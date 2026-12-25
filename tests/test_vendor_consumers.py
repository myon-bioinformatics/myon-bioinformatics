import sys
import copy, json, os
from pathlib import Path

import pytest

import vendor_consumers as consumers
import vendor_sync as sync


from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli


def registry():
    return {
        "schema": consumers.SCHEMA,
        "consumers": [
            {
                "repository": "owner/app",
                "lock": "vendor.lock.json",
                "entries": [
                    {
                        "repository": "owner/tool",
                        "source": "tool.py",
                        "destination": "vendor/tool.py",
                    },
                    {
                        "repository": "owner/tool",
                        "source": "LICENSE",
                        "destination": "vendor/tool-LICENSE",
                    },
                ],
            },
        ],
    }


def lock():
    data = b"tool\n"
    license_data = b"license\n"
    return {
        "schema": sync.SCHEMA,
        "files": [
            {
                "repository": "owner/tool",
                "ref": "refs/heads/main",
                "commit": "1" * 40,
                "source": "tool.py",
                "destination": "vendor/tool.py",
                "blob_sha": sync.git_blob(data),
                "sha256": __import__("hashlib").sha256(data).hexdigest(),
            },
            {
                "repository": "owner/tool",
                "ref": "refs/heads/main",
                "commit": "1" * 40,
                "source": "LICENSE",
                "destination": "vendor/tool-LICENSE",
                "blob_sha": sync.git_blob(license_data),
                "sha256": __import__("hashlib").sha256(license_data).hexdigest(),
            },
        ],
    }


def test_validate_normalizes_without_mutating():
    value = registry()
    before = copy.deepcopy(value)
    result = consumers.validate(value)
    assert result == before
    assert value == before
    assert consumers.get_consumer(value, "OWNER/App")["repository"] == "owner/app"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda doc: doc.update(schema="wrong"),
        lambda doc: doc["consumers"].append(copy.deepcopy(doc["consumers"][0])),
        # The retired consumer state (and its legacy fields) is not part of the schema.
        lambda doc: doc["consumers"][0].update(state="locked"),
        lambda doc: doc["consumers"][0].update(reason="repository_archived"),
        lambda doc: doc["consumers"][0].update(lock=None),
        lambda doc: doc["consumers"][0]["entries"][0].update(destination="../escape.py"),
        lambda doc: doc["consumers"][0]["entries"][0].update(repository="owner/app"),
    ],
)
def test_invalid_registry(mutate):
    doc = registry()
    mutate(doc)
    with pytest.raises(ValueError):
        consumers.validate(doc)


def test_duplicate_destination_is_case_insensitive():
    doc = registry()
    doc["consumers"][0]["entries"].append(
        {
            "repository": "owner/other",
            "source": "other.py",
            "destination": "VENDOR/TOOL.PY",
        }
    )
    with pytest.raises(ValueError, match="destination"):
        consumers.validate(doc)


def test_locked_ci_is_optional_parent_owned_metadata_without_topology_changes():
    doc = registry()
    ci = {"workflow": ".github/workflows/non-dart.yml", "sha256": "a" * 64}
    doc["consumers"][0]["locked_ci"] = ci
    assert consumers.validate(doc) == doc
    assert consumers.compare(doc, lock(), "owner/app")["matches"]


@pytest.mark.parametrize("ci", [
    None, {}, {"workflow": ".github/workflows/non-dart.yml"},
    {"workflow": "../non-dart.yml", "sha256": "a" * 64},
    {"workflow": "scripts/check.py", "sha256": "a" * 64},
    {"workflow": ".github/workflows/sub/check.yml", "sha256": "a" * 64},
    {"workflow": ".github/workflows/non-dart.yml", "sha256": "a" * 40},
    {"workflow": ".github/workflows/non-dart.yml", "sha256": "a" * 64, "skip": True},
])
def test_invalid_locked_ci_contract(ci):
    doc = registry()
    doc["consumers"][0]["locked_ci"] = ci
    with pytest.raises(ValueError):
        consumers.validate(doc)


def test_compare_reports_topology_only():
    doc = registry()
    value = lock()
    assert consumers.compare(doc, value, "OWNER/app") == {
        "schema": "vendor-consumer-comparison/1",
        "consumer": "owner/app",
        "lock": "vendor.lock.json",
        "matches": True,
        "missing": [],
        "unexpected": [],
    }

    value["files"].pop()
    result = consumers.compare(doc, value, "owner/app")
    assert not result["matches"]
    assert result["missing"] == [
        {
            "repository": "owner/tool",
            "source": "LICENSE",
            "destination": "vendor/tool-LICENSE",
        }
    ]

    extra = dict(value["files"][0])
    extra.update(
        repository="owner/other",
        source="extra.py",
        destination="vendor/extra.py",
    )
    value["files"].append(extra)
    result = consumers.compare(doc, value, "owner/app")
    assert result["unexpected"] == [
        {
            "repository": "owner/other",
            "source": "extra.py",
            "destination": "vendor/extra.py",
        }
    ]


def test_checked_in_registry_and_parent_lock():
    root = Path(__file__).resolve().parents[1]
    doc = consumers.validate(
        consumers.load_registry(root / consumers.REGISTRY_PATH)
    )
    by_repo = {row["repository"]: row for row in doc["consumers"]}
    # The independently observed child-heads inventory is the exact locked scope.
    # test_vendor_contracts also requires a reviewed adoption fixture for new consumers.
    expected_locked = set(json.loads((root / "child-heads.json").read_text(encoding="utf-8"))["heads"])
    assert set(by_repo) == expected_locked
    assert all("state" not in row for row in by_repo.values())
    assert "myon-bioinformatics/convert_img_fmt_to_webp-CUI-" not in by_repo
    # xprobe does not self-enroll xprobe.py; Ironmate parses XML and TOON (over the pinned
    # toon-python codec) and yourself observes RSS.
    entries = by_repo["myon-bioinformatics/xprobe"]["entries"]
    assert {entry["repository"] for entry in entries} == {
        "myon-bioinformatics/myon-bioinformatics", "myon-bioinformatics/cli_args",
        "myon-bioinformatics/Ironmate", "myon-bioinformatics/yourself", "toon-format/toon-python",
    }
    assert {(entry["source"], entry["destination"])
            for entry in entries if entry["repository"] == "myon-bioinformatics/Ironmate"} == {
        ("ironlib/xml_structure.py", "vendor/xml_structure.py"),
        ("ironlib/json_structure.py", "vendor/json_structure.py"),
        ("LICENSE", "vendor/ironmate-LICENSE"),
    }
    adopted = by_repo["myon-bioinformatics/SciSeqInfSuites"]
    assert adopted["lock"] == "vendor.lock.json"

    parent_lock = json.loads((root / "vendor.lock.json").read_text(encoding="utf-8"))
    comparison = consumers.compare(
        doc, parent_lock, "myon-bioinformatics/myon-bioinformatics"
    )
    assert comparison["matches"]


def test_every_repository_agents_opens_with_the_parent_head():
    """📜 The parent writes all 30 AGENTS.md: its own (the common head, then 🎯) and each child's
    templates/agents/<Repo>.md, which that child locks (follows main). A child's own rules are its 🎯 section."""
    root = Path(__file__).resolve().parents[1]
    own = (root / "AGENTS.md").read_text(encoding="utf-8")
    head = own[: own.index("\n## 🎯 ") + 1]
    assert own[len(head):].startswith("## 🎯 myon-bioinformatics: ")
    heads = json.loads((root / "child-heads.json").read_text(encoding="utf-8"))["heads"]
    children = {name.split("/", 1)[1] for name in heads} - {"myon-bioinformatics"}
    written = {path.stem: path.read_text(encoding="utf-8") for path in (root / "templates/agents").glob("*.md")}
    assert set(written) == children
    for name, text in written.items():
        assert text.startswith(head + f"## 🎯 {name}: "), f"{name}: open with the parent AGENTS.md head"
        assert text.count("\n## 🎯 ") == 1, name
    registry = consumers.validate(consumers.load_registry(root / consumers.REGISTRY_PATH))
    for row in registry["consumers"]:
        name = row["repository"].split("/", 1)[1]
        agents = [(e["repository"], e["source"]) for e in row["entries"] if e["destination"] == "AGENTS.md"]
        assert agents == ([] if name == "myon-bioinformatics" else
                          [("myon-bioinformatics/myon-bioinformatics", f"templates/agents/{name}.md")]), name


def test_cli_validate_compare_and_errors(tmp_path):
    root = Path(__file__).resolve().parents[1]
    registry_path = tmp_path / "registry.jsonl"
    lock_path = tmp_path / "vendor.lock.json"
    registry_path.write_text(consumers.dumps_jsonl(registry()), encoding="utf-8")
    lock_path.write_text(json.dumps(lock()), encoding="utf-8")

    assert consumers.main(["validate", "--registry", str(registry_path)]) == 0
    assert consumers.main(
        [
            "compare",
            "--registry",
            str(registry_path),
            "--consumer",
            "owner/app",
            "--lock",
            str(lock_path),
        ]
    ) == 0
    assert consumers.main(["compare", "--registry", str(registry_path)]) == 2
    assert consumers.main(["validate", "--registry", str(tmp_path / "missing")]) == 2

    result = run_cli(root / "tools/vendor_consumers.py", "--help", cwd=tmp_path)
    assert result.returncode == 0


@pytest.mark.parametrize("drift", ["missing", "unexpected"])
def test_compare_cli_fails_closed_with_json_evidence(tmp_path, drift):
    registry_path = tmp_path / "registry.jsonl"
    lock_path = tmp_path / "vendor.lock.json"
    registry_path.write_text(consumers.dumps_jsonl(registry()), encoding="utf-8")
    value = lock()
    if drift == "missing":
        value["files"].pop()
    else:
        value["files"].append(dict(value["files"][0], destination="vendor/extra.py"))
    lock_path.write_text(json.dumps(value), encoding="utf-8")
    result = run_cli(Path(consumers.__file__), "compare", "--registry", registry_path, "--consumer", "owner/app",
                     "--lock", lock_path, python_options=("-S",), cwd=tmp_path)
    assert result.returncode == 1
    evidence = json.loads(result.stdout)
    assert evidence["matches"] is False
    assert len(evidence[drift]) == 1
    assert not result.stderr


def test_compact_license_has_identical_topology_without_mutating_input():
    old = registry()
    compact = copy.deepcopy(old)
    entries = compact['consumers'][0]['entries']
    entries[0]['license'] = entries.pop()['destination']
    before = copy.deepcopy(compact)
    assert consumers.validate(compact) == consumers.validate(old)
    assert consumers.validate(consumers.validate(compact)) == consumers.validate(old)
    assert compact == before
    assert consumers.compare(compact, lock(), 'owner/app') == consumers.compare(old, lock(), 'owner/app')
    missing = lock()
    missing['files'].pop()
    result = consumers.compare(compact, missing, 'owner/app')
    assert not result['matches']
    assert result['missing'] == [old['consumers'][0]['entries'][1]]


@pytest.mark.parametrize("entry", ["license", ["license", "vendor/x-LICENSE"]])
def test_non_dict_entry_containing_license_rejects_without_traceback(entry, tmp_path):
    doc = registry()
    doc["consumers"][0]["entries"].insert(0, entry)
    with pytest.raises(ValueError, match="invalid consumer entry fields"):
        consumers.validate(doc)
    registry_path = tmp_path / "registry.jsonl"
    rows = [json.loads(line) for line in consumers.dumps_jsonl(registry()).splitlines()]
    key = consumers._placement_id(entry)
    rows.insert(1, {"kind": "placement", "id": key, "entry": entry})
    rows[-1]["placements"].insert(0, key)
    registry_path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = run_cli(Path(consumers.__file__), "validate", "--registry", registry_path,
                     python_options=("-S",), cwd=tmp_path)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.splitlines(keepends=True) == ["vendor-consumers: invalid placement identity" + os.linesep]
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize('path', [None, {}, [], '', '../LICENSE', '/LICENSE', 'vendor/../LICENSE'])
def test_compact_license_rejects_invalid_paths(path):
    doc = registry()
    doc['consumers'][0]['entries'][0]['license'] = path
    with pytest.raises(ValueError):
        consumers.validate(doc)


def test_compact_license_preserves_duplicate_destination_rejection():
    doc = registry()
    doc['consumers'][0]['entries'][0]['license'] = 'VENDOR/TOOL-LICENSE'
    with pytest.raises(ValueError, match='duplicate consumer destination'):
        consumers.validate(doc)


def test_license_cannot_chain_another_license():
    doc = registry()
    doc['consumers'][0]['entries'][1]['license'] = 'vendor/extra-LICENSE'
    with pytest.raises(ValueError, match='another license'):
        consumers.validate(doc)



def test_jsonl_shared_placement_and_metadata_round_trip():
    doc = registry()
    first = doc["consumers"][0]
    first["entries"][0]["license"] = first["entries"].pop()["destination"]
    first["locked_ci"] = {"workflow": ".github/workflows/ci.yml", "sha256": "a" * 64}
    second = copy.deepcopy(first)
    second["repository"] = "owner/other"
    second.pop("locked_ci")
    doc["consumers"].append(second)
    before = copy.deepcopy(doc)

    encoded = consumers.dumps_jsonl(doc)
    rows = [json.loads(line) for line in encoded.splitlines()]
    definitions = [row for row in rows if row.get("kind") == "placement"]
    relations = [row for row in rows if row.get("kind") == "consumer"]
    assert len(definitions) == 1
    assert relations[0]["placements"] == relations[1]["placements"]
    assert consumers.loads_jsonl(encoded) == before == doc
    assert consumers.dumps_jsonl(consumers.loads_jsonl(encoded)) == encoded
    assert consumers.compare(consumers.loads_jsonl(encoded), lock(), "owner/app")["matches"]

    # Removing an unrelated consumer must not renumber the remaining placement.
    doc["consumers"].pop(0)
    assert definitions == [row for row in map(json.loads, consumers.dumps_jsonl(doc).splitlines())
                           if row.get("kind") == "placement"]


@pytest.mark.parametrize("failure", ["duplicate", "unknown", "unused", "tampered",
                                     "duplicate_field", "schema", "destination", "consumer"])
def test_jsonl_rejects_invalid_registry(failure):
    rows = list(map(json.loads, consumers.dumps_jsonl(registry()).splitlines()))
    placement = next(row for row in rows if row.get("kind") == "placement")
    consumer = next(row for row in rows if row.get("kind") == "consumer")
    if failure == "duplicate":
        rows.insert(1, copy.deepcopy(placement))
    elif failure == "unknown":
        consumer["placements"][0] = "0" * 24
    elif failure == "unused":
        consumer["placements"].remove(placement["id"])
    elif failure == "tampered":
        placement["entry"]["source"] = "wrong.py"
    elif failure == "schema":
        rows[0]["schema"] = "unknown"
    elif failure == "destination":
        consumer["placements"].append(consumer["placements"][0])
    elif failure == "consumer":
        rows.append(copy.deepcopy(consumer))
    encoded = "".join(json.dumps(row) + "\n" for row in rows)
    if failure == "duplicate_field":
        encoded = encoded.replace('"kind": "placement"', '"kind": "placement", "kind": "placement"', 1)
    with pytest.raises(ValueError):
        consumers.loads_jsonl(encoded)


def test_jsonl_lock_default_and_explicit_override():
    doc = registry()
    observed = doc["consumers"][0]
    assert observed["lock"] == "vendor.lock.json"
    doc["consumers"].extend([
        dict(observed, repository="owner/other"),
        dict(observed, repository="owner/custom", lock="subdir/vendor.lock.json"),
    ])
    encoded = consumers.dumps_jsonl(doc)
    rows = list(map(json.loads, encoded.splitlines()))
    assert rows[0]["default_lock"] == "vendor.lock.json"
    assert [row.get("lock") for row in rows if row.get("kind") == "consumer"] == [
        None, None, "subdir/vendor.lock.json",
    ]
    assert consumers.loads_jsonl(encoded) == doc

    def serialize():
        return "".join(json.dumps(row) + "\n" for row in rows)

    rows[0].pop("default_lock")
    with pytest.raises(ValueError, match="invalid consumer record"):
        consumers.loads_jsonl(serialize())
    rows[0]["default_lock"] = "../vendor.lock.json"
    with pytest.raises(ValueError):
        consumers.loads_jsonl(serialize())
    # Immutable revisions recorded all lock paths explicitly without any default.
    rows[0].pop("default_lock")
    for row in rows:
        if row.get("kind") == "consumer":
            row.setdefault("lock", "vendor.lock.json")
    assert consumers.loads_jsonl(serialize()) == doc


def test_jsonl_current_registry_round_trip_and_definition_count():
    source = Path(__file__).resolve().parents[1] / consumers.REGISTRY_PATH
    doc = consumers.load_registry(source)
    assert not source.with_suffix(".json").exists()
    encoded = consumers.dumps_jsonl(doc)
    restored = consumers.loads_jsonl(encoded)
    assert restored == doc
    assert consumers.validate(restored) == consumers.validate(doc)
    entries = [entry for row in doc["consumers"] for entry in row["entries"]]
    unique = {json.dumps(entry, sort_keys=True) for entry in entries}
    rows = list(map(json.loads, encoded.splitlines()))
    definitions = [row for row in rows if row.get("kind") == "placement"]
    assert len(definitions) == len(unique)
    assert len(definitions) < len(entries)
    assert sum(len(row["placements"]) for row in rows if row.get("kind") == "consumer") == len(entries)
    assert encoded == source.read_text(encoding="utf-8")


def test_normalize_cli_emits_only_reversible_jsonl(tmp_path, capsys):
    source = tmp_path / "registry.jsonl"
    doc = registry()
    source.write_text(consumers.dumps_jsonl(doc), encoding="utf-8")
    before = source.read_bytes()
    assert consumers.main(["normalize", "--registry", str(source)]) == 0
    captured = capsys.readouterr()
    assert consumers.loads_jsonl(captured.out) == doc
    assert not captured.err
    assert source.read_bytes() == before
