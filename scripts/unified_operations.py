"""Read-only Pages view from the existing audit/evidence producers. Python 3.12+."""
from __future__ import annotations
import json
import posixpath
import re
import subprocess
import sys
import tempfile
import datetime as dt
import importlib
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit


def collect_repository_counts(snapshot, fetch, *, map_repositories=map):
    """Count the REST inventories independently; partial reads stay unknown."""
    owner = snapshot.get('owner', 'myon-bioinformatics')
    integrations = {r['repository']: r for r in snapshot.get('integrations', [])}

    def observe(name):
        root = f'/repos/{owner}/{name}'
        row = {'repository': name, 'open_issues_count': None, 'get_issues': None,
               'issues': None, 'pull_requests': None, 'complete': False,
               'open_pr_numbers': None, 'pulls_complete': False,
               'checked': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
               'sources': []}
        if not integrations.get(name, {}).get('head_sha'):
            row['error'] = 'main SHA unavailable'
            return row
        try:
            metadata_count = fetch(root)['open_issues_count']
            row['sources'].append('https://api.github.com' + root)
        except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
            row['error'] = type(exc).__name__
            metadata_count = None
        inventories = {}
        for kind in ('issues', 'pulls'):
            try:
                items = []
                for page in range(1, 101):
                    path = f'{root}/{kind}?state=open&per_page=100&page={page}'
                    values = fetch(path)
                    if not isinstance(values, list):
                        raise ValueError('invalid REST inventory')
                    row['sources'].append('https://api.github.com' + path)
                    items.extend(values)
                    if len(values) < 100:
                        break
                else:
                    raise ValueError('REST inventory pagination incomplete')
                if len({v['number'] for v in items}) != len(items):
                    raise ValueError('REST inventory changed during pagination')
                if kind == 'pulls':
                    numbers = [v['number'] for v in items]
                    if any(type(n) is not int or n < 1 for n in numbers):
                        raise ValueError('invalid REST pull number')
                    row.update(open_pr_numbers=sorted(numbers), pulls_complete=True)
                inventories[kind] = items
            except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
                row['error'] = type(exc).__name__
        if metadata_count is not None and len(inventories) == 2:
            issues, pulls = inventories['issues'], inventories['pulls']
            row.update(open_issues_count=metadata_count, get_issues=len(issues),
                       issues=sum('pull_request' not in v for v in issues),
                       prs_in_issues=sum('pull_request' in v for v in issues),
                       pull_requests=len(pulls), complete=True)
        return row

    return list(map_repositories(observe, snapshot.get('repositories', [])))


def _pages(fetch, path, key=None):
    """Bounded REST pagination. A partial observation must not appear complete."""
    rows = []
    for page in range(1, 11):
        value = fetch(path + ('&' if '?' in path else '?') + f'per_page=100&page={page}')
        items = value[key] if key else value
        if not isinstance(items, list):
            raise ValueError('invalid collection')
        rows.extend(items)
        if len(items) < 100:
            if key and value.get('total_count', len(rows)) != len(rows):
                raise ValueError('partial collection')
            return rows
    raise ValueError('collection exceeds 1000 items')



def refresh_evidence(evidence, snapshot, fetch, *, map_repositories=map):
    """Refresh current records and the named migration; preserve older SHA evidence."""
    active = {r['id'] for r in snapshot['records']}
    migration = {f"{r['repository']}#{r['number']}": r for r in (snapshot.get('pswb_migration') or {}).get('rows', [])}
    records = {r['id']: r for r in evidence['records']}
    for ident, row in migration.items():
        if row.get('complete') is False:
            continue
        records.setdefault(ident, dict(id=ident, repository=row['repository'], number=row['number'],
                                       kind='pr', url=row['url'], title=row.get('title'), events=[]))
        records[ident].update(head_sha=row.get('head_sha'), main_sha=row.get('main_sha'),
                             github_state='open' if row.get('open') else 'closed', merged=row.get('merged'),
                             metadata_checked=row.get('checked_at'))
    # Each identity owns its record and events; retain serial reads and the
    # final head/state guard for that identity. Only independent records overlap.
    def observe(pair):
        ident, record = pair
        if ident not in active and ident not in migration:
            return
        if migration.get(ident, {}).get('complete') is False:
            return
        root = f"/repos/{snapshot['owner']}/{record['repository']}"
        number, at = record['number'], dt.datetime.now(dt.timezone.utc).isoformat()
        try:
            comments = _pages(fetch, f'{root}/issues/{number}/comments')
            events = [{'type': 'comment', 'id': c['id'], 'actor': c['user']['login'], 'at': c['updated_at'],
                       'text': c.get('body'), 'url': c['html_url'], 'source': 'Pages current REST comments'} for c in comments]
            coverage = {'checked_at': at, 'complete': True, 'count': len(comments)}
            if record['kind'] == 'pr':
                reviews = _pages(fetch, f'{root}/pulls/{number}/reviews')
                inline = _pages(fetch, f'{root}/pulls/{number}/comments')
                events += [{'type': 'review', 'id': r['id'], 'actor': r['user']['login'], 'at': r['submitted_at'],
                            'review_sha': r['commit_id'], 'state': r['state'], 'text': r.get('body'),
                            'url': r['html_url'], 'source': 'Pages current REST reviews'} for r in reviews]
                events += [{'type': 'comment', 'id': c['id'], 'head_sha': c['commit_id'], 'actor': c['user']['login'],
                            'at': c['updated_at'], 'text': c.get('body'), 'url': c['html_url'],
                            'source': 'Pages current REST inline comments'} for c in inline]
                runs = _pages(fetch, f"{root}/actions/runs?head_sha={record['head_sha']}", 'workflow_runs')
                latest = {}
                for run in runs:
                    key = (run['workflow_id'], run['event'])
                    if key not in latest or (run['id'], run['run_attempt']) > (latest[key]['id'], latest[key]['run_attempt']):
                        latest[key] = run
                for run in latest.values():
                    events.append({'type': 'ci', 'name': run['name'], 'head_sha': run['head_sha'], 'run_id': run['id'],
                                   'attempt': run['run_attempt'], 'workflow_id': run['workflow_id'], 'event': run['event'],
                                   'status': run['status'], 'conclusion': run['conclusion'], 'at': run['updated_at'],
                                   'url': run['html_url'], 'source': 'Pages current REST workflow runs'})
                    for job in _pages(fetch, f"{root}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", 'jobs'):
                        events.append({'type': 'job', 'name': job['name'], 'head_sha': run['head_sha'], 'run_id': run['id'],
                                       'attempt': run['run_attempt'], 'job_id': job['id'], 'status': job['status'],
                                       'conclusion': job['conclusion'], 'at': job.get('completed_at') or job.get('started_at'),
                                       'url': job['html_url'], 'source': 'Pages current REST attempt jobs'})
                final = fetch(f'{root}/pulls/{number}')
                if final['head']['sha'] != record['head_sha'] or final['state'] != record.get('github_state', 'open'):
                    raise ValueError('head/state moved')
                record['review_coverage'] = dict(coverage, count=len(reviews), head_sha=record['head_sha'])
                record['current_collection'] = {'head_sha': record['head_sha'], 'checked_at': at,
                                                'attempt_scope': '現headのworkflow/event最新run・最新attempt',
                                                'jobs_scope': '取得attemptのjobs全ページ（最大1000件）'}
            # Replace the current comment/review set. Keep historical execution evidence.
            for event in record['events']:
                if event['type'] in ('ci', 'job'):
                    event['historical'] = True
            record['events'] = [e for e in record['events'] if e['type'] not in ('comment', 'review')] + events
            record['comment_coverage'] = coverage
            record.pop('collection_error', None)
        except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
            record['collection_error'] = type(exc).__name__
            record.pop('current_collection', None)
            record.pop('comment_coverage', None)
            record.pop('review_coverage', None)
    # Drain all observations before handing the original-order records to rendering.
    list(map_repositories(observe, records.items()))
    evidence['records'] = list(records.values())
    return evidence


def collect_main_runs(snapshot, fetch, *, map_repositories=map):
    """Bounded read-only observations; old SHA and unavailable data stay explicit."""
    owner = snapshot.get('owner', 'myon-bioinformatics')

    def observe(integration):
        results, errors = [], []
        name, branch = integration['repository'], integration.get('branch')
        if not branch or not integration.get('head_sha'):
            errors.append({'repository': name, 'error': 'main SHA unavailable'})
            return results, errors
        full = f'{owner}/{name}'
        try:
            page = fetch(f"/repos/{full}/actions/runs?branch={quote(branch, safe='')}&per_page=30")
            latest = {}
            for run in page['workflow_runs']:
                key = (run['workflow_id'], run['event'])
                old = latest.get(key)
                if old is None or (run['run_number'], run['run_attempt']) > (old['run_number'], old['run_attempt']):
                    latest[key] = run
            observed_sha = fetch(f"/repos/{full}/git/ref/heads/{quote(branch, safe='')}")['object']['sha']
            stable = observed_sha == integration['head_sha']
            for run in latest.values():
                row = {'repository': name, 'run_id': run['id'], 'attempt': run['run_attempt'],
                       'name': run['name'], 'head_sha': run['head_sha'], 'main_sha': integration['head_sha'],
                       'current_main': stable and run['head_sha'] == integration['head_sha'],
                       'main_stable': stable, 'conclusion': run['conclusion'], 'status': run['status'],
                       'url': run['html_url'], 'at': run['updated_at'], 'event': run['event'], 'workflow_id': run['workflow_id'],
                       'checked': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
                       'bot': any(s in (run.get('actor', {}).get('login', '')+' '+run['name']).lower()
                                  for s in ('dependabot', 'copilot')), 'jobs': []}
                if row['current_main'] and run['conclusion'] in ('failure', 'timed_out', 'action_required'):
                    try:
                        jobs = fetch(f"/repos/{full}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100")
                        row['jobs_complete'] = jobs.get('total_count', 0) <= len(jobs['jobs'])
                        row['jobs'] = [{'id': j['id'], 'name': j['name'], 'url': j['html_url'],
                                        'conclusion': j['conclusion'],
                                        'failed_steps': [s['name'] for s in j.get('steps', [])
                                                         if s.get('conclusion') == 'failure']}
                                       for j in jobs['jobs']]
                    except (ValueError, KeyError, RuntimeError, OSError) as exc:
                        row['jobs_error'] = type(exc).__name__
                results.append(row)
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            errors.append({'repository': name, 'error': type(exc).__name__})
        return results, errors

    results, errors = [], []
    for rows, failed in map_repositories(observe, snapshot.get('integrations', [])):
        results.extend(rows)
        errors.extend(failed)
    return {'runs': results, 'errors': errors, 'scope': '各repoの既定ブランチ直近30 run内、workflow/eventの最新。失敗jobは現mainの最新attemptのみ。ログ本文・必須チェックは未取得。'}


def collect_c004_producer_steps(snapshot, fetch):
    """Observe Aoi's exact main-push job attempt, without downloading artifacts."""
    base = {'state': 'unknown', 'archive_verification': 'not_checked', 'scopes': []}
    if snapshot.get('owner') != 'myon-bioinformatics' or 'Aoi' not in snapshot.get('repositories', []):
        return dict(base, reason='outside_audit_scope')
    runs = [r for r in snapshot.get('main_workflows', {}).get('runs', [])
            if (r.get('repository'), r.get('workflow_id'), r.get('event')) == ('Aoi', 373831807, 'push')
            and r.get('current_main') is True and r.get('head_sha') == r.get('main_sha')]
    if len(runs) != 1:
        return dict(base, reason='unique_current_ci_not_observed')
    run = runs[0]
    head, run_id, attempt = (run.get(k) for k in ('head_sha', 'run_id', 'attempt'))
    if not _full_sha(head) or any(type(n) is not int or n < 1 for n in (run_id, attempt)):
        return dict(base, reason='invalid_run_identity')
    base.update(head_sha=head, run_id=run_id, attempt=attempt,
                url=f'https://github.com/myon-bioinformatics/Aoi/actions/runs/{run_id}/attempts/{attempt}')
    if run.get('status') != 'completed':
        return dict(base, reason='run_not_completed')
    root = '/repos/myon-bioinformatics/Aoi'
    try:
        page = fetch(f'{root}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100')
        jobs = page['jobs']
        if not isinstance(jobs, list) or page['total_count'] != len(jobs):
            return dict(base, reason='incomplete_jobs_listing')
        if fetch(f'{root}/git/ref/heads/main')['object']['sha'] != head:
            return dict(base, reason='main_changed')
        required = ('Run real offline C004 with the verified source set',
                    'Match required C004 cases and original receipts to this checkout',
                    'Preserve original C004 receipts and analysis even on test failure')
        for version in ('3.12', '3.15'):
            candidates = [j for j in jobs if j['name'] == f'C004 vacuum real integration (Python {version})']
            scope = {'python': version, 'state': 'unknown'}
            if len(candidates) == 1:
                job = candidates[0]
                jid = job.get('id')
                if (job.get('run_id'), job.get('run_attempt'), job.get('head_sha')) == (run_id, attempt, head) and type(jid) is int and jid > 0:
                    scope['job_url'] = f'https://github.com/myon-bioinformatics/Aoi/actions/runs/{run_id}/job/{jid}'
                    steps = [[s.get('conclusion') for s in job.get('steps', []) if s.get('name') == label]
                             for label in required]
                    if steps == [['success']] * len(required) and job.get('conclusion') == 'success':
                        scope['state'] = 'producer_steps_succeeded'
                    elif any(v in (['failure'], ['timed_out'], ['cancelled'], ['skipped']) for v in steps):
                        scope['state'] = 'producer_steps_not_successful'
            base['scopes'].append(scope)
    except (ValueError, KeyError, RuntimeError, OSError, TypeError):
        return dict(base, reason='producer_job_metadata_unavailable', scopes=[])
    return dict(base, state='observed')


def collect_subtree_publication(snapshot, observe):
    """Reuse the existing bounded schedule listing; do not discover runs again."""
    result = {'schema': 'fleet-subtree-publication/1', 'repository': 'myon-bioinformatics/Aoi',
              'scope': 'latest_visible_in_main_workflows', 'state': 'unverifiable'}
    if snapshot.get('owner') != 'myon-bioinformatics' or 'Aoi' not in snapshot.get('repositories', []):
        return dict(result, state='not_observed', reason='outside_audit_scope')
    rows = [r for r in snapshot.get('main_workflows', {}).get('runs', [])
            if (r.get('repository'), r.get('name'), r.get('event')) == ('Aoi', 'Shared tool lock', 'schedule')]
    if len(rows) != 1:
        return dict(result, reason='schedule_not_observed' if not rows else 'ambiguous_schedule')
    row = rows[0]
    head, run, attempt = (row.get(k) for k in ('head_sha', 'run_id', 'attempt'))
    result.update(head_sha=head, run_id=run, attempt=attempt, schedule_status=row.get('status'),
                  schedule_conclusion=row.get('conclusion'), snapshot_main_sha=row.get('main_sha'))
    if (not _full_sha(head) or type(run) is not int or run < 1 or type(attempt) is not int or attempt < 1):
        return dict(result, reason='invalid_schedule_identity')
    if row.get('status') != 'completed':
        return dict(result, state='pending', reason='schedule_not_completed')
    if row.get('conclusion') != 'success':
        return dict(result, reason='schedule_not_successful')
    try:
        report = observe(head, run, attempt)
    except (ValueError, KeyError, RuntimeError, OSError, TypeError):
        return dict(result, reason='publication_observation_error')
    if (not isinstance(report, dict) or any(report.get(k) != result[k] for k in
            ('schema', 'repository', 'head_sha', 'run_id', 'attempt'))
            or report.get('state') not in ('verified', 'not_published', 'unverifiable')):
        return dict(result, reason='publication_identity_mismatch')
    # The scheduled event head can be older than main by design. Distinguish
    # a historical verified publication from a later/moving main observation.
    return dict(result | report, snapshot_main_match=(report.get('current_sha') == row.get('main_sha')
                if _full_sha(report.get('current_sha')) and _full_sha(row.get('main_sha')) else None))


# Only these reviewed revisions supply executable code. The observed corpus
# revision is read as data and may advance independently.
CORPUS_TOOLS = {
    'Err-o-RoadRunner': '4e718ab0c5fe4f210a3d7bc8bc842526858d68ed',
    'ONTO': 'efc8fa92365d84f439645eda347de80da1d9cda6',
}
CORPUS_PATH = 'tests/fixtures/junit_corpus'
CORPUS_OWNER = 'myon-bioinformatics'


def _full_sha(value):
    return value if isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value) else None


def _public_checkout(directory, repository, sha, env):
    directory.mkdir()
    for args in (('init', '--quiet'), ('fetch', '--quiet', '--depth', '1', '--no-tags',
                  f'https://github.com/{CORPUS_OWNER}/{repository}.git', sha),
                 ('checkout', '--quiet', '--detach', sha)):
        subprocess.run(['git', '-C', directory, '-c', 'core.hooksPath=/dev/null',
                        '-c', 'credential.helper=', *args], env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=90, check=True)
    return directory


