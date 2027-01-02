#!/usr/bin/env python3
"""Publishable audit build, Python 3.12+ standard library only.

No writes to GitHub. On any incomplete observation the deployed site is retained.
"""
from __future__ import annotations
import argparse
import contextlib
import contextvars
import copy
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import gzip
import html
import re
import datetime as dt
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
import ci_status as ci
import vendor_consumers

MAX_BYTES = 32_000_000
BASE_URL = 'https://myon-bioinformatics.github.io/myon-bioinformatics'


THEME = 'green'  # the PySaiyanWeBoo token theme of every page this build draws (🛰️ index.html, the 📏 ledger)


# Domain evidence stays in the parent; presentation uses the adopted PSWB helpers.
PSWB_TARGETS = (('Aoi', 188), ('markdown', 149), ('ascii_artist', 78),
                ('MAKIMONO', 209), ('myon-bioinformatics.github.io', 109),
                ('BrowserTestKit', 170), ('PySaiyanWeBoo', 141), (ci.OWNER, 262))


class _Timings:
    """Phase wall-clock + request counts; one JSON line per finished phase.

    Emitted as each phase finishes so a failed build still leaves the
    completed phases (and where the time went) in the log. Timings live
    only in the log / final JSON line, never in the snapshot or history.
    """

    def __init__(self, clock=time.perf_counter, emit=print):
        self.clock, self.emit = clock, emit
        self.started = clock()
        self.phases, self.current = [], None
        self.repositories = {}
        self._requests = threading.Lock()  # workers of one phase count their requests together

    @contextlib.contextmanager
    def phase(self, name):
        parent = self.current
        start, self.current = self.clock(), {'name': name, 'requests': 0, 'request_seconds': 0.0}
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            row = {**self.current, 'seconds': round(self.clock() - start, 3)}
            row['request_seconds'] = round(row['request_seconds'], 3)
            if failed:
                row['failed'] = True
            self.phases.append(row)
            if 'git' in row:
                git_seconds = sum(g['seconds'] for g in row['git'].values())
                row['outside_git_seconds'] = round(max(0, row['seconds'] - git_seconds), 3)
                for bucket in row['git'].values():
                    bucket['seconds'] = round(bucket['seconds'], 3)
            self.current = parent
            self.emit(json.dumps({'phase': row}, ensure_ascii=False))

    @contextlib.contextmanager
    def git_operation(self, kind):
        """Aggregate Git subprocess wall time without logging arguments or paths."""
        row = self.current
        outcome = {'failed': True}
        if row is None:
            yield outcome
            return
        start = self.clock()
        try:
            yield outcome
        finally:
            bucket = row.setdefault('git', {}).setdefault(
                kind, {'calls': 0, 'seconds': 0.0, 'nonzero_or_exception': 0})
            bucket['calls'] += 1
            bucket['seconds'] += self.clock() - start
            bucket['nonzero_or_exception'] += int(outcome['failed'])

    def note_request(self, seconds):
        with self._requests:
            if self.current is not None:
                self.current['requests'] += 1
                self.current['request_seconds'] += seconds

    def record_repository(self, section, repository, seconds):
        with self._requests:
            self.repositories.setdefault(section, []).append(
                {'repository': repository, 'seconds': round(seconds, 3)})

    def summary(self):
        slowest = {}
        for section, rows in self.repositories.items():
            slowest[section] = {
                'repositories': len(rows),
                'total_seconds': round(sum(r['seconds'] for r in rows), 3),
                'slowest': sorted(rows, key=lambda r: -r['seconds'])[:5],
            }
        return {'schema': 'build-timings/1',
                'total_seconds': round(self.clock() - self.started, 3),
                'phases': self.phases,
                'slowest_repositories': slowest}


