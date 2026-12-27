import copy, hashlib, json, subprocess, sys
from pathlib import Path

import pytest

import vendor_sync as sync


from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli

OLD = "1" * 40
NEW = "2" * 40


def entry(data=b"old\n", source="scripts/adapter.py", destination="vendor/adapter.py"):
    return dict(repository="myon-bioinformatics/xprobe", ref="main", commit=OLD,
                source=source, destination=destination, blob_sha=sync.git_blob(data),
                sha256=hashlib.sha256(data).hexdigest())


def lock(tmp_path, entries=None):
    value = {"schema": sync.SCHEMA, "files": entries or [entry()]}
    path = tmp_path / "vendor.lock.json"
    path.write_text(json.dumps(value) + "\n", encoding="utf-8")
    return path, value


def test_public_repository_page_record_reads_octolytics_meta(monkeypatch):
    html = (
        '<meta name="octolytics-dimension-repository_id" content="739348522" />'
        '<meta name="octolytics-dimension-repository_nwo" content="owner/demo" />'
        '<meta name="octolytics-dimension-repository_public" content="true" />'
    ).encode("utf-8")
    monkeypatch.setattr(sync, "_public_http_get", lambda url: html)
    record = sync.public_repository_page_record("owner/demo")
    assert record["id"] == 739348522
    assert record["full_name"] == "owner/demo"
    assert record["private"] is False
    assert record["archived"] is False


def test_public_ref_sha_extracts_first_atom_commit(monkeypatch):
    sha = "a" * 40
    atom = (
        '<?xml version="1.0"?><feed>'
        '<entry><id>tag:github.com,2008:Commit/' + sha + '</id></entry>'
        '<entry><id>tag:github.com,2008:Commit/' + ("b" * 40) + '</id></entry>'
        '</feed>'
    ).encode("utf-8")
    monkeypatch.setattr(sync, "_public_http_get", lambda url: atom)
    assert sync.public_ref_sha("owner/repo", "main") == sha


def test_materialize_and_offline_check(tmp_path):
    path, value = lock(tmp_path)
    urls = []

    def get(url):
        urls.append(url)
        return b"old\n"

    result = sync.synchronize(path.name, tmp_path, "materialize", get=get)
    assert result["changed_paths"] == ["vendor/adapter.py"]
    assert urls == [f"https://raw.githubusercontent.com/myon-bioinformatics/xprobe/{OLD}/scripts/adapter.py"]
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"old\n"
    assert json.loads(path.read_text(encoding="utf-8")) == value
    no_network = lambda url: pytest.fail("network used for valid local files")
    assert not sync.synchronize(path.name, tmp_path, "check", get=no_network)["changed_paths"]
    assert not sync.synchronize(path.name, tmp_path, "materialize", get=no_network)["changed_paths"]


