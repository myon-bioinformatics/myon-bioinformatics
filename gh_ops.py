#!/usr/bin/env python3
"""GitHub REST operations for PR/CI work without the ``gh`` CLI (canonical parent tool).

Stdlib only, so it runs under ``python -S``. Read-only by default: every
write operation takes ``write=True`` / ``--write`` and checks its
preconditions first, so a dry run never issues an HTTP write. The token
comes from ``GITHUB_TOKEN`` (fallback ``GH_TOKEN``) and is never printed.

Every operation is a plain function returning a dict with ``ok``; the CLI
is a thin adapter over them::

    python -S gh_ops.py issue-comments OWNER/REPO 24 --save comments.json
    python -S gh_ops.py --json pr-observe OWNER/REPO 24 > before.json
    python -S gh_ops.py pr-diff before.json after.json
    python -S gh_ops.py issue-comment OWNER/REPO 24 --file comment.md --write
    python -S gh_ops.py comments-file saved-tool-result.txt --last 5   # offline
    python -S gh_ops.py pr-merge OWNER/REPO 11 --sha ecfd0ba --min-checks 5 --write
    python -c "from gh_ops import pr_merge; print(pr_merge('OWNER/REPO', 11, sha='ecfd0ba'))"
    python -S gh_ops.py pr-body-set OWNER/REPO 11 --file body.md --write
    python -S gh_ops.py pr-edit OWNER/REPO 11 --base develop --write
    python -S gh_ops.py pr-retarget OWNER/REPO 71 --base main            # plan
    python -S gh_ops.py pr-retarget OWNER/REPO 71 --base main --write    # apply, then read back
    python -S gh_ops.py pr-retarget OWNER/REPO 71 --base main --write --allow-unmerged-commits
    python -S gh_ops.py pr-retarget OWNER/REPO 71 --base main --write --allow-compare-failure
    python -S gh_ops.py file-put OWNER/REPO docs/x.md --from x.md --branch docs --message "add x" --write
    python -S gh_ops.py commit-files OWNER/REPO --branch docs --file a.md --file b.py=/tmp/b.py --delete old.md --message "m"
    python -S gh_ops.py git-commit --message-file msg.txt a.py --write
    python -S gh_ops.py git-commit --message-file msg.txt a.py --write --push
    python -S gh_ops.py subtree-push --prefix pythdragoras --remote https://github.com/OWNER/CHILD --branch sync/x
    python -S gh_ops.py subtree-push --prefix pythdragoras --remote https://github.com/OWNER/CHILD --branch sync/x --write
    python -S gh_ops.py url compare OWNER/REPO main feature   # no network; prints web + api URLs
    python -S gh_ops.py records-import records.json                         # merge a dashboard export locally (plan)
    python -S gh_ops.py records-import records.json --repo OWNER/REPO --branch audit/records --pr --write
    python -S gh_ops.py fleet-issues fleet.json --repo OWNER/REPO            # one Issue per remaining fact (plan)
    python -S gh_ops.py fleet-issues fleet.json --repo OWNER/REPO --close-resolved --write

Exit codes: 0 = OK, 1 = a checked condition was not met, 2 = input or
communication error. Flags are matched in full (no abbreviations).
``--json-errors`` prints ``{"ok": false, "error", "exit_code", "hint"}``
on stdout for exit 2. Without it, errors stay on stderr and stdout stays empty.
"""
from __future__ import annotations

import argparse, base64, contextlib, difflib, fnmatch, importlib.util, json, os, re, shutil, signal, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from dataclasses import dataclass, field; from datetime import datetime, timezone; from pathlib import Path; from typing import Any, Callable, Mapping, Optional

def _load_adjacent_gh_identity():
    base = Path(__file__).resolve().parent
    # Parent checkout uses vendor/; installed consumers use the adjacent copy.
    path = base / "gh_identity.py"
    if not path.is_file():
        path = base / "vendor" / "gh_identity.py"
    spec = importlib.util.spec_from_file_location("_canonical_gh_ops_identity", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load vendored gh_identity from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

gh_identity = _load_adjacent_gh_identity()

API_ROOT = "https://api.github.com"
PASSING_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
MERGE_METHODS = ("merge", "squash", "rebase")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")
_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
_HTTP_HINTS = {
    401: "authentication failed; check GITHUB_TOKEN / GH_TOKEN",
    403: "forbidden: missing token permission or rate limited -- not evidence that the feature is unconfigured",
    404: "not found, or not visible to this token",
}


class GhOpsError(Exception):
    """Input or communication error (exit code 2)."""

    def __init__(self, message: str, *, http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


@dataclass
class Response:
    status: int
    data: Any
    headers: dict = field(default_factory=dict)


Transport = Callable[[str, str, Optional[dict], dict], Response]


def _secrets() -> list[str]:
    return [value for value in (os.environ.get("GITHUB_TOKEN"), os.environ.get("GH_TOKEN")) if value]


def scrub(text: str, extra: tuple[str, ...] = ()) -> str:
    """Replace any token value that leaked into ``text`` with ``***``."""
    for secret in (*_secrets(), *extra):
        if secret:
            text = text.replace(secret, "***")
    return text


def urllib_transport(method: str, url: str, body: dict | None, headers: dict, *, timeout: float = 30.0) -> Response:
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers = {**headers, "Content-Type": "application/json"}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            status, raw, reply_headers = reply.status, reply.read(), dict(reply.headers)
    except urllib.error.HTTPError as error:
        status, raw, reply_headers = error.code, error.read(), dict(error.headers or {})
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise GhOpsError(f"{method} {url} failed: {type(error).__name__}: {reason}") from None
    try:
        payload: Any = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode("utf-8", "replace")
    return Response(status, payload, {key.lower(): value for key, value in reply_headers.items()})


class Client:
    """Minimal GitHub REST client with an injectable transport (for tests)."""

    def __init__(self, token: str | None = None, transport: Transport | None = None, api_root: str = API_ROOT):
        if token is None:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        self._token = token
        self._transport = transport or urllib_transport
        self.api_root = api_root.rstrip("/")
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str, body: dict | None = None, *, params: dict | None = None,
                expect: tuple[int, ...] = (200,)) -> Response:
        url = path if path.startswith("http") else self.api_root + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "browser-test-kit-gh-ops",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        self.calls.append((method, url))
        response = self._transport(method, url, body, headers)
        if response.status not in expect:
            message = response.data.get("message", "") if isinstance(response.data, dict) else ""
            hint = _HTTP_HINTS.get(response.status, "")
            text = f"{method} {urllib.parse.urlsplit(url).path} -> HTTP {response.status}"
            text += f": {message}" if message else ""
            text += f" [{hint}]" if hint else ""
            raise GhOpsError(scrub(text, (self._token,)), http_status=response.status)
        return response

    def get(self, path: str, *, params: dict | None = None) -> Any:
        return self.request("GET", path, params=params).data

    def paginate(self, path: str, *, params: dict | None = None, key: str | None = None, max_pages: int = 50,
                 require_total_count: bool = False) -> list:
        if max_pages < 1:
            raise GhOpsError("pagination requires a positive page limit")
        items: list = []
        seen = set()
        expected = None
        url, query = path, {"per_page": 100, **(params or {})}
        for _ in range(max_pages):
            request_url = url if url.startswith("http") else self.api_root + url
            if query:
                request_url += ("&" if "?" in request_url else "?") + urllib.parse.urlencode(query)
            if request_url in seen:
                raise GhOpsError("pagination cycle; incomplete response")
            seen.add(request_url)
            response = self.request("GET", url, params=query)
            if require_total_count and (not key or not isinstance(response.data, dict)
                                        or "total_count" not in response.data
                                        or not isinstance(response.data.get(key), list)):
                raise GhOpsError("pagination requires a counted list; incomplete response")
            if key and "total_count" in response.data:
                count = response.data["total_count"]
                if type(count) is not int or count < 0 or (expected is not None and count != expected):
                    raise GhOpsError("pagination total_count invalid or changed; incomplete response")
                expected = count
            items.extend(response.data[key] if key else response.data)
            match = _NEXT_LINK_RE.search(response.headers.get("link", ""))
            if not match:
                if expected is not None and len(items) != expected:
                    raise GhOpsError("pagination total_count mismatch; incomplete response")
                return items
            url, query = match.group(1), None
        raise GhOpsError("pagination page limit exceeded; incomplete response")


def _repo(repo: str) -> str:
    if not _REPO_RE.match(repo or ""):
        raise GhOpsError(f"repository must look like OWNER/REPO, got {repo!r}")
    return repo


def _sha(sha: str) -> str:
    if not _SHA_RE.match(sha or ""):
        raise GhOpsError(f"SHA must be 4-40 hex characters, got {sha!r}")
    return sha.lower()


def _quote(segment: str) -> str:
    """Quote one URL path segment, keeping ``/`` (branch names and file paths may contain it)."""
    return urllib.parse.quote(str(segment), safe="/")


def _client(client: Client | None) -> Client:
    return client if client is not None else Client()


def _preview(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: max(limit - 1, 0)] + "…"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _base_ref_label(ref: str | None) -> str:
    return ref if ref else "(unknown)"


_BRANCH_NAME_INVALID = re.compile(r"[\000-\037\177 ~^:?*[\]\\]|@{|//")


def _validate_branch_segment(segment: str, *, field: str = "base") -> None:
    if not segment:
        raise GhOpsError(f"{field} must not contain empty path segments")
    if segment == "@":
        raise GhOpsError(f"{field} contains invalid characters for a branch name")
    if segment.startswith(".") or segment.endswith("."):
        raise GhOpsError(f"{field} must not start or end with .")
    if segment.startswith("-"):
        raise GhOpsError(f"{field} must not start with -")
    if segment.endswith(".lock"):
        raise GhOpsError(f"{field} must not end with .lock")
    if _BRANCH_NAME_INVALID.search(segment):
        raise GhOpsError(f"{field} contains invalid characters for a branch name")


def _validate_branch_name(name: str, *, field: str = "base") -> str:
    """Validate a branch name (subset of ``git check-ref-format`` rules, per ``/`` segment)."""
    branch = name.strip()
    if not branch:
        raise GhOpsError(f"{field} is required")
    if branch.startswith("refs/"):
        raise GhOpsError(f"{field} must be a branch name, not a refs/ path")
    if ".." in branch:
        raise GhOpsError(f"{field} must not contain ..")
    if branch.startswith("/") or branch.endswith("/"):
        raise GhOpsError(f"{field} must not start or end with /")
    if "//" in branch:
        raise GhOpsError(f"{field} must not contain //")
    for segment in branch.split("/"):
        _validate_branch_segment(segment, field=field)
    return branch


def _git_ref_tip_sha(client: Client, repo: str, branch: str) -> str:
    path = f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch, safe='')}"
    payload = client.get(path)
    sha = (payload.get("object") or {}).get("sha") or ""
    if not sha:
        raise GhOpsError(f"ref heads/{branch} returned no SHA")
    return sha


def _git_ref_tip_sha_optional(client: Client, repo: str, branch: str) -> str | None:
    try:
        return _git_ref_tip_sha(client, repo, branch)
    except GhOpsError:
        return None


def _git_commit_tree_sha(client: Client, repo: str, commit_sha: str) -> str:
    payload = client.get(f"/repos/{repo}/git/commits/{commit_sha}")
    return (payload.get("tree") or {}).get("sha") or ""


def _branch_tip_tree_match(client: Client, repo: str, base_branch: str, old_branch: str) -> dict:
    """Compare branch tips by tree SHA; empty trees never count as a match."""
    empty = {"matched": False, "new_base_tip_sha": None, "old_base_tip_sha": None,
             "new_base_tree_sha": None, "old_base_tree_sha": None}
    try:
        base_tip = _git_ref_tip_sha(client, repo, base_branch)
        old_tip = _git_ref_tip_sha(client, repo, old_branch)
        base_tree = _git_commit_tree_sha(client, repo, base_tip)
        old_tree = _git_commit_tree_sha(client, repo, old_tip)
        matched = bool(base_tree) and bool(old_tree) and base_tree == old_tree
        return {"matched": matched, "new_base_tip_sha": base_tip, "old_base_tip_sha": old_tip,
                "new_base_tree_sha": base_tree or None, "old_base_tree_sha": old_tree or None}
    except GhOpsError:
        return empty


def _pr_retarget_old_tip_stale(old_before: str | None, old_after: str | None, *, allow_both_missing: bool) -> str:
    if old_before is None and old_after is None:
        if allow_both_missing:
            return ""
        return "old base tip could not be verified before PATCH"
    if old_before == old_after:
        return ""
    if old_before is None or old_after is None:
        return "old base tip could not be verified consistently before PATCH"
    return (f"old base tip SHA changed from {old_before[:12]} to {old_after[:12]} "
            "before PATCH")


def _commit_message_subject(message: str | None, *, limit: int = 100) -> str:
    """First non-empty line of a commit message, or a fixed label when absent or whitespace-only."""
    if message is None:
        return "(empty commit message)"
    for line in message.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:limit]
    return "(empty commit message)"


def _login(comment: dict) -> str:
    for key in ("user", "author"):
        value = comment.get(key)
        if isinstance(value, dict):
            return value.get("login") or ""
        if isinstance(value, str):
            return value
    return ""


def _digest(comments: list, *, last: int | None, author: str | None, preview: int,
            show: tuple[int, ...]) -> tuple[list, dict]:
    """Rows (index, id, created_at, author, chars, preview, url) plus full bodies for ``show``."""
    rows = []
    for index, comment in enumerate(comments):
        body = comment.get("body") or ""
        rows.append({
            "index": index,
            "id": comment.get("id"),
            "created_at": comment.get("created_at"),
            "author": _login(comment),
            "chars": len(body),
            "preview": _preview(body, preview),
            "url": comment.get("html_url"),
        })
    if author:
        rows = [row for row in rows if row["author"] == author]
    if last:
        rows = rows[-last:]
    shown = {}
    for index in show:
        if not 0 <= index < len(comments):
            raise GhOpsError(f"no comment with index {index} (0..{len(comments) - 1})")
        shown[index] = comments[index].get("body") or ""
    return rows, shown


# --- read operations -----------------------------------------------------------

def comments_file(path: str, *, last: int | None = None, author: str | None = None, preview: int = 110,
                  show: tuple[int, ...] = ()) -> dict:
    """Digest comments already saved to a file (``-`` for stdin), offline: no token, no network.

    Accepts a JSON array of comments (for example a tool result that was too
    large to display and was saved to disk) or an object with ``comments``
    (and optionally ``issue``), as written by ``issue-comments --save``.
    """
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise GhOpsError(f"{path}: not JSON ({error})") from None
    issue = data.get("issue") if isinstance(data, dict) and isinstance(data.get("issue"), dict) else {}
    comments = data.get("comments") if isinstance(data, dict) else data
    if not isinstance(comments, list) or not all(isinstance(item, dict) for item in comments):
        raise GhOpsError(f"{path}: expected a JSON array of comments or an object with \"comments\"")
    rows, shown = _digest(comments, last=last, author=author, preview=preview, show=show)
    return {"ok": True, "source": path, "title": issue.get("title"), "state": issue.get("state"),
            "total_comments": len(comments), "comments": rows, "shown": shown}


def issue_comments(repo: str, number: int, *, since: str | None = None, last: int | None = None,
                   author: str | None = None, preview: int = 110, show: tuple[int, ...] = (),
                   save: str | None = None, client: Client | None = None) -> dict:
    """Digest an issue/PR conversation: one line per comment, never the whole dump.

    Rows carry index, created_at, author, character count, and a whitespace-
    collapsed preview. Full bodies are only returned for the indexes in
    ``show``; ``save`` writes the complete issue + comments JSON to a file so
    huge threads can be read selectively instead of flooding a log/context.
    """
    client = _client(client)
    base = f"/repos/{_repo(repo)}/issues/{int(number)}"
    issue = client.get(base)
    comments = client.paginate(base + "/comments", params={"since": since} if since else None)
    rows, shown = _digest(comments, last=last, author=author, preview=preview, show=show)
    saved_to = None
    if save:
        path = Path(save)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"issue": issue, "comments": comments}, ensure_ascii=False, indent=2), encoding="utf-8")
        saved_to = str(path)
    return {
        "ok": True,
        "repo": repo,
        "number": int(number),
        "title": issue.get("title"),
        "state": issue.get("state"),
        "is_pull_request": "pull_request" in issue,
        "body_chars": len(issue.get("body") or ""),
        "total_comments": len(comments),
        "comments": rows,
        "shown": shown,
        "saved_to": saved_to,
    }


def pr_status(repo: str, number: int, *, client: Client | None = None) -> dict:
    """One-line PR state: mergeability, head, size, and merged flag."""
    try:
        pr = (client.get(f"/repos/{_repo(repo)}/pulls/{int(number)}") if client is not None
              else gh_identity.request("GET", f"repos/{_repo(repo)}/pulls/{int(number)}"))
    except gh_identity.Error as error:
        raise GhOpsError(error.code) from error
    return {
        "ok": True,
        "number": int(number),
        "state": pr.get("state"),
        "draft": bool(pr.get("draft")),
        "merged": bool(pr.get("merged")),
        "mergeable": pr.get("mergeable"),
        "mergeable_state": pr.get("mergeable_state"),
        "head_sha": (pr.get("head") or {}).get("sha"),
        "head_ref": (pr.get("head") or {}).get("ref"),
        "base_ref": (pr.get("base") or {}).get("ref"),
        "commits": pr.get("commits"),
        "changed_files": pr.get("changed_files"),
        "additions": pr.get("additions"),
        "deletions": pr.get("deletions"),
        "url": pr.get("html_url"),
    }


def compare_pr_head_identity(repo: str, number: int, local: dict, *, client: Client | None = None) -> dict:
    """Compare a caller-supplied local identity with the current PR head via GHI."""
    status = pr_status(repo, number, client=client)
    result = gh_identity.compare_sha(local, status.get("head_sha"))
    return {**result, "repo": repo, "number": int(number), "head_ref": status.get("head_ref"),
            "base_ref": status.get("base_ref")}



def _check_runs(client: Client, repo: str, sha: str) -> list:
    return client.paginate(f"/repos/{repo}/commits/{sha}/check-runs", key="check_runs")


def _summarize_checks(runs: list, min_checks: int) -> dict:
    """Compatibility shape over GHI's canonical pure check classification."""
    summary = gh_identity.summarize_checks(runs, len(runs), min_checks)
    normalized = summary["checks"]
    pending = [run for run in normalized if run.get("status") != "completed"]
    failed = [run for run in normalized
              if run.get("status") == "completed" and
              run.get("conclusion") not in PASSING_CONCLUSIONS]
    succeeded = [run for run in normalized if run.get("conclusion") == "success"]
    if len(normalized) < min_checks:
        reason = f"only {len(normalized)} check run(s), expected at least {min_checks}"
    elif pending:
        reason = f"{len(pending)} check run(s) still pending"
    elif failed:
        reason = f"{len(failed)} check run(s) failed: " + ", ".join(sorted(run.get("name", "?") for run in failed))
    elif not succeeded:
        reason = "no check run concluded success (all skipped/neutral)"
    else:
        reason = ""
    return {
        "ok": summary["state"] == "green",
        "reason": reason,
        "total": summary["count"],
        "pending": len(pending),
        "failed": len(failed),
        "succeeded": len(succeeded),
        "runs": [
            {**run, "head_sha": original.get("head_sha")}
            for run, original in zip(normalized, runs)
        ],
    }


def checks_status(repo: str, sha: str, *, min_checks: int = 1, client: Client | None = None) -> dict:
    """One-shot check summary for a SHA; unlike checks_wait this never polls."""
    if min_checks < 1:
        raise GhOpsError("--min must be at least 1; zero check runs never counts as green")
    repo, sha = _repo(repo), _sha(sha)
    summary = _summarize_checks(_check_runs(_client(client), repo, sha), min_checks)
    if summary["ok"]:
        state = "green"
    elif summary["pending"] or summary["total"] < min_checks:
        state = "pending"
    else:
        state = "failed"
    return {"sha": sha, "state": state, **summary}


def _activity_digest(items: list) -> dict:
    """Stable small digest for conversation/review activity."""
    if not items:
        return {"count": 0, "latest_id": None, "latest_at": None}

    def stamp(item):
        return str(item.get("updated_at") or item.get("submitted_at") or item.get("created_at") or "")

    latest = max(items, key=lambda item: (stamp(item), int(item.get("id") or 0)))
    return {"count": len(items), "latest_id": latest.get("id"), "latest_at": stamp(latest) or None}


def _review_digest(items: list) -> dict:
    """Activity digest plus review-state counts so approve/dismiss changes are observable."""
    result = _activity_digest(items)
    states = {}
    for item in items:
        state = item.get("state")
        if state:
            states[state] = states.get(state, 0) + 1
    result["states"] = {key: states[key] for key in sorted(states)}
    return result


def pr_observe(repo: str, number: int, *, min_checks: int = 1, client: Client | None = None) -> dict:
    """Return a compact PR observation suitable for persisted snapshot comparison.

    A failed or pending check set does not make the observation itself fail.
    Checks are bound to the current PR head. Conversation comments, reviews,
    and inline review comments are digested separately. Semantic labels such
    as Blocking or Should are intentionally not inferred from prose.
    """
    if min_checks < 1:
        raise GhOpsError("--min must be at least 1; zero check runs never counts as green")
    client, repo, number = _client(client), _repo(repo), int(number)
    base = f"/repos/{repo}/pulls/{number}"
    pr = client.get(base)
    head = (pr.get("head") or {}).get("sha")
    if not head:
        raise GhOpsError("PR response is missing head.sha")
    checks = checks_status(repo, head, min_checks=min_checks, client=client)
    issue_comments = client.paginate(f"/repos/{repo}/issues/{number}/comments")
    reviews = client.paginate(base + "/reviews")
    review_comments = client.paginate(base + "/comments")
    final_pr = client.get(base)
    final_head = (final_pr.get("head") or {}).get("sha")
    head_identity = gh_identity.compare_sha({"sha": head}, final_head)
    if not head_identity["same"]:
        return {"ok": False, "schema": "gh-ops-pr-observation/1", "repo": repo, "number": number,
                "stale": True, "observed_head_sha": head, "current_head_sha": final_head,
                "identity": head_identity,
                "reason": "PR head changed during observation; discard this snapshot and retry"}
    return {
        "ok": True,
        "schema": "gh-ops-pr-observation/1",
        "repo": repo,
        "number": number,
        "state": final_pr.get("state"),
        "draft": bool(final_pr.get("draft")),
        "merged": bool(final_pr.get("merged")),
        "mergeable_state": final_pr.get("mergeable_state"),
        "head_sha": head,
        "head_ref": (final_pr.get("head") or {}).get("ref"),
        "base_ref": (final_pr.get("base") or {}).get("ref"),
        "checks": checks,
        "activity": {
            "issue_comments": _activity_digest(issue_comments),
            "reviews": _review_digest(reviews),
            "review_comments": _activity_digest(review_comments),
        },
        "url": final_pr.get("html_url"),
    }


def pr_observation_diff(before: dict, after: dict) -> dict:
    """Compare two pr_observe snapshots without network access."""
    schema = "gh-ops-pr-observation/1"
    if before.get("schema") != schema or after.get("schema") != schema:
        raise GhOpsError(f"both snapshots must use schema {schema!r}")
    if before.get("ok") is not True or after.get("ok") is not True:
        raise GhOpsError("cannot diff an incomplete/stale observation")
    if (before.get("repo"), before.get("number")) != (after.get("repo"), after.get("number")):
        raise GhOpsError("snapshots refer to different pull requests")
    events = []

    def changed(kind, field):
        if before.get(field) != after.get(field):
            events.append({"type": kind, "from": before.get(field), "to": after.get(field)})

    changed("head_changed", "head_sha")
    changed("state_changed", "state")
    changed("draft_changed", "draft")
    if not before.get("merged") and after.get("merged"):
        events.append({"type": "merged", "from": False, "to": True})
    elif before.get("merged") != after.get("merged"):
        events.append({"type": "merged_changed", "from": before.get("merged"), "to": after.get("merged")})
    old_checks = (before.get("checks") or {}).get("state")
    new_checks = (after.get("checks") or {}).get("state")
    if old_checks != new_checks:
        kind = "ci_became_green" if new_checks == "green" else "ci_failed" if new_checks == "failed" else "ci_state_changed"
        events.append({"type": kind, "from": old_checks, "to": new_checks})
    for key in ("issue_comments", "reviews", "review_comments"):
        old = (before.get("activity") or {}).get(key)
        new = (after.get("activity") or {}).get(key)
        if old != new:
            events.append({"type": key + "_changed", "from": old, "to": new})
    return {"ok": True, "schema": "gh-ops-pr-observation-diff/1", "repo": after["repo"],
            "number": after["number"], "changed": bool(events), "events": events}


