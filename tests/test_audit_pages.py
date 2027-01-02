"""Publication contracts: incomplete data never replaces the deployed artifact."""
import copy
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

import ci_status as ci
from scripts import build_audit_pages as build, verify_pages_artifact


def snapshot(at='2026-11-08T00:00:00+00:00'):
    return {'schema':'parent-audit/1', 'generated_at':at, 'owner':ci.OWNER, 'repositories':['Demo'],
            'ignored_checks':[], 'records':[{'id':'Demo#1','repository':'Demo','number':1,'kind':'pr',
            'url':'https://github.com/myon-bioinformatics/Demo/pull/1','title':'test <script>',
            'head_sha':'a'*40,'head_ref':'feat','base_ref':'main','ci':'COMPLETE','checks':[],
            'review':0,'review_complete':True,'state':'','notes':'','draft':False,'depends_on':[],'conflict':False}],
            'summary':{'repositories':1,'pull_requests':1,'issues':0,'ci_failed':0,'conflicts':0,'stacked':0,'done':0,'conventions':0},
            'errors':[], 'truncated':[], 'conventions':[], 'changes':{'new':[],'gone':[],'changed':[]}}


class IntegrationSummaryTests(unittest.TestCase):
    def test_integration_card_is_written_by_python_and_escaped(self):
        """🔀 統合後の確認 lives in 🛰️ 継続監査's ▥ overview: every value escaped, the check states in words."""
        from scripts.unified_operations import _integrations
        ui = ci._load_pysaiyanweboo()
        self.assertEqual(_integrations(ui, []), '')
        rows = [{
            'repository': 'A<b>', 'open_prs': 0, 'branch': None, 'head_sha': 'abc', 'checked_at': None, 'ci': 'NO CHECKS', 'next': None,
            'checks': [{'name': 'ci', 'conclusion': None, 'status': 'queued'}], 'explanations': ['x&y'],
            'references': [{'kind': 'vendor', 'consumer': 'B', 'state': '一致', 'sha': 's', 'revision': 'r'}],
            'evidence': [{'current': True, 'sha': 's', 'command': 'pytest', 'result': 'ok', 'source': 'log', 'facts': ['f1']}],
            'merged': [{'url': 'https://github.com/"1', 'number': 1, 'title': 't', 'merged_at': 'm', 'merge_commit_sha': 'c'}]},
            {'repository': 'C', 'open_prs': 2, 'ci': 'ODD'}]
        card = _integrations(ui, rows)
        for part in ('A&lt;b&gt;<br><small>🔀 0</small>', '未取得<br><small>abc</small><br><small>未取得</small>', 'チェックなし</span><br><small>ci: queued</small>',
                     '<br><small>x&amp;y</small><details>', '<p>vendor: B · 一致<br><small>s / 観測元 r</small></p>',
                     '<p>現在SHAの記録 · <code>s</code><br><small>pytest: ok</small><br><small>log</small><br><small>f1</small></p>', '🔀 直近のマージ 1',
                     'href="https://github.com/&quot;1"', '>ODD</span>', '🔀 直近のマージ 0', 'data-ui-scroll="table"'):
            self.assertIn(part, card)
        self.assertNotIn('<b>', card)


