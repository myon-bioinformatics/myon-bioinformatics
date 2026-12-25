import copy, hashlib, json, os, subprocess, sys
from pathlib import Path

import pytest
import vendor_catalog as catalog
import vendor_sync as sync


from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli

OLD = '1' * 40
NEW = '2' * 40


def manifest():
    return {'schema': catalog.SCHEMA, 'tools': [
        {'repository': 'owner/example', 'commit': NEW, 'source': 'example.py', 'reason': 'Reviewed baseline'}]}


def locked():
    return {'schema': sync.SCHEMA, 'files': [dict(
        repository='owner/example', source='example.py', destination='vendor/example.py',
        commit=OLD, ref='main', blob_sha=sync.git_blob(b'old'),
        sha256=hashlib.sha256(b'old').hexdigest())]}


def test_explicit_source_and_no_mutation():
    value = manifest()
    before = copy.deepcopy(value)
    assert catalog.validate(value)['tools'][0]['source'] == 'example.py'
    assert value == before
    value['tools'][0]['source'] = 'helpers/other.py'
    assert catalog.validate(value)['tools'][0]['source'] == 'helpers/other.py'
    del value['tools'][0]['source']
    with pytest.raises(ValueError, match='source required'):
        catalog.validate(value)


def test_normalized_repository_module_collision_across_owners():
    doc = {
        'schema': catalog.SCHEMA,
        'tools': [
            {'repository': 'owner-a/web-ui', 'commit': NEW, 'source': 'web_ui.py', 'reason': 'Reviewed baseline'},
            {'repository': 'owner-b/web_ui', 'commit': NEW, 'source': 'web_ui.py', 'reason': 'Reviewed baseline'},
        ],
    }
    with pytest.raises(ValueError, match='collision'):
        catalog.validate(doc)


def test_repository_casefold_does_not_trigger_normalization_collision():
    doc = {
        'schema': catalog.SCHEMA,
        'tools': [
            {'repository': 'owner/Web-UI', 'commit': NEW, 'source': 'Web_UI.py', 'reason': 'Reviewed baseline'},
            {'repository': 'owner/web-ui', 'commit': NEW, 'source': 'web_ui.py', 'reason': 'Reviewed baseline'},
        ],
    }
    catalog.validate(doc)


@pytest.mark.parametrize('source', ['', '   ', 0, None, ' example.py', 'example.py '])
def test_invalid_source_values(source):
    doc = manifest()
    doc['tools'][0]['source'] = source
    with pytest.raises(ValueError, match='source required|invalid tool fields|expected a relative POSIX path'):
        catalog.validate(doc)


def test_repository_keyword_name_rejected():
    doc = manifest()
    doc['tools'][0]['repository'] = 'owner/class'
    with pytest.raises(ValueError, match='valid Python identifier'):
        catalog.validate(doc)


def test_retired_implicit_source_option_is_rejected():
    with pytest.raises(SystemExit) as error:
        catalog.main(['validate', '--allow-legacy-implicit-source'])
    assert error.value.code == 2


def test_repository_name_must_normalize_to_identifier():
    doc = manifest()
    doc['tools'][0]['repository'] = 'owner/99bad'
    with pytest.raises(ValueError, match='valid Python identifier'):
        catalog.validate(doc)


@pytest.mark.parametrize('field,value', [
    ('commit', 'main'), ('commit', 'abcd123'), ('commit', 'A' * 40),
    ('source', '../escape.py'), ('source', '/absolute.py'), ('source', 'a\\b.py'),
    ('repository', '../repo'), ('reason', ''), ('development_head', NEW)])
def test_invalid_tool(field, value):
    doc = manifest()
    doc['tools'][0][field] = value
    with pytest.raises(ValueError):
        catalog.validate(doc)


def test_duplicates_and_invalid_decisions():
    doc = manifest()
    doc['tools'] *= 2
    with pytest.raises(ValueError, match='duplicate'):
        catalog.validate(doc)
    for decision in ({'enrollment': 'skipped'}, {'enrollment': 'pending', 'reason': 'unknown'},
                     {'enrollment': 'skipped', 'reason': ''}):
        doc = manifest()
        doc['tools'][0]['consumers'] = {'owner/consumer': decision}
        with pytest.raises(ValueError):
            catalog.validate(doc)


