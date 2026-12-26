"""js_adopt: pinned raw files, sha256/SRI lock, license gate, script tags, and generated examples against hostile loopback responses."""

import base64
import functools
import hashlib
import http.server
import json
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import js_adopt as ja


from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli


# ═══ · js adopt ══════════════════════════════════════════════════════════════════════════════════════════
# js_adopt: pinned raw GitHub files, sha256/SRI lock, license gate, script tags (offline).

BODY = b"/*! lib */window.lib=1;"


def fake_fetch(seen):
    def fetch(url):
        seen.append(url)
        return BODY
    return fetch


def adopt(tmp_path, **kw):
    lock = ja.load_lock(tmp_path / "js.lock.json")
    seen = []
    args = dict(license="MIT", fetch=fake_fetch(seen))
    args.update(kw)
    entry = ja.add(lock, tmp_path, "cure53/DOMPurify", "3.4.17", "dist/purify.min.js", "vendor/js", **args)
    ja.save_lock(tmp_path / "js.lock.json", lock)
    return lock, entry, seen


def test_add_records_pinned_url_digests_and_writes_the_file(tmp_path):
    lock, entry, seen = adopt(tmp_path)
    assert seen == ["https://raw.githubusercontent.com/cure53/DOMPurify/3.4.17/dist/purify.min.js"]
    assert (tmp_path / "vendor/js/purify.min.js").read_bytes() == BODY
    assert entry["sha256"] == hashlib.sha256(BODY).hexdigest()
    assert entry["sri"] == "sha384-" + base64.b64encode(hashlib.sha384(BODY).digest()).decode()
    assert (entry["name"], entry["bytes"]) == ("purify", len(BODY))
    assert json.loads((tmp_path / "js.lock.json").read_text())["schema"] == "js-adopt/1"


def test_re_adding_replaces_instead_of_duplicating(tmp_path):
    adopt(tmp_path)
    lock, _, _ = adopt(tmp_path)
    assert len(lock["files"]) == 1


@pytest.mark.parametrize(("expression", "ok"), [
    ("MIT", True), ("MPL-2.0 OR Apache-2.0", True), ("(MIT OR GPL-3.0)", True),
    ("GPL-3.0", False), ("MIT AND GPL-3.0", False), ("LGPL-3.0-or-later", False), ("", False),
])
def test_license_expressions(expression, ok):
    assert ja.license_ok(expression) is ok


def test_disallowed_license_is_refused_before_download(tmp_path):
    seen = []
    with pytest.raises(ja.LicenseNotAllowed):
        ja.add(ja.load_lock(tmp_path / "x.json"), tmp_path, "a/b", "v1", "x.js", "v", license="GPL-3.0",
               fetch=fake_fetch(seen))
    assert seen == [] and not (tmp_path / "v").exists()


@pytest.mark.parametrize(("repo", "ref", "path", "dest"), [
    ("nope", "v1", "x.js", "v"), ("a/b", "-x", "x.js", "v"), ("a/b", "v1", "../x.js", "v"),
    ("a/b", "v1", "x.js", "/abs"), ("a/b", "v1", "x.js", "a/../b"), ("a/b", "v 1", "x.js", "v"),
])
def test_invalid_input_writes_nothing(tmp_path, repo, ref, path, dest):
    with pytest.raises(ValueError):
        ja.add(ja.load_lock(tmp_path / "x.json"), tmp_path, repo, ref, path, dest, license="MIT",
               fetch=fake_fetch([]))
    assert list(tmp_path.iterdir()) == []


def test_check_detects_local_edit_missing_file_and_moved_ref(tmp_path):
    lock, _, _ = adopt(tmp_path)
    assert ja.check(lock, tmp_path) == []
    assert ja.check(lock, tmp_path, remote=True, fetch=lambda url: b"other") == [
        "purify: 3.4.17 now serves different bytes (moved tag?)"]
    (tmp_path / "vendor/js/purify.min.js").write_bytes(BODY + b" ")
    assert ja.check(lock, tmp_path) == ["purify: local bytes differ from the lock"]
    (tmp_path / "vendor/js/purify.min.js").unlink()
    assert ja.check(lock, tmp_path) == ["purify: missing vendor/js/purify.min.js"]


