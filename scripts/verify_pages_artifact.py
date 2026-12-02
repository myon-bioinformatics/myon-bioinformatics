"""Inspect the uploaded Pages tar; optionally overlay its final guide with PSWB/BrowserTestKit."""
import argparse
from dataclasses import dataclass, field
import hashlib
import html.parser
import sys
import time
import json
import os
import posixpath
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit


HTML_SUFFIXES = ('.html', '.htm')


def srcset_urls(value):
    # A comma inside the URL can be part of a data URL or a filename.
    while value := value.lstrip(' \t\n\r\f,'):
        parts = value.split(maxsplit=1)
        url = parts[0]
        value = parts[1] if len(parts) > 1 else ''
        if not url.endswith(','):
            _, _, value = value.partition(',')
        yield url.rstrip(',')


class References(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.named_anchors = set()
        self.links = []
        self.back_nav = 0
        self.anchor_hrefs = []
        self.base_href = None
        self.hash_routes = set()
        self.inline_frames = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if attrs.get('id'):
            self.ids.add(attrs['id'])
        if tag == 'section' and 'data-tools-panel' in attrs:
            if attrs.get('id'):
                self.hash_routes.add(attrs['id'])
            self.hash_routes.update((attrs.get('data-routes') or '').split())
        if tag == 'iframe' and attrs.get('srcdoc'):
            self.inline_frames.append(attrs['srcdoc'])
        if tag == 'a' and attrs.get('href'):
            self.anchor_hrefs.append(attrs['href'])
        if tag == 'a' and attrs.get('name'):
            self.named_anchors.add(attrs['name'])
        if tag == 'base' and self.base_href is None and attrs.get('href') is not None:
            self.base_href = attrs['href']
        if 'data-ui-back' in attrs:
            self.back_nav += 1
        for key in ('src', 'href'):
            if attrs.get(key) and (tag, key) != ('base', 'href'):
                self.links.append((key, attrs[key]))
        if attrs.get('srcset'):
            self.links.extend(('srcset', url) for url in srcset_urls(attrs['srcset']))

    handle_startendtag = handle_starttag

    def has_fragment(self, fragment):
        route = fragment.split('?', 1)[0]
        return fragment in self.ids or fragment in self.named_anchors or route in self.hash_routes


@dataclass
class ArtifactIndex:
    files: set = field(default_factory=set)
    documents: dict = field(default_factory=dict)
    gifs: dict = field(default_factory=dict)
    inventory_errors: list = field(default_factory=list)
    html_errors: list = field(default_factory=list)
    total_bytes: int = 0


def index_archive(archive):
    """Read the uploaded file inventory and parse HTML without extracting the tar."""
    result = ArtifactIndex()
    try:
        with tarfile.open(archive, 'r:*') as bundle:
            members = bundle.getmembers()
            if not members:
                return ArtifactIndex(inventory_errors=['empty Pages artifact'])
            for member in members:
                name = member.name.removeprefix('./')
                if not name or name == '.':
                    continue
                path = PurePosixPath(name)
                if name.startswith('/') or '..' in path.parts or '\\' in name or name != path.as_posix() or name in result.files:
                    result.inventory_errors.append(f'unsafe or duplicate archive path: {name}')
                    continue
                if member.isdir():
                    continue
                if not member.isfile():
                    result.inventory_errors.append(f'unsupported archive member: {name}')
                    continue
                result.files.add(name)
                result.total_bytes += member.size
                if name.lower().endswith(HTML_SUFFIXES):
                    with bundle.extractfile(member) as stream:
                        data = stream.read(16 * 1024 * 1024 + 1)
                    if len(data) > 16 * 1024 * 1024:
                        result.html_errors.append(f'{name}: HTML exceeds 16 MiB inspection limit')
                        continue
                    try:
                        parser = References()
                        parser.feed(data.decode('utf-8'))
                        parser.close()
                        result.documents[name] = parser
                    except (UnicodeError, ValueError) as exc:
                        result.html_errors.append(f'{name}: invalid HTML: {exc}')
                elif name.lower().endswith('.gif'):
                    with bundle.extractfile(member) as stream:
                        result.gifs[name] = stream.read(13)
    except (OSError, tarfile.TarError, EOFError) as exc:
        return ArtifactIndex(inventory_errors=[f'invalid Pages artifact: {exc}'])
    return result


def resolve_file(files, path, *, directory=False):
    if directory:
        index = posixpath.join(path, 'index.html')
        return index if index in files else None
    if path in files:
        return path
    if '.' not in posixpath.basename(path) and path + '.html' in files:
        return path + '.html'
    index = posixpath.join(path, 'index.html')
    return index if index in files else None


def repository_target(url):
    """Canonical GitHub repository root only; retain README, query and subpage links."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ('https', 'http') or parsed.netloc.lower() != 'github.com':
            return None
        if parsed.query or parsed.fragment:
            return None
        parts = parsed.path.strip('/').split('/')
        if len(parts) == 2 and all(parts):
            return '/'.join(parts).lower()
    except ValueError:
        pass
    return None


def inspect_guide_overlay(archive, files, *, guide_dir, repository, output_dir, blocked=False):
    """Overlay the existing uploaded guide, never regenerate it or execute its runbook.

    ``files`` is the inventory already accepted by the static inspection. Copy only
    those regular files into a fresh root, without applying tar metadata or links.
    PSWB owns the model and browser checks; its BrowserTestKit server keeps relative
    image, CSS and JavaScript URLs rooted at the complete publication tree.
    """
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    result = {'guide': (PurePosixPath(guide_dir) / 'index.html').as_posix(),
              'status': 'skipped' if blocked else 'success', 'findings': [], 'finding_count': 0}
    if blocked:
        result['reason'] = 'Static artifact inspection failed; browser inspection was not run.'
    else:
        try:
            path = PurePosixPath(guide_dir)
            if path.is_absolute() or '..' in path.parts or '\\' in guide_dir:
                raise ValueError('guide_dir must be a folder inside the artifact')
            with tempfile.TemporaryDirectory(prefix='pages-overlay-') as tmp:
                root = Path(tmp)
                copied = set()
                with tarfile.open(archive, 'r:*') as bundle:
                    for member in bundle:
                        name = member.name.removeprefix('./')
                        if member.isdir():
                            continue
                        if not member.isfile() or name not in files:
                            raise ValueError(f'archive member was not verified: {name}')
                        target = root / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        # Exclusive creation also rejects duplicate members and file/directory collisions.
                        with bundle.extractfile(member) as source, target.open('xb') as destination:
                            shutil.copyfileobj(source, destination)
                        copied.add(name)
                if copied != files:
                    raise ValueError('artifact inventory changed after inspection')
                site = root / path
                spec = json.loads((site / 'guide.page.json').read_text(encoding='utf-8'))
                # Optional dependencies stay out of all existing stdlib-only callers.
                from pysaiyanweboo import guide_model, page_overlay
                result['findings'] = page_overlay(guide_model(spec, repository), site / 'index.html',
                                                  site_root=root, pictures=output)
                if result['findings']:
                    result['status'] = 'failure'
        except Exception as exc:
            result['status'] = 'error'
            detail = str(exc).splitlines()[0] if str(exc) else ''
            result['findings'] = [f'⚠️ 重ねられない: {type(exc).__name__}: {detail}']
    result['finding_count'] = len(result['findings'])
    body = (f"⚠️ {result['reason']}\n" if blocked else
            ''.join(f'- {finding}\n' for finding in result['findings']) or '✅ 重なる\n')
    (output / 'overlay.md').write_text(f"## 🧪 型 × 最終公開物: {result['guide']}\n\n{body}", encoding='utf-8')
    return result


def verify(archive, report=None, *, repository=None, strict_navigation=False,
           overlay=None, guide_dir='', output_dir=None):
    """Check the uploaded tar once; optional browser inspection uses those final bytes."""
    if overlay not in (None, 'strict', 'report'):
        raise ValueError('overlay must be strict or report')
    if overlay and output_dir is None:
        raise ValueError('overlay needs output_dir outside the Pages artifact')
    def digest():
        try:
            with open(archive, 'rb') as stream:
                return hashlib.file_digest(stream, 'sha256').hexdigest()
        except OSError:
            return None

    before = digest() if report is not None else None
    bind_digest = report is not None
    report = report if report is not None else {}
    report['browser_status'] = '未検証'
    index = index_archive(archive)
    files, documents, gifs = index.files, index.documents, index.gifs
    errors = index.inventory_errors + index.html_errors
    unreadable = not files and errors and errors[0].startswith(('empty Pages artifact', 'invalid Pages artifact:'))
    if not unreadable:
        if not files:
            errors.append('no files in Pages artifact')
        if not any(name.lower().endswith(HTML_SUFFIXES) for name in files):
            errors.append('no HTML documents in Pages artifact')
    navigation_duplicates = []
    for name, parser in sorted(documents.items()):
        if parser.back_nav and repository:
            count = sum(repository_target(url) == repository.lower() for url in parser.anchor_hrefs)
            if count > 1:
                finding = {'file': name, 'target': f'https://github.com/{repository}', 'count': count}
                navigation_duplicates.append(finding)
                if strict_navigation:
                    errors.append(f'{name}: duplicate repository navigation target ({count})')
        if parser.back_nav > 1:
            errors.append(f'{name}: duplicated common back navigation ({parser.back_nav})')
        for kind, url in parser.links:
            if url == '#' or url.startswith('//'):
                continue
            parsed = urlsplit(url)
            if parsed.scheme or parsed.netloc or url.startswith('/'):
                # External URLs / site-root URLs require a separate cross-site check.
                continue
            if not parsed.path and not parsed.fragment:
                continue
            relative = unquote(parsed.path)
            if relative.startswith('\\') or '\\' in relative:
                errors.append(f'{name}: invalid local URL: {url}')
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), relative)) if relative else name
            if resolved == '.':
                resolved = ''  # ../ from a folder (or ./ at the top) is the artifact's own front page
            if resolved == '..' or resolved.startswith('../'):
                errors.append(f'{name}: path escapes artifact: {url}')
                continue
            target = resolve_file(files, resolved, directory=relative.endswith('/'))
            if target is None:
                errors.append(f'{name}: missing local {kind}: {url}')
            elif parsed.fragment and target in documents:
                fragment = unquote(parsed.fragment)
                if not documents[target].has_fragment(fragment):
                    errors.append(f'{name}: missing fragment #{fragment} in {target}')
    for name, data in gifs.items():
        if len(data) < 13 or data[:6] not in (b'GIF87a', b'GIF89a') or not int.from_bytes(data[6:8], 'little') or not int.from_bytes(data[8:10], 'little'):
            errors.append(f'{name}: invalid GIF header')
    print(f'Pages artifact inspection: {len(files)} files, {len(documents)} HTML, {len(gifs)} GIF; {len(errors)} error(s)')
    report['navigation_duplicates'] = navigation_duplicates
    report['navigation_duplicate_count'] = len(navigation_duplicates)
    report.update(files=len(files), bytes=index.total_bytes, html=len(documents), gifs=len(gifs),
                  css=sum(n.endswith('.css') for n in files), js=sum(n.endswith(('.js', '.mjs')) for n in files))
    if overlay:
        started = time.monotonic()
        checked = inspect_guide_overlay(archive, files, guide_dir=guide_dir, repository=repository,
                                        output_dir=output_dir, blocked=bool(errors))
        report['guide_overlay'] = {'mode': overlay, **checked}
        report['overlay_seconds'] = round(time.monotonic() - started, 6)
        if checked['status'] in ('success', 'failure'):
            report['browser_status'] = checked['status']
        if overlay == 'strict':
            errors.extend(f'guide overlay: {finding}' for finding in checked['findings'])
    if bind_digest:
        report['artifact_sha256'] = digest()
        if before is None or before != report['artifact_sha256']:
            errors.append('Pages artifact changed during inspection')
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', help='path to the uploaded Pages tar archive')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--repository', default=os.environ.get('GITHUB_REPOSITORY'))
    parser.add_argument('--strict-navigation', action='store_true')
    parser.add_argument('--overlay', choices=('strict', 'report'), help='inspect the final guide with PSWB/BrowserTestKit')
    parser.add_argument('--guide-dir', default='', help='guide subdirectory within the uploaded artifact')
    parser.add_argument('--output-dir', type=Path, help='overlay evidence directory, outside the Pages artifact')
    args = parser.parse_args(argv)
    if args.overlay and args.output_dir is None:
        parser.error('--overlay needs --output-dir')
    report = {}
    failures = verify(args.archive, report, repository=args.repository, strict_navigation=args.strict_navigation,
                      overlay=args.overlay, guide_dir=args.guide_dir, output_dir=args.output_dir)
    for finding in report.get('navigation_duplicates', []):
        print(f"::warning::{finding['file']}: duplicate repository navigation target ({finding['count']})")
    if args.overlay and os.environ.get("GUIDE_RECORDED_PLAN"):
        from pages_guide_cache import recorded_plan, generation_runtime
        import subprocess
        try:
            measured = recorded_plan(Path(os.environ["GUIDE_RECORDED_PLAN"]))
            measured["execution"]["python"] = sys.executable
            generation_runtime(measured)
            runtime = measured["manifest"]["runtime"]
            current_image = {name: os.environ.get(name, "") for name in
                             ("ImageOS", "ImageVersion", "RUNNER_ARCH")}
            # generation_runtime above already validated exact Python, packages,
            # platform and Chrome. Keep uv exact and require image family/arch;
            # a hosted runner's ImageVersion may differ across two jobs.
            same_uv = subprocess.check_output(["uv", "--version"], text=True).strip() == runtime["uv"]
            same_family = (current_image["ImageOS"] == runtime["image"]["ImageOS"]
                           and current_image["RUNNER_ARCH"] == runtime["image"]["RUNNER_ARCH"]
                           and bool(current_image["ImageVersion"]))
            exact = same_uv and current_image == runtime["image"]
            cross_image = same_uv and same_family and not exact
            report["runtime_matches_plan"] = exact
            report["runtime_compatible_with_plan"] = same_uv and same_family
            report["verification_image"] = current_image
            report["runtime_verification"] = (
                "exact" if exact else "cross-image-checked" if cross_image else "unverified")
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            report["runtime_matches_plan"] = False
            print(f"Guide cache runtime unavailable: {exc}")
    if os.environ.get('REUSED_RUN') and not args.overlay:
        report.update(browser_status='reused', browser_source_run=os.environ['REUSED_RUN'])
    if args.report:
        report.update(schema='pages-artifact-inspection/1', errors=failures[:100], error_count=len(failures),
                      status='failure' if failures else 'success', head_sha=os.environ.get('PAGES_HEAD_SHA'),
                      run_id=os.environ.get('GITHUB_RUN_ID'), artifact_name=os.environ.get('PAGES_ARTIFACT_NAME'),
                      pswb_commit=os.environ.get('PSWB_COMMIT'), verification_attempt=os.environ.get('GITHUB_RUN_ATTEMPT'))
        args.report.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
    if args.overlay == 'report':
        for finding in report.get('guide_overlay', {}).get('findings', [])[:100]:
            print(f'::warning::guide overlay: {finding}')
    for failure in failures[:100]:
        print(f'::error::{failure}')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
