#!/usr/bin/env python3
"""Prepare BrowserTestKit's reviewed Node 26 dependency set with npm, offline; never install.

A fixed snapshot contract, not a general npm dependency resolver: npm projects BrowserTestKit's
existing lock onto the reviewed devDependencies, and the result must keep exactly the reviewed records.
Consumers pin a merged parent commit plus this file's SHA-256 (BrowserTestKit scripts/ci_checks.py).
"""
from __future__ import annotations

import argparse, hashlib, json, os, shutil, subprocess, tempfile
from pathlib import Path

BTK_REPOSITORY = "myon-bioinformatics/BrowserTestKit"
PROJECT_NAME = "browser-test-kit"
MAX_INPUT_BYTES = 2 * 1024 * 1024
# 🧩 One reviewed profile per exact (package.json, package-lock.json) Git-blob pair:
# feature -> (source commit, input blobs, selected devDependencies, retained lock paths).
BTK_DOCUMENT_MIRROR_PATHS = frozenset("node_modules/" + path for path in (
    "@playwright/test", "argparse", "boolbase", "css-select", "css-what", "cssomnom",
    "dom-serializer", "domelementtype", "domhandler", "domutils", "entities", "html-escaper",
    "htmlparser2", "htmlparser2/node_modules/dom-serializer",
    "htmlparser2/node_modules/dom-serializer/node_modules/entities",
    "htmlparser2/node_modules/domelementtype", "htmlparser2/node_modules/domhandler",
    "htmlparser2/node_modules/domutils", "htmlparser2/node_modules/entities", "linkedom",
    "linkify-it", "markdown-it", "marked", "mdurl", "nth-check", "playwright",
    "playwright-core", "punycode.js", "uc.micro", "uhyphen",
))
BTK_NODE26_PROFILES = {
    "browser-test-kit-document-mirrors-node26-20270101": (
        "99dbf2705687b48533269193039d68c9b8adfabe",
        {"package.json": "b7701c368e9ff553efa1308192c89dbbe6b0b2d1", "package-lock.json": "b22ab5f345d640cc2dbcd32303881cfc68714a54"},
        {"@playwright/test": ">=1.66.1", "linkedom": "^0.18.15", "markdown-it": "^15.2.2", "marked": "^18.4.4"},
        BTK_DOCUMENT_MIRROR_PATHS,
    ),
    "browser-test-kit-document-mirrors-node26-20270102": (
        "9957be8613fd07b5b02a414e1fd4c3ee072403b7",
        {"package.json": "2ff6eebf7de02059c8c5cd5e27ce9153c642cd13", "package-lock.json": "13863c87288f17aeffb76987ab6658b1ef2e1ef9"},
        {"@playwright/test": ">=1.66.1", "linkedom": "^0.18.15", "markdown-it": "^15.3.0", "marked": "^18.4.4"},
        BTK_DOCUMENT_MIRROR_PATHS,
    ),
}
UNSUPPORTED = frozenset(("peerDependencies", "peerDependenciesMeta",
    "optionalDependencies", "hasInstallScript", "link", "inBundle", "dev", "optional"))


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def _read_source_file(source: Path, name: str) -> bytes:
    """Read one bounded regular input; selection and verification share guards."""
    source = source.absolute()
    path = source / name
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f"symlink input is unsupported: {name}")
    if not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError(f"expected bounded regular source file: {name}")
    with path.open("rb") as stream:
        data = stream.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError(f"source grew beyond the size limit: {name}")
    return data


def read_snapshot(source: Path, *, blobs) -> dict[str, bytes]:
    """Read once, rejecting symlinks and files from a different snapshot."""
    result = {}
    for name, expected in blobs.items():
        data = _read_source_file(source, name)
        actual = git_blob(data)
        if actual != expected:
            raise ValueError(f"source Git blob mismatch: {name}; expected {expected}, got {actual}. "
                             "Review the changed inputs and coordinate a fixed parent selector-pin update; "
                             "do not disable this guard.")
        result[name] = data
    return result