def test_add_pins_line_endings_and_check_reports_a_missing_rule(tmp_path):
    """CRLF_BREAKS_SRI: Windows autocrlf rewrote adopted JS and every engine refused it."""
    (tmp_path / ".gitattributes").write_text("other.py -text")  # no trailing newline
    lock, _, _ = adopt(tmp_path)
    assert (tmp_path / ".gitattributes").read_text() == "other.py -text\nvendor/js/purify.min.js -text\n"
    adopt(tmp_path)
    assert (tmp_path / ".gitattributes").read_text().count("purify") == 1  # idempotent
    (tmp_path / ".gitattributes").write_text("vendor/js/** -text\n")
    assert ja.check(lock, tmp_path) == []
    (tmp_path / ".gitattributes").write_text("vendor/js/** text\n")
    assert ja.check(lock, tmp_path) == [
        "purify: .gitattributes lacks 'vendor/js/purify.min.js -text' (CRLF would break SRI)"]


def test_tags_and_oneliners_carry_the_same_integrity(tmp_path):
    _, entry, _ = adopt(tmp_path)
    assert ja.script_tag(entry, base="../") == (
        f'<script src="../vendor/js/purify.min.js" integrity="{entry["sri"]}" crossorigin="anonymous"></script>')
    assert 'src="https://cdn.jsdelivr.net/gh/cure53/DOMPurify@3.4.17/dist/purify.min.js"' in ja.script_tag(entry, cdn=True)
    curl, fetch, py = ja.oneliners(entry)
    assert entry["sha256"] in curl and "--max-time" in curl and "sha256" in curl
    assert entry["sri"] in fetch and "AbortController" in fetch
    assert "threading.Timer" in py and entry["sha256"] in py


def test_cli_runs_under_python_s(tmp_path):
    adopt(tmp_path)
    run = functools.partial(run_cli, ROOT / "tools/js_adopt.py", "--root", tmp_path, python_options=("-S",), timeout=60)
    done = run("check")
    assert done.returncode == 0 and "1 adopted, 0 problem(s)" in done.stdout
    assert run("tag", "purify").stdout.startswith('<script src="vendor/js/purify.min.js"')
    assert run("tag", "missing").returncode == 2
    (tmp_path / "vendor/js/purify.min.js").write_text("tampered")
    assert run("check").returncode == 1


def npm_release(files, *, name="js-yaml", version="5.5.0", license="MIT", top="package", tamper=False):
    """(fetch, seen) serving registry metadata and a gzip tarball built from ``files``."""
    import gzip
    import io
    import tarfile
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path, data in files.items():
            info = tarfile.TarInfo(f"{top}/{path}")
            if data is None:
                info.type, info.linkname = tarfile.SYMTYPE, "../../etc/passwd"
                archive.addfile(info)
                continue
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    tarball = gzip.compress(buffer.getvalue(), mtime=0)
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode()
    tar_url = f"https://registry.npmjs.org/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
    meta = {"name": name, "version": version, "license": license, "dist": {"tarball": tar_url, "integrity": integrity}}
    seen = []

    def fetch(url):
        seen.append(url)
        if url == tar_url:
            return tarball + (b"x" if tamper else b"")
        return json.dumps(meta).encode()
    return fetch, seen


def test_npm_extraction_cap_checks_entire_archive_and_crc(monkeypatch):
    import gzip

    fetch, _ = npm_release({"dist/a.js": BODY, "unused": b"x" * (3 << 20)})
    url = "https://registry.npmjs.org/js-yaml/-/js-yaml-5.5.0.tgz"
    tarball = fetch(url)
    size = len(gzip.decompress(tarball))
    monkeypatch.setattr(ja, "MAX_UNPACKED_BYTES", size)
    assert ja._npm_member(tarball, "dist/a.js") == BODY
    # The wanted member is first, but unselected contents and the gzip trailer
    # must still count towards the cap / integrity checks.
    monkeypatch.setattr(ja, "MAX_UNPACKED_BYTES", size - 1)
    with pytest.raises(ValueError, match="unpacks beyond"):
        ja._npm_member(tarball, "dist/a.js")
    monkeypatch.setattr(ja, "MAX_UNPACKED_BYTES", size)
    broken = tarball[:-8] + bytes([tarball[-8] ^ 1]) + tarball[-7:]
    with pytest.raises(gzip.BadGzipFile):
        ja._npm_member(broken, "dist/a.js")