def collect_failure_evidence(snapshot):
    """Run the existing EoRR and ONTO CLIs. Publish references and findings only."""
    integrations = {r['repository']: r for r in snapshot.get('integrations', [])}
    source = integrations.get('Err-o-RoadRunner', {})
    revision = _full_sha(source.get('head_sha')) if source.get('branch') == 'main' else None
    result = {'status': 'not-observed', 'runs': {}, 'source_sha': revision}
    if (snapshot.get('owner', CORPUS_OWNER) != CORPUS_OWNER
            or 'Err-o-RoadRunner' not in snapshot.get('repositories', [])):
        return result
    if not revision:
        return dict(result, status='unavailable')
    from vendor_fleet_plan import clean_env

    env = clean_env()
    for name in ('GH_TOKEN', 'GITHUB_TOKEN'):
        env.pop(name, None)
    try:
        with tempfile.TemporaryDirectory(prefix='failure-evidence-') as tmp:
            root = Path(tmp)
            err = _public_checkout(root / 'errorr', 'Err-o-RoadRunner', CORPUS_TOOLS['Err-o-RoadRunner'], env)
            onto = _public_checkout(root / 'onto', 'ONTO', CORPUS_TOOLS['ONTO'], env)
            corpus = err if revision == CORPUS_TOOLS['Err-o-RoadRunner'] else _public_checkout(
                root / 'corpus', 'Err-o-RoadRunner', revision, env)
            data = corpus / CORPUS_PATH
            if data.resolve() != data or any(p.is_symlink() for p in data.rglob('*')):
                raise ValueError('unexpected symlink in the corpus')
            graph = subprocess.run([sys.executable, '-I', '-S', err / 'scripts/usage_graph.py',
                                    'case-graph', '--corpus', data],
                                   env=env, capture_output=True, check=True, timeout=60).stdout
            audit = subprocess.run([sys.executable, '-E', '-S', onto / 'onto_cli.py', 'audit-links', '-'],
                                   cwd=onto, env=env, input=graph, capture_output=True, timeout=60)
            if audit.returncode not in (0, 1):  # ONTO uses 1 for a successful audit with findings.
                raise ValueError('ONTO audit-links failed')
            public = {f'{CORPUS_OWNER}/{name}'.casefold() for name in snapshot['repositories']}
            return project_failure_evidence(json.loads(graph), json.loads(audit.stdout), revision, public)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        return dict(result, status='unavailable', error=type(exc).__name__)


def project_failure_evidence(graph, findings, revision, public):
    """Project existing graph links into navigable URLs grouped by repository and run."""
    if graph['schema'] != 'errorr-case-graph/v1' or not isinstance(findings, list):
        raise ValueError('invalid failure evidence input')
    root = f'https://github.com/{CORPUS_OWNER}/Err-o-RoadRunner/blob/{revision}/{CORPUS_PATH}/'
    nodes = {node['id']: node for node in graph['nodes']}
    cases, runs = {}, {}
    for node in nodes.values():
        if node['type'] != 'FailureCase' or node['repository'].casefold() not in public:
            continue
        repo, run_id = node['repository'], node['run_id']
        key = f'{repo.casefold()}:{run_id}'
        run = runs.setdefault(key, {'repository': repo, 'run_id': run_id,
                                   'url': f'https://github.com/{repo}/actions/runs/{run_id}', 'cases': []})
        attempt = node.get('run_attempt')
        case = {'id': node['id'], 'name': node['name'], 'historical': node.get('historical') is True,
                'attempt': attempt if type(attempt) is int and attempt > 0 else None,
                'head_sha': _full_sha(node.get('head_sha')), 'links': {}, 'findings': []}
        run['cases'].append(case)
        cases[node['id']] = case
    relations = {'has_junit': 'junit', 'has_triage': 'triage', 'has_assessment': 'assessment',
                 'records_missing': 'ledger'}
    ledgers = {edge['source']: nodes.get(edge['target'], {}) for edge in graph['edges']
               if edge['relation'] == 'documented_by'}
    for edge in graph['edges']:
        case = cases.get(edge['source'])
        role = relations.get(edge['relation'])
        if case is None or role is None:
            continue
        target = nodes.get(edge['target'])
        if target is None:
            continue
        if role == 'assessment':
            case['assessment'] = target['name']
        else:
            if role == 'ledger':
                target = ledgers.get(target['id'], {})
            if target.get('available') is True and target.get('path'):
                case['links'][role] = root + quote(target['path'])
    for finding in findings:
        for ident in dict.fromkeys((finding['source'], finding['target'])):
            case_id = ident if ident in cases else ident.rpartition(':')[0]
            case = cases.get(case_id)
            if case is not None:
                detail = {'kind': finding['kind'], 'relation': finding['relation']}
                if detail not in case['findings']:
                    case['findings'].append(detail)
    return {'status': 'available', 'source_sha': revision, 'runs': runs}


def _corpus_reference(snapshot, repository, run, *, current):
    run_id = run.get('run_id')
    if type(run_id) is str and run_id.isascii() and run_id.isdecimal():
        run_id = int(run_id)  # Older check events derived this ID from the Actions URL.
    if type(run_id) is not int or run_id < 1:
        return None
    repo = repository if '/' in repository else snapshot.get('owner', CORPUS_OWNER) + '/' + repository
    key = f'{repo.casefold()}:{run_id}'
    corpus = snapshot.get('ci_failure_evidence') or {}
    source = corpus.get('runs', {}).get(key)
    if source is None:
        return None
    attempt, head = run.get('attempt'), _full_sha(run.get('head_sha'))
    exact = [case['id'] for case in source['cases']
             if current and not case['historical'] and type(attempt) is int and attempt > 0 and head
             and case['attempt'] == attempt and case['head_sha'] == head]
    return {'key': key, 'exact_cases': exact}


def _pr_corpus_reference(snapshot, record, event):
    current = (event.get('type') == 'ci' and event.get('phase') != 'post_merge' and
               record.get('fresh') and record.get('github_state') == 'open' and
               not record.get('inventory_absent') and not event.get('historical') and
               event.get('head_sha') == record.get('head_sha') ==
               (record.get('current_collection') or {}).get('head_sha'))
    return _corpus_reference(snapshot, record['repository'], event, current=current)


def _export_corpus_references(snapshot, references):
    corpus = snapshot.get('ci_failure_evidence') or {}
    evidence, gaps = [], []
    for ref in references:
        source = corpus['runs'][ref['key']]
        exact = set(ref['exact_cases'])
        base = {'repository': source['repository'], 'run_id': source['run_id'],
                'source_sha': corpus['source_sha'], 'evidence_url': source['url']}
        links = [dict(case_id=case['id'], urls=case['links'], exact=case['id'] in exact)
                 for case in source['cases'] if case['links']]
        evidence.append(dict(base, kind='errorr-corpus-reference', references=links,
                             case_count=len(source['cases']), exact_case_count=len(exact),
                             scope='exact-run-attempt-sha' if exact else 'run-reference-only'))
        for kind in ('unavailable-endpoint', 'missing-endpoint', 'unlinked'):
            count = sum(any(g['kind'] == kind for g in case['findings']) for case in source['cases'])
            if count:
                gaps.append(dict(base, reason=kind, case_count=count, scope='corpus-link-audit'))
    return evidence, gaps


def collect_pages_inspections(snapshot, fetch):
    """Read report artifact metadata from observed main runs; no invented metrics."""
    owner = snapshot.get('owner', 'myon-bioinformatics')
    rows = []
    runs = snapshot.get('main_workflows', {}).get('runs', [])
    for name in snapshot.get('repositories', []):
        candidates = [r for r in runs if r['repository'] == name and 'pages' in r['name'].lower()]
        row = {'repository': name, 'status': '未取得', 'browser_status': '未検証'}
        if candidates:
            run = max(candidates, key=lambda r: (r['at'], r['run_id'], r['attempt']))
            row.update(run_id=run['run_id'], head_sha=run['head_sha'], current_main=run['current_main'],
                       url=run['url'], workflow_status=run['conclusion'])
            try:
                page = fetch(f"/repos/{owner}/{name}/actions/runs/{run['run_id']}/artifacts?per_page=100")
                reports = [a for a in page['artifacts'] if a['name'].startswith('pages-inspection-') and not a['expired']]
                if reports:
                    latest = max(reports, key=lambda a: a['id'])
                    row.update(status='報告Artifactあり・内容未取得', report_id=latest['id'],
                               report_url=f"{run['url']}/artifacts/{latest['id']}")
                elif page.get('total_count', 0) > len(page['artifacts']):
                    row['status'] = '一覧不完全'
                else:
                    row['status'] = '報告Artifactなし'
            except (ValueError, KeyError, RuntimeError, OSError):
                row['status'] = '取得不能'
        rows.append(row)
    return rows


def snapshot_comparison(snapshot, previous):
    """Compare consecutive published observations; absence is never a closure."""
    result = {'available': previous is not None, 'previous_at': (previous or {}).get('generated_at'),
              'current_at': snapshot['generated_at'], 'added': [], 'changed': [], 'absent': [],
              'counts': []}
    if previous is None:
        return result
    public = set(snapshot.get('repositories', []))
    if not public:  # A scoped fixture may only declare its records.
        public = {r['repository'] for r in snapshot['records'] if 'repository' in r}
    fields = ('title', 'head_sha', 'main_sha', 'base_sha', 'base_ref', 'draft', 'mergeable',
              'ci', 'github_state', 'review')
    def inventory(value):
        mains = {i['repository']: i.get('head_sha') for i in value.get('integrations', [])
                 if i.get('branch') == 'main'}
        return {r['id']: dict(r, github_state=r.get('github_state', 'open'),
                              main_sha=mains.get(r['repository']))
                for r in value['records'] if r.get('repository') in public}
    before, current = inventory(previous), inventory(snapshot)
    for key, record in current.items():
        identity = {k: record.get(k) for k in ('id', 'repository', 'number', 'kind', 'title', 'url')}
        if key not in before:
            result['added'].append(identity)
            continue
        changes = {f: {'before': before[key].get(f), 'after': record.get(f)}
                   for f in fields if before[key].get(f) != record.get(f)}
        if changes:
            result['changed'].append(dict(identity, changes=changes))
    result['absent'] = [{k: r.get(k) for k in ('id', 'repository', 'number', 'kind', 'title', 'url')}
                        for key, r in before.items() if key not in current]
    old_counts = {c['repository']: c for c in previous.get('repository_counts', [])}
    for c in snapshot.get('repository_counts', []):
        if c['repository'] not in public:
            continue
        old = old_counts.get(c['repository'], {})
        changes = {k: {'before': old.get(k), 'after': c.get(k)}
                   for k in ('open_issues_count', 'get_issues', 'issues', 'pull_requests')
                   if old.get(k) != c.get(k)}
        if changes:
            result['counts'].append({'repository': c['repository'], 'changes': changes})
    result['open_prs'] = {'before': sum(r.get('kind') == 'pr' for r in before.values()),
                         'after': sum(r.get('kind') == 'pr' for r in current.values())}
    return result


def collect_transfer_registry(snapshot, fetch):
    """Read OTL's ledger at the observed public main SHA; keep archived-source references."""
    import base64
    import re
    source = next((r for r in snapshot.get('integrations', [])
                   if r['repository'] == 'OnTautoLogy' and r.get('branch') == 'main'), {})
    ref = source.get('head_sha')
    result = {'status': '未取得', 'source_repository': 'myon-bioinformatics/OnTautoLogy',
              'source_sha': ref, 'path': 'examples/flutter-absorption.json'}
    if not isinstance(ref, str) or not re.fullmatch('[0-9a-f]{40}', ref):
        return dict(result, error='observed OTL main SHA unavailable')
    try:
        value = fetch(f"/repos/myon-bioinformatics/OnTautoLogy/contents/{result['path']}?ref={ref}")
        document = json.loads(base64.b64decode(value['content']))
        if document.get('schema') != 'integration-audit/3' or not isinstance(document.get('transfers'), list):
            raise ValueError('invalid OTL transfer ledger')
        return dict(result, status='取得済み', source_blob=value.get('sha'), document=document)
    except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
        return dict(result, error=type(exc).__name__)


def ontology_export(snapshot, records, dependencies, repository_counts=None):
    """Existing observations -> OnTautoLogy integration-audit/3, without network or graph code.

    Only GitHub observation fields are exported. Browser-local completion is not merge evidence.
    Missing SHA/attempt stays unknown; all uninterpreted facts remain in source_record.
    """
    owner = snapshot.get('owner', 'myon-bioinformatics')
    current = {r['id'] for r in snapshot['records']}
    mains = {r['repository']: r.get('head_sha') for r in snapshot.get('integrations', [])
             if r.get('branch') == 'main'}
    sha = _full_sha
    def reference(value):
        if value.startswith('https://github.com/'):
            match = re.fullmatch(r'https://github.com/([^/]+/[^/]+)/pull/([1-9][0-9]*)', value)
            return f'{match[1]}#{match[2]}' if match else None
        if re.fullmatch(r'(?:[^/#]+/)?[^/#]+#[1-9][0-9]*', value):
            return value if '/' in value else owner + '/' + value
        return None
    result = []
    for r in records:
        if r['id'] not in current or r.get('kind') != 'pr':
            continue
        repo = r['repository'] if '/' in r['repository'] else owner + '/' + r['repository']
        gaps = [{'reason': 'required checks・生成物バイト・main包含・全attemptは未検証'}]
        runs, refs = {}, {}
        jobs = [e for e in r.get('events', []) if e.get('type') == 'job']
        for e in r.get('events', []):
            if e.get('type') != 'ci':
                continue
            ref = _pr_corpus_reference(snapshot, r, e)
            if ref and (ref['key'] not in refs or ref['exact_cases']):
                refs[ref['key']] = ref
            ident, attempt = e.get('run_id'), e.get('attempt')
            if not isinstance(ident, int) or isinstance(ident, bool) or ident < 1:
                gaps.append({'reason': 'run ID未取得。check-runをActionsRunへ推測変換しない'})
                continue
            if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
                attempt = None
            key = (ident, attempt)
            run = {'id': ident, 'run_attempt': attempt, 'head_sha': sha(e.get('head_sha')),
                   **{k: e.get(k) for k in ('name', 'workflow_id', 'event', 'status', 'conclusion')},
                   'historical': e.get('historical'), 'jobs': []}
            if key in runs and runs[key] != run:
                gaps.append({'reason': '同じrun/attemptの観測差あり。原文source_recordを確認'})
                continue
            runs[key] = run
            for job in jobs:
                jid = job.get('job_id')
                if (job.get('run_id'), job.get('attempt')) != key:
                    continue
                if job.get('head_sha') != e.get('head_sha') or not sha(job.get('head_sha')):
                    gaps.append({'reason': 'job対象SHA不一致・未取得。runへ結合しない'})
                    continue
                if isinstance(jid, int) and not isinstance(jid, bool) and jid > 0:
                    run['jobs'].append({'id': jid, 'html_url': job.get('url'),
                                        **{k: job.get(k) for k in ('name', 'status', 'conclusion')}})
        state = r.get('state') if r.get('state') in ('調査中', '着手中', '完了', '保留', 'ブロッカー') else '調査中'
        if r.get('mergeable') is False:
            state = 'ブロッカー'
        elif r.get('draft'):
            state = '保留'
        deps = []
        for value in dependencies.get(r['id'], []):
            target = reference(value)
            if target:
                deps.append(target)
            else:
                gaps.append({'reason': 'PR以外の依存は親計画で確認', 'dependency': value})
        files = r.get('changed_files') if r.get('files_head') == r.get('head_sha') else None
        if files is None and r.get('files_head') == r.get('head_sha'):
            files = r.get('files')
        if isinstance(files, list) and all(isinstance(f, dict) and isinstance(f.get('filename'), str) for f in files):
            files = [f['filename'] for f in files]
        if not isinstance(files, list) or any(not isinstance(f, str) for f in files):
            files = None
        if files is None:
            gaps.append({'reason': '現headに対応する変更ファイル未取得'})
        corpus_refs, corpus_gaps = _export_corpus_references(snapshot, refs.values())
        row = {'repository': repo, 'number': r['number'], 'title': r.get('title'), 'url': r.get('url'),
               'state': state, 'github_state': r.get('github_state'), 'merged': r.get('merged'),
               'merged_at': r.get('merged_at'), 'merge_commit_sha': r.get('merge_sha') or r.get('merge_commit_sha'),
               'head_ref': r.get('head_ref'), 'mergeable': r.get('mergeable'), 'draft': r.get('draft'),
               'head_sha': sha(r.get('head_sha')), 'base_sha': sha(r.get('base_sha')), 'base': r.get('base_ref'),
               'main_sha': sha(mains.get(r['repository'])), 'contained_in_main': r.get('contained_in_main'),
               'files': files, 'dependencies': deps, 'runs': list(runs.values()),
               'reviews': [dict(e) for e in r.get('events', []) if e.get('type') == 'review'],
               'issues': [{'url': i.get('url'), 'title': i.get('title'), 'relation_basis': 'same repository only'}
                          for i in records if i['id'] in current and i.get('kind') == 'issue' and i['repository'] == r['repository']],
               'pins': [], 'artifacts': [], 'evidence': corpus_refs, 'gaps': gaps + corpus_gaps,
               'tasks': [], 'completion_records': [], 'source_record': r}
        for p in snapshot.get('vendor_pins', []):
            if (p.get('repository') == r['repository'] and sha(p.get('commit'))
                    and isinstance(p.get('source_repository'), str) and p['source_repository'].count('/') == 1):
                row['pins'].append({'repository': p['source_repository'], 'sha': p['commit'],
                                    'path': p.get('destination'), 'source': p})
        result.append(row)
    inventory = []
    workflows = snapshot.get('main_workflows', {}).get('runs', [])
    names = set(snapshot.get('repositories', [])) | {r['repository'] for r in snapshot.get('integrations', [])}
    corpus_gaps_by_repo = {}
    for key, run in (snapshot.get('ci_failure_evidence') or {}).get('runs', {}).items():
        if any(case['findings'] for case in run['cases']):
            corpus_gaps_by_repo.setdefault(run['repository'].casefold(), {})[key] = {'key': key, 'exact_cases': []}
    for name in sorted(names):
        repo = name if '/' in name else owner + '/' + name
        main = sha(mains.get(name))
        runs = []
        refs = corpus_gaps_by_repo.get(repo.casefold(), {}).copy()
        for w in workflows:
            if w['repository'] != name or not w.get('current_main') or not main or w.get('head_sha') != main:
                continue
            ref = _corpus_reference(snapshot, name, w, current=True)
            if ref:
                refs[ref['key']] = ref
            runs.append({'id': w['run_id'], 'run_attempt': w.get('attempt'), 'head_sha': sha(w.get('head_sha')),
                         'name': w.get('name'), 'workflow_id': w.get('workflow_id'), 'event': w.get('event'),
                         'status': w.get('status'), 'conclusion': w.get('conclusion'), 'html_url': w.get('url'),
                         'jobs': [dict(id=j['id'], name=j.get('name'), conclusion=j.get('conclusion'),
                                       html_url=j.get('url')) for j in w.get('jobs', [])]})
        pins = [dict(repository=p['source_repository'], commit=p['commit'], destination=p.get('destination'))
                for p in snapshot.get('vendor_pins', []) if p.get('repository') == name and sha(p.get('commit'))
                and isinstance(p.get('source_repository'), str) and p['source_repository'].count('/') == 1]
        corpus_refs, corpus_gaps = _export_corpus_references(snapshot, refs.values())
        inventory.append({'repo': repo,
                          'main': main, 'main_runs': runs, 'pin_records': pins,
                          'issues': [dict(number=r['number'], title=r.get('title'), url=r.get('url'))
                                     for r in records if r['id'] in current and r.get('kind') == 'issue' and r['repository'] == name],
                          'state': 'ブロッカー' if any(w['conclusion'] in ('failure','timed_out','action_required','startup_failure') for w in runs) else '調査中',
                          'source_url': 'https://github.com/' + (name if '/' in name else owner + '/' + name),
                          'evidence': corpus_refs,
                          'gaps': ['main runは既存の取得範囲。jobは取得済みのみ。artifacts・required checks・コピー内容は未検証'] + corpus_gaps})
    registry = snapshot.get('transfer_registry', {})
    ledger = registry.get('document', {}) if registry.get('status') == '取得済み' else {}
    export = {'schema': 'integration-audit/3', 'captured_at': snapshot['generated_at'], 'records': result, 'inventory': inventory,
            'transfers': ledger.get('transfers', []),
            'transfer_scope': dict(ledger.get('transfer_scope', {}), registry_status=registry.get('status', '未取得'),
                                   registry_sha=registry.get('source_sha'), recorded_at=ledger.get('captured_at')),
            'coverage': {'source': 'existing parent audit/evidence observations',
                         'mutations': False, 'completion_scope': 'no inferred completion',
                         'uninterpreted': 'source_record retains original fields; absence is not closure'}}
    if repository_counts is not None:
        open_inventory = []
        for row in repository_counts:
            numbers = row.get('open_pr_numbers')
            complete = (row.get('pulls_complete') is True and isinstance(numbers, list)
                        and all(type(n) is int and n > 0 for n in numbers)
                        and len(numbers) == len(set(numbers)))
            repo = row['repository']
            open_inventory.append({'repository': repo if '/' in repo else owner + '/' + repo,
                              'checked_at': row.get('checked'), 'complete': complete,
                              'open_pr_numbers': list(numbers) if complete else None})
        export['open_pr_inventory'] = open_inventory
    return export