def pr_observation_diff_files(before_path: str, after_path: str) -> dict:
    """Read two observation JSON files and compare them offline."""
    try:
        before = json.loads(Path(before_path).read_text(encoding="utf-8"))
        after = json.loads(Path(after_path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise GhOpsError(f"observation file is not JSON: {error}") from None
    return pr_observation_diff(before, after)


def pr_for_branch(repo: str, branch: str, *, state: str = "all", client: Client | None = None) -> dict:
    """PRs whose head is ``branch``: number, state, merged, head SHA, base, and URL.

    ``branch`` may be ``owner:branch`` for a fork; a bare name means the
    repository owner. ``ok`` is False when there is none, so "is there already
    a PR for this branch, and was it merged?" is answered before creating one.
    """
    owner = _repo(repo).split("/")[0]
    head = branch if ":" in branch else f"{owner}:{branch}"
    pulls = _client(client).paginate(f"/repos/{_repo(repo)}/pulls", params={"head": head, "state": state})
    rows = [{
        "number": pr.get("number"),
        "state": pr.get("state"),
        "merged": bool(pr.get("merged_at")),
        "draft": bool(pr.get("draft")),
        "head_sha": (pr.get("head") or {}).get("sha"),
        "base": (pr.get("base") or {}).get("ref"),
        "title": pr.get("title"),
        "url": pr.get("html_url"),
    } for pr in pulls]
    return {"ok": bool(rows), "repo": repo, "head": head, "state": state, "pulls": rows}


def open_prs(owner: str, *, org: bool = False, repos: tuple[str, ...] = (), limit: int = 50,
             client: Client | None = None) -> dict:
    """Open PRs across every repository of ``owner`` in one search call, most recently updated first.

    ``org=True`` searches ``org:OWNER`` instead of ``user:OWNER``. With
    ``repos``, each named repository is read through its own
    ``/repos/OWNER/NAME/pulls`` endpoint instead, for tokens or proxies
    that allow repository-scoped calls but not search. ``ok`` is False when
    nothing is open.
    """
    if client is None and not repos:
        qualifier = "org" if org else "user"
        try:
            result = gh_identity.search(f"is:open archived:false {qualifier}:{owner}", kind="pr", max_items=limit)
        except gh_identity.Error as error:
            raise GhOpsError(error.code) from error
        rows = [{"repo": row["repository"], "number": row["number"], "draft": bool(row.get("draft")),
                 "updated_at": row.get("updated_at"), "author": row.get("author") or "",
                 "title": row["title"], "url": row["url"]} for row in result["items"]]
        return {"ok": bool(rows), "owner": owner, "total": result["total_count"], "pulls": rows,
                "complete": result["complete"], "truncated": result["truncated"]}
    client = _client(client)
    if repos:
        rows = []
        for name in repos:
            for pr in client.paginate(f"/repos/{_repo(owner + '/' + name)}/pulls", params={"state": "open"}):
                rows.append({"repo": f"{owner}/{name}", "number": pr.get("number"), "draft": bool(pr.get("draft")),
                             "updated_at": pr.get("updated_at"), "author": (pr.get("user") or {}).get("login", ""),
                             "title": pr.get("title"), "url": pr.get("html_url")})
        rows.sort(key=lambda row: str(row["updated_at"]), reverse=True)
        return {"ok": bool(rows), "owner": owner, "total": len(rows), "pulls": rows[:limit]}
    qualifier = "org" if org else "user"
    data = client.get("/search/issues", params={
        "q": f"is:pr is:open archived:false {qualifier}:{owner}", "sort": "updated", "order": "desc",
        "per_page": max(1, min(int(limit), 100))}) or {}
    rows = [{
        "repo": str(item.get("repository_url", "")).rsplit("/repos/", 1)[-1],
        "number": item.get("number"),
        "draft": bool(item.get("draft")),
        "updated_at": item.get("updated_at"),
        "author": (item.get("user") or {}).get("login", ""),
        "title": item.get("title"),
        "url": item.get("html_url"),
    } for item in data.get("items", [])[:limit]]
    return {"ok": bool(rows), "owner": owner, "total": data.get("total_count", len(rows)), "pulls": rows}


def _all_items(client: Client, path: str, *, params: dict | None = None,
               empty_repository: bool = False):
    """Stream every REST page, failing rather than returning truncated counts."""
    query = {"per_page": 100, **(params or {})}
    seen = set()
    while True:
        response = client.request("GET", path, params=query,
                                  expect=(200, 409) if empty_repository else (200,))
        if response.status == 409:
            # GitHub may include documentation_url/status alongside the message.
            if not seen and isinstance(response.data, dict) and response.data.get("message") == "Git Repository is empty.":
                return
            raise GhOpsError(f"GET {path} -> HTTP 409: cannot count commits")
        if not isinstance(response.data, list):
            raise GhOpsError(f"GET {path}: expected a REST list")
        yield from response.data
        match = _NEXT_LINK_RE.search(response.headers.get("link", ""))
        if not match:
            return
        path, query = match.group(1), None
        target, root = urllib.parse.urlsplit(path), urllib.parse.urlsplit(client.api_root)
        if (target.scheme, target.netloc) != (root.scheme, root.netloc):
            raise GhOpsError("pagination link points outside the API host")
        if path in seen:
            raise GhOpsError("repeated pagination link; counts would be incomplete")
        seen.add(path)


def _repositories(owner: str, org: bool, repos: tuple[str, ...], client: Client) -> list[str]:
    _repo(owner + "/placeholder")
    if repos:
        return sorted({_repo(owner + "/" + name) for name in repos})
    kind = "orgs" if org else "users"
    return sorted({_repo(item["full_name"]) for item in
                   _all_items(client, f"/{kind}/{owner}/repos", params={"type": "all"})})


def open_issues(owner: str, *, org: bool = False, repos: tuple[str, ...] = (),
                client: Client | None = None) -> dict:
    """List all open Issues across selected repositories, excluding PRs."""
    client = _client(client)
    rows = []
    for repo in _repositories(owner, org, repos, client):
        for issue in _all_items(client, f"/repos/{repo}/issues", params={"state": "open"}):
            if "pull_request" not in issue:
                rows.append({"repo": repo, "number": issue.get("number"), "title": issue.get("title"),
                             "author": _login(issue), "updated_at": issue.get("updated_at"),
                             "url": issue.get("html_url")})
    return {"ok": True, "owner": owner, "total": len(rows), "issues": rows}


def repo_counts(owner: str, *, org: bool = False, repos: tuple[str, ...] = (),
                client: Client | None = None) -> dict:
    """Count open Issues/PRs and default-branch reachable commits using GET only.

    Includes zero-count and archived repositories. Counts reflect sequential
    REST reads, not an atomic snapshot. Errors propagate; unavailable != zero.
    """
    client = _client(client)
    rows = []
    for repo in _repositories(owner, org, repos, client):
        issues = pulls = 0
        for item in _all_items(client, f"/repos/{repo}/issues", params={"state": "open"}):
            if "pull_request" in item:
                pulls += 1
            else:
                issues += 1
        metadata = client.get(f"/repos/{repo}")
        branch = metadata.get("default_branch")
        if not branch:
            raise GhOpsError(f"{repo}: missing default_branch; cannot count commits")
        commits = sum(1 for _ in _all_items(client, f"/repos/{repo}/commits",
                                           params={"sha": branch}, empty_repository=True))
        rows.append({"repo": repo, "open_issues": issues, "open_prs": pulls,
                     "commits": commits, "default_branch": branch})
    totals = {key: sum(row[key] for row in rows) for key in ("open_issues", "open_prs", "commits")}
    return {"ok": True, "owner": owner, "org": org, "repositories": rows,
            "repository_count": len(rows), "totals": totals, "commit_scope": "default_branch"}


def checks_wait(repo: str, sha: str, *, min_checks: int = 1, timeout: float = 600.0, interval: float = 15.0,
                client: Client | None = None, sleep: Callable[[float], None] = time.sleep,
                clock: Callable[[], float] = time.monotonic) -> dict:
    """Wait until at least ``min_checks`` check runs exist and all completed.

    Zero check runs never count as green: timing out with fewer than
    ``min_checks`` runs, or with runs still pending, returns ``ok: False``.
    Annotations (title/message) of runs that have any are attached.
    """
    if min_checks < 1:
        raise GhOpsError("--min must be at least 1; zero check runs never counts as green")
    client, repo, sha = _client(client), _repo(repo), _sha(sha)
    deadline = clock() + timeout
    while True:
        runs = _check_runs(client, repo, sha)
        summary = _summarize_checks(runs, min_checks)
        if summary["total"] >= min_checks and not summary["pending"]:
            break
        if clock() >= deadline:
            summary.update(ok=False, reason="timeout: " + summary["reason"])
            return {"sha": sha, "timed_out": True, **summary}
        sleep(interval)
    for run in summary["runs"]:
        if run["annotations_count"]:
            annotations = client.paginate(f"/repos/{repo}/check-runs/{run['id']}/annotations")
            run["annotations"] = [
                {"level": item.get("annotation_level"), "title": item.get("title"), "message": item.get("message")}
                for item in annotations
            ]
    return {"sha": sha, "timed_out": False, **summary}


def runs(repo: str, *, sha: str | None = None, workflow: str | None = None, limit: int = 30,
         client: Client | None = None) -> dict:
    """List workflow runs for a head SHA or for one workflow file."""
    if (sha is None) == (workflow is None):
        raise GhOpsError("pass exactly one of --sha or --workflow")
    repo = _repo(repo)
    if workflow is not None:
        path = f"/repos/{repo}/actions/workflows/{urllib.parse.quote(workflow, safe='')}/runs"
        params = {"per_page": limit}
    else:
        path, params = f"/repos/{repo}/actions/runs", {"head_sha": _sha(sha or ""), "per_page": limit}
    data = _client(client).get(path, params=params)
    rows = [
        {
            "id": run.get("id"),
            "name": run.get("name"),
            "event": run.get("event"),
            "head_sha": run.get("head_sha"),
            "status": run.get("status"),
            "conclusion": run.get("conclusion"),
            "url": run.get("html_url"),
        }
        for run in (data or {}).get("workflow_runs", [])
    ]
    return {"ok": True, "total_count": (data or {}).get("total_count", len(rows)), "runs": rows}


def workflow_state(repo: str, workflow: str, *, client: Client | None = None) -> dict:
    """Report a workflow's state; ``ok`` only when it is ``active``."""
    path = f"/repos/{_repo(repo)}/actions/workflows/{urllib.parse.quote(workflow, safe='')}"
    data = _client(client).get(path)
    return {"ok": data.get("state") == "active", "workflow": workflow, "state": data.get("state"),
            "id": data.get("id"), "path": data.get("path")}


# --- write operations (dry run unless write=True) ---------------------------------

def issue_comment_create(repo: str, number: int, *, body: str, write: bool = False,
                         client: Client | None = None) -> dict:
    """Create one top-level PR conversation comment, dry-run by default.

    The PR endpoint is read first so an Issue number cannot be mistaken for a
    PR. After a successful POST the returned comment id is re-read and the body
    is verified. If post-write verification fails, posted remains true and the
    result tells callers to inspect the conversation before any retry.
    """
    if not body.strip():
        raise GhOpsError("comment body must not be empty")
    client, repo, number = _client(client), _repo(repo), int(number)
    pr = client.get(f"/repos/{repo}/pulls/{number}")
    path = f"/repos/{repo}/issues/{number}/comments"
    if not write:
        return {"ok": True, "dry_run": True, "posted": False, "number": number,
                "head_sha": (pr.get("head") or {}).get("sha"), "body_chars": len(body),
                "would_post": {"path": path, "body": {"body": body}}}
    response = client.request("POST", path, {"body": body}, expect=(201,))
    data = response.data if isinstance(response.data, dict) else {}
    comment_id = data.get("id")
    if comment_id is None:
        return {"ok": False, "dry_run": False, "posted": True, "number": number, "comment_id": None,
                "verified": False,
                "reason": "comment POST returned success without an id; inspect the PR conversation before retrying"}
    try:
        observed = client.get(f"/repos/{repo}/issues/comments/{int(comment_id)}")
    except GhOpsError as error:
        return {"ok": False, "dry_run": False, "posted": True, "number": number, "comment_id": comment_id,
                "verified": False,
                "reason": f"comment was posted but verification failed; inspect before retrying: {error}"}
    verified = (observed.get("body") or "") == body
    return {"ok": verified, "dry_run": False, "posted": True, "number": number, "comment_id": comment_id,
            "url": observed.get("html_url") or data.get("html_url"), "verified": verified,
            "reason": "" if verified else "comment was posted but body verification differed; inspect before retrying"}


_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _variable_state(client: Client, repo: str, name: str) -> str:
    """Prove absence with a complete scoped listing, never with a bare 404."""
    path = f"/repos/{repo}/actions/variables/{urllib.parse.quote(name, safe='')}"
    try:
        observed = client.get(path)
    except GhOpsError as error:
        if error.http_status != 404:
            raise
        # GitHub may hide inaccessible resources behind 404. A successful,
        # complete listing proves access to the specific variables scope.
        rows = client.paginate(f"/repos/{repo}/actions/variables", key="variables", require_total_count=True)
        names = set()
        for row in rows:
            candidate = row.get("name") if isinstance(row, dict) else None
            if not isinstance(candidate, str) or not _VARIABLE_NAME.fullmatch(candidate):
                raise GhOpsError("variable listing contains an invalid name; incomplete response")
            canonical = candidate.casefold()
            if canonical in names:
                raise GhOpsError("variable listing contains duplicate names; incomplete response")
            names.add(canonical)
        return "present" if name.casefold() in names else "absent"
    if not isinstance(observed, dict) or not isinstance(observed.get("name"), str) or observed["name"].casefold() != name.casefold():
        raise GhOpsError("variable read-back has an unexpected identity")
    return "present"


def _mutation_error_receipt(base: dict, error: GhOpsError, reason: str, *, flag_key: str) -> dict:
    """Build a mutation failure/uncertainty receipt without retrying."""
    uncertain = error.http_status is None or error.http_status >= 500
    return {
        **base,
        "ok": False,
        "dry_run": False,
        flag_key: None if uncertain else False,
        "verified": False,
        "status": "mutation_uncertain" if uncertain else "mutation_failed",
        "mutation_status": "uncertain" if uncertain else "failed",
        "http_status": error.http_status,
        "reason": reason,
    }


def variable_delete(repo: str, name: str, *, write: bool = False, client: Client | None = None) -> dict:
    """Delete one repository Actions variable, dry-run by default.

    A 404 is ambiguous. Absence is accepted only after a successful, complete
    repository-variable listing also excludes the name. Inaccessible, malformed
    or incomplete listings never prove absence, before or after DELETE.
    ``name`` is the variable's name; its value is never fetched into the result.
    """
    if not isinstance(name, str) or not _VARIABLE_NAME.fullmatch(name):
        raise GhOpsError(f"invalid variable name: {name!r}")
    client, repo = _client(client), _repo(repo)
    path = f"/repos/{repo}/actions/variables/{urllib.parse.quote(name, safe='')}"
    try:
        before = _variable_state(client, repo, name)
    except GhOpsError as error:
        return {"ok": False, "dry_run": not write, "deleted": False, "name": name, "status": "inaccessible",
                "http_status": error.http_status, "reason": f"cannot confirm the variable exists: {error}"}
    if before == "absent":
        return {"ok": True, "dry_run": not write, "deleted": False, "name": name, "status": "already_absent"}
    if not write:
        return {"ok": True, "dry_run": True, "deleted": False, "name": name, "status": "would_delete",
                "would_delete": {"path": path}}
    try:
        client.request("DELETE", path, expect=(204,))
    except GhOpsError as error:
        return _mutation_error_receipt(
            {"name": name}, error,
            f"DELETE did not return a success receipt; inspect before retrying: {error}",
            flag_key="deleted",
        )
    try:
        after = _variable_state(client, repo, name)
    except GhOpsError as error:
        return {"ok": False, "dry_run": False, "deleted": True, "name": name, "status": "verification_uncertain",
                "verified": False, "mutation_status": "succeeded", "http_status": error.http_status,
                "reason": f"DELETE succeeded but absence could not be verified; inspect before retrying: {error}"}
    verified = after == "absent"
    return {"ok": verified, "dry_run": False, "deleted": True, "name": name,
            "status": "verified" if verified else "verification_failed", "verified": verified,
            "mutation_status": "succeeded",
            "reason": "" if verified else "variable is still present after DELETE"}


def issue_comment_upsert(repo: str, number: int, *, body: str, marker: str, author: str,
                         write: bool = False, client: Client | None = None) -> dict:
    """Update a PR's newest comment by ``author`` starting with ``marker``, or create one.

    Other authors' matching comments are ignored. The caller must still supply
    credentials allowed to edit the selected author's comment. ``body`` must
    start with ``marker``; post-write receipts distinguish mutation and verification.
    """
    if not marker or not body.startswith(marker):
        raise GhOpsError("body must start with the marker")
    if not author:
        raise GhOpsError("author must not be empty")
    client, repo, number = _client(client), _repo(repo), int(number)
    # Match issue_comment_create's PR-only target contract on every path.
    client.get(f"/repos/{repo}/pulls/{number}")
    comments = client.paginate(f"/repos/{repo}/issues/{number}/comments")
    mine = [c for c in comments
            if (c.get("user") or {}).get("login") == author and (c.get("body") or "").startswith(marker)]
    if not mine:
        result = issue_comment_create(repo, number, body=body, write=write, client=client)
        return {**result, "action": "create"}
    comment_id = int(mine[-1]["id"])
    path = f"/repos/{repo}/issues/comments/{comment_id}"
    if (mine[-1].get("body") or "") == body:
        return {"ok": True, "dry_run": not write, "action": "unchanged", "comment_id": comment_id}
    if not write:
        return {"ok": True, "dry_run": True, "action": "update", "comment_id": comment_id,
                "would_patch": {"path": path, "body_chars": len(body)}}
    try:
        client.request("PATCH", path, {"body": body})
    except GhOpsError as error:
        return _mutation_error_receipt(
            {"action": "update", "comment_id": comment_id}, error,
            f"comment PATCH did not return success; inspect before retrying: {error}",
            flag_key="updated",
        )
    try:
        observed = client.get(path)
    except GhOpsError as error:
        return {"ok": False, "dry_run": False, "action": "update", "comment_id": comment_id,
                "updated": True, "verified": False, "status": "verification_uncertain",
                "mutation_status": "succeeded", "http_status": error.http_status,
                "reason": f"comment PATCH succeeded but verification failed; inspect before retrying: {error}"}
    verified = isinstance(observed, dict) and observed.get("body") == body
    return {"ok": verified, "dry_run": False, "action": "update", "comment_id": comment_id, "verified": verified,
            "updated": True, "mutation_status": "succeeded", "status": "verified" if verified else "verification_failed",
            "reason": "" if verified else "comment was updated but body verification differed"}


def workflow_dispatch(repo: str, workflow: str, *, ref: str, inputs: dict | None = None, write: bool = False,
                      client: Client | None = None) -> dict:
    """Trigger ``workflow_dispatch`` after confirming the workflow is active."""
    client = _client(client)
    state = workflow_state(repo, workflow, client=client)
    if not state["ok"]:
        return {"ok": False, "dry_run": not write, "dispatched": False,
                "reason": f"workflow state is {state['state']!r}, not 'active'"}
    body: dict = {"ref": ref}
    if inputs:
        body["inputs"] = inputs
    path = f"/repos/{repo}/actions/workflows/{urllib.parse.quote(workflow, safe='')}/dispatches"
    if not write:
        return {"ok": True, "dry_run": True, "dispatched": False, "would_post": {"path": path, "body": body}}
    client.request("POST", path, body, expect=(204,))
    return {"ok": True, "dry_run": False, "dispatched": True}


def run_rerun(repo: str, run_id: int, *, failed_only: bool = True, expect_head_sha: str | None = None,
              write: bool = False, client: Client | None = None) -> dict:
    """Rerun a completed workflow run (failed jobs by default, or all jobs).

    Preconditions: the run must be ``completed``, must not already have
    ``conclusion == "success"``, and must match ``expect_head_sha`` when
    supplied. Dry-run by default; ``write=True`` POSTs to GitHub's rerun
    endpoint without blind retry on uncertain errors.
    """
    if isinstance(run_id, bool) or int(run_id) < 1:
        raise GhOpsError("run_id must be a positive integer")
    if expect_head_sha is not None:
        _sha(expect_head_sha)
    client, repo, run_id = _client(client), _repo(repo), int(run_id)
    run_path = f"/repos/{repo}/actions/runs/{run_id}"
    run = client.get(run_path)
    status = run.get("status")
    conclusion = run.get("conclusion")
    head_sha = (run.get("head_sha") or "").lower()
    endpoint = f"{run_path}/{'rerun-failed-jobs' if failed_only else 'rerun'}"
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-run-rerun/1",
        "repository": repo,
        "run_id": run_id,
        "failed_only": bool(failed_only),
        "head_sha": head_sha,
        "run_status": status,
        "run_conclusion": conclusion,
        "dry_run": not write,
        "rerun": False,
    }
    if status != "completed":
        return {**out, "ok": False, "status": "not_completed",
                "reason": f"workflow run status is {status!r}, not 'completed'"}
    if conclusion == "success":
        return {**out, "ok": False, "status": "already_succeeded",
                "reason": "workflow run already succeeded; refusing rerun"}
    if expect_head_sha is not None and not head_sha.startswith(_sha(expect_head_sha)):
        return {**out, "ok": False, "status": "head_mismatch",
                "reason": f"run head SHA {head_sha[:12]} does not match --expect-head-sha {expect_head_sha}"}
    if not write:
        return {**out, "status": "planned", "would_post": {"path": endpoint}}
    try:
        client.request("POST", endpoint, {}, expect=(201,))
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"workflow rerun POST did not return success; inspect before retrying: {error}",
            flag_key="rerun",
        )
    return {**out, "dry_run": False, "rerun": True, "status": "requested", "mutation_status": "succeeded"}


def run_cancel(repo: str, run_id: int, *, expect_head_sha: str | None = None,
               write: bool = False, client: Client | None = None) -> dict:
    """Cancel an in-progress or queued workflow run, dry-run by default.

    If the run is already ``completed``, returns ``ok=True, status="already_completed"``
    idempotently without issuing a POST.
    """
    if isinstance(run_id, bool) or int(run_id) < 1:
        raise GhOpsError("run_id must be a positive integer")
    if expect_head_sha is not None:
        _sha(expect_head_sha)
    client, repo, run_id = _client(client), _repo(repo), int(run_id)
    run_path = f"/repos/{repo}/actions/runs/{run_id}"
    run = client.get(run_path)
    status = run.get("status")
    conclusion = run.get("conclusion")
    head_sha = (run.get("head_sha") or "").lower()
    endpoint = f"{run_path}/cancel"
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-run-cancel/1",
        "repository": repo,
        "run_id": run_id,
        "head_sha": head_sha,
        "run_status": status,
        "run_conclusion": conclusion,
        "dry_run": not write,
        "cancelled": False,
    }
    if expect_head_sha is not None and not head_sha.startswith(_sha(expect_head_sha)):
        return {**out, "ok": False, "status": "head_mismatch",
                "reason": f"run head SHA {head_sha[:12]} does not match --expect-head-sha {expect_head_sha}"}
    if status == "completed":
        return {**out, "status": "already_completed", "reason": "workflow run is already completed"}
    if not write:
        return {**out, "status": "planned", "would_post": {"path": endpoint}}
    try:
        client.request("POST", endpoint, {}, expect=(202,))
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"workflow cancel POST did not return success; inspect before retrying: {error}",
            flag_key="cancelled",
        )
    return {**out, "dry_run": False, "cancelled": True, "status": "requested", "mutation_status": "succeeded"}


def _branch_state(client: Client | None, repo: str, branch: str) -> tuple[str, str | None]:
    """Return ("present", tip_sha) or ("absent", None) for a branch.

    Branch existence ownership is transferred to ``gh_identity.branch_ref``
    (including its complete-listing absence proof: a bare 404 is ambiguous
    because GitHub also hides inaccessible resources behind it). An injected
    client or a vendor version predating branch_ref uses the REST adapter.
    """
    read_ref = getattr(gh_identity, "branch_ref", None)
    if client is None and read_ref is not None:
        try:
            result = read_ref(repo, branch)
        except gh_identity.Error as error:
            raise GhOpsError(error.code) from error
        if not isinstance(result, dict) or type(result.get("exists")) is not bool:
            raise GhOpsError("branch read-back has an unexpected shape")
        if not result["exists"]:
            return "absent", None
        sha = result.get("sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
            raise GhOpsError("branch read-back has an unexpected shape")
        return "present", sha.lower()
    client = _client(client)
    path = f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch, safe='/')}"
    try:
        observed = client.get(path)
    except GhOpsError as error:
        if error.http_status != 404:
            raise
        rows = client.paginate(f"/repos/{repo}/branches")
        tips: dict[str, str] = {}
        for row in rows:
            candidate = row.get("name") if isinstance(row, dict) else None
            if not isinstance(candidate, str) or not candidate:
                raise GhOpsError("branch listing contains an invalid name; incomplete response")
            if candidate in tips:
                raise GhOpsError("branch listing contains duplicate names; incomplete response")
            sha = (row.get("commit") or {}).get("sha") if isinstance(row.get("commit"), dict) else None
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                raise GhOpsError("branch listing contains an invalid commit SHA")
            tips[candidate] = sha.lower()
        if branch not in tips:
            return "absent", None
        return "present", tips[branch]
    target = observed.get("object") if isinstance(observed, dict) else None
    if (not isinstance(target, dict) or observed.get("ref") != f"refs/heads/{branch}"
            or target.get("type") != "commit" or not isinstance(target.get("sha"), str)
            or not re.fullmatch(r"[0-9a-fA-F]{40}", target["sha"])):
        raise GhOpsError("branch read-back has an unexpected shape")
    return "present", target["sha"].lower()


def branch_delete(repo: str, branch: str, *, expect_tip_sha: str | None = None,
                  write: bool = False, client: Client | None = None) -> dict:
    """Delete one branch ref, dry-run by default, with verified absence.

    Preconditions: the branch exists (its tip is captured and can be pinned
    with ``expect_tip_sha``), it is not the repository default branch, and no
    open pull request uses it as its head. A branch that is already absent is
    an idempotent success (``already_absent``). ``write=True`` DELETEs the ref
    and then proves absence again before reporting success.
    """
    if not isinstance(branch, str) or not branch or branch != branch.strip():
        raise GhOpsError(f"invalid branch name: {branch!r}")
    _validate_branch_name(branch, field="branch")
    if expect_tip_sha is not None:
        _sha(expect_tip_sha)
    resolved, repo = _client(client), _repo(repo)
    path = f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe='/')}"
    base: dict[str, Any] = {"schema": "gh-ops-branch-delete/1", "repository": repo, "branch": branch}
    try:
        state, tip = _branch_state(client, repo, branch)
    except GhOpsError as error:
        return {**base, "ok": False, "dry_run": not write, "deleted": False, "status": "inaccessible",
                "http_status": error.http_status, "reason": f"cannot confirm the branch exists: {error}"}
    if state == "absent":
        return {**base, "ok": True, "dry_run": not write, "deleted": False, "tip_sha": None,
                "status": "already_absent"}
    out: dict[str, Any] = {**base, "tip_sha": tip}
    meta = resolved.get(f"/repos/{repo}")
    default_branch = meta.get("default_branch") if isinstance(meta, dict) else None
    if not isinstance(default_branch, str) or not default_branch.strip():
        raise GhOpsError("repository read-back has no default branch")
    out["default_branch"] = default_branch
    if branch == default_branch:
        return {**out, "ok": False, "dry_run": not write, "deleted": False, "status": "default_branch",
                "reason": f"{branch!r} is the repository default branch; refusing to delete it"}
    if expect_tip_sha is not None and (tip is None or not tip.startswith(_sha(expect_tip_sha))):
        return {**out, "ok": False, "dry_run": not write, "deleted": False, "status": "tip_mismatch",
                "reason": f"branch tip SHA {str(tip)[:12]} does not match --expect-tip-sha {expect_tip_sha}"}
    owner = repo.split("/", 1)[0]
    pulls = resolved.get(f"/repos/{repo}/pulls", params={"state": "open", "head": f"{owner}:{branch}"})
    if not isinstance(pulls, list) or any(not isinstance(row, dict) or type(row.get("number")) is not int for row in pulls):
        raise GhOpsError("open PR lookup returned an unexpected shape; incomplete response")
    open_prs = [row["number"] for row in pulls]
    if open_prs:
        return {**out, "ok": False, "dry_run": not write, "deleted": False, "status": "open_pr_head",
                "open_prs": open_prs,
                "reason": f"open pull requests use this branch as head: {open_prs}"}
    if not write:
        return {**out, "ok": True, "dry_run": True, "deleted": False, "status": "would_delete",
                "would_delete": {"path": path}}
    if _branch_state(client, repo, branch) != ("present", tip):
        return {**out, "ok": False, "dry_run": False, "deleted": False, "status": "tip_mismatch",
                "reason": "branch state changed during preflight"}
    try:
        resolved.request("DELETE", path, expect=(204,))
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"branch DELETE did not return success; inspect before retrying: {error}",
            flag_key="deleted",
        )
    try:
        after, _after_tip = _branch_state(client, repo, branch)
    except GhOpsError as error:
        return {**out, "ok": False, "dry_run": False, "deleted": True, "status": "verification_uncertain",
                "verified": False, "mutation_status": "succeeded", "http_status": error.http_status,
                "reason": f"DELETE succeeded but absence could not be verified; inspect before retrying: {error}"}
    verified = after == "absent"
    return {**out, "ok": verified, "dry_run": False, "deleted": True,
            "status": "verified" if verified else "verification_failed", "verified": verified,
            "mutation_status": "succeeded",
            "reason": "" if verified else "branch is still present after DELETE"}