def pswb_migration(snapshot, fetch, *, map_repositories=map):
    """Observe the eight named PRs even after closure. No cached success fallback."""
    import base64
    at = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    result = {'schema': 'pswb-migration/1', 'checked_at': at, 'rows': []}
    integrations = {r['repository']: r for r in snapshot.get('integrations', [])}
    if not all(repo in integrations for repo, _ in PSWB_TARGETS):
        return None  # scoped builds do not probe repositories outside their inventory
    parent_sha = integrations[ci.OWNER].get('head_sha')
    result['registry_main'] = parent_sha
    try:
        root = f'/repos/{ci.OWNER}/{ci.OWNER}/contents'
        listing = fetch(f'{root}?ref={parent_sha}')
        if not isinstance(listing, list):
            raise ValueError('invalid parent root listing')
        registry_path = vendor_consumers.revision_registry_path(
            {item['path'] for item in listing if item['type'] == 'file'})
        content = fetch(f'{root}/{registry_path}?ref={parent_sha}')
        registry = vendor_consumers.parse_revision_registry(
            base64.b64decode(content['content']), registry_path)['consumers']
        result['registry_blob'] = content['sha']
    except (ValueError, KeyError, RuntimeError, OSError, TypeError):
        registry = None
    # Registry and observed default heads are read-only inputs. Each row owns
    # its own requests, including the final head/state revalidation.
    def observe(target):
        repo, number = target
        root = f'/repos/{ci.OWNER}/{repo}'
        row = {'repository': repo, 'number': number, 'url': f'https://github.com/{ci.OWNER}/{repo}/pull/{number}',
               'checked_at': at, 'stage': 3 if repo == 'PySaiyanWeBoo' else 1 if repo == ci.OWNER else 2,
               'dependencies': [f'{name}#{num}' for name, num in PSWB_TARGETS if name != repo] if repo == 'PySaiyanWeBoo' else [],
               'state': '調査中', 'next': '最新head・main・登録証跡を取得'}
        try:
            if not parent_sha or registry is None:
                raise ValueError('registry unavailable')
            main = integrations[repo]['head_sha']
            pr = fetch(f'{root}/pulls/{number}')
            row.update(title=pr.get('title'), open=pr['state'] == 'open', draft=pr['draft'], mergeable=pr['mergeable'],
                       merged=bool(pr['merged_at']), merged_at=pr['merged_at'], head_sha=pr['head']['sha'],
                       base_sha=pr['base']['sha'], main_sha=main, merge_sha=pr.get('merge_commit_sha'))
            row['runs'] = {}
            for phase, sha in dict(head=row['head_sha'], merge=row['merge_sha'] if row['merged'] else None, main=main).items():
                if not sha:
                    row['runs'][phase] = {'complete': False, 'runs': []}
                    continue
                raw = fetch(f'{root}/actions/runs?head_sha={sha}&per_page=100')
                runs = raw['workflow_runs']
                latest = {}
                for run in runs:
                    key = (run['workflow_id'], run['event'])
                    previous = latest.get(key)
                    if previous is None or (run['id'], run['run_attempt']) > (previous['id'], previous['run_attempt']):
                        latest[key] = run
                row['runs'][phase] = {'complete': raw['total_count'] == len(runs), 'runs': [
                    {key: r.get(key) for key in ('id', 'name', 'workflow_id', 'head_sha', 'event', 'status', 'conclusion', 'run_attempt', 'html_url')}
                    for r in latest.values()]}
            lock = fetch(f'{root}/contents/vendor.lock.json?ref={main}')
            files = json.loads(base64.b64decode(lock['content']))['files']
            actual = {(x['source'], x['destination']) for x in files if x['repository'] == f'{ci.OWNER}/PySaiyanWeBoo' and x['source'] != 'LICENSE'}
            registered = {(x['source'], x['destination']) for c in registry if c['repository'] == f'{ci.OWNER}/{repo}'
                          for x in c['entries'] if x['repository'] == f'{ci.OWNER}/PySaiyanWeBoo' and x['source'] != 'LICENSE'}
            row['registration'] = {'matches': actual == registered, 'actual': sorted(actual), 'registered': sorted(registered)}
            row['main_contains_merge'] = False
            if row['merged']:
                comparison = fetch(f"{root}/compare/{row['merge_sha']}...{main}")
                row['main_contains_merge'] = comparison['status'] in ('ahead', 'identical') and comparison['behind_by'] == 0
            # Do not certify CI or topology collected across a moving head/default branch.
            again = fetch(f'{root}/pulls/{number}')
            ref = fetch(f'{root}/git/ref/heads/main')
            if (again['head']['sha'], again['state'], again['merged_at'], ref['object']['sha']) != (row['head_sha'], pr['state'], pr['merged_at'], main):
                raise ValueError('observation moved')
            all_runs = [r for phase in row['runs'].values() for r in phase['runs']]
            incomplete = any(not p['complete'] or not p['runs'] for p in row['runs'].values())
            failure = any(r['conclusion'] in ('failure', 'timed_out', 'action_required', 'startup_failure') for r in all_runs)
            running = any(r['status'] != 'completed' for r in all_runs)
            if failure or actual != registered or (row['merged'] and not row['main_contains_merge']) or (row['open'] and row['mergeable'] is False):
                row.update(state='ブロッカー', next='失敗run・登録差分・main包含・競合を確認')
            elif incomplete:
                row.update(state='調査中', next='未取得・部分取得の実行証跡を再確認')
            elif running:
                row.update(state='着手中', next='実行中run終了後、同じSHAで再確認')
            elif row['merged']:
                row.update(state='完了', next='新名での再生成・公開URLの動作確認は未実施')
            elif row['draft']:
                row.update(state='保留', next='Draftの受入条件を確認')
            else:
                row.update(state='着手中', next='先行PR・登録照合・必須チェックを確認')
        except (ValueError, KeyError, RuntimeError, OSError, TypeError):
            row.update(state='調査中', next='取得失敗・観測中のSHA変更。再取得が必要', complete=False)
        return row

    # The existing bounded mapper preserves target order and drains the phase
    # before the next consumer reads the rows.
    result['rows'] = list(map_repositories(observe, PSWB_TARGETS))
    return result


def favicon_link_tags(base=""):
    """Relative favicon links (``base`` leads a page in a folder back to the site's root, e.g. ``../../``).
    A root-absolute href would hit the portfolio host, not this Pages site."""
    ico, png = base + "favicon.ico", base + "favicon.png"
    return (
        f'<link rel="icon" href="{ico}" sizes="16x16 32x32 48x48">'
        f'<link rel="icon" type="image/png" href="{png}">'
    )


def _canonical_url(page="", *, base_url=BASE_URL):
    origin = base_url.rstrip("/")
    clean = (page or "").lstrip("/")
    if not clean or clean == "index.html":
        return origin + "/"
    if clean.endswith("/index.html"):
        return f"{origin}/{clean[:-len('index.html')]}"
    return f"{origin}/{clean}"