def integration_receipt_observations(integrations, workflows):
    """Join exact producer receipt identities to already collected CI metadata.

    A matching run is not an assertion result. Missing attempts, old heads,
    ambiguous rows and bounded absent runs never become successful checks.
    """
    indexed = {}
    for run in workflows.get('runs', []):
        indexed.setdefault((run.get('repository'), run.get('run_id'), run.get('attempt')), []).append(run)
    result = []
    for integration in integrations:
        row = dict(integration)
        if 'evidence' not in row:
            result.append(row)
            continue
        row['evidence'] = []
        for source in integration.get('evidence') or []:
            record = dict(source)
            receipt = record.get('receipt')
            if receipt is not None:
                run_id, attempt = receipt.get('run_id'), receipt.get('attempt')
                candidates = indexed.get((row['repository'], run_id, attempt), [])
                match = {'state': 'unknown', 'reason': 'run/attempt未取得', 'run': None}
                if type(run_id) is int and type(attempt) is int:
                    if len(candidates) != 1:
                        match['reason'] = '取得範囲外・未取得または重複'
                    else:
                        run = candidates[0]
                        match['run'] = {k: run.get(k) for k in ('run_id', 'attempt', 'head_sha', 'status', 'conclusion', 'url', 'checked')}
                        if not _full_sha(run.get('head_sha')):
                            match['reason'] = 'CI対象SHA未取得'
                        elif run['head_sha'] != record['sha']:
                            match.update(state='different', reason='CI対象SHA不一致')
                        elif not record.get('current') or not run.get('current_main'):
                            match.update(state='historical', reason='同一run/attempt/SHA・旧または未確定main')
                        else:
                            match.update(state='match', reason='同一run/attempt/SHA（CI結論のみ）')
                record['ci_observation'] = match
                # Compare identity fields only; numerics, contents and scope semantics
                # belong to the producer's verified checks.
                def relation(a, b):
                    return 'unknown' if a is None or b is None else 'match' if a == b else 'different'
                artifact_run, artifact_attempt = receipt.get('artifact_run_id'), receipt.get('artifact_attempt')
                record['artifact_identity'] = {
                    'sha': relation(record['sha'], receipt.get('artifact_source_sha')),
                    'scope': relation(receipt.get('scope'), receipt.get('artifact_scope')),
                    'run': ('different' if relation(run_id, artifact_run) == 'different' else
                            relation(attempt, artifact_attempt) if relation(run_id, artifact_run) == 'match' else 'unknown'),
                }
            row['evidence'].append(record)
        result.append(row)
    return result


def view_data(snapshot, evidence, history, operations, previous=None):
    records = evidence.get('records', [])
    current = {r['id'] for r in snapshot['records']}
    observations = {r['id']: r for r in snapshot['records']}
    normalized = []
    for value in records:
        record = dict(value)
        source = observations.get(record['id'])
        if source:
            record['depends_on'] = source.get('depends_on', [])
            record['source_observation'] = source
            if source.get('head_sha') == record.get('head_sha'):
                for field in ('changed_files', 'files_head', 'files_checked', 'state', 'ci'):
                    if field in source:
                        record[field] = source[field]
        record['inventory_absent'] = record['id'] not in current
        record['fresh'] = record['id'] in current
        normalized.append(record)
    # Closed migration PRs belong to the same identity and timeline as the audit.
    # They remain visible without resurrecting absent open PRs in the active plan.
    migration = snapshot.get('pswb_migration')
    by_id = {r['id']: r for r in normalized}
    for row in (migration or {}).get('rows', []):
        key = f"{row['repository']}#{row['number']}"
        record = by_id.get(key)
        if record is None:
            record = {'id': key, 'repository': row['repository'], 'number': row['number'],
                      'kind': 'pr', 'title': row.get('title') or 'PSWB旧モジュール移行',
                      'url': row['url'], 'events': [], 'inventory_absent': True, 'fresh': False}
            normalized.append(record)
            by_id[key] = record
        record['migration'] = row
        if row.get('complete') is False:
            continue  # Failed refresh cannot promote partial metadata to current evidence.
        for field in ('head_sha', 'base_sha', 'main_sha', 'merged', 'merged_at', 'merge_sha', 'draft', 'mergeable'):
            if field in row:
                record[field] = row[field]
        if 'open' in row:
            record['github_state'] = 'open' if row['open'] else 'closed'
        record['metadata_checked'] = row['checked_at']
        events = record['events'] = [dict(e) for e in record['events']]
        for event in events:
            if event.get('type') == 'ci' and event.get('source') != 'Pages current REST workflow runs':
                event['historical'] = True
        for phase, observation in row.get('runs', {}).items():
            for run in observation.get('runs', []):
                if phase == 'head' and any(e.get('type') == 'ci' and not e.get('historical') and
                                          e.get('run_id') == run['id'] and e.get('attempt') == run['run_attempt'] for e in events):
                    continue
                events.append({'type': 'ci' if phase == 'head' else 'post_merge' if phase == 'merge' else 'main_ci',
                               'name': run['name'], 'head_sha': run['head_sha'], 'run_id': run['id'],
                               'attempt': run['run_attempt'], 'workflow_id': run['workflow_id'],
                               'event': run['event'], 'status': run['status'], 'conclusion': run['conclusion'],
                               'url': run['html_url'], 'at': None, 'observed_at': row['checked_at'],
                               'source': 'PSWB migration / exact SHA run observation'})
    active = [r for r in normalized if r.get('kind') == 'pr' and r.get('github_state') == 'open'
              and not r['inventory_absent']]
    graph = {r['id']: set(r.get('depends_on', [])) for r in active}
    for r in active:
        for other in active:
            if (r['id'] != other['id'] and r['repository'] == other['repository']
                    and r.get('base_ref') and r.get('base_ref') == other.get('head_ref')):
                graph[r['id']].add(other['id'])
    # Reuse the parent's existing TopologicalSorter contract, including missing/cycle propagation.
    from ci_status import dependency_plan
    plan = dependency_plan([dict(r, depends_on=sorted(graph[r['id']])) for r in active])
    main_workflows = snapshot.get('main_workflows', {'runs': [], 'errors': [], 'scope': '未取得'})
    main_workflows = dict(main_workflows, runs=[
        dict(w, corpus_ref=_corpus_reference(snapshot, w['repository'], w, current=w.get('current_main') is True))
        for w in main_workflows['runs']])
    for record in normalized:
        events = []
        for event in record['events']:
            ref = (_pr_corpus_reference(snapshot, record, event)
                   if event.get('type') in ('ci', 'post_merge', 'main_ci') else None)
            events.append(dict(event, corpus_ref=ref) if ref else event)
        record['events'] = events
    counts = [dict(c, fresh=c.get('complete', False)) for c in evidence.get('repository_counts', [])]
    changes = [{'id': c['id'], 'change': key, 'before': value.get('before'), 'after': value.get('after')}
               for c in evidence.get('changes', []) for key, value in c.get('changes', {}).items()]
    parent = next((r for r in snapshot.get('integrations', [])
                   if r['repository'] == snapshot.get('owner')), {})
    return {'schema': 'integrated-operations/1', 'built_at': snapshot['generated_at'],
            'coverage': '🔄 ビルド時の監査値。⚠️ コメント・全attempt・必須CI：取得範囲のみ。',
            'records': normalized, 'counts': counts, 'changes': changes,
            'comparison': snapshot_comparison(snapshot, previous),
            'pins': snapshot.get('vendor_pins', []), 'conventions': snapshot.get('conventions', []),
            'fleet': snapshot.get('fleet', {}), 'history': history, 'operations': operations,
            'pages_inspections': snapshot.get('pages_inspections', []),
            'pages_links': snapshot.get('pages_links'),
            'main_workflows': main_workflows,
            'subtree_publication': snapshot.get('subtree_publication'),
            'c004_producer_steps': snapshot.get('c004_producer_steps'),
            'ci_failure_evidence': snapshot.get('ci_failure_evidence'),
            'pswb_migration': migration, 'integrations': integration_receipt_observations(snapshot.get('integrations', []), main_workflows),
            'transfer_registry': snapshot.get('transfer_registry', {'status':'未取得'}),
            'catalog': snapshot.get('catalog_observation', {'status': '未取得'}),
            'plan': plan,
            'aoi_integration': ontology_export(snapshot, normalized, plan['edges'], evidence.get('repository_counts')),
            'source': {'parent_main': parent.get('head_sha') or '', 'kind': 'Pages audit build'}}


def _read_toon(path):
    """📜 One hand-edited TOON original in site/ui, read through the parent's pinned json_structure."""
    from repo_cli import load_vendor_module
    return load_vendor_module('json_structure').parse_toon(Path(path).read_bytes())


def load_development_tasks(path):
    """Validate a public, manually updated task summary; never query private automation state."""
    document = _read_toon(path)
    if not isinstance(document, dict) or document.get('schema') != 'development-tasks/1':
        raise ValueError('invalid public development task schema')
    capacity = document.get('capacity')
    if not isinstance(capacity, dict) or any(type(capacity.get(k)) is not int for k in ('active', 'limit')):
        raise ValueError('invalid task capacity')
    if not 0 <= capacity['active'] <= capacity['limit'] <= 100:
        raise ValueError('invalid task counts')
    if not isinstance(document.get('captured_at'), str) or not document['captured_at']:
        raise ValueError('missing snapshot timestamp')
    if not isinstance(document.get('tasks'), list) or not isinstance(document.get('pr_tracking'), list):
        raise ValueError('missing development task lists')
    ids = set()
    for task in document['tasks']:
        if not isinstance(task, dict) or not all(isinstance(task.get(k), str) and task[k] for k in ('id', 'title', 'schedule', 'state')):
            raise ValueError('invalid public task row')
        if task['id'] in ids or task['state'] not in ('調査中', '着手中', '完了', '保留', 'ブロッカー'):
            raise ValueError('duplicate task identity or invalid state')
        if not isinstance(task.get('merged_from', []), list) or not all(isinstance(x, str) for x in task['merged_from']):
            raise ValueError('invalid merged task list')
        ids.add(task['id'])
    for pr in document['pr_tracking']:
        if not isinstance(pr, dict) or not all(isinstance(pr.get(k), str) for k in ('repository', 'url', 'state', 'next')):
            raise ValueError('invalid PR task row')
        if type(pr.get('number')) is not int or pr['number'] < 1:
            raise ValueError('invalid PR number')
        expected_url = f"https://github.com/myon-bioinformatics/{pr['repository']}/pull/{pr['number']}"
        if pr['url'] != expected_url or pr['state'] not in ('調査中', '着手中', '完了', '保留', 'ブロッカー'):
            raise ValueError('invalid PR link or state')
    return document


# --- 🛰️ The dashboard (index.html) ---------------------------------------------------------------------------------------------
# Drawn here at build time from PySaiyanWeBoo parts: views_html (one page, a view per #name), records boards (🔎 filters, 🏷️ facets,
# 📍 states and ➡️ next actions kept in the browser, ↓↑ JSON) and code blocks. The page has no script of its own: pswb-records.js and
# views.js move it. The verdicts (summarize, open_membership, repo_overview) are Python, so tests read them without a browser.