class PublicationTests(unittest.TestCase):

    def test_canonical_integration_evidence_is_required_and_unique(self):
        original = build.read_integration_evidence(build.ROOT / 'docs/audit-pages.md')
        self.assertGreaterEqual(len(original['Aoi']), 40)
        # Validate every canonical report through the same contract as the Pages build.
        rows = [{'repository': name, 'head_sha': None} for name in original]
        ci.explain_integrations(rows, [], {}, original)
        for row in rows:
            self.assertEqual(len(row['evidence']), len(original[row['repository']]))
        self.assertFalse((build.ROOT / 'site/integration-evidence.json').exists())
        codec = ci.load_vendor_module('json_structure')
        fixture = {'schema': 'integration-evidence/1', 'reports': {
            'Demo': [{'sha': 'a' * 40, 'receipt': {'attempt': None, 'facts': ['真', 'a,b'], 'ok': False}}]}}
        block = '~~~toon integration-evidence\n' + codec.dump_toon(fixture) + '~~~\n'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'audit.md'
            path.write_text('~~~toon\nexample: true\n~~~\n' + block, encoding='utf-8')
            self.assertEqual(build.read_integration_evidence(path), fixture['reports'])
            for malformed in ('# Missing', block + block,
                              '~~~toon integration-evidence\nschema: wrong\n~~~\n',
                              block.replace('Demo[1]', 'Demo[2]')):
                path.write_text(malformed, encoding='utf-8')
                with self.assertRaises(ValueError):
                    build.read_integration_evidence(path)

    def test_cli_failure_retains_deployment_and_reports_redacted_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'dist'
            out.mkdir()
            (out / 'index.html').write_text('old')
            err = io.StringIO()
            failure = ci.ghi.Error('permission_or_rate_limit')
            with patch.object(build, 'build', side_effect=failure), patch('sys.stderr', err):
                self.assertEqual(build.main(['--out', str(out)]), 2)
            self.assertIn('Error: permission_or_rate_limit; deployment retained', err.getvalue())
            err = io.StringIO()
            with patch.dict(os.environ, {'GH_TOKEN': 'gh-secret-test', 'GITHUB_TOKEN': 'github-secret-test'}), \
                    patch.object(build, 'build', side_effect=ValueError('gh-secret-test\ngithub-secret-test')), \
                    patch('sys.stderr', err):
                self.assertEqual(build.main(['--out', str(out)]), 2)
            self.assertNotIn('secret-test', err.getvalue())
            self.assertIn('ValueError: *** ***; deployment retained', err.getvalue())
            self.assertEqual((out / 'index.html').read_text(), 'old')

    def test_incomplete_inventory_reports_bounded_redacted_reason_counts(self):
        snap = snapshot()
        snap['errors'] = [{'error': 'Error', 'detail': 'permission_or_rate_limit private-test-secret'}] * 22
        snap['errors'].append({'error': 'ValueError', 'detail': 'bad head'})
        with patch.dict(os.environ, {'GH_TOKEN': 'private-test-secret'}):
            with self.assertRaises(ValueError) as caught:
                build.ensure_complete(snap)
        message = str(caught.exception)
        self.assertIn('23 observation errors', message)
        self.assertIn('22× Error: permission_or_rate_limit ***', message)
        self.assertNotIn('private-test-secret', message)
        snap['errors'] = []
        snap['truncated'] = ['Demo']
        with self.assertRaisesRegex(ValueError, '0 observation errors, 1 truncated inventories'):
            build.ensure_complete(snap)

    def test_404_only_is_optional_and_other_http_errors_stop_build(self):
        for code in (404,403,429,503):
            with self.subTest(code=code), patch.object(build.urllib.request,'urlopen',side_effect=urllib.error.HTTPError('https://example.test',code,'error',None,None)):
                if code == 404:
                    self.assertIsNone(build.previous_json('https://example.test/data.json'))
                else:
                    with self.assertRaises(urllib.error.HTTPError):build.previous_json('https://example.test/data.json')

    def test_corrupt_or_oversized_previous_is_rejected(self):
        for body in (b'<html>error</html>', b'[]', b'x'*101):
            response=io.BytesIO(body)
            with patch.object(build.urllib.request,'urlopen',return_value=response), patch.object(build,'MAX_BYTES',100):
                with self.assertRaises(ValueError):build.previous_json('https://example.test/data.json')

    def test_complete_zero_open_prs_is_valid_but_empty_inventory_is_not(self):
        snap=snapshot();snap['records']=[]
        build.ensure_complete(snap)
        snap['repositories']=[]
        with self.assertRaises(ValueError):build.ensure_complete(snap)

    def test_incomplete_checks_reviews_lists_and_errors_keep_existing_output(self):
        for field,value in [('errors',[{'error':'RateLimit'}]),('truncated',['Demo']),('ci','UNKNOWN'),('review_complete',False)]:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                out=Path(tmp)/'dist';out.mkdir();(out/'index.html').write_text('good deployment')
                snap=snapshot()
                if field in ('errors','truncated'):snap[field]=value
                else:snap['records'][0][field]=value
                with patch.object(build,'public_repositories',return_value=['Demo']), patch.object(ci,'audit',return_value=snap):
                    with self.assertRaises(ValueError):build.build(out)
                self.assertEqual((out/'index.html').read_text(),'good deployment')
                self.assertFalse((out/'data.json').exists())

    def test_invalid_previous_schema_preserves_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'dist';out.mkdir();(out/'index.html').write_text('old')
            before=Path(tmp)/'before.json';before.write_text('{"items":[]}')
            with self.assertRaises(ValueError):build.build(out,previous=str(before))
            self.assertEqual((out/'index.html').read_text(),'old')

    def test_success_builds_relocatable_ui_report_data_and_history(self):
        from pswlib import sources as _psw_sources
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'dist'
            manifest=Path(tmp)/'pages-links.json'
            manifest.write_text('{"sites":[{"base_url":"https://example.github.io/Demo/"}]}', encoding='utf-8')
            with patch.object(build,'public_repositories',return_value=['Demo']),patch.object(ci,'audit',return_value=snapshot()) as audit:
                build.build(out, pages_links_manifest=manifest)
            self.assertTrue(audit.call_args.kwargs['strict'])
            archive_path = Path(tmp) / 'dashboard.tar'
            with tarfile.open(archive_path, 'w') as archive:
                archive.add(out, arcname='.')
            self.assertEqual(verify_pages_artifact.verify(archive_path), [])
            typo = out / 'fragment-typo.html'
            typo.write_text('<a href="index.html#opss">invalid tab</a>', encoding='utf-8')
            with tarfile.open(archive_path, 'w') as archive:
                archive.add(out, arcname='.')
            self.assertEqual(verify_pages_artifact.verify(archive_path), [
                'fragment-typo.html: missing fragment #opss in index.html',
            ])
            typo.unlink()
            self.assertFalse((out/'scroll-controls.js').exists())
            for gone in ('app.js', 'style.css', 'audit-model.js', 'integration.js', 'integration_plan.py', 'pswb-shell.css'):
                self.assertFalse((out/gone).exists(), gone)                                         # 🗑️ the observatory page is retired
            for path in ('index.html','compaction.html','pswb-scroll.js','pswb-records.js','data.json','report.html','history.json','pages-source.zip','.nojekyll'):
                self.assertTrue((out/path).is_file(),path)
            html=(out/'index.html').read_text()
            self.assertIn('<title>🛰️ 継続監査</title>', html)                                     # 🏷️ the tab: icon and words
            self.assertIn('<section id="home" data-ui-view data-title="🛰️ 継続監査"', html)              # 🏠 sets the same title
            self.assertIn('<section id="overview" data-ui-view', html)
            # 🧰 The site's pages. 🔎 BlueProbe reads each built page's DOM (no browser, so every run): the shared header and
            # 🚪 once, the 🚪 leading to every page of the site from where it is with this one marked, and every table in its
            # own sideways scroll box. BrowserTestKit walks them in a phone browser (below).
            import blueprobe
            from scripts.unified_operations import SITE_PAGES
            self.assertEqual([name for _, name in SITE_PAGES], ['index.html', 'report.html', 'tools/format-lab/index.html', 'compaction.html',
                                                               'nano-environment-benchmarks.html'])
            ledger_name = 'nano-environment-benchmarks.html'
            ledger = (out / ledger_name).read_text(encoding='utf-8')
            texts = {'index.html': html, ledger_name: ledger}
            expected_pages = sorted((out / other).resolve() for _, other in SITE_PAGES)
            for _, name in SITE_PAGES:
                document = texts[name] if name in texts else (out / name).read_text(encoding='utf-8')
                tree = blueprobe.HtmlTree(document)
                self.assertEqual((len(tree.css('[data-ui-chrome]')), len(tree.css('.ui-door-foot')), len(tree.css('footer'))), (1, 1, 1), name)   # 🦶 one footer landmark (#687)
                home = tree.css('a.ui-world-home')
                self.assertEqual(len(home), 1, name)
                self.assertEqual(home[0].attributes.get('href'), 'https://myon-bioinformatics.github.io/', name)
                self.assertEqual(home[0].attributes.get('aria-label'), 'ホーム', name)
                icons = tree.css('a.ui-world-home > img.ui-world-favicon')
                self.assertEqual(len(icons), 1, name)
                icon = icons[0].attributes
                expected = '../' * name.count('/') + 'favicon.png' if '/' in name else './favicon.png'
                self.assertEqual({key: icon.get(key) for key in ('src', 'width', 'height', 'alt')},
                                 {'src': expected, 'width': '24', 'height': '24', 'alt': ''}, name)
                self.assertEqual((out / name).parent.joinpath(icon['src']).resolve(), (out / 'favicon.png').resolve(), name)
                options = tree.css('.ui-door-foot option')
                ways = [o.attributes.get('value') or '' for o in options]
                pages = [way for way in ways if way.endswith('.html')]                                # 🏠 🐙 lead off the site
                self.assertEqual(sorted((out / name).parent.joinpath(way).resolve() for way in pages), expected_pages, name)
                here = [o.attributes.get('value') for o in options if 'selected' in o.attributes]
                self.assertEqual(here, ['./' + name.rsplit('/', 1)[-1]], name)
                table_count = len(tree.css('table'))
                self.assertEqual(table_count, len(tree.css('[data-ui-scroll=table] > table')), name)
                if name == ledger_name:
                    self.assertGreaterEqual(table_count, 2)
            self.assertNotIn('🗃️ フォーマットラボ</a>', html)                                        # the dashboard's own footer links are gone
            source = build.ROOT / 'site/nano-environment-benchmarks.md'
            self.assertEqual((out / source.name).read_bytes(), source.read_bytes())
            self.assertNotIn('<nav aria-label="台帳の操作">', ledger)                                # the ledger's own way back is gone: the header's 🏠
            self.assertIn(f'<body data-ui-theme="{build.THEME}"', ledger)          # 📏 a PSWB document: no style.css
            # 🔎 The reference, not the substring: PSWB's inline script may say ``box.style.cssText``.
            self.assertEqual([link.attributes.get('href') for link in blueprobe.HtmlTree(ledger).css('link[rel=stylesheet]')], [])
            self.assertIn('href="nano-environment-benchmarks.md" download', ledger)
            ledger_tree = blueprobe.HtmlTree(ledger)
            headings = [h.attributes.get('id') for h in ledger_tree.css('main.ui-page h2')]
            from urllib.parse import unquote
            contents = [unquote(link.attributes['href'])[1:] for link in ledger_tree.css('nav[aria-label="台帳の目次"] a')]
            self.assertGreaterEqual(len(contents), 2)
            self.assertEqual(contents, headings)
            self.assertEqual(len(set(contents)), len(contents))
            self.assertIn('<script type="module" src="pswb-records.js"></script>', html)               # 🛰️ PSWB views and records, no app script
            self.assertNotIn('UnifiedModel', html)
            self.assertIn('Pagesサイト間のリンク検証', html)
            from scripts.unified_operations import read_audit_markdown
            data = read_audit_markdown((out/'audit.md').read_text(encoding='utf-8'))
            links = data['pages_links']
            self.assertEqual(links['schema'], 'pages-links-audit/1')
            self.assertEqual(links['summary']['unavailable_sites'], 1)
            self.assertEqual(links['summary']['missing_file'], 0)
            self.assertNotIn(str(manifest), html)
            self.assertIn('pswb-scroll.js', html)
            for legacy in ('workspace.html', 'evidence.html', 'dependencies.html', 'operations.html', 'records.html', 'component-ops'):
                self.assertFalse((out/legacy).exists(), legacy)                                   # 🗑️ no ↪️ pages for the old names
            self.assertNotIn('src="/',html)
            ui = ci._load_pysaiyanweboo()
            for name in ('scroll.js', 'records.js'):
                self.assertEqual((out/('pswb-' + name)).read_text(), _psw_sources.js_source(name))
            self.assertEqual(data['schema'], 'integrated-operations/1')
            # The historical research data is one native TOON original. Preserve the
            # old public JSON bytes and every typed field in the integrated audit.
            from hashlib import sha256
            source_research = build.ROOT / 'site/ui/research-audit.toon'
            self.assertFalse(source_research.with_suffix('.json').exists())
            self.assertEqual((out/'research-audit.toon').read_bytes(), source_research.read_bytes())
            research = ci.load_vendor_module('json_structure').parse_toon(source_research.read_bytes())
            self.assertEqual(data['research'], research)
            self.assertEqual(json.loads((out/'research-audit.json').read_text(encoding='utf-8')), research)
            self.assertEqual(sha256((out/'research-audit.json').read_bytes()).hexdigest(),
                             'e8214ba6cd07d60b9265bd5a52de72af53ee89ad0d22e0b734299209049c49dc')
            self.assertEqual(research['observed_at'], '2026-11-14T07:57:03.841Z')
            self.assertEqual((len(research['cases']), len(research['sources']), len(research['checks'])), (12, 9, 127))
            self.assertIn('href="./research-audit.toon" download', html)
            self.assertIn('href="./research-audit.json" download', html)
            for retired in ('integration-audit.md', 'unified-data.json'):
                self.assertFalse((out/retired).exists(), retired)
            self.assertNotIn('Repository Observatory', html)
            import zipfile
            with zipfile.ZipFile(out/'pages-source.zip') as archive:
                self.assertEqual(archive.read('site/ui/compaction.page.toon'), (build.ROOT/'site/ui/compaction.page.toon').read_bytes())
                self.assertEqual(archive.read('site/ui/research-audit.toon'), source_research.read_bytes())
                self.assertNotIn('site/ui/research-audit.json', archive.namelist())
                self.assertFalse(any(name.startswith('site/component-ops/') for name in archive.namelist()))
                self.assertEqual(archive.read('site/' + source.name), source.read_bytes())
            compaction = (out/'compaction.html').read_text()                                   # 🗜️ drawn from the page data by PSWB
            self.assertIn('data-ui-journal="compaction"', compaction)
            self.assertIn('export function bindJournal', compaction)
            self.assertNotIn('compaction-review.js', compaction)
            self.assertIn('&lt;script&gt;',(out/'report.html').read_text())
            self.assertEqual(json.loads((out/'data.json').read_text())['schema'],'parent-audit/1')
            self.assertEqual(len(json.loads((out/'history.json').read_text())['weeks']),1)
            self.assertEqual((out/'favicon.ico').read_bytes(), (build.ROOT/'assets/brand/favicon.ico').read_bytes())
            self.assertEqual((out/'icon.png').read_bytes(), (build.ROOT/'assets/brand/profile-icon.png').read_bytes())
            self.assertEqual((out/'favicon.png').read_bytes(), (build.ROOT/'assets/brand/favicon.png').read_bytes())
            self.assertIn('rel="icon" href="favicon.ico"', html)
            self.assertIn('rel="icon" type="image/png" href="favicon.png"', html)
            self.assertNotIn('href="/favicon', html)

    def test_btk_walks_every_site_page_in_a_phone_browser(self):
        """📱 BrowserTestKit walks the built site at 392×800: each page's shared chrome comes up (PSWB's script ran),
        with no uncaught page error and nothing wider than the phone."""
        try:
            import btk
            from btklib import route_trail
            import playwright  # noqa: F401  (the runtime route_trail starts)
        except ImportError:
            self.skipTest('BrowserTestKit with Playwright is not installed')
        from scripts.unified_operations import SITE_PAGES
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'dist'
            with patch.object(build, 'public_repositories', return_value=['Demo']), patch.object(ci, 'audit', return_value=snapshot()):
                build.build(out)
            with btk.serve_static(out) as base:
                steps = [{'emoji': label.split()[0], 'route': '/' + name, 'url': base + '/' + name,
                          'ready': {'selector': '.ui-chrome[data-js] a.ui-world-home img.ui-world-favicon'}} for label, name in SITE_PAGES]
                result = route_trail.run_plan(steps, viewport={'width': 392, 'height': 800}, page_checks=True)
        self.assertTrue(result['ok'], result.get('error'))
        self.assertEqual(result['completed'], len(SITE_PAGES))

    def test_fleet_section_is_published_with_the_snapshot_and_never_blocks_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'dist'
            seen = []
            report = {'schema': 'vendor-fleet-report/1', 'status': 'unavailable', 'error': 'OSError'}
            with patch.object(build, 'public_repositories', return_value=['Demo']), patch.object(ci, 'audit', return_value=snapshot()):
                build.build(out, fleet=lambda names, before: seen.append((names, before)) or report)
            self.assertEqual(seen, [(['Demo'], None)])
            self.assertEqual(json.loads((out / 'data.json').read_text())['fleet'], report)
            self.assertIn('取得できませんでした', (out / 'report.html').read_text())
        import vendor_fleet_plan
        with patch.object(vendor_fleet_plan, 'report', side_effect=OSError('offline')):
            self.assertEqual(build.fleet_report(['Demo'], None), report)
        full = {'schema': 'vendor-fleet-report/1', 'generated_at': '2026-11-09T00:00:00+00:00', 'facts': [{'key': 'k'}],
                'targets': {'repositories': [{'repository': 'app', 'category': 'target', 'repository_id': 1, 'revision': 'a' * 40}]},
                'graph': {'edges': [{'kind': 'vendor', 'source': 'tool:tool.py', 'target': 'app:vendor/tool.py',
                                     'lock': 'app:vendor.lock.json', 'pin': 'b' * 40, 'blob': 'c' * 40}], 'kinds': {'vendor': 1}}}
        section, graph = build.split_fleet(full)
        self.assertNotIn('edges', section['graph'])
        self.assertNotIn('facts', section)
        self.assertEqual(section['graph']['edges_omitted'], 1)
        self.assertTrue(any(g.get('vd') == ['tool/tool.py'] for g in graph['@graph']))
        self.assertEqual(build.split_fleet(report), (report, None))

    def test_renderer_failure_preserves_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'dist';out.mkdir();(out/'index.html').write_text('old')
            with patch.object(build,'public_repositories',return_value=['Demo']),patch.object(ci,'audit',return_value=snapshot()),patch.object(ci,'render_audit_html',side_effect=RuntimeError('bad render')):
                with self.assertRaises(RuntimeError):build.build(out)
            self.assertEqual((out/'index.html').read_text(),'old')

    def test_first_good_week_is_retained_and_jst_monday_rolls_week(self):
        first=snapshot('2026-11-08T14:59:00+00:00') # Sunday 23:59 JST
        hist=build.weekly_history(first,None)
        same=copy.deepcopy(first);same['records'][0]['head_sha']='b'*40
        self.assertEqual(build.weekly_history(same,hist),hist)
        next_week=snapshot('2026-11-08T15:00:00+00:00') # Monday 00:00 JST
        after=build.weekly_history(next_week,hist)
        self.assertEqual([x['week'] for x in after['weeks']],['2026-W45','2026-W46'])
        self.assertEqual(hist['weeks'][0]['snapshot']['records'][0]['head_sha'],'a'*40)

    def test_history_is_bounded_to_latest_thirteen_weeks(self):
        hist={'schema':'parent-audit-history/1','weeks':[{'week':f'2026-W{x:02d}','at':'old','snapshot':snapshot()} for x in range(1,45)]}
        result=build.weekly_history(snapshot(),hist)
        self.assertEqual(len(result['weeks']),13)
        self.assertEqual(result['weeks'][-1]['week'],'2026-W45')
        self.assertEqual(len(hist['weeks']),44)

    def test_scope_uses_public_inventory_and_never_names_unavailable_repos(self):
        with patch.object(ci.ghi,'owner_repositories',return_value=[{'name':'Demo'}]) as inventory:
            self.assertEqual(build.public_repositories(),['Demo'])
            self.assertTrue(inventory.call_args.kwargs['include_forks'])
            with self.assertRaisesRegex(ValueError,'^requested scope includes an unavailable repository$'):
                build.public_repositories(['hidden-private-name'])