def page_head_tags(*, base="", page="", title="", description="", base_url=BASE_URL):
    """Shared <head> links and social/canonical metadata for published audit Pages."""
    origin = base_url.rstrip("/")
    canonical = _canonical_url(page, base_url=origin)
    summary = (description or title or "myon-bioinformatics 継続監査").strip()
    heading = (title or "myon-bioinformatics 継続監査").strip()
    esc = lambda value: html.escape(str(value), quote=True)
    return (
        favicon_link_tags(base)
        + f'<link rel="apple-touch-icon" href="{esc(base + "icon.png")}">'
        + f'<meta name="description" content="{esc(summary)}">'
        + f'<link rel="canonical" href="{esc(canonical)}">'
        + '<meta property="og:type" content="website">'
        + f'<meta property="og:title" content="{esc(heading)}">'
        + f'<meta property="og:description" content="{esc(summary)}">'
        + f'<meta property="og:url" content="{esc(canonical)}">'
        + f'<meta property="og:image" content="{esc(origin + "/icon.png")}">'
    )


def publish_brand_assets(stage, source_root):
    """Publish the profile icon and favicons from their original brand files."""
    brand = Path(source_root) / "assets/brand"
    for name, output in (("favicon.ico", "favicon.ico"), ("favicon.png", "favicon.png"),
                         ("profile-icon.png", "icon.png")):
        src = brand / name
        if not src.is_file():
            raise FileNotFoundError("missing %s" % src)
        shutil.copyfile(src, Path(stage) / output)


def rich_markdown(manuscript, *, terminal=False, color=True, width=80, heading_ids=False):
    """📝 A Markdown＋TOON manuscript for 🌐 a page (HTML) or, with ``terminal``, 🖥️ a rich terminal (ANSI, or plain with
    ``color=False``), both from the same source: vendor/markdown.py draws the prose and PySaiyanWeBoo's render_market the
    ```toon fences (its page blocks), with the vendored TOON codec. Nothing here draws or parses a block of its own."""
    from pswlib import render_market

    markdown = ci.load_vendor_module("markdown")
    toon = ci.load_vendor_module('json_structure')._toon()
    if terminal:
        fences = render_market.terminal_fence_renderers(markdown=markdown, toon=toon, color=color, width=width)
        return markdown.markdown_to_terminal(manuscript, color=color, width=width, fence_renderers=fences)
    return markdown.markdown_to_html(manuscript, heading_ids=heading_ids,
                                     fence_renderers=render_market.fence_renderers(markdown=markdown, toon=toon))