@pytest.mark.parametrize("status", [403, 429, 502, 503, 504])
@pytest.mark.parametrize("mixed_commits", [False, True])
def test_locked_materialize_http_fallback_uses_exact_public_git_commits(tmp_path, monkeypatch, status, mixed_commits):
    from urllib.error import HTTPError
    repo = tmp_path / "upstream"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args]).decode().strip()
    git("init", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    (repo / "module.py").write_bytes(b"locked source\n")
    (repo / "LICENSE").write_bytes(b"license\n")
    git("add", "."); git("commit", "-m", "locked")
    first = git("rev-parse", "HEAD")
    # main moves: materialize must still retrieve the historical source.
    (repo / "module.py").write_bytes(b"new source, not requested\n")
    git("commit", "-am", "new main")
    second = git("rev-parse", "HEAD")
    entries = [entry(b"locked source\n", "module.py", "vendor/module.py"),
               entry(b"license\n", "LICENSE", "vendor/LICENSE")]
    entries[0]["commit"] = first
    entries[1]["commit"] = second if mixed_commits else first
    path, _ = lock(tmp_path, entries)
    before = path.read_bytes()
    actual = sync._public_git_snapshot
    calls = []
    def snapshot(repository, commit, sources):
        calls.append(commit)
        return actual(repository, commit, sources, remote=repo.as_uri())
    monkeypatch.setattr(sync, "_public_git_snapshot", snapshot)
    urls = []
    def limited(url):
        urls.append(url)
        raise HTTPError(url, status, "limited", {}, None)
    sync.synchronize(path.name, tmp_path, "materialize", get=limited)
    assert calls == ([first, second] if mixed_commits else [first])
    assert len(urls) == len(calls)
    assert all(url.startswith("https://raw.githubusercontent.com/") for url in urls)
    assert (tmp_path / "vendor/module.py").read_bytes() == b"locked source\n"
    assert (tmp_path / "vendor/LICENSE").read_bytes() == b"license\n"
    assert path.read_bytes() == before
    sync.synchronize(path.name, tmp_path, "check")


@pytest.mark.parametrize("status", [404, 500])
def test_locked_materialize_other_http_errors_do_not_fallback(tmp_path, monkeypatch, status):
    from urllib.error import HTTPError
    path, _ = lock(tmp_path)
    before = path.read_bytes()
    monkeypatch.setattr(sync, "_public_git_snapshot", lambda *args: pytest.fail("unexpected fallback"))
    def fail(url):
        raise HTTPError(url, status, "not a rate limit", {}, None)
    with pytest.raises(HTTPError):
        sync.synchronize(path.name, tmp_path, "materialize", get=fail)
    assert path.read_bytes() == before
    assert not (tmp_path / "vendor").exists()


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("failure", ["commit", "blob", "sha256", "git"])
def test_locked_fallback_failure_is_exit_two_without_partial_writes(tmp_path, monkeypatch, capsys, failure, status):
    from urllib.error import HTTPError
    entries = [entry(), entry(source="LICENSE", destination="vendor/LICENSE")]
    if failure == "sha256":
        entries[1]["sha256"] = "0" * 64
    path, _ = lock(tmp_path, entries)
    before = path.read_bytes()
    def limited(*args, **kwargs):
        raise HTTPError("https://raw.githubusercontent.com/", status, "unavailable", {}, None)
    def snapshot(repository, commit, sources):
        if failure == "git":
            raise ValueError(sync.PUBLIC_GIT_FETCH_ERROR) from sync._TransientPublicFetchError()
        files = {source: (sync.git_blob(b"old\n"), b"old\n") for source in sources}
        if failure == "blob":
            files["LICENSE"] = ("0" * 40, b"old\n")
        return (NEW if failure == "commit" else OLD), files
    monkeypatch.setattr(sync, "urlopen", limited)
    monkeypatch.setattr(sync, "_public_git_snapshot", snapshot)
    monkeypatch.setattr(sync.time, "sleep", lambda _seconds: None)
    assert sync.main(["materialize", "--root", str(tmp_path)]) == 2
    stderr = capsys.readouterr().err
    assert "vendor-sync:" in stderr
    if failure == "git":
        assert ("HTTP Error 503" if status == 503 else sync.PUBLIC_GIT_FETCH_ERROR) in stderr
    assert path.read_bytes() == before
    assert not (tmp_path / "vendor").exists()


@pytest.mark.parametrize("field", ["blob_sha", "sha256"])
def test_bad_digest_leaves_all_files_and_lock_unchanged(tmp_path, field):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    entries[1][field] = "0" * (40 if field == "blob_sha" else 64)
    path, _ = lock(tmp_path, entries)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    assert not (tmp_path / "vendor").exists()
    assert path.read_bytes() == before


def upstream(data, calls):
    def get(url):
        calls.append(url)
        if "/commits?" in url:
            return json.dumps([{"sha": NEW}]).encode()
        if "/contents/" in url:
            return json.dumps({"type": "file", "sha": sync.git_blob(data)}).encode()
        assert "/" + NEW + "/" in url
        return data
    return get


def test_update_refreshes_pin_and_bytes_without_executing_them(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    payload = b"raise RuntimeError('never import candidate')\n"
    calls = []
    result = sync.synchronize(path.name, tmp_path, "update", get=upstream(payload, calls))
    assert result["changed_paths"] == ["vendor/adapter.py", path.name]
    current = json.loads(path.read_text(encoding="utf-8"))["files"][0]
    assert current["commit"] == NEW
    assert current["sha256"] == hashlib.sha256(payload).hexdigest()
    assert (tmp_path / current["destination"]).read_bytes() == payload
    assert len(calls) == 3
    sync.synchronize(path.name, tmp_path, "check")


def test_update_no_churn_for_unrelated_upstream_commit(tmp_path):
    path, old = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before = path.read_bytes()
    assert not sync.synchronize(path.name, tmp_path, "update", get=upstream(b"old\n", []))["changed_paths"]
    assert path.read_bytes() == before
    assert json.loads(before) == old


def test_group_resolves_one_commit_and_includes_license(tmp_path):
    path, _ = lock(tmp_path, [entry(), entry(source="LICENSE", destination="vendor/LICENSE")])
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    calls = []
    sync.synchronize(path.name, tmp_path, "update", get=upstream(b"new\n", calls))
    assert sum("/commits?" in url for url in calls) == 1
    assert {i["commit"] for i in json.loads(path.read_text(encoding="utf-8"))["files"]} == {NEW}
    assert (tmp_path / "vendor/LICENSE").read_bytes() == b"new\n"


def test_upstream_blob_mismatch_does_not_write(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before = path.read_bytes()
    get = upstream(b"good\n", [])
    def corrupt(url):
        return b"bad\n" if url.startswith("https://raw.") else get(url)
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.synchronize(path.name, tmp_path, "update", get=corrupt)
    assert path.read_bytes() == before
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"old\n"


@pytest.mark.parametrize("destination", ["/outside", "../outside", "vendor/../outside", "C:/outside", "a\\b", ".git/config"])
def test_unsafe_destinations_rejected_without_network(tmp_path, destination):
    path, _ = lock(tmp_path, [entry(destination=destination)])
    with pytest.raises(ValueError):
        sync.synchronize(path.name, tmp_path, "update", get=lambda url: pytest.fail("network"))


def test_symlink_and_manifest_collision(tmp_path):
    path, _ = lock(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    try:
        (tmp_path / "vendor").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("runner cannot create filesystem symlinks")
    with pytest.raises(ValueError, match="symlink"):
        sync.synchronize(path.name, tmp_path, "materialize")
    (tmp_path / "vendor").unlink()
    lock(tmp_path, [entry(destination=path.name)])
    with pytest.raises(ValueError, match="collides"):
        sync.synchronize(path.name, tmp_path, "update")


def test_duplicate_overlap_and_short_sha():
    item = entry()
    for entries in ([item, copy.deepcopy(item)], [item, entry(destination="vendor/adapter.py/nested")],
                    [{**item, "commit": "1234567"}]):
        with pytest.raises(ValueError):
            sync.validate({"schema": sync.SCHEMA, "files": entries})


def test_cli_help_has_no_side_effects_and_missing_file_is_red(tmp_path):
    script = Path(sync.__file__).resolve()
    help_result = run_cli(script, "--help", cwd=tmp_path)
    assert help_result.returncode == 0
    assert "audit-merged-pins" in help_result.stdout
    assert "run-parent-child-ci" in help_result.stdout
    assert not list(tmp_path.iterdir())
    result = run_cli(script, "check", cwd=tmp_path)
    assert result.returncode == 2
    assert result.stderr.startswith("vendor-sync:")


def test_update_rejects_local_edits_before_network(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    file = tmp_path / "vendor/adapter.py"
    file.write_bytes(b"local edit\n")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.synchronize(path.name, tmp_path, "update", get=lambda url: pytest.fail("network"))
    assert file.read_bytes() == b"local edit\n"
    assert path.read_bytes() == before


def test_atomic_preserves_executable_mode_and_defaults_readable(tmp_path):
    existing = tmp_path / "existing.py"
    existing.write_bytes(b"old")
    existing.chmod(0o755)
    sync._atomic(existing, b"new")
    if sys.platform != "win32":
        assert existing.stat().st_mode & 0o777 == 0o755
    fresh = tmp_path / "fresh.py"
    sync._atomic(fresh, b"new")
    if sys.platform != "win32":
        assert fresh.stat().st_mode & 0o777 == 0o644


def test_casefold_manifest_collision(tmp_path):
    path, _ = lock(tmp_path, [entry(destination="VENDOR.LOCK.JSON")])
    with pytest.raises(ValueError, match="collides"):
        sync.synchronize(path.name, tmp_path, "materialize")


def test_slash_ref_query_and_empty_commit_list(tmp_path):
    item = entry()
    item["ref"] = "feature/adapter"
    path, _ = lock(tmp_path, [item])
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    calls = []
    sync.synchronize(path.name, tmp_path, "update", get=upstream(b"old\n", calls))
    assert calls[0] == "https://api.github.com/repos/myon-bioinformatics/xprobe/commits?sha=feature%2Fadapter&per_page=1"
    before = path.read_bytes()
    with pytest.raises(ValueError, match="no commits"):
        sync.synchronize(path.name, tmp_path, "update", get=lambda url: b"[]")
    assert path.read_bytes() == before


@pytest.mark.parametrize('limited_at', ['resolve', 'metadata'])
def test_rate_limit_falls_back_to_public_git_without_repo_writes(tmp_path, monkeypatch, limited_at):
    from urllib.error import HTTPError

    consumer = tmp_path / 'consumer'
    consumer.mkdir()
    path, _ = lock(consumer, [entry(), entry(source='LICENSE', destination='vendor/LICENSE')])
    sync.synchronize(path.name, consumer, 'materialize', get=lambda url: b'old\n')
    upstream_repo = tmp_path / 'upstream'
    upstream_repo.mkdir()

    def git(*args):
        return subprocess.check_output(['git', '-C', str(upstream_repo), *args]).decode().strip()

    git('init', '-b', 'main')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    (upstream_repo / 'scripts').mkdir()
    (upstream_repo / 'scripts/adapter.py').write_bytes(b'new source\n')
    (upstream_repo / 'LICENSE').write_bytes(b'new license\n')
    git('add', '.')
    git('commit', '-m', 'candidate')
    sha = git('rev-parse', 'HEAD')
    refs_before = git('show-ref')
    snapshot = sync._public_git_snapshot
    fallback_refs = []

    def public_snapshot(repository, ref, sources):
        fallback_refs.append(ref)
        return snapshot(repository, ref, sources, remote=upstream_repo.as_uri())

    def limited(url):
        if limited_at == 'metadata' and '/commits?' in url:
            return json.dumps([{'sha': sha}]).encode()
        raise HTTPError(url, 403, 'rate limit exceeded', {}, None)

    monkeypatch.setattr(sync, '_public_git_snapshot', public_snapshot)
    result = sync.synchronize(path.name, consumer, 'update', get=limited)
    assert fallback_refs == (['main'] if limited_at == 'resolve' else [sha])
    assert result['changed_paths'] == ['vendor/adapter.py', 'vendor/LICENSE', path.name]
    assert (consumer / 'vendor/adapter.py').read_bytes() == b'new source\n'
    assert (consumer / 'vendor/LICENSE').read_bytes() == b'new license\n'
    assert {i['commit'] for i in json.loads(path.read_text())['files']} == {sha}
    sync.synchronize(path.name, consumer, 'check')
    assert git('show-ref') == refs_before
    assert not (consumer / '.git').exists()


def test_rate_limit_git_failure_is_nonzero_without_fallback_to_old_bytes(tmp_path, monkeypatch, capsys):
    from urllib.error import HTTPError

    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, 'materialize', get=lambda url: b'old\n')
    before = path.read_bytes()
    def rate_limited(request, timeout):
        raise HTTPError(request.full_url, 403, 'rate limit exceeded', {}, None)
    def unavailable(*args):
        raise ValueError('public Git fetch/read failed')
    monkeypatch.setattr(sync, 'urlopen', rate_limited)
    monkeypatch.setattr(sync, '_public_git_snapshot', unavailable)
    assert sync.main(['update', '--root', str(tmp_path)]) == 2
    assert 'public Git fetch/read failed' in capsys.readouterr().err
    assert path.read_bytes() == before
    assert (tmp_path / 'vendor/adapter.py').read_bytes() == b'old\n'


@pytest.mark.parametrize('stage', ['metadata', 'raw'])
def test_fallback_commit_mismatch_does_not_write(tmp_path, monkeypatch, stage):
    from urllib.error import HTTPError
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, 'materialize', get=lambda url: b'old\n')
    before = path.read_bytes()
    def get(url):
        if '/commits?' in url:
            return json.dumps([{'sha': NEW}]).encode()
        if stage == 'raw' and '/contents/' in url:
            return json.dumps({'type': 'file', 'sha': sync.git_blob(b'new\n')}).encode()
        raise HTTPError(url, 429, 'limited', {}, None)
    monkeypatch.setattr(sync, '_public_git_snapshot', lambda *args: (OLD, {'scripts/adapter.py': (sync.git_blob(b'new\n'), b'new\n')}))
    with pytest.raises(ValueError, match='does not match resolved SHA'):
        sync.synchronize(path.name, tmp_path, 'update', get=get)
    assert path.read_bytes() == before
    assert (tmp_path / 'vendor/adapter.py').read_bytes() == b'old\n'


@pytest.mark.parametrize('code', [404, 500])
def test_non_rate_limit_http_error_is_red_without_git(tmp_path, monkeypatch, capsys, code):
    from urllib.error import HTTPError
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, 'materialize', get=lambda url: b'old\n')
    before = path.read_bytes()
    def fail(request, timeout):
        raise HTTPError(request.full_url, code, 'unavailable', {}, None)
    monkeypatch.setattr(sync, 'urlopen', fail)
    monkeypatch.setattr(sync, '_public_git_snapshot', lambda *args: pytest.fail('unexpected Git fallback'))
    assert sync.main(['update', '--root', str(tmp_path)]) == 2
    assert 'HTTP Error' in capsys.readouterr().err
    assert path.read_bytes() == before


def test_metadata_git_failure_is_red_and_retains_baseline(tmp_path, monkeypatch, capsys):
    from urllib.error import HTTPError
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, 'materialize', get=lambda url: b'old\n')
    before = path.read_bytes()
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size): return json.dumps([{'sha': NEW}]).encode()
    def get(request, timeout):
        if '/commits?' in request.full_url: return Response()
        raise HTTPError(request.full_url, 403, 'limited', {}, None)
    def fail(*args): raise ValueError('public Git fetch/read failed')
    monkeypatch.setattr(sync, 'urlopen', get)
    monkeypatch.setattr(sync, '_public_git_snapshot', fail)
    assert sync.main(['update', '--root', str(tmp_path)]) == 2
    assert 'public Git fetch/read failed' in capsys.readouterr().err
    assert path.read_bytes() == before
    assert (tmp_path / 'vendor/adapter.py').read_bytes() == b'old\n'