def test_compare_all_destinations_skip_unused_and_unrelated_license():
    doc, lock = manifest(), locked()
    lock['files'].append({**lock['files'][0], 'source': 'LICENSE', 'destination': 'vendor/LICENSE'})
    row = catalog.compare(doc, lock, 'owner/consumer')['tools'][0]
    assert row['comparison'] == 'different'
    assert row['enrollment'] == 'enrolled'
    assert row['reason'] == 'already_locked_by_consumer'
    assert len(row['locked']) == 1
    lock['files'][0]['commit'] = NEW
    assert catalog.compare(doc, lock, 'owner/consumer')['tools'][0]['comparison'] == 'at_recommended'
    lock['files'].append({**lock['files'][0], 'commit': OLD, 'destination': 'other/example.py'})
    assert catalog.compare(doc, lock, 'owner/consumer')['tools'][0]['comparison'] == 'different'
    doc['tools'][0]['consumers'] = {'owner/consumer': {'enrollment': 'skipped', 'reason': 'requires_external_package'}}
    row = catalog.compare(doc, lock, 'OWNER/consumer')['tools'][0]
    assert row['enrollment'] == 'skipped' and len(row['locked']) == 2
    doc['tools'][0]['source'] = 'override.py'
    assert catalog.compare(doc, lock, 'owner/consumer')['tools'][0]['comparison'] == 'missing'


def test_unadopted_source_requires_explicit_enrollment_and_preserves_lock():
    doc, lock = manifest(), locked()
    doc['tools'][0]['source'] = 'new.py'
    before = copy.deepcopy((doc, lock))
    row = catalog.compare(doc, lock, 'owner/consumer')['tools'][0]
    assert (row['comparison'], row['enrollment'], row['reason']) == (
        'missing', 'skipped', 'explicit_consumer_only')
    assert (doc, lock) == before
    doc['tools'][0]['consumers'] = {
        'OWNER/consumer': {'enrollment': 'enrolled', 'reason': 'reviewed_consumer_use'}}
    row = catalog.compare(doc, lock, 'owner/consumer')['tools'][0]
    assert row['comparison'] == 'missing' and row['enrollment'] == 'enrolled'
    assert lock == before[1]


def test_recommendation_change_never_changes_lock_or_source(tmp_path, monkeypatch):
    doc, lock = manifest(), locked()
    original = copy.deepcopy(lock)
    (tmp_path / 'vendor').mkdir()
    (tmp_path / 'vendor/example.py').write_bytes(b'old')
    path = tmp_path / 'vendor.lock.json'
    path.write_text(json.dumps(lock))
    before = path.read_bytes()
    monkeypatch.setattr(sync, '_public_git_snapshot', lambda *a: pytest.fail('offline used network'))
    for commit in (OLD, NEW):
        doc['tools'][0]['commit'] = commit
        catalog.compare(doc, lock, 'owner/consumer')
        cp = tmp_path / 'vendor-catalog.toon'
        cp.write_text(catalog.dumps(doc), encoding='utf-8')
        assert catalog.main(['compare', '--catalog', str(cp), '--lock', str(path), '--consumer', 'owner/consumer']) == 0
    assert lock == original
    assert path.read_bytes() == before
    assert (tmp_path / 'vendor/example.py').read_bytes() == b'old'
    sync.synchronize(path.name, tmp_path, 'check')


@pytest.mark.parametrize('failure', [None, 'commit', 'blob'])
def test_verification_uses_canonical_identity(monkeypatch, failure):
    data = b'raise RuntimeError("must never import")\n'
    calls = []
    def snapshot(repo, commit, sources):
        calls.append((repo, commit, sources))
        return (OLD if failure == 'commit' else commit,
                {sources[0]: ('0' * 40 if failure == 'blob' else sync.git_blob(data), data)})
    monkeypatch.setattr(sync, '_public_git_snapshot', snapshot)
    if failure:
        with pytest.raises(ValueError):
            catalog.verify(manifest())
    else:
        result = catalog.verify(manifest())['files'][0]
        assert result['blob_sha'] == sync.git_blob(data)
        assert result['sha256'] == hashlib.sha256(data).hexdigest()
    assert calls == [('owner/example', NEW, ['example.py'])]


def test_real_git_source_mode_and_exact_pin(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(tmp_path), *args]).decode().strip()
    git('init', '-b', 'main')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    (tmp_path / 'example.py').write_bytes(b'old')
    (tmp_path / 'link.py').symlink_to('example.py')
    git('add', '.')
    git('commit', '-m', 'initial')
    commit = git('rev-parse', 'HEAD')
    (tmp_path / 'example.py').write_bytes(b'new')
    git('commit', '-am', 'development')
    original = sync._public_git_snapshot
    monkeypatch.setattr(sync, '_public_git_snapshot', lambda r, c, s: original(r, c, s, remote=tmp_path.as_uri()))
    doc = manifest()
    doc['tools'][0]['commit'] = commit
    assert catalog.verify(doc)['files'][0]['sha256'] == hashlib.sha256(b'old').hexdigest()
    doc['tools'][0]['source'] = 'link.py'
    with pytest.raises(ValueError, match='regular file'):
        catalog.verify(doc)