def pr_body_replace(repo: str, number: int, *, old: str, new: str, write: bool = False,
                    client: Client | None = None) -> dict:
    """Replace one anchor in a PR body, only when it occurs exactly once."""
    if not old:
        raise GhOpsError("--old must not be empty")
    client = _client(client)
    path = f"/repos/{_repo(repo)}/pulls/{int(number)}"
    body = client.get(path).get("body") or ""
    count = body.count(old)
    if count != 1:
        reason = f"anchor must occur exactly once in the PR body, found {count}"
        if count == 0 and "\r\n" in body and "\r\n" not in old:
            reason += " (the body uses CRLF line endings)"
        return {"ok": False, "dry_run": not write, "updated": False, "anchor_count": count, "reason": reason}
    updated = body.replace(old, new, 1)
    if not write:
        return {"ok": True, "dry_run": True, "updated": False, "anchor_count": 1, "new_length": len(updated)}
    client.request("PATCH", path, {"body": updated})
    verified = new in (client.get(path).get("body") or "")
    return {"ok": verified, "dry_run": False, "updated": True, "anchor_count": 1, "verified": verified,
            "reason": "" if verified else "PR body does not contain the new text after the update"}


def _lines_differ(old: str, new: str) -> int:
    """Count how many lines differ between ``old`` and ``new`` (a changed line counts once)."""
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines())
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal")


def pr_body_set(repo: str, number: int, *, new: str, write: bool = False, client: Client | None = None) -> dict:
    """Replace a PR's entire body with ``new`` (whole-file overwrite).

    Unlike :func:`pr_body_replace`, this does not require an anchor: it
    always overwrites the full body. A dry run reports the old/new size in
    characters and how many lines differ; when the text is already
    identical, this returns ``ok: True`` with no HTTP write at all
    (``reason: "unchanged"``). With ``write=True``, it PATCHes the body and
    re-reads the PR to verify the body now equals ``new`` exactly.
    """
    client = _client(client)
    path = f"/repos/{_repo(repo)}/pulls/{int(number)}"
    old = client.get(path).get("body") or ""
    if old == new:
        return {"ok": True, "changed": False, "old_chars": len(old), "new_chars": len(new),
                "lines_differ": 0, "reason": "unchanged"}
    lines_differ = _lines_differ(old, new)
    if not write:
        return {"ok": True, "dry_run": True, "changed": False, "old_chars": len(old), "new_chars": len(new),
                "lines_differ": lines_differ}
    client.request("PATCH", path, {"body": new})
    verified = (client.get(path).get("body") or "") == new
    return {"ok": verified, "dry_run": False, "changed": True, "old_chars": len(old), "new_chars": len(new),
            "lines_differ": lines_differ, "verified": verified,
            "reason": "" if verified else "PR body does not match the file after the update"}


_PR_EDIT_STATES = ("open", "closed")
_ISSUE_STATE_REASONS = ("completed", "not_planned", "reopened")


def _skip_one_break(text: str, index: int, step: int) -> int:
    """Move across one CR, LF, or CRLF from a break character."""
    if step < 0:
        if text[index] == "\n":
            index -= 1
            if index >= 0 and text[index] == "\r":
                index -= 1
        else:
            index -= 1
        return index
    if text[index] == "\r":
        index += 1
        if index < len(text) and text[index] == "\n":
            index += 1
    else:
        index += 1
    return index


def _block_boundary(text: str, index: int, before: bool) -> bool:
    """True at a body edge or a blank line bordering this section."""
    if before:
        if index == 0:
            return True
        if text[index - 1] not in "\r\n":
            return False
        prev = _skip_one_break(text, index - 1, -1)
        return prev < 0 or text[prev] in "\r\n"
    if index == len(text):
        return True
    if text[index] not in "\r\n":
        return False
    nxt = _skip_one_break(text, index, 1)
    return nxt >= len(text) or text[nxt] in "\r\n"


def _block_already_appended(body: str, block: str) -> bool:
    """True when the exact block is the whole body or a blank-line section.

    A shorter overlap, including a match inside a longer line, does not count.
    """
    start = 0
    while True:
        found = body.find(block, start)
        if found < 0:
            return False
        if _block_boundary(body, found, True) and _block_boundary(body, found + len(block), False):
            return True
        start = found + 1


def _apply_append_body(old: str, append_body: str) -> str:
    block = append_body.strip("\r\n")
    return old if _block_already_appended(old, block) else (old.rstrip() + "\n\n" if old.strip() else "") + block


def pr_edit(repo: str, number: int, *, title: str | None = None, base: str | None = None,
            state: str | None = None, body: str | None = None, append_body: str | None = None,
            write: bool = False, client: Client | None = None) -> dict:
    """Edit PR metadata together; append_body keeps existing text and skips exact repeats.

    Appends re-read the snapshot immediately before PATCH and refuse observed
    concurrent changes. GitHub's PR PATCH has no atomic compare-and-swap.
    Mutation and verification outcomes are reported separately; never auto-retry.
    """
    fields = {key: value for key, value in (("title", title), ("base", base), ("state", state), ("body", body))
              if value is not None}
    if body is not None and append_body is not None:
        raise GhOpsError("--body-file and --append-body-file are mutually exclusive")
    if not fields and append_body is None:
        raise GhOpsError("pass at least one of --title, --base, --state, --body-file, --append-body-file")
    if state is not None and state not in _PR_EDIT_STATES:
        raise GhOpsError(f"--state must be one of {', '.join(_PR_EDIT_STATES)}")
    if any(value is not None and (not isinstance(value, str) or not value.strip()) for value in (title, base)):
        raise GhOpsError("title and base must not be empty")
    if body is not None and not isinstance(body, str):
        raise GhOpsError("body must be text")
    if append_body is not None and (not isinstance(append_body, str) or not append_body.strip()):
        raise GhOpsError("append body must not be empty")
    client = _client(client)
    path = f"/repos/{_repo(repo)}/pulls/{int(number)}"
    pr = client.get(path)

    def snapshot(pr):
        return {"title": pr.get("title"), "base": (pr.get("base") or {}).get("ref"),
                "state": pr.get("state"), "body": pr.get("body") or ""}

    current = snapshot(pr)
    if append_body is not None:
        fields["body"] = _apply_append_body(current["body"], append_body)
    report = {key: {"from": current[key], "to": value} for key, value in fields.items()}
    out = {"ok": True, "dry_run": not write, "changed": False, "fields": report,
           "mutation_status": "not_attempted", "verification_status": "not_attempted"}
    if all(current[key] == value for key, value in fields.items()):
        return {**out, "status": "already_satisfied", "reason": "unchanged"}
    if not write:
        return {**out, "status": "planned"}
    if append_body is not None:
        fresh = client.get(path)
        if snapshot(fresh) != current or (fresh.get("head") or {}).get("sha") != (pr.get("head") or {}).get("sha"):
            return {**out, "ok": False, "status": "stale", "reason": "PR changed before append; inspect and re-plan"}
    try:
        client.request("PATCH", path, fields)
    except GhOpsError as error:
        receipt = _mutation_error_receipt(out, error, "PR PATCH failed; inspect before retrying", flag_key="changed")
        receipt.pop("verified", None)
        return receipt
    out.update(changed=True, mutation_status="succeeded")
    try:
        updated = snapshot(client.get(path))
    except GhOpsError:
        return {**out, "ok": False, "verified": False, "status": "verification_failed",
                "verification_status": "failed", "reason": "PR updated but readback failed; inspect before retrying"}
    verified = all(updated[key] == value for key, value in fields.items())
    return {**out, "ok": verified, "verified": verified,
            "status": "verified" if verified else "verification_mismatch",
            "verification_status": "verified" if verified else "mismatch",
            "reason": "" if verified else "PR fields do not match the requested values after the update"}


def pr_create(repo: str, *, head: str, base: str = "main", title: str, body: str = "",
              draft: bool = False, expect_head_sha: str | None = None,
              write: bool = False, client: Client | None = None) -> dict:
    """Create a pull request idempotently after verifying the head branch tip and existing PRs.

    If an open PR for ``(head, base)`` already exists, returns ``status="already_exists"``
    without issuing a POST. With ``write=True``, verifies the head tip SHA immediately
    before POST and re-reads the created PR to confirm ``state == "open"``, ``head.sha``,
    and ``base.ref``.
    """
    head = _validate_branch_name(head, field="head")
    base = _validate_branch_name(base, field="base")
    if head == base:
        raise GhOpsError("head and base must be different branches")
    if not isinstance(title, str) or not title.strip():
        raise GhOpsError("title must not be empty")
    if not isinstance(body, str):
        raise GhOpsError("body must be text")
    if expect_head_sha is not None:
        _sha(expect_head_sha)
    client, repo = _client(client), _repo(repo)
    head_sha = _git_ref_tip_sha(client, repo, head).lower()
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-pr-create/1",
        "repository": repo,
        "head": head,
        "base": base,
        "head_sha": head_sha,
        "title": title,
        "draft": bool(draft),
        "dry_run": not write,
        "created": False,
        "number": None,
        "url": None,
    }
    if expect_head_sha is not None and not head_sha.startswith(_sha(expect_head_sha)):
        return {**out, "ok": False, "status": "head_mismatch",
                "reason": f"branch {head!r} tip {head_sha[:12]} does not match --expect-head-sha {expect_head_sha}"}
    existing = [pr for pr in pr_for_branch(repo, head, state="open", client=client)["pulls"]
                if pr.get("base") == base]
    if existing:
        chosen = existing[0]
        return {**out, "status": "already_exists", "number": chosen.get("number"), "url": chosen.get("url")}
    payload: dict[str, Any] = {"head": head, "base": base, "title": title, "body": body}
    if draft:
        payload["draft"] = True
    if not write:
        return {**out, "status": "planned", "would_post": {"path": f"/repos/{repo}/pulls", "body_chars": len(body)}}
    fresh_sha = _git_ref_tip_sha(client, repo, head).lower()
    if fresh_sha != head_sha:
        return {**out, "ok": False, "status": "stale",
                "reason": f"branch {head!r} moved from {head_sha[:12]} to {fresh_sha[:12]} before PR creation"}
    try:
        created = client.request("POST", f"/repos/{repo}/pulls", payload, expect=(201,)).data
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"PR POST did not return success; inspect before retrying: {error}",
            flag_key="created",
        )
    number = created.get("number") if isinstance(created, dict) else None
    url = created.get("html_url") if isinstance(created, dict) else None
    out.update(dry_run=False, created=True, number=number, url=url, mutation_status="succeeded")
    if not isinstance(number, int) or number < 1:
        return {**out, "ok": False, "verified": False, "status": "verification_failed",
                "reason": "PR POST succeeded without a valid PR number"}
    try:
        observed = client.get(f"/repos/{repo}/pulls/{number}")
    except GhOpsError as error:
        return {**out, "ok": False, "verified": False, "status": "verification_uncertain",
                "http_status": error.http_status,
                "reason": f"PR #{number} created but readback failed; inspect before retrying: {error}"}
    obs_head_sha = ((observed.get("head") or {}).get("sha") or "").lower()
    obs_base_ref = (observed.get("base") or {}).get("ref")
    verified = observed.get("state") == "open" and obs_head_sha == head_sha and obs_base_ref == base
    return {**out, "ok": verified, "verified": verified, "url": observed.get("html_url") or url,
            "status": "verified" if verified else "verification_mismatch",
            "reason": "" if verified else "created PR readback did not match expected open state, head SHA, or base"}


_REVIEW_EVENT_STATES = {
    "APPROVE": "APPROVED",
    "REQUEST_CHANGES": "CHANGES_REQUESTED",
    "COMMENT": "COMMENTED",
}


def pr_review(repo: str, number: int, *, event: str, body: str = "",
              expect_head_sha: str | None = None, write: bool = False,
              client: Client | None = None) -> dict:
    """Submit a pull request review (APPROVE, REQUEST_CHANGES, or COMMENT) pinned to head_sha.

    Dry-run by default. ``REQUEST_CHANGES`` and ``COMMENT`` require a non-empty
    body. With ``write=True``, re-reads the PR immediately before POST to confirm
    ``head_sha`` has not moved, then reads back the created review to verify its
    state and ``commit_id``.
    """
    if isinstance(number, bool) or int(number) < 1:
        raise GhOpsError("PR number must be a positive integer")
    norm_event = (event or "").strip().upper().replace("-", "_")
    if norm_event not in _REVIEW_EVENT_STATES:
        raise GhOpsError("review event must be APPROVE, REQUEST_CHANGES, or COMMENT")
    if not isinstance(body, str):
        raise GhOpsError("body must be text")
    if norm_event in ("REQUEST_CHANGES", "COMMENT") and not body.strip():
        raise GhOpsError(f"{norm_event} review requires a non-empty body")
    if expect_head_sha is not None:
        _sha(expect_head_sha)
    client, repo, number = _client(client), _repo(repo), int(number)
    pr_path = f"/repos/{repo}/pulls/{number}"
    pr = client.get(pr_path)
    state = pr.get("state")
    head_sha = ((pr.get("head") or {}).get("sha") or "").lower()
    if len(head_sha) != 40 or not _SHA_RE.fullmatch(head_sha):
        raise GhOpsError("PR response missing valid 40-hex head SHA")
    reviews_path = f"{pr_path}/reviews"
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-pr-review/1",
        "repository": repo,
        "number": number,
        "event": norm_event,
        "head_sha": head_sha,
        "dry_run": not write,
        "submitted": False,
        "review_id": None,
        "url": None,
    }
    if state != "open":
        return {**out, "ok": False, "status": "not_open",
                "reason": f"PR is {state!r}, not 'open'"}
    if expect_head_sha is not None and not head_sha.startswith(_sha(expect_head_sha)):
        return {**out, "ok": False, "status": "head_mismatch",
                "reason": f"PR head SHA {head_sha[:12]} does not match --expect-head-sha {expect_head_sha}"}
    payload: dict[str, Any] = {"event": norm_event, "commit_id": head_sha}
    if body:
        payload["body"] = body
    if not write:
        return {**out, "status": "planned",
                "would_post": {"path": reviews_path, "event": norm_event, "commit_id": head_sha, "body_chars": len(body)}}
    fresh = client.get(pr_path)
    fresh_sha = ((fresh.get("head") or {}).get("sha") or "").lower()
    if fresh.get("state") != "open" or fresh_sha != head_sha:
        return {**out, "ok": False, "status": "stale",
                "reason": f"PR #{number} state or head SHA changed before review submission"}
    try:
        created = client.request("POST", reviews_path, payload, expect=(200, 201)).data
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"PR review POST did not return success; inspect before retrying: {error}",
            flag_key="submitted",
        )
    review_id = created.get("id") if isinstance(created, dict) else None
    url = created.get("html_url") if isinstance(created, dict) else None
    out.update(dry_run=False, submitted=True, review_id=review_id, url=url, mutation_status="succeeded")
    if not isinstance(review_id, int) or review_id < 1:
        return {**out, "ok": False, "verified": False, "status": "verification_failed",
                "reason": "PR review POST succeeded without a valid review id"}
    try:
        observed = client.get(f"{reviews_path}/{review_id}")
    except GhOpsError as error:
        return {**out, "ok": False, "verified": False, "status": "verification_uncertain",
                "http_status": error.http_status,
                "reason": f"PR review {review_id} submitted but readback failed; inspect before retrying: {error}"}
    expected_state = _REVIEW_EVENT_STATES[norm_event]
    obs_commit = (observed.get("commit_id") or "").lower()
    verified = observed.get("state") == expected_state and obs_commit == head_sha
    return {**out, "ok": verified, "verified": verified, "url": observed.get("html_url") or url,
            "status": "verified" if verified else "verification_mismatch",
            "reason": "" if verified else "review readback state or commit_id did not match requested review"}


def pr_ready(repo: str, number: int, *, draft: bool = False,
             expect_head_sha: str | None = None, write: bool = False,
             client: Client | None = None) -> dict:
    """Mark an open pull request ready for review (or convert to draft when ``draft=True``).

    Dry-run by default. Uses GitHub's GraphQL ``markPullRequestReadyForReview`` /
    ``convertPullRequestToDraft`` mutation and verifies the resulting ``draft``
    state via REST readback.
    """
    if isinstance(number, bool) or int(number) < 1:
        raise GhOpsError("PR number must be a positive integer")
    if expect_head_sha is not None:
        _sha(expect_head_sha)
    client, repo, number = _client(client), _repo(repo), int(number)
    pr_path = f"/repos/{repo}/pulls/{number}"
    pr = client.get(pr_path)
    state = pr.get("state")
    current_draft = bool(pr.get("draft"))
    head_sha = ((pr.get("head") or {}).get("sha") or "").lower()
    node_id = pr.get("node_id")
    target_draft = bool(draft)
    mutation_name = "convertPullRequestToDraft" if target_draft else "markPullRequestReadyForReview"
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-pr-ready/1",
        "repository": repo,
        "number": number,
        "head_sha": head_sha,
        "from_draft": current_draft,
        "to_draft": target_draft,
        "dry_run": not write,
        "changed": False,
        "url": pr.get("html_url"),
    }
    if state != "open":
        return {**out, "ok": False, "status": "not_open",
                "reason": f"PR is {state!r}, not 'open'"}
    if expect_head_sha is not None and not head_sha.startswith(_sha(expect_head_sha)):
        return {**out, "ok": False, "status": "head_mismatch",
                "reason": f"PR head SHA {head_sha[:12]} does not match --expect-head-sha {expect_head_sha}"}
    if current_draft == target_draft:
        return {**out, "status": "already_satisfied",
                "reason": "PR is already a draft" if target_draft else "PR is already ready for review"}
    if not isinstance(node_id, str) or not node_id:
        raise GhOpsError("PR response missing node_id required for GraphQL mutation")
    if not write:
        return {**out, "status": "planned",
                "would_mutate": {"mutation": mutation_name, "pullRequestId": node_id}}
    query = f"mutation($id:ID!){{{mutation_name}(input:{{pullRequestId:$id}}){{pullRequest{{isDraft}}}}}}"
    try:
        gql = client.request("POST", "/graphql", {"query": query, "variables": {"id": node_id}}, expect=(200,)).data
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"{mutation_name} mutation did not return success; inspect before retrying: {error}",
            flag_key="changed",
        )
    if isinstance(gql, dict) and gql.get("errors"):
        return {**out, "ok": False, "dry_run": False, "changed": False, "verified": False,
                "status": "mutation_failed", "mutation_status": "failed",
                "reason": f"GraphQL {mutation_name} returned errors"}
    out.update(dry_run=False, changed=True, mutation_status="succeeded")
    try:
        observed = client.get(pr_path)
    except GhOpsError as error:
        return {**out, "ok": False, "verified": False, "status": "verification_uncertain",
                "http_status": error.http_status,
                "reason": f"PR #{number} mutated but readback failed; inspect before retrying: {error}"}
    verified = observed.get("state") == "open" and bool(observed.get("draft")) == target_draft
    return {**out, "ok": verified, "verified": verified,
            "status": "verified" if verified else "verification_mismatch",
            "reason": "" if verified else "PR readback draft state did not match requested state"}


def _validate_labels(labels: tuple[str, ...] | list[str]) -> list[str]:
    out: list[str] = []
    for name in labels or ():
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or any(c in name for c in "\r\n\x00"):
            raise GhOpsError(f"invalid label name: {name!r}")
        if name not in out:
            out.append(name)
    return out


def issue_create(repo: str, *, title: str, body: str = "", labels: tuple[str, ...] | list[str] = (),
                 write: bool = False, client: Client | None = None) -> dict:
    """Create a repository Issue after validating any requested labels already exist.

    Dry-run by default. Never creates new repository labels implicitly; missing
    labels return ``status="rejected_missing_labels"``. With ``write=True``,
    POSTs to ``/repos/{repo}/issues`` and reads back the created Issue to verify.
    """
    if not isinstance(title, str) or not title.strip():
        raise GhOpsError("title must not be empty")
    if not isinstance(body, str):
        raise GhOpsError("body must be text")
    clean_labels = _validate_labels(labels)
    client, repo = _client(client), _repo(repo)
    missing: list[str] = []
    for name in clean_labels:
        try:
            client.get(f"/repos/{repo}/labels/{urllib.parse.quote(name, safe='')}")
        except GhOpsError as error:
            if error.http_status != 404:
                raise
            missing.append(name)
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-issue-create/1",
        "repository": repo,
        "title": title,
        "labels": clean_labels,
        "missing_labels": missing,
        "dry_run": not write,
        "created": False,
        "number": None,
        "url": None,
    }
    if missing:
        return {**out, "ok": False, "status": "rejected_missing_labels",
                "reason": f"labels do not exist in {repo}: {', '.join(missing)}"}
    payload: dict[str, Any] = {"title": title, "body": body}
    if clean_labels:
        payload["labels"] = clean_labels
    if not write:
        return {**out, "status": "planned",
                "would_post": {"path": f"/repos/{repo}/issues", "body_chars": len(body), "labels": clean_labels}}
    try:
        created = client.request("POST", f"/repos/{repo}/issues", payload, expect=(201,)).data
    except GhOpsError as error:
        return _mutation_error_receipt(
            out, error,
            f"Issue POST did not return success; inspect before retrying: {error}",
            flag_key="created",
        )
    number = created.get("number") if isinstance(created, dict) else None
    url = created.get("html_url") if isinstance(created, dict) else None
    out.update(dry_run=False, created=True, number=number, url=url, mutation_status="succeeded")
    if not isinstance(number, int) or number < 1:
        return {**out, "ok": False, "verified": False, "status": "verification_failed",
                "reason": "Issue POST succeeded without a valid issue number"}
    try:
        observed = client.get(f"/repos/{repo}/issues/{number}")
    except GhOpsError as error:
        return {**out, "ok": False, "verified": False, "status": "verification_uncertain",
                "http_status": error.http_status,
                "reason": f"Issue #{number} created but readback failed; inspect before retrying: {error}"}
    verified = (
        isinstance(observed, dict)
        and "pull_request" not in observed
        and observed.get("state") == "open"
        and observed.get("title") == title
    )
    return {**out, "ok": verified, "verified": verified, "url": observed.get("html_url") or url,
            "status": "verified" if verified else "verification_mismatch",
            "reason": "" if verified else "created Issue readback did not match expected open state or title"}


def issue_edit(repo: str, number: int, *, title: str | None = None, state: str | None = None,
               state_reason: str | None = None, body: str | None = None, append_body: str | None = None,
               write: bool = False, client: Client | None = None) -> dict:
    """Edit Issue metadata (title, state, state_reason, body/append_body), rejecting PRs.

    Shares ``_apply_append_body`` with :func:`pr_edit`, re-reads before append
    PATCH to detect concurrent changes, and verifies updated fields on readback.
    """
    if isinstance(number, bool) or int(number) < 1:
        raise GhOpsError("Issue number must be a positive integer")
    fields = {key: value for key, value in (
        ("title", title), ("state", state), ("state_reason", state_reason), ("body", body),
    ) if value is not None}
    if body is not None and append_body is not None:
        raise GhOpsError("--body-file and --append-body-file are mutually exclusive")
    if not fields and append_body is None:
        raise GhOpsError("pass at least one of --title, --state, --state-reason, --body-file, --append-body-file")
    if state is not None and state not in _PR_EDIT_STATES:
        raise GhOpsError(f"--state must be one of {', '.join(_PR_EDIT_STATES)}")
    if state_reason is not None and state_reason not in _ISSUE_STATE_REASONS:
        raise GhOpsError(f"--state-reason must be one of {', '.join(_ISSUE_STATE_REASONS)}")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise GhOpsError("title must not be empty")
    if body is not None and not isinstance(body, str):
        raise GhOpsError("body must be text")
    if append_body is not None and (not isinstance(append_body, str) or not append_body.strip()):
        raise GhOpsError("append body must not be empty")
    client, repo, number = _client(client), _repo(repo), int(number)
    path = f"/repos/{repo}/issues/{number}"
    issue = client.get(path)
    if "pull_request" in issue:
        raise GhOpsError(f"{repo}#{number} is a pull request, not an issue; use pr-edit")

    def snapshot(item: dict) -> dict:
        return {"title": item.get("title"), "state": item.get("state"),
                "state_reason": item.get("state_reason"), "body": item.get("body") or ""}

    current = snapshot(issue)
    if append_body is not None:
        fields["body"] = _apply_append_body(current["body"], append_body)
    report = {key: {"from": current[key], "to": value} for key, value in fields.items()}
    out: dict[str, Any] = {
        "ok": True,
        "schema": "gh-ops-issue-edit/1",
        "repository": repo,
        "number": number,
        "dry_run": not write,
        "changed": False,
        "fields": report,
        "mutation_status": "not_attempted",
        "verification_status": "not_attempted",
    }
    if all(current[key] == value for key, value in fields.items()):
        return {**out, "status": "already_satisfied", "reason": "unchanged"}
    if not write:
        return {**out, "status": "planned"}
    if append_body is not None:
        fresh = client.get(path)
        if snapshot(fresh) != current:
            return {**out, "ok": False, "status": "stale",
                    "reason": "Issue changed before append; inspect and re-plan"}
    try:
        client.request("PATCH", path, fields)
    except GhOpsError as error:
        receipt = _mutation_error_receipt(out, error, "Issue PATCH failed; inspect before retrying", flag_key="changed")
        receipt.pop("verified", None)
        return receipt
    out.update(changed=True, mutation_status="succeeded")
    try:
        updated = snapshot(client.get(path))
    except GhOpsError:
        return {**out, "ok": False, "verified": False, "status": "verification_failed",
                "verification_status": "failed",
                "reason": "Issue updated but readback failed; inspect before retrying"}
    verified = all(updated[key] == value for key, value in fields.items())
    return {**out, "ok": verified, "verified": verified,
            "status": "verified" if verified else "verification_mismatch",
            "verification_status": "verified" if verified else "mismatch",
            "reason": "" if verified else "Issue fields do not match the requested values after the update"}



def _pr_retarget_snapshot(pr: dict) -> dict:
    base = pr.get("base") or {}
    head = pr.get("head") or {}
    return {"state": pr.get("state"), "merged": bool(pr.get("merged")),
            "base_ref": base.get("ref"), "base_sha": base.get("sha"), "head_sha": head.get("sha"),
            "url": pr.get("html_url")}