def test_add_npm_verifies_the_tarball_and_extracts_one_file(tmp_path):
    fetch, seen = npm_release({"dist/browser/js-yaml.umd.min.js": BODY, "README.md": b"r"})
    lock = ja.load_lock(tmp_path / "js.lock.json")
    entry = ja.add_npm(lock, tmp_path, "js-yaml", "5.5.0", "dist/browser/js-yaml.umd.min.js", "vendor/js",
                       license="MIT", fetch=fetch)
    assert seen == ["https://registry.npmjs.org/js-yaml/5.5.0", "https://registry.npmjs.org/js-yaml/-/js-yaml-5.5.0.tgz"]
    assert (tmp_path / "vendor/js/js-yaml.umd.min.js").read_bytes() == BODY
    assert (entry["name"], entry["source"], entry["package"], entry["version"]) == ("js-yaml", "npm", "js-yaml", "5.5.0")
    assert entry["sha256"] == hashlib.sha256(BODY).hexdigest() and entry["tarball_integrity"].startswith("sha512-")
    assert ja.cdn_url(entry) == "https://cdn.jsdelivr.net/npm/js-yaml@5.5.0/dist/browser/js-yaml.umd.min.js"
    assert ja.check(lock, tmp_path, remote=True, fetch=fetch) == []
    assert "vendor/js/js-yaml.umd.min.js -text" in (tmp_path / ".gitattributes").read_text()
    assert all(ja.cdn_url(entry) in line for line in ja.oneliners(entry))  # the file, not the tarball


def test_npm_cache_shares_verified_tarballs_and_never_masks_remote_changes(tmp_path):
    files = {"dist/entry.mjs": BODY, "dist/engine.wasm": b"\\0asm", "dist/worker.js": b"worker"}
    fetch, seen = npm_release(files)
    lock, cache = ja.load_lock(tmp_path / "js.lock.json"), {}
    for i, (path, data) in enumerate(files.items()):
        entry = ja.add_npm(lock, tmp_path, "js-yaml", "5.5.0", path, "vendor/js",
                           license="MIT", name=f"asset-{i}", fetch=fetch, cache=cache)
        assert (tmp_path / entry["destination"]).read_bytes() == data
    assert len(cache) == 1
    assert sum(url.endswith(".tgz") for url in seen) == 1
    assert sum(not url.endswith(".tgz") for url in seen) == 3
    # A warm cache is not used by remote verification, even for the same release.
    changed, changed_seen = npm_release({**files, "README.md": b"changed"})
    assert len(ja.check(lock, tmp_path, remote=True, fetch=changed)) == 3
    assert len(changed_seen) == 3
    # The new integrity selects a distinct cache entry instead of stale bytes.
    ja.add_npm(lock, tmp_path, "js-yaml", "5.5.0", "README.md", "vendor/js",
               license="MIT", name="changed", fetch=changed, cache=cache)
    assert len(cache) == 2
    assert sum(url.endswith(".tgz") for url in changed_seen) == 1


def test_npm_cache_rejects_corrupt_hit_and_never_retains_unverified_download(tmp_path):
    files = {"dist/a.js": BODY}
    fetch, seen = npm_release(files)
    lock, cache = ja.load_lock(tmp_path / "js.lock.json"), {}
    def add(fetch):
        return ja.add_npm(lock, tmp_path, "js-yaml", "5.5.0", "dist/a.js", "vendor/js",
                          license="MIT", fetch=fetch, cache=cache)
    bad, _ = npm_release(files, tamper=True)
    with pytest.raises(ValueError, match="registry integrity"):
        add(bad)
    assert cache == {} and not (tmp_path / "vendor").exists()
    add(fetch)
    cache[next(iter(cache))] = b"corrupt"
    seen.clear()
    with pytest.raises(ValueError, match="registry integrity"):
        add(fetch)
    assert len(seen) == 1 and not seen[0].endswith(".tgz")
    assert (tmp_path / "vendor/js/a.js").read_bytes() == BODY


