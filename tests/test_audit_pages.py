"""Publication contracts: incomplete data never replaces the deployed artifact."""
import copy
import io
import json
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


class GuideBacklinkAbsenceTests(unittest.TestCase):
    def test_observatory_page_does_not_include_guide_backlinks(self):
        page = build.observatory_page()
        self.assertNotIn('data-ui-back', page)                 # the guide nav (pysaiyanweboo back_nav_html)
        self.assertNotIn('aria-label="関連リンク"', page)
        self.assertNotIn('href="https://myon-bioinformatics.github.io/"', page)
        self.assertNotIn('ポートフォリオ', page)


class IntegrationSummaryTests(unittest.TestCase):
    def test_integration_card_is_written_by_python_and_escaped(self):
        self.assertEqual(build.integration_summary([]), '')
        self.assertIn('<section id="integration-summary" aria-label="統合後の確認"></section>', build.observatory_page())
        rows = [{
            'repository': 'A<b>', 'open_prs': 0, 'branch': None, 'head_sha': 'abc', 'checked_at': None, 'ci': 'NO CHECKS', 'next': None,
            'checks': [{'name': 'ci', 'conclusion': None, 'status': 'queued'}], 'explanations': ['x&y'],
            'references': [{'kind': 'vendor', 'consumer': 'B', 'state': '一致', 'sha': 's', 'revision': 'r'}],
            'evidence': [{'current': True, 'sha': 's', 'command': 'pytest', 'result': 'ok', 'source': 'log', 'facts': ['f1']}],
            'merged': [{'url': 'https://example.test/"1', 'number': 1, 'title': 't', 'merged_at': 'm', 'merge_commit_sha': 'c'}]},
            {'repository': 'C', 'open_prs': 2, 'ci': 'ODD'}]
        card = build.integration_summary(rows)
        for part in ('A&lt;b&gt;<small>0件</small>', '<td>未取得<small>abc</small><small>未取得</small></td>', '<td>チェックなし<small>ci: queued</small></td>',
                     '<td><small>x&amp;y</small><details>', '<p>vendor: B · 一致<small>s / 観測元 r</small></p>',
                     '<p>現在SHAの記録 · s<small>pytest: ok</small><small>log</small><small>f1</small></p>', '直近のマージ 1件',
                     'href="https://example.test/&quot;1"', '<td>ODD</td>', '直近のマージ 0件', '<div class="table-wrap" data-ui-scroll="table"><table>'):
            self.assertIn(part, card)
        self.assertIn(f'aria-label="統合後の確認">{card}</section>', build.observatory_page({'integrations': rows}))


