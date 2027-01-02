import json
from pathlib import Path
import tempfile
import unittest
import pysaiyanweboo as pswb
from scripts.unified_operations import view_data, write_workspace, collect_main_runs, snapshot_comparison, collect_repository_counts

from scripts.unified_operations import refresh_evidence, collect_subtree_publication, _read_toon


class CurrentRestObservationTests(unittest.TestCase):
    def test_current_run_attempt_jobs_and_reviews_join_without_old_success_fallback(self):
        def fetch(path):
            if path.endswith('/pulls/1'):
                return {'head': {'sha': 'head'}, 'state': 'open'}
            if '/reviews?' in path:
                return [{'id': 2, 'user': {'login': 'reviewer'}, 'submitted_at': 'today',
                         'commit_id': 'head', 'state': 'CHANGES_REQUESTED', 'html_url': 'https://github.com/o/r/pull/1'}]
            if '/comments?' in path:
                return []
            if '/actions/runs?' in path:
                run = dict(id=3, name='CI', head_sha='head', workflow_id=7, event='push', status='completed',
                           conclusion='success', updated_at='today', html_url='https://github.com/o/r/actions/runs/3')
                return {'total_count': 2, 'workflow_runs': [dict(run, run_attempt=1, conclusion='failure'), dict(run, run_attempt=2)]}
            self.assertIn('/runs/3/attempts/2/jobs?', path)
            return {'total_count': 1, 'jobs': [dict(id=4, name='test', status='completed', conclusion='success',
                                                  html_url='https://github.com/o/r/actions/runs/3/job/4')]}
        record = {'id': 'r#1', 'repository': 'r', 'number': 1, 'kind': 'pr', 'head_sha': 'head',
                  'github_state': 'open', 'events': [{'type': 'ci', 'head_sha': 'old', 'conclusion': 'success'}]}
        snap = {'owner': 'o', 'records': [{'id': 'r#1'}]}
        result = refresh_evidence({'records': [record]}, snap, fetch)['records'][0]
        events = result['events']
        self.assertTrue(events[0]['historical'])
        self.assertEqual([(e['run_id'], e['attempt']) for e in events if e['type'] == 'ci' and not e.get('historical')], [(3, 2)])
        self.assertEqual([(e['run_id'], e['attempt'], e['job_id'], e['head_sha']) for e in events if e['type'] == 'job'], [(3, 2, 4, 'head')])
        self.assertEqual(result['review_coverage']['head_sha'], 'head')
        def moved(path):
            if path.endswith('/pulls/1'):
                return {'head': {'sha': 'changed'}, 'state': 'open'}
            return fetch(path)
        result = refresh_evidence({'records': [record]}, snap, moved)['records'][0]
        self.assertEqual(result['collection_error'], 'ValueError')
        self.assertNotIn('current_collection', result)
        self.assertNotIn('review_coverage', result)

    def test_refresh_evidence_overlaps_independent_records_and_preserves_guards(self):
        from concurrent.futures import ThreadPoolExecutor
        from copy import deepcopy
        from threading import Barrier

        def record(repo, number, kind='pr'):
            return dict(id=f'{repo}#{number}', repository=repo, number=number, kind=kind, head_sha='head',
                        github_state='open', events=[{'type': 'ci', 'head_sha': 'old', 'conclusion': 'success'}])

        initial = {'records': [record('first', 1), record('moved', 2), record('broken', 3),
                               record('issue', 4, 'issue'), record('historical', 5)]}
        snap = {'owner': 'demo', 'records': [{'id': r['id']} for r in initial['records'][:-1]],
                'pswb_migration': {'rows': [
                    dict(repository='closed', number=6, url='closed', head_sha='head', main_sha='main',
                         merged=True, open=False, checked_at='now'),
                    dict(repository='incomplete', number=7, complete=False)]}}
        names = ['first', 'moved', 'broken', 'issue', 'historical', 'closed', 'incomplete']
        calls = {n: [] for n in names}
        together = Barrier(2, timeout=20)
        parallel = False
        run = dict(id=3, name='CI', head_sha='head', workflow_id=7, event='push',
                   status='completed', conclusion='success', updated_at='today', html_url='run')

        def fetch(path):
            name = path.split('/')[3]
            calls[name].append(path)
            if '/issues/' in path and '/comments?' in path:
                if parallel and name in ('first', 'moved'):
                    together.wait()
                if name == 'broken':
                    raise OSError('partial')
                return [{'id': 1, 'user': {'login': 'author'}, 'updated_at': 'today', 'html_url': 'comment'}]
            if '/reviews?' in path:
                return [{'id': 2, 'user': {'login': 'reviewer'}, 'submitted_at': 'today',
                         'commit_id': 'head', 'state': 'CHANGES_REQUESTED', 'html_url': 'review'}]
            if '/comments?' in path:
                return []
            if '/actions/runs?' in path:
                return {'total_count': 2, 'workflow_runs': [dict(run, run_attempt=1, conclusion='failure'),
                                                          dict(run, run_attempt=2)]}
            if '/jobs?' in path:
                self.assertIn('/runs/3/attempts/2/jobs?', path)
                return {'total_count': 1, 'jobs': [dict(id=4, name='test', status='completed',
                                                      conclusion='success', html_url='job')]}
            self.assertIn('/pulls/', path)
            return {'head': {'sha': 'changed' if name == 'moved' else 'head'},
                    'state': 'closed' if name == 'closed' else 'open'}

        serial = refresh_evidence(deepcopy(initial), snap, fetch)
        before_calls = {name: list(paths) for name, paths in calls.items()}
        calls = {name: [] for name in names}
        parallel = True
        with ThreadPoolExecutor(max_workers=4) as pool:
            observed = refresh_evidence(deepcopy(initial), snap, fetch, map_repositories=pool.map)

        def plain(result):
            rows = deepcopy(result['records'])
            for row in rows:
                for scope in ('current_collection', 'comment_coverage', 'review_coverage'):
                    if scope in row:
                        row[scope].pop('checked_at')
            return rows

        self.assertEqual(plain(observed), plain(serial))
        self.assertEqual(calls, before_calls)
        first, moved, broken, issue, old, closed = observed['records']
        self.assertEqual([row['id'] for row in observed['records']],
                         ['first#1', 'moved#2', 'broken#3', 'issue#4', 'historical#5', 'closed#6'])
        self.assertEqual(first['review_coverage']['head_sha'], 'head')
        self.assertEqual([(e['run_id'], e['attempt'], e['job_id']) for e in first['events'] if e['type'] == 'job'],
                         [(3, 2, 4)])
        self.assertEqual(moved['collection_error'], 'ValueError')
        self.assertNotIn('current_collection', moved)
        self.assertEqual(broken['collection_error'], 'OSError')
        self.assertNotIn('comment_coverage', broken)
        self.assertEqual(issue['comment_coverage']['count'], 1)
        self.assertEqual(old, initial['records'][-1])
        self.assertEqual(closed['github_state'], 'closed')
        self.assertEqual(closed['current_collection']['head_sha'], 'head')
        self.assertEqual(calls['historical'], [])
        self.assertEqual(calls['incomplete'], [])