class StrictObservationTests(unittest.TestCase):
    def collect(self, *, head_changed=False, checks_complete=True, reviews_complete=True, issues_truncated=False, statuses=None, files=None, file_count=None, base_changed=False):
        pull={'number':1,'title':'test','draft':False,'head_sha':'z'*40,'head_ref':'old','base_ref':'main','updated_at':'t','url':'https://github.com/myon-bioinformatics/Demo/pull/1'}
        detail={'state':'open','head':{'sha':'a'*40,'ref':'feat'},'base':{'ref':'main','sha':'c'*40},'mergeable':True,'changed_files':len(files or []) if file_count is None else file_count}
        final=copy.deepcopy(detail)
        if head_changed:final['head']['sha']='b'*40
        if base_changed:final['base']['sha']='d'*40
        with patch.object(ci.ghi,'pull_requests',return_value={'pull_requests':[pull],'truncated':False}),patch.object(ci.ghi,'issues',return_value={'issues':[],'truncated':issues_truncated}),patch.object(ci.ghi,'request',side_effect=[detail,final]),patch.object(ci.ghi,'checks_for_sha',return_value={'complete':checks_complete,'checks':[]}) as checks,patch.object(ci.ghi,'pages',side_effect=lambda path: (files or []) if path.endswith('/files') else (statuses or [])),patch.object(ci.ghi,'review_threads',return_value={'complete':reviews_complete,'threads':[{'is_resolved':False}]}):
            result=ci.audit_repository('Demo',strict=True)
            self.assertEqual(checks.call_args.args[1],'a'*40,'use detail head, not the outdated listing head')
            return result

    def test_reobserves_detail_head_and_counts_actual_unresolved_threads(self):
        rows,partial=self.collect()
        self.assertFalse(partial);self.assertEqual(rows[0]['head_sha'],'a'*40)
        self.assertEqual(rows[0]['review'],1);self.assertTrue(rows[0]['review_complete'])

    def test_head_move_or_incomplete_check_review_observation_is_rejected(self):
        for kwargs in ({'head_changed':True},{'checks_complete':False},{'reviews_complete':False}):
            with self.subTest(kwargs=kwargs),self.assertRaises(RuntimeError):self.collect(**kwargs)

    def test_issue_pagination_is_not_silently_ignored(self):
        self.assertTrue(self.collect(issues_truncated=True)[1])

    def test_legacy_status_failure_and_retry_latest_context_are_aggregated(self):
        rows,_=self.collect(statuses=[{'id':2,'context':'external','state':'failure','target_url':'https://github.com/test'}])
        self.assertEqual(rows[0]['ci'],'FAILED');self.assertEqual(rows[0]['checks'][0]['url'],'https://github.com/test')
        rows,_=self.collect(statuses=[{'id':3,'context':'external','state':'success'},{'id':2,'context':'external','state':'failure'}])
        self.assertEqual(rows[0]['ci'],'COMPLETE')

    def test_changed_files_have_exact_head_and_base_and_missing_page_rejects(self):
        rows,_=self.collect(files=[{'filename':'.github/workflows/ci.yml'},{'filename':'app.py'}])
        self.assertEqual(rows[0]['changed_files'],['.github/workflows/ci.yml','app.py'])
        self.assertEqual(rows[0]['files_head'],rows[0]['head_sha'])
        self.assertEqual(rows[0]['base_sha'],'c'*40)
        for args in ({'file_count':2,'files':[{'filename':'app.py'}]}, {'base_changed':True}):
            with self.subTest(args=args),self.assertRaises(RuntimeError):self.collect(**args)

    def test_truncated_workflow_tree_stops_publication(self):
        with patch.object(ci,'audit_repository',return_value=([],False)),patch.object(ci,'conventions_repository',return_value=([],True)):
            snap=ci.audit(['Demo'],strict=True)
        self.assertEqual(snap['truncated'],['Demo'])
        with self.assertRaises(ValueError):build.ensure_complete(snap)