def _pr_retarget_stale_reason(before: dict, after: dict, *, expect_head_sha: str | None) -> str:
    if after.get("state") != "open":
        return "merged" if after.get("merged") else f"PR is {after.get('state')}"
    if after.get("base_ref") != before.get("base_ref"):
        return (f"base_ref changed from {before.get('base_ref')!r} to {after.get('base_ref')!r} "
                "before PATCH")
    if after.get("head_sha") != before.get("head_sha"):
        return (f"head SHA changed from {(before.get('head_sha') or '')[:12]} "
                f"to {(after.get('head_sha') or '')[:12]} before PATCH")
    if expect_head_sha is not None:
        prefix = _sha(expect_head_sha)
        head = (after.get("head_sha") or "").lower()
        if not head.startswith(prefix):
            return f"head SHA {head[:12]} does not match --expect-head-sha {expect_head_sha}"
    return ""


def pr_retarget(repo: str, number: int, base: str = "main", *, write: bool = False,
                allow_unmerged_commits: bool = False, allow_compare_failure: bool = False,
                expect_head_sha: str | None = None, client: Client | None = None) -> dict:
    """Change a PR's base branch (for example a stacked PR onto main after its parent merged).

    Dry-run by default. Compares the old base with the new one: commits on the old
    base that are not in the new base would join the PR diff, so ``--write`` is
    refused unless ``--allow-unmerged-commits``. A compare failure (for example a
    deleted old base) needs ``--allow-compare-failure``. Immediately before PATCH,
    the PR and old-base tip SHAs are re-read and must still match the compare-time
    snapshot. Verifies by re-reading the PR after PATCH.
    """
    if int(number) < 1:
        raise GhOpsError("PR number must be a positive integer")
    if not isinstance(base, str):
        raise GhOpsError("base is required")
    base = _validate_branch_name(base)
    if expect_head_sha is not None:
        _sha(expect_head_sha)
    client = _client(client)
    repo = _repo(repo)
    number = int(number)
    path = f"/repos/{repo}/pulls/{number}"

    def pull_snapshot() -> dict:
        return _pr_retarget_snapshot(client.get(path))

    head = pull_snapshot()
    old = head["base_ref"]
    out: dict[str, Any] = {"ok": True, "schema": "gh-ops-pr-retarget/1", "repository": repo, "number": number,
                           "from": old, "to": base, "write": bool(write), "url": head.get("url"),
                           "observed_at": _utc_now_iso()}
    if head["state"] != "open":
        out["status"] = "not_open"
        out["ok"] = False
        out["reason"] = "merged" if head["merged"] else f"PR is {head['state']}"
        return out
    if old == base:
        out["status"] = "already_satisfied"
        out["reason"] = "base already matches"
        return out
    old_tip_sha = _git_ref_tip_sha_optional(client, repo, old) if old else None
    if old:
        out["old_base_tip_sha"] = old_tip_sha
    compare_path = (f"/repos/{repo}/compare/{urllib.parse.quote(base, safe='')}"
                    f"...{urllib.parse.quote(old or '', safe='')}")
    compare_failed = False
    ahead_by = 0
    try:
        cmp = client.get(compare_path)
        ahead_raw = cmp.get("ahead_by")
        if ahead_raw is None:
            compare_failed = True
            out["old_base_unmerged_commits"] = None
            out["old_base_commit_subjects"] = []
            out["compare_error"] = ("missing ahead_by in compare response" if "ahead_by" not in cmp
                                    else "null ahead_by in compare response")
        else:
            try:
                ahead_by = int(ahead_raw)
            except (TypeError, ValueError):
                compare_failed = True
                out["old_base_unmerged_commits"] = None
                out["old_base_commit_subjects"] = []
                out["compare_error"] = "invalid ahead_by in compare response"
            else:
                if ahead_by < 0:
                    compare_failed = True
                    out["old_base_unmerged_commits"] = None
                    out["old_base_commit_subjects"] = []
                    out["compare_error"] = "negative ahead_by in compare response"
                else:
                    out["old_base_unmerged_commits"] = ahead_by
                    commits = cmp.get("commits") or []
                    out["old_base_commit_subjects"] = [
                        _commit_message_subject((item.get("commit") or {}).get("message"))
                        for item in commits[:5]]
    except GhOpsError as error:
        compare_failed = True
        out["old_base_unmerged_commits"] = None
        out["old_base_commit_subjects"] = []
        out["compare_error"] = "not_found" if error.http_status == 404 else str(error)
    unmerged_risky = ahead_by > 0
    if unmerged_risky and old:
        tree_info = _branch_tip_tree_match(client, repo, base, old)
        out["tree_compare"] = tree_info
        if tree_info["matched"]:
            unmerged_risky = False
            out["unmerged_commit_tree_match"] = True
    old_label = _base_ref_label(old)
    if compare_failed:
        out["warning"] = f"could not compare {old_label} with {base}"
    elif unmerged_risky:
        out["warning"] = f"{old_label} has {ahead_by} commit(s) not in {base}; they would join the diff"
    if not write:
        out["status"] = "planned"
        out["dry_run"] = True
        return out
    if compare_failed and not allow_compare_failure:
        out["status"] = "refused_compare_failure"
        out["ok"] = False
        out["reason"] = out["warning"]
        return out
    if unmerged_risky and not allow_unmerged_commits:
        out["status"] = "refused_unmerged_base"
        out["ok"] = False
        out["reason"] = out.get("warning", "")
        return out
    fresh = pull_snapshot()
    old_tip_fresh = _git_ref_tip_sha_optional(client, repo, old) if old else None
    allow_missing_tips = compare_failed and allow_compare_failure
    tip_stale = _pr_retarget_old_tip_stale(old_tip_sha, old_tip_fresh, allow_both_missing=allow_missing_tips)
    if tip_stale:
        out["status"] = "refused_stale_pr"
        out["ok"] = False
        out["reason"] = tip_stale
        return out
    stale = _pr_retarget_stale_reason(head, fresh, expect_head_sha=expect_head_sha)
    if stale:
        out["status"] = "refused_stale_pr"
        out["ok"] = False
        out["reason"] = stale
        return out
    client.request("PATCH", path, {"base": base})
    after = pull_snapshot()
    verified = after["base_ref"] == base
    out["status"] = "verified" if verified else "verification_mismatch"
    out["ok"] = verified
    out["dry_run"] = False
    if not verified:
        out["reason"] = f"base is {after['base_ref']!r} after PATCH, expected {base!r}"
    return out


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _blank_to_none(value: Any, label: str) -> str | None:
    """Strip ``value``. ``None`` and whitespace-only strings are unset."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise GhOpsError(f"{label} must be a string")
    return value.strip() or None


def _merge_policy_path(policy_file: str | None, env: Mapping[str, str], *, explicit_method: bool) -> str | None:
    """``--policy-file`` wins. The env file is ignored when ``--method`` is explicit."""
    if policy_file is not None:
        if not isinstance(policy_file, str):
            raise GhOpsError("--policy-file must be a string")
        path = policy_file.strip()
        if not path:
            raise GhOpsError("merge policy file path is empty")
        return path
    if explicit_method:
        return None
    raw = env.get("GH_OPS_MERGE_POLICY_FILE")
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise GhOpsError("GH_OPS_MERGE_POLICY_FILE must be a string")
    return raw.strip() or None


def _validate_merge_policy(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise GhOpsError("merge policy must be a JSON object")
    policy: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not _REPO_RE.fullmatch(key):
            raise GhOpsError("merge policy key must look like OWNER/REPO")
        if value not in MERGE_METHODS:
            raise GhOpsError(f"merge policy value for {key} must be merge, squash, or rebase")
        policy[key] = value
    return policy


def _load_merge_policy(path: str) -> dict[str, str]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise GhOpsError(_one_line(f"merge policy file: {error}")) from None
    except UnicodeError:
        raise GhOpsError("merge policy file is not valid UTF-8") from None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise GhOpsError(_one_line(f"merge policy file is not valid JSON: {error.msg}")) from None
    return _validate_merge_policy(payload)


def resolve_merge_method(repo: str, *, method: str | None = None, policy_file: str | None = None,
                         environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Resolve a ``pr-merge`` method and the source that selected it.

    Precedence is explicit ``method``, then the policy entry for ``repo``,
    then ``GH_OPS_MERGE_METHOD``, then ``squash``. Blank strings are unset.
    ``policy_file`` (``--policy-file``) wins over ``GH_OPS_MERGE_POLICY_FILE``.
    That environment file is not read when ``method`` is explicit and
    ``policy_file`` is omitted. Policy values must be ``merge``, ``squash``,
    or ``rebase``; a non-object document is rejected.
    """
    env = os.environ if environ is None else environ
    repository = _repo(repo)
    explicit = _blank_to_none(method, "--method")
    path = _merge_policy_path(policy_file, env, explicit_method=explicit is not None)
    policy = _load_merge_policy(path) if path else {}
    if explicit is not None:
        if explicit not in MERGE_METHODS:
            raise GhOpsError(f"--method must be one of {', '.join(MERGE_METHODS)}")
        return {"method": explicit, "source": "cli"}
    if repository in policy:
        return {"method": policy[repository], "source": "policy"}
    env_method = _blank_to_none(env.get("GH_OPS_MERGE_METHOD"), "GH_OPS_MERGE_METHOD")
    if env_method is not None:
        if env_method not in MERGE_METHODS:
            raise GhOpsError(f"GH_OPS_MERGE_METHOD must be one of {', '.join(MERGE_METHODS)}")
        return {"method": env_method, "source": "env"}
    return {"method": "squash", "source": "default"}


def merge_commit_parent_gate(commit: Any, head: str) -> dict[str, Any]:
    """Accept a merge commit only when it has two parents and ``parents[1]`` is ``head``."""
    if not isinstance(commit, dict):
        return {"ok": False, "reason": "merge commit response was not an object",
                "parent_count": None, "parents": None, "html_url": None}
    html = commit.get("html_url")
    html_url = html if isinstance(html, str) and html else None
    raw_parents = commit.get("parents")
    if not isinstance(raw_parents, list):
        return {"ok": False, "reason": "merge commit response did not include a parents array",
                "parent_count": None, "parents": None, "html_url": html_url}
    parents: list[str] = []
    for item in raw_parents:
        sha = item.get("sha") if isinstance(item, dict) else None
        if not isinstance(sha, str) or not sha:
            return {"ok": False, "reason": "merge commit parent is missing sha",
                    "parent_count": len(raw_parents), "parents": parents, "html_url": html_url}
        parents.append(sha.lower())
    expected = head.lower()
    if len(parents) == 2 and parents[1] == expected:
        return {"ok": True, "reason": None, "parent_count": 2, "parents": parents, "html_url": html_url}
    shown = ", ".join(parents) if parents else "(none)"
    return {"ok": False, "reason": (f"merge commit must have exactly 2 parents and parents[1] equal to head {expected}; "
                                    f"got {len(parents)} ({shown})"),
            "parent_count": len(parents), "parents": parents, "html_url": html_url}


def pr_merge(repo: str, number: int, *, sha: str, min_checks: int = 1, method: str = "squash",
             message: str | None = None, title: str | None = None, ignore: str | None = None,
             write: bool = False, client: Client | None = None, require_merge_commit: bool = False,
             method_source: str | None = None) -> dict:
    """Verify, then (only with ``write=True``) merge a PR in one call.

    Preconditions: open, ``mergeable_state == "clean"``, head matches
    ``sha`` (an abbreviated SHA must match exactly one PR commit), and the
    head has at least ``min_checks`` check runs, all completed and passing.
    Any failed precondition returns ``ok: False`` without an HTTP write.
    The merge request always pins ``sha`` to the verified head. ``ignore`` is a
    regex of check names (e.g. ``(?i)copilot`` for the review bot) dropped
    before judging; they are listed under ``checks["ignored"]``.

    ``require_merge_commit`` demands ``method == "merge"`` before any request.
    After a write it GETs the merge commit and accepts it only when that commit
    has exactly two parents and ``parents[1]`` is the verified head SHA.
    """
    if method not in MERGE_METHODS:
        raise GhOpsError(f"--method must be one of {', '.join(MERGE_METHODS)}")
    if method_source is None:
        method_source = "default" if method == "squash" else "cli"
    if type(require_merge_commit) is not bool:
        raise GhOpsError("--require-merge-commit must be a boolean")
    if require_merge_commit and method != "merge":
        raise GhOpsError(
            f"--require-merge-commit requires method merge; resolved {method} from {method_source}")
    if min_checks < 1:
        raise GhOpsError("--min-checks must be at least 1; zero check runs never counts as green")
    try:
        pattern = re.compile(ignore) if ignore else None
    except re.error as error:
        raise GhOpsError(f"--ignore is not a valid regex: {error}") from None
    client, repo, prefix = _client(client), _repo(repo), _sha(sha)
    path = f"/repos/{repo}/pulls/{int(number)}"
    pr = client.get(path)
    head = ((pr.get("head") or {}).get("sha") or "").lower()
    matching = [commit["sha"] for commit in client.paginate(path + "/commits") if commit["sha"].lower().startswith(prefix)]
    pre_merge = {
        "state": pr.get("state"),
        "merged": bool(pr.get("merged")),
        "mergeable_state": pr.get("mergeable_state"),
        "head_sha": head,
        "sha_matches_head": head.startswith(prefix),
        "sha_prefix_matches": len(matching),
    }
    failures = []
    if pr.get("state") != "open" or pre_merge["merged"]:
        failures.append("PR is not open")
    if pr.get("mergeable_state") != "clean":
        failures.append(f"mergeable_state is {pr.get('mergeable_state')!r}, not 'clean'")
    if not pre_merge["sha_matches_head"]:
        failures.append(f"head {head[:12]} does not match --sha {sha}")
    elif len(matching) > 1:
        failures.append(f"--sha {sha} matches {len(matching)} commits in this PR; pass a longer SHA")
    elif not matching:
        failures.append("the PR commit list does not contain the head commit; refusing to merge")
    if pre_merge["sha_matches_head"] and len(matching) == 1:
        runs = _check_runs(client, repo, head)
        ignored = [run for run in runs if pattern and pattern.search(run.get("name") or "")]
        checks = _summarize_checks([run for run in runs if run not in ignored], min_checks)
        checks["ignored"] = [{"name": run.get("name"), "conclusion": run.get("conclusion")} for run in ignored]
        if not checks["ok"]:
            failures.append(checks["reason"])
    else:
        checks = {"ok": False, "reason": "not evaluated: --sha does not identify the PR head", "runs": []}
    result = {"ok": False, "dry_run": not write, "pre_merge": pre_merge, "checks": checks,
              "merged": False, "merge_sha": None, "failures": failures,
              "merge_method": method, "merge_method_source": method_source,
              "require_merge_commit": require_merge_commit}
    if failures:
        return result
    body: dict = {"sha": head, "merge_method": method}
    if title is not None:
        body["commit_title"] = title
    if message is not None:
        body["commit_message"] = message
    if not write:
        result.update(ok=True, would_merge=body)
        return result
    response = client.request("PUT", path + "/merge", body, expect=(200, 405, 409))
    data = response.data if isinstance(response.data, dict) else {}
    merged = response.status == 200 and bool(data.get("merged"))
    merge_sha = data.get("sha") if merged else None
    result.update(ok=merged, merged=merged, merge_sha=merge_sha)
    if not merged:
        result["failures"] = [f"merge rejected: HTTP {response.status} {data.get('message', '')}".strip()]
        return result
    if not require_merge_commit:
        return result
    if not isinstance(merge_sha, str) or not merge_sha:
        reason = "merge response did not include a commit sha"
        result.update(ok=False, reason=reason, failures=[reason])
        return result
    commit = client.get(f"/repos/{repo}/commits/{_quote(merge_sha)}")
    gate = merge_commit_parent_gate(commit, head)
    result.update(parent_count=gate["parent_count"], parents=gate["parents"], html_url=gate["html_url"],
                  merge_sha=merge_sha)
    if not gate["ok"]:
        result.update(ok=False, reason=gate["reason"], failures=[gate["reason"]])
    return result


def file_put(repo: str, path: str, *, content: bytes, branch: str, message: str, write: bool = False,
             allow_default_branch: bool = False, client: Client | None = None) -> dict:
    """Create or update one file through the contents API.

    Refuses to write to the repository's default branch unless
    ``allow_default_branch=True`` (checked first, before anything else, and
    regardless of ``write``). A dry run reports create-vs-update, the local
    size, and the current blob SHA; identical content short-circuits to
    ``ok: True`` with no HTTP write at all (``reason: "unchanged"``). With
    ``write=True``, it PUTs the base64-encoded content and returns the new
    commit SHA.
    """
    client, repo = _client(client), _repo(repo)
    default_branch = client.get(f"/repos/{repo}")["default_branch"]
    if branch == default_branch and not allow_default_branch:
        return {"ok": False, "dry_run": not write, "reason":
                f"refusing to write to the default branch {default_branch!r} without --allow-default-branch"}
    contents_path = f"/repos/{repo}/contents/{_quote(path)}"
    response = client.request("GET", contents_path, params={"ref": branch}, expect=(200, 404))
    current = response.data if response.status == 200 and isinstance(response.data, dict) else {}
    sha = current.get("sha")
    exists = sha is not None
    action = "update" if exists else "create"
    existing = base64.b64decode(current["content"]) if current.get("content") is not None else None
    if exists and existing == content:
        return {"ok": True, "changed": False, "action": action, "path": path, "branch": branch,
                "local_size": len(content), "sha": sha, "reason": "unchanged"}
    if not write:
        return {"ok": True, "dry_run": True, "changed": False, "action": action, "path": path, "branch": branch,
                "local_size": len(content), "sha": sha}
    body: dict = {"message": message, "content": base64.b64encode(content).decode("ascii"), "branch": branch}
    if sha:
        body["sha"] = sha
    data = client.request("PUT", contents_path, body, expect=(200, 201)).data
    commit_sha = (data.get("commit") or {}).get("sha")
    return {"ok": bool(commit_sha), "dry_run": False, "changed": True, "action": action, "path": path,
            "branch": branch, "local_size": len(content), "sha": (data.get("content") or {}).get("sha"),
            "commit_sha": commit_sha}


_COMMIT_FILES_MAX = 100
_COMMIT_FILE_BYTES = 10 * 1024 * 1024


def _git_blob_sha(data: bytes) -> str:
    return gh_identity.git_blob_sha(data)



def _commit_files_path(path: Any) -> str:
    if (not isinstance(path, str) or not path or path.startswith("/") or "\\" in path
            or any(part in ("", ".", "..", ".git") for part in path.split("/"))):
        raise GhOpsError(f"invalid repository path: {path!r}")
    return path


@dataclass(frozen=True)
class _BlobRef:
    sha: str


def _stdin_commit_files(stream) -> dict[str, bytes | _BlobRef]:
    rows = json.load(stream)
    if not isinstance(rows, list) or len(rows) > _COMMIT_FILES_MAX:
        raise GhOpsError(f"expected a JSON array of at most {_COMMIT_FILES_MAX} files")
    files = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) not in ({"path", "encoding", "content"}, {"path", "blob_sha"}):
            raise GhOpsError("expected path and either blob_sha or encoding and content")
        path = _commit_files_path(row["path"])
        if path in files:
            raise GhOpsError(f"duplicate repository path: {path}")
        if "blob_sha" in row:
            sha = row["blob_sha"]
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                raise GhOpsError(f"{path}: expected a full Git blob SHA")
            files[path] = _BlobRef(sha.lower())
            continue
        content = row["content"]
        if not isinstance(content, str):
            raise GhOpsError(f"{path}: content must be a string")
        if row["encoding"] == "base64":
            try:
                data = base64.b64decode(content, validate=True)
            except ValueError:
                raise GhOpsError(f"{path}: invalid Base64") from None
        elif row["encoding"] == "utf-8":
            data = content.encode("utf-8")
        else:
            raise GhOpsError(f"{path}: encoding must be utf-8 or base64")
        if len(data) > _COMMIT_FILE_BYTES:
            raise GhOpsError(f"{path}: larger than {_COMMIT_FILE_BYTES} bytes")
        files[path] = data
    return files


def commit_files(repo: str, branch: str, files: dict, message: str, *, deletes: tuple[str, ...] = (),
                 expect_head: str | None = None, write: bool = False, allow_default_branch: bool = False,
                 client: Client | None = None) -> dict:
    """Commit several files to ``branch`` in ONE commit through the Git Data API (no clone).

    The blobs -> tree -> commit -> ref sequence of a connector ``create_tree``
    call, planned first. A dry run lists each path as ``new``, ``changed``,
    ``unchanged``, ``delete`` or ``absent`` with its size and Git blob SHA, and
    issues no write. Like ``file-put`` it refuses the default branch unless
    ``allow_default_branch``. ``expect_head`` refuses if the branch moved; the
    ref update is fast-forward only (``force: false``), and unchanged blobs are
    not uploaded. After writing it re-reads the branch and the new tree and
    compares every blob SHA with the local bytes.
    """
    client, repo = _client(client), _repo(repo)
    branch = _validate_branch_name(branch, field="branch")
    if not isinstance(message, str) or not message.strip():
        raise GhOpsError("commit message is required")
    files = {_commit_files_path(path): data for path, data in dict(files).items()}
    deletes = tuple(_commit_files_path(path) for path in deletes)
    if not files and not deletes:
        raise GhOpsError("nothing to commit")
    if len(files) + len(deletes) > _COMMIT_FILES_MAX:
        raise GhOpsError(f"at most {_COMMIT_FILES_MAX} paths per commit")
    if set(files) & set(deletes):
        raise GhOpsError("a path cannot be both written and deleted")
    for path, data in files.items():
        if isinstance(data, _BlobRef):
            continue
        if not isinstance(data, bytes):
            raise GhOpsError(f"{path}: content must be bytes")
        if len(data) > _COMMIT_FILE_BYTES:
            raise GhOpsError(f"{path}: larger than {_COMMIT_FILE_BYTES} bytes")
    if expect_head is not None:
        # A full SHA, compared exactly: a short prefix would let a moved branch through.
        if not isinstance(expect_head, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", expect_head):
            raise GhOpsError(f"expect_head must be the full 40-hex commit SHA, got {expect_head!r}")
        expect_head = expect_head.lower()
    default_branch = client.get(f"/repos/{repo}")["default_branch"]
    out: dict = {"ok": False, "dry_run": not write, "repository": repo, "branch": branch}
    if branch == default_branch and not allow_default_branch:
        return {**out, "reason": f"refusing to write to the default branch {default_branch!r} "
                                 "without --allow-default-branch"}
    head = _git_ref_tip_sha(client, repo, branch)
    out["head"] = head
    if expect_head is not None and head != expect_head:
        return {**out, "reason": f"branch moved: head is {head[:12]}, expected {expect_head}"}
    base_tree = _git_commit_tree_sha(client, repo, head)
    tree = client.get(f"/repos/{repo}/git/trees/{base_tree}", params={"recursive": "1"})
    existing = None if tree.get("truncated") else {
        entry["path"]: entry for entry in tree.get("tree") or [] if entry.get("type") == "blob"}
    blob_sizes = {entry["sha"]: entry.get("size") for entry in tree.get("tree") or [] if entry.get("type") == "blob"}
    plan = []
    for path, data in sorted(files.items()):
        if isinstance(data, _BlobRef):
            sha = data.sha
            size = blob_sizes.get(sha)
            if type(size) is not int or size < 0:
                raise GhOpsError(f"{path}: blob {sha} is not verified in the destination tree; supply content")
            if size > _COMMIT_FILE_BYTES:
                raise GhOpsError(f"{path}: larger than {_COMMIT_FILE_BYTES} bytes")
        else:
            sha = _git_blob_sha(data)
            size = len(data)
        before = None if existing is None else existing.get(path)
        change = ("unknown" if existing is None else "new" if before is None
                  else "unchanged" if before.get("sha") == sha else "changed")
        plan.append({"path": path, "bytes": size, "blob_sha": sha, "change": change,
                     "mode": (before or {}).get("mode", "100644")})
    for path in sorted(deletes):
        plan.append({"path": path, "delete": True,
                     "change": "unknown" if existing is None else "delete" if path in existing else "absent"})
    out["plan"] = plan
    if all(item["change"] in ("unchanged", "absent") for item in plan):
        return {**out, "ok": True, "changed": False, "reason": "unchanged"}
    if not write:
        return {**out, "ok": True, "changed": False}
    known_blobs = set(blob_sizes)
    elements = []
    for item in plan:
        if item.get("delete"):
            if item["change"] != "absent":
                elements.append({"path": item["path"], "mode": "100644", "type": "blob", "sha": None})
            continue
        if item["change"] == "unchanged":
            continue
        if item["blob_sha"] not in known_blobs:
            blob = client.request("POST", f"/repos/{repo}/git/blobs",
                                  {"content": base64.b64encode(files[item["path"]]).decode("ascii"),
                                   "encoding": "base64"}, expect=(201,)).data
            if (blob or {}).get("sha") != item["blob_sha"]:
                return {**out, "reason": f"blob SHA mismatch for {item['path']}"}
            known_blobs.add(item["blob_sha"])
        elements.append({"path": item["path"], "mode": item["mode"], "type": "blob", "sha": item["blob_sha"]})
    new_tree = client.request("POST", f"/repos/{repo}/git/trees", {"base_tree": base_tree, "tree": elements},
                              expect=(201,)).data["sha"]
    commit = client.request("POST", f"/repos/{repo}/git/commits",
                            {"message": message, "tree": new_tree, "parents": [head]}, expect=(201,)).data["sha"]
    out["commit_sha"] = commit
    try:
        client.request("PATCH", f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe='')}",
                       {"sha": commit, "force": False})
    except GhOpsError as error:
        return {**out, "reason": f"ref update refused ({error}); the branch probably moved. The new commit is "
                                 "unreferenced and harmless: re-plan and retry"}
    after = _git_ref_tip_sha(client, repo, branch)
    check = client.get(f"/repos/{repo}/git/trees/{new_tree}", params={"recursive": "1"})
    entries = {entry["path"]: entry.get("sha") for entry in check.get("tree") or [] if entry.get("type") == "blob"}
    verified = (after == commit
                and all(entries.get(item["path"]) == item["blob_sha"] for item in plan if not item.get("delete"))
                and all(item["path"] not in entries for item in plan if item.get("delete")))
    return {**out, "ok": verified, "changed": True, "verified": verified,
            **({} if verified else {"reason": "branch or tree does not match after the write"})}


# --- coordinated multi-repository changes ----------------------------------------