class UnifiedOperationsTests(unittest.TestCase):
    def test_open_pr_inventory_survives_empty_active_view(self):
        for numbers in ([], [17, 53, 211]):
            with self.subTest(numbers=numbers):
                snap = {'owner': 'demo', 'repositories': ['r'], 'records': [],
                        'generated_at': '2026-11-15T00:00:00Z',
                        'integrations': [{'repository': 'r', 'head_sha': 'main'}]}
                calls = []
                def fetch(path):
                    calls.append(path)
                    if '/pulls?' in path:
                        return [{'number': n} for n in reversed(numbers)]
                    return [] if '/issues?' in path else {'open_issues_count': 999}
                counts = collect_repository_counts(snap, fetch)
                result = view_data(snap, {'records': [], 'repository_counts': counts}, {}, [])
                export = result['aoi_integration']
                self.assertEqual(export['records'], [])
                self.assertEqual(export['open_pr_inventory'], [dict(repository='demo/r',
                    checked_at=counts[0]['checked'], complete=True, open_pr_numbers=numbers)])
                self.assertEqual(len(calls), 3)  # Export reuses inventory, never fetches again.

    def test_open_pulls_remain_independent_of_failed_issue_or_metadata_lookup(self):
        snap = {'repositories': ['r'], 'integrations': [{'repository': 'r', 'head_sha': 'main'}]}
        for failure in ('issues', 'metadata'):
            with self.subTest(failure=failure):
                def fetch(path):
                    if '/pulls?' in path:
                        return [{'number': 43}]
                    if (failure == 'issues') == ('/issues?' in path):
                        raise OSError('unavailable')
                    return [] if '/issues?' in path else {'open_issues_count': 1}
                row, = collect_repository_counts(snap, fetch)
                self.assertFalse(row['complete'])  # Existing aggregate count contract stays strict.
                self.assertIsNone(row['pull_requests'])
                self.assertTrue(row['pulls_complete'])
                self.assertEqual(row['open_pr_numbers'], [43])

    def test_partial_or_invalid_pull_inventory_is_unknown_not_zero(self):
        snap = {'repositories': ['r'], 'integrations': [{'repository': 'r', 'head_sha': 'main'}]}
        for mode in ('partial', 'duplicate', 'zero', 'bool', 'missing'):
            with self.subTest(mode=mode):
                def fetch(path):
                    if '/pulls?' in path:
                        if mode == 'partial':
                            if path.endswith('page=1'):
                                return [{'number': n} for n in range(1, 101)]
                            raise OSError('page 2 unavailable')
                        return {'duplicate': [{'number': 1}, {'number': 1}],
                                'zero': [{'number': 0}], 'bool': [{'number': True}],
                                'missing': [{}]}[mode]
                    return [] if '/issues?' in path else {'open_issues_count': 0}
                row, = collect_repository_counts(snap, fetch)
                self.assertFalse(row['complete'])
                self.assertFalse(row['pulls_complete'])
                self.assertIsNone(row['open_pr_numbers'])

    def test_rest_counts_paginate_issues_and_pulls_separately(self):
        snap = {'owner': 'demo', 'repositories': ['r'],
                'integrations': [{'repository': 'r', 'head_sha': 'main'}]}
        def fetch(path):
            if path == '/repos/demo/r':
                return {'open_issues_count': 102}
            if '/issues?' in path:
                return ([{'number': n} for n in range(100)] if path.endswith('page=1')
                        else [{'number': 100, 'pull_request': {}}, {'number': 101, 'pull_request': {}}])
            return [{'number': 100}, {'number': 101}]
        row, = collect_repository_counts(snap, fetch)
        self.assertEqual((row['open_issues_count'], row['get_issues'], row['issues'], row['pull_requests']),
                         (102, 102, 100, 2))
        self.assertTrue(row['complete'])
        self.assertEqual(len(row['sources']), 4)

    def test_partial_rest_inventory_does_not_promote_counts(self):
        snap = {'repositories': ['r'], 'integrations': [{'repository': 'r', 'head_sha': 'main'}]}
        def fetch(path):
            if '/pulls?' in path:
                raise OSError('unavailable')
            return [] if '/issues?' in path else {'open_issues_count': 3}
        row, = collect_repository_counts(snap, fetch)
        self.assertFalse(row['complete'])
        self.assertIsNone(row['issues'])
        self.assertIsNone(row['pull_requests'])

    def test_closed_migration_joins_same_identity_without_mutating_captured_evidence(self):
        snap, ev = self.values()
        ev['records'][1]['events'] = [{'type': 'ci', 'head_sha': 'old', 'conclusion': 'success'}]
        snap['pswb_migration'] = {'checked_at': 'now', 'rows': [
            {'repository': 'demo', 'number': 2, 'url': 'https://github.com/demo/demo/pull/2',
             'checked_at': 'now', 'open': False, 'merged': True, 'head_sha': 'new',
             'main_sha': 'main', 'state': 'ブロッカー', 'runs': {'head': {'runs': [
                 {'id': 7, 'name': 'CI', 'head_sha': 'new', 'run_attempt': 2,
                  'workflow_id': 4, 'event': 'pull_request', 'status': 'completed',
                  'conclusion': 'failure', 'html_url': 'https://github.com/demo/demo/actions/runs/7'}]}}}]}
        d = view_data(snap, ev, {'weeks': []}, [])
        matches = [r for r in d['records'] if r['id'] == 'demo#2']
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]['github_state'], 'closed')
        self.assertEqual(matches[0]['events'][-1]['attempt'], 2)
        self.assertTrue(matches[0]['events'][0]['historical'])
        self.assertNotIn('historical', ev['records'][1]['events'][0])
        self.assertEqual(d['plan']['order'], [])

    def test_failed_migration_refresh_preserves_metadata_and_marks_incomplete(self):
        snap, ev = self.values()
        snap['pswb_migration'] = {'rows': [{'repository': 'demo', 'number': 2,
            'url': 'https://github.com/demo/demo/pull/2', 'complete': False,
            'head_sha': 'partial', 'state': '調査中'}]}
        d = view_data(snap, ev, {'weeks': []}, [])
        self.assertNotEqual(d['records'][1].get('head_sha'), 'partial')
        self.assertFalse(d['records'][1]['migration']['complete'])

    def test_consecutive_snapshots_separate_absence_counts_and_metadata_noise(self):
        def record(n, **values):
            return dict(id=f'r#{n}', repository='r', number=n, kind='pr',
                        title='PR', head_sha='h', ci='COMPLETE', **values)
        previous = {'generated_at': '2026-11-12T00:00:00Z', 'repositories': ['r', 'unmonitored'],
                    'records': [record(1), record(2), dict(id='hidden#1', repository='unmonitored')],
                    'integrations': [{'repository': 'r', 'branch': 'main', 'head_sha': 'm'}],
                    'repository_counts': [{'repository': 'r', 'issues': 3, 'pull_requests': 2,
                                           'open_issues_count': 5, 'get_issues': 5}]}
        current = {'generated_at': '2026-11-13T00:00:00Z', 'repositories': ['r'],
                   'records': [record(1, metadata_checked='new'), record(3)],
                   'integrations': previous['integrations'],
                   'repository_counts': [{'repository': 'r', 'issues': 2, 'pull_requests': 2,
                                          'open_issues_count': 4, 'get_issues': 4}]}
        result = snapshot_comparison(current, previous)
        self.assertEqual([r['id'] for r in result['added']], ['r#3'])
        self.assertEqual([r['id'] for r in result['absent']], ['r#2'])
        self.assertNotIn('merged', result['absent'][0])
        self.assertEqual(result['changed'], [])
        self.assertEqual(result['counts'][0]['changes']['issues'], {'before': 3, 'after': 2})
        self.assertEqual(result['open_prs'], {'before': 2, 'after': 2})
        current['records'][0]['head_sha'] = 'new-head'
        current['records'][0]['ci'] = 'FAILURE'
        changes = snapshot_comparison(current, previous)['changed'][0]['changes']
        self.assertEqual(set(changes), {'head_sha', 'ci'})

    def test_first_publication_has_no_inferred_additions(self):
        result = snapshot_comparison({'generated_at': 'now', 'records': [{'id': 'r#1'}]}, None)
        self.assertFalse(result['available'])
        self.assertEqual(result['added'], [])

    def test_repository_counts_overlap_without_changing_inventory_or_request_order(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        names = ['first', 'partial', 'unknown', 'last']
        snap = {'owner': 'demo', 'repositories': names,
                'integrations': [{'repository': n, 'head_sha': 'head'} for n in names if n != 'unknown']}
        together = Barrier(2, timeout=20)
        parallel = False
        calls = {n: [] for n in names}

        def fetch(path):
            name = path.split('/')[3]
            calls[name].append(path)
            if path == f'/repos/demo/{name}':
                if parallel and name in ('first', 'partial'):
                    together.wait()
                return {'open_issues_count': 101}
            if '/issues?' in path:
                return ([{'number': n} for n in range(100)] if path.endswith('page=1')
                        else [{'number': 101, 'pull_request': {}}])
            if name == 'partial':
                raise OSError('partial pull inventory')
            return [{'number': 101}]

        serial = collect_repository_counts(snap, fetch)
        before_calls = {n: paths[:] for n, paths in calls.items()}
        calls = {n: [] for n in names}
        parallel = True
        with ThreadPoolExecutor(max_workers=4) as pool:
            observed = collect_repository_counts(snap, fetch, map_repositories=pool.map)

        plain = lambda rows: [{k: v for k, v in row.items() if k != 'checked'} for row in rows]
        self.assertEqual(plain(observed), plain(serial))
        self.assertEqual(calls, before_calls)
        self.assertEqual([r['repository'] for r in observed], names)
        self.assertEqual([r['complete'] for r in observed], [True, False, False, True])
        self.assertIsNone(observed[1]['open_pr_numbers'])
        self.assertEqual(observed[2]['error'], 'main SHA unavailable')

    def test_main_runs_overlap_and_keep_exact_attempt_and_partial_failure(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        names = ['first', 'moved', 'unknown', 'broken', 'partial']
        snap = {'owner': 'demo', 'integrations': [
            {'repository': n, 'branch': 'main', 'head_sha': 'head' if n != 'unknown' else None}
            for n in names]}
        together = Barrier(2, timeout=20)
        parallel = False
        calls = {n: [] for n in names}
        run = dict(id=7, workflow_id=9, event='push', run_number=3, run_attempt=2, name='CI',
                   status='completed', conclusion='failure', head_sha='head',
                   html_url='https://github.com/demo/r/actions/runs/7', updated_at='today')

        def fetch(path):
            name = path.split('/')[3]
            calls[name].append(path)
            if '/actions/runs?' in path:
                if parallel and name in ('first', 'moved'):
                    together.wait()
                if name == 'broken':
                    raise OSError('unavailable')
                rows = [dict(run, run_attempt=1), run]
                if name == 'partial':
                    bad = dict(run, workflow_id=10)
                    del bad['name']
                    rows.append(bad)
                return {'workflow_runs': rows}
            if '/git/ref/heads/' in path:
                return {'object': {'sha': 'changed' if name == 'moved' else 'head'}}
            self.assertIn('/runs/7/attempts/2/jobs?', path)
            return {'total_count': 2, 'jobs': [dict(id=8, name='test', html_url='job',
                                                   conclusion='failure', steps=[{'name': 'test', 'conclusion': 'failure'}])]}

        serial = collect_main_runs(snap, fetch)
        before_calls = {n: paths[:] for n, paths in calls.items()}
        calls = {n: [] for n in names}
        parallel = True
        with ThreadPoolExecutor(max_workers=4) as pool:
            observed = collect_main_runs(snap, fetch, map_repositories=pool.map)

        def plain(result):
            return dict(result, runs=[{k: v for k, v in row.items() if k != 'checked'} for row in result['runs']])

        self.assertEqual(plain(observed), plain(serial))
        self.assertEqual(calls, before_calls)
        self.assertEqual([r['repository'] for r in observed['runs']], ['first', 'moved', 'partial'])
        self.assertEqual([r['repository'] for r in observed['errors']], ['unknown', 'broken', 'partial'])
        first, moved, _partial = observed['runs']
        self.assertEqual(first['attempt'], 2)
        self.assertFalse(first['jobs_complete'])
        self.assertEqual(first['jobs'][0]['failed_steps'], ['test'])
        self.assertFalse(moved['current_main'])
        self.assertEqual(moved['jobs'], [])

    def test_main_runs_separate_events_old_sha_and_bot_jobs(self):
        snap={'owner':'demo','integrations':[{'repository':'r','branch':'main','head_sha':'a'}]}
        def run(number, event='push', sha='a', name='CI'):
            return dict(id=number,workflow_id=1,event=event,run_number=number,run_attempt=1,
                        head_sha=sha,name=name,conclusion='failure',status='completed',
                        html_url='https://github.com/demo/r/actions/runs/'+str(number),
                        updated_at='2026-11-13',actor={'login':'dependabot[bot]' if name=='Dependabot' else 'user'})
        def fetch(url):
            if '/actions/runs?' in url:return {'workflow_runs':[run(1),run(2),run(3,'schedule','old'),run(4,'dynamic',name='Dependabot')]}
            if '/git/ref/' in url:return {'object':{'sha':'a'}}
            return {'total_count':1,'jobs':[{'id':9,'name':'harvest','html_url':'https://github.com/demo/r/actions/runs/2/job/9',
                    'conclusion':'failure','steps':[{'name':'Open PR','conclusion':'failure'}]}]}
        result=collect_main_runs(snap,fetch);rows={r['run_id']:r for r in result['runs']}
        self.assertEqual(set(rows),{2,3,4})
        self.assertFalse(rows[3]['current_main']);self.assertEqual(rows[3]['jobs'],[])
        self.assertTrue(rows[4]['bot']);self.assertTrue(rows[2]['jobs_complete'])
        self.assertEqual(rows[2]['jobs'][0]['failed_steps'],['Open PR'])
    def test_main_move_and_fetch_failure_are_not_success(self):
        snap={'owner':'demo','integrations':[{'repository':'r','branch':'main','head_sha':'a'}]}
        self.assertEqual(collect_main_runs(snap,lambda url: (_ for _ in ()).throw(RuntimeError()))['errors'],
                         [{'repository':'r','error':'RuntimeError'}])
        def fetch(url):
            if '/git/ref/' in url:return {'object':{'sha':'b'}}
            return {'workflow_runs':[dict(id=1,workflow_id=1,event='push',run_number=1,run_attempt=1,
                head_sha='a',name='CI',conclusion='failure',status='completed',html_url='https://github.com/demo/r',
                updated_at='2026-11-13')]}
        row=collect_main_runs(snap,fetch)['runs'][0]
        self.assertFalse(row['main_stable']);self.assertFalse(row['current_main'])
    def values(self):
        snap={'generated_at':'2026-11-13T00:00:00Z','owner':'demo','records':[{'id':'demo#2'}],'integrations':[{'repository':'demo','head_sha':'a'*40}]}
        evidence={'records':[{'id':'demo#1','repository':'demo','number':1,'kind':'pr','github_state':'open','head_ref':'old','base_ref':'main','events':[]},{'id':'demo#2','repository':'demo','number':2,'kind':'pr','github_state':'open','head_ref':'new','base_ref':'main','events':[]}], 'repository_counts':[{'repository':'demo','open_issues_count':3,'issues':2,'pull_requests':1}],'changes':[]}
        return snap,evidence
    def test_absence_is_not_closure_and_counts_are_separate(self):
        snap,ev=self.values();d=view_data(snap,ev,{'weeks':[]},[])
        self.assertTrue(d['records'][0]['inventory_absent']);self.assertEqual(d['records'][0]['github_state'],'open')
        self.assertEqual(d['plan']['order'],['demo#2'])
        c=d['counts'][0];self.assertEqual((c['open_issues_count'],c['issues'],c['pull_requests']),(3,2,1))
        self.assertEqual(d['source']['parent_main'],'a'*40);self.assertNotIn('inventory_absent',ev['records'][0])
    def test_cycle_is_blocked(self):
        snap,ev=self.values();snap['records'].append({'id':'demo#1'});ev['records'][0]['base_ref']='new';ev['records'][1]['base_ref']='old'
        d=view_data(snap,ev,{'weeks':[]},[]);self.assertTrue(d['plan']['cycle']);self.assertEqual(d['plan']['order'],[])
    def test_script_injection_is_escaped(self):
        snap,ev=self.values();ev['records'][1]['title']='</script><script>alert(1)</script>'
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);ui=root/'site/ui';ui.mkdir(parents=True);stage=root/'out';stage.mkdir()
            from repo_cli import load_vendor_module
            (ui/'research-audit.toon').write_text(load_vendor_module('json_structure').dump_toon(
                {'schema': 'aoi-research-audit/1', 'note': '</script><script>alert(2)</script>', 'sources': {}, 'cases': []}), encoding='utf-8')
            (ui/'operations-data.toon').write_text('[0]:\n')
            expected = write_workspace(snap,ev,{'weeks':[]},stage,root,ui=pswb)
            page=(stage/'index.html').read_text()
            self.assertNotIn('<script>alert', page);self.assertIn('&lt;/script&gt;&lt;script&gt;alert(1)', page)
            from scripts.unified_operations import read_audit_markdown
            published = read_audit_markdown((stage/'audit.md').read_text(encoding='utf-8'))
            self.assertEqual(published, json.loads(json.dumps(expected, ensure_ascii=False)))
            self.assertFalse((stage/'unified-data.json').exists())
            self.assertFalse((stage/'integration-audit.md').exists())
            self.assertEqual(published['research']['note'], '</script><script>alert(2)</script>')
            self.assertEqual(json.loads((stage/'research-audit.json').read_text(encoding='utf-8')), published['research'])
            self.assertEqual(_read_toon(stage/'research-audit.toon'), published['research'])
            self.assertEqual(published['records'][1]['title'], ev['records'][1]['title'])
            self.assertEqual(next(row['title'] for row in published['queue'] if row['id'] == 'demo#2'),
                             ev['records'][1]['title'])
if __name__=='__main__':unittest.main()




class OntologyExportTests(unittest.TestCase):
    def test_inventory_missing_or_partial_is_not_inferred_from_counts_or_records(self):
        snap, evidence = self.values()
        self.assertNotIn('open_pr_inventory', view_data(snap, evidence, {}, [])['aoi_integration'])
        for row in ({'complete': True, 'pull_requests': 0},
                    {'complete': False, 'pulls_complete': False, 'open_pr_numbers': [2]}):
            evidence['repository_counts'] = [dict(row, repository='Demo', checked='2026-11-15T00:00:00Z')]
            inventory, = view_data(snap, evidence, {}, [])['aoi_integration']['open_pr_inventory']
            self.assertFalse(inventory['complete'])
            self.assertIsNone(inventory['open_pr_numbers'])

    def values(self):
        snap = {'generated_at': '2026-11-15T00:00:00Z', 'owner': 'myon-bioinformatics',
                'records': [{'id': 'Demo#2', 'head_sha': 'a'*40, 'changed_files': ['module.py'],
                             'files_head': 'a'*40, 'depends_on': ['Demo#99']}],
                'integrations': [{'repository': 'Demo', 'branch': 'main', 'head_sha': 'b'*40}]}
        record = {'id': 'Demo#2', 'repository': 'Demo', 'number': 2, 'kind': 'pr',
                  'github_state': 'open', 'head_sha': 'a'*40, 'base_sha': 'c'*40,
                  'base_ref': 'main', 'head_ref': 'feature', 'draft': False, 'mergeable': None,
                  'future_field': {'uninterpreted': '保持'}, 'events': []}
        return snap, {'records': [record]}

    def test_reuses_current_files_and_config_dependencies_preserving_unknown(self):
        snap, evidence = self.values()
        result = view_data(snap, evidence, {'weeks': []}, [])
        row, = result['aoi_integration']['records']
        self.assertEqual(row['files'], ['module.py'])
        self.assertEqual(row['dependencies'], ['myon-bioinformatics/Demo#99'])
        self.assertIsNone(row['mergeable']); self.assertIsNone(row['contained_in_main'])
        self.assertEqual(row['source_record']['future_field']['uninterpreted'], '保持')
        self.assertEqual(result['plan']['order'], [])
        self.assertEqual(result['plan']['blocked'], ['Demo#2'])
        self.assertNotIn('changed_files', evidence['records'][0])

    def test_missing_run_sha_attempt_are_not_filled_with_pr_head(self):
        snap, evidence = self.values()
        evidence['records'][0]['events'] = [dict(type='ci', run_id=10, name='CI', conclusion='success')]
        row, = view_data(snap, evidence, {'weeks': []}, [])['aoi_integration']['records']
        self.assertIsNone(row['runs'][0]['head_sha'])
        self.assertIsNone(row['runs'][0]['run_attempt'])

    def test_jobs_require_exact_run_attempt_and_sha(self):
        snap, evidence = self.values()
        record = evidence['records'][0]
        record['events'] = [dict(type='ci', run_id=10, attempt=2, head_sha='a'*40),
                            dict(type='job', run_id=10, attempt=1, head_sha='a'*40, job_id=21),
                            dict(type='job', run_id=10, attempt=2, head_sha='b'*40, job_id=22),
                            dict(type='job', run_id=10, attempt=2, head_sha='a'*40, job_id=23)]
        row, = view_data(snap, evidence, {'weeks': []}, [])['aoi_integration']['records']
        self.assertEqual([j['id'] for j in row['runs'][0]['jobs']], [23])
        self.assertTrue(any('job対象SHA' in g['reason'] for g in row['gaps']))

    def test_check_run_is_not_actions_run_and_stale_files_are_unknown(self):
        snap, evidence = self.values(); snap['records'][0]['files_head'] = 'old'
        evidence['records'][0]['events'] = [dict(type='ci', id=5, head_sha='a'*40)]
        row, = view_data(snap, evidence, {'weeks': []}, [])['aoi_integration']['records']
        self.assertIsNone(row['files']); self.assertEqual(row['runs'], [])
        self.assertTrue(any('run ID' in g['reason'] for g in row['gaps']))

    def test_no_merge_completion_or_closed_state_inferred_from_absence(self):
        snap, evidence = self.values(); evidence['records'][0]['local'] = {'state': '完了'}
        row, = view_data(snap, evidence, {'weeks': []}, [])['aoi_integration']['records']
        self.assertIsNone(row['merged']); self.assertEqual(row['completion_records'], [])
        snap['records'] = []
        self.assertEqual(view_data(snap, evidence, {'weeks': []}, [])['aoi_integration']['records'], [])

    def test_independent_component_survives_cycle_and_missing(self):
        snap, evidence = self.values()
        evidence['records'] = [dict(evidence['records'][0], id=f'Demo#{n}', number=n,
                                    head_ref=None, base_ref=None) for n in range(1, 6)]
        deps = {1: ['Demo#2'], 2: ['Demo#1'], 3: ['Demo#1'], 4: ['Demo#99'], 5: []}
        snap['records'] = [dict(id=f'Demo#{n}', head_sha='a'*40, depends_on=deps[n]) for n in deps]
        result = view_data(snap, evidence, {'weeks': []}, [])
        self.assertEqual(result['plan']['order'], ['Demo#5'])
        self.assertEqual(result['plan']['blocked'], [f'Demo#{n}' for n in range(1, 5)])
        self.assertTrue(result['plan']['cycle'])

    def test_design_is_in_existing_audit_view_and_download_is_same_observation(self):
        from scripts.unified_operations import _audit_view
        snap, evidence = self.values()
        html = _audit_view(pswb, view_data(snap, evidence, {'weeks': []}, []))
        self.assertLess(html.index('🎯 収束ボード'), html.index('id="ontology-design"'))
        self.assertIn('<a href="ontautology-snapshot.json" download>', html)



class ConvergenceInventoryTests(unittest.TestCase):
    def test_open_membership_does_not_replace_independent_repository_facts(self):
        from scripts.unified_operations import ontology_export
        snap = self.data()
        before = ontology_export(snap, [], {})['inventory']
        counts = [dict(repository='Demo', checked=snap['generated_at'],
                       pulls_complete=True, open_pr_numbers=[])]
        result = ontology_export(snap, [], {}, counts)
        self.assertEqual(result['inventory'], before)
        self.assertEqual(result['open_pr_inventory'], [dict(repository='myon-bioinformatics/Demo',
            checked_at=snap['generated_at'], complete=True, open_pr_numbers=[])])

    def data(self):
        snapshot={'owner':'myon-bioinformatics','generated_at':'2026-11-15T00:00:00Z',
                  'repositories':['Demo'],'records':[],
                  'integrations':[{'repository':'Demo','branch':'main','head_sha':'a'*40}],
                  'main_workflows':{'runs':[dict(repository='Demo',run_id=1,attempt=2,name='CI',
                                                current_main=True,head_sha='a'*40,conclusion='failure',
                                                status='completed',jobs=[dict(id=2,name='test',conclusion='failure')])]}}
        return snapshot

    def test_zero_open_pr_still_exports_exact_main_and_run_attempt_job(self):
        from scripts.unified_operations import ontology_export
        snap=self.data();result=ontology_export(snap,[],{})
        self.assertEqual(result['records'],[])
        repo,=result['inventory'];self.assertEqual(repo['repo'],'myon-bioinformatics/Demo')
        self.assertEqual(repo['main'],'a'*40);self.assertEqual(repo['state'],'ブロッカー')
        run,=repo['main_runs'];self.assertEqual((run['id'],run['run_attempt'],run['jobs'][0]['id']),(1,2,2))
        self.assertTrue(any('未検証' in reason for reason in repo['gaps']))

    def test_old_or_moving_main_run_is_not_attached_to_current_inventory(self):
        from scripts.unified_operations import ontology_export
        for update in ({'head_sha':'b'*40},{'current_main':False}):
            snap=self.data();snap['main_workflows']['runs'][0].update(update)
            repo,=ontology_export(snap,[],{})['inventory']
            self.assertEqual(repo['main_runs'],[])
            self.assertEqual(repo['state'],'調査中')

    def test_only_observed_pins_and_pure_issues_are_exported(self):
        from scripts.unified_operations import ontology_export
        snap=self.data();snap['records']=[{'id':'Demo#i3'}]
        snap['vendor_pins']=[dict(repository='Demo',source_repository='other/source',commit='c'*40,destination='vendor/source.py')]
        issues=[dict(id='Demo#i3',repository='Demo',kind='issue',number=3,title='Issue',url='https://github.com/myon-bioinformatics/Demo/issues/3')]
        repo,=ontology_export(snap,issues,{})['inventory']
        self.assertEqual(len(repo['issues']),1);self.assertEqual(repo['pin_records'][0]['commit'],'c'*40)
        self.assertNotIn('artifacts',repo['main_runs'][0])


class TransferRegistryTests(unittest.TestCase):
    def test_registry_uses_observed_otl_sha_and_survives_flutter_absence(self):
        import base64
        from scripts.unified_operations import collect_transfer_registry, ontology_export
        doc={'schema':'integration-audit/3','captured_at':'2026-11-15T01:00:00Z','records':[],
             'transfers':[{'id':'flutter-feature','state':'調査中'}],
             'transfer_scope':{'source_repository':'myon-bioinformatics/flutter_navigation_basic','inventory_complete':False}}
        snapshot={'owner':'myon-bioinformatics','generated_at':'2026-11-16T01:00:00Z','records':[],
                  'repositories':['OnTautoLogy'],'integrations':[{'repository':'OnTautoLogy','branch':'main','head_sha':'a'*40}]}
        def fetch(path):
            self.assertTrue(path.endswith('?ref='+'a'*40))
            self.assertNotIn('/flutter_navigation_basic/',path)
            return {'sha':'blob','content':base64.b64encode(json.dumps(doc).encode()).decode()}
        snapshot['transfer_registry']=collect_transfer_registry(snapshot,fetch)
        result=ontology_export(snapshot,[],{})
        self.assertEqual(result['records'],[])
        self.assertEqual(result['transfers'],doc['transfers'])
        self.assertFalse(result['transfer_scope']['inventory_complete'])
        self.assertEqual(result['transfer_scope']['registry_sha'],'a'*40)

    def test_unavailable_or_invalid_registry_is_not_reported_as_no_pending(self):
        from scripts.unified_operations import collect_transfer_registry, ontology_export
        snapshot={'generated_at':'2026-11-15T01:00:00Z','records':[],'integrations':[]}
        result=collect_transfer_registry(snapshot,lambda _:self.fail('must not fetch mutable main'))
        self.assertEqual(result['status'],'未取得')
        snapshot['transfer_registry']=result
        self.assertEqual(ontology_export(snapshot,[],{})['transfer_scope']['registry_status'],'未取得')
        snapshot['integrations']=[{'repository':'OnTautoLogy','branch':'main','head_sha':'a'*40}]
        def unavailable(_):raise RuntimeError('missing registry')
        self.assertEqual(collect_transfer_registry(snapshot,unavailable)['status'],'未取得')


class FailureCorpusTests(unittest.TestCase):
    def setUp(self):
        from scripts.unified_operations import project_failure_evidence

        self.snapshot, self.evidence = OntologyExportTests().values()
        self.snapshot['repositories'] = ['Demo']
        repo = 'myon-bioinformatics/Demo'
        cases = [
            dict(id='case:exact', name='exact', run_attempt=2, head_sha='a'*40),
            dict(id='case:legacy', name='legacy'),
            dict(id='case:lost', name='lost', historical=True, run_attempt=2, head_sha='a'*40),
        ]
        graph = {
            'schema': 'errorr-case-graph/v1',
            'nodes': [dict(c, type='FailureCase', repository=repo, run_id=10) for c in cases] + [
                dict(id='case:exact:junit', type='JUnitEvidence', available=True, path='cases/one.xml'),
                dict(id='case:legacy:junit', type='JUnitEvidence', available=True, path='cases/other.xml'),
                dict(id='case:lost:junit', type='JUnitEvidence', available=False, path='cases/survivor.xml'),
                dict(id='case:lost:missing', type='UnavailableRecord'),
                dict(id='ledger', type='EvidenceLedger', available=True, path='unavailable-evidence.json'),
            ],
            'edges': [
                dict(source='case:exact', relation='has_junit', target='case:exact:junit'),
                dict(source='case:legacy', relation='has_triage', target='case:legacy:triage'),
                dict(source='case:lost', relation='records_missing', target='case:lost:missing'),
                dict(source='case:lost:missing', relation='documented_by', target='ledger'),
            ],
        }
        # These are the three distinct outputs from ONTO audit-links.
        findings = [
            dict(kind='unlinked', source='case:legacy', relation='has_junit', target='case:legacy:junit'),
            dict(kind='missing-endpoint', source='case:legacy', relation='has_triage', target='case:legacy:triage'),
            dict(kind='unavailable-endpoint', source='case:lost', relation='has_junit', target='case:lost:junit'),
        ]
        self.snapshot['ci_failure_evidence'] = project_failure_evidence(graph, findings, 'c'*40, {repo.lower()})
        record = self.evidence['records'][0]
        record['current_collection'] = {'head_sha': 'a'*40}
        record['events'] = [dict(type='ci', run_id=10, attempt=2, head_sha='a'*40, conclusion='failure')]

    def test_projects_only_linked_originals_and_preserves_each_onto_finding(self):
        data = view_data(self.snapshot, self.evidence, {}, [])
        run, = data['ci_failure_evidence']['runs'].values()
        exact, legacy, lost = run['cases']
        self.assertIn('/' + 'c'*40 + '/', exact['links']['junit'])
        self.assertEqual(legacy['links'], {})
        self.assertEqual({g['kind'] for g in legacy['findings']}, {'unlinked', 'missing-endpoint'})
        self.assertEqual(set(lost['links']), {'ledger'})
        self.assertEqual(lost['findings'][0]['kind'], 'unavailable-endpoint')
        row, = data['aoi_integration']['records']
        ref, = row['evidence']
        self.assertEqual(ref['exact_case_count'], 1)
        self.assertEqual({g['reason'] for g in row['gaps'] if g.get('scope') == 'corpus-link-audit'},
                         {'unlinked', 'missing-endpoint', 'unavailable-endpoint'})
        self.assertEqual(row['runs'][0]['conclusion'], 'failure')
        self.assertEqual(data['records'][0]['events'][0]['corpus_ref']['exact_cases'], ['case:exact'])
        self.assertNotIn('corpus_ref', self.evidence['records'][0]['events'][0])

    def test_same_run_id_needs_repository_then_exact_attempt_and_sha_to_match(self):
        record, = self.evidence['records']
        event, = record['events']
        for change in ({'attempt': None}, {'head_sha': None}, {'attempt': 1},
                       {'head_sha': 'b'*40}, {'historical': True}, {'phase': 'post_merge'}):
            with self.subTest(change=change):
                record['events'] = [dict(event, **change)]
                data = view_data(self.snapshot, self.evidence, {}, [])
                self.assertEqual(data['records'][0]['events'][0]['corpus_ref']['exact_cases'], [])
                self.assertEqual(data['aoi_integration']['records'][0]['evidence'][0]['scope'], 'run-reference-only')
        record['repository'] = 'Different'
        self.assertNotIn('corpus_ref', view_data(self.snapshot, self.evidence, {}, [])['records'][0]['events'][0])

    def test_main_inventory_keeps_run_result_and_corpus_evidence_independent(self):
        self.snapshot['integrations'][0]['head_sha'] = 'a'*40
        run = dict(repository='Demo', run_id=10, attempt=2, head_sha='a'*40,
                   current_main=True, conclusion='success', jobs=[])
        self.snapshot['main_workflows'] = {'runs': [run]}
        data = view_data(self.snapshot, self.evidence, {}, [])
        inventory, = data['aoi_integration']['inventory']
        self.assertEqual(inventory['main_runs'][0]['conclusion'], 'success')
        self.assertEqual(inventory['evidence'][0]['exact_case_count'], 1)
        run['current_main'] = False
        data = view_data(self.snapshot, self.evidence, {}, [])
        self.assertEqual(data['main_workflows']['runs'][0]['corpus_ref']['exact_cases'], [])
        inventory, = data['aoi_integration']['inventory']
        self.assertEqual(inventory['main_runs'], [])
        self.assertEqual(inventory['evidence'][0]['scope'], 'run-reference-only')

    def test_source_checkout_failure_never_becomes_empty_verified_corpus(self):
        from unittest.mock import patch
        from scripts.unified_operations import collect_failure_evidence

        snapshot = {'repositories': ['Err-o-RoadRunner'],
                    'integrations': [dict(repository='Err-o-RoadRunner', branch='main', head_sha='a'*40)]}
        with patch('scripts.unified_operations._public_checkout', side_effect=OSError):
            self.assertEqual(collect_failure_evidence(snapshot)['status'], 'unavailable')
        snapshot['repositories'] = []
        self.assertEqual(collect_failure_evidence(snapshot)['status'], 'not-observed')


class DashboardTests(unittest.TestCase):
    """🛰️ index.html: the verdicts (Python, ported from the old unified-model.js) and the page PySaiyanWeBoo draws from them."""
    head, old = 'a' * 40, 'b' * 40

    def test_evidence_coverage_expires_when_the_pr_head_moves(self):
        from scripts.unified_operations import summarize
        r = {'kind': 'pr', 'head_sha': self.head, 'main_sha': self.head, 'metadata_checked': '2026-11-13', 'comment_coverage': {}, 'events': [],
             'github_state': 'open', 'review_coverage': {'head_sha': self.old}, 'current_collection': {'head_sha': self.old}}
        self.assertTrue({'レビュー網羅', 'run/attempt/job再取得'} <= set(summarize(r)['gaps']))
        self.assertIn('run/attempt/job再取得', summarize(dict(r, review_coverage='complete', current_collection=None))['gaps'])  # not a dict: no head to match

    def test_ci_keeps_workflow_events_distinct_and_blockers_stay_first(self):
        from scripts.unified_operations import summarize
        s = summarize({'kind': 'pr', 'head_sha': self.head, 'github_state': 'open', 'events': [
            {'type': 'ci', 'head_sha': self.head, 'workflow_id': 1, 'event': 'push', 'run_number': 2, 'status': 'completed', 'conclusion': 'success'},
            {'type': 'ci', 'head_sha': self.head, 'workflow_id': 1, 'event': 'schedule', 'run_number': 1, 'status': 'completed', 'conclusion': 'failure'}]})
        self.assertEqual(len(s['effective']), 2)
        self.assertIn('CI失敗', s['flags'])
        closed = summarize({'kind': 'pr', 'github_state': 'closed', 'merged': True, 'events': [], 'migration': {'state': 'ブロッカー'}})
        self.assertEqual((closed['priority'], closed['open']), (0, False))
        self.assertIn('統合ブロッカー', closed['flags'])

    def test_approval_waiting_needs_a_requirement_and_comments_do_not_dismiss_a_review(self):
        from scripts.unified_operations import summarize
        r = {'kind': 'pr', 'head_sha': 'head', 'github_state': 'open', 'events': []}
        self.assertNotIn('承認待ち', summarize(r)['flags'])
        self.assertIn('承認待ち', summarize(dict(r, approval_required=True))['flags'])
        events = [{'type': 'review', 'actor': 'a', 'state': 'APPROVED', 'review_sha': 'head', 'at': '2026-11-12'},
                  {'type': 'review', 'actor': 'a', 'state': 'COMMENTED', 'review_sha': 'head', 'at': '2026-11-13'}]
        self.assertTrue(summarize(dict(r, approval_required=True, events=events))['approved'])
        self.assertNotIn('承認待ち', summarize(dict(r, approval_required=True, events=events))['flags'])

    def test_open_membership_counts_only_whole_inventories(self):
        from scripts.unified_operations import open_membership
        stale = {'repository': 'o/r', 'number': 1, 'github_state': 'open'}
        self.assertEqual(open_membership({'records': [stale], 'inventory': [], 'open_pr_inventory': [{'repository': 'o/r', 'complete': False, 'open_pr_numbers': None}]})['open'], [])
        self.assertIsNone(open_membership({'records': [], 'inventory': [], 'open_pr_inventory': [None]})['count'])
        self.assertEqual(open_membership({'records': [stale], 'inventory': [], 'open_pr_inventory': [{'repository': 'o/r', 'complete': True, 'open_pr_numbers': []}]})['open'], [])
        self.assertIsNone(open_membership({'records': [], 'inventory': [{'repo': 'o/missing'}], 'open_pr_inventory': [{'repository': 'o/r', 'complete': True, 'open_pr_numbers': []}]})['count'])

    def test_focus_view_uses_shared_plotly_svg_and_keeps_observed_fields(self):
        import base64
        import xml.etree.ElementTree as ET
        from scripts.unified_operations import _focus_figure, _focus_graph, static_svg
        Figure = static_svg().Figure
        from copy import deepcopy
        item = {'label': '<script>label</script>', 'row': {'state': '調査中'}}
        facts = [('Job', 'hasJob', '<script>unsafe</script>', None)] * 15
        original = deepcopy((item, facts))
        spec = _focus_figure(item, facts)
        self.assertEqual(len(spec['layout']['annotations']), 30)
        self.assertEqual(len(spec['layout']['shapes']), 29)
        self.assertEqual((item, facts), original)
        html = _focus_graph(item, facts)
        self.assertNotIn('<svg', html)
        self.assertNotIn('<script', html)
        payload = html.split('base64,', 1)[1].split('"', 1)[0]
        raw = base64.b64decode(payload, validate=True)
        self.assertEqual(raw, Figure(spec).to_image('svg'))
        root = ET.fromstring(raw)
        ns = '{http://www.w3.org/2000/svg}'
        self.assertEqual(len(list(root.iter(ns + 'script'))), 0)
        texts = [node.text for node in root.iter(ns + 'text')]
        self.assertIn('Job / hasJob', texts)
        self.assertIn('<script>unsafe</script>', texts)
        self.assertIn('Observation / 調査中', texts)
        self.assertEqual(len(_focus_figure(item, [])['layout']['shapes']), 1)

    def test_convergence_uses_authoritative_membership_instead_of_missing_detail_records(self):
        from scripts.unified_operations import _convergence
        for row, count, missing in (({'complete': True, 'open_pr_numbers': []}, '0', False), ({'complete': False, 'open_pr_numbers': None}, '未確認', False),
                                    ({'complete': True, 'open_pr_numbers': [301]}, '1', True), (None, '未確認', False)):
            snap = {'records': [], 'inventory': [], 'captured_at': '2026-11-15T00:00:00Z'}
            if row:
                snap['open_pr_inventory'] = [dict(row, repository='o/r')]
            html = _convergence(pswb, {'aoi_integration': snap, 'plan': {'cycle': [], 'blocked': []}})
            self.assertIn('open PR ' + count, html)
            self.assertEqual('証跡未取得' in html, missing)
            if count == '未確認' or missing:
                self.assertIn('依存評価は未確認', html)
                self.assertNotIn('循環: 対象なし', html)

    def test_convergence_uses_the_current_head_latest_attempt_without_dropping_history(self):
        from scripts.unified_operations import _convergence
        run = lambda i, attempt, sha, conclusion: {'id': i, 'run_attempt': attempt, 'head_sha': sha, 'workflow_id': 1, 'event': 'pull_request', 'name': 'test',
                                                   'status': 'completed', 'conclusion': conclusion}
        for runs, failed in (([run(1, 1, self.old, 'failure'), run(2, 1, self.head, 'success')], False), ([run(2, 1, self.head, 'failure'), run(2, 2, self.head, 'success')], False),
                             ([run(2, 1, self.head, 'failure'), run(3, 1, self.head, 'success')], False), ([run(2, 1, self.head, 'success'), run(2, 2, self.head, 'failure')], True),
                             ([run(2, 1, self.head, 'cancelled')], True)):
            record = {'repository': 'o/r', 'number': 1, 'head_sha': self.head, 'state': '調査中', 'runs': runs, 'files': [], 'dependencies': [], 'gaps': []}
            html = _convergence(pswb, {'aoi_integration': {'records': [record], 'inventory': [], 'open_pr_inventory': [{'repository': 'o/r', 'complete': True, 'open_pr_numbers': [1]}]},
                                       'plan': {'cycle': [], 'blocked': []}})
            self.assertEqual('CI失敗' in html, failed)
            self.assertEqual('修正後に同じ対象SHAで再実行' in html, failed)
            self.assertIn(f'o/r #1 · {len(runs) + 1}</summary>', html)

    def test_repo_overview_joins_counts_with_the_latest_current_main_run(self):
        from scripts.unified_operations import repo_overview
        counts = [{'repository': 'Aoi', 'pull_requests': 1, 'issues': 2, 'open_issues_count': 3, 'complete': True, 'checked': '2026-11-19T21:27:19+00:00'},
                  {'repository': 'BlueProbe', 'pull_requests': 2, 'issues': 2, 'open_issues_count': 4, 'complete': True, 'checked': '2026-11-19T21:27:20+00:00'}]
        runs = [{'repository': 'Aoi', 'current_main': True, 'conclusion': 'success', 'status': 'completed', 'name': 'CI', 'url': 'https://github.com/run/1', 'at': '2026-11-19T00:00:00Z'},
                {'repository': 'Aoi', 'current_main': True, 'conclusion': 'failure', 'status': 'completed', 'name': 'CI', 'url': 'https://github.com/run/2', 'at': '2026-11-19T01:00:00Z'},
                {'repository': 'Aoi', 'current_main': False, 'conclusion': 'success', 'status': 'completed', 'name': 'CI', 'url': 'https://github.com/run/3', 'at': '2026-11-19T02:00:00Z'},
                {'repository': 'BlueProbe', 'current_main': True, 'conclusion': None, 'status': 'in_progress', 'name': 'CI', 'url': 'https://github.com/run/4', 'at': '2026-11-19T01:00:00Z'}]
        o = repo_overview(counts, runs)
        self.assertEqual(o['totals'], {'repositories': 2, 'pull_requests': 3, 'issues': 4, 'main_failed': 1})
        self.assertEqual([(r['repository'], r['main_ci']['label']) for r in o['rows']], [('Aoi', '失敗'), ('BlueProbe', '実行中')])
        self.assertEqual(o['rows'][0]['main_ci']['url'], 'https://github.com/run/2')
        lone = repo_overview([{'repository': 'Aoi', 'pull_requests': 0, 'issues': 5, 'open_issues_count': 5, 'complete': True, 'checked': ''}], None)
        self.assertEqual((lone['rows'][0]['main_ci'], lone['totals']['issues'], lone['totals']['main_failed']), (None, 5, 0))
        self.assertEqual(repo_overview(None, None)['rows'], [])

    def test_overview_reuses_verified_pr_inventories_and_shows_per_metric_partial_totals(self):
        from scripts.unified_operations import repo_overview, _overview_view
        missing = {'pull_requests': None, 'issues': None, 'complete': False}
        counts = [{'repository': 'Zero', 'pull_requests': 0, 'issues': 0, 'complete': True, 'pulls_complete': True, 'open_pr_numbers': [7]},
                  dict(missing, repository='Positive', pulls_complete=True, open_pr_numbers=[43]), dict(missing, repository='Empty', pulls_complete=True, open_pr_numbers=[]),
                  dict(missing, repository='Unverified', pulls_complete=False, open_pr_numbers=[79]), dict(missing, repository='Duplicate', pulls_complete=True, open_pr_numbers=[43, 43])]
        o = repo_overview(counts, [])
        self.assertEqual((o['totals']['pull_requests'], o['totals']['issues'], o['coverage']), (1, 0, {'pull_requests': 3, 'issues': 1}))
        render = lambda rows: _overview_view(pswb, {'counts': rows, 'records': []}, {})
        html = render(counts)
        self.assertIn('🔀 open PR 1（取得分のみ 3/5） · 📝 純Issue 0（取得分のみ 1/5）', html)
        self.assertIn('>Zero</a></td><td>0</td><td>0</td>', html)
        self.assertIn('>Positive</a><br><small>部分取得</small></td><td>1</td><td>未取得</td>', html)
        for name in ('Unverified', 'Duplicate'):
            self.assertIn(f'>{name}</a><br><small>部分取得</small></td><td>未取得</td><td>未取得</td>', html)
        self.assertIn('🔀 open PR 未取得（取得分のみ 0/2） · 📝 純Issue 未取得', render(counts[3:]))

    def test_public_queue_uses_existing_verdicts_and_order(self):
        from scripts.unified_operations import prepare_queue, summarize, _state
        snap, ev = self.values()
        data = view_data(snap, ev, {}, [])
        from unittest.mock import patch
        with patch('scripts.unified_operations.summarize', wraps=summarize) as observed:
            verdicts = prepare_queue(data)
        self.assertEqual([entry.args[0]['id'] for entry in observed.call_args_list],
                         [record['id'] for record in data['records']])
        self.assertEqual([row['id'] for row in data['queue']], ['demo#1', 'Aoi#2'])
        for row in data['queue']:
            record = next(r for r in data['records'] if r['id'] == row['id'])
            expected = summarize(record)
            self.assertEqual(verdicts[row['id']], expected)
            self.assertEqual(row['state'], _state(record, expected))
            self.assertEqual(row['next'], expected['next'])
            for key in ('priority', 'flags', 'gaps', 'ci', 'open', 'approved', 'changes_requested'):
                self.assertEqual(row[key], expected[key])
            self.assertNotIn('effective', row)
        self.assertEqual(data['queue'][0]['ci'], '失敗')
        self.assertEqual(data['queue'][0]['state'], 'ブロッカー')

    def page(self):
        from scripts.unified_operations import dashboard_page, prepare_queue
        snap, ev = self.values()
        operations = _read_toon(Path(__file__).resolve().parents[1] / 'site/ui/operations-data.toon')
        data = view_data(snap, ev, {'weeks': [{'week': '2026-W47', 'at': '2026-11-20T00:00:00Z'}]}, operations)
        data['research'] = _read_toon(Path(__file__).resolve().parents[1] / 'site/ui/research-audit.toon')
        verdicts = prepare_queue(data)
        return data, dashboard_page(pswb, data, verdicts=verdicts)

    def values(self):
        snap = {'generated_at': '2026-11-13T00:00:00Z', 'owner': 'demo', 'records': [{'id': 'demo#1'}, {'id': 'Aoi#2'}], 'integrations': [{'repository': 'demo', 'head_sha': self.head}]}
        ev = {'records': [{'id': 'demo#1', 'repository': 'demo', 'number': 1, 'kind': 'pr', 'github_state': 'open', 'head_sha': self.head, 'title': '<b>first</b>',
                           'mergeable': False, 'events': [{'type': 'ci', 'head_sha': self.head, 'name': 'CI', 'run_id': 1, 'status': 'completed', 'conclusion': 'failure'}]},
                          {'id': 'Aoi#2', 'repository': 'Aoi', 'number': 2, 'kind': 'issue', 'github_state': 'closed', 'title': 'second', 'events': []}],
              'repository_counts': [{'repository': 'demo', 'open_issues_count': 3, 'issues': 2, 'pull_requests': 1, 'complete': True}], 'changes': []}
        return snap, ev

    def test_research_current_head_uses_the_current_repository_observation(self):
        from scripts.unified_operations import _research_view
        data, _ = self.page()
        recorded = data['research']['main_sha']
        stale = 'b' * 40
        current = 'c' * 40
        data['records'].append({'id': 'Aoi#old', 'repository': 'Aoi', 'main_sha': stale})
        data['integrations'] = [{'repository': 'Aoi', 'branch': 'main', 'head_sha': current}]
        html = _research_view(pswb, data)
        self.assertIn(f'研究監査main {recorded} / ビルドmain {current}', html)
        self.assertNotIn(f'ビルドmain {stale}', html)
        self.assertIn('ケース専用再検証が必要', html)
        data['integrations'] = []
        html = _research_view(pswb, data)
        self.assertIn('一般監査でAoi mainを取得できません', html)
        self.assertIn('保存時点main：pytest', html)
        for ambiguous in ([{'repository': 'Aoi', 'branch': 'main', 'head_sha': 'invalid'}],
                          [{'repository': 'Aoi', 'branch': 'release', 'head_sha': recorded}],
                          [{'repository': 'Aoi', 'head_sha': recorded}],
                          [{'repository': 'Aoi', 'branch': 'main', 'head_sha': current}, {'repository': 'Aoi', 'branch': 'main', 'head_sha': recorded}]):
            data['integrations'] = ambiguous
            self.assertIn('一般監査でAoi mainを取得できません', _research_view(pswb, data))
        data['integrations'] = [{'repository': 'Aoi', 'branch': 'main', 'head_sha': recorded}]
        html = _research_view(pswb, data)
        self.assertNotIn('ケース専用再検証が必要', html)
        self.assertNotIn('一般監査でAoi mainを取得できません', html)

    def test_the_page_is_pswb_views_with_records_boards_and_no_script_of_its_own(self):
        import re
        data, page = self.page()
        names = re.findall(r'<section id="([a-z]+)" data-ui-view', page)
        self.assertEqual(names, ['home', 'queue', 'overview', 'audit', 'ops', 'research', 'records', 'plan', 'artifacts', 'tasks'])
        self.assertIn('<script type="module" src="pswb-records.js"></script>', page)
        self.assertNotIn('unified-app', page)
        self.assertNotIn('<b>first</b>', page)
        ids = re.findall(r'\sid="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)), [i for i in ids if ids.count(i) > 1][:5])
        for control in ('data-ui-filter="#queue-list"', 'data-ui-filter-facet="#queue-list" data-ui-facet="repo"', 'data-ui-facet="risk"',
                        'data-ui-facet-off="now"', 'data-ui-export="queue-records.json"', 'data-ui-export="ops-records.json"', 'data-ui-filter-status="#research-list"'):
            self.assertIn(control, page)
        card = re.search(r'<article class="ui-card" id="rec-demo-1"[^>]*>', page).group(0)
        self.assertIn('data-status="block"', card)                      # 競合 + CI失敗: the queue's blocker
        self.assertIn('data-facet-risk="CI失敗|競合|証跡不足|未クローズPR"', card)
        self.assertIn('data-facet-now="now"', card)
        self.assertIn('data-facet-now="past"', re.search(r'<article class="ui-card" id="rec-Aoi-2"[^>]*>', page).group(0))
        self.assertIn('data-ui-draft="demo#1:state"', page)
        self.assertIn('id="dependencies"', page)
        self.assertIn('id="integration-summary"', page)                     # 🔀 統合後の確認 in ▥ overview
        self.assertIn('data-ui-filter-facet="#counts-list" data-ui-facet="verdict"', page)
        self.assertIn('value="anomaly"', page)
        self.assertIn('data-ui-filter="#plan-list"', page)

    def test_audit_anomaly_facet_and_view_search_boards(self):
        from scripts.unified_operations import _artifacts_view, _audit_view, _records_view, _tasks_view
        counts = [
            {'repository': 'OkRepo', 'open_issues_count': 3, 'get_issues': 3, 'issues': 2, 'pull_requests': 1, 'complete': True, 'fresh': True, 'checked': None},
            {'repository': 'DiffRepo', 'open_issues_count': 5, 'get_issues': 3, 'issues': 2, 'pull_requests': 1, 'complete': True, 'fresh': True, 'checked': None},
            {'repository': 'PartRepo', 'open_issues_count': 1, 'get_issues': 1, 'issues': 1, 'pull_requests': 0, 'complete': False, 'fresh': False, 'checked': None},
        ]
        audit_html = _audit_view(pswb, {
            'counts': counts,
            'plan': {'order': [], 'edges': {}, 'cycle': [], 'blocked': []},
            'pins': [],
            'catalog': {},
            'convergence': {},
            'ontology': {},
        })
        self.assertIn('data-ui-filter-facet="#counts-list" data-ui-facet="verdict"', audit_html)
        self.assertIn('data-facet-verdict="合算一致"', audit_html)
        self.assertIn('data-facet-verdict="anomaly|差分あり"', audit_html)
        self.assertIn('data-facet-verdict="anomaly|未取得・部分取得"', audit_html)

        records_html = _records_view(pswb, {
            'comparison': {
                'available': True, 'previous_at': None, 'current_at': None,
                'added': [{'repository': 'Alpha', 'id': 'Alpha#1', 'url': 'https://github.com/myon-bioinformatics/Alpha/issues/1', 'title': 'new'}],
                'changed': [], 'absent': [], 'counts': [],
            },
            'changes': [{'id': 'Alpha#1', 'change': 'state', 'before': 'open', 'after': 'closed'}],
            'history': {'weeks': []},
        })
        self.assertIn('data-ui-filter="#records-diff-list"', records_html)
        self.assertIn('data-ui-filter-facet="#records-diff-list" data-ui-facet="repo"', records_html)
        self.assertIn('data-facet-repo="Alpha"', records_html)
        self.assertIn('data-ui-filter="#records-list"', records_html)

        artifacts_html = _artifacts_view(pswb, {
            'pages_links': {
                'generated_at': None,
                'summary': {'in_scope_references': 1, 'missing_file': 0, 'missing_anchor': 0, 'target_unavailable': 0, 'anchor_unverified': 0},
                'sites': [{'repository': 'Beta', 'status': 'available', 'file_count': 2, 'html_count': 1, 'head_sha': 'abc1234', 'artifact_url': None}],
                'findings': [],
            },
            'pages_inspections': [{'repository': 'Gamma', 'status': 'ok', 'head_sha': 'def5678', 'current_main': True, 'workflow_status': 'success', 'browser_status': 'pass'}],
        })
        self.assertIn('data-ui-filter="#artifacts-sites-list"', artifacts_html)
        self.assertIn('data-ui-filter-facet="#artifacts-sites-list" data-ui-facet="repo"', artifacts_html)
        self.assertIn('data-ui-filter="#artifacts-list"', artifacts_html)
        self.assertIn('data-ui-filter-facet="#artifacts-list" data-ui-facet="repo"', artifacts_html)
        self.assertIn('data-facet-repo="Gamma"', artifacts_html)

        tasks_html = _tasks_view(pswb, {
            'development_tasks': {
                'schema': 'development-tasks/1', 'captured_at': '2027-01-02', 'capacity': {'active': 1, 'limit': 2},
                'tasks': [{'title': 'T1', 'schedule': 'daily', 'state': '調査中', 'summary': 's', 'merged_from': []}],
                'pr_tracking': [{'repository': 'Delta', 'number': 9, 'url': 'https://github.com/myon-bioinformatics/Delta/pull/9', 'state': '調査中', 'expected_sha': '1234567', 'next': 'check'}],
            },
            'records': [],
        })
        self.assertIn('data-ui-filter="#tasks-list"', tasks_html)
        self.assertIn('data-ui-filter="#tasks-pr-list"', tasks_html)
        self.assertIn('data-ui-filter-facet="#tasks-pr-list" data-ui-facet="repo"', tasks_html)
        self.assertIn('data-facet-repo="Delta"', tasks_html)

    def test_dashboard_in_a_phone_browser(self):
        """📱 392×800: every view fits the width, the queue's facets, state and ↓ JSON work; PSWB_GIFS keeps a GIF of it."""
        from pswlib import sources as _psw_sources
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest('Playwright is not installed')
        import functools, http.server, os, threading
        data, page = self.page()
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'index.html').write_text(page, encoding='utf-8')
            (Path(temp) / 'pswb-records.js').write_text(_psw_sources.js_source('records.js'), encoding='utf-8')
            quiet = type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None})
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(quiet, directory=temp))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{server.server_address[1]}/index.html'
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        p = browser.new_page(viewport={'width': 392, 'height': 800}, accept_downloads=True)
                        errors = []
                        p.on('pageerror', lambda error: errors.append(str(error)))
                        p.goto(base)
                        from btklib import gif_recorder
                        cam = gif_recorder.GifCamera(p)
                        cam.hold(400)
                        for name in ('queue', 'overview', 'audit', 'ops', 'research', 'records', 'plan', 'artifacts', 'tasks'):
                            p.goto(f'{base}#{name}')
                            p.wait_for_selector(f'#{name} main')
                            for detail in p.locator(f'#{name} details').all():
                                detail.evaluate('d => d.open = true')
                            self.assertLessEqual(p.evaluate('document.documentElement.scrollWidth'), 392, name)
                        p.goto(f'{base}#queue')
                        shown = lambda: p.locator('#queue-list > article:not([hidden])').count()
                        self.assertEqual(shown(), 1)                                        # the closed Issue waits behind 🕰️
                        cam.hold(400)
                        p.check('#queue-past')
                        self.assertEqual(shown(), 2)
                        p.select_option('#queue-risk', '競合')
                        self.assertEqual(shown(), 1)
                        cam.hold(400)
                        p.select_option('#queue-st', 'block')
                        self.assertEqual(shown(), 1)
                        p.select_option('#rec-demo-1-state', 'doing')                       # 📍 moved: it leaves the blocker filter
                        self.assertEqual(shown(), 0)
                        p.select_option('#queue-st', '')
                        p.fill('#rec-demo-1-next', 'rebase')
                        cam.hold(400)
                        with p.expect_download() as saved:
                            p.click('#queue-board [data-ui-export]')
                        drafts = json.loads(Path(saved.value.path()).read_text(encoding='utf-8'))['drafts']
                        self.assertEqual((drafts['demo#1:state'], drafts['demo#1:next']), ('doing', 'rebase'))
                        p.goto(f'{base}#op-1')
                        self.assertTrue(p.locator('#op-1').is_visible())
                        cam.hold(400)
                        self.assertEqual(errors, [])
                        gif = gif_recorder.encode_gif(cam.shots)
                        self.assertTrue(gif.startswith(b'GIF89a'))
                        if os.environ.get('PSWB_GIFS'):
                            gif_recorder.gif_targets_from(os.environ['PSWB_GIFS'], ['dashboard-queue'])['dashboard-queue'].write_bytes(gif)
                    finally:
                        browser.close()
            finally:
                server.shutdown()