def publish_markdown(stage, source, ui, page, *, title, description='', contents='目次', table_label='表', css='', bundle=None, beside=()):
    """📝 One Markdown＋TOON manuscript (``source``) as the PSWB document ``stage/page`` beside its 📝 original, with its
    contents and every Markdown table and code block in its own sideways scroll box. ``beside`` (files next to the manuscript, such as the CLIs
    the page describes) are copied next to the page; ``bundle`` also zips them with the manuscript as 📦 an offline ZIP."""
    from pswlib import parts as _psw_parts, sources as _psw_sources, theme as _psw_theme
    from pswlib.page import render_document

    markdown = ci.load_vendor_module("markdown")
    manuscript = source.read_text(encoding='utf-8')
    content = re.sub(                                        # ↔️ a wide table or code line scrolls in its own box, never the phone's page
        r'<(table|pre)>.*?</\1>',
        lambda match: _psw_parts.scroll_html(match[0], label=table_label if match[1] == 'table' else 'コード',
                                     kind='table' if match[1] == 'table' else 'row'),
        rich_markdown(manuscript, heading_ids=True), flags=re.DOTALL,
    )
    toc = markdown.table_of_contents(manuscript, min_level=2, max_level=2)
    bundled = f' · <a href="{bundle}" download>📦 オフライン ZIP</a>' if bundle else ''
    nav = f'<p><a href="{source.name}" download>📝 Markdown原本</a>{bundled}</p>'   # (the way to the other pages is the site's header and 🚪)
    if toc:
        nav += f'<nav aria-label="{contents}">{markdown.markdown_to_html(toc)}</nav>'
    root = '../' * page.count('/')
    document = render_document(trusted_html=f'<main class="ui-page ui-elements">{nav}{content}</main><script type="module" src="{root}pswb-scroll.js"></script>',
                                  title=title, theme=THEME, css=_psw_theme.core_css(THEME) + _psw_sources.css_source('scroll.css') + css)
    target = Path(stage) / page
    target.parent.mkdir(parents=True, exist_ok=True)
    head_tags = page_head_tags(base=root, page=page, title=title, description=description or title)
    target.write_text(document.replace('</title>', '</title>' + head_tags, 1), encoding='utf-8')
    for name in (source.name, *beside):
        shutil.copyfile(source.parent / name, target.parent / name)
    if bundle:
        with zipfile.ZipFile(target.parent / bundle, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name in (source.name, *beside):
                archive.write(source.parent / name, name)


def previous_json(source):
    """Only 404 (first deployment) is optional; outages/malformed JSON stop publication."""
    if not source:
        return None
    if source.startswith('https://'):
        request = urllib.request.Request(source, headers={'Cache-Control': 'no-cache'})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                body = response.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
    else:
        path = Path(source)
        if not path.exists():
            return None
        body = path.read_bytes()
    if len(body) > MAX_BYTES:
        raise ValueError('previous snapshot exceeds size limit')
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ValueError('previous snapshot must be an object')
    return value


def public_repositories(requested=None):
    # The shared helper explicitly filters visibility, private, owner and archive status.
    names = sorted(x['name'] for x in ci.ghi.owner_repositories(ci.OWNER, include_forks=True))
    if requested:
        # Do not log names outside the public inventory, including private repositories.
        if not set(requested).issubset(names):
            raise ValueError('requested scope includes an unavailable repository')
        return sorted(set(requested))
    if not names:
        raise ValueError('public repository inventory is empty')
    return names


def ensure_complete(snapshot):
    if snapshot.get('schema') != 'parent-audit/1' or not snapshot.get('repositories'):
        raise ValueError('invalid or empty audit scope')
    errors, truncated = snapshot.get('errors', []), snapshot.get('truncated', [])
    if errors or truncated:
        # Keep the existing fail-closed publication boundary, but preserve
        # bounded, redacted reason counts instead of dropping the observations.
        reasons = Counter((ci._detail(row.get('error') or 'unknown')[:40],
                           ci._detail(row.get('detail') or '').replace('\r', ' ')[:70]) for row in errors)
        summary = '; '.join(f'{count}× {kind}' + (f': {detail}' if detail else '')
                            for (kind, detail), count in reasons.most_common(3))
        if len(reasons) > 3:
            summary += f'; {len(reasons) - 3} more reason groups'
        raise ValueError(f"incomplete audit: {len(errors)} observation errors, "
                         f"{len(truncated)} truncated inventories" + (f'; {summary}' if summary else ''))
    if len({r['id'] for r in snapshot['records']}) != len(snapshot['records']):
        raise ValueError('duplicate audit identities')
    for r in snapshot['records']:
        if r['kind'] == 'pr' and (r['ci'] == 'UNKNOWN' or not r.get('review_complete')):
            raise ValueError('incomplete head/check/review observation')


def weekly_history(snapshot, previous):
    """Keep the first successful snapshot of each ISO week, for the latest 13 weeks."""
    if previous is not None and previous.get('schema') != 'parent-audit-history/1':
        raise ValueError('invalid weekly history schema')
    weeks = list((previous or {}).get('weeks', []))
    date = dt.datetime.fromisoformat(snapshot['generated_at']).astimezone(dt.timezone(dt.timedelta(hours=9)))
    iso = date.isocalendar()
    week = f'{iso.year}-W{iso.week:02d}'
    if not any(w['week'] == week for w in weeks):
        weeks.append({'week': week, 'at': snapshot['generated_at'], 'snapshot': snapshot})
    weeks.sort(key=lambda w: w['week'])
    return {'schema': 'parent-audit-history/1', 'weeks': weeks[-13:]}


def fleet_report(names, previous, *, source_root=ROOT, scoped=False, snapshot=None, timings=None):
    """The vendor_fleet_plan report for the same public inventory (anonymous blob-less clones).

    snapshot: this build's parent-audit/1 snapshot, whose PR dependencies and CI per head join the evidence
    relations. Never blocks publication: a failed analysis is published as unavailable, so an old result is
    not shown as the current one.
    """
    import vendor_fleet_plan as fleet
    try:
        with tempfile.TemporaryDirectory(prefix='fleet-') as checkouts:
            kwargs = {'git_observer': timings.git_operation} if timings is not None else {}
            analysed = fleet.Fleet(source_root, checkouts, fetch=True, repos=names if scoped else None, **kwargs)
            return fleet.report(analysed, previous=previous, listing=[{'name': n} for n in names], snapshot=snapshot)
    except Exception as exc:  # noqa: BLE001 - reported on the page, never a reason to retain stale observations
        if timings is not None and timings.current is not None:
            timings.current['degraded'] = True
        return {'schema': fleet.REPORT_SCHEMA, 'status': 'unavailable', 'error': type(exc).__name__}


def split_fleet(report):
    """(snapshot section, knowledge graph): the graph with every edge goes to fleet.jsonld; data.json keeps
    rows and counts (facts are re-derivable from rows)."""
    if not report or 'edges' not in report.get('graph', {}):
        return report, None
    import vendor_fleet_plan as fleet
    graph = fleet.to_jsonld(report)
    section = {k: v for k, v in report.items() if k != 'facts'}
    section['graph'] = {k: v for k, v in report['graph'].items() if k != 'edges'} | {'edges_omitted': len(report['graph']['edges'])}
    evidence = report['graph'].get('evidence')
    if evidence:  # every relation is in fleet.jsonld; the page keeps counts, coverage and findings
        section['graph']['evidence'] = {k: v for k, v in evidence.items() if k != 'relations'} | {
            'relations_omitted': len(evidence.get('relations', []))}
    return section, graph


SCHEMA = 'github-evidence/1'


def _time(value):
    try:
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, AttributeError):
        return float('-inf')