def _fleet_specs(manifest: dict, root: str = ".") -> list[dict]:
    """Load every local input and group duplicate repositories before any I/O."""
    if not isinstance(manifest, dict) or manifest.get("schema") != "gh-ops-fleet/1":
        raise GhOpsError("expected schema gh-ops-fleet/1")
    rows = manifest.get("repositories")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise GhOpsError("repositories must contain 1..100 entries")
    grouped = {}
    allowed = {"repository", "branch", "base", "target_pr", "sources", "files", "deletes", "title", "append_body", "message"}
    for row in rows:
        if not isinstance(row, dict) or set(row) - allowed:
            raise GhOpsError("invalid fleet entry fields")
        if not isinstance(row.get("repository"), str):
            raise GhOpsError("repository must be text")
        repo = _repo(row["repository"])
        group = grouped.setdefault(repo, {"repository": repo, "base": row.get("base", "main"),
                                         "files": {}, "deletes": [], "sources": [], "append_blocks": []})
        for key in ("branch", "base", "target_pr", "title", "message"):
            if key not in row:
                continue
            value = row[key]
            if key == "target_pr":
                if type(value) is not int or value < 1:
                    raise GhOpsError("target_pr must be a positive integer")
            elif not isinstance(value, str) or not value.strip():
                raise GhOpsError(f"{key} must be nonempty text")
            if key in group and group[key] != value:
                raise GhOpsError(f"conflicting {key} for {repo}")
            group[key] = value
        sources = row.get("sources", [])
        deletes = row.get("deletes", [])
        files = row.get("files", {})
        if not isinstance(sources, list) or not isinstance(deletes, list) or not isinstance(files, dict):
            raise GhOpsError("sources/deletes must be lists, files must be an object")
        for number in sources:
            if type(number) is not int or number < 1:
                raise GhOpsError("source PR numbers must be positive integers")
            if number not in group["sources"]:
                group["sources"].append(number)
        for path in deletes:
            path = _commit_files_path(path)
            if path not in group["deletes"]:
                group["deletes"].append(path)
        for path, content in files.items():
            path = _commit_files_path(path)
            if not isinstance(content, dict) or len(content) != 1:
                raise GhOpsError("each file must specify exactly one of text or from")
            if "text" in content and isinstance(content["text"], str):
                data = content["text"].encode("utf-8")
            elif "from" in content and isinstance(content["from"], str):
                # Local inputs are resolved relative to the manifest, not cwd.
                source = Path(root) / content["from"]
                with source.open("rb") as stream:
                    data = stream.read(_COMMIT_FILE_BYTES + 1)
            else:
                raise GhOpsError("file input must be text or from")
            if len(data) > _COMMIT_FILE_BYTES:
                raise GhOpsError("file input exceeds size limit")
            if path in group["files"] and group["files"][path] != data:
                raise GhOpsError(f"conflicting file changes for {repo}:{path}")
            group["files"][path] = data
        if "append_body" in row:
            text = row["append_body"]
            if not isinstance(text, str) or not text.strip():
                raise GhOpsError("append_body must be nonempty text")
            if text not in group["append_blocks"]:
                group["append_blocks"].append(text)
    for group in grouped.values():
        _validate_branch_name(group["base"], field="base")
        if group.get("branch") is not None:
            _validate_branch_name(group["branch"], field="branch")
        if set(group["files"]) & set(group["deletes"]):
            raise GhOpsError("a path cannot be both written and deleted")
        if len(group["files"]) + len(group["deletes"]) > _COMMIT_FILES_MAX:
            raise GhOpsError("too many paths for one repository")
        if len(group["sources"]) > 100:
            raise GhOpsError("too many source PRs")
        if group.get("target_pr") in group["sources"]:
            raise GhOpsError("target PR cannot also be a source")
    return list(grouped.values())


def _fleet_pr(client: Client, repo: str, number: int, base: str, *, target: bool = False) -> dict:
    pr = client.get(f"/repos/{repo}/pulls/{number}")
    head = pr.get("head") or {}
    if not isinstance(pr, dict):
        raise GhOpsError("invalid PR response")
    if (type(pr.get("number")) is not int or pr["number"] != number
            or ((pr.get("base") or {}).get("repo") or {}).get("full_name") != repo
            or (pr.get("base") or {}).get("ref") != base
            or (head.get("repo") or {}).get("full_name") != repo
            or not re.fullmatch(r"[0-9a-f]{40}", head.get("sha") or "")
            or pr.get("state") not in ("open", "closed")):
        raise GhOpsError("PR identity/base mismatch; fork sources require an explicit separate workflow")
    _validate_branch_name(head.get("ref"), field="PR head branch")
    if target and (pr["state"] != "open" or pr.get("merged")):
        raise GhOpsError("target PR must be open and unmerged")
    return pr


def _fleet_contains(client: Client, repo: str, source: str, target: str) -> bool:
    if source == target:
        return True
    data = client.get(f"/repos/{repo}/compare/{source}...{target}")
    return (data.get("status") in ("ahead", "identical")
            and (data.get("base_commit") or {}).get("sha") == source
            and (data.get("merge_base_commit") or {}).get("sha") == source)


def _fleet_ref(client: Client, repo: str, branch: str, *, optional: bool = False) -> str | None:
    response = client.request("GET", f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch, safe='')}",
                              expect=(200, 404) if optional else (200,))
    if response.status == 404:
        return None
    sha = ((response.data or {}).get("object") or {}).get("sha")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise GhOpsError("invalid branch SHA")
    return sha


def _fleet_plan(spec: dict, client: Client) -> dict:
    repo, base = spec["repository"], spec["base"]
    default = client.get(f"/repos/{repo}")["default_branch"]
    opens = client.paginate(f"/repos/{repo}/pulls", params={"state": "open", "base": base})
    number = spec.get("target_pr")
    if number is None:
        # Exact requested branch wins; otherwise reuse the sole main-bound PR.
        matches = [p for p in opens if (p.get("head") or {}).get("ref") == spec.get("branch")] if spec.get("branch") else []
        candidates = matches or opens
        if len(candidates) > 1:
            raise GhOpsError("multiple open PRs; specify target_pr and explicit sources")
        number = candidates[0]["number"] if candidates else None
    target = _fleet_pr(client, repo, number, base, target=True) if number else None
    branch = target["head"]["ref"] if target else spec.get("branch")
    if not branch or branch == default or branch == base:
        raise GhOpsError("a non-base, non-default work branch is required")
    if target and spec.get("branch") and branch != spec["branch"]:
        raise GhOpsError("requested branch differs from existing target PR")
    if not target and not spec.get("title"):
        raise GhOpsError("title is required when creating a PR")
    # Refuse a work branch already attached to an open PR against another base.
    attached = pr_for_branch(repo, branch, state="open", client=client)["pulls"]
    if any(p["number"] != number for p in attached):
        raise GhOpsError("work branch already has another open PR")
    head = _fleet_ref(client, repo, branch, optional=True)
    if target and head != target["head"]["sha"]:
        raise GhOpsError("target PR head differs from its branch")
    sources = [_fleet_pr(client, repo, n, base) for n in spec["sources"]]
    if any(p["number"] == number or p["head"]["ref"] == branch for p in sources):
        raise GhOpsError("source PR cannot be the target or share its branch")
    return {"repository": repo, "base": base, "branch": branch, "target_pr": number,
            "head": head, "create_branch": head is None,
            "base_sha": _fleet_ref(client, repo, base), "sources": sources}


def _fleet_apply_repo(spec: dict, plan: dict, client: Client) -> dict:
    repo, branch, base = plan["repository"], plan["branch"], plan["base"]
    out = {"repository": repo, "ok": False, "status": "in_progress", "steps": [],
           "target_pr": plan["target_pr"], "closed": []}
    stage = "preflight"
    try:
        # Detect PR/ref changes after the batch-wide planning pass.
        head = _fleet_ref(client, repo, branch, optional=True)
        if head != plan["head"]:
            raise GhOpsError("branch changed since planning")
        if plan["target_pr"]:
            target = _fleet_pr(client, repo, plan["target_pr"], base, target=True)
            if target["head"]["sha"] != head:
                raise GhOpsError("target changed since planning")
        for source in plan["sources"]:
            current = _fleet_pr(client, repo, source["number"], base)
            if current["head"]["sha"] != source["head"]["sha"]:
                raise GhOpsError("source changed since planning")
        if head is None:
            stage = "create_branch"
            client.request("POST", f"/repos/{repo}/git/refs",
                           {"ref": "refs/heads/" + branch, "sha": plan["base_sha"]}, expect=(201,))
            head = _fleet_ref(client, repo, branch)
            if head != plan["base_sha"]:
                raise GhOpsError("created branch identity mismatch")
            out["steps"].append({"stage": stage, "status": "verified"})
        for source in plan["sources"]:
            stage = "merge_source"
            sha = source["head"]["sha"]
            if not _fleet_contains(client, repo, sha, head):
                if _fleet_ref(client, repo, branch) != head:
                    raise GhOpsError("target branch moved before source merge")
                response = client.request("POST", f"/repos/{repo}/merges",
                    {"base": branch, "head": sha, "commit_message": f"Consolidate PR #{source['number']}"},
                    expect=(201, 204))
                expected = head if response.status == 204 else (response.data or {}).get("sha")
                head = _fleet_ref(client, repo, branch)
                if head != expected or not _fleet_contains(client, repo, sha, head):
                    raise GhOpsError("source merge not verified")
            out["steps"].append({"stage": stage, "number": source["number"], "sha": sha, "status": "verified"})
        if spec["files"] or spec["deletes"]:
            stage = "commit_files"
            receipt = commit_files(repo, branch, spec["files"], spec.get("message", "Apply coordinated changes"),
                                   deletes=tuple(spec["deletes"]), expect_head=head, write=True, client=client)
            out["steps"].append({"stage": stage, **receipt})
            if not receipt["ok"]:
                raise GhOpsError("file commit did not verify")
            head = receipt.get("commit_sha", head)
        stage = "ensure_pr"
        # Re-query immediately before POST, so re-running a timed-out create
        # normally discovers the PR instead of creating another one.
        attached = pr_for_branch(repo, branch, state="open", client=client)["pulls"]
        if len(attached) > 1:
            raise GhOpsError("more than one PR attached to target branch")
        number = attached[0]["number"] if attached else None
        if plan["target_pr"] and number != plan["target_pr"]:
            raise GhOpsError("target PR disappeared or was replaced")
        if number is None:
            created = client.request("POST", f"/repos/{repo}/pulls",
                {"head": branch, "base": base, "title": spec["title"], "body": ""}, expect=(201,)).data
            number = created.get("number")
            if type(number) is not int or number < 1:
                raise GhOpsError("PR creation returned no valid identity; inspect before retrying")
        out["target_pr"] = number
        target = _fleet_pr(client, repo, number, base, target=True)
        if target["head"]["sha"] != head:
            raise GhOpsError("target PR head differs from applied commit")
        out["steps"].append({"stage": stage, "number": number, "status": "verified"})
        blocks = list(spec["append_blocks"])
        if plan["sources"]:
            blocks.append("## Consolidated scope (ghops)\n" + "\n".join(
                f"- Includes #{p['number']} at `{p['head']['sha']}`." for p in plan["sources"]))
        if blocks or spec.get("title") is not None:
            stage = "edit_target"
            receipt = pr_edit(repo, number, title=spec.get("title"),
                              append_body="\n\n".join(blocks) if blocks else None, write=True, client=client)
            out["steps"].append({"stage": stage, **receipt})
            if not receipt["ok"]:
                raise GhOpsError("target metadata update did not verify")
        stage = "verify_sources"
        # Verify ALL sources before closing the first one. CI remains separate;
        # this proves captured commit ancestry, not test success or main merge.
        for source in plan["sources"]:
            current = _fleet_pr(client, repo, source["number"], base)
            if current["head"]["sha"] != source["head"]["sha"] or not _fleet_contains(client, repo, current["head"]["sha"], head):
                raise GhOpsError("source changed or is not contained; no further PRs will be closed")
        for source in plan["sources"]:
            n = source["number"]
            stage = "close_source"
            target = _fleet_pr(client, repo, number, base, target=True)
            current = _fleet_pr(client, repo, n, base)
            if target["head"]["sha"] != head or current["head"]["sha"] != source["head"]["sha"]:
                raise GhOpsError("PR head moved before closure")
            if current["state"] == "closed":
                out["closed"].append(n)
                continue
            marker = f"<!-- gh-ops:consolidate:{number}:{n}:{source['head']['sha']} -->"
            body = f"{marker}\nIncluded in #{number} at `{source['head']['sha']}`. Closing this PR in favour of #{number}."
            comments = client.paginate(f"/repos/{repo}/issues/{n}/comments")
            if not any(c.get("body") == body for c in comments):
                stage = "comment_source"
                receipt = issue_comment_create(repo, n, body=body, write=True, client=client)
                out["steps"].append({"stage": stage, "number": n, **receipt})
                if not receipt["ok"]:
                    raise GhOpsError("source comment did not verify; source left open")
            # The comment request can take time: inspect heads again before PATCH.
            stage = "close_source"
            latest = _fleet_pr(client, repo, n, base)
            target = _fleet_pr(client, repo, number, base, target=True)
            if latest["head"]["sha"] != source["head"]["sha"] or target["head"]["sha"] != head:
                raise GhOpsError("PR head moved after comment; source left open")
            receipt = pr_edit(repo, n, state="closed", write=True, client=client)
            out["steps"].append({"stage": stage, "number": n, **receipt})
            if not receipt["ok"]:
                raise GhOpsError("source closure did not verify")
            out["closed"].append(n)
        return {**out, "ok": True, "status": "verified", "head_sha": head}
    except (GhOpsError, OSError, ValueError) as error:
        return {**out, "status": "needs_inspection", "failed_stage": stage,
                "reason": scrub(str(error)), "remaining_sources": [p["number"] for p in plan["sources"] if p["number"] not in out["closed"]]}


def fleet_apply(manifest: dict, *, root: str = ".", write: bool = False, jobs: int = 1,
                client: Client | None = None) -> dict:
    """One coordinated run: group files per repo, reuse PRs, merge explicit sources.

    Planning is batch-wide and read-only. Independent repositories may run in
    parallel; a repository's dependent writes stay sequential. Partial results
    are returned without rollback or blind write retries. No PR is merged to main.
    """
    if type(jobs) is not int or not 1 <= jobs <= 8:
        raise GhOpsError("jobs must be in 1..8")
    specs = _fleet_specs(manifest, root)
    client = _client(client)
    plans = []
    for spec in specs:
        try:
            plan = _fleet_plan(spec, client)
            plans.append((spec, {"ok": True, "status": "planned", **plan}))
        except GhOpsError as error:
            plans.append((spec, {"repository": spec["repository"], "ok": False, "status": "blocked", "reason": scrub(str(error))}))
    if write:
        def apply(pair):
            spec, plan = pair
            return _fleet_apply_repo(spec, plan, client) if plan["ok"] else plan
        if jobs == 1:
            rows = [apply(pair) for pair in plans]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                rows = list(pool.map(apply, plans))
    else:
        rows = [{"repository": spec["repository"], "files": sorted(spec["files"]), "deletes": spec["deletes"],
                 "source_prs": spec["sources"], **plan} for spec, plan in plans]
        # Avoid returning entire PR bodies, credentials or local input paths.
        for row in rows:
            if "sources" in row:
                row["sources"] = [{"number": p["number"], "sha": p["head"]["sha"]} for p in row["sources"]]
    return {"schema": "gh-ops-fleet-result/1", "ok": all(row["ok"] for row in rows), "dry_run": not write,
            "repositories": rows, "total": len(rows), "succeeded": sum(row["ok"] for row in rows)}


_GIT_COMMIT_NETWORK_HINTS = (
    "could not resolve host", "connection timed out", "connection refused", "network is unreachable",
    "temporary failure in name resolution", "could not read from remote repository",
    "the remote end hung up unexpectedly", "early eof", "rpc failed", "failed to connect",
    "operation timed out", "connection reset", "ssl_read", "no route to host", "socket is not connected",
)
_GIT_COMMIT_PUSH_DELAYS: tuple[float, ...] = (2.0, 4.0, 8.0, 16.0)


def _git_commit_normalize(path: str) -> str:
    if os.path.isabs(path):
        path = os.path.relpath(path)
    return Path(os.path.normpath(path)).as_posix()


def git_commit_staged_files(*, cwd: str = ".", run: Callable[..., Any] = subprocess.run) -> list[str]:
    done = run(["git", "diff", "--cached", "--name-only"], cwd=cwd, capture_output=True, text=True)
    return [line for line in done.stdout.splitlines() if line]


def git_commit_read_message(path: Path) -> str:
    return path.read_text(encoding="utf-8").rstrip("\n")


def git_commit_build_message(base: str, trailers: list[str]) -> str:
    body = base.rstrip("\n")
    seen = {line.strip() for line in body.splitlines()}
    to_add = []
    for trailer in trailers:
        key = trailer.strip()
        if key in seen:
            continue
        to_add.append(trailer)
        seen.add(key)
    if not to_add:
        return body + "\n"
    return body + "\n\n" + "\n".join(to_add) + "\n"


# fetch-guard: a network git command must never wait for a person (credential or SSH
# prompt) and must end within a deadline, so a missing token fails fast instead of hanging.
_GIT_NETWORK_COMMANDS = frozenset({"fetch", "push", "pull", "clone", "ls-remote"})
_GIT_NETWORK_TIMEOUT = 300.0
_GIT_PUSH_ATTEMPT_TIMEOUT = 60.0


def _git_network_env(extra: dict | None = None) -> dict:
    # Apply guards last: callers may add credentials, but cannot re-enable prompts.
    # Empty GIT_ASKPASS also suppresses core.askPass (TERMINAL_PROMPT alone does not).
    env = {**os.environ, **(extra or {}), "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never",
           "GIT_ASKPASS": "", "SSH_ASKPASS": "", "SSH_ASKPASS_REQUIRE": "never"}
    return env


def _git_network_run(argv: list[str], *, run: Callable[..., Any], timeout: float,
                     cwd: str, env: dict) -> Any:
    """Bound network Git and its transport children; keep injectable runners intact."""
    kwargs = {"cwd": cwd, "capture_output": True, "text": True, "stdin": subprocess.DEVNULL,
              "timeout": timeout, "env": env}
    if run is not subprocess.run:
        return run(argv, **kwargs)
    if len(argv) > 1 and argv[0] == "git" and argv[1] in _GIT_NETWORK_COMMANDS and "GIT_SSH_COMMAND" not in env:
        # Git's priority is GIT_SSH_COMMAND > core.sshCommand > GIT_SSH > ssh.
        # Resolve config in the command's cwd/env; never replace a configured
        # identity, port or wrapper. This setup read consumes the communication
        # budget; standalone/local Git operations gain no new restrictions.
        started = time.monotonic()
        config = _git_network_run(["git", "config", "--get", "core.sshCommand"],
                                  run=run, timeout=timeout, cwd=cwd, env=env)
        if config.returncode not in (0, 1):
            return subprocess.CompletedProcess(argv, config.returncode, config.stdout, config.stderr)
        if config.returncode == 1 and not env.get("GIT_SSH"):
            kwargs["env"] = {**env, "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise subprocess.TimeoutExpired(argv, timeout)
        timeout = remaining
    # subprocess.run kills only Git on timeout. SSH/credential helpers can retain
    # output pipes, making communicate() (or Windows reader-thread cleanup) hang.
    # Regular temporary files let us wait for the process without draining pipes.
    kwargs.pop("capture_output")
    kwargs.pop("timeout")
    with tempfile.TemporaryFile(mode="w+") as stdout, tempfile.TemporaryFile(mode="w+") as stderr, \
         subprocess.Popen(argv, stdout=stdout, stderr=stderr,
                          start_new_session=(os.name == "posix"), **kwargs) as process:
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            if os.name == "posix":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
            else:
                # taskkill is the Windows process-tree equivalent. Its own wait
                # is bounded too, and it has no output pipes to drain.
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1)
                process.kill()
            process.wait(timeout=1)
            raise error
        stdout.seek(0)
        stderr.seek(0)
        return subprocess.CompletedProcess(argv, process.returncode, stdout.read(), stderr.read())


def _git_commit_looks_like_network_error(text: str) -> bool:
    lowered = text.lower()
    # SSH authentication failures also contain the broad remote-read hint below.
    if any(hint in lowered for hint in ("permission denied", "authentication failed", "terminal prompts disabled",
                                       "host key verification failed", "[rejected]", "non-fast-forward")):
        return False
    return any(hint in lowered for hint in _GIT_COMMIT_NETWORK_HINTS)


def git_commit_push_with_retry(*, cwd: str = ".", delays: tuple[float, ...] = _GIT_COMMIT_PUSH_DELAYS,
                               run: Callable[..., Any] = subprocess.run,
                               sleep: Callable[[float], None] = time.sleep,
                               push_args: tuple[str, ...] = ("origin", "HEAD"),
                               timeout: float = _GIT_PUSH_ATTEMPT_TIMEOUT,
                               total_timeout: float = _GIT_NETWORK_TIMEOUT,
                               monotonic: Callable[[], float] = time.monotonic) -> tuple[bool, str]:
    """``git push <push_args>``, retrying only on network-looking errors (default: ``origin HEAD``).

    ``timeout`` bounds one attempt (60s); ``total_timeout`` bounds all attempts
    and backoff together (300s). Process cleanup may add at most 1s on POSIX,
    2s on Windows, plus OS scheduling/process creation overhead. Neither
    limit applies to local add/commit/merge or subtree splitting.
    """
    for name, value in (("timeout", timeout), ("total_timeout", total_timeout)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < float("inf"):
            raise ValueError(f"{name} must be positive and finite")
    remaining = list(delays)
    if any(isinstance(d, bool) or not isinstance(d, (int, float)) or not 0 <= d < float("inf") for d in remaining):
        raise ValueError("delays must be non-negative and finite")
    deadline = monotonic() + total_timeout
    output = ""

    def exhausted() -> tuple[bool, str]:
        return False, output + f"\ngit push: total timeout after {total_timeout:g}s (attempts and retry waits)"

    while True:
        budget = deadline - monotonic()
        if budget <= 0:
            return exhausted()
        attempt_timeout = min(timeout, budget)
        try:
            done = _git_network_run(["git", "push", *push_args], run=run, cwd=cwd,
                                    timeout=attempt_timeout, env=_git_network_env())
            output = done.stdout + done.stderr
        except subprocess.TimeoutExpired:
            done, output = None, f"git push: operation timed out after {attempt_timeout:g}s"
        if done is not None and done.returncode == 0:
            return True, output
        if deadline - monotonic() <= 0:
            return exhausted()
        if not remaining or not _git_commit_looks_like_network_error(output):
            return False, output
        budget = deadline - monotonic()
        if budget <= 0:
            return exhausted()
        delay = remaining.pop(0)
        sleep(min(delay, budget))


def git_commit(message_file: str, files: list[str], *, trailers: list[str] | None = None,
               allow_staged: bool = False, push: bool = False, write: bool = False, cwd: str = ".",
               run: Callable[..., Any] = subprocess.run,
               sleep: Callable[[float], None] = time.sleep) -> dict:
    """Stage an explicit file list and commit (local git; migrated from browser-test-kit git_commit.py)."""
    trailers = list(trailers or [])
    message_path = Path(message_file)
    if not message_path.is_file():
        raise GhOpsError(f"message file not found: {message_file}")
    base_message = git_commit_read_message(message_path)
    if not base_message.strip():
        raise GhOpsError(f"message file is empty: {message_file}")

    wanted = {_git_commit_normalize(path) for path in files}
    if not allow_staged:
        unexpected = sorted(path for path in git_commit_staged_files(cwd=cwd, run=run)
                            if _git_commit_normalize(path) not in wanted)
        if unexpected:
            raise GhOpsError("files other than FILE... are already staged (use --allow-staged): "
                             + ", ".join(unexpected))

    if not write:
        return {"ok": True, "dry_run": True, "files": list(files), "push": push, "message_file": message_file}

    added = run(["git", "add", "--", *files], cwd=cwd, capture_output=True, text=True)
    if added.returncode != 0:
        return {"ok": False, "reason": (added.stdout + added.stderr).strip() or "git add failed"}

    transcript = run(["git", "status", "--short"], cwd=cwd, capture_output=True, text=True).stdout
    transcript += run(["git", "diff", "--cached", "--stat"], cwd=cwd, capture_output=True, text=True).stdout

    message = git_commit_build_message(base_message, trailers)
    commit = run(["git", "commit", "--file", "-"], cwd=cwd, capture_output=True, text=True, input=message)
    if commit.returncode != 0:
        return {"ok": False, "reason": (commit.stdout + commit.stderr).strip() or "git commit failed"}

    sha = run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True).stdout.strip()
    transcript += sha + "\n"
    pushed = False
    if push:
        ok, output = git_commit_push_with_retry(cwd=cwd, run=run, sleep=sleep)
        transcript += output
        if not ok:
            return {"ok": False, "sha": sha, "transcript": transcript, "reason": "git push failed"}
        pushed = True
    return {"ok": True, "sha": sha, "pushed": pushed, "transcript": transcript}


def git_push(*, cwd: str = ".", remote: str = "origin", branch: str | None = None,
             write: bool = False, timeout: float = 60) -> dict:
    """Push the captured HEAD to one named remote branch, then verify its tip.

    No new commit, force, retry, tag push or submodule push. A failed push may
    have reached the server, so callers must inspect uncertainty before retrying.
    Credentials/remote URLs and raw transport output never enter the receipt.
    """
    if not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", remote):
        raise GhOpsError("remote must be a configured remote name")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout < float("inf"):
        raise GhOpsError("timeout must be positive and finite")
    deadline = time.monotonic() + timeout

    def git(args, *, network=False, ok=(0,)):
        left = deadline - time.monotonic()
        if left <= 0:
            raise gh_identity.GitInspectionError("git push operation timed out")
        raw, truncated, code = gh_identity._git_run(cwd, args, timeout=left, max_bytes=65536,
                                                   inherit_auth=network, ok=ok)
        if truncated:
            raise gh_identity.GitInspectionError("git output limit exceeded")
        return raw.decode("utf-8", "strict").strip(), code

    current, _ = git(["branch", "--show-current"])
    target = branch if branch is not None else current
    if not target or target.startswith("-"):
        raise GhOpsError("detached HEAD requires an explicit --branch")
    if git(["check-ref-format", "refs/heads/" + target], ok=(0, 1, 128))[1] != 0:
        raise GhOpsError("invalid target branch")
    sha, _ = git(["rev-parse", "--verify", "HEAD^{commit}"])
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise GhOpsError("invalid HEAD identity")
    # A pushurl can differ from the fetch URL. Verify against the sole push URL,
    # never against the remote name's potentially different fetch destination.
    urls, _ = git(["remote", "get-url", "--push", "--all", remote])
    if len(urls.splitlines()) != 1 or not urls or urls.startswith("-"):
        raise GhOpsError("remote must have exactly one push URL")
    ref = "refs/heads/" + target
    out = {"ok": True, "dry_run": not write, "pushed": False, "remote": remote,
           "branch": target, "head_sha": sha, "mutation_status": "not_attempted",
           "verification_status": "not_attempted", "status": "planned"}
    if not write:
        return out
    try:
        _, code = git(["push", "--porcelain", "--no-force", "--no-follow-tags", "--recurse-submodules=no",
                       "--", remote, sha + ":" + ref], network=True, ok=tuple(range(256)))
    except (gh_identity.GitInspectionError, UnicodeError):
        code = -1
    if code != 0:
        return {**out, "ok": False, "pushed": None, "status": "mutation_uncertain",
                "mutation_status": "uncertain", "reason": "push failed or timed out; inspect remote before retrying"}
    out.update(pushed=True, mutation_status="succeeded")
    try:
        tip, _ = git(["ls-remote", "--exit-code", "--refs", "--", urls, ref], network=True)
    except (gh_identity.GitInspectionError, UnicodeError):
        return {**out, "ok": False, "verified": False, "status": "verification_failed",
                "verification_status": "failed", "reason": "push succeeded but readback failed; inspect before retrying"}
    verified = tip.splitlines() == [sha + "\t" + ref]
    return {**out, "ok": verified, "verified": verified,
            "status": "verified" if verified else "verification_mismatch",
            "verification_status": "verified" if verified else "mismatch",
            "reason": "" if verified else "remote tip differs from pushed HEAD"}