class OperationsDataTests(unittest.TestCase):
    def test_operations_have_unique_ids_executions_and_pinned_sources(self):
        """▶️ 📜 site/ui/operations-data.toon: one card per id, an execution note, and the README at a full commit."""
        import re
        ops = _read_toon(Path(__file__).resolve().parents[1] / 'site/ui/operations-data.toon')
        self.assertEqual(len({x['id'] for x in ops}), len(ops))
        self.assertTrue(all(isinstance(x['execution'], str) and x['execution'] and re.fullmatch(r'[a-f0-9]{40}', x['source_sha']) for x in ops))


class SubtreePublicationCollectionTests(unittest.TestCase):
    def fixture(self):
        from unittest.mock import Mock
        row = {'repository': 'Aoi', 'name': 'Shared tool lock', 'event': 'schedule',
               'head_sha': 'a' * 40, 'main_sha': 'b' * 40, 'run_id': 42, 'attempt': 1,
               'status': 'completed', 'conclusion': 'success', 'current_main': False}
        report = {'schema': 'fleet-subtree-publication/1', 'repository': 'myon-bioinformatics/Aoi',
                  'head_sha': row['head_sha'], 'run_id': 42, 'attempt': 1, 'state': 'verified',
                  'published_sha': 'b' * 40, 'current_sha': 'b' * 40,
                  'counts': {'merged': 4, 'held': 2, 'unchanged': 0}}
        snapshot = {'owner': 'myon-bioinformatics', 'repositories': ['Aoi'],
                    'main_workflows': {'runs': [dict(row, event='push'), dict(row, repository='Other'), row]}}
        return row, snapshot, Mock(return_value=report)

    def test_subtree_reuses_one_visible_schedule_even_after_main_advanced(self):
        row, snap, observe = self.fixture()
        report = collect_subtree_publication(snap, observe)
        observe.assert_called_once_with(row['head_sha'], 42, 1)
        self.assertEqual(report['state'], 'verified')
        self.assertEqual(report['counts'], {'merged': 4, 'held': 2, 'unchanged': 0})
        self.assertTrue(report['snapshot_main_match'])
        self.assertEqual(report['scope'], 'latest_visible_in_main_workflows')
        observe.return_value['current_sha'] = 'c' * 40
        self.assertFalse(collect_subtree_publication(snap, observe)['snapshot_main_match'])

    def test_subtree_missing_ambiguous_pending_failed_or_invalid_never_collects(self):
        for fault, reason in (('scope', 'outside_audit_scope'), ('missing', 'schedule_not_observed'),
                              ('ambiguous', 'ambiguous_schedule'), ('pending', 'schedule_not_completed'),
                              ('failure', 'schedule_not_successful'), ('invalid', 'invalid_schedule_identity')):
            with self.subTest(fault=fault):
                row, snap, observe = self.fixture()
                if fault == 'scope':
                    snap['repositories'] = []
                elif fault == 'missing':
                    snap['main_workflows']['runs'].pop()
                elif fault == 'ambiguous':
                    snap['main_workflows']['runs'].append(dict(row, run_id=43))
                elif fault == 'pending':
                    row.update(status='in_progress', conclusion=None)
                elif fault == 'failure':
                    row['conclusion'] = 'failure'
                else:
                    row['attempt'] = True
                report = collect_subtree_publication(snap, observe)
                self.assertEqual(report['reason'], reason)
                self.assertNotIn('counts', report)
                observe.assert_not_called()

    def test_subtree_never_borrows_other_run_and_keeps_unavailable_explicit(self):
        row, snap, observe = self.fixture()
        observe.return_value['attempt'] = 2
        self.assertEqual(collect_subtree_publication(snap, observe)['reason'], 'publication_identity_mismatch')
        observe.side_effect = RuntimeError('unavailable')
        self.assertEqual(collect_subtree_publication(snap, observe)['reason'], 'publication_observation_error')
        observe.side_effect = None
        observe.return_value.update(attempt=1, state='not_published', reason='unchanged_candidate')
        del observe.return_value['current_sha']
        self.assertIsNone(collect_subtree_publication(snap, observe)['snapshot_main_match'])

    def test_existing_export_preserves_the_single_observation(self):
        _, snapshot, observe = self.fixture()
        snap, evidence = UnifiedOperationsTests().values()
        snap['subtree_publication'] = collect_subtree_publication(snapshot, observe)
        exported = view_data(snap, evidence, {'weeks': []}, [])
        self.assertEqual(exported['subtree_publication'], snap['subtree_publication'])
        observe.assert_called_once()