def test_public_commit_exists_uses_compare_api_reachability(monkeypatch):
    commit = OLD
    repo = 'owner/example'
    label = 'example.py@' + commit[:7]

    def ok(url):
        if url.endswith('/repos/owner/example'):
            return b'{"default_branch":"main","private":false,"visibility":"public","full_name":"owner/example"}'
        if '/compare/main...' in url:
            return b'{"status":"behind"}'
        raise AssertionError(url)
    monkeypatch.setattr(sync, '_public_http_get', ok)
    assert sync.public_commit_exists(repo, commit, entry_label=label) == commit

    def identical(url):
        if url.endswith('/repos/owner/example'):
            return b'{"default_branch":"main","private":false,"visibility":"public","full_name":"owner/example"}'
        return b'{"status":"identical"}'
    monkeypatch.setattr(sync, '_public_http_get', identical)
    assert sync.public_commit_exists(repo, commit, entry_label=label) == commit

    def ahead(url):
        if url.endswith('/repos/owner/example'):
            return b'{"default_branch":"main","private":false,"visibility":"public","full_name":"owner/example"}'
        return b'{"status":"ahead"}'
    monkeypatch.setattr(sync, '_public_http_get', ahead)
    with pytest.raises(ValueError, match='not reachable from default branch') as unreachable:
        sync.public_commit_exists(repo, commit, entry_label=label)
    assert 'owner/example' not in str(unreachable.value)

    def missing(url):
        raise sync.PublicGitNotFound('not found')
    monkeypatch.setattr(sync, '_public_http_get', missing)
    with pytest.raises(ValueError, match='catalog pin commit not found: ' + label) as exc:
        sync.public_commit_exists(repo, commit, entry_label=label)
    assert 'owner/example' not in str(exc.value)

    def blocked(url):
        raise sync.PublicGitAccessBlocked(sync.PUBLIC_ACCESS_BLOCKED)
    monkeypatch.setattr(sync, '_public_http_get', blocked)
    with pytest.raises(sync.PublicGitAccessBlocked):
        sync.public_commit_exists(repo, commit, entry_label=label)


@pytest.mark.parametrize('visibility,private', [
    ('private', True), ('internal', False), ('public', True), (None, False), ('public', None),
])
def test_authenticated_catalog_lookup_rejects_nonpublic_metadata(monkeypatch, visibility, private):
    calls = []

    def get(url):
        calls.append(url)
        assert url == 'https://api.github.com/repos/owner/example'
        return json.dumps({'full_name': 'owner/example', 'default_branch': 'main',
                           'private': private, 'visibility': visibility}).encode()

    monkeypatch.setenv('GH_TOKEN', 'test-token')
    monkeypatch.setattr(sync, '_public_http_get', get)
    with pytest.raises(ValueError, match='source repository is not public') as error:
        sync.public_commit_exists('owner/example', OLD)
    assert 'owner/example' not in str(error.value)
    assert len(calls) == 1  # Reject before reading private branch/commit information.


@pytest.mark.parametrize('url,authenticated', [
    ('https://api.github.com/repos/o/r', True),
    ('https://raw.githubusercontent.com/o/r/main/tool.py', False),
    ('https://github.com/o/r', False),
    ('https://example.test/api.github.com/repos/o/r', False),
])
def test_public_http_get_scopes_token_to_github_api(monkeypatch, url, authenticated):
    captured = {}

    class Response:
        def read(self, n):
            return b'{}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def urlopen(request, timeout=30):
        captured['headers'] = request.header_items()
        return Response()

    monkeypatch.setenv('GH_TOKEN', 'test-token')
    monkeypatch.setattr(sync, 'urlopen', urlopen)
    sync._public_http_get(url)
    assert (('Authorization', 'Bearer test-token') in captured['headers']) is authenticated


def test_validate_pin_commits_dedupes_and_checks_each_pair(monkeypatch):
    doc = {'schema': catalog.SCHEMA, 'tools': [
        {'repository': 'owner/a', 'commit': OLD, 'reason': 'one', 'source': 'a.py'},
        {'repository': 'owner/a', 'commit': OLD, 'reason': 'two', 'source': 'b.py'},
        {'repository': 'owner/b', 'commit': NEW, 'reason': 'three', 'source': 'b.py'},
    ]}
    normalized = catalog.validate(doc)
    checked = []
    monkeypatch.setattr(sync, 'public_commit_exists', lambda repo, commit, **kwargs: checked.append((repo, commit)))
    catalog.validate_pin_commits(normalized)
    assert checked == [('owner/a', OLD), ('owner/b', NEW)]


