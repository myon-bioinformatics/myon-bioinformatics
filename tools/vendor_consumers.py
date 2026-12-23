"""Validate the organization-wide vendor consumer topology (stdlib only)."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

import vendor_sync

SCHEMA = "vendor-consumers/1"
REGISTRY_PATH = "vendor-consumers.jsonl"
HISTORICAL_REGISTRY_PATH = "vendor-consumers.json"
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def _repository(value):
    if (
        not isinstance(value, str)
        or not _REPO.fullmatch(value)
        or any(part in (".", "..") for part in value.split("/"))
    ):
        raise ValueError("expected owner/repository")
    return value


def validate(registry):
    """Validate and return a normalized copy without mutating caller data."""
    if (
        not isinstance(registry, dict)
        or set(registry) != {"schema", "consumers"}
        or registry["schema"] != SCHEMA
    ):
        raise ValueError("expected vendor-consumers/1")
    if not isinstance(registry["consumers"], list) or not registry["consumers"]:
        raise ValueError("consumers must be a nonempty list")

    result = copy.deepcopy(registry)
    names = set()
    for consumer in result["consumers"]:
        required = {"repository", "lock", "entries"}
        optional = {"locked_ci"}
        if (
            not isinstance(consumer, dict)
            or not required <= consumer.keys()
            or consumer.keys() - required - optional
        ):
            raise ValueError("invalid consumer fields")

        repository = _repository(consumer["repository"])
        folded = repository.casefold()
        if folded in names:
            raise ValueError("duplicate consumer repository")
        names.add(folded)

        if not isinstance(consumer["lock"], str):
            raise ValueError("consumer requires lock path")
        vendor_sync._path(consumer["lock"])
        if "locked_ci" in consumer:
            ci = consumer["locked_ci"]
            if not isinstance(ci, dict) or set(ci) != {"workflow", "sha256"}:
                raise ValueError("locked_ci requires workflow and sha256")
            path = vendor_sync._path(ci["workflow"])
            if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
                raise ValueError("locked_ci requires a workflow path")
            vendor_sync._hex(ci["sha256"], 64)

        if not isinstance(consumer["entries"], list) or not consumer["entries"]:
            raise ValueError("consumer entries must be a nonempty list")
        # A short local path stands for the same separately locked upstream LICENSE.
        # Expand before all existing topology/duplicate checks; lock verification is unchanged.
        expanded = []
        for entry in consumer["entries"]:
            if not isinstance(entry, dict):
                expanded.append(entry)
                continue
            if "license" in entry:
                if entry.get("source") == "LICENSE":
                    raise ValueError("LICENSE entry cannot declare another license")
                destination = vendor_sync._path(entry.pop("license"))
                expanded.extend([entry, {"repository": entry.get("repository"),
                                         "source": "LICENSE", "destination": destination}])
            else:
                expanded.append(entry)
        consumer["entries"] = expanded
        destinations = set()
        identities = set()
        for entry in consumer["entries"]:
            required_entry = {"repository", "source", "destination"}
            if (
                not isinstance(entry, dict)
                or set(entry) != required_entry
            ):
                raise ValueError("invalid consumer entry fields")
            source_repository = _repository(entry["repository"])
            if source_repository.casefold() == folded:
                raise ValueError("consumer must not vendor its own canonical artifact")
            source = vendor_sync._path(entry["source"])
            destination = vendor_sync._path(entry["destination"])
            destination_key = destination.casefold()
            if destination_key in destinations:
                raise ValueError("duplicate consumer destination")
            destinations.add(destination_key)
            identity = (source_repository.casefold(), source, destination_key)
            if identity in identities:
                raise ValueError("duplicate consumer entry")
            identities.add(identity)
    return result



JSONL_SCHEMA = "vendor-consumers-jsonl/1"
DEFAULT_LOCK = "vendor.lock.json"


def _json_line(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _placement_id(entry):
    # Content-derived identity is independent of consumer and row position.
    # A shortened key is only an index: conflicting definitions are rejected.
    return hashlib.sha256(_json_line(entry).encode("ascii")).hexdigest()[:24]


def dumps_jsonl(registry):
    """Factor exact placement definitions; retain consumer order and license grouping."""
    validate(registry)
    placements = {}
    consumers = []
    shared_lock = sum(c["lock"] == DEFAULT_LOCK for c in registry["consumers"]) > 1
    for consumer in registry["consumers"]:
        refs = []
        for entry in consumer["entries"]:
            key = _placement_id(entry)
            if key in placements and placements[key] != entry:
                raise ValueError("placement identity collision")
            placements[key] = entry
            refs.append(key)
        row = {k: v for k, v in consumer.items() if k != "entries"}
        if shared_lock and row["lock"] == DEFAULT_LOCK:
            del row["lock"]
        consumers.append(dict(row, kind="consumer", placements=refs))
    header = {"schema": JSONL_SCHEMA}
    if shared_lock:
        header["default_lock"] = DEFAULT_LOCK
    rows = [header]
    rows.extend({"kind": "placement", "id": key, "entry": placements[key]}
                for key in sorted(placements))
    rows.extend(consumers)
    return "".join(_json_line(row) + "\n" for row in rows)


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field: " + key)
        result[key] = value
    return result


def parse_registry(data):
    """Decode the canonical registry; callers retain their existing validation boundary."""
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return loads_jsonl(data)


def load_registry(path=REGISTRY_PATH):
    """Read a registry once, using the canonical parser."""
    return parse_registry(Path(path).read_text(encoding="utf-8"))


def loads_jsonl(text):
    """Resolve placement references and apply the existing topology validator."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines:
        raise ValueError("missing JSONL schema")
    rows = (json.loads(line, object_pairs_hook=_unique_json_object) for line in lines)
    header = next(rows)
    if (not isinstance(header, dict) or header.get("schema") != JSONL_SCHEMA
            or header.keys() - {"schema", "default_lock"}):
        raise ValueError("expected " + JSONL_SCHEMA)
    if "default_lock" in header:
        vendor_sync._path(header["default_lock"])
    placements = {}
    consumers = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("expected JSONL record")
        kind = row.get("kind")
        if kind == "placement":
            if (set(row) != {"kind", "id", "entry"}
                    or not isinstance(row["entry"], dict)
                    or row["id"] != _placement_id(row["entry"])):
                raise ValueError("invalid placement identity")
            key = row["id"]
            if key in placements:
                raise ValueError("duplicate placement definition")
            placements[key] = row["entry"]
        elif kind == "consumer":
            required = {"kind", "repository", "placements"}
            if (not required <= row.keys() or row.keys() - required - {"lock", "locked_ci"}
                    or ("lock" not in row and "default_lock" not in header)
                    or not isinstance(row["placements"], list)
                    or not all(isinstance(key, str) for key in row["placements"])):
                raise ValueError("invalid consumer record")
            consumers.append(row)
        else:
            raise ValueError("unknown JSONL record kind")
    used = set()
    registry = {"schema": SCHEMA, "consumers": []}
    for row in consumers:
        refs = row["placements"]
        if any(key not in placements for key in refs):
            raise ValueError("unknown placement reference")
        used.update(refs)
        consumer = {k: v for k, v in row.items() if k not in {"kind", "placements"}}
        if "lock" not in consumer:
            consumer["lock"] = header["default_lock"]
        consumer["entries"] = [dict(placements[key]) for key in refs]
        registry["consumers"].append(consumer)
    if used != placements.keys():
        raise ValueError("unused placement definition")
    validate(registry)
    return registry