def test_add_npm_names_scoped_packages_and_renames_the_file(tmp_path):
    fetch, seen = npm_release({"dist/index.cjs": BODY}, name="@scope/smol", license="BSD-3-Clause")
    entry = ja.add_npm(ja.load_lock(tmp_path / "x.json"), tmp_path, "@scope/smol", "5.5.0", "dist/index.cjs",
                       "vendor/js", license="BSD-3-Clause", file_name="smol.cjs", fetch=fetch)
    assert seen[0] == "https://registry.npmjs.org/@scope%2Fsmol/5.5.0"
    assert (entry["name"], entry["destination"]) == ("smol", "vendor/js/smol.cjs")


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"version": "^5.5.0"}, "exact version"), ({"version": "latest"}, "exact version"),
    ({"package": "../evil"}, "npm package"), ({"path": "../x.js"}, "invalid path"),
    ({"file_name": "a/b.js"}, "file name"), ({"license": "BSD-3-Clause"}, "differs"),
])
def test_add_npm_refuses_bad_input_and_license_mismatch(tmp_path, kwargs, message):
    fetch, _ = npm_release({"dist/a.js": BODY})
    args = dict(package="js-yaml", version="5.5.0", path="dist/a.js", license="MIT")
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        ja.add_npm(ja.load_lock(tmp_path / "x.json"), tmp_path, args.pop("package"), args.pop("version"),
                   args.pop("path"), "vendor/js", fetch=fetch, **args)


@pytest.mark.parametrize(("files", "options", "message"), [
    ({"dist/a.js": BODY}, {"tamper": True}, "registry integrity"),
    ({"dist/b.js": BODY}, {}, "no regular file"),
    ({"dist/a.js": None}, {}, "no regular file"),  # a symlink is never followed
])
def test_add_npm_fails_closed_before_writing(tmp_path, files, options, message):
    fetch, _ = npm_release(files, **options)
    with pytest.raises(ValueError, match=message):
        ja.add_npm(ja.load_lock(tmp_path / "x.json"), tmp_path, "js-yaml", "5.5.0", "dist/a.js", "vendor/js",
                   license="MIT", fetch=fetch)
    assert not (tmp_path / "vendor").exists()


def test_check_remote_reports_a_changed_npm_release(tmp_path):
    fetch, _ = npm_release({"dist/a.js": BODY})
    lock = ja.load_lock(tmp_path / "x.json")
    ja.add_npm(lock, tmp_path, "js-yaml", "5.5.0", "dist/a.js", "vendor/js", license="MIT", fetch=fetch)
    changed, _ = npm_release({"dist/a.js": BODY + b"//"})
    assert ja.check(lock, tmp_path, remote=True, fetch=changed) == [
        "js-yaml: js-yaml@5.5.0 tarball integrity differs from the lock"]
    tampered, _ = npm_release({"dist/a.js": BODY}, tamper=True)
    assert "lock integrity" in ja.check(lock, tmp_path, remote=True, fetch=tampered)[0]


def test_check_remote_detects_tarball_change_when_adopted_file_is_unchanged(tmp_path):
    """Remote check must pin the whole tarball, not only the extracted file bytes."""
    fetch, _ = npm_release({"dist/a.js": BODY, "README.md": b"one"})
    lock = ja.load_lock(tmp_path / "x.json")
    ja.add_npm(lock, tmp_path, "js-yaml", "5.5.0", "dist/a.js", "vendor/js", license="MIT", fetch=fetch)
    repacked, _ = npm_release({"dist/a.js": BODY, "README.md": b"two"})
    assert ja.check(lock, tmp_path, remote=True, fetch=repacked) == [
        "js-yaml: js-yaml@5.5.0 tarball integrity differs from the lock"]


# ═══ · js adopt guards ═══════════════════════════════════════════════════════════════════════════════════
# Execute the generated examples against bounded, hostile loopback responses.

@contextmanager
def server(body, mode='normal'):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            try:
                if mode == 'headers':
                    time.sleep(2)
                self.send_response(503 if mode == 'status' else 404 if mode == 'missing' else 200)
                if mode not in ('unknown', 'slow', 'headers'):
                    self.send_header('Content-Length', str(len(body) + (10 if mode == 'truncated' else 0)))
                self.end_headers()
                if mode == 'slow':
                    for _ in range(100):
                        self.wfile.write(b'x')
                        self.wfile.flush()
                        time.sleep(.05)
                else:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
    instance = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{instance.server_port}/x.js'
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join()