@pytest.mark.parametrize('kind', ['missing', 'symlink', 'submodule', 'large', 'credentials'])
def test_public_git_snapshot_boundaries(tmp_path, monkeypatch, kind):
    import os
    repo = tmp_path / 'origin'
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args]).decode().strip()
    git('init', '-b', 'main')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    (repo / 'module.py').write_bytes(b'new source\n')
    (repo / 'LICENSE').write_bytes(b'license\n')
    git('add', '.')
    git('commit', '-m', 'source')
    if kind in ('symlink', 'submodule'):
        obj = git('hash-object', 'LICENSE') if kind == 'symlink' else git('rev-parse', 'HEAD')
        git('update-index', '--cacheinfo', ('120000' if kind == 'symlink' else '160000') + ',' + obj + ',LICENSE')
        git('commit', '-m', 'nonregular')
    if kind == 'missing':
        git('rm', 'LICENSE'); git('commit', '-m', 'missing')
    before = git('show-ref')
    calls = []
    actual = subprocess.run
    def observe(argv, **kwargs):
        calls.append((argv, kwargs['env']))
        return actual(argv, **kwargs)
    monkeypatch.setattr(sync.subprocess, 'run', observe)
    monkeypatch.setenv('GIT_DIR', str(tmp_path / 'do-not-touch'))
    monkeypatch.setenv('GIT_CONFIG_PARAMETERS', "'credential.helper=evil'")
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GIT_CONFIG_KEY_0', 'http.extraHeader')
    monkeypatch.setenv('GIT_CONFIG_VALUE_0', 'Authorization: forbidden')
    if kind == 'large': monkeypatch.setattr(sync, 'MAX_BYTES', 3)
    if kind == 'credentials':
        sha, files = sync._public_git_snapshot('owner/repo', 'refs/heads/main', ['module.py', 'LICENSE'], remote=repo.as_uri())
        assert files['LICENSE'][1] == b'license\n'
    else:
        with pytest.raises(ValueError, match='byte limit' if kind == 'large' else 'regular file'):
            sync._public_git_snapshot('owner/repo', 'refs/heads/main', ['module.py', 'LICENSE'], remote=repo.as_uri())
    assert calls
    for argv, env in calls:
        assert 'credential.helper=' in argv and 'http.extraHeader=' in argv and 'core.askPass=' in argv
        assert env['GIT_TERMINAL_PROMPT'] == '0' and env['GIT_CONFIG_NOSYSTEM'] == '1'
        assert env['GIT_CONFIG_GLOBAL'] == os.devnull
        assert not any(k in env for k in ('GIT_DIR', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_KEY_0', 'GIT_CONFIG_VALUE_0'))
        assert not Path(argv[argv.index('-C') + 1]).exists()
    assert not (tmp_path / 'do-not-touch').exists()


def test_promote_returns_identity_receipt_and_verified_baseline(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    payload = b"new promoted source\n"
    result = sync.promote(path.name, tmp_path, get=upstream(payload, []))
    assert result["schema"] == "vendor-promotion/1"
    assert result["changed_paths"] == ["vendor/adapter.py", path.name]
    assert len(result["promoted"]) == 1
    receipt = result["promoted"][0]
    assert receipt["destination"] == "vendor/adapter.py"
    assert receipt["old_commit"] == OLD
    assert receipt["new_commit"] == NEW
    assert receipt["new_blob_sha"] == sync.git_blob(payload)
    assert receipt["new_sha256"] == hashlib.sha256(payload).hexdigest()
    assert not sync.synchronize(path.name, tmp_path, "check")["changed_paths"]
    assert not sync.synchronize(path.name, tmp_path, "update", get=upstream(payload, []))["changed_paths"]


def test_promote_source_and_license_share_verified_commit(tmp_path):
    entries = [entry(source="module.py", destination="vendor/module.py"),
               entry(source="LICENSE", destination="vendor/LICENSE")]
    path, _ = lock(tmp_path, entries)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    result = sync.promote(path.name, tmp_path, get=upstream(b"new\n", []))
    assert {row["new_commit"] for row in result["promoted"]} == {NEW}
    assert {row["destination"] for row in result["promoted"]} == {"vendor/module.py", "vendor/LICENSE"}
    sync.synchronize(path.name, tmp_path, "check")


def test_promote_noop_has_empty_receipt(tmp_path):
    path, before = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    result = sync.promote(path.name, tmp_path, get=upstream(b"old\n", []))
    assert result["changed_paths"] == []
    assert result["promoted"] == []
    assert json.loads(path.read_text()) == before


def test_promote_rejects_dirty_baseline_before_network(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    (tmp_path / "vendor/adapter.py").write_bytes(b"local edit\n")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.promote(path.name, tmp_path, get=lambda url: pytest.fail("network"))
    assert path.read_bytes() == before
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"local edit\n"


def test_promote_resolution_failure_leaves_baseline_unchanged(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before_lock = path.read_bytes()
    before_file = (tmp_path / "vendor/adapter.py").read_bytes()
    def fail(url):
        if "/commits?" in url:
            raise ValueError("resolution failed")
        return b"unexpected"
    with pytest.raises(ValueError, match="resolution failed"):
        sync.promote(path.name, tmp_path, get=fail)
    assert path.read_bytes() == before_lock
    assert (tmp_path / "vendor/adapter.py").read_bytes() == before_file


def test_promote_cli_help_exposes_explicit_mode(tmp_path):
    script = Path(sync.__file__).resolve()
    result = run_cli(script, "--help", cwd=tmp_path)
    assert result.returncode == 0
    assert "promote" in result.stdout
    assert "run-parent-child-ci" in result.stdout


def test_promote_cli_success_path_emits_receipt(tmp_path, capsys):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    assert sync.main(["promote", "--root", str(tmp_path)], get=upstream(b"new\n", [])) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["schema"] == "vendor-promotion/1"
    assert receipt["promoted"][0]["new_commit"] == NEW
    sync.synchronize(path.name, tmp_path, "check")


def test_promote_receipt_is_machine_readable(tmp_path):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    result = sync.promote(path.name, tmp_path, get=upstream(b"new\n", []))
    encoded = json.dumps(result, sort_keys=True)
    decoded = json.loads(encoded)
    assert decoded["schema"] == "vendor-promotion/1"
    assert decoded["promoted"][0]["new_commit"] == NEW


def test_promote_rolls_back_partial_filesystem_write_failure(tmp_path, monkeypatch):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    path, _ = lock(tmp_path, entries)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before_lock = path.read_bytes()
    before_one = (tmp_path / "vendor/one.py").read_bytes()
    before_two = (tmp_path / "vendor/two.py").read_bytes()
    real_atomic = sync._atomic
    writes = 0
    failed = False
    def flaky(target, data):
        nonlocal writes, failed
        writes += 1
        if not failed and writes == 2:
            failed = True
            raise OSError("simulated second write failure")
        return real_atomic(target, data)
    monkeypatch.setattr(sync, "_atomic", flaky)
    with pytest.raises(OSError, match="simulated second write failure"):
        sync.promote(path.name, tmp_path, get=upstream(b"new\n", []))
    assert path.read_bytes() == before_lock
    assert (tmp_path / "vendor/one.py").read_bytes() == before_one
    assert (tmp_path / "vendor/two.py").read_bytes() == before_two
    sync.synchronize(path.name, tmp_path, "check")


def test_enroll_places_only_missing_locked_files(tmp_path):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    path, _ = lock(tmp_path, entries)
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/one.py").write_bytes(b"old\n")
    result = sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: b"old\n")
    assert result["changed_paths"] == ["vendor/two.py"]
    assert (tmp_path / "vendor/one.py").read_bytes() == b"old\n"
    assert (tmp_path / "vendor/two.py").read_bytes() == b"old\n"
    sync.synchronize(path.name, tmp_path, "check")


@pytest.mark.parametrize("missing_first", [False, True])
def test_enroll_rejects_existing_mismatch_before_network_or_write(tmp_path, missing_first):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    if missing_first:
        entries.reverse()
    path, _ = lock(tmp_path, entries)
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/one.py").write_bytes(b"local edit\n")
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: pytest.fail("network used"))
    assert (tmp_path / "vendor/one.py").read_bytes() == b"local edit\n"
    assert not (tmp_path / "vendor/two.py").exists()


def test_enroll_is_noop_when_all_locked_files_exist(tmp_path, monkeypatch):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    target = tmp_path / "vendor/adapter.py"
    before = target.stat()
    monkeypatch.setattr(sync, "_atomic", lambda *args: pytest.fail("replacement used"))
    monkeypatch.setattr(sync, "_create", lambda *args: pytest.fail("creation used"))
    result = sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: pytest.fail("network used"))
    assert result["changed_paths"] == []
    after = target.stat()
    assert (after.st_ino, after.st_mtime_ns, after.st_mode) == (before.st_ino, before.st_mtime_ns, before.st_mode)


def test_enroll_download_failure_leaves_all_missing_files_absent(tmp_path):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    path, _ = lock(tmp_path, entries)
    calls = 0
    def getter(url):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("second download failed")
        return b"old\n"
    with pytest.raises(OSError, match="second download failed"):
        sync.synchronize(path.name, tmp_path, "enroll", get=getter)
    assert not (tmp_path / "vendor/one.py").exists()
    assert not (tmp_path / "vendor/two.py").exists()


def test_enroll_rejects_symlink_destination_before_network(tmp_path):
    path, _ = lock(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"old\n")
    target = tmp_path / "vendor/adapter.py"
    target.parent.mkdir()
    try:
        target.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="symlink destination"):
        sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: pytest.fail("network used"))
    assert outside.read_bytes() == b"old\n"