class IntegrationReceiptMigrationTests(unittest.TestCase):
    def test_public_receipt_projection_preserves_unknown_and_exact_identity(self):
        from ci_status import integration_receipt
        from scripts.unified_operations import integration_receipt_observations, _integrations, audit_markdown
        sha = 'a' * 40
        receipt = integration_receipt(dict(run_id=7, attempt=2, artifact_run_id=7,
            artifact_attempt=1, artifact_source_sha='b' * 40, scope='full', artifact_scope='partial',
            checks={'negative': {'status': 'fail', 'detail': '<invalid>'}},
            performance={'workload': 'fixed fixture', 'environment': 'fixture',
                         'skip_condition': 'known output', 'rss_method': 'not measured',
                         'energy_method': None, 'lanes': [
                             {'executor': 'nagoyaction', 'skip': True, 'workers': 2,
                              'wall_seconds': None, 'peak_tree_rss_bytes': None,
                              'estimated_energy_j': None, 'result_match': 'unknown',
                              'detail': '<unmeasured>'}]}))
        records = [{'repository': 'Aoi', 'head_sha': sha, 'evidence': [
            {'sha': sha, 'current': True, 'receipt': receipt, 'facts': ['日本語 | <tag>\n```toon'], 'source': 'https://github.com/myon-bioinformatics/Aoi/actions/runs/7/attempts/2'}]}]
        run = dict(repository='Aoi', run_id=7, attempt=2, head_sha=sha, current_main=True,
                   status='completed', conclusion='success')
        for runs, state in (([run], 'match'), ([dict(run, attempt=1)], 'unknown'),
                            ([dict(run, head_sha='b' * 40)], 'different'),
                            ([dict(run, current_main=False)], 'historical'), ([run, run], 'unknown'),
                            ([], 'unknown')):
            projected = integration_receipt_observations(records, {'runs': runs})
            r = projected[0]['evidence'][0]
            self.assertEqual(r['ci_observation']['state'], state)
            self.assertEqual(r['receipt']['checks']['negative']['status'], 'fail')
            self.assertEqual(r['receipt']['checks']['frames']['status'], 'unknown')
            self.assertEqual(r['artifact_identity'], {'sha': 'different', 'scope': 'different', 'run': 'different'})
        self.assertNotIn('ci_observation', records[0]['evidence'][0])
        projected = integration_receipt_observations(records, {'runs': [run]})
        html = _integrations(pswb, projected)
        self.assertIn('audit.md', html)
        self.assertIn('提供元報告:失敗', html)
        self.assertIn('&lt;invalid&gt;', html)
        self.assertIn('未検証', html)
        self.assertNotIn('<invalid>', html)
        self.assertIn('性能比較（提供元報告）', html)
        self.assertIn('nagoyaction', html)
        self.assertIn('未測定', html)
        self.assertIn('&lt;unmeasured&gt;', html)
        self.assertNotIn('<unmeasured>', html)
        from repo_cli import load_vendor_module
        payload = {'schema': 'integrated-operations/1', 'built_at': None, 'integrations': projected, 'c004_producer_steps': None}
        markdown = audit_markdown(payload, load_vendor_module('markdown').table)
        blocks = [b['code'] for b in load_vendor_module('markdown').extract_code_blocks(markdown)
                  if b['language'] == 'toon']
        self.assertEqual(len(blocks), 1)
        decoded = load_vendor_module('json_structure').parse_toon(blocks[0])
        self.assertEqual(decoded, payload)
        self.assertEqual(decoded['integrations'][0]['evidence'][0]['receipt']['checks']['frames']['status'], 'unknown')
        self.assertIn('旧SHAを含む', markdown)