def _checks(record, checks, sha, observed, *, phase='pre_merge'):
    for check in checks:
        url = check.get('url') or ''
        match = re.search(r'/runs/(\d+)(?:/job/(\d+))?', url)
        record['events'].append({
            'type': 'ci', 'at': None, 'observed_at': observed, 'head_sha': sha,
            'name': check.get('name'), 'status': check.get('status'),
            'conclusion': check.get('conclusion'), 'url': url,
            'run_id': match[1] if match else None,
            'job_id': match[2] if match else None, 'attempt': None,
            'phase': phase, 'source': 'Pages parent-audit/1 / executed checks; execution time not returned',
        })


def github_evidence(snapshot, captured=None):
    """Missing open-list entries never imply closure; base SHA never becomes main SHA."""
    if snapshot.get('schema') != 'parent-audit/1':
        raise ValueError('expected parent-audit/1')
    if captured and captured.get('schema') != SCHEMA:
        raise ValueError('invalid captured evidence schema')
    public = set(snapshot['repositories'])
    records = {}
    for value in (captured or {}).get('records', []):
        if value['repository'] in public:
            record = copy.deepcopy(value)
            record['inventory_presence'] = 'absent'
            records[record['id']] = record
    observed = snapshot['generated_at']
    for value in snapshot['records']:
        if value['repository'] not in public:
            continue
        record = records.setdefault(value['id'], {'id': value['id'], 'events': []})
        record['inventory_presence'] = 'present'
        at = value.get('metadata_checked') or value.get('checked') or observed
        if _time(at) < _time(record.get('metadata_checked')):
            continue
        for field in ('repository', 'number', 'kind', 'title', 'url', 'head_sha', 'base_sha',
                      'base_ref', 'head_ref', 'draft', 'mergeable', 'mergeable_state', 'labels',
                      'github_state', 'merged', 'merged_at', 'closed_at', 'merge_commit_sha',
                      'review', 'review_complete', 'review_checked', 'threads'):
            if field in value:
                record[field] = value[field]
        record['metadata_checked'] = at
        record['github_state'] = value.get('github_state', 'open')
        record['events'].append({'type': 'status_sync', 'at': at, 'head_sha': record.get('head_sha'),
                                 'state': record.get('github_state'), 'url': record.get('url'),
                                 'source': 'Pages parent-audit/1 current observation'})
        if value.get('ci_head') and value['ci_head'] == value.get('head_sha'):
            for event in record['events']:
                if event['type'] in ('ci', 'job'):
                    event['historical'] = True
            _checks(record, value.get('checks', []), value['ci_head'],
                    value.get('workflow_checked') or at)
    integrations = {value['repository']: value for value in snapshot.get('integrations', [])}
    for record in records.values():
        integration = integrations.get(record['repository'])
        if not integration:
            continue
        if integration.get('branch') == 'main' and integration.get('head_sha'):
            record['main_sha'] = integration['head_sha']
            record['main_observed_at'] = integration.get('checked_at') or observed
            record['events'].append({'type': 'main_sync', 'at': record['main_observed_at'],
                                     'head_sha': record['main_sha'], 'source': 'Pages integration_status / main'})
        else:
            record['main_sha'] = None
            record['main_observed_at'] = observed
        merged = next((x for x in integration.get('merged', [])
                       if record['kind'] == 'pr' and x['number'] == record['number']), None)
        if merged:
            record.update(merged=True, github_state='closed', merged_at=merged['merged_at'],
                          closed_at=merged['merged_at'], merge_commit_sha=merged.get('merge_commit_sha'))
            record['events'].append({'type': 'closure', 'at': merged['merged_at'], 'merged': True,
                                     'url': merged['url'], 'source': 'Pages bounded merged-PR API history'})
            if (record.get('merge_commit_sha') == integration.get('head_sha')
                    and integration.get('ci') == 'COMPLETE'):
                record['events'].append({'type': 'post_merge', 'at': None,
                                         'observed_at': integration.get('checked_at') or observed,
                                         'head_sha': record['merge_commit_sha'], 'conclusion': 'success',
                                         'source': 'Pages exact merge-commit checks / required checks not assessed'})
                _checks(record, integration.get('checks', []), record['merge_commit_sha'],
                        integration.get('checked_at') or observed, phase='post_merge')
    counts = snapshot.get('repository_counts')
    if counts is None:
        counts = [{'repository': name, 'open_issues_count': None, 'get_issues': None,
                   'issues': sum(r['repository'] == name and r['kind'] == 'issue'
                                 and r.get('github_state', 'open') == 'open' for r in snapshot['records']),
                   'pull_requests': sum(r['repository'] == name and r['kind'] == 'pr'
                                        and r.get('github_state', 'open') == 'open' for r in snapshot['records']),
                   'checked': observed, 'sources': []} for name in sorted(public)]
    before = {r['id']: r for r in (captured or {}).get('records', [])}
    fields = ('head_sha', 'main_sha', 'github_state', 'merged', 'draft', 'mergeable')
    changes = []
    for key, record in records.items():
        values = {field: {'before': before.get(key, {}).get(field), 'after': record.get(field)}
                  for field in fields if before.get(key, {}).get(field) != record.get(field)}
        if values:
            changes.append({'id': key, 'changes': values})
    return {'schema': SCHEMA, 'built_at': observed, 'audit_observed_at': observed,
            'repository_counts': counts, 'changes': changes,
            'previous_at': (captured or {}).get('built_at'),
            'captured_at': (captured or {}).get('built_at'),
            'coverage': 'Pages公開時の監査＋保存済み証跡。コメント・レビュー・attempt履歴は取得済み範囲のみ。'
                        '一覧からの消失はclosureではありません。bot checksの除外など監査側の取得範囲も継承します。'
                        'required checksの照合、マージ実行、GitHubへの書込みは行いません。',
            'records': list(records.values())}