def test_validate_verify_pins_rejects_missing_commit(monkeypatch):
    doc = manifest()
    monkeypatch.setattr(sync, 'public_commit_exists', lambda *a, **k: (_ for _ in ()).throw(ValueError('catalog pin commit not found')))
    with pytest.raises(ValueError, match='catalog pin commit not found'):
        catalog.validate(doc, verify_pins=True)


def test_checked_in_catalog_and_cli_errors(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(sync, 'public_commit_exists', lambda repo, commit, **kwargs: commit)
    value = catalog.validate(catalog.load(root / 'vendor-catalog.toon'), verify_pins=True)
    assert {'gh_identity.py', 'xprobe.py', 'yourself.py', 'cli_args.py', 'markdown.py', 'ascii_artist.py'} <= {t['source'] for t in value['tools']}
    assert catalog.main(['validate', '--catalog', str(tmp_path / 'missing')]) == 2
    result = run_cli(root / 'tools/vendor_catalog.py', '--help', cwd=tmp_path)
    assert result.returncode == 0


def test_default_skip_and_consumer_override_preserve_lock():
    doc, lock = manifest(), locked()
    before = copy.deepcopy(lock)
    doc["tools"][0]["default_enrollment"] = {"enrollment": "skipped", "reason": "requires_external_package"}
    row = catalog.compare(doc, lock, "owner/consumer")["tools"][0]
    assert row["enrollment"] == "skipped" and row["comparison"] == "different"
    doc["tools"][0]["consumers"] = {"owner/consumer": {"enrollment": "enrolled", "reason": "dependency_available"}}
    assert catalog.compare(doc, lock, "OWNER/consumer")["tools"][0]["enrollment"] == "enrolled"
    assert lock == before


@pytest.mark.parametrize("decision", [None, {}, {"enrollment": "pending", "reason": "unknown"},
    {"enrollment": "skipped", "reason": "not a code"}])
def test_invalid_default_decision(decision):
    doc = manifest()
    doc["tools"][0]["default_enrollment"] = decision
    with pytest.raises(ValueError):
        catalog.validate(doc)


def test_public_inventory_has_complete_catalog_coverage(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(sync, 'public_commit_exists', lambda repo, commit, **kwargs: commit)
    doc = catalog.validate(catalog.load(root / "vendor-catalog.toon"), verify_pins=True)
    from repo_cli import load_json_structure
    inventory = load_json_structure().parse_toon((root / "docs/vendor-target-inventory.toon").read_bytes())
    tools = {(t["repository"], t["source"]): t for t in doc["tools"]}
    assert len(inventory["repositories"]) + inventory["private_repositories_omitted"] == inventory["inspected_repositories"]
    for source in inventory["sources"]:
        tool = tools[(source["repo"], source["source"])]
        if source["enrollment"] == "skipped":
            assert tool["default_enrollment"]["reason"] == source["reason"]
        assert len(tool["commit"]) == 40


def test_sparse_checkout_compare_without_repo_cli(tmp_path):
    """Child audits sparse-checkout these three modules and call compare() under python -S."""
    tools = tmp_path / "tools"
    tools.mkdir()
    root = Path(__file__).resolve().parents[1]
    for name in ("vendor_catalog.py", "vendor_sync.py", "vendor_consumers.py"):
        (tools / name).write_bytes((root / "tools" / name).read_bytes())
    assert not (tools / "repo_cli.py").exists()
    (tmp_path / "catalog.json").write_text(json.dumps(manifest()), encoding="utf-8")
    (tmp_path / "lock.json").write_text(json.dumps(locked()), encoding="utf-8")
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "import vendor_catalog\n"
        "catalog = json.loads(Path('catalog.json').read_text(encoding='utf-8'))\n"
        "lock = json.loads(Path('lock.json').read_text(encoding='utf-8'))\n"
        "result = vendor_catalog.compare(catalog, lock, 'owner/consumer')\n"
        "assert result['schema'] == 'vendor-catalog-comparison/1'\n"
        "assert result['tools'][0]['comparison'] == 'different'\n"
        "assert 'repo_cli' not in sys.modules\n"
        "print('ok')\n"
    )
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["PYTHONPATH"] = str(tools)
    result = subprocess.run(
        [sys.executable, "-S", "-c", script],
        cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