def revision_registry_path(paths):
    """Select the sole registry recorded in an immutable revision, never a live fallback."""
    matches = [name for name in (REGISTRY_PATH, HISTORICAL_REGISTRY_PATH) if name in paths]
    if len(matches) != 1:
        raise ValueError("expected exactly one registry in the historical revision")
    return matches[0]


def parse_revision_registry(data, path):
    """Decode a named historical Git record; current files use parse_registry only."""
    if path == REGISTRY_PATH:
        return parse_registry(data)
    if path != HISTORICAL_REGISTRY_PATH:
        raise ValueError("unexpected historical registry path")
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    document = json.loads(data, object_pairs_hook=_unique_json_object)
    validate(document)
    return document


def read_git_registry(root, commit):
    """Read exactly the registry tracked at the supplied immutable commit."""
    vendor_sync._hex(commit, 40)
    argv = ["git", "-C", str(Path(root).resolve())]
    names = vendor_sync._git_run(argv + ["ls-tree", "--name-only", "-z", commit, "--",
                                         REGISTRY_PATH, HISTORICAL_REGISTRY_PATH])
    if names and not names.endswith(b"\0"):
        raise ValueError("incomplete historical registry path observation")
    path = revision_registry_path(names.decode("utf-8").split("\0"))
    data = vendor_sync._git_run(argv + ["show", commit + ":" + path])
    return path, parse_revision_registry(data, path)


def get_consumer(registry, repository):
    registry = validate(registry)
    repository = _repository(repository)
    for consumer in registry["consumers"]:
        if consumer["repository"].casefold() == repository.casefold():
            return consumer
    raise ValueError("consumer not registered: " + repository)


def _topology_entry(entry):
    return {
        "repository": entry["repository"],
        "source": entry["source"],
        "destination": entry["destination"],
    }


def _compare_exact(registry, lock, repository):
    """Compare topology only; exact commit/blob/SHA-256 remain lock-owned."""
    consumer = get_consumer(registry, repository)
    vendor_sync.validate(lock)

    expected = {
        (entry["repository"].casefold(), entry["source"], entry["destination"].casefold()):
        _topology_entry(entry)
        for entry in consumer["entries"]
    }
    actual = {
        (entry["repository"].casefold(), entry["source"], entry["destination"].casefold()):
        _topology_entry(entry)
        for entry in lock["files"]
    }

    missing_keys = expected.keys() - actual.keys()
    unexpected_keys = actual.keys() - expected.keys()

    def rows(mapping, keys):
        return [mapping[key] for key in sorted(keys)]

    return {
        "schema": "vendor-consumer-comparison/1",
        "consumer": consumer["repository"],
        "lock": consumer["lock"],
        "matches": not missing_keys and not unexpected_keys,
        "missing": rows(expected, missing_keys),
        "unexpected": rows(actual, unexpected_keys),
    }


