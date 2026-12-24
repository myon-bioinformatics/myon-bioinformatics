"""Behavioral regression coverage for conservative guide artifact reuse."""
import copy
import base64
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import zlib
import zipfile

import pytest

from scripts import pages_guide_cache as cache


def runtime_platform():
    return {"system": "Linux", "machine": "x86_64", "libc": ["glibc", "2.43"],
            "os_release": {"ID": "ubuntu", "VERSION_ID": "26.04"}}


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(root, message="fixture"):
    git(root, "add", "-A")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "--allow-empty", "-qm", message)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    (root / ".gitignore").write_text("_site/\n__pycache__/\n")
    cache.write_json(root / "guide.json", {"schema": "pswb-page/1", "title": "Fixture", "blocks": []})
    (root / "app.py").write_text("from helper import text\n")
    (root / "helper.py").write_text("text = 'measured import'\n")
    (root / "assets").mkdir()
    (root / "assets/icon.png").write_bytes(png(8, 8))
    commit(root)
    tools = root / ".pages-verifier"
    tools.mkdir()
    git(tools, "init", "-q")
    for name in cache.TOOL_FILES:
        path = tools / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name + "\n")
    tool_sha = commit(tools)
    cccc = root / ".cacherecycle"
    cccc.mkdir()
    git(cccc, "init", "-q")
    (cccc / "cacherecycle.py").write_text("# fixture transformer\n")
    (cccc / "store.jsonl").write_text("{}\n")
    cccc_sha = commit(cccc)
    env = {
        "PAGES_INPUTS_JSON": json.dumps({"guide_page": "guide.json", "guide_assets": "assets=assets",
                                         "guide_features": "-", "guide_brand": "Fixture", "guide_dir": "",
                                         "guide_features_config": "", "artifact_path": "_site", "build": ""}),
        "PAGES_WORKFLOW_SHA": tool_sha, "PAGES_WORKFLOW_REPOSITORY": "myon-bioinformatics/myon-bioinformatics",
        "GITHUB_REPOSITORY": "myon-bioinformatics/Fixture", "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
        "PSWB": "pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@" + "a" * 40,
        "BTK": "browsertestkit @ git+https://github.com/myon-bioinformatics/BrowserTestKit@" + "b" * 40,
        "GUIDE_BUILD_STARTED_NS": str(time.time_ns()),
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("GITHUB_ENV", raising=False)
    runtime = {"python": "3.15.0", "uv": "uv 0.10.0", "chrome": "Chrome 145.0", "platform": runtime_platform(),
               "executable": sys.executable,
               "packages": [{"name": "playwright", "version": "1.60.0", "direct_url": None}],
               "image": {"ImageOS": "ubuntu26", "ImageVersion": "20261130", "RUNNER_ARCH": "X64"}}
    monkeypatch.setattr(cache, "measure_runtime", lambda deps: copy.deepcopy(runtime))
    monkeypatch.setattr(cache, "generation_runtime", lambda measured: None)
    return root, tools, runtime


def change_inputs(monkeypatch, **changes):
    inputs = json.loads(os.environ["PAGES_INPUTS_JSON"])
    inputs.update(changes)
    monkeypatch.setenv("PAGES_INPUTS_JSON", json.dumps(inputs))


def png(width, height, *, pixels=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (cache.PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" * ((width * 4 + 1) * height) if pixels is None else pixels)) + chunk(b"IEND", b""))


def make_archive(path, files=None, special=None):
    files = files or {"./index.html": b'<a href="https://example.org/">Reference</a><img src="assets/icon.png">',
                      "./assets/icon.png": b"fixture bytes", "./guide.page.json": b"{}"}
    with tarfile.open(path, "w") as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o644
            archive.addfile(member, io.BytesIO(data))
        if special is not None:
            archive.addfile(special)
    return path


@pytest.fixture
def bundle(checkout, tmp_path, request, monkeypatch):
    if getattr(request, "param", None) == "features":
        change_inputs(monkeypatch, guide_features="app.py")
    elif getattr(request, "param", None) == "nested-output":
        change_inputs(monkeypatch, artifact_path="_site/site")
    root, tools, _ = checkout
    measured = cache.plan(root, tools)
    plan = tmp_path / "plan.json"
    cache.write_json(plan, measured)
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    (overlay / "overlay.md").write_text("## 🧪 型 × 最終公開物: Fixture\n\n✅ 重なる\n")
    for width in (360, 1280):
        (overlay / f"overlay-{width}.png").write_bytes(png(width, 800))
    cache.record(plan, overlay, root)
    archive = make_archive(tmp_path / "artifact.tar")
    report = tmp_path / "inspection.json"
    cache.write_json(report, {"schema": "pages-artifact-inspection/1", "status": "success", "error_count": 0,
                             "errors": [], "head_sha": measured["manifest"]["source"]["head"],
                             "artifact_sha256": cache.digest(archive), "verification_attempt": "2", "run_id": "123", "artifact_name": "github-pages-1",
                             "runtime_matches_plan": True, "pswb_commit": measured["manifest"]["dependencies"]["PSWB"]["sha"],
                             "browser_status": "success", "guide_overlay": {"status": "success", "guide": "index.html",
                             "findings": [], "finding_count": 0}, "files": 3, "html": 1, "bytes": 300})
    destination = tmp_path / "cache"
    assert cache.save(archive, report, overlay, destination)["saved"]
    return {"root": root, "tools": tools, "plan": plan, "overlay": overlay,
            "archive": archive, "inspection": report, "cache": destination, "tmp": tmp_path}


def test_identical_inputs_reuse_exact_artifact_without_claiming_fresh_browser(bundle):
    b = bundle
    target = b["root"] / "_site"
    target.mkdir()
    (target / "stale.txt").write_text("must be replaced")
    restored_overlay = b["tmp"] / "restored-overlay"
    result = cache.restore(b["plan"], b["cache"], b["root"], restored_overlay)
    assert result["hit"] and result["previous_run_id"] == "123"
    assert "browser was not rerun" in result["reason"]
    assert not (target / "stale.txt").exists()
    assert (target / "index.html").read_bytes().startswith(b"<a")
    assert cache.directory_hashes(restored_overlay) == cache.directory_hashes(b["overlay"])


@pytest.mark.parametrize("dependency", ["PSWB", "BTK", "CCCC"])
def test_each_dependency_commit_changes_key(checkout, monkeypatch, dependency):
    root, tools, _ = checkout
    before = cache.plan(root, tools)
    if dependency == "CCCC":
        cccc = root / ".cacherecycle"
        (cccc / "store.jsonl").write_text('{"changed":true}\n')
        commit(cccc)
    else:
        monkeypatch.setenv(dependency, os.environ[dependency][:-40] + "d" * 40)
    after = cache.plan(root, tools)
    assert after["key"] != before["key"]
    if dependency == "CCCC":
        assert after["manifest"]["dependencies"]["CCCC"]["sha"] == git(root / ".cacherecycle", "rev-parse", "HEAD").strip()


@pytest.mark.parametrize("change", ["helper", "asset_edit", "asset_add", "asset_delete", "asset_rename", "mode"])
def test_source_and_assets_have_complete_change_identity(checkout, change):
    root, tools, _ = checkout
    before = cache.plan(root, tools)
    asset = root / "assets/icon.png"
    if change == "helper":
        (root / "helper.py").write_text("text = 'changed import'\n")
    elif change == "asset_edit":
        asset.write_bytes(png(16, 8))
    elif change == "asset_add":
        (root / "assets/new.png").write_bytes(png(8, 16))
    elif change == "asset_delete":
        asset.unlink()
    elif change == "asset_rename":
        asset.rename(asset.with_name("renamed.png"))
    else:
        (root / "app.py").chmod(0o755)
    # Avoid committing the deliberately nested verifier checkout as a gitlink.
    git(root, "add", "assets", "app.py", "helper.py")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", change)
    assert cache.plan(root, tools)["key"] != before["key"]


@pytest.mark.parametrize("suffix", [".png", ".gif", ".jpg", ".jpeg", ".webp", ".avif", ".ico", ".PNG"])
def test_raster_assets_remain_eligible_in_nested_directories(checkout, suffix):
    root, tools, _ = checkout
    path = root / ("assets/nested/picture" + suffix)
    path.parent.mkdir()
    path.write_bytes(b"tracked raster fixture")
    git(root, "add", "assets")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "raster asset")
    assert cache.plan(root, tools)["eligible"] is True


@pytest.mark.parametrize("name,mapping,body", [
    ("assets/nested/app.js", "assets=assets", b'const url = "https://example.org/live.json"; fetch(url);'),
    ("assets/object.html", "assets/object.html=object.html", b'<object data="https://example.org/live.svg"></object>'),
    ("assets/image.svg", "assets=assets", b'<svg><image href="https://example.org/live.svg"/></svg>'),
    ("assets/style.css", "assets=assets", br'@import "\68ttps://example.org/live.css";'),
    ("assets/data.json", "assets=data", b'{"url":"https://example.org/live.json"}'),
    ("assets/readme.txt", "assets=assets", b"unsupported asset kind"),
    ("assets/app.js", "assets/app.js=icon.png", b'const image = new Image(); image.src = remoteURL;'),
    ("assets/icon.png", "assets/icon.png=app.js", b"renamed source must not bypass the destination check"),
])
def test_non_raster_assets_fall_back_before_resolving_or_installing(checkout, monkeypatch, tmp_path, capsys,
                                                                  name, mapping, body):
    root, tools, _ = checkout
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    git(root, "add", "assets")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "custom asset")
    change_inputs(monkeypatch, guide_assets=mapping)
    def forbidden(*args, **kwargs):
        pytest.fail("non-raster input must fall back before dependency resolution or installation")
    monkeypatch.setattr(cache, "resolve_requirement", forbidden)
    monkeypatch.setattr(cache, "measure_runtime", forbidden)
    output = tmp_path / "plan.json"
    assert cache.main(["plan", "--workspace", str(root), "--tool-root", str(tools), "--output", str(output)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["eligible"] is False and result["key"] == ""
    assert "non-raster guide assets require fresh generation and validation" in result["reason"]
    assert cache.read_json(output)["eligible"] is False
    assert path.read_bytes() == body and not (root / "_site").exists()


def test_irrelevant_parent_commit_does_not_invalidate_same_code(checkout, monkeypatch):
    root, tools, _ = checkout
    before = cache.plan(root, tools)
    (tools / "child-heads.json").write_text("{}")
    monkeypatch.setenv("PAGES_WORKFLOW_SHA", commit(tools, "registry only"))
    after = cache.plan(root, tools)
    assert before["key"] == after["key"]
    assert before["provenance"]["workflow_sha"] != after["provenance"]["workflow_sha"]


@pytest.mark.parametrize("name", cache.TOOL_FILES)
def test_each_executed_parent_component_changes_key(checkout, monkeypatch, name):
    root, tools, _ = checkout
    before = cache.plan(root, tools)
    (tools / name).write_text("changed implementation\n")
    monkeypatch.setenv("PAGES_WORKFLOW_SHA", commit(tools))
    assert cache.plan(root, tools)["key"] != before["key"]


@pytest.mark.parametrize("field,value", [("guide_dir", "guide"), ("guide_features", "app.py"),
                                         ("guide_assets", "assets=other"), ("guide_brand", "Different")])
def test_workflow_inputs_invalidate_key(checkout, monkeypatch, field, value):
    root, tools, _ = checkout
    before = cache.plan(root, tools)
    change_inputs(monkeypatch, **{field: value})
    assert cache.plan(root, tools)["key"] != before["key"]


@pytest.mark.parametrize("field,value", [
    ("chrome", "Chrome 146.0"), ("python", "3.15.1"), ("uv", "uv 0.11.0"),
    ("platform", {**runtime_platform(), "machine": "aarch64"}),
    ("platform", {**runtime_platform(), "libc": ["glibc", "2.44"]}),
    ("platform", {**runtime_platform(), "os_release": {"ID": "ubuntu", "VERSION_ID": "26.10"}}),
    ("packages", [{"name": "playwright", "version": "1.61.0", "direct_url": None}]),
    ("image", {"ImageOS": "ubuntu26", "ImageVersion": "20261201", "RUNNER_ARCH": "X64"}),
])
def test_runtime_change_invalidates_key(checkout, field, value):
    root, tools, runtime = checkout
    before = cache.plan(root, tools)
    runtime[field] = value
    assert cache.plan(root, tools)["key"] != before["key"]


@pytest.mark.parametrize("case", ["opt_out", "build", "remote_image", "remote_icon", "raw_html", "dirty", "untracked", "symlink", "submodule"])
def test_incomplete_or_dynamic_input_never_produces_skip_key(checkout, monkeypatch, tmp_path, case):
    root, tools, _ = checkout
    if case == "opt_out":
        change_inputs(monkeypatch, guide_cache=False)
    elif case == "build":
        change_inputs(monkeypatch, build="python generate.py")
    elif case in ("runbook", "remote_image", "remote_icon", "raw_html"):
        spec = cache.read_json(root / "guide.json")
        additions = {"runbook": {"blocks": [{"type": "runbook", "run": True}]},
                     "remote_image": {"blocks": [{"type": "image", "src": "https://example.org/live.png"}]},
                     "remote_icon": {"icon": "//example.org/icon.png"},
                     "raw_html": {"blocks": [{"html": "<script>custom()</script>"}]}}
        spec.update(additions[case])
        cache.write_json(root / "guide.json", spec)
    elif case == "dirty":
        (root / "helper.py").write_text("changed")
    elif case == "untracked":
        (root / "unmeasured.py").write_text("not measured")
    elif case == "symlink":
        (root / "assets/icon.png").unlink()
        (root / "assets/icon.png").symlink_to(root / "helper.py")
    else:
        git(root, "update-index", "--add", "--cacheinfo", "160000," + git(root, "rev-parse", "HEAD") + ",nested")
    out = tmp_path / "unusable-plan.json"
    assert cache.main(["plan", "--workspace", str(root), "--tool-root", str(tools), "--output", str(out)]) == 0
    result = cache.read_json(out)
    assert result["eligible"] is False and result["key"] == ""


@pytest.mark.parametrize("path", [".", "../elsewhere", "/tmp/site", ".git", ".github", ".pages-verifier", ".cacherecycle", "assets"])
def test_output_path_cannot_destroy_source_or_metadata(checkout, monkeypatch, path):
    root, tools, _ = checkout
    change_inputs(monkeypatch, artifact_path=path)
    with pytest.raises(ValueError):
        cache.plan(root, tools)
    assert (root / "helper.py").is_file() and (root / ".git").is_dir()


def test_resolution_failure_and_toctou_return_normal_build(checkout, monkeypatch, tmp_path):
    root, tools, _ = checkout
    monkeypatch.setattr(cache, "measure_runtime", lambda deps: (_ for _ in ()).throw(ValueError("unresolved dependency")))
    out = tmp_path / "plan.json"
    assert cache.main(["plan", "--workspace", str(root), "--tool-root", str(tools), "--output", str(out)]) == 0
    assert cache.read_json(out)["eligible"] is False
    def changed(deps):
        (root / "helper.py").write_text("changed while resolving")
        return {"python": "3.15", "executable": sys.executable}
    monkeypatch.setattr(cache, "measure_runtime", changed)
    assert cache.main(["plan", "--workspace", str(root), "--tool-root", str(tools), "--output", str(out)]) == 0
    assert cache.read_json(out)["key"] == ""


@pytest.mark.parametrize("case", ["receipt_missing", "receipt_bad_json", "receipt_array", "receipt_null", "receipt_old_schema", "wrong_key", "tar_corrupt",
                                  "inspection_missing", "inspection_wrong_hash", "overlay_missing", "overlay_extra", "png_corrupt"])
def test_broken_cache_never_restores_partial_files(bundle, case):
    b = bundle
    c = b["cache"]
    if case == "receipt_missing":
        (c / "receipt.json").unlink()
    elif case == "receipt_bad_json":
        (c / "receipt.json").write_text("{")
    elif case in ("receipt_array", "receipt_null"):
        (c / "receipt.json").write_text("[]" if case == "receipt_array" else "null")
    elif case in ("receipt_old_schema", "wrong_key"):
        receipt = cache.read_json(c / "receipt.json")
        receipt["schema" if case == "receipt_old_schema" else "key"] = "old"
        cache.write_json(c / "receipt.json", receipt)
    elif case == "tar_corrupt":
        (c / "artifact.tar").write_bytes(b"not a tar")
    elif case == "inspection_missing":
        (c / "inspection.json").unlink()
    elif case == "inspection_wrong_hash":
        (c / "inspection.json").write_text("{}")
    elif case == "overlay_missing":
        (c / "overlay/overlay.md").unlink()
    elif case == "overlay_extra":
        (c / "overlay/unverified.txt").write_text("unexpected")
    else:
        (c / "overlay/overlay-360.png").write_bytes(b"bad")
    target = b["root"] / "_site"
    target.mkdir()
    (target / "keep.txt").write_text("existing output")
    destination = b["tmp"] / "not-restored"
    assert cache.main(["restore", "--plan", str(b["plan"]), "--cache", str(c), "--workspace", str(b["root"]), "--overlay", str(destination)]) == 0
    assert (target / "keep.txt").read_text() == "existing output"
    assert list(target.iterdir()) == [target / "keep.txt"]
    assert not destination.exists()


@pytest.mark.parametrize("case", ["failure", "missing_hash", "wrong_head", "wrong_run", "wrong_attempt", "unmeasured", "empty_metrics", "png_missing", "png_dimensions", "png_truncated", "png_empty_pixels", "findings", "no_timing"])
def test_inadequate_evidence_is_not_saved(bundle, case):
    b = bundle
    report = cache.read_json(b["inspection"])
    if case == "failure":
        report.update(status="failure", error_count=1, errors=["bad"])
    elif case == "missing_hash":
        report.pop("artifact_sha256")
    elif case == "wrong_head":
        report["head_sha"] = "0" * 40
    elif case == "wrong_run":
        report["run_id"] = "124"
    elif case == "wrong_attempt":
        report["artifact_name"] = "github-pages-2"
    elif case == "empty_metrics":
        report.pop("html")
    elif case == "unmeasured":
        (b["overlay"] / "overlay.md").write_text("## 🧪 型 × 最終公開物: Fixture\n\n- ⚠️ 重ねられない\n")
    elif case == "png_missing":
        (b["overlay"] / "overlay-1280.png").unlink()
    elif case == "png_dimensions":
        (b["overlay"] / "overlay-1280.png").write_bytes(png(1280, 792))
    elif case == "png_truncated":
        (b["overlay"] / "overlay-1280.png").write_bytes(png(1280, 800)[:33])
    elif case == "png_empty_pixels":
        (b["overlay"] / "overlay-1280.png").write_bytes(png(1280, 800, pixels=b""))
    elif case == "findings":
        (b["overlay"] / "overlay.md").write_text("## 🧪 型 × 最終公開物: Fixture\n\n✅ 重なる\n- collision\n")
    else:
        measured = cache.read_json(b["overlay"] / "cache-plan.json")
        measured.pop("generation_seconds")
        cache.write_json(b["overlay"] / "cache-plan.json", measured)
    cache.write_json(b["inspection"], report)
    destination = b["tmp"] / "never-saved"
    assert cache.main(["save", "--archive", str(b["archive"]), "--inspection", str(b["inspection"]),
                       "--overlay", str(b["overlay"]), "--cache", str(destination)]) == 0
    assert not destination.exists()


@pytest.mark.parametrize("name,body", [("index.html", b'<img src="https://example.org/live.png">'),
                                     ("index.html", b'<script src="//example.org/live.js"></script>'),
                                     ("index.html", b'<link rel="stylesheet" href="https://example.org/live.css">'),
                                     ("index.html", b'<iframe src="https://example.org/"></iframe>'),
                                     ("index.html", b'<object data="https://example.org/live.svg"></object>'),
                                     ("index.html", b'<svg><image href="https://example.org/live.svg"/></svg>'),
                                     ("index.html", b'<svg><use xlink:href="//example.org/live.svg#icon"/></svg>'),
                                     ("index.html", b'<base href="https://example.org/"><img src="local.png">'),
                                     ("style.css", b"@import 'https://example.org/live.css';"),
                                     ("style.css", b"@IMPORT /* comment */ 'https://example.org/live.css';"),
                                     ("style.css", b"a{background:URL(https://example.org/live.png)}"),
                                     ("app.js", b"import 'https://example.org/live.js';"),
                                     ("app.js", b"fetch('https://example.org/live.json')")])
def test_external_published_subresources_cannot_be_reused(tmp_path, name, body):
    archive = make_archive(tmp_path / "external.tar", {"index.html": b"<p>Guide</p>", name: body})
    with pytest.raises(ValueError, match="external"):
        cache.archive_inventory(archive)


@pytest.mark.parametrize("kind", ["escape", "absolute", "symlink", "hardlink", "fifo", "duplicate", "file_parent"])
def test_unsafe_tar_is_rejected_even_with_a_matching_receipt_hash(tmp_path, kind):
    files, special = {"index.html": b"guide"}, None
    if kind == "escape":
        files["../outside.txt"] = b"no"
    elif kind == "absolute":
        files["/outside.txt"] = b"no"
    elif kind in ("symlink", "hardlink", "fifo"):
        special = tarfile.TarInfo("bad")
        special.type = {"symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE, "fifo": tarfile.FIFOTYPE}[kind]
        special.linkname = "../../outside"
    elif kind == "duplicate":
        files["./index.html"] = b"another"
    else:
        files.update({"parent": b"file", "parent/child": b"no"})
    archive = make_archive(tmp_path / "unsafe.tar", files, special)
    with pytest.raises(ValueError):
        cache.archive_inventory(archive)


def test_changed_source_after_plan_and_after_generation_cannot_reuse(bundle):
    b = bundle
    (b["root"] / "helper.py").write_text("changed after generation")
    with pytest.raises(ValueError, match="dirty"):
        cache.restore(b["plan"], b["cache"], b["root"], b["tmp"] / "never")
    assert cache.main(["record", "--plan", str(b["plan"]), "--overlay", str(b["overlay"]), "--workspace", str(b["root"])]) == 0
    assert not (b["overlay"] / "cache-plan.json").exists()


def test_plan_resolves_main_once_and_emits_the_exact_requirement(monkeypatch):
    calls = []
    def remote_run(argv, **kwargs):
        calls.append(argv)
        return "d" * 40 + "\trefs/heads/main"
    monkeypatch.setattr(cache, "run", remote_run)
    result = cache.resolve_requirement("PSWB", "pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@main")
    assert len(calls) == 1 and result["requirement"].endswith("@" + "d" * 40)


@pytest.mark.parametrize("name", ["cacherecycle.py", "store.jsonl"])
def test_cccc_actual_checkout_must_match_measured_pin(checkout, name):
    root, tools, _ = checkout
    (root / ".cacherecycle" / name).write_text("uncommitted change")
    with pytest.raises(ValueError, match="dirty"):
        cache.plan(root, tools)


def test_cached_old_success_can_be_reused_by_a_new_run(bundle, monkeypatch):
    b = bundle
    monkeypatch.setenv("GITHUB_RUN_ID", "124")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    current = cache.plan(b["root"], b["tools"])
    assert current["key"] == cache.read_json(b["plan"])["key"]
    cache.write_json(b["plan"], current)
    result = cache.restore(b["plan"], b["cache"], b["root"], b["tmp"] / "new-overlay")
    assert result["hit"] is True and result["previous_run_id"] == "123"


def test_archive_changed_during_restore_never_escapes_staging(bundle, monkeypatch):
    b = bundle
    target = b["root"] / "_site"
    target.mkdir()
    (target / "keep.txt").write_text("existing output")
    original = cache.archive_inventory
    def changed(path):
        inventory = original(path)
        make_archive(path, {"index.html": b"changed", "../outside.txt": b"must never write"})
        return inventory
    monkeypatch.setattr(cache, "archive_inventory", changed)
    with pytest.raises(ValueError, match="changed"):
        cache.restore(b["plan"], b["cache"], b["root"], b["tmp"] / "never-overlay")
    assert (target / "keep.txt").read_text() == "existing output"
    assert not (b["root"] / "outside.txt").exists()
    assert not (b["tmp"] / "never-overlay").exists()


def test_invalid_overlay_destination_is_rejected_before_site_replacement(bundle):
    b = bundle
    target = b["root"] / "_site"
    target.mkdir()
    (target / "keep.txt").write_text("current output")
    destination = b["tmp"] / "file-not-directory"
    destination.write_text("user file")
    with pytest.raises(ValueError, match="ordinary directories"):
        cache.restore(b["plan"], b["cache"], b["root"], destination)
    assert (target / "keep.txt").read_text() == "current output"
    assert destination.read_text() == "user file"
    assert not (target / "index.html").exists()


@pytest.mark.parametrize("where", ["assets", "git", "workspace", "parent", "cache", "cached_overlay",
                                  "linked_source_parent", "linked_cache_parent"])
def test_overlay_restore_cannot_replace_source_or_input_evidence(bundle, capsys, where):
    b = bundle
    target = b["root"] / "_site"
    target.mkdir()
    (target / "keep.txt").write_text("current output")
    destinations = {"assets": b["root"] / "assets", "git": b["root"] / ".git", "workspace": b["root"],
                    "parent": b["root"].parent, "cache": b["cache"], "cached_overlay": b["cache"] / "overlay"}
    if where.startswith("linked_"):
        link = b["tmp"] / "parent-link"
        link.symlink_to(b["root"] if where == "linked_source_parent" else b["cache"], target_is_directory=True)
        destination = link / ("assets" if where == "linked_source_parent" else "overlay")
    else:
        destination = destinations[where]
    before_source, before_cache = cache.directory_hashes(b["root"]), cache.directory_hashes(b["cache"])
    assert cache.main(["restore", "--plan", str(b["plan"]), "--cache", str(b["cache"]),
                       "--workspace", str(b["root"]), "--overlay", str(destination)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["hit"] is False and "overlaps workspace or input cache" in result["reason"]
    assert cache.directory_hashes(b["root"]) == before_source
    assert cache.directory_hashes(b["cache"]) == before_cache


@pytest.mark.parametrize("bundle,where", [(None, "same"), (None, "child"), ("nested-output", "parent")], indirect=["bundle"])
def test_site_restore_cannot_replace_or_modify_input_cache(bundle, capsys, where):
    b = bundle
    target = b["root"] / cache.read_json(b["plan"])["manifest"]["inputs"]["artifact_path"]
    stored = {"same": target, "child": target / "cache", "parent": target.parent}[where]
    shutil.copytree(b["cache"], stored)
    before_source, before_cache = cache.directory_hashes(b["root"]), cache.directory_hashes(stored)
    destination = b["tmp"] / "restored-overlay"
    assert cache.main(["restore", "--plan", str(b["plan"]), "--cache", str(stored),
                       "--workspace", str(b["root"]), "--overlay", str(destination)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["hit"] is False and "site destination overlaps input cache" in result["reason"]
    assert cache.directory_hashes(b["root"]) == before_source
    assert cache.directory_hashes(stored) == before_cache
    assert not destination.exists()


@pytest.mark.parametrize("wrong", [False, True])
def test_runtime_checks_installed_git_commits_and_all_distribution_metadata(monkeypatch, wrong):
    deps = {name: cache.resolve_requirement(name, package + " @ git+https://github.com/myon-bioinformatics/" + repo + "@" + letter * 40)
            for name, package, repo, letter in [("PSWB", "pysaiyanweboo", "PySaiyanWeBoo", "a"),
                                                ("BTK", "browsertestkit", "BrowserTestKit", "b")]}
    packages = [{"name": "playwright", "version": "1.60.0", "direct_url": None}]
    packages += [{"name": dep["package"], "version": "1.0", "direct_url": {"url": dep["url"],
                  "vcs_info": {"commit_id": "d" * 40 if wrong else dep["sha"]}}} for dep in deps.values()]
    prepared = []
    def prepare(requirements):
        prepared.append(requirements)
        return "/measured/python"
    def output(argv, **kwargs):
        if argv[:2] == ["/measured/python", "-c"]:
            return json.dumps({"python": "3.15.0", "packages": packages, "platform": runtime_platform(), "executable": "/measured/python"})
        return "version 1.0"
    monkeypatch.setattr(cache, "prepare_runtime", prepare)
    monkeypatch.setattr(cache, "run", output)
    for key in ("ImageOS", "ImageVersion", "RUNNER_ARCH", "PSWB_CHROME"):
        monkeypatch.setenv(key, "fixture")
    if wrong:
        with pytest.raises(ValueError, match="installed dependency differs"):
            cache.measure_runtime(deps)
    else:
        assert cache.measure_runtime(deps)["packages"] == packages
    assert prepared == [["playwright", deps["BTK"]["requirement"], deps["PSWB"]["requirement"]]]


def probe_runtime(monkeypatch, capsys, *, identity, cloud):
    """Execute the real measurement with only the host's OS-query APIs substituted."""
    kernel = "7.0.0-1020-azure" if cloud == "azure" else "7.0.0-1008-aws"
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "linux")
        patch.setattr(platform, "uname", lambda: platform.uname_result(
            identity["system"], f"runner-{cloud}", kernel, f"#1 SMP {cloud}", identity["machine"]))
        patch.setattr(platform, "_platform_cache", {})
        patch.setattr(platform, "libc_ver", lambda: tuple(identity["libc"]))
        patch.setattr(platform, "freedesktop_os_release", lambda: identity["os_release"])
        patch.setattr(importlib.metadata, "distributions", lambda: [])
        exec(cache._RUNTIME, {})
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("field,value", [
    (None, None), ("system", "FreeBSD"), ("machine", "aarch64"),
    ("libc", ["musl", "2.43"]), ("libc", ["glibc", "2.44"]),
    ("os_release", {"ID": "debian", "VERSION_ID": "26.04"}),
    ("os_release", {"ID": "ubuntu", "VERSION_ID": "26.10"}),
])
def test_runtime_reuses_same_user_space_across_cloud_kernels_but_rejects_os_abi_changes(
        monkeypatch, capsys, field, value):
    original = runtime_platform()
    first = probe_runtime(monkeypatch, capsys, identity=original, cloud="azure")
    changed = copy.deepcopy(original)
    if field is not None:
        changed[field] = value
    second = probe_runtime(monkeypatch, capsys, identity=changed, cloud="aws")
    # The old platform.platform() string differs for every Azure/AWS job pair.
    # A matching runner image must still match its actual OS, architecture and libc.
    measured = {"execution": {"python": sys.executable},
                "manifest": {"runtime": {**first, "chrome": "Chrome 145.0"}}}
    monkeypatch.setattr(cache, "run", lambda argv, **kw:
                        "Chrome 145.0" if argv[-1] == "--version" else json.dumps(second))
    monkeypatch.setenv("PSWB_CHROME", "/browser/google-chrome")
    if field is None:
        assert first == second
        cache.generation_runtime(measured)
    else:
        assert first["platform"] != second["platform"]
        with pytest.raises(ValueError, match=r"measured Python environment \(platform\)"):
            cache.generation_runtime(measured)


@pytest.mark.parametrize("field,value", [
    ("system", ""), ("machine", ""), ("libc", ["", "2.43"]), ("libc", ["glibc", ""]),
    ("os_release", {}), ("os_release", {"ID": "ubuntu"}),
    ("os_release", {"ID": "", "VERSION_ID": "26.04"}),
    ("os_release", {"ID": "ubuntu", "VERSION_ID": ""}),
])
def test_incomplete_user_space_identity_does_not_emit_reusable_runtime(monkeypatch, capsys, field, value):
    identity = runtime_platform()
    identity[field] = value
    with pytest.raises((ValueError, KeyError)):
        probe_runtime(monkeypatch, capsys, identity=identity, cloud="azure")
    assert capsys.readouterr().out == ""


def test_prepared_runtime_survives_uv_exit_and_uses_only_local_cached_input(tmp_path, monkeypatch):
    """The actual uv subprocess exits before two later processes import the installed wheel."""
    if cache.shutil.which("uv") is None:
        pytest.skip("uv is needed for the runtime-lifetime integration test")
    runner = tmp_path / "runner"
    runner.mkdir()
    for name, value in {"RUNNER_TEMP": str(runner), "UV_CACHE_DIR": str(tmp_path / "uv-cache"),
                        "UV_OFFLINE": "1", "UV_NO_CONFIG": "1", "UV_PYTHON": sys.executable}.items():
        monkeypatch.setenv(name, value)
    dist_info = "guide_runtime_probe-1.0.dist-info"
    files = {"guide_runtime_probe.py": b"VALUE = 'available after uv exited'\n",
             f"{dist_info}/METADATA": b"Metadata-Version: 2.1\nName: guide-runtime-probe\nVersion: 1.0\n",
             f"{dist_info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    records = [f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')},{len(data)}"
               for name, data in files.items()]
    files[f"{dist_info}/RECORD"] = ("\n".join([*records, f"{dist_info}/RECORD,,"]) + "\n").encode()
    wheel = tmp_path / "guide_runtime_probe-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    executable = cache.prepare_runtime([str(wheel)])
    assert Path(executable).is_file() and Path(executable).is_relative_to(runner)
    probe = "import guide_runtime_probe,sys,json;print(json.dumps([sys.executable,guide_runtime_probe.VALUE]))"
    for _ in range(2):
        assert json.loads(cache.run([executable, "-c", probe])) == [executable, "available after uv exited"]
    assert (tmp_path / "uv-cache").is_dir()
    assert not (tmp_path / ".venv").exists()


def test_failed_runtime_install_does_not_leave_partial_environment(tmp_path, monkeypatch):
    runner = tmp_path / "runner"
    runner.mkdir()
    sentinel = runner / "unrelated.txt"
    sentinel.write_text("keep")
    monkeypatch.setenv("RUNNER_TEMP", str(runner))
    def fail_install(argv, **kwargs):
        if argv[:3] == ["uv", "pip", "install"]:
            raise subprocess.CalledProcessError(1, argv)
        return ""
    monkeypatch.setattr(cache, "run", fail_install)
    with pytest.raises(subprocess.CalledProcessError):
        cache.prepare_runtime(["dependency-that-failed"])
    assert list(runner.iterdir()) == [sentinel]


@pytest.mark.parametrize("name", ["receipt.json", "inspection.json"])
def test_wrong_json_document_type_is_a_cache_miss(bundle, name):
    b = bundle
    path = b["cache"] / name
    path.write_text("[]")
    if name == "inspection.json":
        receipt = cache.read_json(b["cache"] / "receipt.json")
        receipt["inspection_sha256"] = cache.digest(path)
        cache.write_json(b["cache"] / "receipt.json", receipt)
    assert cache.main(["restore", "--plan", str(b["plan"]), "--cache", str(b["cache"]),
                       "--workspace", str(b["root"]), "--overlay", str(b["tmp"] / "never")]) == 0
    assert not (b["root"] / "_site").exists()


def test_measured_python_path_is_execution_only_not_key_identity(checkout):
    root, tools, runtime = checkout
    before = cache.plan(root, tools)
    alias = tools / "python-alias"
    alias.symlink_to(sys.executable)
    runtime["executable"] = str(alias)
    after = cache.plan(root, tools)
    assert before["key"] == after["key"]
    assert after["execution"]["python"] == str(alias)
    assert "executable" not in after["manifest"]["runtime"]


@pytest.mark.parametrize("changed", [False, True])
def test_generation_rechecks_the_measured_runtime_without_resolving_again(monkeypatch, changed):
    runtime = {"python": "3.15.0", "platform": runtime_platform(), "chrome": "Chrome 145.0",
               "packages": [{"name": "playwright", "version": "1.60.0"}]}
    measured = {"execution": {"python": "/venv/bin/python"}, "manifest": {"runtime": runtime}}
    current = {**copy.deepcopy(runtime), "executable": "/venv/bin/python"}
    if changed:
        current["packages"][0]["version"] = "1.61.0"
    calls = []
    def output(argv, **kwargs):
        calls.append(argv)
        return "Chrome 145.0" if argv[-1] == "--version" else json.dumps(current)
    monkeypatch.setattr(cache, "run", output)
    monkeypatch.setenv("PSWB_CHROME", "/browser/google-chrome")
    if changed:
        with pytest.raises(ValueError, match="measured Python environment"):
            cache.generation_runtime(measured)
    else:
        cache.generation_runtime(measured)
    assert calls[0][0] == "/venv/bin/python"


@pytest.mark.parametrize("case", ["changed", "missing"])
def test_generation_rejects_changed_or_unavailable_measured_browser(monkeypatch, case):
    runtime = {"python": "3.15.0", "platform": runtime_platform(), "packages": [], "chrome": "Chrome 145.0"}
    measured = {"execution": {"python": "/venv/bin/python"}, "manifest": {"runtime": runtime}}
    current = {**runtime, "executable": "/venv/bin/python"}
    def output(argv, **kwargs):
        return "Chrome 146.0" if argv[-1] == "--version" else json.dumps(current)
    monkeypatch.setattr(cache, "run", output)
    monkeypatch.setattr(cache.shutil, "which", lambda name: None)
    if case == "changed":
        monkeypatch.setenv("PSWB_CHROME", "/browser/changed-chrome")
    else:
        monkeypatch.delenv("PSWB_CHROME", raising=False)
    with pytest.raises(ValueError, match="measured Chrome environment"):
        cache.generation_runtime(measured)


def test_output_reasons_cannot_inject_actions_outputs(tmp_path, monkeypatch):
    path = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(path))
    cache.outputs({"hit": False, "reason": "bad\nhit=true\rkey=forged"})
    assert path.read_text().splitlines() == ["hit=false", "reason=bad hit=true key=forged"]

@pytest.mark.parametrize("bundle", ["features"], indirect=True)
def test_feature_discovery_executes_even_with_proof_and_only_equal_final_files_reuse_browser(bundle, capsys):
    b = bundle
    restored = cache.restore(b["plan"], b["cache"], b["root"], b["tmp"] / "reused")
    assert restored["hit"] is False and not (b["root"] / "_site").exists()
    argv = ["compare", "--archive", str(b["archive"]), "--inventory-sha", restored["inventory_sha"]]
    for expected in (True, False):
        cache.main(argv)
        assert json.loads(capsys.readouterr().out)["match"] is expected
        make_archive(b["archive"], {"index.html": b"current command output changed"})



def test_verified_cross_image_runner_receipt_keeps_exact_runtime_and_browser_proofs(bundle):
    """Distinct hosted ImageVersion is reported, never passed as an exact match."""
    b = bundle
    report = cache.read_json(b["inspection"])
    original = cache.read_json(b["plan"])["manifest"]["runtime"]["image"]
    assert original["ImageOS"] == "ubuntu26"
    report.update(runtime_matches_plan=False,
                  runtime_compatible_with_plan=True,
                  runtime_verification="cross-image-checked",
                  verification_image={**original, "ImageVersion": "20261122.9.1"})
    cache.write_json(b["inspection"], report)
    assert cache.save(b["archive"], b["inspection"], b["overlay"],
                      b["tmp"] / "verified-cross-image")["saved"]


@pytest.mark.parametrize("change", [
    {"verification_image": {"ImageOS": "ubuntu24", "ImageVersion": "20261122.9.1", "RUNNER_ARCH": "X64"}},
    {"verification_image": {"ImageOS": "ubuntu26", "ImageVersion": "", "RUNNER_ARCH": "X64"}},
    {"verification_image": {"ImageOS": "ubuntu26", "ImageVersion": "20261122.9.1", "RUNNER_ARCH": "ARM64"}},
    {"runtime_compatible_with_plan": False},
    {"runtime_verification": "unverified"},
])
def test_cross_image_receipt_rejects_incompatible_or_unverified_runtime(bundle, change):
    b = bundle
    report = cache.read_json(b["inspection"])
    original = cache.read_json(b["plan"])["manifest"]["runtime"]["image"]
    report.update(runtime_matches_plan=False,
                  runtime_compatible_with_plan=True,
                  runtime_verification="cross-image-checked",
                  verification_image={**original, "ImageVersion": "20261122.9.1"})
    report.update(change)
    cache.write_json(b["inspection"], report)
    with pytest.raises(ValueError, match="browser inspection"):
        cache.save(b["archive"], b["inspection"], b["overlay"],
                   b["tmp"] / "rejected-cross-image")


@pytest.mark.parametrize("change", [{"runtime_matches_plan": False}, {"browser_status": "failure"},
                                    {"guide_overlay": {}}, {"pswb_commit": "0" * 40}])
def test_report_mode_deployment_is_insufficient_browser_evidence(bundle, change):
    b = bundle
    report = cache.read_json(b["inspection"])
    report.update(change)
    cache.write_json(b["inspection"], report)
    with pytest.raises(ValueError, match="browser inspection"):
        cache.save(b["archive"], b["inspection"], b["overlay"], b["tmp"] / "invalid")

def test_committed_dated_runbook_rejects_output_cache_before_hashing_or_installing(checkout, monkeypatch):
    root, tools, _ = checkout
    cache.write_json(root / "guide.json", {"blocks": [{"type": "runbook", "books": [
        {"runbook": {"steps": [{"run": True, "command": "python app.py"}]}}]}]})
    git(root, "add", "guide.json")
    git(root, "-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "dated output")
    monkeypatch.setattr(cache, "source_snapshot", lambda *a, **k: pytest.fail("unexpected inventory"))
    monkeypatch.setattr(cache, "measure_runtime", lambda deps: pytest.fail("unexpected install"))
    with pytest.raises(ValueError, match="UTC date"):
        cache.plan(root, tools)


@pytest.mark.parametrize("case", ["success", "absent", "older_sha", "inactive", "other_repo", "failed_job", "no_attempt"])
def test_lookup_selects_only_the_current_successful_pages_deployment(case):
    repo, head = "example/widgets", "b" * 40
    def fetch(repository, path):
        assert repository == repo
        if path.startswith("deployments?"):
            return [] if case == "absent" else [{"id": 7, "sha": "a" * 40 if case == "older_sha" else head,
                                                 "environment": "github-pages"}]
        if path.startswith("deployments/7/statuses?"):
            site = "other/widgets" if case == "other_repo" else repo
            return [{"state": "inactive" if case == "inactive" else "success",
                     "log_url": f"https://github.com/{site}/actions/runs/15/job/24"}]
        assert path == "actions/jobs/24"
        return {"id": 24, "run_id": 15, "run_attempt": None if case == "no_attempt" else 2,
                "conclusion": "failure" if case == "failed_job" else "success", "head_sha": head}
    assert cache.latest_publication(repo, head, fetch) == ("guide-published-v2-15-2" if case == "success" else "")


def test_reverted_inputs_cannot_revive_a_bundle_from_before_last_publication(tmp_path):
    path = tmp_path / "publication"
    current = cache.PREFIX + "a" * 64
    latest = cache.PREFIX + "b" * 64
    path.write_text(latest + "-site-" + "f" * 64 + "-15-2\n")
    assert cache.published_bundle(path, latest) == path.read_text().strip()
    with pytest.raises(ValueError, match="latest publication"):
        cache.published_bundle(path, current)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        cache.published_bundle(path, current)

def test_publication_selects_exact_inventory_and_verifier_retry(bundle):
    b = bundle
    key = cache.read_json(b["plan"])["key"]
    inventory = cache.archive_inventory(b["archive"])
    digest = hashlib.sha256(cache.canonical(inventory)).hexdigest()
    args = (b["plan"], b["cache"], b["root"], b["tmp"] / "published-overlay")
    for wrong in (f"{key}-site-{digest}-123-1", f"{key}-site-{'0' * 64}-123-2"):
        with pytest.raises(ValueError, match="last deployment receipt"):
            cache.restore(*args, bundle_key=wrong)
        assert not (b["root"] / "_site").exists()
    assert cache.restore(*args, bundle_key=f"{key}-site-{digest}-123-2")["hit"]


@pytest.mark.parametrize("generation,comparison,mode", [
    ("true", "true", "site-and-browser-reused"),
    ("true", "false", "site-restored-browser-rechecked"),
    ("false", "true", "generated-browser-reused"),
    ("false", "false", "generated-browser-checked"),
])
def test_scheduled_observation_distinguishes_reuse_from_fresh_verification(
        tmp_path, generation, comparison, mode):
    inspection = tmp_path / "pages-inspection.json"
    cache.write_json(inspection, {"schema": "pages-artifact-inspection/1", "status": "success",
                                  "error_count": 0, "errors": [], "overlay_seconds": 4.25,
                                  "browser_status": "reused" if comparison == "true" else "success",
                                  "browser_source_run": "41" if comparison == "true" else None})
    result = cache.observe(inspection, {
        "GITHUB_REPOSITORY": "example/guide", "GITHUB_RUN_ID": "42",
        "GITHUB_RUN_ATTEMPT": "2", "GITHUB_SHA": "a" * 40,
        "GUIDE_REUSED": generation, "FINAL_MATCH": comparison,
        "BUNDLE_SAVED": "true", "PLAN_SECONDS": "5.190",
        "GENERATION_SECONDS": "0.268", "RESTORE_SECONDS": "0.257",
        "COMPARE_SECONDS": "0.087",
    })
    assert result["verification"] == "verified"
    assert result["mode"] == mode
    assert result["cache"]["generation_restored"] == (generation == "true")
    assert result["cache"]["browser_evidence_reused"] == (comparison == "true")
    assert result["run_id"] == "42" and result["run_attempt"] == "2"
    assert result["seconds"]["final_browser_overlay"] == 4.25
    assert result["seconds"]["final_inventory_compare"] == 0.087
    assert "no cross-run" in result["scope"]


@pytest.mark.parametrize("failure", ["absent", "invalid_json", "array", "failed", "nonfinite"])
def test_scheduled_observation_never_claims_success_without_inspection_evidence(tmp_path, failure):
    inspection = tmp_path / "pages-inspection.json"
    record = {"schema": "pages-artifact-inspection/1", "status": "success",
              "error_count": 0, "errors": [], "overlay_seconds": 1.25, "browser_status": "success"}
    if failure == "invalid_json":
        inspection.write_text("{invalid json")
    elif failure == "array":
        inspection.write_text("[]")
    elif failure == "failed":
        record.update(status="failure", errors=["broken"], error_count=1)
        cache.write_json(inspection, record)
    elif failure == "nonfinite":
        record["overlay_seconds"] = float("nan")
        # The real inspector emits valid JSON only; non-finite input is treated as unknown.
        inspection.write_text('{"schema":"pages-artifact-inspection/1","status":"success",'
                              '"error_count":0,"errors":[],"browser_status":"success","overlay_seconds":NaN}')
    result = cache.observe(inspection, {
        "GUIDE_REUSED": "true", "FINAL_MATCH": "true", "PLAN_SECONDS": "inf",
        "RESTORE_SECONDS": "-1", "COMPARE_SECONDS": "not-a-duration",
        "GENERATION_SECONDS": "nan",
    })
    assert result["mode"] == "unverified"
    assert result["verification"] == "incomplete"
    assert result["seconds"]["final_browser_overlay"] is None
    assert all(result["seconds"][part] is None for part in
               ("plan", "restore", "final_inventory_compare", "generation"))


def test_scheduled_observation_cli_writes_json_and_summary_without_revalidation(tmp_path, monkeypatch):
    inspection = tmp_path / "inspection.json"
    result_path = tmp_path / "observation.json"
    summary = tmp_path / "summary.md"
    cache.write_json(inspection, {"schema": "pages-artifact-inspection/1", "status": "success",
                                  "error_count": 0, "errors": [], "browser_status": "success"})
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GUIDE_REUSED", "false")
    monkeypatch.setenv("FINAL_MATCH", "false")
    assert cache.main(["observe", "--inspection", str(inspection), "--output", str(result_path)]) == 0
    result = cache.read_json(result_path)
    assert result["mode"] == "generated-browser-checked"
    assert result["seconds"]["final_browser_overlay"] is None
    assert "not complete CI or inter-run savings" in summary.read_text(encoding="utf-8")
    assert result["verification"] == "verified"


def test_weekly_observation_refuses_to_count_inventory_match_as_browser_reuse(tmp_path):
    inspection = tmp_path / "inspection.json"
    cache.write_json(inspection, {"schema": "pages-artifact-inspection/1", "status": "success",
                                  "error_count": 0, "errors": [], "browser_status": "success"})
    row = cache.observe(inspection, {"FINAL_MATCH": "true", "GUIDE_REUSED": "false"})
    assert row["verification"] == "verified"
    assert row["cache"]["final_inventory_matched"] is True
    assert row["cache"]["browser_evidence_reused"] is False
    assert row["mode"] == "generated-browser-checked"


def test_verifier_installs_the_measured_playwright_chromium_revision(monkeypatch):
    runtime = {"packages": [{"name": "playwright", "version": "1.65.3"}]}
    deps = {"BTK": {"requirement": "pinned-btk"}, "PSWB": {"requirement": "pinned-pswb"}}
    plan = {"manifest": {"runtime": runtime, "dependencies": deps},
            "execution": {"managed_chromium": "/build/chrome"}}
    calls = []
    monkeypatch.setattr(cache, "recorded_plan", lambda path: plan)
    monkeypatch.setattr(cache, "prepare_runtime", lambda requirements: calls.append(requirements) or "/verify/python")
    monkeypatch.setattr(cache, "managed_chromium", lambda python: "/verify/chrome")
    assert cache.prepare_verification_runtime("plan", "pinned-btk", "pinned-pswb") == (
        "/verify/python", "/verify/chrome")
    assert calls == [["playwright==1.65.3", "pinned-btk", "pinned-pswb"]]
    with pytest.raises(ValueError, match="expected package pins"):
        cache.prepare_verification_runtime("plan", "different-btk", "pinned-pswb")
    assert len(calls) == 1


def test_a_toon_guide_spec_reads_as_the_same_value_as_its_json(tmp_path):
    """📜 docs/guide.page.toon is the guide's original; the planner reads it with the parent's pinned Ironmate reader."""
    spec = {"schema": "pswb-page/1", "title": "W", "blocks": [{"type": "text", "text": "a, b: c"}, {"type": "text", "text": "1"}]}
    (tmp_path / "g.json").write_text(json.dumps(spec), encoding="utf-8")
    (tmp_path / "g.toon").write_text('schema: pswb-page/1\ntitle: W\nblocks[2]{type,text}:\n  text,"a, b: c"\n  text,"1"\n', encoding="utf-8")
    assert cache.read_spec(tmp_path / "g.toon") == cache.read_spec(tmp_path / "g.json") == spec
    (tmp_path / "list.toon").write_text("[1]: a\n", encoding="utf-8")
    with pytest.raises(ValueError):
        cache.read_spec(tmp_path / "list.toon")