def execute(kind, url, body, tmp_path, monkeypatch, *, cap=10_000_000, seconds=3):
    monkeypatch.setattr(ja, 'TIMEOUT_SECONDS', seconds)
    monkeypatch.setattr(ja, 'MAX_BYTES', cap)
    if kind == 'native':
        try:
            return True, ja.download(url)
        except ValueError:
            return False, None
    entry = dict(url=url, sha256=hashlib.sha256(body).hexdigest(), sri=ja.sri(body), destination='out.js')
    monkeypatch.setattr(ja, 'cdn_url', lambda e: url)
    command = ja.oneliners(entry)[{'curl': 0, 'browser': 1, 'urllib': 2}[kind]]
    if kind == 'browser':
        if not shutil.which('node'):
            pytest.skip('Node is required to execute browser Web APIs')
        code = 'globalThis.crypto = require("node:crypto").webcrypto;\n(async () => {\ntry {\n'
        code += 'const result = ' + command + '; process.stdout.write(result);\n'
        code += '} catch (error) {console.error(String(error)); process.exitCode=1;}\n})();'
        returncode = subprocess.run(['node', '-e', code], cwd=tmp_path, capture_output=True, timeout=8)
        return returncode.returncode == 0, returncode.stdout if returncode.returncode == 0 else None
    if kind == 'curl' and not shutil.which('curl'):
        pytest.skip('curl required')
    # Run the emitted Python argument without requiring POSIX shell on Windows.
    import shlex
    args = shlex.split(command)
    args[0] = sys.executable
    done = subprocess.run(args, cwd=tmp_path, capture_output=True, timeout=8)
    target = tmp_path / 'out.js'
    return done.returncode == 0, target.read_bytes() if target.exists() else None


@pytest.mark.parametrize(('mode', 'body', 'reason'), [
    ('status', b'private response body', 'HTTP 503'),
    ('missing', b'private response body', 'HTTP 404'),
    ('normal', b'x' * 1025, 'byte limit exceeded'),
    ('unknown', b'x' * 1025, 'byte limit exceeded'),
    ('truncated', b'abc', 'incomplete response'),
    ('headers', b'abc', 'total deadline exceeded'),
])
def test_download_failure_diagnostic_is_bounded_and_safe(mode, body, reason, monkeypatch):
    monkeypatch.setattr(ja, 'MAX_BYTES', 1024)
    monkeypatch.setattr(ja, 'TIMEOUT_SECONDS', .4 if mode == 'headers' else 3)
    with server(body, mode) as url:
        with pytest.raises(ValueError) as raised:
            ja.download(url + '?token=secret')
    assert str(raised.value) == 'download failed: ' + reason


@pytest.mark.parametrize("responses, budget, waits, expected", [
    ([b"HTTP 503\n", b"HTTP 502\n", None], 30, [2, 4], None),
    ([b"HTTP 503\n"] * 3, 30, [2, 4], "HTTP 503"),
    ([b"HTTP 503\n"], 2, [], "HTTP 503"),
    ([b"HTTP 404\n"], 30, [], "HTTP 404"),
])
def test_download_retries_only_transient_http_inside_total_budget(responses, budget, waits, expected, monkeypatch):
    now = 100
    sleeps, timeouts = [], []
    statuses = iter(responses)

    def sleep(delay):
        nonlocal now
        sleeps.append(delay)
        now += delay

    def run(args, *, timeout, **kwargs):
        assert args[-3] == "https://example.invalid/pinned"
        assert float(args[-1]) == timeout
        timeouts.append(timeout)
        status = next(statuses)
        if status is not None:
            raise subprocess.CalledProcessError(1, args, stderr=status)
        return subprocess.CompletedProcess(args, 0, stdout=b"verified by caller")

    monkeypatch.setattr(ja, "TIMEOUT_SECONDS", budget)
    monkeypatch.setattr(ja.time, "monotonic", lambda: now)
    monkeypatch.setattr(ja.time, "sleep", sleep)
    monkeypatch.setattr(ja.subprocess, "run", run)
    if expected is None:
        assert ja.download("https://example.invalid/pinned") == b"verified by caller"
    else:
        with pytest.raises(ValueError) as exc:
            ja.download("https://example.invalid/pinned")
        assert str(exc.value) == "download failed: " + expected
    assert sleeps == waits
    assert timeouts == [budget - sum(waits[:i]) for i in range(len(waits) + 1)]


def test_download_rejects_unrecognized_child_stderr(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ['private'], stderr=b'HTTP 503\nsecret')
    monkeypatch.setattr(ja.subprocess, 'run', fail)
    with pytest.raises(ValueError, match=r'^download failed: reader error$'):
        ja.download('https://example.invalid/private')