class PswbMigrationTests(unittest.TestCase):
    def test_scoped_build_does_not_probe_unselected_repositories(self):
        def fetch(path):
            self.fail('unexpected public API read')
        self.assertIsNone(build.pswb_migration({'integrations': []}, fetch))

    def fixture(self, *, move=False, partial=False, registry_error=False):
        import base64
        integrations = [{'repository': repo, 'head_sha': 'a' * 40} for repo, _ in build.PSWB_TARGETS]
        calls = []
        def encoded(value):
            return {'sha': 'b' * 40, 'content': base64.b64encode(json.dumps(value).encode()).decode()}
        def fetch(path):
            calls.append(path)
            if '/contents?ref=' in path:
                return [{'path': build.vendor_consumers.REGISTRY_PATH, 'type': 'file'}]
            if f'/contents/{build.vendor_consumers.REGISTRY_PATH}' in path:
                if registry_error:
                    raise RuntimeError('unavailable')
                doc = {'schema': 'vendor-consumers/1', 'consumers': [{
                    'repository': 'owner/consumer', 'lock': 'vendor.lock.json',
                    'entries': [{'repository': 'owner/tool', 'source': 'tool.py',
                                 'destination': 'vendor/tool.py'}]}]}
                return {'sha': 'b' * 40, 'content': base64.b64encode(
                    build.vendor_consumers.dumps_jsonl(doc).encode()).decode()}
            if '/pulls/' in path:
                return {'state': 'closed', 'draft': False, 'mergeable': False,
                        'merged_at': '2026-11-13T07:30:47Z', 'merge_commit_sha': 'c' * 40,
                        'head': {'sha': 'd' * 40}, 'base': {'sha': 'e' * 40}}
            if '/actions/runs?' in path:
                return {'total_count': 2 if partial else 1, 'workflow_runs': [
                    {'id': 1, 'name': '<script>', 'workflow_id': 1, 'head_sha': 'd' * 40,
                     'status': 'completed', 'conclusion': 'success', 'run_attempt': 1,
                     'event': 'push', 'html_url': 'https://github.com/myon-bioinformatics/Aoi/actions/runs/1'}]}
            if '/contents/vendor.lock.json' in path:
                return encoded({'files': []})
            if '/compare/' in path:
                return {'status': 'ahead', 'behind_by': 0}
            if '/git/ref/' in path:
                return {'object': {'sha': ('f' if move else 'a') * 40}}
            self.fail(path)
        return {'integrations': integrations}, fetch, calls

    def test_closed_mergeable_false_is_not_a_conflict_and_pswb_ui_is_reused(self):
        s, fetch, calls = self.fixture()
        value = build.pswb_migration(s, fetch)
        self.assertEqual(len(value['rows']), 8)
        self.assertEqual({r['state'] for r in value['rows']}, {'完了'})
        self.assertTrue(all(r['main_contains_merge'] for r in value['rows']))
        pswb = next(r for r in value['rows'] if r['repository'] == 'PySaiyanWeBoo')
        self.assertEqual(pswb['stage'], 3)
        self.assertEqual(len(pswb['dependencies']), 7)
        self.assertTrue(all('?ref=' + 'a' * 40 in p for p in calls if '/contents/' in p))

    def test_partial_runs_moving_main_and_registry_failure_are_not_complete(self):
        for options in ({'move': True}, {'partial': True}, {'registry_error': True}):
            with self.subTest(options=options):
                s, fetch, _ = self.fixture(**options)
                value = build.pswb_migration(s, fetch)
                self.assertEqual({r['state'] for r in value['rows']}, {'調査中'})

    def test_independent_migration_rows_overlap_and_keep_per_row_guards(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier, Lock

        together = Barrier(2, timeout=20)
        guard = Lock()
        names = [repo for repo, _ in build.PSWB_TARGETS]
        first, moved, partial, broken, failed = names[:5]

        def run(parallel):
            snap, original, calls = self.fixture()
            seen = set()
            phase_calls = {name: [] for name in names}
            registry_calls = []

            def fetch(path):
                name = path.split('/')[3]
                if '/contents?ref=' in path or f'/contents/{build.vendor_consumers.REGISTRY_PATH}' in path:
                    registry_calls.append(path)
                    return original(path)
                # The registry must be obtained before any independent observation.
                self.assertEqual(len(registry_calls), 2)
                with guard:
                    phase_calls[name].append(path)
                    initial = name not in seen
                    seen.add(name)
                if parallel and initial and name in (first, moved):
                    together.wait()
                if name == broken and '/contents/vendor.lock.json' in path:
                    raise OSError('unavailable lock')
                value = original(path)
                if name == moved and '/git/ref/' in path:
                    return {'object': {'sha': 'f' * 40}}
                if '/actions/runs?' in path:
                    if name == partial:
                        return dict(value, total_count=2)
                    if name == failed:
                        old = value['workflow_runs'][0]
                        return {'total_count': 2, 'workflow_runs': [
                            dict(old, run_attempt=2, conclusion='failure'), old]}
                return value

            if parallel:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    result = build.pswb_migration(snap, fetch, map_repositories=pool.map)
            else:
                result = build.pswb_migration(snap, fetch)
            for row in result['rows']:
                row.pop('checked_at')
            result.pop('checked_at')
            return result, phase_calls, registry_calls

        serial = run(False)
        parallel = run(True)
        self.assertEqual(parallel, serial)
        rows, calls, _ = parallel
        self.assertEqual([row['repository'] for row in rows['rows']], names)
        by_name = {row['repository']: row for row in rows['rows']}
        self.assertEqual(by_name[first]['state'], '完了')
        self.assertFalse(by_name[moved]['complete'])
        self.assertEqual(by_name[partial]['state'], '調査中')
        self.assertFalse(by_name[broken]['complete'])
        self.assertEqual(by_name[failed]['state'], 'ブロッカー')
        self.assertEqual(by_name[failed]['runs']['head']['runs'][0]['run_attempt'], 2)
        # Preserve two separate PR reads, final default-ref check and per-row order.
        for name in (first, moved, partial, failed):
            self.assertEqual(sum('/pulls/' in path for path in calls[name]), 2)
            self.assertIn('/git/ref/heads/main', calls[name][-1])

    def test_later_success_supersedes_an_older_failure_for_the_same_workflow_event(self):
        snap, original, _ = self.fixture()
        def fetch(path):
            value = original(path)
            if '/actions/runs?' in path:
                run = value['workflow_runs'][0]
                return {'total_count': 2, 'workflow_runs': [dict(run, id=2), dict(run, conclusion='failure')]}
            return value
        result = build.pswb_migration(snap, fetch)
        self.assertEqual({r['state'] for r in result['rows']}, {'完了'})
        self.assertTrue(all(len(r['runs']['head']['runs']) == 1 for r in result['rows']))


if __name__ == '__main__':
    unittest.main()



class GithubEvidencePagesTests(unittest.TestCase):
    def test_counts_keep_missing_api_values_distinct_from_observed_inventory(self):
        result = build.github_evidence(snapshot())
        count = result['repository_counts'][0]
        self.assertEqual((count['issues'], count['pull_requests']), (0, 1))
        self.assertIsNone(count['open_issues_count'])
        self.assertIsNone(count['get_issues'])

    def test_changes_compare_semantic_values_and_preserve_capture_date(self):
        current = snapshot()
        current['records'][0]['github_state'] = 'open'
        captured = {'schema':'github-evidence/1', 'built_at':'2026-11-01T00:00:00Z',
                    'records':[dict(current['records'][0], head_sha='b'*40, events=[])]}
        result = build.github_evidence(current, captured)
        self.assertEqual(result['previous_at'], captured['built_at'])
        self.assertEqual(result['changes'][0]['changes']['head_sha']['before'], 'b'*40)
        self.assertNotIn('metadata_checked', result['changes'][0]['changes'])

    def test_current_head_invalidates_captured_ci_without_inventing_closure(self):
        from scripts.build_audit_pages import github_evidence as project
        current = snapshot()
        current['records'][0].update(head_sha='b'*40, ci_head='b'*40,
                                     metadata_checked=current['generated_at'], github_state='open',
                                     checks=[{'name':'CI','status':'completed','conclusion':'success'}])
        captured = {'schema':'github-evidence/1', 'records':[
            dict(current['records'][0], head_sha='a'*40, metadata_checked='2026-11-01T00:00:00Z',
                 events=[{'type':'ci','head_sha':'a'*40,'conclusion':'success'}]),
            {'id':'Demo#2','repository':'Demo','kind':'pr','number':2,'github_state':'open','events':[]},
            {'id':'unavailable#3','repository':'unavailable','kind':'pr','number':3,'events':[]}]}
        result = project(current, captured)
        records = {x['id']:x for x in result['records']}
        self.assertNotIn('unavailable#3', records)
        record = records['Demo#1']
        self.assertEqual(record['head_sha'], 'b'*40)
        self.assertTrue(record['events'][0]['historical'])
        self.assertEqual(record['events'][-1]['head_sha'], 'b'*40)
        self.assertIsNone(record['events'][-1]['at'])
        self.assertEqual(records['Demo#2']['github_state'], 'open')
        self.assertEqual(records['Demo#2']['inventory_presence'], 'absent')
        self.assertNotIn('main_sha', record)
        self.assertFalse(captured['records'][0]['events'][0].get('historical', False))

    def test_post_merge_requires_exact_successful_commit_and_main_is_independent(self):
        from scripts.build_audit_pages import github_evidence as project
        for sha, ci, branch, expected in [('m'*40,'COMPLETE','main',True),
                                           ('n'*40,'COMPLETE','main',False),
                                           ('m'*40,'FAILED','main',False),
                                           ('m'*40,'COMPLETE','develop',True)]:
            current = snapshot()
            current['integrations'] = [{'repository':'Demo','branch':branch,'head_sha':sha,'ci':ci,
                'merged':[{'number':1,'merged_at':'2026-11-08T00:00:00Z',
                           'merge_commit_sha':'m'*40,'url':current['records'][0]['url']}]}]
            record = project(current)['records'][0]
            self.assertEqual(record['github_state'], 'closed')
            self.assertTrue(record['merged'])
            self.assertEqual(any(e['type']=='post_merge' for e in record['events']), expected)
            self.assertEqual(record['main_sha'], sha if branch=='main' else None)

    def test_pages_and_source_archive_include_evidence(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'dist'
            with patch.object(build,'public_repositories',return_value=['Demo']), patch.object(ci,'audit',return_value=snapshot()), patch.object(ci,'integration_status',return_value={'repository':'Demo','ci':'UNKNOWN'}):
                build.build(out)
            self.assertTrue((out/'evidence-data.json').is_file())
            for gone in ('evidence.css','evidence.js','evidence-model.js','workspace.js','operations.js','hub.js','component-ops/app.js'):
                self.assertFalse((out/gone).exists(), gone)                                         # 🗑️ the dashboard replaced these pages
            with zipfile.ZipFile(out/'pages-source.zip') as archive:
                self.assertIn('scripts/build_audit_pages.py', archive.namelist())
                self.assertNotIn('site/ui/evidence.html', archive.namelist())
                self.assertNotIn('site/ui/evidence-data.json', archive.namelist())


class DevelopmentTasksPublicationTests(unittest.TestCase):
    def test_public_snapshot_included_in_workspace_and_schema_valid(self):
        from scripts.unified_operations import load_development_tasks
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'site/ui/development-tasks.toon'
        value = load_development_tasks(path)
        self.assertEqual(value['schema'], 'development-tasks/1')
        self.assertEqual((value['capacity']['active'], value['capacity']['limit']), (12, 15))
        self.assertEqual({r['repository'] for r in value['pr_tracking']}, {'Aoi', 'Ironmate'})

    def test_public_snapshot_fails_closed_on_invalid_status_and_url(self):
        from scripts.unified_operations import load_development_tasks
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'site/ui/development-tasks.toon'
        data = load_development_tasks(path)
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / 'tasks.toon'
            for corrupt in ('state', 'url'):
                sample = copy.deepcopy(data)
                if corrupt == 'state':
                    sample['tasks'][0]['state'] = '未確認'
                else:
                    sample['pr_tracking'][0]['url'] = 'https://example.com/private'
                output.write_text(ci.load_vendor_module('json_structure').dump_toon(sample), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_development_tasks(output)

    def test_development_task_tab_and_safe_escaping(self):
        from scripts.unified_operations import load_development_tasks, _tasks_view
        tasks = load_development_tasks(Path(__file__).resolve().parents[1] / 'site/ui/development-tasks.toon')
        tasks['tasks'][0]['title'] = tasks['tasks'][0]['summary'] = '</p><script>alert(1)</script>'
        html = _tasks_view(ci._load_pysaiyanweboo(), {'development_tasks': tasks, 'records': []})
        self.assertNotIn('<script>alert', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertIn('ChatGPTの自動化API・GitHubの現在状態と同期しない', html)


class BuildTimingsTests(unittest.TestCase):
    def _timings(self, ticks):
        values = iter(ticks)
        emitted = []
        return build._Timings(clock=lambda: next(values), emit=emitted.append), emitted

    def test_fleet_git_buckets_and_nested_scope_include_failures(self):
        import subprocess
        import vendor_fleet_plan as fleet
        now = [0.0]
        timings = build._Timings(clock=lambda: now[0], emit=lambda _line: None)
        def git(command, **kwargs):
            now[0] += 2
            if 'ls-tree' in command:
                raise subprocess.TimeoutExpired(command, kwargs['timeout'])
            return subprocess.CompletedProcess(command, int('fetch' in command), b'', b'')

        with tempfile.TemporaryDirectory() as folder, patch.object(fleet.subprocess, 'run', side_effect=git) as mock:
            context = fleet.Fleet(folder, folder, fetch=True, git_observer=timings.git_operation)
            with timings.phase('fleet'):
                with timings.phase('fleet_report'):
                    self.assertIsNotNone(context.location('Demo'))
                    context.run(folder, '-c', 'fetch.negotiationAlgorithm=noop', 'fetch')
                    with self.assertRaises(subprocess.TimeoutExpired):
                        context.run(folder, 'ls-tree')
                    now[0] += 3
                with timings.phase('fleet_projection'):
                    now[0] += 4
            self.assertEqual(mock.call_count, 3)
        report, projection, overall = timings.summary()['phases']
        self.assertEqual(report['seconds'], 9)
        self.assertEqual(report['outside_git_seconds'], 3)
        self.assertEqual(report['git'], {
            'clone': {'calls': 1, 'seconds': 2, 'nonzero_or_exception': 0},
            'fetch': {'calls': 1, 'seconds': 2, 'nonzero_or_exception': 1},
            'other_git': {'calls': 1, 'seconds': 2, 'nonzero_or_exception': 1},
        })
        self.assertEqual((projection['seconds'], overall['seconds']), (4, 13))
        self.assertNotIn('git', projection)
        self.assertNotIn('git', overall)

    def test_phase_lines_are_emitted_as_each_phase_finishes_including_failures(self):
        timings, emitted = self._timings([0.0, 1.0, 3.5, 4.0, 9.0, 10.0])
        with timings.phase('audit'):
            timings.note_request(0.25)
            timings.note_request(0.5)
        with self.assertRaises(ValueError):
            with timings.phase('generate'):
                raise ValueError('boom')
        rows = [json.loads(line)['phase'] for line in emitted]
        self.assertEqual(rows, [
            {'name': 'audit', 'requests': 2, 'request_seconds': 0.75, 'seconds': 2.5},
            {'name': 'generate', 'requests': 0, 'request_seconds': 0.0, 'seconds': 5.0, 'failed': True},
        ])
        summary = timings.summary()
        self.assertEqual(summary['schema'], 'build-timings/1')
        self.assertEqual(summary['total_seconds'], 10.0)
        self.assertEqual(summary['phases'], rows)

    def test_slowest_repositories_are_aggregated_per_section(self):
        timings, _emitted = self._timings([0.0, 1.0])
        for index in range(7):
            timings.record_repository('audit_repository', f'Repo{index}', float(index))
        section = timings.summary()['slowest_repositories']['audit_repository']
        self.assertEqual(section['repositories'], 7)
        self.assertEqual(section['total_seconds'], 21.0)
        self.assertEqual([r['repository'] for r in section['slowest']],
                         ['Repo6', 'Repo5', 'Repo4', 'Repo3', 'Repo2'])

    def test_audit_records_repository_sections_when_timings_given(self):
        recorded = []

        class Recorder:
            clock = staticmethod(lambda: 0.0)

            def record_repository(self, section, repository, seconds):
                recorded.append((section, repository))

        with patch.object(ci, 'audit_repository', return_value=([], False)), \
                patch.object(ci, 'conventions_repository', return_value=([], False)), \
                patch.object(ci, '_read_vendor_lock', return_value=('a' * 40, [])), \
                patch.object(ci, '_vendor_pin_rows', return_value=[]):
            ci.audit(['Demo'], strict=True, timings=Recorder())
        self.assertEqual(recorded, [('audit_repository', 'Demo'),
                                    ('conventions_repository', 'Demo'),
                                    ('vendor_pins', 'Demo')])

    def test_audit_overlaps_independent_reads_but_retains_serial_failure_contract(self):
        import contextvars
        import threading

        names = ['Demo', 'Late', 'Broken', 'Last']
        marker = contextvars.ContextVar('caller', default=None)
        together = threading.Barrier(2, timeout=30)
        concurrent = True
        caller = threading.get_ident()
        provider_order = []
        seen = {}

        def records(name, ignored, *, strict):
            self.assertTrue(strict)
            seen[name] = marker.get()
            if concurrent and name in ('Demo', 'Late'):
                together.wait()
            ci.ghi.request('GET', '/repos/' + name)
            if name == 'Broken':
                raise OSError('unavailable')
            row = dict(snapshot()['records'][0], id=name + '#1', repository=name)
            return [row], name == 'Demo'

        def conventions(name):
            ci.ghi.request('GET', '/repos/' + name + '/tree')
            if name == 'Late':
                raise RuntimeError('tree unavailable')
            return [{'repository': name}], name == 'Last'

        def lock(name):
            return name, []

        def pins(name, observed, *, provider_tips):
            self.assertEqual(observed, (name, []))
            # The first successful provider tip must not depend on worker completion order.
            self.assertEqual(threading.get_ident(), caller)
            self.assertEqual(provider_tips.get('tip'), None if name == names[0] else 'first')
            provider_tips.setdefault('tip', 'first')
            provider_order.append(name)
            return [{'repository': name, 'freshness': 'match'}]

        emitted = []
        timings = build._Timings(emit=emitted.append)
        token = marker.set('build')
        try:
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(build, 'public_repositories', return_value=names), \
                    patch.object(ci, 'audit_repository', side_effect=records), \
                    patch.object(ci, 'conventions_repository', side_effect=conventions), \
                    patch.object(ci, '_read_vendor_lock', side_effect=lock), \
                    patch.object(ci, '_vendor_pin_rows', side_effect=pins), \
                    patch.object(ci.ghi, 'request', return_value={}), \
                    patch.object(build, 'ensure_complete', wraps=build.ensure_complete) as boundary:
                root = Path(tmp)
                out = root / 'dist'
                out.mkdir()
                (out / 'old').write_text('retained', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'incomplete audit'):
                    build.build(out, source_root=root, timings=timings)
                parallel = boundary.call_args.args[0]
                self.assertEqual((out / 'old').read_text(encoding='utf-8'), 'retained')
                concurrent = False
                serial = ci.audit(names, strict=True)
            self.assertEqual(seen, dict.fromkeys(names, 'build'))
        finally:
            marker.reset(token)

        self.assertEqual({k: v for k, v in parallel.items() if k != 'generated_at'},
                         {k: v for k, v in serial.items() if k != 'generated_at'})
        self.assertEqual([r['repository'] for r in parallel['records']], ['Demo', 'Last', 'Late'])
        self.assertEqual(parallel['truncated'], ['Demo', 'Last'])
        self.assertEqual([r['repository'] for r in parallel['errors']], ['Late', 'Broken'])
        self.assertEqual(provider_order, names * 2)
        phase = next(json.loads(line)['phase'] for line in emitted if json.loads(line)['phase']['name'] == 'audit')
        self.assertEqual(phase['requests'], 7)
        self.assertTrue(phase['failed'])
        self.assertEqual(sorted(row['repository'] for row in timings.repositories['audit_repository']), sorted(names))
        self.assertEqual(sorted(row['repository'] for row in timings.repositories['conventions_repository']),
                         sorted(set(names) - {'Broken'}))

    def test_integrations_are_observed_side_by_side_in_input_order(self):
        """🔀 The integrations phase overlaps independent repositories; rows, UNKNOWN rows and request counts stay per repository."""
        import contextvars
        import threading
        names = ['Demo', 'Late', 'Broken', 'Last']
        together = threading.Barrier(2, timeout=30)   # passes only when two observations really overlap
        marker = contextvars.ContextVar('caller', default=None)
        seen = {}
        audited = snapshot()
        original = audited['records'][0]
        audited['records'].extend([
            dict(original, id='Demo#2', number=2,
                 url='https://github.com/myon-bioinformatics/Demo/pull/2'),
            dict(original, id='Late#3', number=3, repository='Late', kind='issue',
                 url='https://github.com/myon-bioinformatics/Late/issues/3'),
        ])
        audited['summary'].update(pull_requests=2, issues=1)

        def status(name, count):
            seen[name] = (count, marker.get())
            if name in ('Demo', 'Late'):
                together.wait()
            if name == 'Broken':
                raise RuntimeError('incomplete default branch checks')
            ci.ghi.request('GET', '/repos/' + name)   # counted against the phase from a worker thread
            return {'repository': name, 'open_prs': count, 'ci': 'UNKNOWN'}

        from scripts import unified_operations as operations
        emitted = []
        timings = build._Timings(emit=emitted.append)
        token = marker.set('build')
        try:
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(build, 'public_repositories', return_value=names), \
                    patch.object(ci, 'fleet_conventions', wraps=ci.fleet_conventions) as conventions, \
                    patch.object(ci, 'audit') as audit, \
                    patch.object(ci.ghi, 'request', side_effect=OSError('offline')), \
                    patch.object(ci, 'integration_status', side_effect=status), \
                    patch.object(operations, 'collect_repository_counts', wraps=operations.collect_repository_counts) as counts, \
                    patch.object(operations, 'collect_main_runs', wraps=operations.collect_main_runs) as runs, \
                    patch.object(build, 'pswb_migration', wraps=build.pswb_migration) as migration, \
                    patch.object(build, 'write_github_evidence', wraps=build.write_github_evidence) as evidence:
                def audited_after_conventions(*args, **kwargs):
                    # The fixed TOON definition is read before worker submission,
                    # not by competing first callers of functools.cache.
                    conventions.assert_called_once_with()
                    return audited
                audit.side_effect = audited_after_conventions
                made = build.build(Path(tmp) / 'dist', timings=timings)
            mapper = audit.call_args.kwargs['map_repositories']
            self.assertIs(counts.call_args.kwargs['map_repositories'], mapper)
            self.assertIs(runs.call_args.kwargs['map_repositories'], mapper)
            self.assertIs(evidence.call_args.kwargs['map_repositories'], mapper)
            self.assertIs(migration.call_args.kwargs['map_repositories'], mapper)
        finally:
            marker.reset(token)
        self.assertEqual([row['repository'] for row in made['integrations']], names)
        self.assertEqual(seen, {'Demo': (2, 'build'), 'Late': (0, 'build'), 'Broken': (0, 'build'), 'Last': (0, 'build')})
        self.assertEqual([row.get('error') for row in made['integrations']], ['OSError', 'OSError', 'RuntimeError', 'OSError'])
        phase = next(json.loads(line)['phase'] for line in emitted if json.loads(line)['phase']['name'] == 'integrations')
        self.assertEqual(phase['requests'], 3)
        self.assertEqual([row['repository'] for row in timings.repositories['integrations']], names)

    def test_main_final_json_carries_timings(self):
        out = io.StringIO()
        with patch.object(build, 'build', return_value=snapshot()) as mocked, \
                patch('sys.stdout', out):
            self.assertEqual(build.main(['--out', 'dist', '--no-fleet']), 0)
        self.assertIn('timings', mocked.call_args.kwargs)
        final = json.loads(out.getvalue())
        self.assertEqual(final['timings']['schema'], 'build-timings/1')
        self.assertEqual(final['timings']['phases'], [])

    def test_page_head_tags_and_canonical_urls(self):
        tags = build.page_head_tags(page='index.html', title='A & "B"', description='<desc>')
        for expected in (
            'href="favicon.ico"',
            'href="favicon.png"',
            'rel="apple-touch-icon" href="icon.png"',
            '<meta name="description" content="&lt;desc&gt;">',
            f'<link rel="canonical" href="{build.BASE_URL}/">',
            '<meta property="og:type" content="website">',
            '<meta property="og:title" content="A &amp; &quot;B&quot;">',
            '<meta property="og:description" content="&lt;desc&gt;">',
            f'<meta property="og:url" content="{build.BASE_URL}/">',
            f'<meta property="og:image" content="{build.BASE_URL}/icon.png">',
        ):
            self.assertIn(expected, tags)

        nested = build.page_head_tags(base='../../', page='tools/format-lab/index.html', title='Lab')
        self.assertIn('rel="apple-touch-icon" href="../../icon.png"', nested)
        self.assertIn(f'<link rel="canonical" href="{build.BASE_URL}/tools/format-lab/">', nested)

        single = build.page_head_tags(page='nano-environment-benchmarks.html', title='Bench')
        self.assertIn(f'<link rel="canonical" href="{build.BASE_URL}/nano-environment-benchmarks.html">', single)

    def test_publish_markdown_and_workspace_emit_head_metadata(self):
        from scripts.unified_operations import write_workspace
        ui = ci._load_pysaiyanweboo()
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / 'dist'
            stage.mkdir()
            src = Path(tmp) / 'sample.md'
            src.write_text('# Hello\n\nBody.\n', encoding='utf-8')
            build.publish_markdown(stage, src, ui, 'nested/index.html', title='Nested Page')
            md_html = (stage / 'nested/index.html').read_text(encoding='utf-8')
            self.assertIn('rel="apple-touch-icon" href="../icon.png"', md_html)
            self.assertIn(f'<link rel="canonical" href="{build.BASE_URL}/nested/">', md_html)
            self.assertIn('property="og:image"', md_html)

            head = build.page_head_tags(page='index.html', title='🛰️ 継続監査', description='継続監査ダッシュボード')
            write_workspace(snapshot(), {'repositories': []}, {'entries': []}, stage, build.ROOT, ui=ui, head=head)
            index_html = (stage / 'index.html').read_text(encoding='utf-8')
            self.assertIn('rel="apple-touch-icon" href="icon.png"', index_html)
            self.assertIn(f'<link rel="canonical" href="{build.BASE_URL}/">', index_html)
            self.assertIn(f'<meta property="og:image" content="{build.BASE_URL}/icon.png">', index_html)
            build.publish_brand_assets(stage, build.ROOT)
            self.assertTrue((stage / 'icon.png').is_file())