def sync_main(*, base: str = "main", remote: str = "origin", write: bool = False, push: bool = False,
              cwd: str = ".", run: Callable[..., Any] = subprocess.run) -> dict:
    """Merge ``remote/base`` into the checked-out PR branch (git, no REST).

    Refuses when the tree is dirty or local HEAD differs from the remote
    branch; aborts the merge on conflict. ``push`` pushes only after a clean
    merge and only with ``write``.
    """
    def git(*args: str, check: bool = True) -> Any:
        extra = ({"timeout": _GIT_NETWORK_TIMEOUT, "env": _git_network_env()}
                 if args[0] in _GIT_NETWORK_COMMANDS else {})
        try:
            if extra:
                completed = _git_network_run(["git", *args], run=run, cwd=cwd, **extra)
            else:
                completed = run(["git", *args], cwd=cwd, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            raise GhOpsError(f"git {args[0]} timed out after {_GIT_NETWORK_TIMEOUT:g}s") from None
        if check and completed.returncode != 0:
            raise GhOpsError(f"git {' '.join(args)} failed: {completed.stderr.strip()}")
        return completed

    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch in {"HEAD", base}:
        raise GhOpsError(f"check out the PR branch first (current: {branch})")
    if git("status", "--porcelain").stdout.strip():
        return {"ok": False, "branch": branch, "reason": "working tree has uncommitted changes"}
    git("fetch", remote, branch, base)
    local = git("rev-parse", "HEAD").stdout.strip()
    remote_head = git("rev-parse", f"{remote}/{branch}").stdout.strip()
    if local != remote_head:
        return {"ok": False, "branch": branch, "reason": f"local HEAD {local[:12]} differs from {remote}/{branch} {remote_head[:12]}"}
    behind = int(git("rev-list", "--count", f"HEAD..{remote}/{base}").stdout.strip() or 0)
    if behind == 0:
        return {"ok": True, "branch": branch, "behind": 0, "merged": False, "reason": "already up to date"}
    if not write:
        return {"ok": True, "branch": branch, "behind": behind, "merged": False, "dry_run": True}
    merge = git("merge", "--no-edit", f"{remote}/{base}", check=False)
    if merge.returncode != 0:
        conflicts = git("diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
        git("merge", "--abort", check=False)
        return {"ok": False, "branch": branch, "behind": behind, "merged": False, "conflicts": conflicts,
                "reason": "merge conflict; merge aborted"}
    new_head = git("rev-parse", "HEAD").stdout.strip()
    pushed = False
    if push:
        git("push", remote, f"HEAD:{branch}")
        pushed = True
    return {"ok": True, "branch": branch, "behind": behind, "merged": True, "head": new_head, "pushed": pushed}


# --- subtree push: verified split SHA, new branch only --------------------------------------
#
# Read-only split and tree checks come from the vendored gh_identity pin. Public
# ``git_subtree_split`` owns the stale-split fallback. The pre-push tree gate and the
# ancestor/path primitives are private at that pin (``_subtree_push_split_tree_gate``,
# ``_git_is_ancestor``, ``_git_tree_paths``, ``_commit_root_tree``); there is no public
# guard that only checks a caller-selected compare tip. Network push, the empty lease,
# and the post-push read stay here. Any unexpected git result still refuses the push.

_SUBTREE_OID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_SUBTREE_PROTECTED_BRANCHES = ("main", "master")
_SUBTREE_COMPARE_FALLBACKS = ("main", "master", "trunk")
_SUBTREE_TRAILER = "Subtree-Split"


class SubtreePushError(GhOpsError):
    """A subtree-push precondition or verification failed (``code`` mirrors gh_identity#77)."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(code + (f": {detail}" if detail else ""))


def _subtree_git(cwd: Any, args: list[str], *, run: Callable[..., Any], timeout: float,
                 ok: tuple[int, ...] = (0,), env: dict | None = None) -> Any:
    kwargs: dict = {"cwd": str(cwd), "capture_output": True, "text": True, "timeout": timeout}
    if args and args[0] in _GIT_NETWORK_COMMANDS:
        kwargs["env"] = _git_network_env(env)
    elif env:
        kwargs["env"] = {**os.environ, **env}
    try:
        if args and args[0] in _GIT_NETWORK_COMMANDS:
            done = _git_network_run(["git", *args], run=run, cwd=str(cwd), timeout=timeout, env=kwargs["env"])
        else:
            done = run(["git", *args], **kwargs)
    except subprocess.TimeoutExpired:
        raise SubtreePushError("git_timeout", f"git {args[0]}") from None
    if done.returncode not in ok:
        tail = (done.stderr or "").strip()[-300:]
        raise SubtreePushError("git_failed", f"git {args[0]} exited {done.returncode}" + (f": {tail}" if tail else ""))
    return done


def _subtree_remote(remote: Any) -> str:
    if remote is None:
        raise ValueError("remote required")
    if not isinstance(remote, str) or not remote or "\n" in remote or remote.startswith("-"):
        raise ValueError("invalid remote")
    if remote.startswith("/") or (os.name == "nt" and os.path.isabs(remote) and re.match(r"^[A-Za-z]:", remote)):
        return remote
    parts = urllib.parse.urlsplit(remote)
    if parts.scheme not in ("https", "file"):
        raise ValueError("remote must be https://, file:// or an absolute path")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("remote must not carry credentials")
    return remote


def _subtree_revision(revision: Any) -> str:
    if (not isinstance(revision, str) or not revision or revision.startswith("-")
            or any(c in revision for c in ("\0", "\n", "\r"))):
        raise ValueError("invalid revision")
    return revision


def _subtree_oid(cwd: Any, spec: str, *, run: Callable[..., Any], timeout: float) -> str | None:
    """Resolve a tree/commit oid (e.g. ``SHA:prefix`` or ``SHA^{tree}``); None when absent."""
    if not isinstance(spec, str) or not spec or spec.startswith("-") or any(c in spec for c in ("\0", "\n", "\r")):
        return None
    done = _subtree_git(cwd, ["rev-parse", "-q", "--verify", spec], run=run, timeout=timeout, ok=(0, 1, 128))
    if done.returncode != 0:
        return None
    oid = done.stdout.strip()
    return oid if _SUBTREE_OID_RE.fullmatch(oid) else None


def _subtree_commit_exists(cwd: Any, sha: str | None, *, run: Callable[..., Any], timeout: float) -> bool:
    if not sha or not _SUBTREE_OID_RE.fullmatch(sha):
        return False
    done = _subtree_git(cwd, ["cat-file", "-t", sha], run=run, timeout=timeout, ok=(0, 1, 128))
    return done.returncode == 0 and done.stdout.strip() == "commit"


def _subtree_available(cwd: Any, *, run: Callable[..., Any], timeout: float) -> bool:
    """Vendored availability check. ``run`` and ``timeout`` stay for existing callers."""
    del run, timeout
    return gh_identity._git_subtree_available(cwd)


class _StderrTee:
    """Record bytes read from a git stderr pipe, then close the real pipe."""

    def __init__(self, raw: Any, sink: bytearray) -> None:
        self._raw = raw
        self._sink = sink

    def read(self, size: int = -1) -> bytes:
        chunk = self._raw.read(size)
        if chunk:
            self._sink.extend(chunk)
        return chunk

    def close(self) -> None:
        self._raw.close()


def _split_failure_result(error: BaseException, stderr: str) -> dict:
    """Map a vendored split failure to a fail-closed reason, keeping one stderr line."""
    text = _one_line(stderr) if stderr else ""
    if not text:
        text = _one_line(str(error))
    detail = text[-300:]
    reason = "git_timeout" if "timed out" in str(error) else "subtree_split_failed"
    return {"prefix": None, "source": None, "sha": None, "reason": reason, "detail": detail,
            "fallback_used": False, "method": None, "warning": None}


def subtree_split_verified(prefix: str, *, source: str = "HEAD", cwd: str = ".",
                           run: Callable[..., Any] = subprocess.run, timeout: float = 600.0) -> dict:
    """Read-only split from vendored ``gh_identity.git_subtree_split``.

    That public function owns the stale-split check, the filter-branch fallback,
    and subtree-cache cleanup. The split and the fallback share one timeout
    budget. ``run`` is unused here: callers still pass the push runner, and only
    ls-remote, the compare-tip fetch, and the push use it. A git failure stays
    fail-closed. Timeouts keep reason ``git_timeout``. Other failures are
    ``subtree_split_failed`` and include one trimmed line of git stderr.
    """
    del run
    stderr_box: dict[str, bytearray] = {"buf": bytearray()}
    original_spawn = gh_identity._git_spawn

    def spawn(command: list[str], **kwargs: Any) -> Any:
        proc = original_spawn(command, **kwargs)
        box = bytearray()
        stderr_box["buf"] = box
        proc.stderr = _StderrTee(proc.stderr, box)
        return proc

    gh_identity._git_spawn = spawn
    try:
        try:
            return gh_identity.git_subtree_split(cwd, prefix, source, timeout=timeout)
        except gh_identity.GitInspectionError as error:
            stderr = stderr_box["buf"].decode("utf-8", "replace")
            return _split_failure_result(error, stderr)
    finally:
        gh_identity._git_spawn = original_spawn


def _subtree_ls_remote(cwd: Any, remote: str, refs: list[str], *, run: Callable[..., Any],
                       timeout: float) -> tuple[str | None, dict]:
    """One ``ls-remote --symref``: (remote default branch, {exact ref: tip}). Fails closed."""
    done = _subtree_git(cwd, ["ls-remote", "--symref", "--", remote, "HEAD", *refs], run=run, timeout=timeout,
                        ok=tuple(range(256)))
    if done.returncode != 0:
        raise SubtreePushError("git_remote_unavailable", (done.stderr or "").strip()[-300:])
    default = None
    tips: dict = {}
    for line in done.stdout.splitlines():
        m = re.fullmatch(r"ref: refs/heads/(\S+)\s+HEAD", line)
        if m:
            default = m.group(1)
            continue
        m = re.fullmatch(r"([0-9a-f]{40}|[0-9a-f]{64})\s+(\S+)", line)
        if m:
            tips[m.group(2)] = m.group(1)
    return default, tips


def _subtree_fetch_compare_tip(cwd: Any, remote: str, ref: str, tip: str, *, run: Callable[..., Any],
                               timeout: float) -> bool:
    """Bring the child's compare tip into the object store before splitting.

    After a ``git subtree add/pull --squash`` join, ``git subtree split`` needs the commit
    named by ``git-subtree-split:`` or it fails with "could not rev-parse split hash".
    Object-only: an explicit refspec without destination, ``--no-write-fetch-head`` and
    ``--no-tags``, so no local ref or FETCH_HEAD changes. Returns whether a fetch ran.
    """
    if _subtree_commit_exists(cwd, tip, run=run, timeout=timeout):
        return False
    _subtree_git(cwd, ["fetch", "-q", "--no-write-fetch-head", "--no-tags", "--", remote, ref], run=run,
                 timeout=timeout)
    if not _subtree_commit_exists(cwd, tip, run=run, timeout=timeout):
        raise SubtreePushError("compare_tip_unavailable", f"{ref} {tip[:12]} not fetched")
    return True


def _subtree_push_guards(cwd: str, split_sha: str, compare: dict | None, *, child_only_paths: tuple[str, ...] = (),
                         run: Callable[..., Any], timeout: float) -> dict:
    """Refuse a push that is not a descendant of the selected compare tip.

    Vendored ``gh_identity._subtree_push_guards`` is not used as-is: with no compare
    ref it returns instead of failing, its ls-remote parser accepts only 40-hex tips,
    and it rejects every child-only path. This keeps the hard failure, names the ref,
    and honors ``child_only_paths`` (fnmatch, default empty, so the default matches
    the vendored rejection). Ancestor and tree reads are the vendored primitives.
    ``run`` and ``timeout`` stay on the signature for the surrounding push runner.
    """
    del run, timeout
    if not compare:
        raise SubtreePushError("compare_ref_unavailable", "remote comparison ref is required for ancestor validation")
    ref, tip = compare["ref"], compare["sha"]
    if not gh_identity._git_is_ancestor(cwd, tip, split_sha):
        raise ValueError(f"remote ref {ref} is not an ancestor of the split commit")
    split_tree = gh_identity._commit_root_tree(cwd, split_sha)
    child_tree = gh_identity._commit_root_tree(cwd, tip)
    if not split_tree or not child_tree:
        raise ValueError(f"could not resolve trees for push guard (remote ref {ref})")
    only_child = sorted(gh_identity._git_tree_paths(cwd, child_tree) - gh_identity._git_tree_paths(cwd, split_tree))
    allowed = [path for path in only_child if any(fnmatch.fnmatchcase(path, pattern) for pattern in child_only_paths)]
    refused = [path for path in only_child if path not in allowed]
    if refused:
        raise ValueError("child-only paths not present in split: " + ", ".join(refused)
                         + f" (remote ref {ref})")
    return {"compare_ref": ref, "compare_sha": tip, "child_only_paths": allowed}


_SPLIT_GATE_KEYS = ("prefix_tree", "split_tree", "trees_match")


def _subtree_push_split_tree_gate(cwd: Any, source: str, prefix: str, split_sha: str | None, *,
                                  run: Callable[..., Any], timeout: float) -> dict:
    """Re-validate via vendored ``_subtree_push_split_tree_gate`` immediately before push.

    That helper is private at the vendored pin. It raises ``gh_identity.Error``;
    callers of subtree-push still see ``SubtreePushError``. A missing callable or a
    return value that is not a dict with ``trees_match is True`` fails closed.
    ``run`` and ``timeout`` belong to the push runner and are not used for this read.
    """
    del run, timeout
    gate = getattr(gh_identity, "_subtree_push_split_tree_gate", None)
    if not callable(gate):
        raise SubtreePushError("stale_subtree_split", "vendored split tree gate is unavailable")
    try:
        check = gate(cwd, source, prefix, split_sha)
    except gh_identity.Error as error:
        raise SubtreePushError(str(error.code)) from None
    except TypeError:
        raise SubtreePushError("stale_subtree_split", "vendored split tree gate rejected the call") from None
    if not isinstance(check, dict) or any(key not in check for key in _SPLIT_GATE_KEYS):
        raise SubtreePushError("stale_subtree_split", "vendored split tree gate returned an unexpected shape")
    if check.get("trees_match") is not True:
        raise SubtreePushError("stale_subtree_split", "vendored split tree gate did not confirm the split tree")
    return check


def subtree_push_plan(prefix: str, remote: str, branch: str, *, source: str = "HEAD",
                      compare_ref: str | None = None, child_only_paths: tuple[str, ...] = (), cwd: str = ".",
                      run: Callable[..., Any] = subprocess.run, timeout: float = 600.0) -> dict:
    """Read-only plan for pushing the verified split of ``prefix`` to a NEW ``branch`` on ``remote``.

    Order: validate input; HEAD/source and prefix tree; git subtree available;
    ``ls-remote`` (remote default, target branch, compare refs); refuse main/master, the
    remote default branch and an existing branch; fetch the compare tip object-only;
    tree-validated split; ancestor + child-only path guards. Local refs never move.
    """
    prefix = gh_identity._subtree_prefix(prefix)
    remote = _subtree_remote(remote)
    branch = gh_identity._subtree_branch(branch)
    source = _subtree_revision(source)
    if compare_ref is not None:
        compare_ref = gh_identity._subtree_branch(compare_ref)
    patterns = tuple(child_only_paths or ())
    if any(not isinstance(p, str) or not p or "\0" in p for p in patterns):
        raise ValueError("invalid child-only path pattern")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not timeout > 0 or timeout == float("inf"):
        raise ValueError("timeout must be positive and finite")
    if branch in _SUBTREE_PROTECTED_BRANCHES:
        raise ValueError("refusing to push to main/master; use a new branch")
    source_sha = _subtree_oid(cwd, f"{source}^{{commit}}", run=run, timeout=timeout)
    if not source_sha:
        raise ValueError("revision not found")
    kind = _subtree_git(cwd, ["cat-file", "-t", f"{source_sha}:{prefix}"], run=run, timeout=timeout, ok=(0, 1, 128))
    if kind.returncode != 0 or kind.stdout.strip() != "tree":
        raise ValueError("prefix not found at HEAD")
    if not _subtree_available(cwd, run=run, timeout=timeout):
        raise SubtreePushError("subtree_unavailable")

    candidates = [compare_ref] if compare_ref is not None else list(_SUBTREE_COMPARE_FALLBACKS)
    refs = [f"refs/heads/{branch}"] + [f"refs/heads/{c}" for c in candidates if c != branch]
    default, tips = _subtree_ls_remote(cwd, remote, refs, run=run, timeout=timeout)
    if compare_ref is None and default and default != branch and default not in candidates:
        _, extra = _subtree_ls_remote(cwd, remote, [f"refs/heads/{default}"], run=run, timeout=timeout)
        tips.update(extra)
    if compare_ref is None and default:
        candidates = list(dict.fromkeys([default] + candidates))
    if branch == default:
        raise ValueError(f"refusing to push to the remote default branch {branch}; use a new branch")
    if tips.get(f"refs/heads/{branch}") is not None:
        raise ValueError(f"remote branch refs/heads/{branch} already exists; push creates a new branch only")

    if compare_ref is not None and not tips.get(f"refs/heads/{compare_ref}"):
        raise SubtreePushError("compare_ref_not_found", f"remote ref {compare_ref} does not exist")

    compare = None
    for candidate in candidates:
        tip = tips.get(f"refs/heads/{candidate}")
        if tip:
            compare = {"ref": candidate, "sha": tip}
            break
    if compare is None:
        raise SubtreePushError("compare_ref_unavailable",
                               "could not resolve remote comparison ref; specify an existing --compare-ref")
    fetched = _subtree_fetch_compare_tip(cwd, remote, f"refs/heads/{compare['ref']}", compare["sha"],
                                         run=run, timeout=timeout)

    split = subtree_split_verified(prefix, source=source_sha, cwd=cwd, run=run, timeout=timeout)
    if split["reason"]:
        raise SubtreePushError(split["reason"], split.get("detail", ""))
    guard = _subtree_push_guards(cwd, split["sha"], compare, child_only_paths=patterns, run=run, timeout=timeout)
    refspec = f"{split['sha']}:refs/heads/{branch}"
    return {"ok": True, "state": "planned", "write": False, "prefix": prefix, "remote": remote, "branch": branch,
            "source": source_sha, "remote_default_branch": default, "split_sha": split["sha"],
            "split_method": split["method"], "split_warning": split["warning"],
            "compare_tip_fetched": fetched, "push_guard": guard,
            "command": ["git", "push", f"--force-with-lease=refs/heads/{branch}:", "--", remote, refspec],
            "provenance": {"trailer": f"{_SUBTREE_TRAILER}: {source_sha} {split['sha']} {prefix}",
                           "monorepo_sha": source_sha, "split_sha": split["sha"]}}


def subtree_push(prefix: str, remote: str, branch: str, *, source: str = "HEAD", compare_ref: str | None = None,
                 child_only_paths: tuple[str, ...] = (), write: bool = False, cwd: str = ".",
                 run: Callable[..., Any] = subprocess.run, sleep: Callable[[float], None] = time.sleep,
                 delays: tuple[float, ...] = _GIT_COMMIT_PUSH_DELAYS, timeout: float = 600.0) -> dict:
    """Plan (default) or push the verified split SHA as ``<sha>:refs/heads/<branch>``.

    No ``--force``, no ``+`` refspec, never ``git subtree push``; the only lease is
    ``--force-with-lease=refs/heads/<branch>:`` (the branch must still not exist). With ``write`` the split
    tree is re-checked once right before the push, the push reuses the git-commit retry
    loop (network errors only), and the remote branch must then equal the split SHA.
    """
    if type(write) is not bool:
        raise ValueError("write must be a boolean")
    plan = subtree_push_plan(prefix, remote, branch, source=source, compare_ref=compare_ref,
                             child_only_paths=child_only_paths, cwd=cwd, run=run, timeout=timeout)
    if not write:
        return {**plan, "dry_run": True}
    split_sha, remote, branch = plan["split_sha"], plan["remote"], plan["branch"]
    gate = _subtree_push_split_tree_gate(cwd, plan["source"], plan["prefix"], split_sha, run=run, timeout=timeout)
    plan = {**plan, "write": True, "prefix_tree": gate["prefix_tree"], "split_tree": gate["split_tree"]}
    # Empty lease value: the push is accepted only while refs/heads/<branch> does not exist on
    # the remote, so a branch created after the ls-remote check (even at an ancestor of the
    # split, which a plain push would fast-forward) makes the push fail instead.
    target = f"refs/heads/{branch}"
    ok, output = git_commit_push_with_retry(cwd=cwd, run=run, sleep=sleep, delays=delays,
                                            push_args=(f"--force-with-lease={target}:", "--", remote,
                                                       f"{split_sha}:{target}"))
    if not ok:
        raise SubtreePushError("subtree_push_failed", f"{target}: " + output.strip()[-300:])
    _, tips = _subtree_ls_remote(cwd, remote, [f"refs/heads/{branch}"], run=run, timeout=timeout)
    pushed = tips.get(f"refs/heads/{branch}")
    if pushed != split_sha:
        raise SubtreePushError("post_write_verification_failed",
                               f"remote refs/heads/{branch} is {pushed or 'missing'}, expected {split_sha}")
    return {**plan, "state": "pushed", "verified": {"remote_branch_sha": pushed, "ok": True}}


# --- URL building (pure string building; no network) -----------------------------

_SEARCH_ENDPOINTS = {
    "code": "code", "issues": "issues", "pullrequests": "issues",
    "repositories": "repositories", "commits": "commits",
}


# ---------------------------------------------------------------- audit records (site/records.jsonl)

RECORD_FIELDS = ("state", "notes", "next", "blocker")
RECORD_STATES = ("", "doing", "waiting", "done")
_RECORD_ID = re.compile(r"[A-Za-z0-9_.-]+#i?[0-9]+\Z")


def records_from_jsonl(text: str) -> list[dict]:
    """Parse ``site/records.jsonl`` (one object per line, ``id`` required); blank lines are skipped."""
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise GhOpsError(f"records line {number}: {exc}") from None
        if not isinstance(row, dict) or not _RECORD_ID.fullmatch(str(row.get("id", ""))):
            raise GhOpsError(f"records line {number}: an object with a Repo#number id is required")
        rows.append(row)
    return rows


def records_to_jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)


def drafts_from_export(data: Any) -> dict:
    """``{"Repo#1:state": "done", ...}`` from the dashboard's JSON export (``records.js``) or a bare mapping."""
    drafts = data.get("drafts") if isinstance(data, dict) and isinstance(data.get("drafts"), dict) else data
    if not isinstance(drafts, dict):
        raise GhOpsError("export must be a JSON object with drafts")
    out: dict = {}
    for key, value in drafts.items():
        record_id, _, field = str(key).rpartition(":")
        if not _RECORD_ID.fullmatch(record_id) or field not in RECORD_FIELDS:
            raise GhOpsError(f"unknown draft key {key!r} (expected Repo#number:{'|'.join(RECORD_FIELDS)})")
        if not isinstance(value, str):
            raise GhOpsError(f"draft {key!r} must be a string")
        if field == "state" and value not in RECORD_STATES:
            raise GhOpsError(f"draft {key!r}: state must be one of {', '.join(repr(x) for x in RECORD_STATES)}")
        out.setdefault(record_id, {})[field] = value
    return out


def merge_records(text: str, drafts: dict) -> dict:
    """Upsert draft fields into the JSON Lines text, keeping existing order and unrelated fields.

    An empty draft value removes that field (a record with no fields left is dropped).
    Returns ``{"text", "added", "updated", "removed", "unchanged"}``; ``text`` is the merged file.
    """
    rows = records_from_jsonl(text)
    by_id = {row["id"]: row for row in rows}
    added, updated, removed, unchanged = [], [], [], []
    for record_id in sorted(drafts):
        before = dict(by_id.get(record_id) or {})
        row = by_id.setdefault(record_id, {"id": record_id})
        for field, value in drafts[record_id].items():
            if value == "":
                row.pop(field, None)
            else:
                row[field] = value
        if len(row) == 1:
            if before:
                removed.append(record_id)
            by_id.pop(record_id)
        elif not before:
            added.append(record_id)
        elif row != before:
            updated.append(record_id)
        else:
            unchanged.append(record_id)
    merged = [by_id[row["id"]] for row in rows if row["id"] in by_id]
    merged += [by_id[record_id] for record_id in added]
    return {"text": records_to_jsonl(merged), "added": added, "updated": updated, "removed": removed, "unchanged": unchanged}


def records_import(export_path: str, *, records_path: str = "site/records.jsonl", repo: str | None = None,
                   branch: str | None = None, open_pr: bool = False, write: bool = False,
                   client: Client | None = None) -> dict:
    """Merge a dashboard export into the records file, locally or as one commit on a branch (plus a PR).

    Without ``repo`` the local file is merged (written only with ``write``). With ``repo`` and
    ``branch`` the current file is read from the branch when it exists, otherwise from the default
    branch, and the merged file is committed through ``commit_files``; a missing branch is created
    from the default branch tip, and ``open_pr`` opens a PR for the branch unless one is attached.
    """
    export = json.loads(Path(export_path).read_text(encoding="utf-8"))
    drafts = drafts_from_export(export)
    out: dict = {"ok": False, "dry_run": not write, "records_path": records_path, "drafts": sum(len(v) for v in drafts.values())}
    if not drafts:
        return {**out, "reason": "the export holds no drafts"}
    if repo is None:
        local = Path(records_path)
        current = local.read_text(encoding="utf-8") if local.is_file() else ""
        merged = merge_records(current, drafts)
        changed = bool(merged["added"] or merged["updated"] or merged["removed"])
        if write and changed:
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_text(merged["text"], encoding="utf-8")
        return {**out, "ok": True, **{k: merged[k] for k in ("added", "updated", "removed", "unchanged")},
                "written": bool(write and changed)}
    if not branch:
        raise GhOpsError("--branch is required with --repo")
    client, repo = _client(client), _repo(repo)
    branch = _validate_branch_name(branch, field="branch")
    default_branch = client.get(f"/repos/{repo}")["default_branch"]
    tip = _git_ref_tip_sha_optional(client, repo, branch)
    source_ref = branch if tip else default_branch
    current = ""
    try:
        blob = client.get(f"/repos/{repo}/contents/{urllib.parse.quote(records_path)}", params={"ref": source_ref})
        current = base64.b64decode(blob.get("content") or "").decode("utf-8")
    except GhOpsError as exc:
        if "404" not in str(exc):
            raise
    merged = merge_records(current, drafts)
    out.update({"repository": repo, "branch": branch, "source_ref": source_ref,
                **{k: merged[k] for k in ("added", "updated", "removed", "unchanged")}})
    if not (merged["added"] or merged["updated"] or merged["removed"]):
        return {**out, "ok": True, "reason": "records already up to date"}
    if not write:
        return {**out, "ok": True, "plan": {"create_branch": tip is None, "open_pr": open_pr}}
    if tip is None:
        base_tip = _git_ref_tip_sha(client, repo, default_branch)
        client.request("POST", f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": base_tip}, expect=(201,))
        out["created_branch"] = True
    summary = ", ".join(f"{k} {len(merged[k])}" for k in ("added", "updated", "removed") if merged[k])
    commit = commit_files(repo, branch, {records_path: merged["text"].encode("utf-8")},
                          f"audit: import dashboard records ({summary})", write=True, client=client)
    out["commit"] = commit
    if not commit["ok"]:
        return {**out, "reason": commit.get("reason") or "commit failed"}
    if open_pr:
        attached = pr_for_branch(repo, branch, state="open", client=client)["pulls"]
        if attached:
            out["pr"] = attached[0]["number"]
        else:
            created = client.request("POST", f"/repos/{repo}/pulls",
                                     {"head": branch, "base": default_branch, "title": "audit: import dashboard records",
                                      "body": f"`gh_ops.py records-import` merged a dashboard export into `{records_path}` ({summary})."},
                                     expect=(201,)).data
            out["pr"] = created.get("number")
    return {**out, "ok": True}


# --- fleet facts as Issues (vendor_fleet_plan.py report -> one Issue per remaining fact) ------------

FLEET_MARKER = "<!-- fleet-key: "
FLEET_NUMBER_RE = re.compile(r"\bFLEET-(\d+)\b")
FLEET_SEVERITY = {"failure": "❌ 失敗", "blocked": "⛔ ブロック", "unavailable": "❔ 取得不能", "updated": "🔄 更新あり",
                  "insufficient": "❔ 情報不足"}
FLEET_LABELS = {"failure": ("bug",), "blocked": ("bug",), "unavailable": ("bug",), "insufficient": ("bug",),
                "updated": ("enhancement",)}


def fleet_issue_key(issue: dict) -> str | None:
    """The fact key an Issue carries in its body marker, or None for an Issue this tool did not write."""
    body = issue.get("body") or ""
    start = body.find(FLEET_MARKER)
    if start < 0:
        return None
    end = body.find(" -->", start)
    return body[start + len(FLEET_MARKER):end].strip() if end > start else None


def _fleet_places(text: str) -> list[str]:
    """Split 'A (x, y), B (z), C' at the commas outside parentheses."""
    parts, depth, current = [], 0, []
    for char in text:
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    parts.append("".join(current).strip())
    return [part for part in parts if part]


def fleet_issue_text(item: dict, report: dict) -> tuple[str, str]:
    """Title with the number and the common identifier, body with the marker and the fact's own words."""
    detail = str(item.get("detail", ""))
    reason, _, where = detail.partition(" → ")
    count = f" ({item['rows']}×)" if item.get("rows", 0) > 1 else ""
    brief = re.split(r"[;(]", reason, maxsplit=1)[0].strip()  # the title keeps the fact, the body keeps the advice
    title = f"{item['no']} {item['what']} · {brief}{count}"
    if len(title) > 160:
        title = title[:157] + "…"
    repos = item.get("repositories") or []
    lines = [f"{FLEET_MARKER}{item['key']} -->", "",
             f"{FLEET_SEVERITY.get(item['severity'], item['severity'])} · 識別子 `{item['key']}`", "",
             f"**事実** {reason}" + (f"（{item['rows']} 件）" if item.get("rows", 0) > 1 else "")]
    places = _fleet_places(re.sub(r"^\d+× ", "", where)) if where else repos
    if places:
        lines += ["", "**どこ**", *[f"- {place}" for place in places]]
    lines += ["", f"**観測** {report.get('generated_at', '')} · 親 `{str(report.get('parent_revision') or '')[:8]}`"
              + " · 再現 `python -S vendor_fleet_plan.py report --fetch`", "",
              "同じ識別子の Issue は 1 件に保ち、事実が消えたときに閉じます（`gh_ops.py fleet-issues`）。"]
    return title, "\n".join(lines)


def fleet_issues(report_path: str, repo: str, *, severities: tuple[str, ...] = tuple(FLEET_SEVERITY),
                 close_resolved: bool = False, write: bool = False, client: Client | None = None) -> dict:
    """Keep one Issue per remaining fact of a fleet report: create, update, reopen, and close resolved ones.

    Facts are matched by their key (the body marker), never by title or number. An Issue that
    already exists keeps its FLEET number even when the report numbered the fact differently, so
    the number a person has quoted stays valid; new facts take numbers no Issue uses. Dry run by
    default: every action is planned and returned, nothing is sent without ``write``.
    """
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    if report.get("schema") != "vendor-fleet-report/1" or not isinstance(report.get("remaining"), list):
        raise GhOpsError("not a vendor-fleet-report/1 with a remaining list")
    client, repo = _client(client), _repo(repo)
    items = [dict(item) for item in report["remaining"] if item.get("severity") in severities and item.get("key")]
    existing: dict[str, dict] = {}
    for issue in _all_items(client, f"/repos/{repo}/issues", params={"state": "all"}):
        key = None if "pull_request" in issue else fleet_issue_key(issue)
        if key and (key not in existing or issue["number"] > existing[key]["number"]):
            existing[key] = issue
    used = {int(m.group(1)) for issue in existing.values() for m in [FLEET_NUMBER_RE.search(issue.get("title") or "")] if m}
    for item in items:  # an Issue's number wins; new facts avoid every number an Issue has
        match = FLEET_NUMBER_RE.search((existing.get(item["key"]) or {}).get("title") or "")
        if match:
            item["no"] = f"FLEET-{match.group(1)}"
    for item in items:
        if item["key"] not in existing:
            number = int(FLEET_NUMBER_RE.search(item.get("no") or "").group(1)) if FLEET_NUMBER_RE.search(item.get("no") or "") else 0
            if not number or number in used:
                number = max(used, default=0) + 1
            used.add(number)
            item["no"] = f"FLEET-{number}"
    available = {label["name"] for label in _all_items(client, f"/repos/{repo}/labels")}
    rows, writes = [], 0

    def send(method: str, path: str, body: dict) -> dict:
        nonlocal writes
        writes += 1
        return client.request(method, path, body, expect=(200, 201)).data

    for item in items:
        title, body = fleet_issue_text(item, report)
        labels = sorted(label for label in FLEET_LABELS.get(item["severity"], ()) if label in available)
        if "fleet" in available:
            labels.append("fleet")
        row = {"key": item["key"], "no": item["no"], "severity": item["severity"], "title": title, "labels": labels}
        issue = existing.get(item["key"])
        if issue is None:
            row["action"] = "create"
            if write:
                created = send("POST", f"/repos/{repo}/issues", {"title": title, "body": body, "labels": labels})
                row.update(number=created.get("number"), url=created.get("html_url"))
        else:
            row["number"] = issue["number"]
            same = issue.get("title") == title and (issue.get("body") or "") == body
            closed = issue.get("state") == "closed"
            row["action"] = "reopen" if closed else "unchanged" if same else "update"
            if write and row["action"] != "unchanged":
                patch = {"title": title, "body": body}
                if closed:
                    patch["state"] = "open"
                if labels and set(labels) - {label["name"] for label in issue.get("labels") or []}:
                    patch["labels"] = sorted(set(labels) | {label["name"] for label in issue.get("labels") or []})
                send("PATCH", f"/repos/{repo}/issues/{issue['number']}", patch)
        rows.append(row)
    if close_resolved:
        remaining = {item["key"] for item in items}
        for key, issue in sorted(existing.items(), key=lambda kv: kv[1]["number"]):
            if key in remaining or issue.get("state") != "open":
                continue
            row = {"key": key, "no": (FLEET_NUMBER_RE.search(issue.get("title") or "") or [None, None])[0] or "",
                   "number": issue["number"], "title": issue.get("title"), "action": "close", "labels": []}
            if write:
                send("POST", f"/repos/{repo}/issues/{issue['number']}/comments",
                     {"body": f"✅ この事実は {report.get('generated_at', '')} のレポートに残っていないため閉じます（`gh_ops.py fleet-issues --close-resolved`）。"})
                send("PATCH", f"/repos/{repo}/issues/{issue['number']}", {"state": "closed", "state_reason": "completed"})
            rows.append(row)
    verified = True
    if write:
        after = {}
        for issue in _all_items(client, f"/repos/{repo}/issues", params={"state": "all"}):
            key = None if "pull_request" in issue else fleet_issue_key(issue)
            if key:
                after[key] = issue
        for row in rows:
            issue = after.get(row["key"])
            expect_open = row["action"] != "close"
            good = issue is not None and (issue.get("state") == "open") == expect_open and \
                (row["action"] == "close" or issue.get("title") == row["title"])
            row["verified"] = good
            if good and "number" not in row:
                row["number"] = issue["number"]
            verified &= good
    actions = {name: sum(row["action"] == name for row in rows) for name in ("create", "update", "reopen", "unchanged", "close")}
    return {"ok": verified, "dry_run": not write, "repo": repo, "report_at": report.get("generated_at"),
            "total": len(rows), "actions": actions, "writes": writes, "rows": rows}


def url_pr(repo: str, number: int, *, tab: str | None = None) -> dict:
    """Web URL for a PR, or one of its ``checks``/``files``/``commits`` tabs.

    ``files`` and ``commits`` also have a matching REST API URL; ``checks``
    does not (check runs are looked up by commit SHA, not PR number).
    """
    if tab is not None and tab not in ("checks", "files", "commits"):
        raise GhOpsError("--tab must be one of checks, files, commits")
    repo, number = _repo(repo), int(number)
    web = f"https://github.com/{repo}/pull/{number}"
    api: str | None = f"{API_ROOT}/repos/{repo}/pulls/{number}"
    if tab == "checks":
        web, api = web + "/checks", None
    elif tab in ("files", "commits"):
        web, api = f"{web}/{tab}", f"{api}/{tab}"
    return {"ok": True, "web": web, "api": api}


def url_compare(repo: str, base: str, head: str) -> dict:
    """Web and REST API URL comparing ``base...head``."""
    repo = _repo(repo)
    spec = f"{_quote(base)}...{_quote(head)}"
    return {"ok": True, "web": f"https://github.com/{repo}/compare/{spec}",
            "api": f"{API_ROOT}/repos/{repo}/compare/{spec}"}


def url_blame(repo: str, ref: str, path: str, *, line: int | None = None) -> dict:
    """Web blame URL for ``path`` at ``ref``; GitHub has no REST blame endpoint."""
    web = f"https://github.com/{_repo(repo)}/blame/{_quote(ref)}/{_quote(path)}"
    if line is not None:
        web += f"#L{int(line)}"
    return {"ok": True, "web": web, "api": None}


def url_history(repo: str, ref: str, path: str) -> dict:
    """Web commit-history URL for ``path`` at ``ref``, and the equivalent REST commits query."""
    repo = _repo(repo)
    web = f"https://github.com/{repo}/commits/{_quote(ref)}/{_quote(path)}"
    api = f"{API_ROOT}/repos/{repo}/commits?" + urllib.parse.urlencode({"sha": ref, "path": path})
    return {"ok": True, "web": web, "api": api}


def url_runs(repo: str, *, workflow: str | None = None, branch: str | None = None,
             event: str | None = None, status: str | None = None) -> dict:
    """Web and REST API URL listing workflow runs, optionally filtered.

    ``branch``/``event``/``status`` map to the REST list-runs query
    parameters of the same names; the web URL folds them into GitHub's
    ``branch:``/``event:``/``is:`` search syntax instead.
    """
    repo = _repo(repo)
    web, api = f"https://github.com/{repo}/actions", f"{API_ROOT}/repos/{repo}/actions/runs"
    if workflow is not None:
        quoted = _quote(workflow)
        web += f"/workflows/{quoted}"
        api = f"{API_ROOT}/repos/{repo}/actions/workflows/{quoted}/runs"
    filters = " ".join(part for part in (
        f"branch:{branch}" if branch else "", f"event:{event}" if event else "",
        f"is:{status}" if status else "") if part)
    if filters:
        web += "?" + urllib.parse.urlencode({"query": filters})
    query = {key: value for key, value in (("branch", branch), ("event", event), ("status", status)) if value}
    if query:
        api += "?" + urllib.parse.urlencode(query)
    return {"ok": True, "web": web, "api": api}


def url_search(query: str, *, kind: str = "code") -> dict:
    """Web and REST API search URL. ``issues``/``pullrequests`` add an ``is:`` qualifier to ``query``."""
    if kind not in _SEARCH_ENDPOINTS:
        raise GhOpsError(f"--type must be one of {', '.join(_SEARCH_ENDPOINTS)}")
    endpoint = _SEARCH_ENDPOINTS[kind]
    if kind == "pullrequests":
        query = f"is:pr {query}"
    elif kind == "issues":
        query = f"is:issue {query}"
    web = "https://github.com/search?" + urllib.parse.urlencode({"q": query, "type": endpoint})
    api = f"{API_ROOT}/search/{endpoint}?" + urllib.parse.urlencode({"q": query})
    return {"ok": True, "web": web, "api": api}


# Vendored from cli_args.py. Refresh with python scripts/sync_github_file_urls.py.
def github_file_urls(repository: str, ref: str, path: str) -> dict[str, str]:
    """Encode unescaped GitHub file coordinates. Slashes delimit paths but belong to one query value."""
    from urllib.parse import quote

    file_path = quote(path, safe="/")
    revision = quote(ref, safe="/")
    return {
        "blob": f"https://github.com/{repository}/blob/{revision}/{file_path}",
        "raw": f"https://raw.githubusercontent.com/{repository}/{revision}/{file_path}",
        "contents_api": f"https://api.github.com/repos/{repository}/contents/{file_path}?ref={quote(ref, safe='')}",
    }


def url_raw(repo: str, ref: str, path: str) -> dict:
    """Direct raw-content URL for ``path`` at ``ref``, and the equivalent REST contents URL."""
    repo = _repo(repo)
    urls = github_file_urls(repo, ref, path)
    return {"ok": True, "web": urls["raw"], "api": urls["contents_api"]}


# --- CLI adapter ----------------------------------------------------------------

def _render(command: str, result: dict) -> str:
    if command == "fleet-apply":
        mode = "plan" if result["dry_run"] else "apply"
        lines = [f"{'OK' if result['ok'] else 'NG'} fleet-{mode}: {result['succeeded']}/{result['total']} repositories"]
        for row in result["repositories"]:
            target = f" #{row['target_pr']}" if row.get("target_pr") else ""
            lines.append(f"{row['repository']}{target}: {row['status']} closed={row.get('closed', [])}")
            if row.get("reason"):
                lines.append(f"  {row.get('failed_stage', 'preflight')}: {row['reason']}")
            if row.get("remaining_sources"):
                lines.append(f"  remaining sources: {row['remaining_sources']}")
        return "\n".join(lines)
    if command == "fleet-issues":
        mode = "plan" if result["dry_run"] else "write"
        icon = {"create": "🆕", "update": "✏️", "reopen": "♻️", "unchanged": "⏭️", "close": "✅"}
        lines = [f"{'OK' if result['ok'] else 'NG'} fleet-issues {mode} {result['repo']}: "
                 + " · ".join(f"{icon[k]} {v}" for k, v in result["actions"].items() if v) + (f" · writes {result['writes']}" if not result["dry_run"] else "")]
        for row in result["rows"]:
            number = f"#{row['number']}" if row.get("number") else "#?"
            labels = f" [{', '.join(row['labels'])}]" if row.get("labels") else ""
            check = "" if result["dry_run"] else (" ✔" if row.get("verified") else " ✘")
            lines.append(f"{icon[row['action']]} {number} {row['title']}{labels}{check}")
        return "\n".join(lines)
    if command == "repo-counts":
        return "\n".join(["repo  open issues  open PRs  commits"] + [
            f"{row['repo']}  {row['open_issues']}  {row['open_prs']}  {row['commits']}"
            for row in result["repositories"]])
    if command == "open-issues":
        return "\n".join([f"{result['total']} open Issue(s) for {result['owner']}"] + [
            f"{row['repo']}#{row['number']} {row['title']} {row['url']}" for row in result["issues"]])
    if command in {"issue-comments", "comments-file"}:
        if command == "comments-file":
            title = f" \"{result['title']}\"" if result["title"] else ""
            lines = [f"{result['source']}{title} -- {result['total_comments']} comment(s)"]
        else:
            kind = "PR" if result["is_pull_request"] else "issue"
            lines = [f"{kind} #{result['number']} {result['state']} \"{result['title']}\" -- "
                     f"{result['total_comments']} comment(s), body {result['body_chars']} chars"]
        lines += [f"[{row['index']}] {row['created_at']} {row['author']} {row['chars']} chars: {row['preview']}"
                  for row in result["comments"]]
        for index, body in result["shown"].items():
            lines += [f"--- [{index}] ---", body]
        if result.get("saved_to"):
            lines.append(f"full JSON saved to {result['saved_to']}")
        return "\n".join(lines)
    if command == "open-prs":
        lines = [f"{result['total']} open PR(s) for {result['owner']}"
                 + (f" (showing {len(result['pulls'])})" if result["total"] > len(result["pulls"]) else "")]
        lines += [f"{pr['repo']}#{pr['number']}{' draft' if pr['draft'] else ''} {str(pr['updated_at'])[:10]} "
                  f"{pr['author']} \"{pr['title']}\" {pr['url']}" for pr in result["pulls"]]
        return "\n".join(lines)
    if command == "pr-for-branch":
        if not result["pulls"]:
            scope = "" if result["state"] == "all" else f"{result['state']} "
            return f"no {scope}PR with head {result['head']}"
        return "\n".join(
            f"#{pr['number']} {'merged' if pr['merged'] else pr['state']}{' draft' if pr['draft'] else ''} "
            f"head={str(pr['head_sha'])[:12]} -> {pr['base']} \"{pr['title']}\" {pr['url']}"
            for pr in result["pulls"])
    if command == "pr-status":
        r = result
        return (f"#{r['number']} {r['state']} draft={r['draft']} merged={r['merged']} mergeable={r['mergeable']} "
                f"({r['mergeable_state']}) head={str(r['head_sha'])[:12]} {r['head_ref']} -> {r['base_ref']} "
                f"commits={r['commits']} files={r['changed_files']} +{r['additions']}/-{r['deletions']}")
    if command == "pr-observe":
        r = result
        if not r["ok"]:
            return f"NG pr-observe: {r.get('reason', 'incomplete observation')}"
        checks = r["checks"]
        return (f"#{r['number']} {r['state']} draft={r['draft']} merged={r['merged']} "
                f"head={str(r['head_sha'])[:12]} checks={checks['state']} "
                f"({checks['succeeded']} success/{checks['failed']} failed/{checks['pending']} pending, "
                f"{checks['total']} total) comments={r['activity']['issue_comments']['count']} "
                f"reviews={r['activity']['reviews']['count']} inline={r['activity']['review_comments']['count']}")
    if command == "pr-diff":
        if not result["events"]:
            return f"#{result['number']} no meaningful snapshot changes"
        return "\n".join([f"#{result['number']} {len(result['events'])} change(s)"] + [
            f"  {event['type']}: {event.get('from')!r} -> {event.get('to')!r}" for event in result["events"]])
    if command == "checks-wait":
        lines = [f"{'OK' if result['ok'] else 'NG'} {result['sha'][:12]}: {result['succeeded']} success, "
                 f"{result['failed']} failed, {result['pending']} pending of {result['total']}"
                 + (f" -- {result['reason']}" if result["reason"] else "")]
        for run in result["runs"]:
            lines.append(f"  {run['name']}: {run['conclusion'] or run['status']} (head {str(run['head_sha'])[:12]})")
            for note in run.get("annotations", []):
                lines.append(f"    [{note['level']}] {note['title'] or ''}: {note['message']}")
        return "\n".join(lines)
    if command == "runs":
        return "\n".join([f"{result['total_count']} run(s)"] + [
            f"  {run['id']} {run['event']} {str(run['head_sha'])[:12]} {run['conclusion'] or run['status']} {run['url']}"
            for run in result["runs"]])
    if command == "workflow-state":
        return f"{result['workflow']}: {result['state']}"
    if command == "url":
        lines = [result["web"]]
        if result.get("api"):
            lines.append(f"api: {result['api']}")
        return "\n".join(lines)
    if command == "git-commit":
        if result.get("transcript"):
            return result["transcript"].rstrip("\n")
        if result.get("dry_run"):
            return f"dry run git-commit: would stage {len(result.get('files', []))} file(s)"
        reason = result.get("reason") or ""
        return f"{'OK' if result['ok'] else 'NG'} git-commit" + (f": {reason}" if reason else "")
    if command == "subtree-push":
        guard = result["push_guard"]
        compare = f" compare={guard['compare_ref']}@{guard['compare_sha'][:12]}"
        head = (f"OK subtree-push pushed {result['split_sha']} -> {result['remote']} {result['branch']}"
                if result.get("state") == "pushed" else
                f"dry run subtree-push: would run {' '.join(result['command'])}")
        return head + f"\nsplit={result['split_method']}{compare}\n{result['provenance']['trailer']}"
    if command == "records-import":
        head = (f"{'OK' if result['ok'] else 'NG'} records-import {result['records_path']}"
                + (f" -> {result['repository']}@{result['branch']}" if result.get("repository") else "")
                + f" ({'dry run' if result.get('dry_run') else 'applied'})"
                + (f": {result['reason']}" if result.get("reason") else ""))
        rows = [f"  {name:9} {', '.join(result[name])}" for name in ("added", "updated", "removed", "unchanged") if result.get(name)]
        if result.get("pr"):
            rows.append(f"  pr        #{result['pr']}")
        return "\n".join([head, *rows])
    if command == "commit-files":
        head = (f"{'OK' if result['ok'] else 'NG'} commit-files {result['repository']}@{result['branch']} "
                f"({'dry run' if result.get('dry_run') else 'applied'}) head {(result.get('head') or '?')[:7]}"
                + (f" -> {result['commit_sha'][:7]}" if result.get("commit_sha") else "")
                + (f": {result['reason']}" if result.get("reason") else ""))
        rows = [f"  {item['change']:9} {item['path']}"
                + ("" if item.get("delete") else f" ({item['bytes']} bytes, blob {item['blob_sha'][:7]})")
                for item in result.get("plan") or []]
        return "\n".join([head, *rows])
    if command == "pr-retarget":
        extra = f" ({result['warning']})" if result.get("warning") else ""
        return (f"{result['status']} {result['repository']}#{result['number']} "
                f"base {_base_ref_label(result.get('from'))} -> {result['to']}{extra}")
    if command == "pr-create":
        number = f" #{result['number']}" if result.get("number") else ""
        url = f" {result['url']}" if result.get("url") else ""
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} pr-create ({result['status']}) "
                f"{result['repository']}{number} {result['head']} -> {result['base']} "
                f"head={str(result.get('head_sha') or '')[:12]}{url}{reason}")
    if command == "run-rerun":
        scope = "failed-jobs" if result.get("failed_only") else "all-jobs"
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} run-rerun ({result['status']}) "
                f"{result['repository']} run={result['run_id']} {scope} "
                f"head={str(result.get('head_sha') or '')[:12]}{reason}")
    if command == "run-cancel":
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} run-cancel ({result['status']}) "
                f"{result['repository']} run={result['run_id']} "
                f"head={str(result.get('head_sha') or '')[:12]}{reason}")
    if command == "branch-delete":
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} branch-delete ({result['status']}) "
                f"{result['repository']} branch={result['branch']} "
                f"tip={str(result.get('tip_sha') or '')[:12]}{reason}")
    if command == "pr-review":
        url = f" {result['url']}" if result.get("url") else ""
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} pr-review ({result['status']}) "
                f"{result['repository']}#{result['number']} {result['event']} "
                f"head={str(result.get('head_sha') or '')[:12]}{url}{reason}")
    if command == "pr-ready":
        target = "draft" if result.get("to_draft") else "ready"
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} pr-ready ({result['status']}) "
                f"{result['repository']}#{result['number']} -> {target} "
                f"head={str(result.get('head_sha') or '')[:12]}{reason}")
    if command == "issue-create":
        number = f" #{result['number']}" if result.get("number") else ""
        url = f" {result['url']}" if result.get("url") else ""
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} issue-create ({result['status']}) "
                f"{result['repository']}{number}{url}{reason}")
    if command == "issue-edit":
        reason = f": {result['reason']}" if result.get("reason") else ""
        return (f"{'OK' if result['ok'] else 'NG'} issue-edit ({result['status']}) "
                f"{result['repository']}#{result['number']}{reason}")
    if command == "pr-merge":
        reason = result.get("reason") or "; ".join(result.get("failures") or [])
        status = "OK" if result.get("ok") else "NG"
        mode = "dry run" if result.get("dry_run") else "applied"
        parts = [f"{status} pr-merge ({mode})",
                 f"method={result.get('merge_method')} source={result.get('merge_method_source')}"]
        if result.get("merge_sha"):
            parts.append(f"merge_sha={result['merge_sha']}")
        if result.get("parent_count") is not None:
            parents = result.get("parents") or []
            parts.append(f"parent_count={result['parent_count']}")
            parts.append("parents=" + ",".join(parents))
        if result.get("html_url"):
            parts.append(f"html_url={result['html_url']}")
        text = " ".join(parts)
        return text + (f": {reason}" if reason else "")
    reason = result.get("reason") or "; ".join(result.get("failures", []))
    status = "OK" if result["ok"] else "NG"
    mode = "dry run" if result.get("dry_run") else "applied"
    return f"{status} {command} ({mode})" + (f": {reason}" if reason else "")


