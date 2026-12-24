"""Reuse a verified static guide only when its complete measured inputs match.

The cache is an optimization: unavailable identity or evidence means a normal build.
Generation and Pages validation remain owned by PSWB/BrowserTestKit and the existing
uploaded-artifact verifier. This module has no third-party runtime dependencies.
"""
import argparse
import hashlib
import html.parser
import http.client
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import tarfile
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zlib


SCHEMA = "pages-guide-cache/2"
PREFIX = "pages-guide-v2-"
SHA = re.compile(r"[0-9a-f]{40}\Z")
TOOL_FILES = (".github/workflows/reusable-pages-static.yml", "scripts/pages_guide_cache.py",
              "scripts/verify_pages_artifact.py", "scripts/pages_workflow.sh")
PNG = b"\x89PNG\r\n\x1a\n"
MAX_BYTES = 512 * 1024 * 1024
PASSIVE_ASSET_SUFFIXES = frozenset((".png", ".gif", ".jpg", ".jpeg", ".webp", ".avif", ".ico"))
_RUNTIME = '''import importlib.metadata as m, json, platform, sys
# Hosted jobs can run on different cloud kernels with the same runner image.
# Bind the user-space OS/ABI, not the host kernel's release or provider suffix.
release = platform.freedesktop_os_release() if sys.platform.startswith("linux") else {}
identity = {"system": platform.system(), "machine": platform.machine(),
            "libc": list(platform.libc_ver()),
            "os_release": {key: release[key] for key in ("ID", "VERSION_ID")} if release else {}}
if not identity["system"] or not identity["machine"] or (sys.platform.startswith("linux") and (
        not all(identity["libc"]) or not identity["os_release"] or not all(identity["os_release"].values()))):
    raise ValueError("user-space platform identity is incomplete")
rows = []
for d in m.distributions():
    direct = d.read_text("direct_url.json")
    rows.append({"name": d.metadata["Name"].lower().replace("_", "-"),
                 "version": d.version, "direct_url": json.loads(direct) if direct else None})
print(json.dumps({"python": sys.version, "platform": identity, "executable": sys.executable,
                  "packages": sorted(rows, key=lambda r: (r["name"], r["version"]))}, sort_keys=True))
'''


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def read_spec(path):
    """📜 A guide spec in docs/guide.page.toon reads through the parent's pinned Ironmate TOON reader; .json stays JSON."""
    if Path(path).suffix != ".toon":
        return read_json(path)
    import importlib.util
    spec = importlib.util.spec_from_file_location("pages_json_structure", Path(__file__).resolve().parents[1] / "vendor/json_structure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    value = module.parse_toon(Path(path).read_bytes())
    if not isinstance(value, dict):
        raise ValueError("expected a TOON object")
    return value


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(canonical(value) + b"\n")


def run(argv, *, cwd=None, timeout=60):
    return subprocess.run(argv, cwd=cwd, check=True, capture_output=True, text=True,
                          timeout=timeout).stdout.strip()


def regular(path):
    path = Path(path)
    if not stat.S_ISREG(path.lstat().st_mode) or path.is_symlink():
        raise ValueError(f"not a regular file: {path.name}")
    return path


def relative(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("expected a repository-relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.as_posix() in ("", "."):
        raise ValueError("path must stay below the repository root")
    return path.as_posix()


def inside(root, value):
    name = relative(value)
    path = root / name
    for current in (path, *path.parents):
        if current == root:
            break
        if current.is_symlink():
            raise ValueError("symlink in an input or output path")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("path escapes repository")
    return path


def source_snapshot(root, *, ignored=()):
    if run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root):
        raise ValueError("tracked checkout inputs are dirty")
    untracked = run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=root)
    if any(name and not any(name == x or name.startswith(x + "/") for x in ignored)
           for name in untracked.split("\0")):
        raise ValueError("untracked checkout inputs are not measured")
    records = run(["git", "ls-files", "--stage", "-z"], cwd=root).split("\0")
    files = {}
    for record in filter(None, records):
        metadata, name = record.split("\t", 1)
        mode, _, stage = metadata.split()
        if mode not in ("100644", "100755") or stage != "0":
            raise ValueError("symlinks, submodules and unmerged inputs are not reusable")
        path = regular(inside(root, name))
        actual_mode = "100755" if path.stat().st_mode & 0o111 else "100644"
        if actual_mode != mode:
            raise ValueError("checkout file mode differs from the Git index")
        files[name] = {"mode": mode, "sha256": digest(path)}
    if not files:
        raise ValueError("empty source inventory")
    return {"head": run(["git", "rev-parse", "HEAD"], cwd=root),
            "tree": run(["git", "rev-parse", "HEAD^{tree}"], cwd=root), "files": files}


def remote(value):
    text = str(value).strip()
    return text.startswith("//") or urlsplit(text).scheme not in ("", "data")


def check_spec(value):
    if isinstance(value, dict):
        if value.get("run") is True:
            raise ValueError("run:true publishes the current UTC date; use dependency cache only")
        for key, child in value.items():
            if key in ("src", "srcset", "icon", "favicon", "poster") and isinstance(child, str):
                if any(remote(part.split()[0]) for part in child.split(",") if part.strip()):
                    raise ValueError("external guide resources are not measured")
            if key in ("html", "raw_html") and isinstance(child, str) and "<" in child:
                raise ValueError("raw guide HTML requires fresh validation")
            check_spec(child)
    elif isinstance(value, list):
        for child in value:
            check_spec(child)


def source_inputs(root, inputs, snapshot):
    files = snapshot["files"]
    for key in ("guide_page", "guide_features_config"):
        if inputs.get(key) and relative(inputs[key]) not in files:
            raise ValueError(f"{key} must be tracked")
    for name in inputs.get("guide_features", "").split():
        if name != "-" and relative(name) not in files:
            raise ValueError("guide feature input is not tracked")
    for pair in inputs.get("guide_assets", "").split():
        name, sep, target = pair.partition("=")
        if not sep:
            raise ValueError("invalid guide asset mapping")
        relative(target)
        source = inside(root, name)
        directory = source.is_dir()
        paths = source.rglob("*") if directory else [source]
        for path in paths:
            if path.is_symlink() or (not path.is_dir() and path.relative_to(root).as_posix() not in files):
                raise ValueError("guide assets include untracked or linked inputs")
            if not path.is_dir():
                destination = (PurePosixPath(target) / path.relative_to(source).as_posix()
                               if directory else PurePosixPath(target))
                # Arbitrary HTML, JS, CSS and SVG can resolve external state dynamically.
                # Reuse only passive raster inputs; PSWB owns the generated HTML and scripts.
                if (path.suffix.lower() not in PASSIVE_ASSET_SUFFIXES
                        or destination.suffix.lower() not in PASSIVE_ASSET_SUFFIXES):
                    raise ValueError("non-raster guide assets require fresh generation and validation")
        if not source.exists():
            raise ValueError("missing guide asset")
    artifact = relative(inputs["artifact_path"])
    inside(root, artifact)
    if PurePosixPath(artifact).parts[0] in (".git", ".github", ".pages-verifier", ".cacherecycle"):
        raise ValueError("artifact_path overlaps repository or verification metadata")
    if any(name == artifact or name.startswith(artifact + "/") for name in files):
        raise ValueError("artifact_path contains tracked inputs")
    if inputs.get("guide_dir"):
        relative(inputs["guide_dir"])


def resolve_requirement(name, requirement):
    match = re.fullmatch(r"([a-zA-Z0-9_-]+)\s*@\s*git\+(https://github\.com/myon-bioinformatics/[a-zA-Z0-9_.-]+)@([a-zA-Z0-9._/-]+)", requirement)
    if not match:
        raise ValueError(f"unrecognized {name} Git requirement")
    package, url, ref = match.groups()
    if SHA.fullmatch(ref):
        commit = ref
    else:
        lines = run(["git", "ls-remote", "--exit-code", url, "refs/heads/" + ref]).splitlines()
        if len(lines) != 1 or lines[0].split()[1] != "refs/heads/" + ref:
            raise ValueError(f"unresolved {name} reference")
        commit = lines[0].split()[0]
    if not SHA.fullmatch(commit):
        raise ValueError(f"invalid {name} commit")
    return {"package": package.lower().replace("_", "-"), "url": url, "sha": commit,
            "requirement": f"{package} @ git+{url}@{commit}"}


def prepare_runtime(requirements):
    # `uv run --with` owns a temporary environment that can disappear when uv exits.
    # Keep only this job's venv in runner temp; uv still reuses its existing Git/wheel cache.
    folder = Path(tempfile.mkdtemp(prefix="pages-guide-python-", dir=os.environ.get("RUNNER_TEMP")))
    try:
        run(["uv", "venv", "--no-project", str(folder)], timeout=300)
        executable = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        run(["uv", "pip", "install", "--python", str(executable), *requirements], timeout=300)
        if not executable.is_file():
            raise ValueError("prepared Python executable is unavailable")
        return str(executable)
    except BaseException:
        shutil.rmtree(folder)
        raise


def managed_chromium(executable):
    """Install the Chromium revision bundled with the selected Playwright release."""
    run([executable, "-m", "playwright", "install", "chromium", "--no-shell"], timeout=300)
    path = run([executable, "-c", "from playwright.sync_api import sync_playwright; "
                "p = sync_playwright().start(); print(p.chromium.executable_path); p.stop()"])
    if not Path(path).is_absolute() or not Path(path).is_file() or any(c in path for c in "\r\n"):
        raise ValueError("managed Chromium executable is unavailable")
    return path


def prepare_verification_runtime(plan_path, btk, pswb):
    measured = recorded_plan(Path(plan_path))
    manifest = measured["manifest"]
    if not measured["execution"].get("managed_chromium"):
        return (prepare_runtime(["playwright", btk, pswb]),)
    if (btk, pswb) != tuple(manifest["dependencies"][key]["requirement"] for key in ("BTK", "PSWB")):
        raise ValueError("recorded browser dependencies differ from the expected package pins")
    (version,) = [row["version"] for row in manifest["runtime"]["packages"] if row["name"] == "playwright"]
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", version):
        raise ValueError("measured Playwright release is unavailable")
    python = prepare_runtime([f"playwright=={version}", btk, pswb])
    return python, managed_chromium(python)


def measure_runtime(dependencies):
    executable = prepare_runtime(["playwright", dependencies["BTK"]["requirement"], dependencies["PSWB"]["requirement"]])
    runtime = json.loads(run([executable, "-c", _RUNTIME]))
    if not isinstance(runtime, dict) or runtime.get("executable") != executable:
        raise ValueError("runtime measurement did not use the prepared environment")
    if not isinstance(runtime, dict) or not isinstance(runtime.get("packages"), list) or not runtime["packages"] or any(
            not isinstance(row, dict) or not row.get("name") or not row.get("version") for row in runtime["packages"]):
        raise ValueError("installed package inventory is incomplete")
    if len([row for row in runtime["packages"] if row["name"] == "playwright"]) != 1:
        raise ValueError("Playwright runtime is missing or ambiguous")
    for dep in (dependencies["PSWB"], dependencies["BTK"]):
        matches = [row for row in runtime["packages"] if row["name"] == dep["package"]]
        if len(matches) != 1:
            raise ValueError("resolved package metadata is missing or ambiguous")
        direct = matches[0].get("direct_url") or {}
        if direct.get("url", "").removesuffix(".git") != dep["url"].removesuffix(".git") or direct.get("vcs_info", {}).get("commit_id") != dep["sha"]:
            raise ValueError("installed dependency differs from the resolved commit")
    if os.environ.get("GUIDE_MANAGED_CHROMIUM") == "1":
        chrome = runtime["chrome_executable"] = managed_chromium(executable)
    else:
        chrome = os.environ.get("PSWB_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        raise ValueError("installed Chrome identity is unavailable")
    runtime.update(uv=run(["uv", "--version"]), chrome=run([chrome, "--version"]),
                   image={key: os.environ.get(key, "") for key in ("ImageOS", "ImageVersion", "RUNNER_ARCH")})
    if not all(runtime["image"].values()) or not runtime.get("python") or not runtime["chrome"]:
        raise ValueError("runtime identity is incomplete")
    return runtime


def ignored_paths(root, tools, inputs):
    return [relative(inputs["artifact_path"]), ".cacherecycle", tools.relative_to(root).as_posix()]


def plan(root, tools):
    inputs = json.loads(os.environ["PAGES_INPUTS_JSON"])
    if not isinstance(inputs, dict) or not inputs.get("guide_page"):
        raise ValueError("no guide configured")
    if inputs.get("guide_cache") is False:
        raise ValueError("guide cache explicitly disabled by the caller")
    if inputs.get("build"):
        raise ValueError("custom build requires fresh execution")
    spec = read_spec(inside(root, inputs["guide_page"]))
    check_spec(spec)
    snapshot = source_snapshot(root, ignored=ignored_paths(root, tools, inputs))
    source_inputs(root, inputs, snapshot)
    tool_sha = os.environ["PAGES_WORKFLOW_SHA"]
    if not SHA.fullmatch(tool_sha) or run(["git", "rev-parse", "HEAD"], cwd=tools) != tool_sha:
        raise ValueError("workflow checkout identity is not exact")
    code = {name: digest(regular(inside(tools, name))) for name in TOOL_FILES}
    dependencies = {name: resolve_requirement(name, os.environ[name]) for name in ("PSWB", "BTK")}
    # ♻️ CCCC (main) counts only where guide_brand reads its store: the checked-out commit and bytes.
    own_store = os.environ["GITHUB_REPOSITORY"] == "myon-bioinformatics/CaChereCyCle"
    used = bool(inputs.get("guide_brand"))
    dependencies["CCCC"] = {"sha": snapshot["head"] if own_store else None, "used": used}
    if used and not own_store:
        store_snapshot = source_snapshot(root / ".cacherecycle")
        if not SHA.fullmatch(store_snapshot["head"] or ""):
            raise ValueError("CCCC identity is incomplete")
        dependencies["CCCC"].update(sha=store_snapshot["head"], source=store_snapshot)
    runtime = measure_runtime(dependencies)
    executable = runtime.pop("executable")
    chrome_executable = runtime.pop("chrome_executable", None)
    if not isinstance(executable, str) or "\n" in executable or "\r" in executable or not Path(executable).is_absolute() or not Path(executable).is_file():
        raise ValueError("measured Python executable is unavailable")
    if source_snapshot(root, ignored=ignored_paths(root, tools, inputs)) != snapshot:
        raise ValueError("checkout inputs changed during planning")
    if {name: digest(regular(inside(tools, name))) for name in TOOL_FILES} != code:
        raise ValueError("verifier inputs changed during planning")
    if dependencies["CCCC"].get("source") is not None and source_snapshot(root / ".cacherecycle") != dependencies["CCCC"]["source"]:
        raise ValueError("CCCC inputs changed during planning")
    features = inputs.get("guide_features", "")
    dynamic = bool(inputs.get("guide_features_config") or features and features != "-")
    if not features and not inputs.get("guide_features_config"):
        # Let the installed generator choose its implicit module; do not execute that module here.
        auto = run([executable, "-P", "-c", "import sys; from pysaiyanweboo import feature_modules; "
                    "print(int(bool(feature_modules(sys.argv[1]))))",
                    os.environ["GITHUB_REPOSITORY"].rsplit("/", 1)[-1]], cwd=root)
        if auto not in ("0", "1"):
            raise ValueError("implicit feature sources could not be resolved")
        dynamic = auto == "1"
    manifest = {"schema": SCHEMA, "requires_generation": dynamic, "inputs": inputs, "source": snapshot,
                "repository": os.environ["GITHUB_REPOSITORY"], "tools": code,
                "workflow_repository": os.environ["PAGES_WORKFLOW_REPOSITORY"],
                "dependencies": dependencies, "runtime": runtime}
    return {"schema": SCHEMA, "eligible": True, "reason": "complete input identity", "manifest": manifest,
            "key": PREFIX + hashlib.sha256(canonical(manifest)).hexdigest(),
            "execution": {"python": executable, **({"managed_chromium": chrome_executable} if chrome_executable else {})},
            "provenance": {"workflow_sha": tool_sha, "run_id": os.environ.get("GITHUB_RUN_ID", ""),
                           "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "")}}


def valid_plan(value):
    if not isinstance(value, dict) or value.get("schema") != SCHEMA or value.get("eligible") is not True:
        raise ValueError("no eligible measured plan")
    if not isinstance(value.get("manifest"), dict):
        raise ValueError("input manifest must be an object")
    expected = PREFIX + hashlib.sha256(canonical(value["manifest"])).hexdigest()
    if value.get("key") != expected or value["manifest"].get("schema") != SCHEMA:
        raise ValueError("input identity does not match the plan")
    return value


class Resources(html.parser.HTMLParser):
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        for key in ("src", "srcset", "poster"):
            if key in values and any(remote(x.split()[0]) for x in (values[key] or "").split(",") if x.strip()):
                raise ValueError("published external resources require fresh validation")
        if tag == "link" and values.get("href") and remote(values["href"]):
            rel = set((values.get("rel") or "").lower().split())
            if rel - {"canonical", "alternate", "author", "license", "help"}:
                raise ValueError("published external link resources require fresh validation")
        if tag == "base" and values.get("href") and remote(values["href"]):
            raise ValueError("external base URL changes resource identity")
        keys = ("data",) if tag == "object" else ("href", "xlink:href") if tag in ("image", "use") else ()
        if any(values.get(key) and remote(values[key]) for key in keys):
            raise ValueError("published external object or SVG resources require fresh validation")
        if values.get("srcdoc"):
            Resources().feed(values["srcdoc"])

    handle_startendtag = handle_starttag


def check_resource_text(name, data):
    if not name.endswith((".html", ".htm", ".css", ".js", ".mjs")):
        return
    text = data.decode("utf-8")
    if name.endswith((".html", ".htm")):
        Resources().feed(text)
    patterns = (r"url\(\s*['\"]?([^'\")\s]+)", r"@import\s+['\"]([^'\"]+)",
                r"(?:fetch|import)\s*\(\s*['\"]([^'\"]+)", r"\b(?:from|import)\s+['\"]([^'\"]+)")
    scanned = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    if any(remote(value) for pattern in patterns for value in re.findall(pattern, scanned, flags=re.I)):
        raise ValueError("published external CSS/JS resources require fresh validation")


def archive_inventory(archive):
    regular(archive)
    inventory, total = {}, 0
    with tarfile.open(archive, "r:*") as bundle:
        for member in bundle.getmembers():
            name = member.name.removeprefix("./")
            if member.isdir() and name in ("", "."):
                continue
            if name != relative(name) or name in inventory or not (member.isfile() or member.isdir()):
                raise ValueError("unsafe or duplicate cached archive member")
            if member.isdir():
                continue
            if member.size < 0:
                raise ValueError("negative archive member size")
            total += member.size
            if total > MAX_BYTES or len(inventory) >= 100000:
                raise ValueError("cached archive exceeds bounds")
            data = bundle.extractfile(member).read()
            check_resource_text(name.lower(), data)
            inventory[name] = {"sha256": hashlib.sha256(data).hexdigest(), "mode": member.mode & 0o777}
    if not inventory or not any(name.endswith((".html", ".htm")) for name in inventory):
        raise ValueError("cache does not contain a complete site")
    for name in inventory:
        if any(parent.as_posix() in inventory for parent in PurePosixPath(name).parents):
            raise ValueError("archive file is also a directory")
    return inventory


def directory_hashes(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("missing evidence directory")
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("linked cache evidence")
        if not path.is_dir():
            files[path.relative_to(folder).as_posix()] = digest(regular(path))
    return files


def overlay_evidence(folder):
    files = directory_hashes(folder)
    report = regular(folder / "overlay.md").read_text(encoding="utf-8")
    lines = [line.strip() for line in report.splitlines() if line.strip()]
    if len(lines) != 2 or not lines[0].startswith("## 🧪 型 × 最終公開物:") or lines[1] != "✅ 重なる":
        raise ValueError("overlay is failed, incomplete or unmeasured")
    for width in (360, 1280):
        raw = regular(folder / f"overlay-{width}.png").read_bytes()
        if len(raw) < 33 or raw[:8] != PNG or raw[12:16] != b"IHDR" or struct.unpack(">II", raw[16:24]) != (width, 800):
            raise ValueError("overlay capture dimensions are missing or invalid")
        channels = {2: 3, 6: 4}.get(raw[25])
        if raw[8:12] != b"\0\0\0\r" or raw[24] != 8 or channels is None or raw[26:29] != b"\0\0\0":
            raise ValueError("unsupported overlay PNG format")
        at, kinds, compressed = 8, [], bytearray()
        while at + 12 <= len(raw):
            size = struct.unpack(">I", raw[at:at + 4])[0]
            kind, data = raw[at + 4:at + 8], raw[at + 8:at + 8 + size]
            crc = raw[at + 8 + size:at + 12 + size]
            if len(data) != size or len(crc) != 4 or zlib.crc32(kind + data) != struct.unpack(">I", crc)[0]:
                raise ValueError("overlay PNG is truncated or corrupt")
            kinds.append(kind)
            if kind == b"IDAT":
                compressed.extend(data)
            at += size + 12
            if kind == b"IEND":
                break
        if at != len(raw) or not kinds or kinds[0] != b"IHDR" or kinds[-1] != b"IEND" or not compressed:
            raise ValueError("overlay PNG is incomplete")
        try:
            decoder = zlib.decompressobj()
            expected = 800 * (1 + width * channels)
            decoded = decoder.decompress(compressed, expected + 1)
            if len(decoded) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise ValueError("overlay PNG pixels are incomplete")
        except zlib.error as exc:
            raise ValueError("overlay PNG pixels are invalid") from exc
    return files


def inspection_evidence(report, archive, measured):
    overlay = report.get("guide_overlay") or {}
    guide_dir = measured["manifest"]["inputs"].get("guide_dir", "")
    # A GitHub-hosted build and verify job may run different ImageVersion
    # releases. Never call that exact match. A cross-image proof is accepted
    # only when the verifier attests matching Python/packages/platform/Chrome,
    # uv, ImageOS and architecture, and records the different image version.
    expected_image = measured["manifest"]["runtime"]["image"]
    actual_image = report.get("verification_image")
    cross_image = (
        report.get("runtime_matches_plan") is False
        and report.get("runtime_compatible_with_plan") is True
        and report.get("runtime_verification") == "cross-image-checked"
        and type(actual_image) is dict
        and set(actual_image) == {"ImageOS", "ImageVersion", "RUNNER_ARCH"}
        and actual_image["ImageOS"] == expected_image["ImageOS"]
        and actual_image["RUNNER_ARCH"] == expected_image["RUNNER_ARCH"]
        and isinstance(actual_image["ImageVersion"], str)
        and bool(actual_image["ImageVersion"])
        and actual_image["ImageVersion"] != expected_image["ImageVersion"]
    )
    if (report.get("browser_status") != "success"
            or not (report.get("runtime_matches_plan") is True or cross_image)
            or overlay.get("status") != "success" or overlay.get("finding_count") != 0
            or overlay.get("findings") != [] or overlay.get("guide") != (PurePosixPath(guide_dir) / "index.html").as_posix()
            or report.get("pswb_commit") != measured["manifest"]["dependencies"]["PSWB"]["sha"]):
        raise ValueError("missing successful browser inspection of this final guide and runtime")
    if report.get("schema") != "pages-artifact-inspection/1" or report.get("status") != "success" or type(report.get("error_count")) is not int or report["error_count"] != 0 or report.get("errors") != []:
        raise ValueError("uploaded artifact inspection did not succeed")
    if any(type(report.get(key)) is not int or report[key] <= 0 for key in ("files", "html", "bytes")):
        raise ValueError("inspection did not measure the site")
    if report.get("head_sha") != measured["manifest"]["source"]["head"] or report.get("artifact_sha256") != digest(archive):
        raise ValueError("inspection is not bound to this source and archive")
    if not str(report.get("run_id", "")).isdigit() or not report.get("artifact_name"):
        raise ValueError("inspection provenance is incomplete")
    provenance = measured.get("provenance", {})
    if not isinstance(provenance, dict) or str(report["run_id"]) != provenance.get("run_id") or report["artifact_name"] != "github-pages-" + provenance.get("run_attempt", ""):
        raise ValueError("inspection and generation come from different runs or attempts")


def recorded_plan(path):
    measured = valid_plan(read_json(regular(path)))
    seconds = measured.get("generation_seconds")
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 <= seconds <= 3600:
        raise ValueError("generation timing evidence is incomplete")
    return measured


def current_inputs(root, measured, *, extra_ignored=()):
    inputs = measured["manifest"]["inputs"]
    tools = root / ".pages-verifier"
    if source_snapshot(root, ignored=ignored_paths(root, tools, inputs) + list(extra_ignored)) != measured["manifest"]["source"]:
        raise ValueError("measured checkout inputs changed")
    if {name: digest(regular(inside(tools, name))) for name in TOOL_FILES} != measured["manifest"]["tools"]:
        raise ValueError("measured verifier inputs changed")
    store = measured["manifest"]["dependencies"]["CCCC"].get("source")
    if store is not None and source_snapshot(root / ".cacherecycle") != store:
        raise ValueError("measured CCCC inputs changed")


def generation_runtime(measured):
    executable = measured["execution"]["python"]
    current = json.loads(run([executable, "-c", _RUNTIME]))
    expected = measured["manifest"]["runtime"]
    for key in ("executable", "python", "platform", "packages"):
        wanted = executable if key == "executable" else expected[key]
        if not isinstance(current, dict) or current.get(key) != wanted:
            raise ValueError(f"generation changed the measured Python environment ({key})")
    chrome = os.environ.get("PSWB_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome or run([chrome, "--version"]) != expected["chrome"]:
        raise ValueError("generation changed the measured Chrome environment")


def record(plan_path, overlay, root):
    measured = valid_plan(read_json(plan_path))
    current_inputs(root, measured)
    generation_runtime(measured)
    started = int(os.environ["GUIDE_BUILD_STARTED_NS"])
    seconds = (time.time_ns() - started) / 1e9
    if not 0 <= seconds <= 3600:
        raise ValueError("generation duration is unavailable")
    measured["generation_seconds"] = round(seconds, 6)
    write_json(overlay / "cache-plan.json", measured)
    return {"recorded": True, "key": measured["key"], "generation_seconds": seconds,
            "reason": "generation inputs confirmed"}


def save(archive, inspection, overlay, cache):
    measured = recorded_plan(overlay / "cache-plan.json")
    files = overlay_evidence(overlay)
    report = read_json(regular(inspection))
    inspection_evidence(report, archive, measured)
    inventory = archive_inventory(archive)
    receipt = {"schema": SCHEMA, "key": measured["key"], "manifest": measured["manifest"],
               "archive_sha256": digest(archive), "inspection_sha256": digest(inspection),
               "overlay": files, "inventory": inventory}
    cache.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="guide-save-", dir=cache.parent) as directory:
        staged = Path(directory) / "bundle"
        staged.mkdir()
        shutil.copy2(archive, staged / "artifact.tar")
        shutil.copy2(inspection, staged / "inspection.json")
        shutil.copytree(overlay, staged / "overlay")
        write_json(staged / "receipt.json", receipt)
        if cache.exists():
            if cache.is_symlink():
                raise ValueError("linked cache destination")
            shutil.rmtree(cache)
        shutil.move(staged, cache)
    return {"saved": True, "key": measured["key"], "inventory_sha": hashlib.sha256(canonical(inventory)).hexdigest(), "reason": "complete verified artifact and evidence"}


def restore(plan_path, cache, root, overlay, bundle_key=None):
    destination = overlay.resolve()
    for protected in (root.resolve(), cache.resolve()):
        if destination.is_relative_to(protected) or protected.is_relative_to(destination):
            raise ValueError("overlay destination overlaps workspace or input cache")
    measured = valid_plan(read_json(plan_path))
    target = inside(root, measured["manifest"]["inputs"]["artifact_path"])
    site, stored = target.resolve(), cache.resolve()
    if site.is_relative_to(stored) or stored.is_relative_to(site):
        raise ValueError("site destination overlaps input cache")
    expected = {"artifact.tar", "inspection.json", "receipt.json", "overlay"}
    if cache.is_symlink() or {path.name for path in cache.iterdir()} != expected:
        raise ValueError("cache bundle is incomplete or has unexpected files")
    receipt = read_json(regular(cache / "receipt.json"))
    if receipt.get("schema") != SCHEMA or receipt.get("key") != measured["key"] or receipt.get("manifest") != measured["manifest"]:
        raise ValueError("cached input identity differs")
    archive, inspection = cache / "artifact.tar", cache / "inspection.json"
    if digest(regular(archive)) != receipt["archive_sha256"] or digest(regular(inspection)) != receipt["inspection_sha256"]:
        raise ValueError("cached artifact or inspection hash differs")
    if overlay_evidence(cache / "overlay") != receipt["overlay"]:
        raise ValueError("cached browser evidence hash differs")
    old = recorded_plan(cache / "overlay/cache-plan.json")
    if old["key"] != measured["key"] or old["manifest"] != measured["manifest"]:
        raise ValueError("browser evidence is bound to different inputs")
    report = read_json(inspection)
    inspection_evidence(report, archive, old)
    inventory = archive_inventory(archive)
    if inventory != receipt["inventory"]:
        raise ValueError("cached site inventory differs")
    inputs = measured["manifest"]["inputs"]
    current_inputs(root, measured)
    source_inputs(root, inputs, measured["manifest"]["source"])
    proof = {"inventory_sha": hashlib.sha256(canonical(inventory)).hexdigest(),
             "previous_run_id": report["run_id"], "previous_generation_seconds": old["generation_seconds"],
             "pswb_commit": measured["manifest"]["dependencies"]["PSWB"]["sha"]}
    if bundle_key is not None:
        attempt = report.get("verification_attempt", "")
        expected = f"{measured['key']}-site-{proof['inventory_sha']}-{report['run_id']}-{attempt}"
        if bundle_key != expected:
            raise ValueError("cached inventory or verifying attempt differs from the last deployment receipt")
    if measured["manifest"]["requires_generation"]:
        return {**proof, "hit": False, "reason": "execute feature discovery before comparing final files"}
    if (target.exists() and not target.is_dir()) or overlay.is_symlink() or (overlay.exists() and not overlay.is_dir()):
        raise ValueError("restore destinations must be ordinary directories")
    if target.resolve().is_relative_to(overlay.resolve()) or overlay.resolve().is_relative_to(target.resolve()):
        raise ValueError("site and evidence destinations must not overlap")
    overlay.parent.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="guide-restore-", dir=target.parent) as directory:
        staged = Path(directory) / "site"
        staged.mkdir()
        staged_overlay = Path(directory) / "overlay"
        shutil.copytree(cache / "overlay", staged_overlay)
        if directory_hashes(staged_overlay) != receipt["overlay"]:
            raise ValueError("browser evidence changed during restore")
        restored = set()
        with tarfile.open(archive, "r:*") as bundle:
            for member in bundle.getmembers():
                if member.isfile():
                    name = member.name.removeprefix("./")
                    if name not in inventory or name in restored:
                        raise ValueError("archive changed during restore")
                    path = inside(staged, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("wb") as stream, bundle.extractfile(member) as source:
                        shutil.copyfileobj(source, stream)
                    if digest(path) != inventory[name]["sha256"] or member.mode & 0o777 != inventory[name]["mode"]:
                        raise ValueError("archive bytes changed during restore")
                    path.chmod(member.mode & 0o777)
                    restored.add(name)
                elif not member.isdir():
                    raise ValueError("unsafe archive changed during restore")
        if restored != set(inventory) or digest(archive) != receipt["archive_sha256"]:
            raise ValueError("archive identity changed during restore")
        if overlay.is_symlink():
            raise ValueError("linked overlay destination")
        # Recheck just before replacement; a cache optimization never removes inputs.
        source_inputs(root, inputs, measured["manifest"]["source"])
        current_inputs(root, measured, extra_ignored=[Path(directory).relative_to(root).as_posix()])
        if target.exists():
            shutil.rmtree(target)
        shutil.move(staged, target)
        if overlay.exists():
            shutil.rmtree(overlay)
        shutil.move(staged_overlay, overlay)
    return {**proof, "hit": True, "reason": "exact verified artifact reused; browser was not rerun",
            "previous_workflow_sha": old.get("provenance", {}).get("workflow_sha", "")}



def observe(inspection, env):
    """Describe this scheduled verification without claiming an inter-run speedup.

    Observation is never a substitute for archive verification or browser evidence.
    Missing or malformed inspection data produces an explicit unverified row.
    """
    try:
        report = read_json(regular(inspection))
    except (OSError, ValueError):
        report = {}

    verified_report = report.get("schema") == "pages-artifact-inspection/1" and report.get("status") == "success"

    def elapsed(key):
        try:
            raw = env.get(key, report.get("overlay_seconds", "") if key == "OVERLAY_SECONDS" and verified_report else "")
            if raw == "":
                return None
            value = float(raw)
            if not math.isfinite(value) or not 0 <= value <= 3600:
                return None
            return value
        except (TypeError, ValueError):
            return None

    generation_restored = env.get("GUIDE_REUSED") == "true"
    inventory_matched = env.get("FINAL_MATCH") == "true"
    browser_reused = (inventory_matched and report.get("browser_status") == "reused"
                      and str(report.get("browser_source_run", "")).isdigit())
    verified = (report.get("schema") == "pages-artifact-inspection/1"
                and report.get("status") == "success"
                and type(report.get("error_count")) is int and report["error_count"] == 0
                and report.get("errors") == []
                and (report.get("overlay_seconds") is None or elapsed("OVERLAY_SECONDS") is not None)
                and (report.get("browser_status") == "success" or browser_reused))
    if generation_restored and browser_reused:
        mode = "site-and-browser-reused"
    elif generation_restored:
        mode = "site-restored-browser-rechecked"
    elif browser_reused:
        mode = "generated-browser-reused"
    else:
        mode = "generated-browser-checked"
    return {
        "schema": "pages-guide-cache-observation/1",
        "scope": "one scheduled run; no cross-run time savings implied",
        "repository": env.get("GITHUB_REPOSITORY", ""),
        "run_id": env.get("GITHUB_RUN_ID", ""),
        "run_attempt": env.get("GITHUB_RUN_ATTEMPT", ""),
        "head_sha": env.get("GITHUB_SHA", ""),
        "artifact_name": env.get("PAGES_ARTIFACT_NAME", ""),
        "verification": "verified" if verified else "incomplete",
        "browser_status": report.get("browser_status", "missing"),
        "mode": mode if verified else "unverified",
        "cache": {
            "generation_restored": generation_restored,
            "final_inventory_matched": inventory_matched,
            "browser_evidence_reused": browser_reused,
            "bundle_saved": env.get("BUNDLE_SAVED") == "true",
            "plan_reason": env.get("PLAN_REASON", ""),
            "restore_reason": env.get("RESTORE_REASON", ""),
        },
        "seconds": {
            "plan": elapsed("PLAN_SECONDS"),
            "generation": elapsed("GENERATION_SECONDS"),
            "restore": elapsed("RESTORE_SECONDS"),
            "final_inventory_compare": elapsed("COMPARE_SECONDS"),
            "final_browser_overlay": elapsed("OVERLAY_SECONDS"),
        },
    }


def observe_summary(value, destination):
    """Write a compact step summary; artifact JSON retains unknown timings as null."""
    seconds = value["seconds"]
    with Path(destination).open("a", encoding="utf-8") as output:
        print("\n## Weekly guide cache observation\n", file=output)
        print(f"Status: `{value['verification']}`; mode: `{value['mode']}`.", file=output)
        print("| Phase | Seconds |\n| --- | ---: |", file=output)
        for name, elapsed in seconds.items():
            print(f"| {name} | {elapsed:.3f} |" if elapsed is not None else f"| {name} | unmeasured |", file=output)
        print("\nThese are phase timings, not complete CI or inter-run savings. "
              "Compare build, verify and deploy job durations across actual scheduled runs "
              "before claiming a total reduction.\n", file=output)


def public_deployment_request(repository, path):
    url = f"https://api.github.com/repos/{repository}/{path}"
    request = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "weekly-pages-guide"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def latest_publication(repository, head, fetch=public_deployment_request):
    """Select only the current successful Pages deployment. A rollback must not revive an older key."""
    deployments = fetch(repository, "deployments?environment=github-pages&per_page=1")
    if not deployments:
        return ""
    deployed = deployments[0]
    if (deployed["environment"] != "github-pages" or deployed["sha"] != head
            or type(deployed["id"]) is not int):
        return ""
    statuses = fetch(repository, f"deployments/{deployed['id']}/statuses?per_page=1")
    if not statuses or statuses[0]["state"] != "success":
        return ""
    match = re.fullmatch(re.escape(f"https://github.com/{repository}/actions/runs/") +
                         r"([1-9][0-9]*)/job/([1-9][0-9]*)", statuses[0].get("log_url", ""))
    if not match:
        return ""
    run_id, job_id = map(int, match.groups())
    job = fetch(repository, f"actions/jobs/{job_id}")
    attempt = job.get("run_attempt")
    if (job["id"] != job_id or job["run_id"] != run_id or job["head_sha"] != head
            or job["conclusion"] != "success" or type(attempt) is not int or attempt < 1):
        return ""
    return f"guide-published-v2-{run_id}-{attempt}"


def published_bundle(path, input_key):
    value = regular(path).read_text(encoding="ascii").strip()
    if not re.fullmatch(re.escape(input_key) + r"-site-[0-9a-f]{64}-[1-9][0-9]*-[1-9][0-9]*", value):
        raise ValueError("latest publication does not attest to these inputs")
    return value


def outputs(values):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            for key, value in values.items():
                text = str(value).lower() if isinstance(value, bool) else str(value)
                stream.write(f"{key}={text.replace(chr(10), ' ').replace(chr(13), ' ')}\n")
    print(json.dumps(values, ensure_ascii=False, sort_keys=True))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("plan")
    p.add_argument("--workspace", type=Path, required=True)
    p.add_argument("--tool-root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = commands.add_parser("observe")
    p.add_argument("--inspection", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    commands.add_parser("previous")
    p = commands.add_parser("published")
    p.add_argument("--receipt", type=Path, required=True)
    p.add_argument("--input-key", required=True)
    p = commands.add_parser("compare")
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--inventory-sha", required=True)
    p.add_argument("--plan", type=Path)
    p.add_argument("--input-key")
    for name in ("restore", "record", "save"):
        p = commands.add_parser(name)
        p.add_argument("--overlay", "--generation-dir", dest="overlay", type=Path, required=True)
        if name == "restore":
            p.add_argument("--bundle-key")
        if name != "save":
            p.add_argument("--plan", type=Path, required=True)
            p.add_argument("--workspace", type=Path, default=Path.cwd())
        if name != "record":
            p.add_argument("--cache", type=Path, required=True)
        if name == "save":
            p.add_argument("--archive", type=Path, required=True)
            p.add_argument("--inspection", type=Path, required=True)
    args = parser.parse_args(argv)
    started = time.monotonic()
    fallback = {"observe": {"verification": "incomplete"}, "previous": {"publication": ""}, "published": {"bundle": ""}, "compare": {"match": False}, "plan": {"eligible": False, "key": ""}, "restore": {"hit": False},
                "record": {"recorded": False}, "save": {"saved": False}}[args.command]
    try:
        if args.command == "observe":
            result = observe(args.inspection, os.environ)
            write_json(args.output, result)
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                observe_summary(result, os.environ["GITHUB_STEP_SUMMARY"])
        elif args.command == "previous":
            result = {"publication": latest_publication(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"])}
        elif args.command == "published":
            result = {"bundle": published_bundle(args.receipt, args.input_key)}
        elif args.command == "compare":
            if args.plan is not None or args.input_key is not None:
                if args.plan is None or not args.input_key:
                    raise ValueError("fresh generation comparison requires its plan and input key")
                measured = recorded_plan(args.plan)
                provenance = measured["provenance"]
                if (measured["key"] != args.input_key
                        or provenance["run_id"] != os.environ["GITHUB_RUN_ID"]
                        or "github-pages-" + provenance["run_attempt"] != os.environ["PAGES_ARTIFACT_NAME"]):
                    raise ValueError("generation evidence does not identify this build and its inputs")
            actual = hashlib.sha256(canonical(archive_inventory(args.archive))).hexdigest()
            result = {"match": actual == args.inventory_sha, "inventory_sha": actual}
        elif args.command == "plan":
            result = plan(args.workspace.resolve(), args.tool_root.resolve())
            write_json(args.output, result)
            if os.environ.get("GITHUB_ENV"):
                with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as stream:
                    for name in ("PSWB", "BTK"):
                        stream.write(f"{name}={result['manifest']['dependencies'][name]['requirement']}\n")
                    stream.write(f"GUIDE_PYTHON={result['execution']['python']}\n")
                    if chrome := result["execution"].get("managed_chromium"):
                        stream.write(f"PSWB_CHROME={chrome}\n")
            result = {"btk": result["manifest"]["dependencies"]["BTK"]["requirement"],
                      **{key: result[key] for key in ("eligible", "key", "reason")}}
        elif args.command == "record":
            (args.overlay / "cache-plan.json").unlink(missing_ok=True)
            result = record(args.plan, args.overlay, args.workspace.resolve())
        elif args.command == "save":
            result = save(args.archive, args.inspection, args.overlay, args.cache)
        else:
            result = restore(args.plan, args.cache, args.workspace.resolve(), args.overlay, args.bundle_key)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, http.client.HTTPException, subprocess.SubprocessError, tarfile.TarError) as exc:
        # Cache failure never substitutes for the normal generation/validation path.
        result = {**fallback, "reason": f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else 'unavailable evidence'}"}
        if args.command == "plan":
            write_json(args.output, {"schema": SCHEMA, **result})
    result[args.command + "_seconds"] = round(time.monotonic() - started, 6)
    outputs(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