def select_btk_node26_profile(source: Path) -> str:
    """Select one reviewed input pair, never infer trust from dependency versions.

    The caller must still use prepare(), which verifies the selected blobs again
    before npm and after projection. Selection does not verify a checkout HEAD.
    """
    actual = {name: git_blob(_read_source_file(source, name))
              for name in ("package.json", "package-lock.json")}
    matches = [feature for feature, (_, blobs, _, _) in BTK_NODE26_PROFILES.items()
               if blobs == actual]
    if not matches:
        raise ValueError(
            "no reviewed Node 26 BTK profile for source Git blobs: "
            + json.dumps(actual, sort_keys=True)
            + ". Review the changed inputs, add a fixed parent profile and update "
              "the consumer's parent commit/helper SHA-256; do not disable this guard."
        )
    if len(matches) != 1:
        raise ValueError("ambiguous reviewed Node 26 BTK profiles: " + ", ".join(matches))
    return matches[0]


def _profile(feature: str):
    if feature not in BTK_NODE26_PROFILES:
        raise ValueError("unsupported named feature")
    return BTK_NODE26_PROFILES[feature]


def validate_original(manifest: dict, lock: dict, *, feature: str) -> None:
    _, _, selected, paths = _profile(feature)
    if manifest.get("engines") != {"node": ">=26"}:
        raise ValueError("unsupported Node 26 engines")
    if manifest.get("devDependencies") != {**selected, "exceljs": "^4.4.0"}:
        raise ValueError("unsupported original direct dependencies")
    if manifest.get("overrides") != {"uuid": "^14.0.3", "minimatch": "^11.0.1", "glob": "^14.0.6", "unzipper": "^0.12.5"}:
        raise ValueError("unsupported original overrides")
    if lock.get("lockfileVersion") != 3 or not isinstance(lock.get("packages"), dict):
        raise ValueError("only the reviewed npm lock v3 is supported")
    if lock["packages"].get("", {}).get("devDependencies") != manifest["devDependencies"]:
        raise ValueError("original manifest/lock mismatch")
    for path, entry in lock["packages"].items():
        if not path:
            continue
        if entry.get("dev") is not True:
            raise ValueError(f"unexpected development marker: {path}")
        allowed = {"dev"}
        # One reviewed optional peer, NOT an allow-all peer resolver.
        if path == "node_modules/linkedom":
            if (entry.get("peerDependencies") != {"canvas": ">= 2"}
                    or entry.get("peerDependenciesMeta") != {"canvas": {"optional": True}}):
                raise ValueError("unsupported linkedom optional canvas peer")
            allowed.update(("peerDependencies", "peerDependenciesMeta"))
        if path == "node_modules/canvas" or path.endswith("/node_modules/canvas"):
            raise ValueError("canvas is absent from the reviewed feature closure")
        # Graph fields matter only for records the projection keeps and npm installs.
        if path in paths and (UNSUPPORTED - allowed).intersection(entry):
            raise ValueError(f"unsupported graph fields: {path}")
        if not entry.get("resolved", "").startswith("https://registry.npmjs.org/"):
            raise ValueError(f"non-registry package: {path}")
        if not entry.get("integrity") or not entry.get("version"):
            raise ValueError(f"unlocked package: {path}")


def validate_projection(original: dict, projected: dict, *, feature: str) -> None:
    _, _, selected, paths = _profile(feature)
    expected = json.loads(json.dumps(original))
    # npm records the private staging directory name and synchronizes engines
    # from the unchanged manifest; neither is a dependency/version change.
    expected["name"] = PROJECT_NAME
    expected["packages"] = {path: entry for path, entry in expected["packages"].items()
                            if not path or path in paths}
    expected["packages"][""]["devDependencies"] = selected
    expected["packages"][""]["engines"] = {"node": ">=26"}
    if set(projected.get("packages", {})) != {"", *paths}:
        raise ValueError("npm projection has an unexpected package path set")
    if projected != expected:
        raise ValueError("npm changed a retained lock record or metadata")


