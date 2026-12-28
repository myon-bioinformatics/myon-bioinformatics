"""Artifact gate regression tests using synthetic tar archives."""
import importlib.util
import hashlib
import io
import json
import os
import sys
import tarfile
from html import escape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import audit_pages_links

from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('verify_pages_artifact', ROOT / 'scripts/verify_pages_artifact.py')
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


def archive(tmp_path, files):
    path = tmp_path / 'artifact.tar'
    with tarfile.open(path, 'w:gz') as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return path


def test_pages_artifact_accepts_local_links_and_fragments(tmp_path):
    path = archive(tmp_path, {
        './index.html': b'<a data-ui-back href="guide/">Guide</a><a href="#weekly">Weekly</a><section id="weekly"></section><link href="style.css">',
        './guide/index.html': b'<img src="../movie.gif"><script src="../script.js"></script>',
        './style.css': b'body{}', './script.js': b'//code',
        './movie.gif': b'GIF89a\x01\x00\x01\x00\x00\x00\x00',
    })
    assert validator.verify(path) == []


def test_pages_artifact_resolves_the_parent_folder_to_the_front_page(tmp_path):
    """A guide one folder down (guide_dir) links back to the Pages' own front page as ../ (or .., ./ at the top)."""
    page = b'<a href="../">UI</a><a href="..">UI</a><a href="../#top">Top</a><a href="../index.html">UI</a>'
    for prefix in ('./', ''):
        files = {f'{prefix}index.html': b'<p id="top">front</p><a href="./">Me</a>', f'{prefix}guide/index.html': page}
        assert validator.verify(archive(tmp_path, files)) == []
    errors = validator.verify(archive(tmp_path, {'guide/index.html': page}))          # no front page: still reported
    assert sum('missing local href: ..' in error for error in errors) == 4
    errors = validator.verify(archive(tmp_path, {'index.html': b'<p>front</p>', 'guide/index.html': b'<a href="../#nowhere">x</a>'}))
    assert errors == ['guide/index.html: missing fragment #nowhere in index.html']
    errors = validator.verify(archive(tmp_path, {'index.html': b'<a href="../">out</a>'}))   # above the top: still escapes
    assert errors == ['index.html: path escapes artifact: ../']


def test_pages_artifact_rejects_missing_local_link(tmp_path):
    errors = validator.verify(archive(tmp_path, {'index.html': b'<a href="tools/ironmate/">Old</a>'}))
    assert any('missing local href' in error for error in errors)


def test_pages_artifact_rejects_missing_hash_target(tmp_path):
    errors = validator.verify(archive(tmp_path, {'index.html': b'<a href="#absent">Missing</a>'}))
    assert any('missing fragment' in error for error in errors)


def test_pages_artifact_rejects_duplicate_back_nav_and_invalid_gif(tmp_path):
    errors = validator.verify(archive(tmp_path, {
        'index.html': b'<a data-ui-back href="#">Back</a><a data-ui-back href="#">Back again</a>',
        'broken.gif': b'not a GIF',
    }))
    assert any('duplicated common back navigation' in error for error in errors)
    assert any('invalid GIF header' in error for error in errors)


def test_pages_artifact_rejects_path_escape_and_missing_html(tmp_path):
    errors = validator.verify(archive(tmp_path, {'../index.html': b'hi', 'image.png': b'png'}))
    assert any('unsafe or duplicate archive path' in error for error in errors)
    assert any('no HTML documents' in error for error in errors)


def test_pages_artifact_does_not_claim_external_links_are_checked(tmp_path):
    path = archive(tmp_path, {'index.html': b'<a href="https://example.org/foo">External</a><img src="/tools/image-studio/logo.png">'})
    assert validator.verify(path) == []


def test_pages_artifact_rejects_bad_archive(tmp_path):
    path = tmp_path / 'artifact.tar'
    path.write_bytes(b'not a tar')
    assert any('invalid Pages artifact' in error for error in validator.verify(path))