def compare(registry, lock, repository):
    """Compare registered source names exactly, without repository aliases."""
    consumer = get_consumer(registry, repository)
    for entry in consumer["entries"] + vendor_sync.validate(lock)["files"]:
        if entry["repository"].casefold() == repository.casefold():
            raise ValueError("consumer must not vendor its own canonical artifact")
    return _compare_exact(registry, lock, repository)



def follow_lock(registry, lock, repository):
    """Return a copy whose topology for repository equals the lock's.

    Rows the lock still has stay as written (license shorthand included), rows it
    dropped go, and new lock rows are appended in destination order. Sources and
    bytes are not approved here: the caller re-runs the adopted-files audit.
    """
    lock = vendor_sync.validate(lock)
    repository = _repository(repository)
    result = copy.deepcopy(registry)
    consumer = next((c for c in result["consumers"]
                     if c["repository"].casefold() == repository.casefold()), None)
    if consumer is None:
        raise ValueError("consumer not registered: " + repository)

    def key(entry):
        return (entry["repository"].casefold(), entry["source"], entry["destination"].casefold())

    wanted = {key(entry): _topology_entry(entry) for entry in lock["files"]}
    kept, covered = [], set()
    for entry in consumer["entries"]:
        rows = [{k: v for k, v in entry.items() if k != "license"}]
        if "license" in entry:
            rows.append({"repository": entry["repository"], "source": "LICENSE",
                         "destination": entry["license"]})
        keys = [key(row) for row in rows]
        if all(k in wanted for k in keys):
            kept.append(entry)
            covered.update(keys)
    added = sorted((row for k, row in wanted.items() if k not in covered),
                   key=lambda row: (row["destination"].casefold(), row["repository"].casefold()))
    consumer["entries"] = kept + added
    if not compare(result, lock, repository)["matches"]:
        raise ValueError("followed topology still differs from lock")
    return result


def parent_observation(root, commit):
    """Project validated parent policy at one local, immutable Git revision.

    This is an on-demand interchange document, never a second registry.
    """
    import vendor_catalog

    vendor_sync._hex(commit, 40)
    argv = ["git", "-C", str(Path(root).resolve()), "show"]

    def read(path):
        return vendor_sync._git_run(argv + [commit + ":" + path])

    registry_path, document = read_git_registry(root, commit)
    registry = validate(document)
    catalog = vendor_catalog.validate(json.loads(read("vendor-catalog.json"),
                                                 object_pairs_hook=_unique_json_object))
    heads = vendor_sync.validate_child_heads(json.loads(read("child-heads.json"),
                                                       object_pairs_hook=_unique_json_object))
    used = {(entry["repository"], entry["source"], registry_path)
            for consumer in registry["consumers"] for entry in consumer["entries"]}
    return {
        "schema": "vendor-parent-observation/1",
        "repository": vendor_sync.PARENT_REPOSITORY,
        "ref": commit,
        "commit": commit,
        "errors": {},
        "catalog": [{"repository": tool["repository"], "source": tool["source"], "explicit": True}
                    for tool in catalog["tools"]],
        "consumed": [list(row) for row in sorted(used)],
        "heads": sorted(heads["heads"]),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("validate", "compare", "normalize", "observe"),help="validate, compare with --lock, normalize to JSONL, or project parent observations")
    parser.add_argument("--registry", default=REGISTRY_PATH,help="vendor consumer registry (default: %(default)s)")
    parser.add_argument("--consumer",help="consumer repository, OWNER/REPO (compare)")
    parser.add_argument("--lock",help="consumer vendor lock to compare (compare)")
    parser.add_argument("--root", default=".",help="local parent checkout (observe)")
    parser.add_argument("--commit",help="exact parent commit SHA (observe)")
    args = parser.parse_args(argv)
    try:
        if args.mode == "observe":
            if args.registry != REGISTRY_PATH:
                raise ValueError("observe requires the canonical registry")
            print(json.dumps(parent_observation(args.root, args.commit), ensure_ascii=False))
            return 0
        registry = load_registry(args.registry)
        if args.mode == "normalize":
            candidate = dumps_jsonl(registry)
            if loads_jsonl(candidate) != registry:
                raise ValueError("JSONL round trip changed the registry")
            sys.stdout.write(candidate)
            return 0
        if args.mode == "compare":
            if not args.consumer or not args.lock:
                raise ValueError("compare requires --consumer and --lock")
            result = compare(
                registry,
                json.loads(Path(args.lock).read_text(encoding="utf-8")),
                args.consumer,
            )
        else:
            result = validate(registry)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1 if args.mode == "compare" and not result["matches"] else 0
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print("vendor-consumers: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