def prepare(source: Path, output_dir: Path, npm: str = "npm", *, feature: str, dependencies_only=False) -> Path:
    """Return an atomic, private preparation directory; failures remove only ours."""
    source_root, output_dir = source.resolve(), output_dir.resolve()
    if output_dir == source_root or source_root in output_dir.parents:
        raise ValueError("output directory must be outside the source snapshot")
    commit, blobs, selected, paths = _profile(feature)
    if not dependencies_only:
        raise ValueError("Node 26 BTK profile requires --dependencies-only")
    snapshot = read_snapshot(source, blobs=blobs)
    manifest = json.loads(snapshot["package.json"])
    original = json.loads(snapshot["package-lock.json"])
    validate_original(manifest, original, feature=feature)
    executable = shutil.which(npm)
    if executable is None:
        raise ValueError("npm executable not found")
    executable = str(Path(executable).resolve())
    output_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".nano-{feature}-", dir=output_dir))
    final = work.with_name(work.name[1:])
    try:
        project = work / PROJECT_NAME
        inputs = work / "inputs"
        project.mkdir()
        inputs.mkdir()
        for name, data in snapshot.items():
            (project / name).write_bytes(data)
            (inputs / name).write_bytes(data)
        manifest["devDependencies"] = selected
        candidate = (json.dumps(manifest, indent=2) + "\n").encode()
        (project / "package.json").write_bytes(candidate)
        for name in ("home", "config", "cache"):
            (work / name).mkdir()
        for name in ("user.npmrc", "global.npmrc"):
            (work / name).write_text("", encoding="utf-8")
        env = {k: v for k, v in os.environ.items()
               if not k.lower().startswith("npm_config_")
               and k not in ("NODE_OPTIONS", "NODE_PATH", "NODE_ENV")}
        env.update(HOME=str(work / "home"), XDG_CONFIG_HOME=str(work / "config"))
        command = [executable, "install", "--package-lock-only", "--offline",
                   "--ignore-scripts", "--no-audit", "--no-fund",
                   "--userconfig", str(work / "user.npmrc"),
                   "--globalconfig", str(work / "global.npmrc"),
                   "--cache", str(work / "cache")]
        version = subprocess.run([executable, "--version"], cwd=project, env=env,
                                 capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        run = subprocess.run(command, cwd=project, env=env, capture_output=True,
                             text=True, timeout=120)
        (work / "npm.stdout").write_text(run.stdout, encoding="utf-8")
        (work / "npm.stderr").write_text(run.stderr, encoding="utf-8")
        if run.returncode:
            raise ValueError(f"offline npm lock projection failed (exit {run.returncode})")
        if (project / "node_modules").exists():
            raise ValueError("unexpected node_modules during lock-only preparation")
        validate_projection(original, json.loads((project / "package-lock.json").read_bytes()), feature=feature)
        if (project / "package.json").read_bytes() != candidate:
            raise ValueError("npm changed the projected manifest")
        if read_snapshot(source, blobs=blobs) != snapshot:
            raise ValueError("source changed during preparation")
        receipt = {
            "feature": feature, "repository": BTK_REPOSITORY, "source_commit": commit,
            "checkout_head_verified": False, "source_git_blobs": blobs,
            "npm_version": version, "npm_executable": executable,
            "action": "offline official-npm lock-only preparation; no installation",
            "command_arguments": command[1:7] + [
                "--userconfig", "<private-work>/user.npmrc",
                "--globalconfig", "<private-work>/global.npmrc",
                "--cache", "<private-work>/cache"],
            "baseline_locked_package_records": len(original["packages"]) - 1,
            "candidate_locked_package_records": len(paths),
            "retained_full_records_unchanged": True, "preserved_overrides": manifest.get("overrides"),
            "npm_root_metadata_changes": {"name": PROJECT_NAME, "engines": {"node": ">=26"}},
            "projected_manifest_sha256": hashlib.sha256(candidate).hexdigest(),
            "projected_lock_sha256": hashlib.sha256((project / "package-lock.json").read_bytes()).hexdigest(),
            "installed_package_count": None, "installed_bytes": None, "installation_seconds": None,
            "dependencies_only": True, "application_source_staged": False,
            "verification_scope": "two pinned package inputs only; live tests are not selected or copied",
        }
        (work / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        if final.exists():
            raise ValueError("result destination already exists")
        work.rename(final)
        return final
    except BaseException:
        shutil.rmtree(work)
        raise


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="📁 BrowserTestKit checkout (only package.json and package-lock.json are read)")
    parser.add_argument("--output-dir", type=Path, required=True, help="📦 parent of the new private preparation directory")
    parser.add_argument("--npm", default="npm", help="🔧 npm executable")
    parser.add_argument("--feature", choices=tuple(BTK_NODE26_PROFILES), help="🧩 reviewed profile (default: chosen by the exact input blobs)")
    parser.add_argument("--dependencies-only", action="store_true", required=True,
                        help="verify/stage only package.json and package-lock.json; never copy source/tests")
    args = parser.parse_args(argv)
    try:
        feature = args.feature or select_btk_node26_profile(args.source)
        result = prepare(args.source, args.output_dir, args.npm, feature=feature, dependencies_only=True)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"nano-node: {exc}\n")
    print(result)


if __name__ == "__main__":
    main()