def test_add_reports_safe_diagnostic_without_writing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ja, '_DOWNLOAD_RETRY_DELAYS_SEC', (0, 0))
    with server(b'private response body', 'status') as url:
        monkeypatch.setattr(ja._cli_args, 'github_file_urls',
                            lambda *args: {'raw': url + '?token=secret'})
        assert ja.main(['--root', str(tmp_path), 'add', 'a/b', 'abc', 'foo.js',
                        '--dest', 'assets', '--license', 'MIT']) == 2
    assert capsys.readouterr().err == 'error: download failed: HTTP 503\n'
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('kind', ['native', 'curl', 'browser', 'urllib'])
@pytest.mark.parametrize('delta', [0, 1])
def test_real_ten_mb_boundary(kind, delta, tmp_path, monkeypatch):
    # No Content-Length: the streaming cap must work without a trusted header.
    body = b'x' * (10_000_000 + delta)   # execute() sets the cap to this size; the shipped cap is larger
    with server(body, 'unknown') as url:
        ok, data = execute(kind, url, body, tmp_path, monkeypatch)
    assert ok is (delta == 0)
    assert data == (body if ok else None)


@pytest.mark.parametrize('kind', ['native', 'curl', 'browser', 'urllib'])
@pytest.mark.parametrize('mode', ['slow', 'headers', 'status', 'truncated', 'digest'])
def test_deadline_and_failures_preserve_destination(kind, mode, tmp_path, monkeypatch):
    if kind == 'native' and mode == 'digest':
        return  # download does not take an expected hash
    original = b'previous verified file'
    (tmp_path / 'out.js').write_bytes(original)
    body = b'abc'
    with server(body, mode) as url:
        start = time.monotonic()
        ok, data = execute(kind, url, b'wrong' if mode == 'digest' else body, tmp_path, monkeypatch,
                           cap=1024, seconds=.4)
        elapsed = time.monotonic() - start
    assert not ok
    assert elapsed < 1.8  # trickling data must not restart the total budget
    assert (tmp_path / 'out.js').read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ['out.js']


@pytest.mark.parametrize(('expression', 'expected'), [
    ('(MIT OR GPL-3.0) AND GPL-3.0', False),
    ('MIT OR GPL-3.0 AND GPL-3.0', True),
    ('(MIT OR GPL-3.0) AND (ISC OR GPL-3.0)', True),
    ('MIT AND (ISC OR GPL-3.0)', True),
    ('(MIT AND GPL-3.0) OR (ISC AND GPL-3.0)', False),
    ('MIT OR (GPL-3.0 AND)', False), ('MIT OR', False),
    ('MIT OR ()', False), ('MIT OR (ISC', False), ('MIT) OR ISC', False),
    ('MIT WITH exception', False), ('MIT OR ISC WITH exception', False),
    ('MIT OR LicenseRef-local', False), ('MIT + ISC', False),
    ('MIT XOR ISC', False), ('MIT or ISC', False), ('MIT ISC', False),
    ('(' * 1000 + 'MIT' + ')' * 1000, False),
])
def test_license_grammar(expression, expected):
    assert ja.license_ok(expression) is expected


@pytest.mark.parametrize('expression', ['MIT OR (ISC', 'MIT OR ISC WITH exception', 'MIT OR LicenseRef-local'])
def test_review_cannot_override_unsupported_syntax(expression, tmp_path):
    seen = []
    with pytest.raises(ValueError, match='unsupported SPDX'):
        ja.add(ja.load_lock(tmp_path / 'lock'), tmp_path, 'a/b', 'v1', 'x.js', 'v',
               license=expression, allow_license=True, fetch=lambda u: seen.append(u))
    assert not seen and not list(tmp_path.iterdir())


@pytest.mark.parametrize('kind', ['curl', 'browser', 'urllib'])
def test_template_markers_and_quotes_in_url_are_literal(kind, tmp_path, monkeypatch):
    body = b'unchanged'
    with server(body) as url:
        url += "/CAP/SECONDS/URL/DEST/DIGEST/SRI/MILLISECONDS.js?q='x&v=$(literal)"
        ok, data = execute(kind, url, body, tmp_path, monkeypatch, cap=1024)
    assert ok and data == body


@pytest.mark.parametrize('kind', ['native', 'curl', 'browser', 'urllib'])
def test_known_oversize_is_refused(kind, tmp_path, monkeypatch):
    body = b'x' * 1025
    with server(body) as url:
        ok, _ = execute(kind, url, body, tmp_path, monkeypatch, cap=1024)
    assert not ok and not list(tmp_path.iterdir())