def write_github_evidence(snapshot, stage, *, source_root, observe_details=False, map_repositories=map):
    source = Path(source_root) / 'site/evidence/observations.json.gz'
    captured = json.loads(gzip.decompress(source.read_bytes())) if source.exists() else None
    result = github_evidence(snapshot, captured)
    if observe_details:
        from scripts.unified_operations import refresh_evidence
        result = refresh_evidence(result, snapshot, partial(ci.ghi.request, "GET"),
                                  map_repositories=map_repositories)
    (Path(stage) / 'evidence-data.json').write_text(
        json.dumps(result, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    return result


def read_integration_evidence(path):
    """Load the sole public producer-receipt original from the existing audit document."""
    blocks = ci.load_vendor_module('markdown').extract_code_blocks(Path(path).read_text(encoding='utf-8'))
    originals = [b['code'] for b in blocks if b['info'] == 'toon integration-evidence']
    if len(originals) != 1:
        raise ValueError('expected one integration evidence TOON block')
    document = ci.load_vendor_module('json_structure').parse_toon(originals[0])
    if (not isinstance(document, dict) or document.get('schema') != 'integration-evidence/1'
            or not isinstance(document.get('reports'), dict) or not document['reports']
            or any(not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows)
                   for rows in document['reports'].values())):
        raise ValueError('invalid integration evidence TOON')
    return document['reports']


def build(out, *, repos=None, previous=None, previous_history=None, source_root=ROOT, fleet=None,
          observe_details=False, pages_links_manifest=None, timings=None):
    timings = timings if timings is not None else _Timings()
    # Count every ghi.request (ci_status internals and the fetch partials
    # created below alike) against the current phase; restore afterwards.
    # The vendored gh_identity module itself is unchanged. Attribution via
    # timings.current assumes one phase at a time: workers inside a phase
    # (audit, integrations, migration, counts, main runs or evidence) share its row, so
    # request_seconds there is the sum over workers and can exceed the phase's wall seconds. Running phases
    # side by side would need a contextvar here.
    original_request = ci.ghi.request

    def counted_request(*args, **kwargs):
        start = timings.clock()
        try:
            return original_request(*args, **kwargs)
        finally:
            timings.note_request(timings.clock() - start)

    # Reuse the same bounded I/O pool for independent read phases, never overlap the phases.
    # Each worker gets the caller's context (including the existing GHI request
    # transport); only the independent read-only observations are mapped.
    pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='audit-observation')

    def map_repositories(observe, repositories):
        calls = [partial(contextvars.copy_context().run, observe, repository) for repository in repositories]
        try:
            return list(pool.map(lambda call: call(), calls))
        except BaseException:
            # Drain running work before closing its phase or restoring ghi.request.
            pool.shutdown(wait=True, cancel_futures=True)
            raise

    ci.ghi.request = counted_request
    try:
        return _build(out, repos=repos, previous=previous, previous_history=previous_history,
                      source_root=source_root, fleet=fleet, observe_details=observe_details,
                      pages_links_manifest=pages_links_manifest, timings=timings,
                      map_repositories=map_repositories)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        ci.ghi.request = original_request