def test_inspection_receipt_binds_success_to_uploaded_tar_bytes(tmp_path):
    import subprocess  # Used by this receipt test independently of the overlay fixtures.

    path = archive(tmp_path, {'index.html': b'<img src="icon.png">', 'icon.png': b'first image'})
    report = tmp_path / 'inspection.json'
    command = [sys.executable, '-S', str(ROOT / 'scripts/verify_pages_artifact.py'), str(path), '--report', str(report)]
    subprocess.run(command, check=True, capture_output=True, text=True)
    first = json.loads(report.read_text())
    assert first['status'] == 'success' and first['error_count'] == 0
    assert first['artifact_sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    archive(tmp_path, {'index.html': b'<img src="icon.png">', 'icon.png': b'changed image'})
    subprocess.run(command, check=True, capture_output=True, text=True)
    second = json.loads(report.read_text())
    assert second['artifact_sha256'] != first['artifact_sha256']


def test_artifact_replacement_during_inspection_cannot_seed_a_success(tmp_path, monkeypatch):
    path = archive(tmp_path, {'index.html': b'original'})
    original = validator.index_archive

    def replace_after_read(candidate):
        result = original(candidate)
        archive(tmp_path, {'index.html': b'replaced after inspection'})
        return result

    monkeypatch.setattr(validator, 'index_archive', replace_after_read)
    assert 'Pages artifact changed during inspection' in validator.verify(path, {})


def site_manifest(tmp_path, *sites):
    manifest = tmp_path / 'sites.json'
    manifest.write_text(json.dumps({'sites': sites}), encoding='utf-8')
    return manifest


def test_pages_links_catch_routes_removed_from_another_artifact(tmp_path):
    root_url = 'https://demo.github.io/'
    source = archive(tmp_path, {'index.html': b'''
        <a href="https://demo.github.io/tools/ironmate/">Old</a>
        <a href="/tools/ironmate/slides/phone/">Old phone</a>
        <a href="//demo.github.io/tools/slide-studio/phone?download=0#usage">New phone</a>
        <a href="../tools/slide-studio/phone/#absent">Missing anchor</a>
        <a href="/tools/slide-studio/phone/#usage:~:text=help">Text plus anchor</a>
        <a href="/tools/slide-studio/phone/#TOP">Top</a>
        <a href="/tools/slide-studio/phone/#%E4%BD%BF%E3%81%84%E6%96%B9">Unicode anchor</a>
        <a href="/tools/slide-studio/phone/#legacy">Named anchor</a>
        <a href="/tools/slide-studio/phone/#:~:text=help">Text only</a>
        <img srcset="data:image/gif;base64,R0lGODk= 1x, /tools/slide-studio/phone/missing.png 2x, /tools/slide-studio/phone/icon.png 3x">
        <a href="https://elsewhere.example/missing">External</a>
        <a href="https://demo.github.io.evil.example/tools/ironmate/">Lookalike host</a>
        <a href="https://demo.github.io:443/tools/slide-studio/phone/">Default port</a>
        <a href="https://demo.github.io:444/tools/ironmate/">Other origin</a>
        <a href="guide/missing.html">Relative within the project</a>'''}).rename(tmp_path / 'project.tar')
    target = archive(tmp_path, {'tools/slide-studio/phone/index.html':
                                '<article id="usage"></article><a name="legacy"></a><p id="使い方"></p>'.encode(),
                                'tools/slide-studio/phone/icon.png': b'png'})
    report = audit_pages_links.audit(site_manifest(tmp_path,
        {'base_url': root_url + 'Project/', 'archive': source.name},
        {'base_url': root_url, 'archive': target.name},
    ))
    assert report['summary']['resolved'] == 8
    assert [(f['status'], f['attribute'], f['reference']) for f in report['findings']] == [
        ('missing_file', 'href', root_url + 'tools/ironmate/'),
        ('missing_file', 'href', '/tools/ironmate/slides/phone/'),
        ('missing_anchor', 'href', '../tools/slide-studio/phone/#absent'),
        ('missing_file', 'srcset', '/tools/slide-studio/phone/missing.png'),
    ]
    assert all(f['source_site'] == root_url + 'Project/' and f['target_site'] == root_url for f in report['findings'])
    assert report['findings'][2]['target_file'] == 'tools/slide-studio/phone/index.html'


def test_pages_links_follow_declared_hash_routes_and_check_srcdoc_assets(tmp_path):
    root = 'https://demo.github.io/'
    frame = '''<base href="./mcp/execution/">
        <img src="assets/logo.png"><script src="/tools/mcp/execution/missing.mjs"></script>
        <a href="#frame-only">Local section</a>
        <a href="/tools/#wiki?title=A%26B">Wiki</a>'''
    target = archive(tmp_path, {
        'tools/index.html': f'''<section id="mcp" data-tools-panel data-routes="wiki pixiv"></section>
            <section id="mcp-execution" data-tools-panel>
              <template><iframe srcdoc="{escape(frame, quote=True)}"></iframe></template>
            </section>'''.encode(),
        'tools/mcp/execution/assets/logo.png': b'png',
    }).rename(tmp_path / 'portfolio.tar')
    guide = archive(tmp_path, {'index.html': b'''
        <a href="/tools/#mcp-execution">Execution Lab</a>
        <a href="/tools/#wiki?title=Example%3F">Wiki</a>
        <a href="/tools/#removed?title=Example">Removed route</a>
        <a href="/tools/mcp/execution/">Removed page</a>'''})
    report = audit_pages_links.audit(site_manifest(tmp_path,
        {'base_url': root, 'archive': target.name},
        {'base_url': root + 'Guide/', 'archive': guide.name},
    ))
    assert report['summary']['resolved'] == 4
    assert [(f['status'], f['target_url']) for f in report['findings']] == [
        ('missing_file', root + 'tools/mcp/execution/missing.mjs'),
        ('missing_anchor', root + 'tools/#removed?title=Example'),
        ('missing_file', root + 'tools/mcp/execution/'),
    ]


def test_pages_links_uses_longest_mount_and_keeps_unavailable_sites_separate(tmp_path):
    root_url = 'https://demo.github.io/'
    target = archive(tmp_path, {'index.html': b'<p id="verify"></p>'}).rename(tmp_path / 'nested.tar')
    source = archive(tmp_path, {'index.html': b'''
        <a href="/Project">Project root</a><a href="/Project/not-there/#missing">No validated artifact</a>
        <a href="/Project-tools/">A distinct root directory</a><a href="/Other/">Malformed tar</a>
        <a href="/Absent/">Absent tar</a><a href="/Project/doc#verify">More specific site</a>''',
        'Project/index.html': b'fallback must not be used', 'Project-tools/index.html': b'present'})
    (tmp_path / 'broken.tar').write_bytes(b'invalid')
    manifest = site_manifest(tmp_path,
        {'base_url': root_url, 'archive': source.name},
        {'base_url': root_url + 'Project/'},
        {'base_url': root_url + 'Project/doc/', 'archive': target.name},
        {'base_url': root_url + 'Other/', 'archive': 'broken.tar'},
        {'base_url': root_url + 'Absent/', 'archive': 'absent.tar'},
    )
    report = audit_pages_links.audit(manifest)
    assert report['summary'] == {'available_sites': 2, 'partial_sites': 0, 'unavailable_sites': 3,
                                 'in_scope_references': 6, 'resolved': 2, 'missing_file': 0,
                                 'missing_anchor': 0, 'target_unavailable': 4, 'anchor_unverified': 0}
    assert all(f['status'] == 'target_unavailable' for f in report['findings'])
    assert str(tmp_path) not in json.dumps(report)
    output = tmp_path / 'report.json'
    result = run_cli(ROOT / 'scripts/audit_pages_links.py', str(manifest),
                     '--report', str(output), python_options=('-S',))
    assert result.returncode == 3, result.stderr
    assert json.loads(output.read_text(encoding='utf-8'))['summary'] == report['summary']


def test_pages_links_distinguishes_unreadable_anchor_from_missing_file(tmp_path):
    root_url = 'https://demo.github.io/'
    source = archive(tmp_path, {'nested/index.html': b'''
        <base href="/Project/"><a href="doc.html#id">Unreadable anchor</a>
        <a href="doc.html">Existing file</a><a href="unknown.html">Missing file</a>'''}).rename(tmp_path / 'project.tar')
    target = archive(tmp_path, {'doc.html': b'\xff', 'index.html': b'<i id="known"></i>'})
    manifest = site_manifest(tmp_path,
        {'base_url': root_url, 'archive': source.name},
        {'base_url': root_url + 'Project/', 'archive': target.name},
    )
    report = audit_pages_links.audit(manifest)
    assert report['summary']['partial_sites'] == 1
    assert report['summary']['resolved'] == 1
    assert [(f['status'], f['target_file']) for f in report['findings']] == [
        ('anchor_unverified', 'doc.html'), ('missing_file', None),
    ]
    assert audit_pages_links.main([str(manifest)]) == 1


def test_pages_links_rejects_ambiguous_mount(tmp_path):
    manifest = site_manifest(tmp_path, {'base_url': 'https://demo.github.io/Project'},
                             {'base_url': 'https://DEMO.github.io/Project/'})
    with pytest.raises(ValueError, match='duplicate Pages base URL'):
        audit_pages_links.audit(manifest)


def test_repository_navigation_duplicates_report_and_optional_gate(tmp_path):
    path = archive(tmp_path, {'index.html': b'''
        <nav data-ui-back><a href="https://github.com/Owner/Repo">GitHub</a></nav>
        <a href="https://github.com/owner/repo/">Repository</a>
        <a href="https://github.com/Owner/Repo#readme">README</a>
        <a href="https://github.com/Owner/Repo/issues">Issues</a>
        <a href="https://github.com/Owner/Child">Child</a>
        <a href="https://github.com/Owner/Repo?tab=readme">Query</a>
    '''})
    report = {}
    assert validator.verify(path, report, repository='Owner/Repo') == []
    assert report['navigation_duplicates'] == [
        {'file': 'index.html', 'target': 'https://github.com/Owner/Repo', 'count': 2}
    ]
    assert report['navigation_duplicate_count'] == 1
    assert any('duplicate repository navigation target' in e for e in
               validator.verify(path, repository='Owner/Repo', strict_navigation=True))


def test_repository_navigation_ignores_distinct_links_and_pages_without_nav(tmp_path):
    path = archive(tmp_path, {'index.html': b'''
        <nav data-ui-back><a href="https://github.com/Owner/Repo">GitHub</a></nav>
        <a href="https://github.com/Owner/Repo#readme">README</a>
        <a href="https://github.com/Owner/Child">Child</a>
        <a href="https://github.com.evil.example/Owner/Repo">Other host</a>
        ''', 'content.html': b'<a href="https://github.com/Owner/Repo">1</a><a href="https://github.com/Owner/Repo">2</a>'})
    report = {}
    assert validator.verify(path, report, repository='Owner/Repo', strict_navigation=True) == []
    assert report['navigation_duplicates'] == []


@pytest.mark.parametrize('guide_dir', ['', 'guide with spaces'])
@pytest.mark.parametrize('mode, expected_exit', [('strict', 1), ('report', 0)])
def test_final_overlay_reads_post_build_assets_once_without_rebuilding(tmp_path, monkeypatch, guide_dir, mode, expected_exit):
    """The uploaded asset still exists but contains a later build's broken bytes.

    The browserless suite tests the orchestration boundary; PSWB's asset detection
    is exercised by the opt-in browser regression below, not by every scheduled run.
    """
    root = tmp_path / 'published site'
    site = root / guide_dir
    site.mkdir(parents=True)
    (root / 'shared').mkdir()
    image = root / 'shared/probe.png'
    image.write_bytes(b'initial image')
    relative = '../shared/' if guide_dir else 'shared/'
    final_html = f'<img src="{relative}probe.png"><link href="{relative}theme.css"><p>after extra build</p>'
    (site / 'index.html').write_text(final_html, encoding='utf-8')
    spec = {'schema': 'pswb-page/1', 'title': 'Effective build spec', 'blocks': []}
    (site / 'guide.page.json').write_text(json.dumps(spec), encoding='utf-8')
    (root / 'shared/theme.css').write_text('body { color: green; }', encoding='utf-8')
    # The optional build edits an existing asset, then upload snapshots the final tree.
    image.write_bytes(b'broken by additional build')
    (root / 'repository-diagnostics.html').write_text('<p>additional output</p>', encoding='utf-8')
    path = tmp_path / 'artifact.tar'
    with tarfile.open(path, 'w') as bundle:
        bundle.add(root, arcname='.')
    original = path.read_bytes()
    assert validator.verify(path) == []  # Existence/links cannot diagnose corrupt PNG contents.
    output = tmp_path / 'runner temp' / 'overlay'
    roots = []

    def overlay(model, actual, *, site_root, pictures):
        roots.append(site_root)
        assert model == 'model from the effective spec'
        assert actual == site_root / guide_dir / 'index.html'
        assert actual.read_text(encoding='utf-8') == final_html
        assert (site_root / 'shared/probe.png').read_bytes() == b'broken by additional build'
        assert (site_root / 'shared/theme.css').read_text() == 'body { color: green; }'
        assert (site_root / 'repository-diagnostics.html').is_file()
        assert not pictures.is_relative_to(site_root)
        (pictures / 'overlay-360.png').write_bytes(b'backend evidence')
        return ['資産 画像を読み込めない /shared/probe.png']

    backend = SimpleNamespace(guide_model=Mock(return_value='model from the effective spec'), page_overlay=Mock(side_effect=overlay))
    monkeypatch.setitem(sys.modules, 'pswlib', SimpleNamespace(guide=backend))
    monkeypatch.setitem(sys.modules, 'pswlib.guide', backend)
    result_path = tmp_path / 'inspection.json'
    assert validator.main([str(path), '--report', str(result_path), '--repository', 'example/widget',
                           '--overlay', mode, '--guide-dir', guide_dir, '--output-dir', str(output)]) == expected_exit
    backend.guide_model.assert_called_once_with(spec, 'example/widget')
    backend.page_overlay.assert_called_once()
    report = json.loads(result_path.read_text(encoding='utf-8'))
    assert report['browser_status'] == report['guide_overlay']['status'] == 'failure'
    assert report['guide_overlay']['mode'] == mode and report['guide_overlay']['finding_count'] == 1
    assert report['error_count'] == expected_exit
    assert report['status'] == ('failure' if expected_exit else 'success')
    assert 'probe.png' in (output / 'overlay.md').read_text(encoding='utf-8')
    assert (output / 'overlay-360.png').is_file()
    assert path.read_bytes() == original and (site / 'index.html').read_text() == final_html
    assert not roots[0].exists() and not list(root.rglob('overlay*'))


@pytest.mark.parametrize('mode', ['strict', 'report'])
@pytest.mark.parametrize('bad', ['missing', 'traversal', 'symlink', 'duplicate'])
def test_static_artifact_failure_blocks_extraction_and_browser_even_in_report_mode(tmp_path, monkeypatch, mode, bad):
    files = {'index.html': b'<img src="missing.png">'} if bad == 'missing' else {'index.html': b'<p>guide</p>'}
    if bad == 'traversal':
        files['../escape.png'] = b'outside'
    path = archive(tmp_path, files)
    if bad in ('symlink', 'duplicate'):
        with tarfile.open(path, 'w') as bundle:
            entry = tarfile.TarInfo('index.html')
            if bad == 'symlink':
                entry.type, entry.linkname = tarfile.SYMTYPE, '/etc/passwd'
                bundle.addfile(entry)
            else:
                entry.size = 4
                bundle.addfile(entry, io.BytesIO(b'text'))
                bundle.addfile(entry, io.BytesIO(b'text'))
    backend = Mock()
    monkeypatch.setitem(sys.modules, 'pswlib', SimpleNamespace(guide=backend))
    monkeypatch.setitem(sys.modules, 'pswlib.guide', backend)
    report = {}
    out = tmp_path / 'evidence'
    errors = validator.verify(path, report, overlay=mode, output_dir=out)
    assert errors and report['browser_status'] == '未検証'
    assert report['guide_overlay']['status'] == 'skipped'
    backend.guide_model.assert_not_called()
    backend.page_overlay.assert_not_called()
    assert 'not run' in (out / 'overlay.md').read_text()
    assert not (tmp_path / 'escape.png').exists()


@pytest.mark.parametrize('mode, expected_exit', [('strict', 1), ('report', 0)])
@pytest.mark.parametrize('failure', ['missing spec', 'invalid spec', 'browser unavailable', 'guide escape'])
def test_final_overlay_preserves_incomplete_check_as_evidence(tmp_path, monkeypatch, mode, expected_exit, failure):
    files = {'index.html': b'<p>guide</p>'}
    if failure != 'missing spec':
        files['guide.page.json'] = b'invalid json' if failure == 'invalid spec' else b'{}'
    path = archive(tmp_path, files)
    backend = SimpleNamespace(guide_model=Mock(return_value='model'), page_overlay=Mock(side_effect=RuntimeError('Chromium unavailable')))
    monkeypatch.setitem(sys.modules, 'pswlib', SimpleNamespace(guide=backend))
    monkeypatch.setitem(sys.modules, 'pswlib.guide', backend)
    out, report_file = tmp_path / 'evidence', tmp_path / 'inspection.json'
    assert validator.main([str(path), '--overlay', mode, '--output-dir', str(out), '--report', str(report_file),
                           '--guide-dir', '../outside' if failure == 'guide escape' else '']) == expected_exit
    report = json.loads(report_file.read_text(encoding='utf-8'))
    assert report['guide_overlay']['status'] == 'error'
    assert report['guide_overlay']['finding_count'] == 1 and report['browser_status'] == '未検証'
    assert '重ねられない' in (out / 'overlay.md').read_text(encoding='utf-8')
    assert backend.page_overlay.call_count == (failure == 'browser unavailable')


def test_no_guide_remains_stdlib_only_without_browser_dependencies(tmp_path):
    path = archive(tmp_path, {'index.html': b'<p>no guide</p>'})
    report_file = tmp_path / 'inspection.json'
    result = run_cli(ROOT / 'scripts/verify_pages_artifact.py', str(path), '--report', str(report_file), python_options=('-S',))
    assert result.returncode == 0, result.stderr
    report = json.loads(report_file.read_text(encoding='utf-8'))
    assert report['browser_status'] == '未検証' and 'guide_overlay' not in report


def test_final_overlay_resolves_real_guide_provider(tmp_path, monkeypatch):
    # PSWB's entry no longer re-exports guide operations. Use the installed
    # real guide builder and model; only the browser boundary is substituted.
    from pswlib import guide

    source, site = tmp_path / 'guide.json', tmp_path / 'site'
    source.write_text(json.dumps({'schema': 'pswb-page/1', 'title': 'Relocated guide',
                                  'blocks': [{'type': 'text', 'text': 'Final text'}]}), encoding='utf-8')
    guide.guide_site(source, site, repository='example/widget', features=['-'], root=tmp_path)
    path = tmp_path / 'artifact.tar'
    with tarfile.open(path, 'w') as bundle:
        bundle.add(site, arcname='.')
    original = path.read_bytes()
    observed = []

    def overlay(model, actual, *, site_root, pictures):
        assert 'Relocated guide' in model and 'Relocated guide' in actual.read_text(encoding='utf-8')
        assert actual == site_root / 'index.html'
        observed.append(actual)
        return []

    monkeypatch.setattr(guide, 'page_overlay', overlay)
    report = {}
    assert validator.verify(path, report, repository='example/widget', overlay='strict',
                            output_dir=tmp_path / 'evidence') == []
    assert report['guide_overlay']['status'] == 'success' and len(observed) == 1
    assert path.read_bytes() == original


@pytest.mark.skipif(os.environ.get('PAGES_OVERLAY_BROWSER') != '1', reason='opt-in final-artifact browser regression; no added scheduled browser work')
@pytest.mark.parametrize('changed, mode', [
    ('control', 'strict'), ('css', 'strict'), ('js', 'strict'), ('image', 'strict'), ('image', 'report'),
])
def test_final_artifact_overlay_detects_post_build_asset_regressions_in_browser(tmp_path, monkeypatch, changed, mode):
    """Each build changes one asset. All paths still resolve in the final tar."""
    import struct
    from pswlib import guide, runbook
    from pswlib.studio import studio_png_encode

    root, source = tmp_path / 'published site', tmp_path / 'source.json'
    site = root / 'guide with spaces'
    shared = root / 'shared'
    shared.mkdir(parents=True)
    image, css, script = shared / 'probe.png', shared / 'theme.css', shared / 'guide.js'
    image.write_bytes(studio_png_encode(16, 16, b'\x00\x80\x40\xff' * (16 * 16)))
    css.write_text('/* initial theme */', encoding='utf-8')
    script.write_text('// initial script', encoding='utf-8')
    source.write_text(json.dumps({'schema': 'pswb-page/1', 'title': 'Final artifact guide', 'blocks': [
        {'type': 'image', 'src': '../shared/probe.png', 'alt': 'Published image'},
    ]}), encoding='utf-8')
    guide.guide_site(source, site, repository='example/widget', features=['-'], root=tmp_path)

    # A caller's layout loads two more assets alongside the guide image. The
    # published HTML is identical in all cases, including the passing control.
    index = site / 'index.html'
    includes = ('<link rel="stylesheet" href="../shared/theme.css">'
                '<script defer src="../shared/guide.js"></script>')
    html = index.read_text(encoding='utf-8').replace('</head>', includes + '</head>', 1)
    index.write_text(html, encoding='utf-8')

    expected_finding = None
    if changed == 'css':
        expected_finding = '📐 heading Final artifact guide'
        css.write_text('main > h1 { transform: translateX(32px); }', encoding='utf-8')
    elif changed == 'js':
        expected_finding = '実物 ⚠️ JavaScript final guide.js failed'
        script.write_text('throw new Error("final guide.js failed");', encoding='utf-8')
    elif changed == 'image':
        expected_finding = '実物 ⚠️ 資産 画像を読み込めない /shared/probe.png'
        image.write_bytes(b'not an image')

    def no_rebuild(*args, **kwargs):
        pytest.fail('final verification must not rebuild the guide or rerun commands')

    monkeypatch.setattr(guide, 'guide_site', no_rebuild)
    monkeypatch.setattr(runbook, 'run_steps', no_rebuild)
    path = tmp_path / 'artifact.tar'
    with tarfile.open(path, 'w') as bundle:
        bundle.add(root, arcname='.')
    original = path.read_bytes()
    out, report_file = tmp_path / 'evidence', tmp_path / 'inspection.json'
    expected_exit = int(changed != 'control' and mode == 'strict')
    assert validator.main([str(path), '--report', str(report_file), '--repository', 'example/widget',
                           '--guide-dir', site.name, '--overlay', mode, '--output-dir', str(out)]) == expected_exit
    report = json.loads(report_file.read_text(encoding='utf-8'))
    assert report['browser_status'] == ('success' if changed == 'control' else 'failure')
    findings = report['guide_overlay']['findings']
    if changed == 'control':
        assert findings == []
    for width in (360, 1280):
        if expected_finding:
            assert any(line.startswith(f'{width}px {expected_finding}') for line in findings), findings
        png = (out / f'overlay-{width}.png').read_bytes()
        assert png.startswith(b'\x89PNG')
        assert struct.unpack('>II', png[16:24]) == (width, 800)
    assert path.read_bytes() == original and index.read_text(encoding='utf-8') == html