class PublicationTests(unittest.TestCase):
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

    def test_integration_summary_preserves_accessible_scroll_dashboard(self):
        from html.parser import HTMLParser
        class Elements(HTMLParser):
            def __init__(self):
                super().__init__()
                self.rows = []
            def handle_starttag(self, tag, attrs):
                self.rows.append((tag, dict(attrs)))
        html = build.observatory_page()
        self.assertIn('rel="icon" href="favicon.ico"', html)
        self.assertNotIn('href="/favicon', html)
        self.assertIn('<option>調査中</option><option>着手中</option><option>完了</option><option>保留</option><option>ブロッカー</option>', html)
        self.assertIn('<p class="ui-eyebrow">監査</p>', html)
        self.assertIn('PR・Issue・CI・依存関係を確認します。', html)
        self.assertNotIn('ENGINEERING HEALTH', html)
        self.assertNotIn('気づく。揃える。次の週へつなぐ。', html)
        self.assertEqual(html.count('href="component-ops/"'), 1)
        self.assertEqual(html.count('href="evidence.html"'), 1)
        self.assertLess(html.index('href="evidence.html"'), html.index('href="component-ops/"'))
        self.assertFalse((Path(__file__).resolve().parents[1] / "site/ui/index.html").exists())   # assembled, not hand-written
        self.assertEqual(html.count('data-view="history"'), 3)                                    # side, top, footer: one VIEWS list
        self.assertEqual(html.count('data-view="overview"'), 3)                                   # side, top, footer: one VIEWS list
        self.assertIn('<body data-ui-theme="green">', html)
        self.assertEqual(html, build.observatory_page(None, theme=build.THEME))
        parser = Elements()
        parser.feed(html)
        ids = [attrs.get("id") for _, attrs in parser.rows if "id" in attrs]
        self.assertEqual(ids.count("integration-summary"), 1)
        self.assertLess(ids.index("integration-summary"), ids.index("content"))
        content = next(attrs for _, attrs in parser.rows if attrs.get("id") == "content")
        self.assertEqual(content["tabindex"], "-1")
        labels = {attrs.get("data-scroll-label") for _, attrs in parser.rows}
        self.assertTrue({"上部ナビゲーション", "監査の操作", "フッターナビゲーション"} <= labels)
        self.assertIn('class="skip-link" href="#content"', html)
        self.assertIn('href="pswb-shell.css"', html)
        self.assertIn('<script type="module" src="pswb-scroll.js">', html)               # PySaiyanWeBoo's module, no adapter
        self.assertNotIn('scroll-controls.js', html)
        scrolls = [attrs.get("data-ui-scroll") for _, attrs in parser.rows if "data-scroll-label" in attrs]
        self.assertEqual(scrolls, ["row"] * len(scrolls))                                # every labelled row is a PSWB scroll row

    def test_success_builds_relocatable_ui_report_data_and_history(self):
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
            for path in ('index.html','app.js','style.css','audit-model.js','compaction.html','pswb-shell.css','pswb-scroll.js','pswb-records.js','data.json','report.html','history.json','pages-source.zip','.nojekyll'):
                self.assertTrue((out/path).is_file(),path)
            html=(out/'index.html').read_text()
            self.assertIn('<title>継続監査</title>', html)
            self.assertIn('<section id="overview" data-ui-view', html)
            self.assertIn('href="nano-environment-benchmarks.html"', html)
            ledger = (out / 'nano-environment-benchmarks.html').read_text()
            source = build.ROOT / 'site/nano-environment-benchmarks.md'
            self.assertEqual((out / source.name).read_bytes(), source.read_bytes())
            self.assertEqual(ledger.count('<table>'), ledger.count('data-ui-scroll="table"'))
            self.assertGreaterEqual(ledger.count('<table>'), 2)
            self.assertIn('href="index.html"', ledger)
            self.assertIn('href="nano-environment-benchmarks.md" download', ledger)
            self.assertIn('<th>セットアップ時間（削減率）</th>', ledger)
            self.assertIn('<td>18 → 2 件（88.9%）</td>', ledger)
            self.assertIn('<td>未計測</td>', ledger)
            self.assertIn('25.8%・悪化', ledger)
            self.assertIn('href="https://github.com/myon-bioinformatics/Aoi/actions/runs/45094876674/artifacts/14782783203"', ledger)
            self.assertIn('<script type="module" src="pswb-records.js"></script>', html)               # 🛰️ PSWB views and records, no app script
            self.assertNotIn('UnifiedModel', html)
            self.assertIn('Pagesサイト間のリンク検証', html)
            links = json.loads((out/'unified-data.json').read_text())['pages_links']
            self.assertEqual(links['schema'], 'pages-links-audit/1')
            self.assertEqual(links['summary']['unavailable_sites'], 1)
            self.assertEqual(links['summary']['missing_file'], 0)
            self.assertNotIn(str(manifest), html)
            self.assertIn('pswb-scroll.js', html)
            self.assertIn('../index.html#ops', (out/'component-ops/index.html').read_text())
            for legacy, target in [('workspace.html','queue'), ('evidence.html','queue'), ('dependencies.html','audit'), ('records.html','records')]:
                self.assertIn('url=index.html#'+target, (out/legacy).read_text())
            self.assertNotIn('src="/',html)
            ui = ci._load_pysaiyanweboo()
            self.assertEqual((out/'pswb-shell.css').read_text(), ''.join(ui.css_source(name) for name in ('tokens.css', 'shell.css', 'records.css', 'scroll.css')))
            for name in ('scroll.js', 'records.js'):
                self.assertEqual((out/('pswb-' + name)).read_text(), ui.js_source(name))
            self.assertEqual(json.loads((out/'unified-data.json').read_text())['schema'], 'integrated-operations/1')
            self.assertNotIn('Repository Observatory', html)
            self.assertNotIn('renderIntegrations', (out/'app.js').read_text())                               # Python writes that card now
            self.assertIn(f'body[data-ui-theme="{build.THEME}"]', (out/'pswb-shell.css').read_text())      # the page's palette is PSWB's
            style = (out/'style.css').read_text()
            self.assertIn('--green:var(--ui-accent)', style)
            self.assertNotIn(':root{--ink', style)
            import re
            self.assertEqual(sorted(set(re.findall(r'#[0-9a-fA-F]{3,8}\b', style))), ['#987522', '#faf0da'])       # only the warning pair is chosen here
            self.assertNotIn('white;', style.replace('white-space', ''))
            import zipfile
            with zipfile.ZipFile(out/'pages-source.zip') as archive:
                self.assertEqual(archive.read('site/ui/compaction.page.json'), (build.ROOT/'site/ui/compaction.page.json').read_bytes())
                self.assertEqual(archive.read('site/ui/pswb-shell.css'), (out/'pswb-shell.css').read_bytes())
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
            self.assertIn('href="favicon.ico"', (out/'dependencies.html').read_text())
            self.assertIn('href="../favicon.ico"', (out/'component-ops/index.html').read_text())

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
        with patch.object(ci.ghi,'pull_requests',return_value={'pull_requests':[pull],'truncated':False}),patch.object(ci.ghi,'issues',return_value={'issues':[],'truncated':issues_truncated}),patch.object(ci,'get',side_effect=[detail,final]),patch.object(ci.ghi,'checks_for_sha',return_value={'complete':checks_complete,'checks':[]}) as checks,patch.object(ci.ghi,'pages',side_effect=lambda path: (files or []) if path.endswith('/files') else (statuses or [])),patch.object(ci.ghi,'review_threads',return_value={'complete':reviews_complete,'threads':[{'is_resolved':False}]}):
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