def _build(out, *, repos, previous, previous_history, source_root, fleet,
           observe_details, pages_links_manifest, timings, map_repositories):
    from pswlib import sources as _psw_sources
    out = Path(out)
    with timings.phase('previous'):
        before = previous_json(previous)
        if before is not None and before.get('schema') != 'parent-audit/1':
            raise ValueError('invalid previous audit schema')
        old_history = previous_json(previous_history)
    with timings.phase('inventory'):
        names = public_repositories(repos)
    with timings.phase('audit'):
        # The cached, fixed convention document is shared by all observation
        # workers. Resolve its first read once on the caller before the pool
        # can see an initializing TOON codec.
        ci.fleet_conventions()
        snapshot = ci.audit(names, records_path=source_root / 'site/records.jsonl', previous=before, strict=True,
                            dependency_path=source_root / 'site/dependencies.toon', timings=timings,
                            map_repositories=map_repositories)
        ensure_complete(snapshot)
    snapshot['integrations'] = []
    with timings.phase('integrations'):
        # Each repository is an independent read of its own default branch: observe them
        # side by side (bounded, input order kept) and keep the serial contract per
        # repository: an expected failure is that repository's UNKNOWN row.
        open_prs = Counter(r['repository'] for r in snapshot['records'] if r['kind'] == 'pr')

        def observe(name):
            count = open_prs[name]
            start = timings.clock()
            try:
                row = ci.integration_status(name, count)
            except (ValueError, KeyError, RuntimeError, OSError) as exc:
                row = {'repository': name, 'open_prs': count, 'ci': 'UNKNOWN',
                       'error': type(exc).__name__, 'next': '既定ブランチの観測を再試行'}
            return row, timings.clock() - start

        observed = map_repositories(observe, names)
        for name, (row, seconds) in zip(names, observed):
            snapshot['integrations'].append(row)
            timings.record_repository('integrations', name, seconds)

    with timings.phase('explain_integrations'):
        # Bind the registry to the observed parent SHA, never a mutable local/PR copy.
        parent = next((r for r in snapshot['integrations'] if r['repository'] == ci.OWNER), None)
        parent_heads = {}
        if parent and parent.get('head_sha'):
            try:
                import base64
                content = ci.ghi.request("GET", f"/repos/{ci.OWNER}/{ci.OWNER}/contents/child-heads.json?ref={parent['head_sha']}")
                parent_heads = json.loads(base64.b64decode(content['content']))['heads']
            except (ValueError, KeyError, RuntimeError, OSError):
                parent_heads = {}
        evidence = read_integration_evidence(source_root / 'docs/audit-pages.md')
        ci.explain_integrations(snapshot['integrations'], snapshot.get('vendor_pins', []), parent_heads, evidence)
        snapshot['source'] = f'https://github.com/{ci.OWNER}/{ci.OWNER}'
    fleet_graph = None
    if fleet is not None:
        with timings.phase('fleet'):
            produce = fleet if getattr(fleet, 'takes_snapshot', False) else (lambda names, before, snapshot=None: fleet(names, before))
            with timings.phase('fleet_report'):
                report = produce(names, (before or {}).get('fleet'), snapshot=snapshot)
            with timings.phase('fleet_projection'):
                snapshot['fleet'], fleet_graph = split_fleet(report)
    with timings.phase('pswb_migration'):
        snapshot['pswb_migration'] = pswb_migration(snapshot, partial(ci.ghi.request, "GET"),
                                                     map_repositories=map_repositories)
    with timings.phase('collect_counts'):
        from scripts.unified_operations import (collect_c004_producer_steps, collect_failure_evidence, collect_main_runs, collect_pages_inspections,
                                                collect_repository_counts, collect_subtree_publication, collect_transfer_registry)
        snapshot['repository_counts'] = collect_repository_counts(snapshot, partial(ci.ghi.request, "GET"),
                                                                  map_repositories=map_repositories)

    if observe_details:
        with timings.phase('catalog'):
            if parent and parent.get('head_sha'):
                try:
                    import base64
                    content = ci.ghi.request("GET", f"/repos/{ci.OWNER}/{ci.OWNER}/contents/vendor-catalog.toon?ref={parent['head_sha']}")
                    catalog = ci.load_vendor_module('json_structure').parse_toon(base64.b64decode(content['content']))
                    snapshot['catalog_observation'] = {'ref': parent['head_sha'], 'blob': content['sha'],
                                                       'tools': len(catalog['tools']), 'status': '取得済み',
                                                       'adoption': '親main版を取得。利用側の採用変更・再生成は別確認。'}
                except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
                    snapshot['catalog_observation'] = {'status': '取得不能', 'error': type(exc).__name__}
    with timings.phase('history'):
        history = weekly_history(snapshot, old_history)
    with timings.phase('collect_main_runs'):
        snapshot['main_workflows'] = collect_main_runs(snapshot, partial(ci.ghi.request, "GET"),
                                                     map_repositories=map_repositories)
    with timings.phase('collect_c004'):
        snapshot['c004_producer_steps'] = collect_c004_producer_steps(snapshot, partial(ci.ghi.request, "GET"))
    if observe_details:
        with timings.phase('collect_subtree'):
            snapshot['subtree_publication'] = collect_subtree_publication(snapshot, ci.observe_subtree_publication)
        with timings.phase('collect_pages'):
            snapshot['pages_inspections'] = collect_pages_inspections(snapshot, partial(ci.ghi.request, "GET"))
    if pages_links_manifest is not None:
        from scripts.audit_pages_links import audit as audit_pages_links
        with timings.phase('pages_links'):
            snapshot['pages_links'] = audit_pages_links(pages_links_manifest)
    with timings.phase('collect_transfer'):
        snapshot['transfer_registry'] = collect_transfer_registry(snapshot, partial(ci.ghi.request, "GET"))
    with timings.phase('collect_failure_evidence'):
        failure_evidence = collect_failure_evidence(snapshot) if observe_details else None
    # Build away from the destination. No partial generation overwrites a good local output.
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='audit-build-', dir=out.parent) as directory:
        stage = Path(directory) / 'dist'
        with timings.phase('generate_site'):
            ci.write_audit_site(snapshot, stage)
            (stage / 'index.html').rename(stage / 'report.html')
            for asset in (source_root / 'site/ui').iterdir():
                if asset.is_file():
                    shutil.copyfile(asset, stage / asset.name)
        with timings.phase('generate_workspace'):
            evidence = write_github_evidence(snapshot, stage, source_root=source_root, observe_details=observe_details,
                                             map_repositories=map_repositories)
            from scripts.unified_operations import write_workspace
            workspace_snapshot = dict(snapshot, ci_failure_evidence=failure_evidence)
            write_workspace(workspace_snapshot, evidence, history, stage, source_root, previous=before,
                                        ui=ci._load_pysaiyanweboo(),
                                        head=page_head_tags(page='index.html', title='🛰️ 継続監査',
                                                            description='myon-bioinformatics 公開リポジトリ群の継続監査・CI・vendor整合・公開Artifactダッシュボード'))
        with timings.phase('generate_pages'):
            from pswlib.page import page_document

            ui = ci._load_pysaiyanweboo()
            # 🗃️ The format lab: its Markdown＋TOON manuscript as a page, beside its CLIs and 📦 their offline ZIP.
            publish_markdown(stage, source_root / 'tools/format-lab/index.md', ui, 'tools/format-lab/index.html',
                             title='🗃️ フォーマットラボ', bundle='format-lab.zip',
                             beside=('inspect_format.py', 'pptx_bench.py', 'verify.py'))
            ledger = source_root / 'site/nano-environment-benchmarks.md'
            publish_markdown(stage, ledger, ui, 'nano-environment-benchmarks.html', title='依存削減・環境軽量化の週次計測台帳',
                             contents='台帳の目次', table_label='週次計測', css='.ui-elements table{min-width:1216px}')   # 9 columns: scroll sideways, not squeezed
            # 🗜️ compaction.html: the pswb-page/1 data in site/ui (📜 its TOON original), drawn by PSWB (its 🧾 journal keeps the reader's records in the browser).
            compaction = source_root / 'site/ui/compaction.page.toon'
            if compaction.exists():
                page = ci.load_vendor_module('json_structure').parse_toon(compaction.read_bytes())
                rendered = page_document(page)
                if '</title>' in rendered:
                    c_title = page.get('title') or 'compaction'
                    c_desc = page.get('description') or c_title
                    rendered = rendered.replace('</title>', '</title>' + page_head_tags(page='compaction.html', title=c_title, description=c_desc), 1)
                (stage / 'compaction.html').write_text(rendered, encoding='utf-8')
            from scripts.unified_operations import SITE_PAGES, site_chrome
            for _, name in SITE_PAGES[1:]:                      # 🧰 one header, side and foot for the site (🏠 index.html has its own from dashboard_page)
                if (stage / name).exists():
                    (stage / name).write_text(site_chrome(ui, (stage / name).read_text(encoding='utf-8'), name), encoding='utf-8')
            for name in ('scroll.js', 'records.js'):
                (stage / ('pswb-' + name)).write_text(_psw_sources.js_source(name), encoding='utf-8')
            (stage / 'history.json').write_text(json.dumps(history, ensure_ascii=False) + '\n', encoding='utf-8')
            if fleet_graph is not None:  # the whole graph as JSON-LD for agents and other tools
                (stage / 'fleet.jsonld').write_text(json.dumps(fleet_graph, ensure_ascii=False) + '\n', encoding='utf-8')
            (stage / '.nojekyll').touch()
            publish_brand_assets(stage, source_root)
            progress = source_root / 'site/progress.json'
            (stage / 'progress.json').write_text(progress.read_text(encoding='utf-8') if progress.exists() else '{}\n', encoding='utf-8')
        with timings.phase('generate_zip'):
            with zipfile.ZipFile(stage / 'pages-source.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
                # No tokens, credentials, local records or generated data in downloadable source.
                for path in sorted((source_root / 'site/ui').iterdir()):
                    if path.is_file():
                        archive.write(path, f'site/ui/{path.name}')
                for name in ('pswb-scroll.js', 'pswb-records.js'):
                    archive.write(stage / name, 'site/ui/' + name)
                archive.write(source_root / 'scripts/build_audit_pages.py', 'scripts/build_audit_pages.py')
                unified = source_root / 'scripts/unified_operations.py'
                if unified.exists():
                    archive.write(unified, 'scripts/unified_operations.py')
                archive.write(source_root / 'docs/audit-pages.md', 'docs/audit-pages.md')
                archive.write(ledger, 'site/' + ledger.name)
                captured = source_root / 'site/evidence/observations.json.gz'
                if captured.exists():
                    archive.write(captured, 'site/evidence/observations.json.gz')
            # Publication is a single Pages artifact; all validation has finished before copying it.
            if out.exists():
                shutil.rmtree(out)
            shutil.copytree(stage, out)
    return snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default='site/dist')
    parser.add_argument('--repos', help='Comma-separated subset of public inventory for local checks')
    parser.add_argument('--previous', default=BASE_URL + '/data.json')
    parser.add_argument('--previous-history', default=BASE_URL + '/history.json')
    parser.add_argument('--no-fleet', action='store_true', help='skip the vendor_fleet_plan dependency/update section')
    parser.add_argument('--pages-links-manifest', type=Path, help='local public Pages artifact manifest for the link audit')
    args = parser.parse_args(argv)
    scoped = bool(args.repos)

    def produce(names, before, snapshot=None):
        return fleet_report(names, before, scoped=scoped, snapshot=snapshot, timings=timings)
    produce.takes_snapshot = True  # build() passes this build's audit snapshot (PR dependencies, CI per head)
    timings = _Timings()
    try:
        snapshot = build(args.out, repos=args.repos.split(',') if args.repos else None,
                         previous=args.previous, previous_history=args.previous_history,
                         fleet=None if args.no_fleet else produce, observe_details=True,
                         pages_links_manifest=args.pages_links_manifest, timings=timings)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        # Reuse the public audit's bounded, token-redacted error detail; keep the
        # failure boundary and existing deployment unchanged.
        print(f'audit build failed: {type(exc).__name__}: {ci._detail(exc)}; deployment retained', file=sys.stderr)
        return 2
    print(json.dumps({'generated_at': snapshot['generated_at'], 'summary': snapshot['summary'], 'output': args.out,
                      'timings': timings.summary()}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())