class C004ProducerAuditTests(unittest.TestCase):
    def test_exact_attempt_only_and_archive_not_verified(self):
        from scripts.unified_operations import collect_c004_producer_steps, audit_markdown
        head = 'b' * 40
        run = dict(repository='Aoi', workflow_id=373831807, event='push', current_main=True,
                   head_sha=head, main_sha=head, run_id=19, attempt=2, status='completed')
        snapshot = dict(owner='myon-bioinformatics', repositories=['Aoi'], main_workflows={'runs': [run]})
        labels = ('Run real offline C004 with the verified source set',
                  'Match required C004 cases and original receipts to this checkout',
                  'Preserve original C004 receipts and analysis even on test failure')
        jobs = [dict(name=f'C004 vacuum real integration (Python {v})', id=i, run_id=19, run_attempt=i,
                     head_sha=head, conclusion='success',
                     steps=[dict(name=label, conclusion='success') for label in labels])
                for v, i in [('3.12', 1), ('3.15', 2)]]

        def fetch(path):
            if path.endswith('/git/ref/heads/main'):
                return {'object': {'sha': head}}
            self.assertTrue(path.endswith('/runs/19/attempts/2/jobs?per_page=100'))
            return {'total_count': 2, 'jobs': jobs}

        observed = collect_c004_producer_steps(snapshot, fetch)
        self.assertEqual(observed['archive_verification'], 'not_checked')
        self.assertEqual([s['state'] for s in observed['scopes']], ['unknown', 'producer_steps_succeeded'])
        report = audit_markdown({'integrations': [], 'c004_producer_steps': observed},
                                            lambda headers, rows: '')
        self.assertIn('独立照合は未実施', report)
        jobs[1]['steps'][1]['conclusion'] = 'skipped'
        self.assertEqual(collect_c004_producer_steps(snapshot, fetch)['scopes'][1]['state'],
                         'producer_steps_not_successful')


