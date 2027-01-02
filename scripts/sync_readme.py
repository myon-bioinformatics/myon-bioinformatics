#!/usr/bin/env python3
"""🔁 Rewrite README.md's synced blocks (header, profile, projects, footer) from myon-bioinformatics.github.io main.

Python 3.12+, standard library only. ``readme_blocks`` turns the canonical TOON profile/projects and JSON repository/service metadata into the
four blocks and ``sync`` writes them between their markers; ``python3 -S scripts/sync_readme.py`` fetches one immutable Portfolio revision and rewrites README.md.
"""
from __future__ import annotations
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
# Select the reviewed checkout, not a caller's ambient vendor package.
sys.path.insert(0, str(ROOT / 'tools'))
from repo_cli import load_json_structure

_codec = load_json_structure()
parse_json, parse_toon = _codec.parse_json, _codec.parse_toon

RAW = 'https://raw.githubusercontent.com/myon-bioinformatics/myon-bioinformatics.github.io'
CANONICAL = RAW + '/main'
MAIN_REF = 'https://api.github.com/repos/myon-bioinformatics/myon-bioinformatics.github.io/git/ref/heads/main'
FRONT = 'docs/front-profile-projects.toon'
MAX_SOURCE_BYTES = 4 * 1024 * 1024


def _read(url: str) -> bytes:
    request = urllib.request.Request(url, headers={'user-agent': 'myon-readme-sync'})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError('canonical metadata exceeds the size limit')
    return data


def _main_revision() -> str:
    ref = parse_json(_read(MAIN_REF))
    obj = ref.get('object') if isinstance(ref, dict) and ref.get('ref') == 'refs/heads/main' else None
    sha = obj.get('sha') if isinstance(obj, dict) and obj.get('type') == 'commit' else None
    if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise ValueError('cannot resolve the Portfolio main commit')
    return sha


def fetch_canonical(base: str = CANONICAL) -> dict:
    """📥 Read the canonical TOON and JSON metadata at one immutable commit (an explicit base is for fixtures)."""
    if base == CANONICAL:
        base = f'{RAW}/{_main_revision()}'
    front = parse_toon(_read(f'{base}/{FRONT}'))
    if not isinstance(front, dict) or set(front) != {'schema', 'profile', 'projects'} or front['schema'] != 'portfolio-front/1':
        raise ValueError('invalid Portfolio front TOON schema')
    profile, projects = front['profile'], front['projects']
    if not isinstance(profile, dict) or not isinstance(projects, list) or not all(
            isinstance(row, dict) and isinstance(row.get('name'), str) and row['name']
            and isinstance(row.get('topics', []), list) and all(isinstance(topic, str) for topic in row.get('topics', []))
            for row in projects):
        raise ValueError('invalid Portfolio profile or project rows')
    return {'profile': profile, 'projects': projects,
            'repos': parse_json(_read(f'{base}/api/repos.json')), 'registry': parse_json(_read(f'{base}/services.json'))}


def _name_order(name: str) -> tuple:
    """The order of JavaScript's ``localeCompare`` for repository names: letters regardless of case (lower before upper on a tie),
    punctuation (``_ - .``) before digits before letters."""
    def primary(c):
        if c.isalpha():
            return (2, unicodedata.normalize('NFKD', c.casefold()))
        return (1, c) if c.isdigit() else (0, '_-.'.find(c) % 4 if c in '_-.' else 3, c)   # UCA: _ before - before .
    return [primary(c) for c in name], [c.isupper() for c in name]