@pytest.mark.parametrize("status", [403, 429])
def test_enroll_fallback_fetches_only_initially_missing_sources(tmp_path, monkeypatch, status):
    from urllib.error import HTTPError
    entries = [entry(source="existing.py", destination="vendor/existing.py"),
               entry(source="module.py", destination="vendor/module.py"),
               entry(source="LICENSE", destination="vendor/LICENSE")]
    path, _ = lock(tmp_path, entries)
    (tmp_path / "vendor").mkdir()
    existing = tmp_path / "vendor/existing.py"
    existing.write_bytes(b"old\n")
    before = existing.stat()
    snapshots = []
    urls = []
    def snapshot(repository, commit, sources):
        snapshots.append((repository, commit, sources))
        assert sources == ["module.py", "LICENSE"]
        return commit, {source: (sync.git_blob(b"old\n"), b"old\n") for source in sources}
    def limited(url):
        urls.append(url)
        raise HTTPError(url, status, "limited", {}, None)
    monkeypatch.setattr(sync, "_public_git_snapshot", snapshot)
    result = sync.synchronize(path.name, tmp_path, "enroll", get=limited)
    assert snapshots == [(entries[0]["repository"], OLD, ["module.py", "LICENSE"])]
    assert urls == [f"https://raw.githubusercontent.com/myon-bioinformatics/xprobe/{OLD}/module.py"]
    assert result["changed_paths"] == ["vendor/module.py", "vendor/LICENSE"]
    after = existing.stat()
    assert (after.st_ino, after.st_mtime_ns, after.st_mode) == (before.st_ino, before.st_mtime_ns, before.st_mode)
    sync.synchronize(path.name, tmp_path, "check")


@pytest.mark.parametrize("field", ["blob_sha", "sha256"])
def test_enroll_second_digest_failure_leaves_all_destinations_absent(tmp_path, field):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    entries[1][field] = "0" * (40 if field == "blob_sha" else 64)
    path, _ = lock(tmp_path, entries)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: b"old\n")
    assert not (tmp_path / "vendor").exists()
    assert path.read_bytes() == before


@pytest.mark.parametrize("late_destination", ["vendor/one.py", "vendor/two.py"])
@pytest.mark.parametrize("late_data", [b"local edit\n", b"old\n"])
def test_enroll_rechecks_destinations_created_during_downloads(tmp_path, late_destination, late_data):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    path, _ = lock(tmp_path, entries)
    late = tmp_path / late_destination
    calls = []
    def get(url):
        if not calls:
            late.parent.mkdir()
            late.write_bytes(late_data)
        calls.append(url)
        return b"old\n"
    if late_data != b"old\n":
        with pytest.raises(ValueError, match="digest mismatch"):
            sync.synchronize(path.name, tmp_path, "enroll", get=get)
        assert sorted(p.relative_to(tmp_path).as_posix() for p in late.parent.iterdir()) == [late_destination]
    else:
        result = sync.synchronize(path.name, tmp_path, "enroll", get=get)
        assert result["changed_paths"] == [i["destination"] for i in entries if i["destination"] != late_destination]
        sync.synchronize(path.name, tmp_path, "check")
    assert late.read_bytes() == late_data
    assert len(calls) == 2


@pytest.mark.parametrize("late_data", [b"local edit\n", b"old\n"])
def test_enroll_create_never_replaces_file_at_install_boundary(tmp_path, monkeypatch, late_data):
    path, _ = lock(tmp_path)
    target = tmp_path / "vendor/adapter.py"
    link = sync.os.link
    calls = []
    def appearing_file(source, destination):
        assert Path(destination) == target
        target.write_bytes(late_data)
        calls.append(destination)
        return link(source, destination)
    monkeypatch.setattr(sync.os, "link", appearing_file)
    if late_data != b"old\n":
        with pytest.raises(ValueError, match="digest mismatch"):
            sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: b"old\n")
    else:
        result = sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: b"old\n")
        assert result["changed_paths"] == []
        sync.synchronize(path.name, tmp_path, "check")
    assert len(calls) == 1
    assert target.read_bytes() == late_data
    assert list(target.parent.iterdir()) == [target]