def _number(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return float('nan')


def summarize(r):
    """🔎 One record's verdict: the latest run of each workflow on its current head, the reviews, the gaps, the flags and the priority (0 first)."""
    events = r.get('events') or []
    latest = {}
    for e in events:
        if e.get('type') != 'ci' or e.get('historical') or not e.get('head_sha') or e.get('head_sha') != r.get('head_sha'):
            continue
        key = (e.get('workflow_id') or e.get('name'), e.get('event') or '')
        old = latest.get(key)
        run = _number(e.get('run_number') or e.get('run_id'))
        if old is None or run > _number(old.get('run_number') or old.get('run_id')) or (
                run == _number(old.get('run_number') or old.get('run_id')) and _number(e.get('attempt')) > _number(old.get('attempt'))):
            latest[key] = e
    effective = list(latest.values())
    failed = [e for e in effective if e.get('conclusion') in ('failure', 'timed_out', 'cancelled', 'action_required', 'startup_failure')]
    reviews = {}
    for e in sorted((e for e in events if e.get('type') == 'review' and e.get('state') in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED')),
                    key=lambda e: e.get('at') or '', reverse=True):
        reviews.setdefault(e.get('actor'), e)
    approved = any(e.get('state') == 'APPROVED' and e.get('review_sha') == r.get('head_sha') for e in reviews.values())
    changes_requested = any(e.get('state') == 'CHANGES_REQUESTED' for e in reviews.values())
    gaps = [name for name, missing in (('status sync', not r.get('metadata_checked')), ('コメント網羅', not r.get('comment_coverage'))) if missing]
    if r.get('kind') == 'pr':
        coverage, collection = r.get('review_coverage'), r.get('current_collection')
        head = lambda part: part.get('head_sha') if isinstance(part, dict) else None
        gaps += [name for name, missing in (
            ('現head CI', not effective),
            ('レビュー網羅', not coverage or bool(head(coverage)) and head(coverage) != r.get('head_sha')),
            ('required checks', not r.get('required_checks_verified')), ('期待SHA', not r.get('expected_sha')), ('main SHA', not r.get('main_sha')),
            ('run/attempt/job再取得', not collection or bool(head(collection)) and head(collection) != r.get('head_sha')))
            if missing]
    is_open = r.get('github_state') == 'open' and not r.get('inventory_absent')
    review = r.get('review') if isinstance(r.get('review'), (int, float)) and not isinstance(r.get('review'), bool) else 0
    flags = []
    if is_open:
        flags += [name for name, on in (
            ('CI失敗', failed), ('競合', r.get('mergeable') is False), ('未解決レビュー', review > 0 or changes_requested),
            ('証跡不足', gaps or bool(r.get('expected_sha')) and r.get('expected_sha') != r.get('head_sha')),
            ('承認待ち', r.get('kind') == 'pr' and r.get('approval_required') is True and not approved), ('未クローズPR', r.get('kind') == 'pr')) if on]
    if (r.get('migration') or {}).get('state') == 'ブロッカー':
        flags.append('統合ブロッカー')
    priority = 0 if {'CI失敗', '競合', '未解決レビュー', '統合ブロッカー'} & set(flags) else 1 if '証跡不足' in flags else 2 if is_open else 3
    ci = ('失敗' if failed else '実行中' if any(e.get('status') != 'completed' for e in effective)
          else '成功（観測分）' if effective and all(e.get('conclusion') == 'success' for e in effective) else 'skip等を含む' if effective else '未確認')
    after = ('失敗jobとheadを照合' if failed else '重複ファイルと依存順を確認' if r.get('mergeable') is False
             else 'レビュー対象SHAと未解決内容を確認' if review > 0 or changes_requested else '不足証跡を収集' if gaps
             else '現headのレビューを確認' if not approved and r.get('kind') == 'pr' else '状態とclosureを再確認')
    return {'open': is_open, 'approved': approved, 'changes_requested': changes_requested, 'gaps': gaps, 'flags': flags,
            'priority': priority, 'ci': ci, 'effective': effective, 'next': after}


def open_membership(snap):
    """🔀 The open PRs of the OnTautoLogy snapshot: ``count`` only when every repository's open-PR list was read whole (else None)."""
    records = snap.get('records') or []
    raw = snap.get('open_pr_inventory')
    rows = [r for r in raw if isinstance(r, dict) and isinstance(r.get('repository'), str)] if isinstance(raw, list) else []
    scope = dict.fromkeys([*(r.get('repo') for r in snap.get('inventory') or []), *(r.get('repository') for r in records), *(r['repository'] for r in rows)])

    def valid(row):
        numbers = row.get('open_pr_numbers')
        return (row.get('complete') is True and isinstance(numbers, list) and len(set(numbers)) == len(numbers)
                and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in numbers))
    observed = {}
    for r in rows:
        observed[r['repository']] = None if r['repository'] in observed else r
    total, complete, found = 0, bool(scope) and isinstance(raw, list) and len(rows) == len(raw), []
    for repo in scope:
        row = observed.get(repo)
        if not row or not valid(row):
            complete = False
            continue
        total += len(row['open_pr_numbers'])
        for number in row['open_pr_numbers']:
            found.append(next((r for r in records if r.get('repository') == repo and r.get('number') == number), None) or {
                'repository': repo, 'number': number, 'url': f'https://github.com/{repo}/pull/{number}', 'state': '調査中', 'runs': [],
                'files': None, 'dependencies': [], 'gaps': [{'reason': '証跡未取得'}], 'detail_missing': True})
    return {'count': total if complete else None, 'open': found}


def repo_overview(counts, runs):
    """▥ One row per repository: open PRs, pure Issues and the latest run on its current main (failures first)."""
    latest = {}
    for r in runs or []:
        if isinstance(r, dict) and r.get('current_main') is True and isinstance(r.get('repository'), str):
            old = latest.get(r['repository'])
            if old is None or str(r.get('at') or r.get('checked') or '') > str(old.get('at') or old.get('checked') or ''):
                latest[r['repository']] = r

    def label(r):
        conclusion = r.get('conclusion')
        return ('失敗' if conclusion in ('failure', 'timed_out', 'action_required', 'startup_failure') else '実行中' if r.get('status') != 'completed' or conclusion is None
                else {'success': '成功', 'cancelled': '取消', 'skipped': 'スキップ'}.get(conclusion, '不明'))

    def pulls(c):
        n, ids = c.get('pull_requests'), c.get('open_pr_numbers')
        if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
            return n
        ok = c.get('pulls_complete') is True and isinstance(ids, list) and len(set(ids)) == len(ids) and all(isinstance(i, int) and i > 0 for i in ids)
        return len(ids) if ok else None
    rows = []
    for c in counts or []:
        run = latest.get(c.get('repository'))
        rows.append({'repository': c.get('repository'), 'pull_requests': pulls(c), 'issues': c.get('issues'), 'open_issues_count': c.get('open_issues_count'),
                     'complete': c.get('complete') is True, 'checked': c.get('checked') or '',
                     'main_ci': {'label': label(run), 'name': run.get('name') or '', 'url': run.get('url') or '', 'at': run.get('at') or run.get('checked') or ''} if run else None})
    rows.sort(key=lambda r: (not (r['main_ci'] and r['main_ci']['label'] == '失敗'), str(r['repository']).lower()))

    def metric(key):
        known = [r[key] for r in rows if r[key] is not None]
        return (sum(known) if known else None), len(known)
    (pull_requests, pull_repos), (issues, issue_repos) = metric('pull_requests'), metric('issues')
    return {'totals': {'repositories': len(rows), 'pull_requests': pull_requests, 'issues': issues,
                       'main_failed': sum(1 for r in rows if r['main_ci'] and r['main_ci']['label'] == '失敗')},
            'coverage': {'pull_requests': pull_repos, 'issues': issue_repos}, 'rows': rows}


def _when(value):
    """🕒 An ISO time in JST (未取得 without one)."""
    if not value:
        return '未取得'
    try:
        at = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return str(value)
    return (at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone(dt.timedelta(hours=9))).strftime('%Y/%m/%d %H:%M JST')


def _e(value):
    return escape('—' if value is None else {True: 'true', False: 'false'}.get(value, value) if isinstance(value, bool) else str(value))


def _link(url, label):
    """A GitHub or Pages link (new tab); anything else stays text."""
    try:
        parts = urlsplit(str(url)) if url else None
    except ValueError:
        parts = None
    if parts and parts.scheme == 'https' and parts.hostname in ('github.com', 'api.github.com', 'myon-bioinformatics.github.io'):
        return f'<a href="{escape(str(url), quote=True)}" target="_blank" rel="noopener">{_e(label)}</a>'
    return _e(label)


def _tag(ui, text):
    from pswlib import parts as _psw_parts
    text = '—' if text is None else str(text)
    return _psw_parts.badge(text, status='fail' if re.search('失敗|競合|ブロッカー|未解決', text) else 'changed' if re.search('不足|待ち|保留|未確認', text) else None)


def _grid(ui, headers, rows, *, label='一覧', **table):
    """A wide table that scrolls sideways (cells are trusted HTML); ∅ when there is nothing to list."""
    from pswlib import parts as _psw_parts
    if not rows:
        return '<p><small>∅ 該当なし</small></p>'
    return _psw_parts.scroll_html(_psw_parts.table(headers, rows, trusted_html=True, **table), label=label, kind='table')


def _plain(ui, headers, rows):
    return _grid(ui, headers, [tuple(_e(c) for c in row) for row in rows])


def _token(ui, state):
    """The records.js state token (todo, doing, pass, hold, block) of a 5-state label (調査中 … ブロッカー)."""
    from pswlib import parts as _psw_parts
    return {label: token for token, label in _psw_parts.STEP_STATUSES}.get(state, 'todo')


def _editor(ui, key, slug, state, after):
    """📍 state and ➡️ next action, kept as drafts under key (the card's data-status follows the state)."""
    from pswlib import parts as _psw_parts
    return ('<div class="ui-shell-controls">' + _psw_parts.draft_select(_psw_parts.STEP_STATUSES, key=f'{key}:state', id=f'{slug}-state', label='📍', selected=_token(ui, state), status=True)
            + _psw_parts.draft_input(key=f'{key}:next', id=f'{slug}-next', label='➡️', value=after or '') + '</div>')


def _slug(text):
    return re.sub(r'[^A-Za-z0-9_-]+', '-', str(text)).strip('-') or 'x'


def _toolbar(ui, target, prefix, *, repos=(), risks=(), verdicts=(), past=None, states=True, records=None):
    """🔎 text, 📍 state, 🏷️ facets and the shown count for one list; ↓↑ JSON of its drafts when ``records`` names the file."""
    from pswlib import parts as _psw_parts
    parts = [_psw_parts.filter_input(target, id=f'{prefix}-q', label='🔎', count_id=f'{prefix}-n')]
    if states:
        parts.append(_psw_parts.status_filter(target, id=f'{prefix}-st', label='📍'))
    if repos:
        parts.append(_psw_parts.facet_filter(target, 'repo', repos, id=f'{prefix}-repo', label='📦', all_label='全リポジトリ'))
    if risks:
        parts.append(_psw_parts.facet_filter(target, 'risk', risks, id=f'{prefix}-risk', label='⚠️', all_label='全リスク'))
    if verdicts:
        parts.append(_psw_parts.facet_filter(target, 'verdict', verdicts, id=f'{prefix}-verdict', label='⚖️', all_label='全整合状態'))
    if past:
        parts.append(_psw_parts.facet_toggle(target, past[0], id=f'{prefix}-past', label=past[1], off=past[2]))
    parts.append(f'<output id="{prefix}-n"></output>')
    if records:
        parts.append(_psw_parts.records_io(filename=records))
    return '<div class="ui-shell-controls">' + ''.join(parts) + '</div>'


def _facets(ui, **facets):
    from pswlib import parts as _psw_parts
    return ''.join(f' data-facet-{key}="{_psw_parts.facet_value([str(v) for v in values])}"' for key, values in facets.items())


def _state(r, s):
    return 'ブロッカー' if r.get('kind') == 'pr' and s['priority'] == 0 else (r.get('migration') or {}).get('state') or ('完了' if r.get('merged') else '調査中')


def prepare_queue(data):
    """One verdict calculation feeds both the existing view and public queue rows."""
    verdicts = {r['id']: summarize(r) for r in data['records']}
    records = sorted(data['records'], key=lambda r: (verdicts[r['id']]['priority'], r['repository'].lower(), -r['number']))
    rows = []
    for r in records:
        s = verdicts[r['id']]
        rows.append({**{key: r.get(key) for key in ('id', 'repository', 'number', 'kind', 'title', 'url', 'head_sha')},
                     **{key: s[key] for key in ('priority', 'open', 'ci', 'approved', 'changes_requested', 'flags', 'gaps')},
                     'state': _state(r, s), 'next': (r.get('migration') or {}).get('next') or s['next']})
    data['queue'] = rows
    return verdicts


def _metrics(ui, data, verdicts):
    from pswlib import forms as _psw_forms
    records = data['records']
    open_ = [r for r in records if verdicts[r['id']]['open']]
    prs = [r for r in open_ if r.get('kind') == 'pr']
    runs = (data.get('main_workflows') or {}).get('runs') or []
    return _psw_forms.stat_tiles((
        ('🔁 今回再取得', f"{sum(1 for c in data['counts'] if c.get('fresh'))} / {len(data['counts'])}"), ('🔀 open PR', len(prs)),
        ('❌ PR CI失敗', sum(1 for r in prs if 'CI失敗' in verdicts[r['id']]['flags'])),
        ('🚨 main / bot失敗', sum(1 for r in runs if r.get('current_main') and r.get('conclusion') in ('failure', 'timed_out', 'action_required'))),
        ('⚔️ 競合 / 未解決', sum(1 for r in prs if verdicts[r['id']]['priority'] == 0)), ('🧾 証跡不足', sum(1 for r in open_ if verdicts[r['id']]['gaps']))))


def _corpus_cases(ui, run, exact=()):
    labels, roles = {'unavailable-endpoint': '取得不能', 'missing-endpoint': 'ノード未登録', 'unlinked': 'リンク欠落'}, {'junit': 'JUnit', 'triage': 'トリアージ', 'ledger': '取得不能の台帳'}
    html = []
    for c in run.get('cases') or []:
        links = c.get('links') or {}
        scope = ('attempt・SHA一致' if c.get('id') in exact else '履歴 / 原本欠損' if c.get('historical')
                 else '履歴 / attempt・SHA未確定' if c.get('attempt') is None or not c.get('head_sha') else '履歴 / 現行実行との一致未確認')
        html.append(f"<p><b>{_e(c.get('name'))}</b> {_tag(ui, scope)}{' · ' + _e(c['assessment']) if c.get('assessment') else ''}<br>"
                    + ' / '.join(_link(links[k], v) for k, v in roles.items() if links.get(k)) + ' '
                    + ' '.join(_tag(ui, f"{labels.get(g.get('kind'), g.get('kind'))} / {g.get('relation')}") for g in c.get('findings') or []) + '</p>')
    return ''.join(html)


def _corpus_details(ui, data, ref):
    run = ref and ((data.get('ci_failure_evidence') or {}).get('runs') or {}).get(ref.get('key'))
    if not run:
        return ''
    exact = ref.get('exact_cases') or []
    return (f"<details><summary>🧪 失敗コーパス {len(run.get('cases') or [])}件{f' / attempt・SHA一致 {len(exact)}件' if exact else ' / 履歴参照'}</summary>"
            + _corpus_cases(ui, run, exact) + '</details>')


def _main_failures(ui, data):
    source = data.get('main_workflows') or {'runs': [], 'errors': [], 'scope': '未取得'}
    failed = sorted((r for r in source.get('runs') or [] if r.get('conclusion') in ('failure', 'timed_out', 'action_required')),
                    key=lambda r: (not r.get('current_main'), bool(r.get('bot'))))

    def row(r):
        jobs = ''.join(f"<div>{_link(j.get('url'), j.get('name'))} / {_e(j.get('conclusion'))}<br><small>{_e(' / '.join(j.get('failed_steps') or []) or '失敗stepなし')}</small></div>"
                       for j in r.get('jobs') or [])
        jobs += _tag(ui, 'jobs取得失敗') if r.get('jobs_error') else _tag(ui, 'jobs取得不完全') if r.get('jobs_complete') is False else ''
        return (f"{_e(r.get('repository'))}<br>{_link(r.get('url'), r.get('name'))}<br>{_tag(ui, 'bot' if r.get('bot') else 'GitHub Actions')}",
                f"{_tag(ui, '現main SHA' if r.get('current_main') else '旧SHA' if r.get('main_stable') else 'main移動・未確定')} <code>{_e(r.get('head_sha'))}</code>"
                f"<br><small>run {_e(r.get('run_id'))} / attempt {_e(r.get('attempt'))} · {_e(_when(r.get('checked')))}</small>",
                jobs, ('失敗stepの入力・ログ・権限を照合' if r.get('current_main') else '現mainでの再現有無を確認') + _corpus_details(ui, data, r.get('corpus_ref')))
    headers = ('対象', 'SHA / run', '失敗job・step', '次')
    now, past = [row(r) for r in failed if r.get('current_main')], [row(r) for r in failed if not r.get('current_main')]
    html = (f"<h2>🚨 main / bot の失敗</h2><p><small>{_e(source.get('scope'))} · 再実行・修正はしていない</small></p>"
            + (f"<p>{_tag(ui, '取得不足 ' + str(len(source['errors'])) + ' repo')}</p>" if source.get('errors') else '') + _grid(ui, headers, now, label='main の失敗'))
    if past:
        html += f'<details><summary>🕰️ 過去・旧SHA {len(past)}</summary>{_grid(ui, headers, past, label="過去の失敗")}</details>'
    corpus = data.get('ci_failure_evidence')
    if corpus and corpus.get('status') == 'unavailable':
        html += f"<p>🧪 失敗コーパス {_tag(ui, '取得不能')}</p>"
    elif corpus and corpus.get('status') != 'not-observed':
        runs = list((corpus.get('runs') or {}).values())
        html += (f'<details id="corpus-history"><summary>🧪 失敗コーパスの履歴 / {len(runs)} run</summary>'
                 + (''.join(f"<details><summary>{_e(r.get('repository'))} / run {_e(r.get('run_id'))} / {len(r.get('cases') or [])}件</summary>"
                            f"<p>{_link(r.get('url'), 'Actions run')}</p>{_corpus_cases(ui, r)}</details>" for r in runs) or '<p>∅</p>') + '</details>')
    return html


def _migration_cell(ui, r):
    m = r.get('migration')
    if not m:
        return ''
    registration = m.get('registration')
    role = '最後に削除' if r['repository'] == 'PySaiyanWeBoo' else '親vendor更新' if r['repository'] == 'myon-bioinformatics' else '利用側 / 登録照合より先'
    return (f"<p>🧩 {_tag(ui, m.get('state'))} {_e(role)}<br><small>台帳 {'一致' if registration and registration.get('matches') else '不一致' if registration else '未取得'}"
            f" / main包含 {_e(m.get('main_contains_merge') if m.get('main_contains_merge') is not None else '未確認')}</small></p>")


def _record_detail(ui, data, r, s):
    reviews = ', '.join(e['review_sha'] for e in r['events'] if e.get('type') == 'review' and e.get('review_sha')) or 'レビューなし'
    facts = (('head', r.get('head_sha')), ('main', r.get('main_sha')), ('期待SHA', r.get('expected_sha') or '未設定'),
             ('mergeable', '未確認' if r.get('mergeable') is None else r.get('mergeable')), ('レビュー対象SHA', reviews), ('🕒', _when(r.get('metadata_checked'))))
    html = '<dl class="ui-facts">' + ''.join(f'<dt>{k}</dt><dd><code>{_e(v)}</code></dd>' for k, v in facts) + '</dl>'
    collection = r.get('current_collection')
    if collection:
        html += f"<p><small>{_e(collection.get('attempt_scope'))} / {_e(collection.get('jobs_scope'))}</small></p>"
    m = r.get('migration')
    if m:
        html += f"<p>🧩 マージ {_e(_when(m.get('merged_at')))}</p>"
        for phase in ('head', 'merge', 'main'):
            p = (m.get('runs') or {}).get(phase) or {}
            html += (f"<details><summary>{phase} / {len(p.get('runs') or [])} run / {'取得範囲完全' if p.get('complete') else '未取得・部分取得'}</summary>"
                     + ''.join(f"<p>{_link(x.get('html_url'), x.get('name'))} / {_e(x.get('conclusion') or x.get('status'))} <code>{_e(x.get('head_sha'))}</code> attempt {_e(x.get('run_attempt'))}</p>"
                               for x in p.get('runs') or []) + '</details>')
        html += f'<details><summary>📄 観測JSON</summary><pre class="ui-output">{escape(json.dumps(m, ensure_ascii=False, indent=2))}</pre></details>'
    events = sorted(r['events'], key=lambda e: e.get('at') or '', reverse=True)
    html += f'<h4>🧾 イベント {len(events)}</h4><ul>' + ''.join(
        f"<li>{_tag(ui, e.get('type'))} <small>{_e(_when(e.get('at')))}</small> {_link(e.get('url'), e.get('name') or e.get('state') or e.get('actor') or '根拠')}"
        f"<br><small>{_e(e.get('conclusion') or e.get('status') or '')} · review {_e(e.get('review_sha'))} · head {_e(e.get('head_sha'))}"
        f" · run {_e(e.get('run_id'))} / {_e(e.get('attempt'))} / job {_e(e.get('job_id'))}</small>{_corpus_details(ui, data, e.get('corpus_ref'))}"
        + (f"<details><summary>本文</summary><p>{_e(e['text'])}</p></details>" if e.get('text') else '') + '</li>' for e in events) + '</ul>'
    return html


def _queue_view(ui, data, verdicts):
    from pswlib import parts as _psw_parts
    by_id = {r['id']: r for r in data['records']}
    records = [by_id[row['id']] for row in data['queue']]
    cards = []
    for r in records:
        s = verdicts[r['id']]
        flags = ''.join(_tag(ui, f) for f in s['flags']) or _tag(ui, 'merged' if r.get('merged') else '在庫消失 / closure未確認' if r.get('inventory_absent') else r.get('github_state') or '未確認')
        fresh = '今回再取得' if (r.get('migration') or {}).get('checked_at') or r.get('current_collection') or r.get('fresh') else '保存済み観測'
        slug = 'rec-' + _slug(r['id'])
        cards.append(
            f'<article class="ui-card" id="{slug}" data-ui-item data-status="{_token(ui, _state(r, s))}"'
            + _facets(ui, repo=[r['repository']], risk=s['flags'], now=['now' if s['open'] or r.get('migration') else 'past']) + '>'
            f"<h3>{_link(r.get('url'), r['repository'] + ' #' + str(r['number']))}</h3><p>{_e(r.get('title'))}</p><p>{flags}</p>"
            f"<p><small>🔀 {_e(r.get('github_state'))}{' Draft' if r.get('draft') else ''} · 🔁 {_tag(ui, s['ci'])} {len(s['effective'])} wf · required {'照合済み' if r.get('required_checks_verified') else '未照合'}"
            f"<br>👀 未解決 {_e(r.get('review') if r.get('review') is not None else '未確認')} · {'現head承認あり' if s['approved'] else '現head承認未確認'}"
            f"<br>🧾 {_e(' / '.join(s['gaps']) or '不足記録なし')}<br>🕒 {fresh} {_e(_when(r.get('metadata_checked')))}</small></p>"
            + _migration_cell(ui, r)
            + f"<details><summary>🔍 SHA・イベント {len(r['events'])}</summary>{_record_detail(ui, data, r, s)}</details>"
            + _editor(ui, r['id'], slug, _state(r, s), (r.get('migration') or {}).get('next') or s['next']) + '</article>')
    m, c = data.get('pswb_migration'), data.get('comparison') or {}
    head = ''
    if m:
        head += (f'<article class="ui-card" id="pswb-migration"><h2>🧩 PSWB #141 統合順序</h2><p>利用側6件 → vendor-consumers照合 → #141。親 #262 は参照。</p>'
                 f"<p>✅ {sum(1 for x in m['rows'] if x.get('merged'))} / {len(m['rows'])} · 🕒 {_e(_when(m.get('checked_at')))}</p>"
                 '<p><small>#141ローカル7失敗はmain共通の既知報告。独立再現なし。Actionsと分離。</small></p></article>')
    head += (f"<article class=\"ui-card\"><h2>🆚 前回公開との差分</h2><p><small>{_e(_when(c.get('previous_at')))} → {_e(_when(c.get('current_at')))}</small></p>"
             f"<p>🔀 open PR {_e(c['open_prs']['before'])} → {_e(c['open_prs']['after'])} · ➕ {len(c['added'])} · ✏️ {len(c['changed'])} · ❔ 不在 {len(c['absent'])}</p>"
             '<p><a href="#records">📝 差分・週次</a></p></article>' if c.get('available') else '<p><small>🆚 前回公開の比較元なし</small></p>')
    repos = sorted({r['repository'] for r in data['records']}, key=str.lower)
    return (_metrics(ui, data, verdicts) + _main_failures(ui, data) + '<h2>🔀 PR / Issue</h2>' + head
            + _psw_parts.records_board(_toolbar(ui, 'queue-list', 'queue', repos=repos, risks=('CI失敗', '競合', '未解決レビュー', '証跡不足', '承認待ち', '未クローズPR'),
                                        past=('now', '🕰️ 過去も', 'now'), records='queue-records.json')
                               + '<div id="queue-list" class="ui-grid">' + ''.join(cards) + '</div>', id='queue-board'))


_PERFORMANCE_HEADERS = ('実行方式', '計算省略', 'workers', '時間 (s)', '全プロセス peak RSS (B)', '推定 J', '結果一致', '根拠 / 未測定理由')


def _performance_rows(performance):
    """Only project provider values; null is not zero and a comparison is not a pass."""
    return [(lane['executor'], '有' if lane['skip'] else '無', lane['workers'],
             *('未測定' if lane[key] is None else lane[key]
               for key in ('wall_seconds', 'peak_tree_rss_bytes', 'estimated_energy_j')),
             lane['result_match'], lane['detail']) for lane in performance['lanes']]


def _performance_context(performance):
    return ' / '.join(f"{label}: {performance[key] if performance[key] is not None else '未測定'}"
                      for label, key in (('処理条件', 'workload'), ('環境', 'environment'), ('省略条件', 'skip_condition'),
                                         ('RSS計測', 'rss_method'), ('エネルギー推定', 'energy_method')))


def _integrations(ui, rows):
    """🔀 統合後の確認: each repository's default branch after its merges (this build's observations; open PRs at zero is not "verified")."""
    if not rows:
        return ''
    states = {'COMPLETE': '成功', 'FAILED': '失敗', 'RUNNING': '実行中', 'UNKNOWN': '取得不能', 'INCOMPLETE': '不完全', 'NO CHECKS': 'チェックなし'}

    def small(*values):
        return ''.join('<br><small>' + _e(v) + '</small>' for v in values)

    def reference(x):
        return f"<p>{_e(x.get('kind'))}: {_e(x.get('consumer'))} · {_e(x.get('state'))}" + small(f"{x.get('sha')} / 観測元 {x.get('revision')}") + '</p>'

    def record(x):
        where = '現在SHAの記録' if x.get('current') else '過去SHAの記録'
        summary = f"<p>{where} · <code>{_e(x.get('sha'))}</code>" + small(f"{x.get('command')}: {x.get('result')}", x.get('source'), *(x.get('facts') or [])) + '</p>'
        receipt = x.get('receipt')
        if receipt is None:
            return summary + '<p><small>構造化証跡は未取得。CI・従来の記録のみ。</small></p>'
        labels = {'source_sha': '観測元SHA', 'artifact_hash': '成果物SHA-256', 'scope': '実行スコープ',
                  'run_relation': '同一run / 別run', 'analysis': '解析値', 'negative': '破損入力',
                  'compression': '圧縮・復元', 'frames': 'DRAW / BTK全フレーム',
                  'c004_same': 'C004同一run', 'c004_other': 'C004別run判定不能',
                  'regression': '横断回帰', 'failure_evidence': '失敗時環境証跡'}
        verdict = {'pass': '提供元報告:成功', 'fail': '提供元報告:失敗', 'unknown': '未検証', 'na': '対象外'}
        observation = x['ci_observation']
        run = observation.get('run') or {}
        facts = [('観測 run / attempt', f"{_e(receipt.get('run_id'))} / {_e(receipt.get('attempt'))}"),
                 ('成果物 run / attempt', f"{_e(receipt.get('artifact_run_id'))} / {_e(receipt.get('artifact_attempt'))}"),
                 ('実行スコープ', receipt.get('scope')), ('成果物スコープ', receipt.get('artifact_scope')),
                 ('成果物内の観測元SHA', receipt.get('artifact_source_sha')), ('成果物SHA-256', receipt.get('artifact_sha256')),
                 ('SHA / scope / run・attempt 照合', ' / '.join(x['artifact_identity'].values()))]
        performance = receipt.get('performance')
        comparison = ('<p>性能比較（提供元報告）: ' + _e(_performance_context(performance)) + '</p>'
                      + _plain(ui, _PERFORMANCE_HEADERS, _performance_rows(performance))) if performance else ''
        return (summary + f"<p>{_link(x.get('source'), '公開証跡')} · {_tag(ui, observation['reason'])}"
                + ' · ' + _link(run.get('url'), run.get('conclusion') or run.get('status') or 'CI未取得') + '</p>'
                + _plain(ui, ('項目', '値'), facts)
                + _plain(ui, ('個別検査', '提供元の報告', '根拠 / 次の確認'),
                         [(labels[k], verdict[c['status']], c.get('detail') or '提供元で再検証')
                          for k, c in receipt['checks'].items()]) + comparison)

    def merge(m):
        return '<p>' + _link(m.get('url'), f"#{m.get('number')} {m.get('title')}") + small(f"{m.get('merged_at')} · {m.get('merge_commit_sha')}") + '</p>'
    table = []
    for r in rows:
        checks = ''.join(small(f"{c.get('name')}: {c.get('conclusion') or c.get('status')}") for c in r.get('checks') or [])
        merged = r.get('merged') or []
        table.append((_e(r.get('repository')) + small(f"🔀 {r.get('open_prs')}"),
                      _e(r.get('branch') or '未取得') + small(r.get('head_sha') or '未取得', _when(r.get('checked_at'))),
                      _tag(ui, states.get(r.get('ci'), r.get('ci'))) + checks,
                      _e(r.get('next')) + small(*(r.get('explanations') or []))
                      + '<details><summary>🔗 参照・検証記録</summary>' + ''.join(map(reference, r.get('references') or [])) + (''.join(map(record, r.get('evidence') or [])) or '<p>構造化証跡は未取得。</p>') + '</details>'
                      + f'<details><summary>🔀 直近のマージ {len(merged)}</summary>' + ''.join(map(merge, merged)) + '</details>'))
    return ('<h2 id="integration-summary">🔀 統合後の確認</h2><p><a href="audit.md" download>↓ Markdown＋TOON 継続監査</a></p><p><small>オープンPRゼロと検証完了は別。履歴は直近に更新された closed PR 最大30件のうち既定ブランチへマージされたもの'
            '（マージ順で、依存ではない）。CI成功は観測したチェックの結果。</small></p>'
            + _grid(ui, ('リポジトリ / open PR', '既定ブランチ / SHA / 🕒', 'CI', '次 / マージ履歴'), table, label='統合後の確認'))


def _overview_view(ui, data, verdicts):
    from pswlib import parts as _psw_parts
    o = repo_overview(data['counts'], (data.get('main_workflows') or {}).get('runs') or [])
    total = o['totals']['repositories']

    def coverage(key):
        known = o['coverage'][key]
        return f"{'取得分のみ ' if known < total else ''}{known}/{total}"
    count = lambda n: '未取得' if n is None else n
    failed = [r for r in o['rows'] if r['main_ci'] and r['main_ci']['label'] == '失敗']
    rows = [(_link('https://github.com/myon-bioinformatics/' + str(r['repository']), r['repository']) + ('' if r['complete'] else '<br><small>部分取得</small>'),
             _e(count(r['pull_requests'])), _e(count(r['issues'])),
             (_tag(ui, r['main_ci']['label']) + ' ' + _link(r['main_ci']['url'], r['main_ci']['name']) + f"<br><small>{_e(_when(r['main_ci']['at']))}</small>") if r['main_ci'] else '—',
             _e(_when(r['checked']))) for r in o['rows']]
    return (_metrics(ui, data, verdicts)
            + f"<p>📦 {total} · 🔀 open PR {_e(count(o['totals']['pull_requests']))}（{coverage('pull_requests')}） · 📝 純Issue {_e(count(o['totals']['issues']))}（{coverage('issues')}）</p>"
            + (_psw_parts.notice(f'⚠️ main CI失敗 {len(failed)}', tone='warn') + '<p>' + ' / '.join(_link(r['main_ci']['url'], f"{r['repository']} · {r['main_ci']['name']}") for r in failed) + '</p>' if failed else '')
            + _psw_parts.records_board(_toolbar(ui, 'overview-list', 'overview', states=False)
                               + _grid(ui, ('リポジトリ', '🔀 PR', '📝 Issue', '🔁 main CI', '🕒'), rows, label='リポジトリ', id='overview-list'), id='overview-board')
            + _integrations(ui, data.get('integrations') or []))


def _focus_figure(item, facts):
    """Project observed fields into a bounded display, not inferred graph edges."""
    shown = facts[:14]
    height = max(208, -(-len(shown) // 2) * 72 + 40)
    cy = height // 2
    shapes, annotations = [], []
    def rect(x, y, w, h, fill, stroke):
        shapes.append(dict(type='rect', x0=x, x1=x + w, y0=y, y1=y + h,
                           fillcolor=fill, line=dict(color=stroke, width=1)))
    def label(x, y, value, color):
        annotations.append(dict(x=x, y=y, text=_e(value), showarrow=False,
                                xanchor='left', font=dict(size=12, color=color)))
    for i, (kind, relation, value, _url) in enumerate(shown):
        x, y = (712 if i % 2 else 400), 24 + (i // 2) * 72
        shapes.append(dict(type='line', x0=248, y0=cy, x1=x, y1=y + 24,
                           line=dict(color='#84958a', width=1)))
        rect(x, y, 272, 56, '#f3f8f3', '#c5cfc7')
        label(x + 8, y + 16, kind + ' / ' + relation, '#19211b')
        label(x + 8, y + 40, str(value)[:32], '#19211b')
    rect(8, cy - 32, 240, 64, '#375944', '#375944')
    label(16, cy - 12, 'Observation / ' + str(item['row'].get('state') or '—'), '#ffffff')
    label(16, cy + 12, item['label'][:25], '#ffffff')
    return dict(data=[], layout=dict(width=1000, height=height, template={},
                margin=dict(l=0, r=0, t=0, b=0), showlegend=False,
                paper_bgcolor='#ffffff', plot_bgcolor='#ffffff',
                xaxis=dict(range=[0, 1000], visible=False, showgrid=False, zeroline=False),
                yaxis=dict(range=[height, 0], visible=False, showgrid=False, zeroline=False),
                shapes=shapes, annotations=annotations))


def static_svg():
    """🖼️ DRAgoWing's Chrome-free static_svg, locked at vendor/static_svg.py (DRAgoWing owns it since 2026-12-23)."""
    from repo_cli import load_vendor_module
    return load_vendor_module('static_svg')


def _focus_graph(item, facts):
    from base64 import b64encode
    svg = static_svg().Figure(_focus_figure(item, facts)).to_image('svg')
    return ('<img alt="選択した観測の関連項目" style="max-width:100%;height:auto" '
            'src="data:image/svg+xml;base64,' + b64encode(svg).decode('ascii') + '">')


def _focus_facts(item):
    r, facts = item['row'], []
    add = lambda kind, relation, label, url=None: facts.append((kind, relation, label, url))
    if item['id'].startswith('transfer:'):
        source, target = r.get('source') or {}, r.get('target') or {}
        add('Commit', 'hasHead', source.get('sha'))
        for p in source.get('paths') or []:
            add('File', 'migration_source', f"{source.get('repository')}/{p}", f"https://github.com/{source.get('repository')}/blob/{source.get('sha')}/{p}")
        if target.get('repository'):
            add('Repository', 'migration_target', target['repository'])
        for p in target.get('paths') or []:
            add('File', 'updates', p)
        if (r.get('verification') or {}).get('evidence_url'):
            add('Evidence', 'hasEvidence', '受入証跡', r['verification']['evidence_url'])
        for missing, label in ((not target.get('repository'), '移管先未確定'), (not target.get('paths'), '移管先ファイル未確定'), (not r.get('verification'), '受入証跡未登録')):
            if missing:
                add('EvidenceGap', 'missingEvidence', label)
    elif item['id'].startswith('repo:'):
        if r.get('main'):
            add('Commit', 'hasMain', r['main'])
        for w in r.get('main_runs') or []:
            add('ActionsRun', 'hasRun', f"{w.get('name')} / {w.get('conclusion') or w.get('status')} / attempt {w.get('run_attempt') if w.get('run_attempt') is not None else '未確認'}", w.get('html_url'))
            for j in w.get('jobs') or []:
                add('Job', 'hasJob', f"{j.get('name')} / {j.get('conclusion') or '未確認'}", j.get('html_url'))
        for p in r.get('pin_records') or []:
            add('FixedSHA', 'hasPin', f"{p.get('repository')}@{p.get('commit')} / {p.get('destination') or ''}")
        for i in r.get('issues') or []:
            add('Issue', 'hasIssue', i.get('title'), i.get('url'))
        for g in r.get('gaps') or []:
            add('EvidenceGap', 'missingEvidence', g if isinstance(g, str) else g.get('reason'))
    else:
        for value, kind, relation in ((r.get('head_sha'), 'Commit', 'hasHead'), (r.get('main_sha'), 'Commit', 'hasMain'), (r.get('base'), 'Branch', 'integrates_into')):
            if value:
                add(kind, relation, value)
        for d in r.get('dependencies') or []:
            add('PullRequest', 'depends_on', d)
        for w in r.get('runs') or []:
            add('ActionsRun', 'hasRun', f"{w.get('name')} / {w.get('conclusion') or w.get('status')} / attempt {w.get('run_attempt') if w.get('run_attempt') is not None else '未確認'}")
            for j in w.get('jobs') or []:
                add('Job', 'hasJob', f"{j.get('name')} / {j.get('conclusion') or '未確認'}", j.get('html_url'))
        for v in r.get('reviews') or []:
            add('Review', 'hasReview', v.get('state') or v.get('id') or 'レビュー', v.get('url'))
        for p in r.get('pins') or []:
            add('FixedSHA', 'hasPin', f"{p.get('repository')}@{p.get('sha')}")
        for a in r.get('artifacts') or []:
            add('GeneratedArtifact', 'hasGeneratedArtifact', a.get('name'), a.get('evidence_url'))
        for g in r.get('gaps') or []:
            add('EvidenceGap', 'missingEvidence', g.get('reason'))
        for f in r.get('files') or []:
            add('File', 'updates', f)
    return facts


def _convergence(ui, data):
    from pswlib import parts as _psw_parts
    snap = data.get('aoi_integration')
    registry, items = data.get('transfer_registry') or {'status': '未取得'}, (snap or {}).get('transfers') or []
    html = f"<h2>🧲 Flutter吸収台帳</h2><p>{_tag(ui, 'OTL台帳 ' + str(registry.get('status')))} <code>{_e(registry.get('source_sha') or '観測main SHA未取得')}</code></p>"
    if registry.get('status') != '取得済み':
        html += '<p>未吸収がゼロとは判断できません。OTL mainの固定SHAから台帳を再取得してください。</p>'
    else:
        pending, scope = [r for r in items if r.get('state') != '完了'], (snap or {}).get('transfer_scope') or {}
        html += (f"<p>{_tag(ui, '未完了 ' + str(len(pending)))} 既存機能 {sum(1 for r in pending if r.get('kind') != 'request')} / 追加要望 {sum(1 for r in pending if r.get('kind') == 'request')} · "
                 f"{'棚卸し完了の記録あり' if scope.get('inventory_complete') is True else '初期棚卸し・全件網羅は未確定'}</p>"
                 '<p><small>完了は台帳の記録値。元SHA・移管先SHA・main反映・受入条件・Actions証跡はOTLのtransfersで照合。CIと機能同等性は独立再検証が必要。</small></p>')
        rows = []
        for i, r in enumerate(items):
            source, target, receipt = r.get('source') or {}, r.get('target') or {}, r.get('verification') or {}
            blob = f"https://github.com/{source.get('repository')}/blob/{source.get('sha')}/"
            rows.append((f'<a href="#focus-transfer-{i}">{_e(r.get("title"))}</a><br>{"追加要望" if r.get("kind") == "request" else "既存機能"}',
                         _link(f"https://github.com/{source.get('repository')}/tree/{source.get('sha')}", source.get('repository')) + f" <code>{_e(source.get('sha'))}</code>"
                         + f"<details><summary>元ファイル {len(source.get('paths') or [])}</summary>"
                         + ''.join('<div>' + _link(blob + p, p) + '</div>' for p in source.get('paths') or []) + '</details>',
                         f"{_e(target.get('repository') or '未確定')} <code>{_e(target.get('sha') or '検証SHA未確定')}</code><br>{_e(', '.join(target.get('paths') or []) or '移管先ファイル未確定')}"
                         f"<br><small>{_e(target.get('basis') or '移管先の根拠未確定')}</small>",
                         _tag(ui, r.get('state') if r.get('state') in [label for _, label in _psw_parts.STEP_STATUSES] else '調査中') + f"<p>{_e(r.get('notes'))}</p>",
                         ''.join(f"<div>{_e(c.get('id'))}: {_e(c.get('description'))}</div>" for c in r.get('acceptance') or [])
                         + f"<p>{_link(receipt.get('evidence_url'), 'Actions受入証跡' if receipt.get('evidence_url') else '受入証跡未登録')}</p>"))
        html += _grid(ui, ('機能', '移管元', '移管先', '状態', '受入条件'), rows, label='吸収台帳')
    if not snap:
        return html + '<h2>🎯 収束ボード</h2><p>OnTautoLogy連携JSONは未取得です。</p>'
    membership, bad = open_membership(snap), ('failure', 'timed_out', 'cancelled', 'startup_failure', 'action_required')
    effective = lambda r: summarize({**r, 'events': [{**w, 'type': 'ci', 'run_id': w.get('id'), 'attempt': w.get('run_attempt')} for w in r.get('runs') or []]})['effective']
    files = {}
    for r in membership['open']:
        for f in r.get('files') or []:
            files.setdefault((r['repository'], f), []).append(f"{r['repository']}#{r['number']}")
    duplicates = lambda r: [f for f in r.get('files') or [] if len(files.get((r['repository'], f), [])) > 1]
    weight = lambda r: (16 * (r.get('mergeable') is False) + 8 * any(w.get('conclusion') in bad for w in effective(r)) + 4 * bool(r.get('base') and r.get('base') != 'main')
                        + 2 * bool(duplicates(r)) + bool(r.get('gaps')))
    ranked = sorted(membership['open'], key=lambda r: (-weight(r), r['repository'].lower(), r['number']))
    html += (f"<h2>🎯 収束ボード / OnTautoLogy</h2><p>{_tag(ui, 'open PR ' + str(membership['count'] if membership['count'] is not None else '未確認'))} "
             f"{_tag(ui, '対象repo ' + str(len(snap.get('inventory') or [])))} 🕒 {_e(_when(snap.get('captured_at')))}</p>"
             '<p><small>同じ監査JSONの関係を表示。GitHubへの変更なし。required checks・生成物の内容・コピー一致は未確定。</small></p>')
    rows = []
    for r in ranked:
        failed, dup = [w for w in effective(r) if w.get('conclusion') in bad], duplicates(r)
        notes = [t for t in ('mergeable=false' if r.get('mergeable') is False else '', 'CI失敗' if failed else '', f'変更パス重複候補 {len(dup)}' if dup else '',
                             '証跡未取得' if r.get('detail_missing') else f"証跡不足 {len(r.get('gaps') or [])}" if r.get('gaps') else '') if t]
        rows.append((_link(r.get('url'), f"{r['repository']} #{r['number']}") + f" <code>{_e(r.get('head_sha'))}</code>",
                     _tag(ui, r.get('state')) + '<br>' + '<br>'.join(_e(t) for t in notes),
                     f"{_e(r.get('base'))}<br>{_e(', '.join(r.get('dependencies') or []) or '記録済み依存なし')}" + ('<br>統合先と前提PRを確認' if r.get('base') and r.get('base') != 'main' else ''),
                     _e('失敗jobの入力・ログを確認し、修正後に同じ対象SHAで再実行' if failed else 'レビュー・固定SHA・生成物を確認')
                     + f"<details><summary>不足・重複候補</summary><pre class=\"ui-output\">{escape(json.dumps({'gaps': r.get('gaps'), 'duplicate_paths': dup}, ensure_ascii=False, indent=2))}</pre></details>"))
    html += _grid(ui, ('PR / head', '状態', '統合先 / 依存', '候補'), rows, label='収束ボード')
    plan = data['plan']
    html += (f"<p>🔁 循環: {_e(' → '.join(plan['cycle']) if plan['cycle'] else '依存評価は未確認' if membership['count'] is None or any(r.get('detail_missing') for r in membership['open']) else '記録された依存では検出なし' if membership['open'] else '対象なし')}"
             f" · 順序計算不能 {_e(', '.join(plan.get('blocked') or []) or 'なし')}</p>")
    focus = ([{'id': f'transfer:{r.get("id")}', 'anchor': f'focus-transfer-{i}', 'label': str(r.get('title')), 'row': r} for i, r in enumerate(items)]
             + [{'id': f'repo:{r.get("repo")}', 'anchor': f'focus-repo-{i}', 'label': f"{r.get('repo')} / main", 'row': r} for i, r in enumerate(snap.get('inventory') or [])]
             + [{'id': f"pr:{r.get('repository')}#{r.get('number')}", 'anchor': f'focus-pr-{i}', 'label': f"{r.get('repository')} #{r.get('number')}", 'row': r} for i, r in enumerate(snap.get('records') or [])])
    chosen = next((f for f in focus if f['row'].get('state') == 'ブロッカー'), focus[0] if focus else None)
    if not focus:
        return html + '<p>グラフ対象の観測なし。</p>'
    html += '<h3>🕸️ 関係グラフ</h3>'
    for item in focus:
        facts = _focus_facts(item)
        html += (f'<details id="{item["anchor"]}"{" open" if item is chosen else ""}><summary>{_e(item["label"])} · {len(facts)}</summary>'
                 + _focus_graph(item, facts) + f'<p><small>関連 {len(facts)}件中 {min(len(facts), 14)}件を表示。線は関連項目の表示上の接続であり、直接の依存関係ではありません。hasJobはrunを経由。</small></p>'
                 + _grid(ui, ('種別', '関係', '観測値 / 証跡'), [(_e(k), _e(rel), _link(url, label)) for k, rel, label, url in facts], label='関連する観測') + '</details>')
    return html


def _ontology(ui, data):
    from pswlib import parts as _psw_parts
    snap = data.get('aoi_integration')
    if not snap:
        return '<h2>🧠 オントロジー設計</h2><p>この観測JSONにはOnTautoLogy連携情報がありません。次回Pagesビルドで生成します。</p>'
    entities = (('Repository', 'repository / owner/name'), ('PullRequest', 'repository + number'), ('Issue', 'issues / 同じリポジトリの参照'), ('Review', 'reviews / review_sha・状態'),
                ('ActionsRun', 'runs / run ID + attempt'), ('Job', 'runs[].jobs / run ID + attempt + job ID'), ('Commit', 'head_sha / base_sha / main_sha / run自身のhead_sha'),
                ('Branch', 'base / 統合先ref'), ('File', 'files / files_headが現headと一致する取得分'), ('FixedSHA', 'pins / 固定commit・取得元lock'),
                ('GeneratedArtifact', 'artifacts / 未取得は空配列とcoverageで保持'), ('Evidence', 'evidence・gaps / 証跡・不足'), ('Observation', 'captured_at・source_record / 観測と原文'),
                ('Task', 'tasks / 親の作業計画と観測を分離'), ('Snapshot', 'integration-audit/3 / 今回の観測集合'))
    relations = (('dependsOn', '始点が終点を待つ。順序に使用'), ('duplicates', '同じリポジトリで変更パスが重なったPRの組'),
                 ('changesFile', '現headの変更対象'), ('verified_by', 'PRからEvidenceへの参照。対象SHAは別のCommitで保持'),
                 ('derived_from', 'ObservationからSnapshotへの出典。生成物のSHAはgeneratedFrom'), ('observes', 'ObservationからPullRequestへ接続'),
                 ('blocks', 'dependsOnの逆向き。前提PRが依存するPRをブロック'), ('integrates_into', 'targetsBranch。統合先ブランチ'), ('same_as', '明示的同一性のみ。推測生成しない'),
                 ('supersedes', '明示的置換のみ。過去観測を削除しない'), ('has_status', '作業状態5種。CI結論と別。PR・Repositoryから時刻付きObservationへ接続'))
    stack = (('Python / 推奨', 'integration-audit/3 → audit → plan。graphlib.TopologicalSorter。標準ライブラリのみ'), ('Node → Python', '標準child_processから引数配列・stdin JSONで呼ぶ。グラフ処理は複製しない'),
             ('GraphQL / 任意', '収集層だけ。RESTと同じJSONへ正規化。認証・cursor・取得上限は取得側'), ('Python → Rust / 将来', '未実装・未計測。JSON契約を維持し、必要な計算だけsubprocess境界で交換'))
    return (f'<details id="ontology-design"><summary>🧠 オントロジー設計 / OnTautoLogy</summary><p>既存の監査・証跡からJSONを出力。グラフ処理は {_link("https://github.com/myon-bioinformatics/OnTautoLogy", "OnTautoLogy")} に集約。</p>'
            f"<p><a href=\"ontautology-snapshot.json\" download>⬇️ 連携JSON</a> · <small>{_e(len(snap.get('records') or []))} PR / {_e(snap.get('captured_at'))}。ブラウザの作業記録は混ぜない。</small></p>"
            + _plain(ui, ('エンティティ', '既存監査との対応'), entities) + _plain(ui, ('関係名', '意味'), relations) + _plain(ui, ('構成', '境界・採用条件'), stack)
            + '<p>OnTautoLogyのintegration-audit/3を使用。取得済みrun自身のSHA/attemptを保持し、未取得SHAをPR headで補完しない。'
              '固定SHA・生成物バイト・required checks・main包含の未確認はgapsへ保持。</p>'
            + _psw_parts.code_block('python -S tautolib/gh_audit.py audit ontautology-snapshot.json -o graph.json\npython -S tautolib/gh_audit.py plan graph.json\n'
                            '# UTF-8 JSONを標準入力へ渡す\npython -S tautolib/gh_audit.py audit - < ontautology-snapshot.json')
            + '<p><small>終了コード：0＝回答、1＝入力エラー、2＝回答あり・要確認。GraphQL／Rustの性能比較は未実測。</small></p></details>')


def _audit_view(ui, data):
    from pswlib import parts as _psw_parts
    counts = data['counts']
    rows, counts_facets = [], []
    for c in counts:
        total = (c.get('issues') or 0) + (c.get('pull_requests') or 0)
        verdict = '未取得・部分取得' if not c.get('complete') else '合算一致' if c.get('open_issues_count') == total and c.get('get_issues') == total else '差分あり'
        rows.append((_link('https://github.com/myon-bioinformatics/' + str(c['repository']), c['repository']), _e(c.get('open_issues_count')), _e(c.get('get_issues')),
                     _e(c.get('issues')), _e(c.get('pull_requests')),
                     f"{_tag(ui, verdict)}<br><small>{'取得範囲内で完了' if c.get('complete') else '継続取得が必要'} / {'今回' if c.get('fresh') else '保存済み'}</small>", _e(_when(c.get('checked')))))
        counts_facets.append({'verdict': [verdict] if verdict == '合算一致' else ['anomaly', verdict]})
    plan = data['plan']
    pins = data['pins']
    verdict_options = (('anomaly', '不一致・取得不能のみ'), ('合算一致', '合算一致'), ('差分あり', '差分あり'), ('未取得・部分取得', '未取得・部分取得'))
    html = ('<h2>🧮 Issue / PRの分離</h2><p><small>ℹ️ 合算 = Issue + PR。純IssueはPRを除外。</small></p>'
            + _psw_parts.records_board(_toolbar(ui, 'counts-list', 'counts', states=False, verdicts=verdict_options)
                               + _grid(ui, ('リポジトリ', 'open_issues_count', 'GET /issues', '純Issue', 'open PR', '整合', '🕒'), rows, label='件数', id='counts-list', row_facets=counts_facets), id='counts-board')
            + '<h2 id="dependencies">🔗 依存順序</h2>' + _psw_parts.notice('⚠️ 順序案。承認・CIは別確認。更新後に再計算。', tone='warn')
            + _plain(ui, ('順序', '対象', '前提'), [(i + 1, n, ', '.join(plan['edges'].get(n) or []) or '登録された前提なし') for i, n in enumerate(plan['order'])])
            + (f"<p>{_tag(ui, '循環')} {_e(' → '.join(plan['cycle']))}</p>" if plan['cycle'] else '')
            + (f"<p>{_tag(ui, 'ブロッカー')} {_e(', '.join(plan['blocked']))}</p>" if plan.get('blocked') else '')
            + '<h2>📌 固定SHA / vendor参照</h2><p><small>ビルド時の固定SHA。mainとの差は互換性の判定とは別。採用前にhash・CIを確認。</small></p>'
            + _psw_parts.records_board(_toolbar(ui, 'pins-list', 'pins', states=False, repos=sorted({p['repository'] for p in pins}, key=str.lower))
                               + _grid(ui, ('利用側 / 配置先', '供給元', '固定SHA', '比較main', '判定'),
                                       [(f"{_e(p.get('repository'))}<br>{_e(p.get('destination'))}", _e(p.get('source_repository')), f"<code>{_e(p.get('commit'))}</code>",
                                         f"<code>{_e(p.get('main_sha'))}</code>", f"{_e(p.get('freshness'))}<br>{_e(p.get('compatibility'))}") for p in pins],
                                       label='固定SHA', id='pins-list', row_facets=[{'repo': [p['repository']]} for p in pins]), id='pins-board')
            + '<h2>🏗️ 共通ビルダー / 生成カタログ / CI基準</h2>'
            + _plain(ui, ('対象', '確認結果', '次'), (('共通ビルダー', '📌 tools/uv_tool_build.py：既存証跡あり', '🔎 pin・hash・同梱module・CLI'),
                                                     ('生成カタログ', f"{(data.get('catalog') or {}).get('status') or '未取得'} / 観測親main {(data.get('catalog') or {}).get('ref') or '未取得'}",
                                                      (data.get('catalog') or {}).get('adoption') or '取得範囲を確認'),
                                                     ('Node 26', 'Node 26：Pages CIで検証', 'Node 26上で再確認'), ('Python 3.12+', 'Python 3.12+：対応基準', '3.12で互換性確認'),
                                                     ('setup-uv', '📌 version=latest', '🔎 全workflow・pinを確認'), ('依存削減', '✅ 追加依存なし', '🔎 描画・ビルド依存を確認'))))
    return html + _convergence(ui, data) + _ontology(ui, data)


def _ops_view(ui, data):
    from pswlib import parts as _psw_parts, shared as _psw_shared, sources as _psw_sources
    operations = data['operations']
    cards = []
    for i, r in enumerate(operations):
        slug = f'op-{i + 1}'
        details = (f"<p>現行：{_e(r.get('current'))}<br>目標：{_e(r.get('target'))}<br>不足：{_e(r.get('gap'))}<br>移管：{_e(r.get('transfer'))}</p>"
                   + (f"<h4>🧰 導入・更新・削除・確認</h4>{_psw_parts.code_block(r['maintenance'])}" if r.get('maintenance') else '')
                   + (f"<p>{_link(r['guide_url'], '📘 詳細ガイド・検証先')}</p>" if r.get('guide_url') else '')
                   + '<p>' + _link(f"https://github.com/myon-bioinformatics/{r.get('repo')}/blob/{r.get('source_sha')}/README.md", '📖 README')
                   + f" <code>{_e(r.get('source_sha'))}</code> 🕒 {_e(_when(r.get('checked_at')))}</p>")
        cards.append(f'<article class="ui-card" id="{slug}" data-ui-item data-status="{_token(ui, r.get("state"))}"' + _facets(ui, repo=[r['repo']]) + '>'
                     f"<p><small>{i + 1}. {_e(r.get('repo'))} / {_e(r.get('execution'))}</small></p><h3>{_e(r.get('title'))}</h3>"
                     '<dl class="ui-facts">' + ''.join(f'<dt>{k}</dt><dd>{_e(r.get(f))}</dd>' for k, f in (('📥', 'input'), ('📤', 'output'), ('🧩', 'dep'), ('🩹', 'failure'))) + '</dl>'
                     + _psw_parts.code_block(r.get('command') or '') + (f"<p><small>{_e(r['note'])}</small></p>" if r.get('note') else '')
                     + f'<details><summary>🧭 責務・検証・移管</summary>{details}</details>' + _editor(ui, r['id'], slug, r.get('state'), r.get('next')) + '</article>')
    flow = _psw_parts.scroll_html(''.join(f'<a class="ui-tag" href="#op-{i + 1}">{i + 1}. {_e(r.get("repo"))}</a> ' for i, r in enumerate(operations)), label='手順', kind='row')
    return (flow + '<p><small>プロジェクト別の実行例。実行範囲は各カードを確認。自動連結は未検証。</small></p>'
            + _psw_parts.records_board(_toolbar(ui, 'ops-list', 'ops', repos=sorted({r['repo'] for r in operations}, key=str.lower), records='ops-records.json')
                               + '<div id="ops-list" class="ui-grid">' + ''.join(cards) + '</div>', id='ops-board')
            + _psw_shared.module_script(_psw_sources.EMBEDDED_UI_JS + '\nbindCopy(document.getElementById("ops-board"));'))


def _research_view(ui, data):
    from pswlib import parts as _psw_parts
    a = data.get('research')
    if not a:
        return '<p>研究監査データ未取得。保存済みTOONの時刻を確認してください。</p>'
    rank, sources = {'ブロッカー': 0, '調査中': 1, '着手中': 2, '保留': 3, '完了': 4}, a.get('sources') or {}
    source_url = lambda key: (sources.get(key) or {}).get('url')
    from repo_cli import load_vendor_module
    toon = load_vendor_module('json_structure')
    observed = [r for r in data.get('integrations', []) if r['repository'] == 'Aoi']
    current = (observed[0]['head_sha'] if len(observed) == 1 and observed[0].get('branch') == 'main'
               and _full_sha(observed[0].get('head_sha')) else None)
    issue30 = ('<a href="#rec-Aoi-i30">共通台帳 Issue #30</a>' if any(r['id'] == 'Aoi#i30' for r in data['records'])
               else _link(source_url('issue30'), '共通台帳 Issue #30'))
    html = (_psw_parts.notice(f"⚠ 研究監査後にAoi mainが変わっています。研究監査main {a.get('main_sha')} / ビルドmain {current}。ケース専用再検証が必要です。", tone='warn')
            if current and current != a.get('main_sha') else
            _psw_parts.notice("一般監査でAoi mainを取得できません。保存記録を現mainの検証証跡にはできません。", tone='warn')
            if current is None else '')
    html += (f"<article class=\"ui-card\"><h2>🧬 研究登録・未解釈入力</h2><p>ケースごとに判定・根拠・導入・検証を分けて追跡。共通のPR・Issue・CI証跡は1件に集約。</p>"
             f"<p>{_psw_parts.badge('登録監査 6件・未完了', status='changed')} {_psw_parts.badge('Q5 保存時点の再検証待ち', status='changed')} {_psw_parts.badge('外部変更 0件')}</p>"
             f"<p><small>研究監査 🕒 {_e(_when(a.get('observed_at')))} · 親子監査 🕒 {_e(_when(data.get('built_at')))}。研究ケースの再実行は含まない。</small></p></article>"
             '<article class="ui-card"><h2>⚠ #42：当時と現在を区別</h2><p><b>2026-10-16の検証記録：</b>実装・同一head検証済み。Draft・未マージ・main未導入。</p>'
             '<p><b>保存済み監査時点のGitHub確認：</b>#42はclosed / Draft / 未マージ。後継#46は10月17日にマージ済み。#42のheadは保存時点のmainの祖先で、原文/span保持コードも存在します。「main未導入」を現在の状態としては扱いません。</p>'
             f"<p>{_link(source_url('pr42'), 'Aoi #42')} · {_link(source_url('pr46'), '後継 #46')} · {issue30}</p>"
             f"<dl class=\"ui-facts\"><dt>#42 検証対象head</dt><dd><code>{_e(a.get('head_sha'))}</code></dd><dt>研究監査で確認したmain</dt><dd><code>{_e(a.get('main_sha'))}</code></dd></dl>"
             '<p><small>旧head CI：CI / Links success。保存時点main：pytest 3.11〜3.15 success（個別check取得）。ケースごとの新規実行・CLI／ログ／受領記録の採取は未実施。</small></p></article>')
    cards = []
    for c in sorted(a.get('cases') or [], key=lambda c: (rank.get(c.get('state'), 1), c['id'])):
        fields = ({'registration_status': c.get('registration_status'), 'registration_reason': c.get('reason'), 'registration_evidence': c.get('registration_evidence'),
                   'independently_confirmed': c.get('independently_confirmed'), 'E/P契約': c.get('contract'), 'JSONL・表示・cache整合': c.get('consistency'),
                   '成立率・判例不変': c.get('invariance')} if c.get('registration_status') else c.get('input_contract') or {})
        history, timeline = c.get('history') or [], []
        for i, e in enumerate(history):
            changed = lambda k: ' class="ui-changed"' if i and history[i - 1].get(k) != e.get(k) else ''
            timeline.append((f"{_tag(ui, e.get('state'))}", f'<span{changed("summary")}>{_e(e.get("at"))}<br>{_e(e.get("summary"))}</span>',
                             f'<small{changed("scope")}>{_e(e.get("scope"))}</small>',
                             f'<code{changed("head_sha")}>{_e(e.get("head_sha") or "未取得")}</code><br><code{changed("main_sha")}>{_e(e.get("main_sha") or "当時未取得")}</code>'))
        related = [sources[k] for k in c.get('source_ids') or [] if k in sources]
        cards.append(f'<article class="ui-card" id="case-{_slug(c["id"])}" data-ui-item data-status="{_token(ui, c.get("state"))}"'
                     + _facets(ui, open=['done' if c.get('state') == '完了' else 'open']) + '>'
                     f"<h3>{_e(c['id'])} · {_e(c.get('title'))}</h3><p>{_tag(ui, c.get('state'))} {_e(c.get('registration_status') or c.get('parse_status') or '未確認')}"
                     f" <small>{_e(c.get('reason'))}</small></p><p><small>🧾 {_e(' / '.join(c.get('gaps') or []))}<br>➡️ {_e(c.get('next'))}</small></p>"
                     f"<details{' open' if c['id'] == 'E25' else ''}><summary>🔍 監査項目・手順・時系列</summary>"
                     + _grid(ui, ('監査項目', '値・確認範囲'), [(_e(k), f'<pre class="ui-output">{_e(toon.dump_toon(v) if isinstance(v, (dict, list)) else v)}</pre>')
                                                          for k, v in fields.items()], label='監査項目')
                     + '<h4>➡️ 次の確認手順</h4><ol>' + ''.join(f'<li>{_e(s)}</li>' for s in c.get('steps') or []) + '</ol>'
                     + f"<p>🔗 {' / '.join(_link(s.get('url'), s.get('title')) for s in related)}</p><h4>🕰️ 時系列（前回から変わった欄に印）</h4>"
                     + _grid(ui, ('状態', '日時・要約', '範囲', 'head / main'), timeline, label='時系列') + '</details></article>')
    html += ('<h2>🔎 未完了・証跡不足から確認</h2>'
             + _psw_parts.records_board(_toolbar(ui, 'research-list', 'research', past=('open', '✅ 完了も', 'open'))
                                + '<p><a href="research-audit.toon" download>⬇️ 研究監査TOON</a> · <a href="research-audit.json" download>JSON（同じTOONから生成）</a></p><div id="research-list" class="ui-grid">' + ''.join(cards) + '</div>', id='research-board'))
    html += ('<h2>🧾 共通証跡 / 同一head・main</h2><p><small>各ケースから参照する共通記録。CI成功だけで登録監査や研究の独立確認を完了にしない。</small></p>'
             + _grid(ui, ('証跡', '対象SHA / 範囲', '結果・限界'), [(_link(s.get('url'), s.get('title')), f"<code>{_e(s.get('sha') or '番号で関連付け / SHAなし')}</code>", _e(s.get('result')))
                                                         for s in sources.values()], label='共通証跡')
             + f"<details><summary>✅ 保存時点mainの個別checks（{len(a.get('checks') or [])}件）</summary>"
             + _grid(ui, ('check', '結果', '対象SHA'), [(_link(c.get('url'), c.get('name')), _e(c.get('conclusion') or c.get('status')), f"<code>{_e(c.get('head_sha'))}</code>")
                                                     for c in a.get('checks') or []], label='checks') + '</details>')
    return html


def _records_view(ui, data):
    from pswlib import parts as _psw_parts
    c = data.get('comparison') or {}
    if c.get('available'):
        diff_entries = (
            [(r.get('repository'), (_link(r.get('url'), r.get('id')), '➕ 追加', '—', _e(r.get('title')))) for r in c['added']]
            + [(r.get('repository'), (_link(r.get('url'), r.get('id')), _e(k), f"<code>{_e(v.get('before'))}</code>", f"<code>{_e(v.get('after'))}</code>"))
               for r in c['changed'] for k, v in (r.get('changes') or {}).items()]
            + [(r.get('repository'), (_link(r.get('url'), r.get('id')), '❔ 一覧から不在', _e(r.get('title')), 'closureは証跡で確認')) for r in c['absent']]
        )
        diffs = [row for _, row in diff_entries]
        diff_repos = sorted({repo for repo, _ in diff_entries if repo}, key=str.lower)
        diff_facets = [{'repo': [repo]} if repo else {} for repo, _ in diff_entries]
        diff_block = (
            _psw_parts.records_board(
                _toolbar(ui, 'records-diff-list', 'records-diff', states=False, repos=diff_repos)
                + _grid(ui, ('対象', '差分', '前回', '今回'), diffs, label='差分', id='records-diff-list', row_facets=diff_facets),
                id='records-diff-board')
            if diffs else _grid(ui, ('対象', '差分', '前回', '今回'), diffs, label='差分')
        )
        html = (f"<h2>🆚 前回公開との差分</h2><p><small>{_e(_when(c.get('previous_at')))} → {_e(_when(c.get('current_at')))}。不在はclosed・mergedと断定しない。</small></p>"
                + diff_block + '<h2>🔢 件数の変化</h2>'
                + _plain(ui, ('repo', '集計', '前回', '今回'), [(r.get('repository'), k, v.get('before'), v.get('after')) for r in c.get('counts') or [] for k, v in (r.get('changes') or {}).items()]))
    else:
        html = '<h2>🆚 前回公開との差分</h2><p>比較元なし。次回公開から比較します。</p>'
    changes = [(_e(x.get('id')), _e(x.get('change')), f"<code>{_e(x.get('before'))}</code>", f"<code>{_e(x.get('after'))}</code>") for x in data['changes']]
    changes_block = (
        _psw_parts.records_board(
            _toolbar(ui, 'records-list', 'records', states=False)
            + _grid(ui, ('対象', '差分', '前回', '今回'), changes, label='証跡の差分', id='records-list'),
            id='records-board')
        if changes else _grid(ui, ('対象', '差分', '前回', '今回'), changes, label='証跡の差分')
    )
    html += ('<h2>🧾 保存済み証跡との差分</h2>'
             + changes_block
             + '<h2>📍 作業記録</h2><p>📍 状態と ➡️ 次アクションはこのブラウザに残る（GitHub状態とは別）。持ち出しは 🔎 優先確認・▶️ 実行手順の ↓ JSON、戻すのは ↑ JSON。</p>'
             + '<h2 id="history">🗓️ 週次スナップショット</h2>' + _plain(ui, ('週', '🕒'), [(w.get('week'), _when(w.get('at'))) for w in (data.get('history') or {}).get('weeks') or []]))
    return html


def _plan_view(ui, data):
    from pswlib import parts as _psw_parts
    steps = (('調査中', '取得範囲とSHAを固定', '🔎 ビルド時の監査値。消失PRのclosureを確認。'), ('ブロッカー', '失敗・競合・レビューを先に確認', '🔎 head・run/attempt/job・必須CI・承認・期待SHA。'),
             ('調査中', '依存順序を再計算', '🔗 TopologicalSorter：順序・循環。重複ファイル・統合先を確認。'),
             ('着手中', 'CLIの受渡しを確認', '▶️ ErrorRoadRunner → olnm → BlueProbe → QueRyu/xprobe → 分析 → DRAgoWing。'),
             ('完了', '共通UIで組む', '🧰 PySaiyanWeBoo の views・records（🔎 🏷️ 📍 ↓↑）・code block、サイト共通のヘッダーと 🚪。この画面の独自スクリプト・独自のリンク列なし。GitHub判定は親で管理。'),
             ('保留', '受入検証とPages差分確認', '🔎 Node 26 / Python 3.12+ / setup-uv / 狭幅 / 公開後CI。'))
    cards = ''.join(f'<article class="ui-card" data-ui-item><p>{i + 1}. {_tag(ui, s)}</p><h3>{_e(t)}</h3><p>{_e(n)}</p></article>' for i, (s, t, n) in enumerate(steps))
    return (_psw_parts.records_board(_toolbar(ui, 'plan-list', 'plan', states=False) + '<div id="plan-list" class="ui-grid">' + cards + '</div>', id='plan-board')
            + '<h2>🧭 画面・担当</h2>'
            + _plain(ui, ('表示', '統合先 / 所有する情報', '再利用・移管先'), (('GitHub証跡・PR一覧', 'Issue/PR：repo・番号。証跡：SHA・run/attempt/job。', 'GitHub固有のモデルは利用側'),
                                                                     ('親子監査', '件数・固定SHA・vendor・ビルダー・カタログ', '既存の監査データとTopologicalSorterを再利用'),
                                                                     ('各ツール運用', 'コマンド・入出力・失敗確認・担当', 'READMEと固定SHAを参照'),
                                                                     ('作業記録', '5状態・次アクション（ブラウザ内）', 'records の ↓↑ JSON'),
                                                                     ('共通UI', 'PySaiyanWeBoo の views・records・code block', '描画は Python（組み立て時）')))
            + f"<h2>🔍 監査詳細</h2><p><a href=\"report.html\">📄 監査・fleetの生成レポート</a> · {_link('https://myon-bioinformatics.github.io/myon-bioinformatics/', '親Pages')} · "
            + _link(f"https://github.com/myon-bioinformatics/myon-bioinformatics/tree/{data['source']['parent_main']}/scripts/unified_operations.py", '確認したmainの描画') + '</p>')


def _artifacts_view(ui, data):
    from pswlib import parts as _psw_parts
    report = data.get('pages_links')
    html = '<h2>🔗 Pagesサイト間のリンク検証</h2>'
    if not report:
        html += '<p>検証データ未取得</p>'
    else:
        statuses = {'available': '取得済み', 'partial': '一部検証', 'unavailable': '取得不能', 'missing_file': 'ファイルなし', 'missing_anchor': 'アンカーなし',
                    'target_unavailable': '参照先Artifact取得不能', 'anchor_unverified': 'アンカー未検証'}
        s = report['summary']
        sites = report['sites']
        site_rows = [(_e(r.get('repository') or r.get('base_url')), _e(statuses.get(r.get('status'))), _e(r.get('file_count')), _e(r.get('html_count')), _e(r.get('head_sha') or '—'),
                      _link(r['artifact_url'], 'Artifact') if r.get('artifact_url') else '—') for r in sites]
        site_repos = sorted({r['repository'] for r in sites if r.get('repository')}, key=str.lower)
        site_facets = [{'repo': [r['repository']]} if r.get('repository') else {} for r in sites]
        sites_block = (
            _psw_parts.records_board(
                _toolbar(ui, 'artifacts-sites-list', 'artifacts-sites', states=False, repos=site_repos)
                + _grid(ui, ('サイト', 'Artifact', 'ファイル', 'HTML', '対象SHA', '証跡'), site_rows, label='サイト', id='artifacts-sites-list', row_facets=site_facets),
                id='artifacts-sites-board')
            if site_rows else _grid(ui, ('サイト', 'Artifact', 'ファイル', 'HTML', '対象SHA', '証跡'), site_rows, label='サイト')
        )
        html += (f"<p>🕒 {_e(_when(report.get('generated_at')))} · {_e(s.get('in_scope_references'))} 参照 · ファイルなし {_e(s.get('missing_file'))} · アンカーなし {_e(s.get('missing_anchor'))}"
                 f" · 参照先未検証 {_e((s.get('target_unavailable') or 0) + (s.get('anchor_unverified') or 0))}</p>"
                 + sites_block
                 + _grid(ui, ('判定', '参照元', '参照先'), [(_e(statuses.get(r.get('status'))), _link(r.get('source_url'), r.get('source_url')), _e(r.get('target_url'))) for r in report['findings']], label='判定'))
    inspections = data.get('pages_inspections') or []
    rows = [(_e(r.get('repository')), _e(r.get('status')), _e(r.get('head_sha') or '未取得') + ('（過去SHA）' if r.get('current_main') is False else ''), _e(r.get('workflow_status') or '未取得'),
             _e(r.get('browser_status')), _link(r['report_url'], '報告Artifact') if r.get('report_url') else _link(r['url'], 'Actions') if r.get('url') else '未取得')
            for r in inspections]
    repo_options = sorted({r['repository'] for r in inspections if r.get('repository')}, key=str.lower)
    inspection_facets = [{'repo': [r['repository']]} if r.get('repository') else {} for r in inspections]
    inspections_block = (
        _psw_parts.records_board(
            _toolbar(ui, 'artifacts-list', 'artifacts', states=False, repos=repo_options)
            + _grid(ui, ('リポジトリ', '検査報告', '対象SHA', 'CI', '公開後ブラウザ', '証跡'), rows, label='公開Artifact', id='artifacts-list', row_facets=inspection_facets),
            id='artifacts-board')
        if rows else _grid(ui, ('リポジトリ', '検査報告', '対象SHA', 'CI', '公開後ブラウザ', '証跡'), rows, label='公開Artifact')
    )
    return html + '<h2>📦 公開Artifact検査</h2>' + inspections_block


def _tasks_view(ui, data):
    from pswlib import forms as _psw_forms, parts as _psw_parts
    d = data.get('development_tasks')
    if not d or d.get('schema') != 'development-tasks/1':
        return '<p>公開用スナップショット未取得。ChatGPTタスクのライブ状態ではありません。</p>'
    info = d.get('capacity') or {}
    used, limit = info.get('active'), info.get('limit')
    free = limit - used if all(isinstance(n, int) and not isinstance(n, bool) for n in (used, limit)) and limit >= used else '未確認'
    tasks = [(f"<b>{_e(t.get('title'))}</b><br><small>{_e(t.get('schedule') or '')}</small>", _tag(ui, t.get('state')), _e(t.get('summary') or ''), _e(' / '.join(t.get('merged_from') or []) or '—'))
             for t in d.get('tasks') or []]
    pr_tracking = d.get('pr_tracking') or []
    prs = []
    for p in pr_tracking:
        live = next((r for r in data['records'] if r['repository'] == p.get('repository') and r['number'] == p.get('number') and r.get('kind') == 'pr'), None)
        progress = ('GitHub観測：マージ済み' if live.get('merged') else 'GitHub観測：open' if live.get('github_state') == 'open' else 'GitHub観測：' + str(live.get('github_state') or '不明')) if live else '今回のPR観測なし'
        prs.append((_link(p.get('url'), f"{p.get('repository')} #{p.get('number')}"), _tag(ui, p.get('state')), f"<code>{_e(p.get('expected_sha') or '—')}</code>", _e(p.get('next')), _e(progress)))
    tasks_block = (
        _psw_parts.records_board(
            _toolbar(ui, 'tasks-list', 'tasks', states=False)
            + _grid(ui, ('タスク / 頻度', '状態', '対象', '集約元（停止済み）'), tasks, label='タスク', id='tasks-list'),
            id='tasks-board')
        if tasks else _grid(ui, ('タスク / 頻度', '状態', '対象', '集約元（停止済み）'), tasks, label='タスク')
    )
    pr_repos = sorted({p['repository'] for p in pr_tracking if p.get('repository')}, key=str.lower)
    pr_facets = [{'repo': [p['repository']]} if p.get('repository') else {} for p in pr_tracking]
    prs_block = (
        _psw_parts.records_board(
            _toolbar(ui, 'tasks-pr-list', 'tasks-pr', states=False, repos=pr_repos)
            + _grid(ui, ('対象', '作業状態', '承認対象SHA', '残る確認', 'PR取得状況'), prs, label='PR監視', id='tasks-pr-list', row_facets=pr_facets),
            id='tasks-pr-board')
        if prs else _grid(ui, ('対象', '作業状態', '承認対象SHA', '残る確認', 'PR取得状況'), prs, label='PR監視')
    )
    return (f"<p><small>公開GitHub開発関連のみ。{_e(d.get('captured_at'))} 時点の手動記録（ChatGPTの自動化API・GitHubの現在状態と同期しない）。作業状態とPRのCI結論は別。</small></p>"
            + _psw_forms.stat_tiles((('🗂️ 登録済み（記録時点）', f'{used} / {limit}'), ('🪑 空き枠（記録時点）', free)))
            + '<h3>🧺 集約済みタスク</h3>' + tasks_block
            + '<h3>👀 PR監視・公開後検証</h3>' + prs_block
            + '<p><small>更新は 📜 site/ui/development-tasks.toon を編集し、次回のPagesビルドで反映。非公開のタスクID・指示本文・認証情報は収録しない。</small></p>')


# 🧰 The site's pages, named once: the shared 🚪 leads to them from every page, so no page keeps a list of links of its own.
SITE_PAGES = (('🛰️ 継続監査', 'index.html'), ('📄 レポート', 'report.html'), ('🗃️ フォーマットラボ', 'tools/format-lab/index.html'),
              ('🗜️ 圧縮', 'compaction.html'), ('📏 ベンチ', 'nano-environment-benchmarks.html'))


def site_chrome(ui, page, path='index.html'):
    """🧰 The header, side and foot every page of this site carries, on a built page at ``path`` (PySaiyanWeBoo's add_site_chrome), as
    on every other site of the owner's: the header has the way back (🏠 the portfolio, 🐙 this repository on GitHub), ⭐ ⚙️ 🌐 and ☰ the
    page's own sections (the view that shows); 🚪 at the foot is the pull-down of the site's pages (this one marked), then the way out."""
    from pswlib.chrome import add_site_chrome

    at = lambda target: ('' if (way := posixpath.relpath(target, posixpath.dirname(path) or '.')).startswith('.') else './') + way
    back = [(('🏠', ' ', 'ポートフォリオ'), 'https://myon-bioinformatics.github.io/'),
            (('🐙', ' ', 'GitHub リポジトリ'), 'https://github.com/myon-bioinformatics/myon-bioinformatics')]
    pages = [(label.partition(' '), at(href)) for label, href in SITE_PAGES]
    return add_site_chrome(page, [{'label': ' '.join(label[::2]), 'href': href} for label, href in back], title='AUDIT',
                              site={'door': [{'emoji': label[0], 'label': label[2], 'href': href} for label, href in pages + back],   # 🚪 this site's pages first (its own home leads), then the way out
                                    'here': at(path), 'favicon': at('favicon.png')})


def dashboard_page(ui, data, *, verdicts, theme='green', head=''):
    """🛰️ index.html: the views (queue first) around one 🏠 list, drawn from ``data`` (view_data's dictionary); ``head`` joins the
    document's head (the site's favicon links)."""
    from pswlib import components as _psw_components, parts as _psw_parts, shared as _psw_shared, sources as _psw_sources
    from pswlib.page import render_document

    if data.get('schema') != 'integrated-operations/1':
        raise ValueError('integrated-operations/1 のデータが必要です')
    views = (('queue', '🔎 優先確認', 'CI・競合・レビュー・SHA', lambda: _queue_view(ui, data, verdicts)),
             ('overview', '▥ リポジトリ概要', '件数・main CI', lambda: _overview_view(ui, data, verdicts)),
             ('audit', '🔗 監査・依存', '件数・固定SHA・vendor・収束', lambda: _audit_view(ui, data)),
             ('ops', '▶️ 実行手順', 'コマンド・入出力・検証', lambda: _ops_view(ui, data)),
             ('research', '🧬 Aoi研究監査', '登録根拠・未解釈入力・時系列', lambda: _research_view(ui, data)),
             ('records', '📝 記録・差分', '前回との差分・作業記録・週次', lambda: _records_view(ui, data)),
             ('plan', '📋 再編・実行順序', '担当・確認順序', lambda: _plan_view(ui, data)),
             ('artifacts', '📦 公開Artifact', '検査報告・リンク検証', lambda: _artifacts_view(ui, data)),
             ('tasks', '🗂️ 開発タスク', '集約・監視（手動記録）', lambda: _tasks_view(ui, data)))
    documents = [{'source': f'index.html#{name}', 'title': title, 'about': about,
                  'document': render_document(trusted_html='<main class="ui-page">' + _psw_parts.page_heading(title, lead=about, level=2) + draw() + '</main>', title=title)}
                 for name, title, about, draw in views]
    title = '🛰️ 継続監査'                       # 🏷️ the tab reads the same as the h1 (🏠 sets document.title from it)
    parts = _psw_components.component_parts('views', documents, at='index.html', home={'title': title, 'about': data.get('coverage') or ''})
    heading = _psw_parts.page_heading(title, eyebrow='myon-bioinformatics', stamp={'label': '🕒', 'value': _when(data.get('built_at'))})
    body = ('<div class="ui-page">' + heading + '</div>' + parts['html'] + '<div class="ui-page"><p><a href="audit.md" download>💾 Markdown＋TOON</a></p>'
            + f"<small>🔒 外部変更なし · {_e(data.get('coverage'))}</small></div>"   # 🦶 one <footer>: PSWB's 🚪 foot (#687)
            '<script type="module" src="pswb-records.js"></script>' + _psw_shared.module_script(parts['js']) + '<script type="module" src="pswb-scroll.js"></script>')
    page = render_document(trusted_html=body, title=title, theme=theme, css=_psw_sources.bundled_css() + parts['css']).replace('</title>', '</title>' + head, 1)
    return site_chrome(ui, page)                # 🧰 the views' names are ☰'s and 🏠's list; the site's other pages are the header's and 🚪's


_HISTORY_INTERN_SCHEMA = 'history-intern/1'
_HISTORY_INTERN_KEYS = frozenset({'schema', 'strings', 'body'})


def _intern_history(history):
    """Deduplicate repeated long string values within ``history`` into a local string table."""
    if not isinstance(history, dict) or not isinstance(history.get('weeks'), list) or not history['weeks']:
        return history
    freq = Counter()

    def count(value):
        if isinstance(value, str) and len(value) >= 16:
            freq[value] += 1
        elif isinstance(value, list):
            for item in value:
                count(item)
        elif isinstance(value, dict):
            for item in value.values():
                count(item)

    count(history)
    table = [text for text, hits in freq.most_common() if hits >= 2 and hits * (len(text) - 6) > len(text) + 12]
    if not table:
        return history
    index = {text: f'@{i}' for i, text in enumerate(table)}

    def encode(value):
        if isinstance(value, str):
            ref = index.get(value)
            if ref is not None:
                return ref
            if value.startswith('@'):
                return '@@' + value[1:]
            return value
        if isinstance(value, list):
            return [encode(item) for item in value]
        if isinstance(value, dict):
            return {key: encode(item) for key, item in value.items()}
        return value

    return {'schema': _HISTORY_INTERN_SCHEMA, 'strings': table, 'body': encode(history)}


def _deintern_history(history):
    """Restore a ``history-intern/1`` object strictly and losslessly."""
    if not isinstance(history, dict) or history.get('schema') != _HISTORY_INTERN_SCHEMA:
        return history
    if set(history.keys()) != _HISTORY_INTERN_KEYS:
        raise ValueError('invalid history-intern envelope keys')
    strings = history.get('strings')
    body = history.get('body')
    if not isinstance(strings, list) or not all(isinstance(item, str) for item in strings):
        raise ValueError('invalid history string table')
    if not isinstance(body, dict) or body.get('schema') == _HISTORY_INTERN_SCHEMA:
        raise ValueError('invalid history-intern body')
    limit = len(strings)

    def decode(value):
        if isinstance(value, str):
            if value.startswith('@@'):
                return '@' + value[2:]
            if value.startswith('@'):
                token = value[1:]
                if not (token and token.isascii() and token.isdigit() and (token == '0' or not token.startswith('0'))):
                    raise ValueError('invalid history string reference')
                pos = int(token)
                if pos >= limit:
                    raise ValueError('history string reference out of range')
                return strings[pos]
            return value
        if isinstance(value, list):
            return [decode(item) for item in value]
        if isinstance(value, dict):
            return {key: decode(item) for key, item in value.items()}
        return value

    return decode(body)


def audit_markdown(data, markdown_table):
    """Publish the existing audit projection as a readable summary and one lossless TOON block."""
    from repo_cli import load_vendor_module

    integrations = data['integrations']
    c004 = data.get('c004_producer_steps')
    # Normalize exactly as the former JSON export (including tuple-to-array).
    # Retain every field rather than publishing a second subset.
    payload = json.loads(json.dumps(data, ensure_ascii=False, allow_nan=False))
    if 'history' in payload:
        payload['history'] = _intern_history(payload['history'])
    toon = load_vendor_module('json_structure').dump_toon(payload)
    rows = [(row['repository'], row.get('head_sha'), len(row.get('evidence') or []), row.get('next'))
            for row in integrations]
    producer = ''
    if c004 and c004.get('reason') != 'outside_audit_scope':
        scopes = ', '.join(f"Python {r['python']}: {r['state']}" for r in c004['scopes'])
        outcome = scopes or c004.get('reason', 'unknown')
        run = f" ([run / attempt]({c004['url']}))" if c004.get('url') else ''
        producer = (f"### Aoi C004 提供元のCIステップ{run}\n\n"
                    f"{outcome}。成果物ZIPの取得・原本の独立照合は未実施。\n\n")
    comparisons = []
    for row in integrations:
        for report in row.get('evidence') or []:
            performance = (report.get('receipt') or {}).get('performance')
            if performance:
                def display(value):
                    return escape(str(value)).replace('\n', ' ').replace('\r', ' ')
                receipt = report['receipt']
                comparisons.append(markdown_table(('比較条件', '記録元', 'run / attempt', '実行範囲'), [
                    (display(_performance_context(performance)), display(report.get('source') or '未取得'),
                     display(f"{receipt.get('run_id')} / {receipt.get('attempt')}"), display(receipt.get('scope') or '未取得'))]))
                comparisons.append(markdown_table(('repo / 観測元SHA', *_PERFORMANCE_HEADERS),
                    [(display(f"{row['repository']} / {report['sha']}"), *(display(v) for v in lane))
                     for lane in _performance_rows(performance)]))
    comparison = ('\n\n## 性能比較（提供元報告）\n\n' + '\n\n'.join(comparisons)
                  if comparisons else '\n\n## 性能比較\n\n未測定（構造化された性能比較証跡未取得）。')
    return ('# 継続監査\n\n'
            '総括：横断試験の実行・検証はAoiと各提供元、観測・照合と公開は親の既存監査に集約。'
            'CI結論と提供元の個別検査は独立。未取得は成功ではない。'
            '記録数は保存済み報告の数（旧SHAを含む）であり、検証成功数ではない。\n\n'
            + producer
            + markdown_table(('repo', 'main_sha', 'records', 'next'),
                             [tuple('未取得' if v is None else str(v).replace('\n', ' ').replace('\r', ' ') for v in row)
                              for row in rows])
            + comparison
            + '\n\n## 観測明細（TOON）\n\n'
            '同じビルドの監査データ全体を収録。'
            '提供元判定（receipt.checks.status）、観測run、成果物一致・不一致・未取得は独立したまま保持する。\n\n'
            + '```toon\n' + toon + '```\n')


def read_audit_markdown(markdown):
    """Read the sole TOON audit projection with the existing vendor readers."""
    from repo_cli import load_vendor_module

    blocks = load_vendor_module('markdown').extract_code_blocks(markdown)
    originals = [b['code'] for b in blocks if b['info'] == 'toon']
    if len(originals) != 1:
        raise ValueError('expected one audit TOON block')
    data = load_vendor_module('json_structure').parse_toon(originals[0])
    if not isinstance(data, dict) or data.get('schema') != 'integrated-operations/1':
        raise ValueError('invalid unified audit TOON')
    if 'history' in data:
        data['history'] = _deintern_history(data['history'])
    return data


def write_workspace(snapshot, evidence, history, stage, source_root, previous=None, ui=None, head=''):
    """🛰️ index.html, audit.md and ontautology-snapshot.json in ``stage``; ``ui`` is PySaiyanWeBoo."""
    folder = Path(source_root) / 'site/ui'
    operations = _read_toon(folder / 'operations-data.toon') if (folder / 'operations-data.toon').exists() else []
    data = view_data(snapshot, evidence, history, operations, previous)
    research = folder / 'research-audit.toon'
    if research.exists():
        data['research'] = _read_toon(research)
        if not isinstance(data['research'], dict) or data['research'].get('schema') != 'aoi-research-audit/1':
            raise ValueError('invalid research audit TOON')
        # The Pages JSON download is a derived format, not another authored record.
        (Path(stage) / research.name).write_bytes(research.read_bytes())
        (Path(stage) / 'research-audit.json').write_text(
            json.dumps(data['research'], ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    task_snapshot = folder / 'development-tasks.toon'
    if task_snapshot.exists():
        data['development_tasks'] = load_development_tasks(task_snapshot)
    ui = ui or importlib.import_module('pysaiyanweboo')
    verdicts = prepare_queue(data)
    from repo_cli import load_vendor_module
    (Path(stage) / 'audit.md').write_text(
        audit_markdown(data, load_vendor_module('markdown').table), encoding='utf-8')
    (Path(stage) / 'index.html').write_text(dashboard_page(ui, data, verdicts=verdicts, head=head), encoding='utf-8')
    (Path(stage) / 'ontautology-snapshot.json').write_text(
        json.dumps(data['aoi_integration'], ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return data