def readme_blocks(profile: dict, projects: list, repos: dict, registry: dict) -> dict:
    """🧩 The header, profile, projects and footer blocks from the canonical TOON/JSON data (the same text the README keeps)."""
    owner, services = registry.get('owner'), registry.get('services') or {}
    github_raw = ((services.get('account') or {}).get('github') or {}).get('url')
    portfolio_raw = ((services.get('portfolio') or {}).get('pages') or {}).get('url')
    if not owner or not github_raw or not portfolio_raw:
        raise ValueError('services.json must provide owner, account.github.url, and portfolio.pages.url')
    github, portfolio = github_raw.rstrip('/'), portfolio_raw.rstrip('/') + '/'
    canonical = f'{github}/{owner}.github.io'
    links = profile.get('links') or {}
    skills = '\n\n'.join(f"### {g['category']}\n" + '\n'.join(f"- {i['name']} ({i['level']}%)" for i in g['items']) for g in profile['skills'])
    career = '\n'.join(f"- **{c['year']} — {c['title']}**: {c['desc']}" for c in profile['career'])
    focus = '\n'.join(f'- {item}' for item in profile.get('currentFocus') or [])
    header_links = ' •\n  '.join(x for x in (links.get('litlink') and f'<a href="{links["litlink"]}">lit.link</a>',
                                                links.get('linktree') and f'<a href="{links["linktree"]}">Linktree</a>',
                                                f'<a href="{portfolio}">Portfolio (GitHub Pages)</a>') if x)
    contact = ' • '.join(x for x in (f'[Portfolio]({portfolio})', f'[GitHub]({github})', links.get('twitter') and f"[Twitter]({links['twitter']})",
                                     links.get('litlink') and f"[lit.link]({links['litlink']})", links.get('linktree') and f"[Linktree]({links['linktree']})") if x)
    about = profile['about'].replace('\n', '  \n')
    by_name = {r['name']: r for r in repos['repos']}
    featured = []
    for project in projects:
        repo = by_name.get(project['name'])
        if repo is None:
            raise ValueError(f"front-profile-projects.toon references unknown repository: {project['name']}")
        topics = ' '.join(f'`{t}`' for t in project.get('topics') or [])
        featured.append(f"### [{project['name']}]({repo['url']})\n\n{project.get('desc') or repo.get('description') or 'No description.'}" + (f'\n\n{topics}' if topics else ''))
    chosen = {p['name'] for p in projects}
    more = '\n'.join(f"* [{r['name']}]({r['url']})" for r in sorted((r for r in repos['repos'] if r['name'] != owner and r['name'] not in chosen),
                                                                     key=lambda r: _name_order(r['name'])))
    return {
        'HEADER': f'<p align="center">\n  {profile["headline"]}\n</p>\n\n<p align="center">\n  {header_links}\n</p>',
        'PROFILE': (f'> **Canonical source:** [front-profile-projects.toon]({canonical}/blob/main/{FRONT}) · [profile.json]({portfolio}profile.json)\n> This section is generated automatically. '
                    f'Edit the canonical TOON instead of this README block.\n\n## 👋 Summary / 自己紹介\n\n{about}\n\n> _“{profile["motto"]}”_\n\n'
                    f'## 🧭 Career Flow\n\n{career}\n\n## 🧰 Skills\n\n{skills}\n\n## 🧑‍💻 What I’m Working On\n\n{focus}\n\n## 📫 Contact\n\n{contact}'),
        'PROJECTS': (f'## 📦 Featured Repositories\n\n> **Selection source:** [front-profile-projects.toon]({canonical}/blob/main/{FRONT}) · [projects.json]({portfolio}projects.json) · '
                     f'**Repository facts:** [api/repos.json]({portfolio}api/repos.json)\n\n' + '\n\n'.join(featured)
                     + f'\n\n<details>\n<summary>🔎 More repos</summary>\n\n{more}\n\n</details>'),
        'FOOTER': f'## ℹ️ More about me\n\n😏 **詳細はこちら** → <a href="{portfolio}">{urlsplit(portfolio).netloc}</a>',
    }


def sync(readme: str, blocks: dict) -> str:
    """✍️ ``readme`` with each ``<!-- NAME:START -->`` … ``<!-- NAME:END -->`` replaced by its block (ValueError when a pair is missing)."""
    for name, body in blocks.items():
        start, end = f'<!-- {name}:START -->', f'<!-- {name}:END -->'
        i, j = readme.find(start), readme.find(end)
        if i == -1 or j == -1 or j < i:
            raise ValueError(f'README must contain {start} and {end}')
        readme = f'{readme[:i]}{start}\n{body.strip()}\n{end}{readme[j + len(end):]}'
    return readme


def main(argv: list[str] | None = None) -> int:
    path = Path(__file__).resolve().parents[1] / 'README.md'
    data = fetch_canonical()
    path.write_text(sync(path.read_text(encoding='utf-8'), readme_blocks(data['profile'], data['projects'], data['repos'], data['registry'])),
                    encoding='utf-8', newline='')
    return 0


if __name__ == '__main__':
    sys.exit(main())