def test_enroll_rejects_parent_symlink_created_during_download_before_writes(tmp_path):
    path, _ = lock(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    def get(url):
        try:
            (tmp_path / "vendor").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
        return b"old\n"
    with pytest.raises(ValueError, match="symlink destination"):
        sync.synchronize(path.name, tmp_path, "enroll", get=get)
    assert list(outside.iterdir()) == []


def test_enroll_partial_filesystem_failure_can_resume_without_rewriting(tmp_path, monkeypatch):
    entries = [entry(source="one.py", destination="vendor/one.py"),
               entry(source="two.py", destination="vendor/two.py")]
    path, _ = lock(tmp_path, entries)
    create = sync._create
    def fail_second(target, data):
        if target.name == "two.py":
            raise OSError("second placement failed")
        return create(target, data)
    monkeypatch.setattr(sync, "_create", fail_second)
    with pytest.raises(OSError, match="second placement failed"):
        sync.synchronize(path.name, tmp_path, "enroll", get=lambda url: b"old\n")
    first = tmp_path / "vendor/one.py"
    before = first.stat()
    assert first.read_bytes() == b"old\n"
    assert not (tmp_path / "vendor/two.py").exists()
    monkeypatch.setattr(sync, "_create", create)
    urls = []
    def get(url):
        urls.append(url)
        return b"old\n"
    result = sync.synchronize(path.name, tmp_path, "enroll", get=get)
    assert result["changed_paths"] == ["vendor/two.py"]
    assert len(urls) == 1 and urls[0].endswith("/two.py")
    after = first.stat()
    assert (after.st_ino, after.st_mtime_ns, after.st_mode) == (before.st_ino, before.st_mtime_ns, before.st_mode)
    sync.synchronize(path.name, tmp_path, "check")


def test_evidence_membership_and_receipts(tmp_path):
    entries = [entry(source="z.py", destination="vendor/z.py"),
               entry(source="LICENSE", destination="vendor/LICENSE")]
    path, _ = lock(tmp_path, entries)
    result = sync.evidence(path.name, tmp_path, runtime=["reports/z.json", "reports/a.json", "reports/z.json"])
    assert result == {"schema": "vendor-evidence/1",
                      "locked": ["vendor.lock.json", "vendor/LICENSE", "vendor/z.py"],
                      "runtime": ["reports/a.json", "reports/z.json"]}
    with pytest.raises(ValueError, match="collides"):
        sync.evidence(path.name, tmp_path, runtime=["vendor/z.py"])


def test_evidence_cli_offline(tmp_path, capsys):
    path, _ = lock(tmp_path)
    def no_network(url):
        pytest.fail("network used")
    assert sync.main(["evidence", "--root", str(tmp_path), "--runtime-evidence", "vendor-promotion.json"], get=no_network) == 0
    assert json.loads(capsys.readouterr().out)["runtime"] == ["vendor-promotion.json"]


def _staging_left(root):
    return sorted(p.name for p in root.iterdir() if p.name.startswith(".vendor-recreate-"))


def test_recreate_downloads_even_valid_copies_and_replaces_them(tmp_path):
    """recreate(): the checkout copy is valid, yet the bytes still come from GitHub (empty staging), then replace it."""
    path, value = lock(tmp_path)
    placed = tmp_path / "vendor/adapter.py"
    placed.parent.mkdir()
    placed.write_bytes(b"old\n")
    before = placed.stat().st_ino
    urls = []

    def get(url):
        urls.append(url)
        return b"old\n"

    result = sync.recreate(path.name, tmp_path, get=get)
    assert result == {"schema": sync.SCHEMA, "mode": "recreate", "changed_paths": [], "recreated": ["vendor/adapter.py"]}
    assert urls == [f"https://raw.githubusercontent.com/myon-bioinformatics/xprobe/{OLD}/scripts/adapter.py"]
    assert placed.read_bytes() == b"old\n" and placed.stat().st_ino != before    # a new file took its place
    assert json.loads(path.read_text(encoding="utf-8")) == value and _staging_left(tmp_path) == []


@pytest.mark.parametrize("served", [b"tampered\n", None])
def test_recreate_failure_keeps_the_checked_in_files(tmp_path, served):
    """A digest mismatch or a failed download stops before any move: the checkout keeps its verified copy, no staging is left."""
    path, _ = lock(tmp_path, [entry(), entry(b"two\n", source="scripts/two.py", destination="vendor/two.py")])
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/adapter.py").write_bytes(b"old\n")
    (tmp_path / "vendor/two.py").write_bytes(b"two\n")

    def get(url):
        if served is None:
            raise sync.HTTPError(url, 404, "Not Found", {}, None)
        return served if url.endswith("/two.py") else b"old\n"

    with pytest.raises((ValueError, sync.HTTPError)):
        sync.recreate(path.name, tmp_path, get=get)
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"old\n" and (tmp_path / "vendor/two.py").read_bytes() == b"two\n"
    assert _staging_left(tmp_path) == []


@pytest.mark.parametrize(
    "statuses, served, completed, attempts",
    [
        ([503], b"old\n", True, 2),
        ([503], b"tampered\n", False, 2),
        ([503, 503, 503], b"old\n", True, 3),
        ([404], b"old\n", False, 1),
    ],
)
def test_recreate_retries_transient_locked_source(
    tmp_path, monkeypatch, capsys, statuses, served, completed, attempts,
):
    from io import BytesIO

    path, _ = lock(tmp_path)
    placed = tmp_path / "vendor/adapter.py"
    placed.parent.mkdir()
    placed.write_bytes(b"old\n")
    before_manifest = path.read_bytes()
    before_inode = placed.stat().st_ino
    urls = []
    sleeps = []
    responses = iter(statuses)

    def get(request, timeout):
        urls.append(request.full_url)
        status = next(responses, None)
        if status is not None:
            raise sync.HTTPError(request.full_url, status, "unavailable", {}, None)
        return BytesIO(served)

    monkeypatch.setattr(sync, "urlopen", get)
    monkeypatch.setattr(sync.time, "sleep", sleeps.append)
    def snapshot(repository, commit, sources):
        assert statuses == [503, 503, 503]
        assert (repository, commit, sources) == ("myon-bioinformatics/xprobe", OLD, ["scripts/adapter.py"])
        return commit, {sources[0]: (sync.git_blob(b"old\n"), b"old\n")}

    monkeypatch.setattr(sync, "_public_git_snapshot", snapshot)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    result = sync.main(["recreate", "--root", str(tmp_path)])
    assert "::error::" not in capsys.readouterr().err
    assert result == (0 if completed else 2)
    assert urls == [
        f"https://raw.githubusercontent.com/myon-bioinformatics/xprobe/{OLD}/scripts/adapter.py"
    ] * attempts
    assert sleeps == list(sync.PUBLIC_FETCH_RETRY_DELAYS_SEC[:attempts - 1])
    assert path.read_bytes() == before_manifest
    assert placed.read_bytes() == b"old\n"
    assert (placed.stat().st_ino != before_inode) == completed
    assert _staging_left(tmp_path) == []



@pytest.mark.parametrize("actions, url, expected_host", [
    ("true", "https://api.github.com/repos/private?token=opaque-secret", "api.github.com"),
    ("true", "https://private-user:opaque-secret@unknown.invalid/path", "unknown"),
    ("false", "https://raw.githubusercontent.com/path", None),
])
def test_terminal_http_annotation_is_actions_only_and_host_only(
    tmp_path, monkeypatch, capsys, actions, url, expected_host,
):
    path, _ = lock(tmp_path)
    placed = tmp_path / "vendor/adapter.py"
    placed.parent.mkdir()
    placed.write_bytes(b"old\n")
    before = path.read_bytes()
    monkeypatch.setenv("GITHUB_ACTIONS", actions)

    def unavailable(*args):
        raise ValueError(sync.PUBLIC_GIT_FETCH_ERROR) from sync._TransientPublicFetchError()

    monkeypatch.setattr(sync, "_public_git_snapshot", unavailable)

    def get(_url):
        raise sync.HTTPError(url, 503, "Backend.max_conn reached", {}, None)

    assert sync.main(["recreate", "--root", str(tmp_path)], get=get) == 2
    captured = capsys.readouterr()
    annotations = [line for line in captured.err.splitlines() if line.startswith("::error::")]
    assert annotations == ([f"::error::vendor_sync HTTP 503 host={expected_host}"] if expected_host else [])
    assert "opaque-secret" not in captured.err and "private-user" not in captured.err
    assert captured.out == ""
    assert path.read_bytes() == before and placed.read_bytes() == b"old\n"
    assert _staging_left(tmp_path) == []


def test_recreate_refuses_an_edited_checkout_before_the_network(tmp_path):
    path, _ = lock(tmp_path)
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/adapter.py").write_bytes(b"edited\n")
    with pytest.raises(ValueError, match="digest mismatch"):
        sync.recreate(path.name, tmp_path, get=lambda url: pytest.fail("network used for an edited checkout"))
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"edited\n"


def test_recreate_with_a_manifest_in_a_subdirectory_and_from_the_cli(tmp_path, capsys):
    """flutter_navigation_basic keeps python/vendor.lock.json; destinations stay relative to the root."""
    (tmp_path / "python").mkdir()
    path, _ = lock(tmp_path / "python")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/adapter.py").write_bytes(b"old\n")
    assert sync.main(["recreate", "--root", str(tmp_path), "--manifest", "python/vendor.lock.json"], get=lambda url: b"old\n") == 0
    assert json.loads(capsys.readouterr().out)["recreated"] == ["vendor/adapter.py"]
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"old\n" and _staging_left(tmp_path) == []
    assert sync.main(["recreate", "--root", str(tmp_path), "--manifest", "python/vendor.lock.json"], get=lambda url: b"bad\n") == 2
    assert "digest mismatch" in capsys.readouterr().err


def test_recreate_partial_replace_failure_is_per_file_atomic(tmp_path, monkeypatch):
    path, value = lock(tmp_path, [entry(), entry(b"two\n", source="scripts/two.py", destination="vendor/two.py")])
    (tmp_path / "vendor").mkdir()
    first = tmp_path / "vendor/adapter.py"
    second = tmp_path / "vendor/two.py"
    first.write_bytes(b"old\n")
    second.write_bytes(b"two\n")
    manifest_before = path.read_bytes()
    first_inode, second_inode = first.stat().st_ino, second.stat().st_ino
    original_replace = sync.os.replace

    def fail_second_destination(source, destination):
        if Path(destination) == second:
            raise OSError("injected placement failure")
        return original_replace(source, destination)

    monkeypatch.setattr(sync.os, "replace", fail_second_destination)
    with pytest.raises(OSError, match="injected placement failure"):
        sync.recreate(path.name, tmp_path, get=lambda url: b"old\n" if url.endswith("adapter.py") else b"two\n")

    # Replacement is atomic per file, not a transaction across the full manifest.
    assert first.read_bytes() == b"old\n" and first.stat().st_ino != first_inode
    assert second.read_bytes() == b"two\n" and second.stat().st_ino == second_inode
    assert path.read_bytes() == manifest_before and json.loads(path.read_text(encoding="utf-8")) == value
    assert _staging_left(tmp_path) == []


def two_entries(tmp_path):
    entries = [entry(), entry(source="scripts/other.py", destination="vendor/other.py")]
    for item in entries:
        item["ref"] = OLD
    path, value = lock(tmp_path, entries)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    return path, value


def test_update_only_moves_the_selected_destination(tmp_path):
    path, before = two_entries(tmp_path)
    calls = []
    result = sync.synchronize(path.name, tmp_path, "update", get=upstream(b"new\n", calls),
                              only=["vendor/adapter.py"], to_ref=NEW)
    after = json.loads(path.read_text(encoding="utf-8"))["files"]
    assert result["changed_paths"] == ["vendor/adapter.py", path.name]
    assert (after[0]["ref"], after[0]["commit"]) == (NEW, NEW)
    assert after[0]["blob_sha"] == sync.git_blob(b"new\n")
    assert after[1] == before["files"][1]  # unrelated entry: no fetch, no rewrite
    assert (tmp_path / "vendor/other.py").read_bytes() == b"old\n"
    assert not any("other.py" in url for url in calls)
    sync.synchronize(path.name, tmp_path, "check")


def test_update_only_keeps_the_record_when_bytes_are_unchanged(tmp_path):
    path, _ = two_entries(tmp_path)
    before = path.read_bytes()
    result = sync.synchronize(path.name, tmp_path, "update", get=upstream(b"old\n", []),
                              only=["vendor/adapter.py"], to_ref=NEW)
    assert result["changed_paths"] == []
    assert path.read_bytes() == before


def test_update_only_rejects_unknown_destinations_and_misuse(tmp_path):
    path, _ = two_entries(tmp_path)
    with pytest.raises(ValueError, match="names no locked destination"):
        sync.synchronize(path.name, tmp_path, "update", get=lambda url: pytest.fail("network"), only=["vendor/missing.py"])
    with pytest.raises(ValueError, match="update only"):
        sync.synchronize(path.name, tmp_path, "check", only=["vendor/adapter.py"])


def test_update_to_ref_without_only_moves_every_row(tmp_path):
    # 🔁 --to-ref alone names every row: the new ref stays even where the bytes (and so the commit) do not move
    path, before = two_entries(tmp_path)
    result = sync.synchronize(path.name, tmp_path, "update", get=upstream(b"old\n", []), to_ref="main")
    after = json.loads(path.read_text(encoding="utf-8"))["files"]
    assert result["changed_paths"] == [path.name]
    assert [(row["ref"], row["commit"]) for row in after] == [("main", OLD), ("main", OLD)]
    sync.synchronize(path.name, tmp_path, "check")


def test_only_own_repositories_may_follow_main():
    own, other = entry(), dict(entry(), repository="someone/else")
    assert sync.follows_main(own) and not sync.follows_main(other)
    assert sync.pinned_or_following_main({"files": [own, dict(other, ref=OLD)]})
    assert not sync.pinned_or_following_main({"files": [other]})               # someone else's main: pin it
    assert not sync.pinned_or_following_main({"files": [dict(own, ref="dev")]})  # own, but not main


def upstream_proof(repository, head_sha, **overrides):
    return dict(repository=repository, head_sha=head_sha, event="push",
                state="success", run_id=17, attempt=1,
                required_jobs=["actual regression"]) | overrides


@pytest.fixture
def forward_ancestry(monkeypatch):
    """Synthetic forward history for tests exercising other parts of the updater."""
    import ci_status

    def compare(repo, base, head, **kwargs):
        return {"schema": "gh-identity-compare/1", "repository": repo,
                "base": base, "head": head, "base_sha": base, "merge_base_sha": base,
                "status": "ahead", "ahead_by": 1, "behind_by": 0}

    monkeypatch.setattr(ci_status.ghi, "compare_refs", compare)


@pytest.mark.parametrize("failure", [None, "commit", "blob", "transport"])
def test_follow_main_recovers_exhausted_raw_at_admitted_commit(tmp_path, monkeypatch, forward_ancestry, failure):
    path, _ = lock(tmp_path)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before = path.read_bytes()
    target = tmp_path / "vendor/adapter.py"
    data = b"new\n"
    blob = sync.git_blob(data)
    calls = []

    def get(url):
        if "/commits?" in url:
            return json.dumps([{"sha": NEW}]).encode()
        if "/contents/" in url:
            assert url.endswith("?ref=" + NEW)
            return json.dumps({"type": "file", "sha": blob}).encode()
        assert url == f"https://raw.githubusercontent.com/myon-bioinformatics/xprobe/{NEW}/scripts/adapter.py"
        raise ValueError(sync.PUBLIC_GIT_FETCH_ERROR) from sync._TransientPublicFetchError()

    def snapshot(repository, commit, sources):
        calls.append((repository, commit, sources))
        if failure == "transport":
            raise ValueError(sync.PUBLIC_GIT_FETCH_ERROR)
        revision = OLD if failure == "commit" else NEW
        result = ("a" * 40 if failure == "blob" else blob, data)
        return revision, {"scripts/adapter.py": result}

    monkeypatch.setattr(sync, "_public_git_snapshot", snapshot)
    if failure:
        message = {
            "commit": "commit does not match resolved SHA",
            "blob": "blob does not match source metadata",
            "transport": sync.PUBLIC_GIT_FETCH_ERROR,
        }[failure]
        with pytest.raises(ValueError, match=message):
            sync.follow_main(tmp_path, get=get, verify_main=upstream_proof)
        assert path.read_bytes() == before
        assert target.read_bytes() == b"old\n"
    else:
        result = sync.follow_main(tmp_path, get=get, verify_main=upstream_proof)
        assert result["lock"] == ["vendor/adapter.py", path.name]
        assert json.loads(path.read_bytes())["files"] == [dict(entry(data), commit=NEW)]
        assert target.read_bytes() == data
    assert calls == [("myon-bioinformatics/xprobe", NEW, ["scripts/adapter.py"])]


@pytest.mark.parametrize(
    ("status", "exception"),
    [(400, ValueError), (403, sync.PublicGitAccessBlocked), (404, sync.PublicGitNotFound)],
)
def test_update_source_does_not_retry_terminal_raw_responses(monkeypatch, status, exception):
    from urllib.error import HTTPError

    item = dict(entry(b"new\n"), commit=NEW)

    def get(url):
        if "/contents/" in url:
            return json.dumps({"type": "file", "sha": item["blob_sha"]}).encode()
        raise exception("terminal raw response") from HTTPError(url, status, "terminal", {}, None)

    def unexpected_snapshot(*_args):
        pytest.fail("terminal raw response must not fall back to Git")

    monkeypatch.setattr(sync, "_public_git_snapshot", unexpected_snapshot)
    with pytest.raises(exception, match="terminal raw response"):
        sync._update_source_bytes(item, get)


def test_follow_main_moves_own_sources_onto_main_and_keeps_other_pins(tmp_path, forward_ancestry):
    rows = [dict(entry(), ref=OLD), dict(entry(source="x.py", destination="vendor/x.py"), repository="someone/else", ref=OLD)]
    path, _ = lock(tmp_path, rows)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    flows = tmp_path / ".github/workflows"
    flows.mkdir(parents=True)
    pin, ext = "a" * 40, "b" * 40
    (flows / "ci.yml").write_text(
        f"env:\n  PSWB: pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@{pin}\n"
        f"jobs:\n  a:\n    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/r.yml@{pin} # 親\n"
        f"  b:\n    steps:\n      - uses: actions/checkout@{ext} # v7.0.1\n"
        f"        with:\n          repository: myon-bioinformatics/xprobe\n          ref: {pin}\n          path: x\n"
        f"      - uses: actions/checkout@{ext} # v7.0.1\n"
        f"        with:\n          repository: someone/else\n          ref: {pin}\n"
        f"      - uses: actions/checkout@{ext} # v7.0.1\n"
        f"        with:\n          repository: myon-bioinformatics/TaxOntOy\n          ref: {pin} # 📌 snapshot\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = []\n[dependency-groups]\n'
        f'test = ["pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@{pin}", "pytest"]\n'
        f'[tool.uv.sources]\nxprobe = {{ git = "https://github.com/myon-bioinformatics/xprobe", rev = "{pin}" }}\n'
        f'other = {{ git = "https://github.com/someone/other", rev = "{ext}" }}\n', encoding="utf-8")
    def get(url):  # main has new bytes; a pinned commit is itself and keeps its old bytes
        if "/commits?" in url:
            ref = url.split("sha=")[1].split("&")[0]
            return json.dumps([{"sha": ref if len(ref) == 40 else NEW}]).encode()
        data = b"new\n" if NEW in url else b"old\n"
        return json.dumps({"type": "file", "sha": sync.git_blob(data)}).encode() if "/contents/" in url else data
    result = sync.follow_main(tmp_path, get=get, verify_main=upstream_proof)
    after = json.loads(path.read_text(encoding="utf-8"))["files"]
    assert [(row["ref"], row["commit"]) for row in after] == [("main", NEW), (OLD, OLD)]   # own follows main, others stay pinned
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"new\n" and (tmp_path / "vendor/x.py").read_bytes() == b"old\n"
    assert result["lock"] == ["vendor/adapter.py", path.name] and result["workflows"] == [".github/workflows/ci.yml"]
    flow = (flows / "ci.yml").read_text(encoding="utf-8")
    assert "r.yml@main # 親" in flow and f"actions/checkout@{ext} # v7.0.1" in flow
    assert "PySaiyanWeBoo@main\n" in flow                                              # an own git+ install string too
    assert "xprobe\n          ref: main\n" in flow and f"else\n          ref: {pin}\n" in flow   # own checkout follows, others stay
    assert f"TaxOntOy\n          ref: {pin} # 📌 snapshot\n" in flow                      # 📌 an intentional pin stays
    toml = (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
    assert "PySaiyanWeBoo@main" in toml and 'xprobe", branch = "main"' in toml and f'rev = "{ext}"' in toml
    assert result["pyproject"] and result["uv_upgrade"] == ["pysaiyanweboo", "xprobe"]
    again = sync.follow_main(tmp_path, get=get,
                            verify_main=lambda *args: pytest.fail("already locked must not reacquire CI"))
    assert again == {"lock": [], "workflows": [], "pyproject": False,
                     "uv_upgrade": ["pysaiyanweboo", "xprobe"], "repointed": [], "stuck": [],
                     "upstream_ci": [{"repository": rows[0]["repository"], "head_sha": NEW,
                                      "decision": "already_locked", "verification": None}]}

    third = "3" * 40
    def gone(url):  # a different immutable main revision has removed the source
        if "/commits?" in url:
            return json.dumps([{"sha": third}]).encode()
        if "/contents/" in url and "ref=" + third in url:
            raise sync.PublicGitNotFound("not found")
        if "/git/trees/" + third + "?recursive=1" in url:
            return json.dumps({"tree": [], "truncated": False}).encode()
        return get(url)
    before = path.read_bytes()
    stuck = sync.follow_main(tmp_path, get=gone, verify_main=upstream_proof)
    assert stuck["stuck"] == ["vendor/adapter.py"] and stuck["lock"] == []
    assert stuck["upstream_ci"][0]["decision"] == "source_missing"
    assert path.read_bytes() == before
    out = run_cli(Path(sync.__file__), "follow-main", "--root", tmp_path, "--manifest", "missing.json", python_options=("-S",))
    assert out.returncode == 0 and json.loads(out.stdout)["lock"] == []        # no lock: workflows and pyproject only




@pytest.mark.parametrize("override", [
    {"state": "failed"}, {"state": "unknown"}, {"head_sha": "9" * 40},
    {"repository": "myon-bioinformatics/wrong"}, {"event": "pull_request"},
    {"required_jobs": []}, {"run_id": 0}, {"attempt": True},
])
def test_verified_follow_main_holds_whole_unverified_group(tmp_path, override, forward_ancestry):
    first = entry()
    second = entry(source="LICENSE", destination="vendor/LICENSE")
    other = dict(entry(source="other.py", destination="vendor/other.py"),
                 repository="myon-bioinformatics/cli_args")
    path, _ = lock(tmp_path, [first, second, other])
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    urls, verified = [], []
    other_sha = "4" * 40

    def get(url):
        urls.append(url)
        if "/commits?" in url:
            assert "sha=main&" in url
            return json.dumps([{"sha": NEW if "/xprobe/" in url else other_sha}]).encode()
        assert "/cli_args/" in url and other_sha in url, "held bytes or mutable ref fetched"
        data = b"new\n"
        return json.dumps({"type": "file", "sha": sync.git_blob(data)}).encode() if "/contents/" in url else data

    def observe(repository, sha):
        verified.append((repository, sha))
        return upstream_proof(repository, sha) | (override if repository == first["repository"] else {})

    result = sync.follow_main(tmp_path, get=get, verify_main=observe)
    current = json.loads(path.read_text())["files"]
    assert current[:2] == [first, second]
    assert current[2]["commit"] == other_sha and current[2]["ref"] == "main"
    assert (tmp_path / "vendor/adapter.py").read_bytes() == b"old\n"
    assert (tmp_path / "vendor/LICENSE").read_bytes() == b"old\n"
    assert (tmp_path / "vendor/other.py").read_bytes() == b"new\n"
    assert verified == [(first["repository"], NEW), (other["repository"], other_sha)]
    assert sum("/commits?" in url for url in urls) == 2
    assert [row["decision"] for row in result["upstream_ci"]] == ["held", "admitted"]
    sync.synchronize(path.name, tmp_path, "check", get=lambda url: pytest.fail("offline check used network"))


def test_verified_follow_main_discards_earlier_staged_bytes_if_sibling_disappears(tmp_path, forward_ancestry):
    rows = [entry(), entry(source="LICENSE", destination="vendor/LICENSE")]
    path, _ = lock(tmp_path, rows)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before = path.read_bytes()
    calls, observed = [], []
    def get(url):
        calls.append(url)
        if "/commits?" in url:
            return json.dumps([{"sha": NEW}]).encode()
        assert NEW in url
        if "/LICENSE?" in url:
            raise sync.PublicGitNotFound("missing")
        if "/git/trees/" in url:
            return json.dumps({"tree": [], "truncated": False}).encode()
        data = b"new\n"
        return json.dumps({"type": "file", "sha": sync.git_blob(data)}).encode() if "/contents/" in url else data
    def verify(repository, sha):
        observed.append((repository, sha))
        return upstream_proof(repository, sha)
    result = sync.follow_main(tmp_path, get=get, verify_main=verify)
    assert observed == [(rows[0]["repository"], NEW)]
    assert any("/raw.githubusercontent.com/" in url for url in calls)
    assert sum("/commits?" in url for url in calls) == 1
    assert result["stuck"] == ["vendor/LICENSE"] and result["lock"] == []
    assert result["upstream_ci"][0]["decision"] == "source_missing"
    assert path.read_bytes() == before
    for item in rows:
        assert (tmp_path / item["destination"]).read_bytes() == b"old\n"


@pytest.mark.parametrize("reason", ["provider_run_missing", "run_not_completed", "run_did_not_pass",
                                    "provider_run_ambiguous", "provider_observation_error"])
def test_follow_main_direct_parent_selection_binds_exact_adoption(tmp_path, monkeypatch, reason):
    import ci_status

    rows = [entry(), entry(source="LICENSE", destination="vendor/LICENSE")]
    path, original = lock(tmp_path, rows)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    head, parent = "5" * 40, NEW
    repository = rows[0]["repository"]
    calls, verified = [], []

    def get(url):
        calls.append(url)
        if "/commits?" in url:
            return json.dumps([{"sha": head}]).encode()
        assert parent in url and head not in url, "read from unverified head"
        data = b"new\n"
        return json.dumps({"type": "file", "sha": sync.git_blob(data)}).encode() if "/contents/" in url else data

    def verify(repo, sha):
        verified.append((repo, sha))
        if sha == head:
            return upstream_proof(repo, sha, state="unknown", reason=reason)
        assert sha == parent
        return upstream_proof(repo, sha)

    def read(method, url):
        assert (method, url) == ("GET", f"repos/{repository}/commits/{head}")
        return {"sha": head, "parents": [{"sha": parent}]}

    def compare(repo, old, candidate, **kwargs):
        assert (repo, old, candidate) == (repository, OLD, parent)
        return {"schema": "gh-identity-compare/1", "repository": repo,
                "base": old, "head": candidate, "base_sha": old, "merge_base_sha": old,
                "status": "ahead", "ahead_by": 1, "behind_by": 0}

    monkeypatch.setattr(ci_status.ghi, "request", read)
    monkeypatch.setattr(ci_status.ghi, "compare_refs", compare)
    result = sync.follow_main(tmp_path, get=get, verify_main=verify)
    receipt = result["upstream_ci"][0]
    if reason == "provider_run_missing":
        assert verified == [(repository, head), (repository, parent)]
        assert receipt["requested_head_sha"] == head
        assert receipt["head_sha"] == parent
        assert receipt["decision"] == "admitted"
        assert receipt["parent_selection"]["state"] == "success"
        assert {row["commit"] for row in json.loads(path.read_text())["files"]} == {parent}
        assert sync.verify_follow_main_adoptions(tmp_path, original, [result]) == [
            "vendor/LICENSE", "vendor/adapter.py"]
    else:
        assert verified == [(repository, head)]
        assert len(calls) == 1
        assert receipt["decision"] == "held" and "parent_selection" not in receipt
        assert json.loads(path.read_text()) == original


@pytest.mark.parametrize("status", ["ahead", "behind", "diverged", "unavailable"])
def test_follow_main_requires_forward_ancestry_even_for_green_main(tmp_path, monkeypatch, status):
    import ci_status

    rows = [entry(), entry(source="LICENSE", destination="vendor/LICENSE")]
    path, original = lock(tmp_path, rows)
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    calls, comparisons = [], []

    def get(url):
        calls.append(url)
        if "/commits?" in url:
            return json.dumps([{"sha": NEW}]).encode()
        assert status == "ahead", "unadmitted candidate must not be downloaded"
        data = b"new\n"
        return json.dumps({"type": "file", "sha": sync.git_blob(data)}).encode() if "/contents/" in url else data

    def compare(repo, base, head, **kwargs):
        comparisons.append((repo, base, head))
        if status == "unavailable":
            raise ci_status.ghi.Error("unavailable")
        return {"schema": "gh-identity-compare/1", "repository": repo,
                "base": base, "head": head, "base_sha": base, "merge_base_sha": base,
                "status": status, "ahead_by": 1 if status == "ahead" else 0,
                "behind_by": 0 if status == "ahead" else 1}

    monkeypatch.setattr(ci_status.ghi, "compare_refs", compare)
    result = sync.follow_main(tmp_path, get=get, verify_main=upstream_proof)
    receipt = result["upstream_ci"][0]
    assert comparisons == [(rows[0]["repository"], OLD, NEW)]
    if status == "ahead":
        assert receipt["decision"] == "admitted"
        assert sync.verify_follow_main_adoptions(tmp_path, original, [result]) == [
            "vendor/LICENSE", "vendor/adapter.py"]
        # A newer remote baseline may have landed while the candidate was tested.
        # An older approval must not authorize rolling back that provider group.
        newer = copy.deepcopy(original)
        newer["files"][1]["commit"] = "3" * 40
        with pytest.raises(ValueError, match="unverified automatic vendor adoption"):
            sync.verify_follow_main_adoptions(tmp_path, newer, [result])
    else:
        assert receipt["decision"] == "ancestry_held"
        assert result["lock"] == [] and len(calls) == 1
        assert json.loads(path.read_text()) == original
        assert all((tmp_path / row["destination"]).read_bytes() == b"old\n" for row in rows)


@pytest.mark.parametrize("kind", ["same_blob", "namesake", "ambiguous", "truncated", "unverified"])
def test_verified_follow_main_relocation_uses_only_admitted_tree(tmp_path, kind, forward_ancestry):
    original = entry()
    license_row = entry(source="LICENSE", destination="vendor/LICENSE")
    path, _ = lock(tmp_path, [original, license_row])
    sync.synchronize(path.name, tmp_path, "materialize", get=lambda url: b"old\n")
    before = path.read_bytes()
    replacement = "lib/renamed.py" if kind == "same_blob" else "lib/adapter.py"
    data = b"old\n" if kind == "same_blob" else b"new\n"
    trees = [{"path": replacement, "sha": sync.git_blob(data), "mode": "100644", "type": "blob"}]
    if kind in ("ambiguous", "same_blob"):
        trees.append({"path": "other/adapter.py", "sha": sync.git_blob(b"other\n"),
                      "mode": "100644", "type": "blob"})
    calls = []

    def get(url):
        calls.append(url)
        if "/commits?" in url:
            assert "sha=main&" in url
            return json.dumps([{"sha": NEW}]).encode()
        assert NEW in url, "mutable relocation lookup"
        if "/git/trees/" in url:
            return json.dumps({"tree": trees, "truncated": kind == "truncated"}).encode()
        if "/contents/scripts/adapter.py?" in url:
            raise sync.PublicGitNotFound("moved")
        content = b"old\n" if "/LICENSE" in url else data
        return json.dumps({"type": "file", "sha": sync.git_blob(content)}).encode() if "/contents/" in url else content

    def observe(repository, sha):
        return upstream_proof(repository, sha, state="unknown" if kind == "unverified" else "success")

    result = sync.follow_main(tmp_path, get=get, verify_main=observe)
    if kind in ("same_blob", "namesake"):
        assert result["repointed"] == [{"destination": original["destination"],
                                       "from": original["source"], "to": replacement}]
        assert result["stuck"] == []
        rows = json.loads(path.read_text())["files"]
        assert rows[0]["source"] == replacement
        assert {row["commit"] for row in rows} == {NEW}
        assert result["upstream_ci"][0]["files"] == rows
        assert sync.verify_follow_main_adoptions(
            tmp_path, json.loads(before), [result]) == ["vendor/LICENSE", "vendor/adapter.py"]
    else:
        assert result["repointed"] == [] and result["lock"] == []
        assert path.read_bytes() == before
        assert (tmp_path / original["destination"]).read_bytes() == b"old\n"
        if kind == "unverified":
            assert len(calls) == 1
        else:
            assert result["stuck"] == [original["destination"]]
    assert sum("/commits?" in url for url in calls) == 1
    assert sum("/git/trees/" in url for url in calls) == (0 if kind == "unverified" else 1)


def test_follow_main_keeps_marked_toml_requirements_and_sources(tmp_path):
    pin = "a" * 40
    fixed = f'  "renderer @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@{pin}", # 📌 snapshot\n'
    source = f'locked = {{ git = "https://github.com/myon-bioinformatics/xprobe", rev = "{pin}" }} # 📌 snapshot\n'
    live = f'  "moving @ git+https://github.com/myon-bioinformatics/cli_args@{pin}",\n'
    project = tmp_path / "pyproject.toml"
    project.write_text("[dependency-groups]\npages = [\n" + fixed + live + "]\n[tool.uv.sources]\n" + source,
                       encoding="utf-8")
    result = sync.follow_main(tmp_path)
    updated = project.read_text(encoding="utf-8")
    assert fixed in updated and source in updated
    assert live.replace(pin, "main") in updated
    assert result["pyproject"] and result["uv_upgrade"] == ["moving"]
    assert sync.follow_main(tmp_path)["uv_upgrade"] == ["moving"]


def test_follow_main_keeps_the_live_pages_renderer_on_main(tmp_path):
    import tomllib

    root = Path(__file__).resolve().parents[1]
    project = tmp_path / "pyproject.toml"
    project.write_bytes((root / "pyproject.toml").read_bytes())
    workflow = tmp_path / ".github/workflows/reusable-pages-static.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_bytes((root / workflow.relative_to(tmp_path)).read_bytes())
    original, flow = project.read_bytes(), workflow.read_bytes()
    declared = tomllib.loads(original.decode("utf-8"))["dependency-groups"]["pages"]
    assert declared == ["pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@main"]
    assert declared[0] in flow.decode("utf-8")                     # 🔁 one string for the audit pages and the guides
    result = sync.follow_main(tmp_path)
    assert project.read_bytes() == original and workflow.read_bytes() == flow and not result["pyproject"]
    assert "pysaiyanweboo" in result["uv_upgrade"]                 # uv.lock moves the commit


@pytest.mark.parametrize("kind", ["regular", "missing", "directory", "symlink"])
def test_fetch_repo_text_recovers_raw_transport_failure_at_exact_commit(tmp_path, monkeypatch, kind):
    repo = tmp_path / "origin"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    (repo / "base").write_text("base\n", encoding="utf-8")
    source = repo / "workflow.yml"
    if kind == "regular":
        source.write_text("name: test\n", encoding="utf-8")
    elif kind == "directory":
        source.mkdir()
        (source / "child").write_text("child\n", encoding="utf-8")
    git("add", ".")
    if kind == "symlink":
        blob = git("hash-object", "base")
        git("update-index", "--add", "--cacheinfo", "120000," + blob + "," + source.name)
    git("commit", "-m", "fixture")
    revision = git("rev-parse", "HEAD")

    def unavailable(_url):
        raise ValueError(sync.PUBLIC_GIT_FETCH_ERROR) from sync._TransientPublicFetchError()

    original = sync._public_git_snapshot
    monkeypatch.setattr(sync, "_public_http_get", unavailable)
    monkeypatch.setattr(sync, "_public_git_snapshot",
                        lambda name, ref, paths: original(name, ref, paths, remote=repo.as_uri()))
    if kind in ("directory", "symlink"):
        with pytest.raises(ValueError, match="regular file"):
            sync._fetch_repo_text("owner/repo", source.name, revision)
    else:
        expected = "name: test\n" if kind == "regular" else None
        assert sync._fetch_repo_text("owner/repo", source.name, revision) == expected


@pytest.mark.parametrize("error_type", [sync.PublicGitNotFound, sync.PublicGitAccessBlocked, ValueError])
def test_fetch_repo_text_preserves_terminal_raw_responses(monkeypatch, error_type):
    def terminal(_url):
        raise error_type("terminal raw response")

    def unexpected_git(*_args):
        pytest.fail("terminal raw response must not use Git")

    monkeypatch.setattr(sync, "_public_http_get", terminal)
    monkeypatch.setattr(sync, "_public_git_snapshot", unexpected_git)
    if error_type is sync.PublicGitNotFound:
        assert sync._fetch_repo_text("owner/repo", "workflow.yml", NEW) is None
    else:
        with pytest.raises(error_type, match="terminal raw response"):
            sync._fetch_repo_text("owner/repo", "workflow.yml", NEW)