class HistoryInternTests(unittest.TestCase):
    def _sample_payload(self, week_count=9):
        shared_sha = 'a' * 40
        shared_url = 'https://github.com/myon-bioinformatics/Aoi/actions/runs/123456789'
        weeks = []
        for idx in range(week_count):
            weeks.append({
                'week': f'2026-W{45 + idx:02d}',
                'at': f'2026-11-{(idx % 28) + 1:02d}T00:00:00+00:00',
                'snapshot': {
                    'schema': 'fleet-snapshot/1',
                    'head_sha': shared_sha,
                    'url': shared_url,
                    'count': idx,
                    'ratio': idx / 10.0,
                    'ok': idx % 2 == 0,
                    'missing': None,
                    'notes': ['@0', '@@foo', '@notref'],
                    'records': [{'id': f'rec#{idx}', 'url': shared_url, 'sha': shared_sha}],
                },
            })
        return {
            'schema': 'integrated-operations/1',
            'built_at': '2026-12-27T00:00:00+00:00',
            'integrations': [],
            'history': {'schema': 'audit-history/1', 'weeks': weeks},
        }

    def test_lossless_roundtrip_for_9_and_13_weeks(self):
        from repo_cli import load_vendor_module
        from scripts.unified_operations import audit_markdown, read_audit_markdown

        md_mod = load_vendor_module('markdown')
        toon_mod = load_vendor_module('json_structure')
        for week_count in (9, 13):
            with self.subTest(weeks=week_count):
                payload = self._sample_payload(week_count)
                raw_toon = toon_mod.dump_toon(payload)
                doc = audit_markdown(payload, md_mod.table)
                blocks = [b['code'] for b in md_mod.extract_code_blocks(doc) if b['info'] == 'toon']
                self.assertEqual(len(blocks), 1)
                self.assertLess(len(blocks[0].encode('utf-8')), len(raw_toon.encode('utf-8')))
                encoded = toon_mod.parse_toon(blocks[0])
                self.assertEqual(encoded['history']['schema'], 'history-intern/1')
                restored = read_audit_markdown(doc)
                expected = json.loads(json.dumps(payload, ensure_ascii=False, allow_nan=False))
                self.assertEqual(restored, expected)
                for w_rest, w_exp in zip(restored['history']['weeks'], expected['history']['weeks']):
                    self.assertEqual(list(w_rest.keys()), list(w_exp.keys()))
                    self.assertEqual(list(w_rest['snapshot'].keys()), list(w_exp['snapshot'].keys()))
                    self.assertEqual(w_rest['snapshot']['notes'], ['@0', '@@foo', '@notref'])

    def test_empty_or_non_internable_history_passes_through(self):
        from repo_cli import load_vendor_module
        from scripts.unified_operations import audit_markdown, read_audit_markdown

        md_mod = load_vendor_module('markdown')
        for history in ({'weeks': []}, {'weeks': [{'week': '2026-W45', 'snapshot': {'x': 1}}]}):
            payload = {'schema': 'integrated-operations/1', 'integrations': [], 'history': history}
            self.assertEqual(read_audit_markdown(audit_markdown(payload, md_mod.table)), payload)

    def test_corrupt_history_intern_rejected(self):
        from repo_cli import load_vendor_module
        from scripts.unified_operations import read_audit_markdown

        toon_mod = load_vendor_module('json_structure')
        bad_histories = [
            {'schema': 'history-intern/1', 'strings': ['x' * 20], 'body': {'weeks': ['@999']}},
            {'schema': 'history-intern/1', 'strings': ['x' * 20], 'body': {'weeks': ['@abc']}},
            {'schema': 'history-intern/1', 'strings': ['x' * 20], 'body': {'weeks': ['@01']}},
            {'schema': 'history-intern/1', 'strings': ['x' * 20], 'body': {'weeks': ['@']}},
            {'schema': 'history-intern/1', 'strings': [123], 'body': {'weeks': []}},
            {'schema': 'history-intern/1', 'strings': ['x' * 20]},
            {'schema': 'history-intern/1', 'strings': ['x' * 20], 'body': []},
            {'schema': 'history-intern/1', 'strings': ['x' * 20], 'body': {'weeks': []}, 'extra': 1},
            {'schema': 'history-intern/1', 'strings': ['x' * 20],
             'body': {'schema': 'history-intern/1', 'strings': [], 'body': {}}},
        ]
        for bad in bad_histories:
            with self.subTest(bad=bad):
                payload = {'schema': 'integrated-operations/1', 'integrations': [], 'history': bad}
                doc = '```toon\n' + toon_mod.dump_toon(payload) + '\n```\n'
                with self.assertRaises(ValueError):
                    read_audit_markdown(doc)