import unittest
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("audit_integration_plan", Path(__file__).resolve().parents[1] / "site/ui/integration_plan.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
calculate = module.calculate


def pr(n,base='main',head=None,**extra):
    return dict(id=f'A#{n}',kind='pr',repository='A',base_ref=base,head_ref=head or f'b{n}',**extra)


class PlanTests(unittest.TestCase):
    def test_stack(self):
        p=calculate({'records':[pr(2,base='b1'),pr(1)]})
        self.assertEqual(p['order'],['A#1','A#2'])

    def test_cycle_and_independent_work(self):
        p=calculate({'records':[pr(1,depends_on=['A#2']),pr(2,depends_on=['A#1']),pr(3)]})
        self.assertTrue(p['cycle']);self.assertEqual(p['order'],['A#3'])
        self.assertEqual(p['blocked'],['A#1','A#2'])

    def test_missing_dependency_propagates(self):
        p=calculate({'records':[pr(1,depends_on=['missing#2']),pr(2,base='b1')]})
        self.assertEqual(p['unsafe_missing'],['A#1','A#2'])

    def test_merged_dependency_and_draft_alias(self):
        p=calculate({'records':[pr(1,merged=True),pr(2)],'drafts':{'A#2':{'dependencies':['A#1']}}})
        self.assertEqual(p['order'],['A#2']);self.assertEqual(p['waiting'],{})

    def test_same_branch_in_other_repository_is_not_dependency(self):
        r=pr(2,base='b1');r['repository']='B';r['id']='B#2'
        self.assertEqual(calculate({'records':[pr(1),r]})['waiting'],{})

class ClosedPlanTests(unittest.TestCase):
    def test_closed_unmerged_is_not_scheduled(self):
        p=calculate({'records':[pr(1,github_state='closed'),pr(2,depends_on=['A#1']),pr(3)]})
        self.assertNotIn('A#1',p['order'])
        self.assertEqual(p['unsafe_missing'],['A#2'])
        self.assertEqual(p['actionable_order'],['A#3'])

    def test_old_merged_branch_is_not_inferred_as_dependency(self):
        p=calculate({'records':[pr(1,merged=True),pr(2,base='b1')]})
        self.assertEqual(p['waiting'],{})
        self.assertEqual(p['order'],['A#2'])

class TaskPlanTests(unittest.TestCase):
    def test_explicit_tasks_do_not_infer_dependencies_from_missing_branch_names(self):
        result=calculate({'records':[pr(1)],'dependency_tasks':[
            {'id':'pin-update','kind':'pin-update','depends_on':['A#1']},
            {'id':'independent-task','kind':'task','depends_on':[]}]})
        self.assertFalse(result['cycle'])
        self.assertEqual(result['edges']['independent-task'],[])
        self.assertLess(result['order'].index('A#1'),result['order'].index('pin-update'))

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
            if '/contents/vendor-consumers.json' in path:
                if registry_error:
                    raise RuntimeError('unavailable')
                return encoded({'consumers': []})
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
        html = build.pswb_migration_html(value)
        self.assertIn('data-ui-scroll="table"', html)
        self.assertIn('pswb-migration-observation', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('><script></a>', html)
        self.assertIn('今回の独立再現なし', html)
        self.assertTrue(all('?ref=' + 'a' * 40 in p for p in calls if '/contents/' in p))
        self.assertIn(html, build.observatory_page({'pswb_migration': value}))

    def test_partial_runs_moving_main_and_registry_failure_are_not_complete(self):
        for options in ({'move': True}, {'partial': True}, {'registry_error': True}):
            with self.subTest(options=options):
                s, fetch, _ = self.fixture(**options)
                value = build.pswb_migration(s, fetch)
                self.assertEqual({r['state'] for r in value['rows']}, {'調査中'})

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
            self.assertIn('url=index.html#queue', (out/'evidence.html').read_text())
            with zipfile.ZipFile(out/'pages-source.zip') as archive:
                self.assertIn('scripts/build_audit_pages.py', archive.namelist())
                self.assertNotIn('site/ui/evidence.html', archive.namelist())
                self.assertNotIn('site/ui/evidence-data.json', archive.namelist())
            alias = (out/'dependencies.html').read_text()
            self.assertIn('url=index.html#audit', alias)
            self.assertNotIn('<table', alias)
            self.assertIn("DOMContentLoaded',routeAuditView", (out/'app.js').read_text())


class DevelopmentTasksPublicationTests(unittest.TestCase):
    def test_public_snapshot_included_in_workspace_and_schema_valid(self):
        from scripts.unified_operations import load_development_tasks
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'site/ui/development-tasks.json'
        value = load_development_tasks(path)
        self.assertEqual(value['schema'], 'development-tasks/1')
        self.assertEqual((value['capacity']['active'], value['capacity']['limit']), (12, 15))
        self.assertEqual({r['repository'] for r in value['pr_tracking']}, {'Aoi', 'Ironmate'})

    def test_public_snapshot_fails_closed_on_invalid_status_and_url(self):
        from scripts.unified_operations import load_development_tasks
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'site/ui/development-tasks.json'
        data = load_development_tasks(path)
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / 'tasks.json'
            for corrupt in ('state', 'url'):
                sample = copy.deepcopy(data)
                if corrupt == 'state':
                    sample['tasks'][0]['state'] = '未確認'
                else:
                    sample['pr_tracking'][0]['url'] = 'https://example.com/private'
                output.write_text(json.dumps(sample, ensure_ascii=False), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_development_tasks(output)

    def test_development_task_tab_and_safe_escaping(self):
        from scripts.unified_operations import load_development_tasks, _tasks_view
        tasks = load_development_tasks(Path(__file__).resolve().parents[1] / 'site/ui/development-tasks.json')
        tasks['tasks'][0]['title'] = tasks['tasks'][0]['summary'] = '</p><script>alert(1)</script>'
        html = _tasks_view(ci._load_pysaiyanweboo(), {'development_tasks': tasks, 'records': []})
        self.assertNotIn('<script>alert', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertIn('ChatGPTの自動化API・GitHubの現在状態と同期しない', html)