def _read_body_exact(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as stream:
        return stream.read()


def _read_text(path: str) -> str:
    text = Path(path).read_text(encoding="utf-8")
    return text[:-1] if text.endswith("\n") else text


def _error_hint(message: str) -> str:
    """One next step for an exit-2 message. Does not repeat secrets."""
    bracket = re.search(r"\[([^\[\]]+)\]\s*$", message)
    if bracket:
        return bracket.group(1)
    rules = (
        ("repository must look like",
         "Pass OWNER/REPO using only letters, numbers, dot, underscore, and hyphen."),
        ("SHA must be", "Pass 4 to 40 hexadecimal characters."),
        ("--push requires --write", "Add --write. A dry run never pushes."),
        ("pagination",
         "The GitHub listing was incomplete. Narrow the query or retry; do not treat a partial list as complete."),
        ("not found", "Check the repository, number, and token visibility, then retry."),
    )
    for needle, hint in rules:
        if needle in message:
            return hint
    return ("Exit 2 is an input or communication error. Exit 1 means a checked condition failed. "
            "Run: python -S gh_ops.py COMMAND --help")


def _error_payload(message: str, *, exit_code: int = 2) -> dict:
    return {"ok": False, "error": message, "exit_code": exit_code, "hint": _error_hint(message)}


class GhOpsParser(argparse.ArgumentParser):
    """Argument parser that can emit a JSON error object without changing the default stderr line."""

    def __init__(self, *args, source_argv: list[str] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.source_argv = list(source_argv or [])

    def error(self, message: str):
        if "--json-errors" not in self.source_argv:
            super().error(message)
        scrubbed = scrub(str(message))
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {scrubbed}", file=sys.stderr)
        print(json.dumps(_error_payload(scrubbed), ensure_ascii=False))
        self.exit(2)


def _command_parser(subparsers, *args, **kwargs):
    kwargs.setdefault("allow_abbrev", False)
    return subparsers.add_parser(*args, **kwargs)


def build_parser(argv: list[str] | None = None) -> GhOpsParser:
    source = list(sys.argv[1:] if argv is None else argv)
    parser = GhOpsParser(
        prog="gh_ops.py",
        description=__doc__.split("\n\n")[0],
        epilog=("Exit codes: 0 = ok, 1 = a checked condition was not met, "
                "2 = input or communication error. Flags are not abbreviated. "
                "--json prints the result on stdout. --json-errors prints "
                "{ok:false, error, exit_code, hint} on stdout for exit 2 and keeps the stderr line."),
        allow_abbrev=False,
        source_argv=source,
    )
    parser.add_argument("--format", choices=("text", "json"), default="text", help="output format (default: text)")
    parser.add_argument("--json", action="store_const", const="json", dest="format", help="print the full result as JSON")
    parser.add_argument("--json-errors", action="store_true",
                        help="on exit 2, also print {ok, error, exit_code, hint} as JSON on stdout")
    sub = parser.add_subparsers(dest="command", required=True)

    p = _command_parser(sub, "issue-comments", help="digest an issue/PR conversation (index, time, author, size, preview)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="issue or PR number")
    p.add_argument("--since", help="ISO 8601; only comments updated at or after this time")
    p.add_argument("--last", type=int, help="keep only the last N rows")
    p.add_argument("--author", help="keep only comments by this login")
    p.add_argument("--preview", type=int, default=110, help="preview length in characters (default 110)")
    p.add_argument("--show", default="", help="comma-separated comment indexes to print in full")
    p.add_argument("--save", help="write the complete issue + comments JSON to this file")

    p = _command_parser(sub, "comments-file", help="the same digest for comments already saved to a JSON file (offline)")
    p.add_argument("path", help="JSON array of comments, or {\"comments\": [...]} from --save; - for stdin")
    p.add_argument("--last", type=int, help="keep only the last N rows")
    p.add_argument("--author", help="keep only comments by this login")
    p.add_argument("--preview", type=int, default=110, help="preview length in characters (default 110)")
    p.add_argument("--show", default="", help="comma-separated comment indexes to print in full")

    p = _command_parser(sub, "open-prs", help="open PRs across all repositories of OWNER (none -> exit 1)")
    p.add_argument("owner",help="GitHub user or organization"); p.add_argument("--org", action="store_true", help="OWNER is an organization")
    p.add_argument("--limit", type=int, default=50, help="rows to show (max 100)")
    p.add_argument("--repos", default="", help="comma-separated repository names: read each via /repos/OWNER/NAME/pulls instead of search")

    for command, help_text in (("repo-counts", "open Issue/PR counts and default-branch commit counts"),
                               ("open-issues", "all open Issues across repositories (excluding PRs)")):
        p = _command_parser(sub, command, help=help_text)
        p.add_argument("owner",help="GitHub user or organization")
        p.add_argument("--org", action="store_true", help="OWNER is an organization")
        p.add_argument("--repos", default="", help="comma-separated repository names; bypass owner enumeration")

    p = _command_parser(sub, "pr-for-branch", help="PRs whose head is BRANCH (none -> exit 1)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("branch", help="branch name, or owner:branch for a fork")
    p.add_argument("--state", choices=("open", "closed", "all"), default="all",help="which PRs (default: %(default)s)")

    p = _command_parser(sub, "pr-status", help="one-line PR state")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")

    p = _command_parser(sub, "pr-observe", help="snapshot PR/head/check/review activity for later diffing")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--min", type=int, default=1, dest="min_checks",help="pending until at least this many check runs exist (default: %(default)s)")

    p = _command_parser(sub, "pr-diff", help="compare two saved pr-observe JSON snapshots offline")
    p.add_argument("before",help="earlier pr-observe JSON file"); p.add_argument("after",help="later pr-observe JSON file")

    p = _command_parser(sub, "checks-wait", help="wait for check runs on a SHA and report conclusions/annotations")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("sha",help="commit SHA to watch")
    p.add_argument("--min", type=int, default=1, dest="min_checks",help="pending until at least this many check runs exist (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=600.0,help="give up after this many seconds (default: %(default)s)")
    p.add_argument("--interval", type=float, default=15.0,help="seconds between polls (default: %(default)s)")

    p = _command_parser(sub, "runs", help="list workflow runs by head SHA or workflow file")
    p.add_argument("repo",help="OWNER/REPO")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--sha",help="head SHA whose runs are listed"); group.add_argument("--workflow",help="workflow file name, e.g. ci.yml")

    p = _command_parser(sub, "workflow-state", help="show a workflow's state (active, disabled_inactivity, ...)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("workflow",help="workflow file name or ID")

    p = _command_parser(sub, "workflow-dispatch", help="trigger workflow_dispatch (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("workflow",help="workflow file name or ID")
    p.add_argument("--ref", required=True,help="branch or tag to run on")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "run-rerun", help="rerun a completed non-successful workflow run (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("run_id", type=int,help="Actions run ID")
    p.add_argument("--all", action="store_true", dest="rerun_all",
                   help="rerun all jobs instead of only failed jobs")
    p.add_argument("--expect-head-sha", metavar="SHA",
                   help="refuse unless the run's head SHA matches this SHA")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "run-cancel", help="cancel a queued or in-progress workflow run (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("run_id", type=int,help="Actions run ID")
    p.add_argument("--expect-head-sha", metavar="SHA",
                   help="refuse unless the run's head SHA matches this SHA")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "branch-delete", help="delete a branch ref after safety checks (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("branch",help="branch to delete")
    p.add_argument("--expect-tip-sha", metavar="SHA",
                   help="refuse unless the branch tip SHA matches this SHA")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "issue-comment", help="create a top-level PR conversation comment (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--file", required=True, help="UTF-8 file containing the comment body (one trailing newline ignored)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "issue-comment-upsert",
                       help="update AUTHOR's newest comment starting with MARKER, else create one (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--file", required=True, help="UTF-8 file with the comment body; it must start with --marker")
    p.add_argument("--marker", required=True,help="text the comment must start with; finds the comment to update")
    p.add_argument("--author", required=True, help="only this login's comments are updated, e.g. github-actions[bot]")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "variable-delete",
                       help="delete one repository Actions variable; verify absence via complete scoped listing (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("name",help="Actions variable name")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-body-replace", help="replace an anchor that occurs exactly once (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--old", required=True, help="file with the exact anchor text (one trailing newline ignored)")
    p.add_argument("--new", required=True, help="file with the replacement text (one trailing newline ignored)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-merge", help="verify head/mergeability/checks, then merge (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--sha", required=True,help="expected PR head SHA (an abbreviated SHA must match exactly one PR commit)")
    p.add_argument("--min-checks", type=int, default=1,help="check runs required, all completed and passing (default: %(default)s)")
    p.add_argument("--method", choices=MERGE_METHODS, default=None,
                   help="explicit merge method; otherwise policy, GH_OPS_MERGE_METHOD, else squash")
    p.add_argument("--policy-file", default=None, metavar="PATH",
                   help="JSON object mapping OWNER/REPO to merge, squash, or rebase "
                        "(else GH_OPS_MERGE_POLICY_FILE)")
    p.add_argument("--require-merge-commit", action="store_true",
                   help="require method merge; after --write, the merge commit must have the head as parents[1]")
    p.add_argument("--ignore", default=r"(?i)copilot", metavar="REGEX",
                   help="drop check names matching REGEX before judging (default (?i)copilot; '' keeps all)")
    p.add_argument("--title",help="merge commit title")
    p.add_argument("--message-file",help="file with the merge commit message")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "git-commit", help="git add FILE... and commit from --message-file (needs --write)")
    p.add_argument("--message-file", required=True, metavar="FILE", help="path to the commit message")
    p.add_argument("files", nargs="+", metavar="FILE", help="paths to stage and commit")
    p.add_argument("--trailer", action="append", default=[], metavar="KEY: VALUE",
                   help="trailer line to append if not already present (repeatable)")
    p.add_argument("--allow-staged", action="store_true",
                   help="allow files other than FILE... to already be staged")
    p.add_argument("--push", action="store_true", help="git push origin HEAD after committing (needs --write)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "subtree-push", help="push the tree-verified subtree split of --prefix to a NEW remote "
                       "branch as <sha>:refs/heads/<branch> (planned unless --write)")
    p.add_argument("--root", default=".", help="monorepo checkout (default: .)")
    p.add_argument("--prefix", required=True,help="subtree directory in the monorepo"); p.add_argument("--remote", required=True,help="child repository remote name or URL")
    p.add_argument("--branch", required=True, help="new branch on the remote; must not exist yet")
    p.add_argument("--source", default="HEAD", help="monorepo revision to split (default: HEAD)")
    p.add_argument("--compare-ref", help="remote branch that must be an ancestor of the split (default: remote HEAD)")
    p.add_argument("--child-only-path", action="append", default=[], metavar="GLOB",
                   help="allow a path that exists only in the child (fnmatch; repeatable; default: none)")
    p.add_argument("--timeout", type=float, default=600.0,
                   help="seconds for each git command (default: 600); the vendored split and its "
                        "filter-branch fallback share this one budget")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "git-push", help="push existing HEAD without a new commit; verify remote tip (needs --write)")
    p.add_argument("--root", default=".",help="local clone (default: .)"); p.add_argument("--remote", default="origin",help="remote to push to (default: %(default)s)")
    p.add_argument("--branch", help="target branch (default: current local branch)")
    p.add_argument("--timeout", type=float, default=60,help="seconds allowed for git push (default: %(default)s)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "sync-main", help="merge origin/main into the checked-out PR branch (needs --write)")
    p.add_argument("--base", default="main",help="branch merged from the remote (default: %(default)s)"); p.add_argument("--remote", default="origin",help="remote to merge from (default: %(default)s)")
    p.add_argument("--push", action="store_true",help="push after a clean merge (with --write)"); p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "fleet-apply", help="coordinate multi-repository files/PR consolidation from a JSON manifest")
    p.add_argument("--manifest", required=True,help="JSON manifest of repositories, files and PRs")
    p.add_argument("--jobs", type=int, default=1, help="independent repositories in parallel, 1..8")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-body-set", help="replace the whole PR body with a file's text (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--file", required=True, help="file with the full replacement body (one trailing newline ignored)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-edit", help="edit PR title/base/state/body together; append preserves existing text (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--title",help="new title"); p.add_argument("--base",help="new base branch")
    p.add_argument("--state", choices=_PR_EDIT_STATES,help="open or close the PR")
    body_group = p.add_mutually_exclusive_group()
    body_group.add_argument("--body-file", help="full replacement body, UTF-8")
    body_group.add_argument("--append-body-file", help="append UTF-8 text once, preserving existing body")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-create", help="create a PR idempotently after verifying head branch tip (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO")
    p.add_argument("--head", required=True, help="head branch name")
    p.add_argument("--base", default="main", help="base branch name (default: main)")
    p.add_argument("--title", required=True, help="PR title")
    p.add_argument("--body-file", help="optional UTF-8 file containing the PR body")
    p.add_argument("--draft", action="store_true", help="open as draft PR")
    p.add_argument("--expect-head-sha", metavar="SHA", help="refuse unless the head branch tip matches this SHA")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-review", help="submit a PR review pinned to head_sha (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--event", required=True, choices=("APPROVE", "REQUEST_CHANGES", "COMMENT", "approve", "request-changes", "comment"),
                   help="review action")
    p.add_argument("--body-file", help="UTF-8 file with review comment body (required for REQUEST_CHANGES and COMMENT)")
    p.add_argument("--expect-head-sha", metavar="SHA", help="refuse unless the PR head SHA matches this SHA")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-ready", help="mark a draft PR ready for review, or convert to draft with --draft (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--draft", action="store_true", help="convert an open PR to draft instead of marking ready")
    p.add_argument("--expect-head-sha", metavar="SHA", help="refuse unless the PR head SHA matches this SHA")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "issue-create", help="create a repository Issue after verifying labels exist (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO")
    p.add_argument("--title", required=True, help="Issue title")
    p.add_argument("--body-file", help="optional UTF-8 file containing the Issue body")
    p.add_argument("--label", action="append", default=[], dest="labels", metavar="NAME",
                   help="existing repository label to attach (repeatable)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "issue-edit", help="edit Issue title/state/state_reason/body (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="issue number")
    p.add_argument("--title",help="new title")
    p.add_argument("--state", choices=_PR_EDIT_STATES,help="open or close the issue")
    p.add_argument("--state-reason", choices=_ISSUE_STATE_REASONS,help="why the state changed")
    ibody_group = p.add_mutually_exclusive_group()
    ibody_group.add_argument("--body-file", help="full replacement body, UTF-8")
    ibody_group.add_argument("--append-body-file", help="append UTF-8 text once, preserving existing body")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "pr-retarget", help="change a stacked PR's base (planned unless --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("number", type=int,help="PR number")
    p.add_argument("--base", default="main", help="new base branch name (default: main)")
    p.add_argument("--allow-unmerged-commits", action="store_true",
                   help="allow --write when the old base has commits not in the new base (ahead_by > 0)")
    p.add_argument("--allow-compare-failure", action="store_true",
                   help="allow --write when compare with the old base failed (for example branch deleted)")
    p.add_argument("--expect-head-sha", metavar="SHA",
                   help="optional: refuse --write unless the PR head still matches this SHA before PATCH")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "file-put", help="create or update one file via the contents API (needs --write)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("path", help="path of the file inside the repository")
    p.add_argument("--from", dest="from_path", required=True, help="local file to read the new content from")
    p.add_argument("--branch", required=True,help="branch to commit to")
    p.add_argument("--message", required=True, help="commit message")
    p.add_argument("--allow-default-branch", action="store_true",
                   help="permit writing directly to the repository's default branch")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "commit-files", help="ONE commit of several files via the Git Data API, no clone "
                                             "(planned unless --write; fast-forward only; verified)")
    p.add_argument("repo",help="OWNER/REPO"); p.add_argument("--branch", required=True,help="branch to commit to")
    inputs = p.add_mutually_exclusive_group()
    inputs.add_argument("--stdin-json", action="store_true", help="read an array of path/encoding/content records from stdin")
    inputs.add_argument("--file", action="append", default=[], metavar="PATH[=LOCAL]",
                   help="repository path, optionally =local file to read (default: the same path)")
    p.add_argument("--delete", action="append", default=[], metavar="PATH",help="repository path to delete (repeatable)")
    p.add_argument("--message", required=True, help="commit message")
    p.add_argument("--expect-head", metavar="SHA", help="refuse unless the branch tip is exactly this full 40-hex SHA")
    p.add_argument("--allow-default-branch", action="store_true",
                   help="permit writing directly to the repository's default branch")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "records-import", help="merge a dashboard JSON export into site/records.jsonl, locally or as "
                                                "one commit on a branch (+PR); planned unless --write")
    p.add_argument("export", help="JSON written by the dashboard's export button (web-ui-drafts/1) or a {id:field: value} object")
    p.add_argument("--records", default="site/records.jsonl", metavar="PATH", help="records file (default site/records.jsonl)")
    p.add_argument("--repo", metavar="OWNER/REPO", help="commit to this repository instead of the local file")
    p.add_argument("--branch", help="branch to commit to (created from the default branch when missing)")
    p.add_argument("--pr", action="store_true", help="open a PR for the branch unless one is attached")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "fleet-issues", help="one Issue per remaining fact of a vendor_fleet_plan report "
                                               "(matched by fact key; numbers stay with their Issue); planned unless --write")
    p.add_argument("report", help="JSON written by `vendor_fleet_plan.py report --out` (vendor-fleet-report/1)")
    p.add_argument("--repo", required=True, metavar="OWNER/REPO", help="repository that tracks the fleet (the hub)")
    p.add_argument("--severities", default=",".join(FLEET_SEVERITY),
                   help="comma-separated severities to file (default: " + ",".join(FLEET_SEVERITY) + ")")
    p.add_argument("--close-resolved", action="store_true",
                   help="also close open fleet Issues whose fact is no longer in the report (with a comment)")
    p.add_argument("--write", action="store_true",help="do it; without --write only a dry run is reported")

    p = _command_parser(sub, "url", help="build a github.com / api.github.com URL for something; no network access")
    url_sub = p.add_subparsers(dest="url_kind", required=True)

    up = _command_parser(url_sub, "pr", help="a pull request, or one of its checks/files/commits tabs")
    up.add_argument("repo",help="OWNER/REPO"); up.add_argument("number", type=int,help="PR number")
    up.add_argument("--tab", choices=("checks", "files", "commits"),help="open this tab of the PR")

    up = _command_parser(url_sub, "compare", help="compare BASE...HEAD")
    up.add_argument("repo",help="OWNER/REPO"); up.add_argument("base",help="base ref"); up.add_argument("head",help="head ref")

    up = _command_parser(url_sub, "blame", help="blame view of PATH at REF")
    up.add_argument("repo",help="OWNER/REPO"); up.add_argument("ref",help="branch, tag or SHA"); up.add_argument("path",help="file path in the repository")
    up.add_argument("--line", type=int,help="line to jump to")

    up = _command_parser(url_sub, "history", help="commit history of PATH at REF")
    up.add_argument("repo",help="OWNER/REPO"); up.add_argument("ref",help="branch, tag or SHA"); up.add_argument("path",help="file path in the repository")

    up = _command_parser(url_sub, "runs", help="workflow run list, optionally filtered by branch/event/status")
    up.add_argument("repo",help="OWNER/REPO")
    up.add_argument("--workflow", help="workflow file name, e.g. ci.yml")
    up.add_argument("--branch",help="only runs on this branch"); up.add_argument("--event",help="only runs of this event, e.g. push"); up.add_argument("--status",help="only runs with this status, e.g. failure")

    up = _command_parser(url_sub, "search", help="search results (pullrequests searches issues with is:pr added)")
    up.add_argument("query",help="search query")
    up.add_argument("--type", choices=tuple(_SEARCH_ENDPOINTS), default="code",help="what to search (default: %(default)s)")

    up = _command_parser(url_sub, "raw", help="raw file content of PATH at REF")
    up.add_argument("repo",help="OWNER/REPO"); up.add_argument("ref",help="branch, tag or SHA"); up.add_argument("path",help="file path in the repository")
    return parser


def run_command(args: argparse.Namespace, client: Client | None = None) -> dict:
    command = args.command
    if command in {"repo-counts", "open-issues"}:
        repos = tuple(name.strip() for name in args.repos.split(",") if name.strip())
        operation = repo_counts if command == "repo-counts" else open_issues
        return operation(args.owner, org=args.org, repos=repos, client=client)
    if command == "comments-file":
        show = tuple(int(part) for part in args.show.split(",") if part.strip()) if args.show else ()
        return comments_file(args.path, last=args.last, author=args.author, preview=args.preview, show=show)
    if command == "issue-comments":
        show = tuple(int(part) for part in args.show.split(",") if part.strip()) if args.show else ()
        return issue_comments(args.repo, args.number, since=args.since, last=args.last, author=args.author,
                              preview=args.preview, show=show, save=args.save, client=client)
    if command == "open-prs":
        repos = tuple(name.strip() for name in args.repos.split(",") if name.strip())
        return open_prs(args.owner, org=args.org, repos=repos, limit=args.limit, client=client)
    if command == "pr-for-branch":
        return pr_for_branch(args.repo, args.branch, state=args.state, client=client)
    if command == "pr-status":
        return pr_status(args.repo, args.number, client=client)
    if command == "pr-observe":
        return pr_observe(args.repo, args.number, min_checks=args.min_checks, client=client)
    if command == "pr-diff":
        return pr_observation_diff_files(args.before, args.after)
    if command == "checks-wait":
        return checks_wait(args.repo, args.sha, min_checks=args.min_checks, timeout=args.timeout,
                           interval=args.interval, client=client)
    if command == "runs":
        return runs(args.repo, sha=args.sha, workflow=args.workflow, client=client)
    if command == "workflow-state":
        return workflow_state(args.repo, args.workflow, client=client)
    if command == "workflow-dispatch":
        return workflow_dispatch(args.repo, args.workflow, ref=args.ref, write=args.write, client=client)
    if command == "run-rerun":
        return run_rerun(args.repo, args.run_id, failed_only=not args.rerun_all,
                         expect_head_sha=args.expect_head_sha, write=args.write, client=client)
    if command == "run-cancel":
        return run_cancel(args.repo, args.run_id, expect_head_sha=args.expect_head_sha,
                          write=args.write, client=client)
    if command == "branch-delete":
        return branch_delete(args.repo, args.branch, expect_tip_sha=args.expect_tip_sha,
                             write=args.write, client=client)
    if command == "issue-comment":
        return issue_comment_create(args.repo, args.number, body=_read_text(args.file),
                                    write=args.write, client=client)
    if command == "issue-comment-upsert":
        return issue_comment_upsert(args.repo, args.number, body=_read_text(args.file), marker=args.marker,
                                    author=args.author, write=args.write, client=client)
    if command == "variable-delete":
        return variable_delete(args.repo, args.name, write=args.write, client=client)
    if command == "pr-body-replace":
        return pr_body_replace(args.repo, args.number, old=_read_text(args.old), new=_read_text(args.new),
                               write=args.write, client=client)
    if command == "pr-merge":
        message = _read_text(args.message_file) if args.message_file else None
        resolved = resolve_merge_method(args.repo, method=args.method, policy_file=args.policy_file)
        return pr_merge(args.repo, args.number, sha=args.sha, min_checks=args.min_checks, method=resolved["method"],
                        method_source=resolved["source"], require_merge_commit=args.require_merge_commit,
                        title=args.title, message=message, ignore=args.ignore, write=args.write, client=client)
    if command == "git-commit":
        if args.push and not args.write:
            raise GhOpsError("--push requires --write")
        return git_commit(args.message_file, list(args.files), trailers=list(args.trailer),
                          allow_staged=args.allow_staged, push=args.push, write=args.write)
    if command == "subtree-push":
        return subtree_push(args.prefix, args.remote, args.branch, source=args.source, compare_ref=args.compare_ref,
                            child_only_paths=tuple(args.child_only_path), write=args.write, cwd=args.root,
                            timeout=args.timeout)
    if command == "git-push":
        return git_push(cwd=args.root, remote=args.remote, branch=args.branch, write=args.write, timeout=args.timeout)
    if command == "sync-main":
        return sync_main(base=args.base, remote=args.remote, write=args.write, push=args.push)
    if command == "fleet-apply":
        path = Path(args.manifest)
        return fleet_apply(json.loads(path.read_text(encoding="utf-8")), root=str(path.parent),
                           jobs=args.jobs, write=args.write, client=client)
    if command == "pr-body-set":
        return pr_body_set(args.repo, args.number, new=_read_text(args.file), write=args.write, client=client)
    if command == "pr-edit":
        return pr_edit(args.repo, args.number, title=args.title, base=args.base, state=args.state,
                       body=_read_body_exact(args.body_file) if args.body_file else None,
                       append_body=_read_body_exact(args.append_body_file) if args.append_body_file else None,
                       write=args.write, client=client)
    if command == "pr-create":
        body = _read_body_exact(args.body_file) if args.body_file else ""
        return pr_create(args.repo, head=args.head, base=args.base, title=args.title, body=body,
                         draft=args.draft, expect_head_sha=args.expect_head_sha,
                         write=args.write, client=client)
    if command == "pr-review":
        body = _read_body_exact(args.body_file) if args.body_file else ""
        return pr_review(args.repo, args.number, event=args.event, body=body,
                         expect_head_sha=args.expect_head_sha, write=args.write, client=client)
    if command == "pr-ready":
        return pr_ready(args.repo, args.number, draft=args.draft,
                        expect_head_sha=args.expect_head_sha, write=args.write, client=client)
    if command == "issue-create":
        body = _read_body_exact(args.body_file) if args.body_file else ""
        return issue_create(args.repo, title=args.title, body=body, labels=tuple(args.labels),
                            write=args.write, client=client)
    if command == "issue-edit":
        return issue_edit(args.repo, args.number, title=args.title, state=args.state,
                          state_reason=args.state_reason,
                          body=_read_body_exact(args.body_file) if args.body_file else None,
                          append_body=_read_body_exact(args.append_body_file) if args.append_body_file else None,
                          write=args.write, client=client)
    if command == "pr-retarget":
        return pr_retarget(args.repo, args.number, args.base, write=args.write,
                           allow_unmerged_commits=args.allow_unmerged_commits,
                           allow_compare_failure=args.allow_compare_failure,
                           expect_head_sha=args.expect_head_sha, client=client)
    if command == "records-import":
        return records_import(args.export, records_path=args.records, repo=args.repo, branch=args.branch,
                              open_pr=args.pr, write=args.write, client=client)
    if command == "fleet-issues":
        severities = tuple(x.strip() for x in args.severities.split(",") if x.strip())
        return fleet_issues(args.report, args.repo, severities=severities, close_resolved=args.close_resolved,
                            write=args.write, client=client)
    if command == "commit-files":
        files = _stdin_commit_files(sys.stdin.buffer) if args.stdin_json else {}
        for spec in args.file:
            path, _, local = spec.partition("=")
            files[path] = Path(local or path).read_bytes()
        return commit_files(args.repo, args.branch, files, args.message, deletes=tuple(args.delete),
                            expect_head=args.expect_head, write=args.write,
                            allow_default_branch=args.allow_default_branch, client=client)
    if command == "file-put":
        return file_put(args.repo, args.path, content=Path(args.from_path).read_bytes(), branch=args.branch,
                        message=args.message, write=args.write, allow_default_branch=args.allow_default_branch,
                        client=client)
    kind = args.url_kind
    if kind == "pr":
        return url_pr(args.repo, args.number, tab=args.tab)
    if kind == "compare":
        return url_compare(args.repo, args.base, args.head)
    if kind == "blame":
        return url_blame(args.repo, args.ref, args.path, line=args.line)
    if kind == "history":
        return url_history(args.repo, args.ref, args.path)
    if kind == "runs":
        return url_runs(args.repo, workflow=args.workflow, branch=args.branch, event=args.event, status=args.status)
    if kind == "search":
        return url_search(args.query, kind=args.type)
    return url_raw(args.repo, args.ref, args.path)


def main(argv: list[str] | None = None, *, client: Client | None = None) -> int:
    args = build_parser(argv).parse_args(argv)
    try:
        result = run_command(args, client)
    except (GhOpsError, gh_identity.GitInspectionError, OSError, ValueError) as error:
        message = scrub(str(error))
        print(f"error: {message}", file=sys.stderr)
        if args.json_errors:
            print(json.dumps(_error_payload(message), ensure_ascii=False))
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=2) if args.format == "json" else _render(args.command, result)
    print(scrub(text))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
