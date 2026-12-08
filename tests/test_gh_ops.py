import base64, importlib.util, json, os, subprocess, sys, urllib.parse
from pathlib import Path

import pytest


from repo_cli import load_cli_args


_cli_args = load_cli_args()
Command = _cli_args.Command
run_cli = _cli_args.run_cli
run_command = _cli_args.run_command

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT
spec = importlib.util.spec_from_file_location("gh_ops", SCRIPTS / "tools/gh_ops.py")
gh_ops = importlib.util.module_from_spec(spec)
assert spec.loader
sys.modules["gh_ops"] = gh_ops
spec.loader.exec_module(gh_ops)

gh_identity = gh_ops.gh_identity

REPO = "octo/demo"
HEAD = "ecfd0ba1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7"
OTHER = "ecfd0ba9999999999999999999999999999999aa"


def reply(data=None, status=200, link=None):
    return gh_ops.Response(status, data, {"link": link} if link else {})


class Stub:
    """Transport stub: routes (METHOD, path) to a reply, a reply list, or a callable."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, method, url, body, headers):
        parts = urllib.parse.urlsplit(url)
        self.calls.append({"method": method, "path": parts.path, "query": urllib.parse.parse_qs(parts.query),
                           "body": body, "headers": headers})
        route = self.routes[(method, parts.path)]
        if callable(route):
            return route(parts, body)
        if isinstance(route, list):
            return route.pop(0) if len(route) > 1 else route[0]
        return route

    @property
    def methods(self):
        return [call["method"] for call in self.calls]


def client_for(routes, token="t0ken"):
    stub = Stub(routes)
    return gh_ops.Client(token=token, transport=stub), stub


def check_run(name, conclusion="success", status="completed", annotations=0, run_id=1):
    return {"id": run_id, "name": name, "status": status, "conclusion": conclusion, "head_sha": HEAD,
            "output": {"annotations_count": annotations}}


def pr_payload(**overrides):
    data = {"state": "open", "merged": False, "mergeable": True, "mergeable_state": "clean", "draft": False,
            "head": {"sha": HEAD, "ref": "feature"}, "base": {"ref": "main"}, "commits": 2, "changed_files": 3,
            "additions": 10, "deletions": 2, "html_url": "https://github.com/octo/demo/pull/11", "body": ""}
    data.update(overrides)
    return data


@pytest.mark.parametrize("conclusions,state", [
    (("success", "skipped"), "green"),
    (("skipped", "skipped"), "failed"),
    (("neutral", "neutral"), "failed"),
    (("success", "failure"), "failed"),
    (("success", "cancelled"), "failed"),
])
def test_merge_check_summary_matches_ghi_checks_for_sha(monkeypatch, conclusions, state):
    runs = [check_run("unit", conclusion=conclusions[0], annotations=3),
            check_run("lint", conclusion=conclusions[1], run_id=2)]
    client, _ = client_for({("GET", f"/repos/octo/demo/commits/{HEAD}/check-runs"): reply({"check_runs": runs})})
    observed = {"sha": HEAD, **gh_ops._summarize_checks(gh_ops._check_runs(client, REPO, HEAD), 2)}
    def fake_request(method, path, payload=None, transport="auto", timeout=30, mutating=False):
        assert method == "GET"
        return {"total_count": len(runs), "check_runs": runs}
    monkeypatch.setattr(gh_identity, "request", fake_request)
    current = gh_identity.checks_for_sha(REPO, HEAD, min_checks=2)
    assert current["sha"] == observed["sha"]
    assert current["state"] == observed["state"] == state
    assert current["count"] == observed["count"] == 2
    assert current["checks"] == observed["checks"]

# --- GHI loading --------------------------------------------------------------


def test_gh_ops_loads_adjacent_ghi_without_scripts_on_sys_path(tmp_path):
    code = (
        "import importlib.util, pathlib, sys; "
        "p=pathlib.Path(r'" + str(SCRIPTS / "tools/gh_ops.py") + "'); "
        "spec=importlib.util.spec_from_file_location('isolated_gh_ops', p); "
        "m=importlib.util.module_from_spec(spec); sys.modules['isolated_gh_ops']=m; "
        "spec.loader.exec_module(m); "
        "print(m.gh_identity.__file__)"
    )
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    done = run_command(Command([sys.executable, "-S", "-c", code]), cwd=tmp_path, env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().replace("\\", "/").endswith("vendor/gh_identity.py")


def test_check_summary_delegates_classification_to_ghi(monkeypatch):
    calls = []
    real = gh_ops.gh_identity.summarize_checks
    def wrapped(rows, expected_count, min_checks=1):
        calls.append((rows, expected_count, min_checks))
        return real(rows, expected_count, min_checks)
    monkeypatch.setattr(gh_ops.gh_identity, "summarize_checks", wrapped)
    runs = [check_run("unit", annotations=3)]
    result = gh_ops._summarize_checks(runs, 1)
    assert result["ok"] is True
    assert result["checks"][0]["annotations_count"] == 3
    assert calls == [(runs, 1, 1)]


def observation(**overrides):
    data = {
        "ok": True, "schema": "gh-ops-pr-observation/1", "repo": REPO, "number": 11,
        "state": "open", "draft": True, "merged": False, "head_sha": HEAD,
        "checks": {"state": "pending"},
        "activity": {
            "issue_comments": {"count": 1, "latest_id": 1, "latest_at": "a"},
            "reviews": {"count": 0, "latest_id": None, "latest_at": None},
            "review_comments": {"count": 0, "latest_id": None, "latest_at": None},
        },
    }
    data.update(overrides)
    return data


def test_issue_comment_dry_run_verifies_pr_and_never_posts():
    client, stub = client_for({("GET", "/repos/octo/demo/pulls/11"): reply(pr_payload())})
    result = gh_ops.issue_comment_create(REPO, 11, body="hello", client=client)
    assert result["ok"] is True and result["dry_run"] is True and result["posted"] is False
    assert result["head_sha"] == HEAD and result["would_post"]["body"] == {"body": "hello"}
    assert stub.methods == ["GET"]


def test_issue_comment_write_posts_then_verifies_exact_body():
    routes = {
        ("GET", "/repos/octo/demo/pulls/11"): reply(pr_payload()),
        ("POST", "/repos/octo/demo/issues/11/comments"): reply(
            {"id": 900, "html_url": "https://x/comment/900"}, status=201),
        ("GET", "/repos/octo/demo/issues/comments/900"): reply(
            {"id": 900, "body": "hello", "html_url": "https://x/comment/900"}),
    }
    client, stub = client_for(routes)
    result = gh_ops.issue_comment_create(REPO, 11, body="hello", write=True, client=client)
    assert result["ok"] is True and result["posted"] is True and result["verified"] is True
    assert result["comment_id"] == 900
    assert stub.methods == ["GET", "POST", "GET"]
    assert stub.calls[1]["body"] == {"body": "hello"}


def test_issue_comment_posted_but_verification_mismatch_warns_before_retry():
    routes = {
        ("GET", "/repos/octo/demo/pulls/11"): reply(pr_payload()),
        ("POST", "/repos/octo/demo/issues/11/comments"): reply({"id": 900}, status=201),
        ("GET", "/repos/octo/demo/issues/comments/900"): reply({"id": 900, "body": "different"}),
    }
    client, _ = client_for(routes)
    result = gh_ops.issue_comment_create(REPO, 11, body="hello", write=True, client=client)
    assert result["ok"] is False and result["posted"] is True and result["verified"] is False
    assert "inspect before retrying" in result["reason"]


def test_issue_comment_empty_body_fails_before_http():
    client, stub = client_for({})
    with pytest.raises(gh_ops.GhOpsError, match="must not be empty"):
        gh_ops.issue_comment_create(REPO, 11, body="\n  ", client=client)
    assert stub.calls == []


# --- merge check gate ---------------------------------------------------------


def test_merge_gate_never_counts_zero_or_all_skipped_as_green():
    assert gh_ops._summarize_checks([], 1)["reason"] == "only 0 check run(s), expected at least 1"
    skipped = gh_ops._summarize_checks([check_run("a", conclusion="skipped")], 1)
    assert skipped["ok"] is False and "no check run concluded success" in skipped["reason"]


# --- workflow-dispatch ----------------------------------------------------------------

def dispatch_routes(state="active"):
    return {
        ("GET", "/repos/octo/demo/actions/workflows/codeql.yml"): reply({"state": state}),
        ("POST", "/repos/octo/demo/actions/workflows/codeql.yml/dispatches"): reply(None, status=204),
    }


def test_workflow_dispatch_dry_run_and_inactive_never_post():
    client, stub = client_for(dispatch_routes())
    assert gh_ops.workflow_dispatch(REPO, "codeql.yml", ref="main", client=client)["dry_run"] is True
    client2, stub2 = client_for(dispatch_routes(state="disabled_inactivity"))
    assert gh_ops.workflow_dispatch(REPO, "codeql.yml", ref="main", write=True, client=client2)["ok"] is False
    assert set(stub.methods) == set(stub2.methods) == {"GET"}


def test_workflow_dispatch_write_posts_ref():
    client, stub = client_for(dispatch_routes())
    assert gh_ops.workflow_dispatch(REPO, "codeql.yml", ref="main", write=True, client=client)["dispatched"] is True
    assert stub.calls[-1]["method"] == "POST" and stub.calls[-1]["body"] == {"ref": "main"}


# --- pr-body-replace ------------------------------------------------------------------

def body_routes(body, after=None):
    bodies = [reply({"body": body})] + ([reply({"body": after})] if after is not None else [])
    return {
        ("GET", "/repos/octo/demo/pulls/11"): bodies,
        ("PATCH", "/repos/octo/demo/pulls/11"): reply({"body": after}),
    }


@pytest.mark.parametrize("body,count", [("no anchor here", 0), ("A-ANCHOR and A-ANCHOR", 2)])
def test_pr_body_replace_requires_exactly_one_anchor(body, count):
    client, stub = client_for(body_routes(body))
    result = gh_ops.pr_body_replace(REPO, 11, old="A-ANCHOR", new="B", write=True, client=client)
    assert result["ok"] is False and result["anchor_count"] == count
    assert set(stub.methods) == {"GET"}


def test_pr_body_replace_mentions_crlf_bodies():
    client, _ = client_for(body_routes("line1\r\nline2"))
    result = gh_ops.pr_body_replace(REPO, 11, old="line1\nline2", new="x", client=client)
    assert "CRLF" in result["reason"]


def test_pr_body_replace_dry_run_then_write_and_verify():
    client, stub = client_for(body_routes("keep [OLD] keep"))
    assert gh_ops.pr_body_replace(REPO, 11, old="[OLD]", new="[NEW]", client=client)["dry_run"] is True
    assert set(stub.methods) == {"GET"}
    client, stub = client_for(body_routes("keep [OLD] keep", after="keep [NEW] keep"))
    result = gh_ops.pr_body_replace(REPO, 11, old="[OLD]", new="[NEW]", write=True, client=client)
    assert result["ok"] is True and result["verified"] is True
    assert stub.calls[1] == {**stub.calls[1], "method": "PATCH", "body": {"body": "keep [NEW] keep"}}


# --- pr-merge -------------------------------------------------------------------------

def merge_routes(pr=None, commits=(HEAD,), runs=None, merge_reply=None):
    return {
        ("GET", "/repos/octo/demo/pulls/11"): reply(pr or pr_payload()),
        ("GET", "/repos/octo/demo/pulls/11/commits"): reply([{"sha": sha} for sha in commits]),
        ("GET", f"/repos/octo/demo/commits/{HEAD}/check-runs"): reply(
            {"check_runs": runs if runs is not None else [check_run(f"c{i}", run_id=i) for i in range(5)]}),
        ("PUT", "/repos/octo/demo/pulls/11/merge"): merge_reply or reply({"merged": True, "sha": "m3rg3"}),
    }


@pytest.mark.parametrize(
    "routes,sha,needle",
    [
        (merge_routes(pr=pr_payload(head={"sha": "0" * 40, "ref": "f"})), "ecfd0ba", "does not match"),
        (merge_routes(commits=(OTHER, HEAD)), "ecfd0ba", "matches 2 commits"),
        (merge_routes(commits=("1" * 40,)), "ecfd0ba", "does not contain the head commit"),
        (merge_routes(pr=pr_payload(mergeable_state="blocked")), "ecfd0ba", "not 'clean'"),
        (merge_routes(pr=pr_payload(state="closed")), "ecfd0ba", "not open"),
        (merge_routes(runs=[]), "ecfd0ba", "only 0 check run(s)"),
        (merge_routes(runs=[check_run(f"c{i}", run_id=i) for i in range(4)] + [check_run("bad", "failure", run_id=9)]),
         "ecfd0ba", "failed: bad"),
        (merge_routes(runs=[check_run(f"c{i}", run_id=i) for i in range(4)] + [check_run("p", None, "queued", run_id=9)]),
         "ecfd0ba", "still pending"),
    ],
)
def test_pr_merge_never_writes_when_a_precondition_fails(routes, sha, needle):
    client, stub = client_for(routes)
    result = gh_ops.pr_merge(REPO, 11, sha=sha, min_checks=5, write=True, client=client)
    assert result["ok"] is False and result["merged"] is False
    assert any(needle in failure for failure in result["failures"]), result["failures"]
    assert "PUT" not in stub.methods


def test_pr_merge_dry_run_describes_the_pinned_merge():
    client, stub = client_for(merge_routes())
    result = gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", min_checks=5, message="msg", client=client)
    assert result["ok"] is True and result["dry_run"] is True
    assert result["would_merge"] == {"sha": HEAD, "merge_method": "squash", "commit_message": "msg"}
    assert "PUT" not in stub.methods


def test_pr_merge_write_pins_head_sha_and_reports_merge_commit():
    client, stub = client_for(merge_routes())
    result = gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", min_checks=5, method="squash", write=True, client=client)
    assert result == {**result, "ok": True, "merged": True, "merge_sha": "m3rg3"}
    put = [call for call in stub.calls if call["method"] == "PUT"]
    assert len(put) == 1 and put[0]["body"]["sha"] == HEAD


def test_pr_merge_head_moved_during_merge_is_a_condition_failure():
    client, _ = client_for(merge_routes(merge_reply=reply({"message": "Head branch was modified"}, status=409)))
    result = gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", min_checks=5, write=True, client=client)
    assert result["ok"] is False and "409" in result["failures"][0]


def test_pr_merge_cli_one_line_dry_run_exit_code(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GH_OPS_MERGE_METHOD", raising=False)
    monkeypatch.delenv("GH_OPS_MERGE_POLICY_FILE", raising=False)
    message = tmp_path / "msg.txt"
    message.write_text("Squash title body\n", encoding="utf-8")
    client, stub = client_for(merge_routes())
    code = gh_ops.main(["pr-merge", REPO, "11", "--sha", "ecfd0ba", "--min-checks", "5",
                        "--message-file", str(message)], client=client)
    assert code == 0 and "PUT" not in stub.methods
    assert capsys.readouterr().out.startswith("OK pr-merge (dry run) method=squash source=default")


@pytest.mark.parametrize("sha", ["xyz", "abc", "g" * 7])
def test_invalid_sha_is_an_input_error(sha):
    client, _ = client_for(merge_routes())
    with pytest.raises(gh_ops.GhOpsError):
        gh_ops.pr_merge(REPO, 11, sha=sha, client=client)


# --- tokens and HTTP error attribution ---------------------------------------------------

def test_token_is_sent_but_never_printed(monkeypatch, capsys):
    secret = "ghp_" + "S3cr3t" * 5
    monkeypatch.setenv("GITHUB_TOKEN", secret)
    stub = Stub({("GET", "/repos/octo/demo/actions/workflows/ci.yml"): reply({"message": f"Bad credentials {secret}"}, status=401)})
    code = gh_ops.main(["--json", "workflow-dispatch", REPO, "ci.yml", "--ref", "main"], client=gh_ops.Client(transport=stub))
    captured = capsys.readouterr()
    assert code == 2
    assert stub.calls[0]["headers"]["Authorization"] == f"Bearer {secret}"
    assert secret not in captured.out + captured.err
    assert "HTTP 401" in captured.err


def test_forbidden_is_not_reported_as_unconfigured():
    client, _ = client_for({("GET", "/repos/octo/demo/actions/workflows/codeql.yml"): reply({"message": "Resource not accessible"}, 403)})
    with pytest.raises(gh_ops.GhOpsError, match="not evidence that the feature is unconfigured"):
        gh_ops.workflow_dispatch(REPO, "codeql.yml", ref="main", client=client)


# --- stdlib-only / one-line import ---------------------------------------------------------

def test_runs_with_python_dash_s_and_imports_in_one_line():
    help_run = run_cli(SCRIPTS / "tools/gh_ops.py", "--help", python_options=("-S",))
    assert help_run.returncode == 0 and "pr-merge" in help_run.stdout and "issue-comments" not in help_run.stdout
    one_line = run_command(Command([sys.executable, "-S", "-c", "from gh_ops import pr_merge, pr_create; print('ok')"]),
                           cwd=SCRIPTS / "tools")
    assert one_line.stdout.strip() == "ok", one_line.stderr


# --- sync-main (git) ------------------------------------------------------------------------

def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path, monkeypatch):
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(key, value)
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    git(tmp_path, "clone", str(remote), str(work))
    (work / "a.txt").write_text("base\n", encoding="utf-8")
    git(work, "add", "a.txt"); git(work, "commit", "-m", "base"); git(work, "push", "origin", "HEAD:main")
    git(work, "checkout", "-b", "feature")
    (work / "b.txt").write_text("feature\n", encoding="utf-8")
    git(work, "add", "b.txt"); git(work, "commit", "-m", "feature"); git(work, "push", "-u", "origin", "feature")
    return remote, work


def advance_main(remote, tmp_path, filename, text):
    other = tmp_path / f"other-{filename}"
    git(tmp_path, "clone", "-b", "main", str(remote), str(other))
    (other / filename).write_text(text, encoding="utf-8")
    git(other, "add", filename); git(other, "commit", "-m", f"main {filename}"); git(other, "push", "origin", "main")


def test_sync_main_dry_run_then_merge(repos, tmp_path):
    remote, work = repos
    advance_main(remote, tmp_path, "c.txt", "main\n")
    assert gh_ops.sync_main(cwd=str(work)) == {"ok": True, "branch": "feature", "behind": 1, "merged": False, "dry_run": True}
    result = gh_ops.sync_main(cwd=str(work), write=True, push=True)
    assert result["merged"] is True and result["pushed"] is True
    assert git(work, "rev-parse", "HEAD") == git(work, "rev-parse", "origin/feature")
    assert (work / "c.txt").exists()


def test_sync_main_conflict_aborts_cleanly(repos, tmp_path):
    remote, work = repos
    advance_main(remote, tmp_path, "b.txt", "conflicting\n")
    result = gh_ops.sync_main(cwd=str(work), write=True)
    assert result["ok"] is False and result["conflicts"] == ["b.txt"]
    assert git(work, "status", "--porcelain") == ""
    assert (work / "b.txt").read_text(encoding="utf-8") == "feature\n"


def test_sync_main_refuses_diverged_local_or_dirty_tree(repos):
    _, work = repos
    (work / "b.txt").write_text("dirty\n", encoding="utf-8")
    assert gh_ops.sync_main(cwd=str(work), write=True)["reason"] == "working tree has uncommitted changes"
    git(work, "commit", "-am", "local only")
    assert "differs from origin/feature" in gh_ops.sync_main(cwd=str(work), write=True)["reason"]


# --- pr-body-set ------------------------------------------------------------------

def test_pr_body_set_unchanged_is_ok_without_any_write():
    client, stub = client_for({("GET", "/repos/octo/demo/pulls/11"): reply({"body": "same text"})})
    result = gh_ops.pr_body_set(REPO, 11, new="same text", write=True, client=client)
    assert result == {"ok": True, "changed": False, "old_chars": 9, "new_chars": 9,
                      "lines_differ": 0, "reason": "unchanged"}
    assert stub.methods == ["GET"]


def test_pr_body_set_dry_run_reports_sizes_and_line_diff_without_writing():
    client, stub = client_for({("GET", "/repos/octo/demo/pulls/11"): reply({"body": "a\nb\nc"})})
    result = gh_ops.pr_body_set(REPO, 11, new="a\nx\nc", client=client)
    assert result == {"ok": True, "dry_run": True, "changed": False, "old_chars": 5, "new_chars": 5,
                      "lines_differ": 1}
    assert stub.methods == ["GET"]


def test_pr_body_set_write_then_verify():
    client, stub = client_for(body_routes("a\nb\nc", after="a\nx\nc"))
    result = gh_ops.pr_body_set(REPO, 11, new="a\nx\nc", write=True, client=client)
    assert result["ok"] is True and result["verified"] is True and result["lines_differ"] == 1
    assert stub.methods == ["GET", "PATCH", "GET"]
    assert stub.calls[1] == {**stub.calls[1], "method": "PATCH", "body": {"body": "a\nx\nc"}}


def test_pr_body_set_write_reports_unverified_when_body_does_not_match():
    client, stub = client_for(body_routes("old", after="something else"))
    result = gh_ops.pr_body_set(REPO, 11, new="new", write=True, client=client)
    assert result["ok"] is False and result["verified"] is False
    assert "does not match" in result["reason"]


def test_pr_body_set_cli_file_flag_ignores_one_trailing_newline(tmp_path, capsys):
    body_file = tmp_path / "body.md"
    body_file.write_text("hello\n", encoding="utf-8")
    client, stub = client_for({("GET", "/repos/octo/demo/pulls/11"): reply({"body": "hello"})})
    code = gh_ops.main(["pr-body-set", REPO, "11", "--file", str(body_file)], client=client)
    assert code == 0 and stub.methods == ["GET"]
    assert capsys.readouterr().out.strip() == "OK pr-body-set (applied): unchanged"


# --- pr-edit --------------------------------------------------------------------

def edit_routes(before, after=None):
    gets = [reply(before)] + ([reply(after)] if after is not None else [])
    return {
        ("GET", "/repos/octo/demo/pulls/11"): gets,
        ("PATCH", "/repos/octo/demo/pulls/11"): reply(after or {}),
    }


def test_pr_edit_requires_at_least_one_field():
    client, _ = client_for(edit_routes(pr_payload()))
    with pytest.raises(gh_ops.GhOpsError, match="at least one"):
        gh_ops.pr_edit(REPO, 11, client=client)


def test_pr_edit_rejects_an_invalid_state():
    client, _ = client_for(edit_routes(pr_payload()))
    with pytest.raises(gh_ops.GhOpsError, match="--state"):
        gh_ops.pr_edit(REPO, 11, state="merged", client=client)


def test_pr_edit_cli_missing_fields_is_exit_2(capsys):
    client, stub = client_for(edit_routes(pr_payload()))
    code = gh_ops.main(["pr-edit", REPO, "11"], client=client)
    assert code == 2 and stub.methods == []
    assert "at least one" in capsys.readouterr().err


def test_pr_edit_dry_run_reports_current_to_new_and_never_writes():
    client, stub = client_for(edit_routes(pr_payload(title="Old title")))
    result = gh_ops.pr_edit(REPO, 11, title="New title", base="develop", client=client)
    assert result == {"ok": True, "dry_run": True, "changed": False,
                      "fields": {"title": {"from": "Old title", "to": "New title"},
                                 "base": {"from": "main", "to": "develop"}},
                      "status": "planned", "mutation_status": "not_attempted", "verification_status": "not_attempted"}
    assert stub.methods == ["GET"]


def test_pr_edit_write_patches_only_given_fields_and_verifies():
    client, stub = client_for(edit_routes(pr_payload(title="Old"), after=pr_payload(title="New")))
    result = gh_ops.pr_edit(REPO, 11, title="New", write=True, client=client)
    assert result["ok"] is True and result["verified"] is True
    assert result["fields"] == {"title": {"from": "Old", "to": "New"}}
    assert stub.methods == ["GET", "PATCH", "GET"]
    assert stub.calls[1]["body"] == {"title": "New"}


def test_pr_edit_write_reports_unverified_on_mismatch():
    client, stub = client_for(edit_routes(pr_payload(state="open"), after=pr_payload(state="open")))
    result = gh_ops.pr_edit(REPO, 11, state="closed", write=True, client=client)
    assert result["ok"] is False and result["verified"] is False
    assert "do not match" in result["reason"]


# --- file-put -------------------------------------------------------------------

def contents_routes(existing=None, default_branch="main", commit_sha="c0mm1t"):
    routes = {("GET", "/repos/octo/demo"): reply({"default_branch": default_branch})}
    if existing is None:
        routes[("GET", "/repos/octo/demo/contents/docs/x.md")] = reply({"message": "Not Found"}, status=404)
    else:
        encoded = base64.b64encode(existing).decode("ascii")
        routes[("GET", "/repos/octo/demo/contents/docs/x.md")] = reply({"sha": "abc123", "content": encoded})
    routes[("PUT", "/repos/octo/demo/contents/docs/x.md")] = reply(
        {"content": {"sha": "newblob"}, "commit": {"sha": commit_sha}}, status=201)
    return routes


def test_file_put_refuses_default_branch_without_override():
    client, stub = client_for(contents_routes(existing=b"old"))
    result = gh_ops.file_put(REPO, "docs/x.md", content=b"new", branch="main", message="m",
                             write=True, client=client)
    assert result["ok"] is False and "default branch" in result["reason"]
    assert stub.methods == ["GET"]


def test_file_put_allows_default_branch_with_override():
    client, stub = client_for(contents_routes(existing=b"old"))
    result = gh_ops.file_put(REPO, "docs/x.md", content=b"new", branch="main", message="m",
                             allow_default_branch=True, client=client)
    assert result["ok"] is True and result["dry_run"] is True and result["action"] == "update"
    assert set(stub.methods) == {"GET"} and "PUT" not in stub.methods


def test_file_put_unchanged_content_is_ok_without_any_write():
    client, stub = client_for(contents_routes(existing=b"same bytes"))
    result = gh_ops.file_put(REPO, "docs/x.md", content=b"same bytes", branch="feature", message="m",
                             write=True, client=client)
    assert result == {"ok": True, "changed": False, "action": "update", "path": "docs/x.md",
                      "branch": "feature", "local_size": 10, "sha": "abc123", "reason": "unchanged"}
    assert set(stub.methods) == {"GET"}


def test_file_put_dry_run_reports_create_when_absent_and_never_writes():
    client, stub = client_for(contents_routes(existing=None))
    result = gh_ops.file_put(REPO, "docs/x.md", content=b"new file", branch="feature", message="m", client=client)
    assert result == {"ok": True, "dry_run": True, "changed": False, "action": "create", "path": "docs/x.md",
                      "branch": "feature", "local_size": 8, "sha": None}
    assert "PUT" not in stub.methods


def test_file_put_write_sends_base64_and_returns_commit_sha():
    client, stub = client_for(contents_routes(existing=b"old bytes"))
    result = gh_ops.file_put(REPO, "docs/x.md", content=b"new bytes", branch="feature", message="update x",
                             write=True, client=client)
    assert result["ok"] is True and result["commit_sha"] == "c0mm1t" and result["action"] == "update"
    put = [call for call in stub.calls if call["method"] == "PUT"][0]
    assert put["body"] == {"message": "update x", "content": base64.b64encode(b"new bytes").decode("ascii"),
                           "branch": "feature", "sha": "abc123"}


def test_file_put_create_omits_sha_from_the_put_body():
    client, stub = client_for(contents_routes(existing=None))
    result = gh_ops.file_put(REPO, "docs/x.md", content=b"x", branch="feature", message="m",
                             write=True, client=client)
    assert result["ok"] is True and result["action"] == "create"
    put = [call for call in stub.calls if call["method"] == "PUT"][0]
    assert "sha" not in put["body"]


def test_file_put_cli_reads_local_file_via_from_flag(tmp_path):
    local = tmp_path / "local.md"
    local.write_bytes(b"hello world")
    client, stub = client_for(contents_routes(existing=None))
    code = gh_ops.main(["file-put", REPO, "docs/x.md", "--from", str(local), "--branch", "feature",
                        "--message", "add x"], client=client)
    assert code == 0 and "PUT" not in stub.methods


# --- url (pure string building; no network) -----------------------------------------

def test_url_pr_default_and_tabs():
    assert gh_ops.url_pr(REPO, 11) == {"ok": True, "web": "https://github.com/octo/demo/pull/11",
                                       "api": "https://api.github.com/repos/octo/demo/pulls/11"}
    assert gh_ops.url_pr(REPO, 11, tab="files") == {
        "ok": True, "web": "https://github.com/octo/demo/pull/11/files",
        "api": "https://api.github.com/repos/octo/demo/pulls/11/files"}
    assert gh_ops.url_pr(REPO, 11, tab="commits") == {
        "ok": True, "web": "https://github.com/octo/demo/pull/11/commits",
        "api": "https://api.github.com/repos/octo/demo/pulls/11/commits"}
    assert gh_ops.url_pr(REPO, 11, tab="checks") == {
        "ok": True, "web": "https://github.com/octo/demo/pull/11/checks", "api": None}


def test_url_pr_rejects_an_unknown_tab():
    with pytest.raises(gh_ops.GhOpsError, match="--tab"):
        gh_ops.url_pr(REPO, 11, tab="conversation")


def test_url_compare_quotes_slashes_and_spaces_but_keeps_them_in_path():
    assert gh_ops.url_compare(REPO, "main", "feature/my branch") == {
        "ok": True, "web": "https://github.com/octo/demo/compare/main...feature/my%20branch",
        "api": "https://api.github.com/repos/octo/demo/compare/main...feature/my%20branch"}


def test_url_blame_quotes_unicode_path_and_adds_line_anchor():
    result = gh_ops.url_blame(REPO, "main", "docs/café notes.md", line=42)
    assert result == {"ok": True, "api": None,
                      "web": "https://github.com/octo/demo/blame/main/docs/caf%C3%A9%20notes.md#L42"}


def test_url_blame_without_line_has_no_anchor():
    assert gh_ops.url_blame(REPO, "main", "a.py") == {
        "ok": True, "web": "https://github.com/octo/demo/blame/main/a.py", "api": None}


def test_url_history_web_path_and_api_query_string():
    result = gh_ops.url_history(REPO, "v1.0", "src/a b.py")
    assert result == {"ok": True, "web": "https://github.com/octo/demo/commits/v1.0/src/a%20b.py",
                      "api": "https://api.github.com/repos/octo/demo/commits?sha=v1.0&path=src%2Fa+b.py"}


def test_url_runs_plain_and_filtered():
    assert gh_ops.url_runs(REPO) == {"ok": True, "web": "https://github.com/octo/demo/actions",
                                     "api": "https://api.github.com/repos/octo/demo/actions/runs"}
    result = gh_ops.url_runs(REPO, workflow="ci.yml", branch="main", event="push", status="success")
    assert result == {
        "ok": True,
        "web": "https://github.com/octo/demo/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush+is%3Asuccess",
        "api": "https://api.github.com/repos/octo/demo/actions/workflows/ci.yml/runs"
               "?branch=main&event=push&status=success",
    }


def test_url_search_types_and_unicode_query():
    assert gh_ops.url_search("café config", kind="code") == {
        "ok": True, "web": "https://github.com/search?q=caf%C3%A9+config&type=code",
        "api": "https://api.github.com/search/code?q=caf%C3%A9+config"}
    prs = gh_ops.url_search("is:open", kind="pullrequests")
    assert prs == {"ok": True, "web": "https://github.com/search?q=is%3Apr+is%3Aopen&type=issues",
                   "api": "https://api.github.com/search/issues?q=is%3Apr+is%3Aopen"}
    issues = gh_ops.url_search("bug", kind="issues")
    assert issues == {"ok": True, "web": "https://github.com/search?q=is%3Aissue+bug&type=issues",
                      "api": "https://api.github.com/search/issues?q=is%3Aissue+bug"}


def test_url_search_rejects_an_unknown_type():
    with pytest.raises(gh_ops.GhOpsError, match="--type"):
        gh_ops.url_search("x", kind="wat")


def test_url_raw_quotes_unicode_and_keeps_slashes():
    assert gh_ops.url_raw(REPO, "main", "docs/café/a b.md") == {
        "ok": True, "web": "https://raw.githubusercontent.com/octo/demo/main/docs/caf%C3%A9/a%20b.md",
        "api": "https://api.github.com/repos/octo/demo/contents/docs/caf%C3%A9/a%20b.md?ref=main"}


def test_url_cli_prints_web_then_api_line(capsys):
    assert gh_ops.main(["url", "pr", REPO, "11", "--tab", "files"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "https://github.com/octo/demo/pull/11/files",
        "api: https://api.github.com/repos/octo/demo/pulls/11/files",
    ]


def test_url_cli_omits_api_line_when_none_exists(capsys):
    assert gh_ops.main(["url", "blame", REPO, "main", "a.py"]) == 0
    assert capsys.readouterr().out.strip() == "https://github.com/octo/demo/blame/main/a.py"


def test_url_cli_needs_no_client_or_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert gh_ops.main(["url", "raw", REPO, "main", "a.py"]) == 0


# --- REST pagination guard ----------------------------------------------------


@pytest.mark.parametrize("link,error", [
    ('<https://evil.example/items>; rel="next"', "outside the API host"),
    (f'<https://api.github.com/repos/{REPO}/issues?page=2>; rel="next"', "repeated pagination")])
def test_all_items_rejects_unsafe_or_cyclic_pagination(link, error):
    client, _ = client_for({("GET", f"/repos/{REPO}/issues"): reply([], link=link)})
    with pytest.raises(gh_ops.GhOpsError, match=error):
        list(gh_ops._all_items(client, f"/repos/{REPO}/issues"))


@pytest.mark.parametrize('case', ['limit', 'cycle', 'missing', 'changed'])
def test_incomplete_check_pagination_never_allows_merge(case):
    path = f"/repos/octo/demo/commits/{HEAD}/check-runs"
    def page(parts, body):
        n = int(urllib.parse.parse_qs(parts.query).get('page', ['1'])[0])
        total = 51 if case == 'limit' else 2
        if case == 'changed' and n == 2:
            total = 3
        next_page = 2 if case == 'cycle' else n + 1
        link = f'<https://api.github.com{path}?page={next_page}>; rel="next"'
        if case == 'missing' or (case == 'changed' and n == 2):
            link = None
        return reply({'total_count': total, 'check_runs': [check_run(str(n), run_id=n)]}, link=link)
    routes = merge_routes()
    routes[('GET', path)] = page
    client, stub = client_for(routes)
    with pytest.raises(gh_ops.GhOpsError, match='incomplete response'):
        gh_ops.pr_merge(REPO, 11, sha=HEAD, write=True, client=client)
    assert 'PUT' not in stub.methods


def test_last_check_page_failure_prevents_merge():
    path = f"/repos/octo/demo/commits/{HEAD}/check-runs"
    routes = merge_routes()
    routes[('GET', path)] = [
        reply({'total_count': 2, 'check_runs': [check_run('good')]},
              link=f'<https://api.github.com{path}?page=2>; rel="next"'),
        reply({'total_count': 2, 'check_runs': [check_run('bad', 'failure', run_id=2)]})]
    client, stub = client_for(routes)
    result = gh_ops.pr_merge(REPO, 11, sha=HEAD, write=True, client=client)
    assert not result['ok']
    assert 'PUT' not in stub.methods


# --- pr-merge --ignore -------------------------------------------------------------------

def test_pr_merge_ignore_drops_failing_review_bot():
    runs = [check_run(f"c{i}", run_id=i) for i in range(5)] + [check_run("copilot-pull-request-reviewer", "failure", run_id=9)]
    client, stub = client_for(merge_routes(runs=runs))
    blocked = gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", min_checks=5, write=True, client=client)
    assert blocked["ok"] is False and "PUT" not in stub.methods
    result = gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", min_checks=5, ignore=r"(?i)copilot", write=True, client=client)
    assert result["ok"] is True and result["merged"] is True
    assert result["checks"]["ignored"] == [{"name": "copilot-pull-request-reviewer", "conclusion": "failure"}]


def test_pr_merge_ignore_never_counts_ignored_checks_toward_min():
    runs = [check_run("c0", run_id=0), check_run("Copilot", run_id=1)]
    client, stub = client_for(merge_routes(runs=runs))
    result = gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", min_checks=2, ignore=r"(?i)copilot", write=True, client=client)
    assert result["ok"] is False and "only 1 check run(s)" in result["failures"][0]
    assert "PUT" not in stub.methods


def test_pr_merge_cli_ignores_copilot_by_default_and_rejects_bad_regex(capsys, monkeypatch):
    monkeypatch.delenv("GH_OPS_MERGE_METHOD", raising=False)
    monkeypatch.delenv("GH_OPS_MERGE_POLICY_FILE", raising=False)
    runs = [check_run(f"c{i}", run_id=i) for i in range(5)] + [check_run("copilot-pull-request-reviewer", "failure", run_id=9)]
    client, _ = client_for(merge_routes(runs=runs))
    assert gh_ops.main(["pr-merge", REPO, "11", "--sha", "ecfd0ba", "--min-checks", "5"], client=client) == 0
    client, _ = client_for(merge_routes(runs=runs))
    assert gh_ops.main(["pr-merge", REPO, "11", "--sha", "ecfd0ba", "--min-checks", "5", "--ignore", ""], client=client) != 0
    with pytest.raises(gh_ops.GhOpsError):
        gh_ops.pr_merge(REPO, 11, sha="ecfd0ba", ignore="(", client=client)


# --- pr-merge method policy and merge-commit parents ---------------------------------------

EXAMPLE = "example-owner/example-repo"
MERGE_SHA = "b" * 40
BASE_SHA = "c" * 40


def example_merge_routes(pr=None, commits=(HEAD,), runs=None, merge_reply=None, commit_reply=None):
    prefix = "/repos/example-owner/example-repo"
    routes = {
        ("GET", f"{prefix}/pulls/11"): reply(pr or pr_payload()),
        ("GET", f"{prefix}/pulls/11/commits"): reply([{"sha": sha} for sha in commits]),
        ("GET", f"{prefix}/commits/{HEAD}/check-runs"): reply(
            {"check_runs": runs if runs is not None else [check_run(f"c{i}", run_id=i) for i in range(5)]}),
        ("PUT", f"{prefix}/pulls/11/merge"): merge_reply or reply({"merged": True, "sha": MERGE_SHA}),
    }
    if commit_reply is not None:
        routes[("GET", f"{prefix}/commits/{MERGE_SHA}")] = commit_reply
    return routes


def _policy(tmp_path, payload, name="policy.json"):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _resolve(repo=EXAMPLE, method=None, policy_file=None, env=None):
    return gh_ops.resolve_merge_method(repo, method=method, policy_file=policy_file, environ=env or {})


@pytest.fixture
def clean_merge_env(monkeypatch):
    monkeypatch.delenv("GH_OPS_MERGE_METHOD", raising=False)
    monkeypatch.delenv("GH_OPS_MERGE_POLICY_FILE", raising=False)


def _cli(args, extra=None):
    env = {key: value for key, value in os.environ.items()
           if key not in ("GH_OPS_MERGE_METHOD", "GH_OPS_MERGE_POLICY_FILE", "GITHUB_TOKEN", "GH_TOKEN")}
    env.update(extra or {})
    return run_cli(SCRIPTS / "tools/gh_ops.py", *args, python_options=("-S",), cwd=SCRIPTS, env=env, timeout=20)


def test_merge_method_precedence(tmp_path):
    cases = [
        ("merge", {EXAMPLE: "squash"}, "rebase", "merge", "cli"),
        ("  squash ", {EXAMPLE: "merge"}, "rebase", "squash", "cli"),
        (None, {EXAMPLE: "rebase"}, "merge", "rebase", "policy"),
        (None, {"example-owner/other-repo": "merge"}, "rebase", "rebase", "env"),
        (None, {}, "  merge ", "merge", "env"),
        (None, {}, "   ", "squash", "default"),
        (None, {}, None, "squash", "default"),
        ("", {}, "merge", "merge", "env"),
        ("\n", {EXAMPLE: "squash"}, None, "squash", "policy"),
        (None, {EXAMPLE: "squash"}, None, "squash", "policy"),
        (None, {"Example-Owner/Example-Repo": "merge"}, None, "squash", "default"),
    ]
    for method, policy, env_method, expect, source in cases:
        environ = {}
        if env_method is not None:
            environ["GH_OPS_MERGE_METHOD"] = env_method
        policy_file = str(_policy(tmp_path, policy)) if policy else None
        assert _resolve(method=method, policy_file=policy_file, env=environ) == {"method": expect, "source": source}


def test_explicit_method_ignores_env_policy_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    assert _resolve(method="merge", env={"GH_OPS_MERGE_POLICY_FILE": str(bad), "GH_OPS_MERGE_METHOD": "rebase"}) == {
        "method": "merge", "source": "cli"}
    with pytest.raises(gh_ops.GhOpsError, match="JSON object"):
        _resolve(method="merge", policy_file=str(bad), env={})


def test_policy_file_flag_beats_env_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    good = _policy(tmp_path, {EXAMPLE: "rebase"})
    environ = {"GH_OPS_MERGE_POLICY_FILE": str(bad), "GH_OPS_MERGE_METHOD": "squash"}
    assert _resolve(policy_file=f"  {good}  ", env=environ) == {"method": "rebase", "source": "policy"}


def test_env_policy_file_blank_is_unset_and_whitespace_method_is_unset():
    assert _resolve(env={"GH_OPS_MERGE_POLICY_FILE": "  ", "GH_OPS_MERGE_METHOD": "\t"}) == {
        "method": "squash", "source": "default"}


def test_blank_explicit_method_still_reads_env_policy(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("null", encoding="utf-8")
    with pytest.raises(gh_ops.GhOpsError, match="JSON object"):
        _resolve(method="   ", env={"GH_OPS_MERGE_POLICY_FILE": str(bad)})


def test_merge_policy_rejects_non_objects_and_unknown_values(tmp_path):
    for text in ("[]", '"merge"', "1", "null", "true", "false"):
        path = tmp_path / "policy.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(gh_ops.GhOpsError, match="JSON object") as exc:
            gh_ops._load_merge_policy(str(path))
        assert "\n" not in str(exc.value)
    for value in ("fast-forward", "Merge", " merge ", None, 1, True, ["merge"]):
        path = _policy(tmp_path, {EXAMPLE: value})
        with pytest.raises(gh_ops.GhOpsError, match=f"merge policy value for {EXAMPLE} must be merge, squash, or rebase") as exc:
            gh_ops._load_merge_policy(str(path))
        assert "\n" not in str(exc.value)
    mixed = _policy(tmp_path, {EXAMPLE: "merge", "example-owner/other-repo": "nope"})
    with pytest.raises(gh_ops.GhOpsError, match="example-owner/other-repo"):
        gh_ops._load_merge_policy(str(mixed))


def test_merge_policy_rejects_bad_keys_bad_files_and_types(tmp_path):
    for key in ("not a repo", "example-owner", "/example-repo", "example-owner/example-repo/extra", ""):
        with pytest.raises(gh_ops.GhOpsError, match="merge policy key must look like OWNER/REPO"):
            gh_ops._validate_merge_policy({key: "merge"})
    with pytest.raises(gh_ops.GhOpsError, match="merge policy key must look like OWNER/REPO"):
        gh_ops._validate_merge_policy({1: "merge"})
    with pytest.raises(gh_ops.GhOpsError, match="repository must look like"):
        _resolve("not a repo", policy_file=str(_policy(tmp_path, [])))
    missing = tmp_path / "missing.json"
    with pytest.raises(gh_ops.GhOpsError, match="merge policy file:") as exc:
        gh_ops._load_merge_policy(str(missing))
    assert "\n" not in str(exc.value)
    with pytest.raises(gh_ops.GhOpsError, match="merge policy file:") as exc:
        gh_ops._load_merge_policy(str(tmp_path))
    assert "\n" not in str(exc.value)
    broken = tmp_path / "broken.json"
    broken.write_bytes(b"\xff")
    with pytest.raises(gh_ops.GhOpsError, match="not valid UTF-8"):
        gh_ops._load_merge_policy(str(broken))
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(gh_ops.GhOpsError, match="not valid JSON") as exc:
        gh_ops._load_merge_policy(str(invalid))
    assert "\n" not in str(exc.value)
    with pytest.raises(gh_ops.GhOpsError, match="--method must be a string"):
        _resolve(method=1)
    with pytest.raises(gh_ops.GhOpsError, match="--method must be one of"):
        _resolve(method="fast-forward")
    with pytest.raises(gh_ops.GhOpsError, match="GH_OPS_MERGE_METHOD must be a string"):
        _resolve(env={"GH_OPS_MERGE_METHOD": 1})
    with pytest.raises(gh_ops.GhOpsError, match="GH_OPS_MERGE_METHOD must be one of"):
        _resolve(env={"GH_OPS_MERGE_METHOD": " fast-forward "})
    with pytest.raises(gh_ops.GhOpsError, match="--policy-file must be a string"):
        _resolve(policy_file=1)
    with pytest.raises(gh_ops.GhOpsError, match="merge policy file path is empty"):
        _resolve(policy_file="  ")
    with pytest.raises(gh_ops.GhOpsError, match="GH_OPS_MERGE_POLICY_FILE must be a string"):
        _resolve(env={"GH_OPS_MERGE_POLICY_FILE": 1})


def test_parent_gate_accepts_only_head_as_second_parent():
    url = "https://github.com/example-owner/example-repo/commit/" + MERGE_SHA
    good = {"html_url": url, "parents": [{"sha": BASE_SHA}, {"sha": HEAD.upper()}]}
    assert gh_ops.merge_commit_parent_gate(good, HEAD) == {
        "ok": True, "reason": None, "parent_count": 2, "parents": [BASE_SHA, HEAD], "html_url": url}
    assert gh_ops.merge_commit_parent_gate(good, HEAD.upper())["ok"] is True
    bare = {"parents": [{"sha": BASE_SHA}, {"sha": HEAD}]}
    assert gh_ops.merge_commit_parent_gate(bare, HEAD)["ok"] is True
    assert gh_ops.merge_commit_parent_gate(bare, HEAD)["html_url"] is None
    swapped = {"parents": [{"sha": HEAD}, {"sha": BASE_SHA}], "html_url": url}
    refused = gh_ops.merge_commit_parent_gate(swapped, HEAD)
    assert refused["ok"] is False and BASE_SHA in refused["reason"] and refused["parent_count"] == 2
    three = {"parents": [{"sha": BASE_SHA}, {"sha": HEAD}, {"sha": "d" * 40}], "html_url": ""}
    assert gh_ops.merge_commit_parent_gate(three, HEAD)["parent_count"] == 3
    assert gh_ops.merge_commit_parent_gate(three, HEAD)["html_url"] is None
    none = gh_ops.merge_commit_parent_gate({"parents": []}, HEAD)
    assert none["ok"] is False and "(none)" in none["reason"] and none["parents"] == []
    one = gh_ops.merge_commit_parent_gate({"parents": [{"sha": HEAD}], "html_url": 7}, HEAD)
    assert one["parent_count"] == 1 and one["html_url"] is None and HEAD in one["reason"]
    missing_array = gh_ops.merge_commit_parent_gate({"html_url": url, "parents": "no"}, HEAD)
    assert missing_array["ok"] is False and missing_array["html_url"] == url and missing_array["parents"] is None
    assert gh_ops.merge_commit_parent_gate(["not", "a", "commit"], HEAD)["reason"] == "merge commit response was not an object"
    partial = gh_ops.merge_commit_parent_gate({"parents": [{"sha": BASE_SHA}, "nope"], "html_url": url}, HEAD)
    assert partial["parents"] == [BASE_SHA] and partial["parent_count"] == 2 and "missing sha" in partial["reason"]
    empty_sha = gh_ops.merge_commit_parent_gate({"parents": [{"sha": ""}]}, HEAD)
    assert "missing sha" in empty_sha["reason"] and empty_sha["parents"] == []
    no_sha = gh_ops.merge_commit_parent_gate({"parents": [{}]}, HEAD)
    assert "missing sha" in no_sha["reason"]


def test_pr_merge_rejects_unknown_method_and_records_title():
    client, stub = client_for({})
    with pytest.raises(gh_ops.GhOpsError, match="--method must be one of"):
        gh_ops.pr_merge(EXAMPLE, 11, sha="abcd", method="fast-forward", client=client)
    assert stub.calls == []
    client, stub = client_for(example_merge_routes())
    result = gh_ops.pr_merge(EXAMPLE, 11, sha="ecfd0ba", min_checks=5, method="merge", title="Merge title",
                             message="body", client=client)
    assert result["would_merge"] == {"sha": HEAD, "merge_method": "merge", "commit_title": "Merge title",
                                     "commit_message": "body"}
    assert "PUT" not in stub.methods
    generic = gh_ops._render("file-put", {"ok": True, "dry_run": True, "failures": []})
    assert generic == "OK file-put (dry run)"
    failed = gh_ops._render("file-put", {"ok": False, "reason": "nope"})
    assert failed == "NG file-put (applied): nope"


def test_require_merge_commit_rejects_other_methods_before_http():
    client, stub = client_for({})
    with pytest.raises(gh_ops.GhOpsError, match="resolved rebase from cli"):
        gh_ops.pr_merge(EXAMPLE, 11, sha="abcd", method="rebase", require_merge_commit=True, client=client)
    with pytest.raises(gh_ops.GhOpsError, match="resolved squash from default"):
        gh_ops.pr_merge(EXAMPLE, 11, sha="abcd", require_merge_commit=True, client=client)
    with pytest.raises(gh_ops.GhOpsError, match="resolved squash from env"):
        gh_ops.pr_merge(EXAMPLE, 11, sha="abcd", method_source="env", require_merge_commit=True, client=client)
    with pytest.raises(gh_ops.GhOpsError, match="must be a boolean"):
        gh_ops.pr_merge(EXAMPLE, 11, sha="abcd", method="merge", require_merge_commit="yes", client=client)
    with pytest.raises(gh_ops.GhOpsError, match="--min-checks"):
        gh_ops.pr_merge(EXAMPLE, 11, sha="abcd", method="merge", require_merge_commit=True, min_checks=0, client=client)
    assert stub.calls == []


def test_require_merge_commit_dry_run_does_not_get_or_put(clean_merge_env):
    client, stub = client_for(example_merge_routes())
    result = gh_ops.pr_merge(EXAMPLE, 11, sha="ecfd0ba", min_checks=5, method="merge", method_source="policy",
                             require_merge_commit=True, client=client)
    assert result["ok"] is True and result["dry_run"] is True
    assert result["would_merge"]["merge_method"] == "merge"
    assert result["merge_method_source"] == "policy"
    assert "parent_count" not in result and "PUT" not in stub.methods and stub.methods == ["GET", "GET", "GET"]
    text = gh_ops._render("pr-merge", result)
    assert text == "OK pr-merge (dry run) method=merge source=policy"


def test_verified_merge_commit_reports_parents_and_url():
    url = "https://github.com/example-owner/example-repo/commit/" + MERGE_SHA
    commit = reply({"sha": MERGE_SHA, "html_url": url, "parents": [{"sha": BASE_SHA}, {"sha": HEAD.upper()}]})
    client, stub = client_for(example_merge_routes(commit_reply=commit))
    result = gh_ops.pr_merge(EXAMPLE, 11, sha=HEAD, min_checks=5, method="merge", method_source="cli",
                             require_merge_commit=True, write=True, client=client)
    assert result["ok"] is True and result["merged"] is True
    assert result["merge_sha"] == MERGE_SHA
    assert result["parent_count"] == 2 and result["parents"] == [BASE_SHA, HEAD] and result["html_url"] == url
    assert [call["method"] for call in stub.calls].count("PUT") == 1
    assert stub.calls[-1]["path"] == f"/repos/{EXAMPLE}/commits/{MERGE_SHA}"
    text = gh_ops._render("pr-merge", result)
    assert text == (f"OK pr-merge (applied) method=merge source=cli merge_sha={MERGE_SHA} "
                    f"parent_count=2 parents={BASE_SHA},{HEAD} html_url={url}")


def _assert_merge_commit_failure(commit, needle):
    client, stub = client_for(example_merge_routes(commit_reply=reply(commit)))
    result = gh_ops.pr_merge(EXAMPLE, 11, sha=HEAD, min_checks=5, method="merge", require_merge_commit=True,
                             write=True, client=client)
    assert result["ok"] is False and result["merged"] is True
    assert needle in result["reason"] and needle in result["failures"][0]
    assert stub.methods.count("PUT") == 1 and stub.methods.count("GET") == 4
    rendered = gh_ops._render("pr-merge", result)
    assert rendered.startswith("NG pr-merge (applied) method=merge source=cli") and needle in rendered


@pytest.mark.parametrize("commit,needle", [
    ({"parents": [{"sha": BASE_SHA}], "html_url": "https://example.test/c"}, "got 1"),
    ({"parents": [{"sha": BASE_SHA}, {"sha": HEAD}, {"sha": "d" * 40}]}, "got 3"),
    ({"parents": [{"sha": HEAD}, {"sha": BASE_SHA}], "html_url": "https://example.test/c"}, BASE_SHA),
    ({"parents": []}, "(none)"),
    ({"parents": [{"sha": BASE_SHA}, {"sha": ""}]}, "missing sha"),
    ({"html_url": "https://example.test/c"}, "parents array"),
    (["nope"], "not an object"),
])
def test_merge_commit_shapes_fail(commit, needle):
    _assert_merge_commit_failure(commit, needle)


def test_merge_without_sha_does_not_get_commit():
    for payload in ({"merged": True}, {"merged": True, "sha": ""}, {"merged": True, "sha": 12}):
        client, stub = client_for(example_merge_routes(merge_reply=reply(payload)))
        result = gh_ops.pr_merge(EXAMPLE, 11, sha=HEAD, min_checks=5, method="merge", require_merge_commit=True,
                                 write=True, client=client)
        assert result["ok"] is False and "did not include a commit sha" in result["reason"]
        assert "parent_count" not in result
        assert stub.methods == ["GET", "GET", "GET", "PUT"]


def test_rejected_merge_does_not_fetch_commit_when_required():
    client, stub = client_for(example_merge_routes(merge_reply=reply({"message": "Head branch was modified"}, status=409)))
    result = gh_ops.pr_merge(EXAMPLE, 11, sha=HEAD, min_checks=5, method="merge", require_merge_commit=True,
                             write=True, client=client)
    assert result["ok"] is False and "409" in result["failures"][0]
    assert all(not call["path"].endswith(MERGE_SHA) for call in stub.calls)


def test_write_without_require_still_defaults_to_squash_and_skips_parent_get():
    client, stub = client_for(example_merge_routes())
    result = gh_ops.pr_merge(EXAMPLE, 11, sha=HEAD, min_checks=5, write=True, client=client)
    assert result["ok"] is True and result["merge_method"] == "squash" and result["merge_method_source"] == "default"
    assert "parent_count" not in result
    put = [call for call in stub.calls if call["method"] == "PUT"]
    assert put[0]["body"]["merge_method"] == "squash"
    text = gh_ops._render("pr-merge", result)
    assert text == f"OK pr-merge (applied) method=squash source=default merge_sha={MERGE_SHA}"


def test_blocked_pr_with_require_merge_does_not_put():
    client, stub = client_for(example_merge_routes(pr=pr_payload(mergeable_state="blocked")))
    result = gh_ops.pr_merge(EXAMPLE, 11, sha=HEAD, min_checks=5, method="merge", require_merge_commit=True,
                             write=True, client=client)
    assert result["ok"] is False and "PUT" not in stub.methods
    text = gh_ops._render("pr-merge", result)
    assert text.startswith("NG pr-merge (applied) method=merge source=cli") and "not 'clean'" in text


def test_cli_policy_and_require_merge_commit(tmp_path, capsys, clean_merge_env):
    policy = _policy(tmp_path, {EXAMPLE: "merge", "example-owner/other-repo": "squash"})
    url = "https://github.com/example-owner/example-repo/commit/" + MERGE_SHA
    commit = reply({"sha": MERGE_SHA, "html_url": url, "parents": [{"sha": BASE_SHA}, {"sha": HEAD}]})
    client, stub = client_for(example_merge_routes(commit_reply=commit))
    code = gh_ops.main(["--json", "pr-merge", EXAMPLE, "11", "--sha", HEAD, "--min-checks", "5",
                        "--policy-file", str(policy), "--require-merge-commit", "--write"], client=client)
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["merge_method"] == "merge" and payload["merge_method_source"] == "policy"
    assert payload["parent_count"] == 2 and payload["parents"] == [BASE_SHA, HEAD] and payload["html_url"] == url
    assert stub.calls[-1]["method"] == "GET" and stub.calls[-1]["path"].endswith(MERGE_SHA)
    client, stub = client_for(example_merge_routes())
    code = gh_ops.main(["pr-merge", EXAMPLE, "11", "--sha", HEAD, "--min-checks", "5",
                        "--method", "squash", "--policy-file", str(policy), "--require-merge-commit"], client=client)
    captured = capsys.readouterr()
    assert code == 2 and captured.out == "" and captured.err.count("\n") == 1
    assert "resolved squash from cli" in captured.err and "PUT" not in stub.methods


def test_empty_policy_object_falls_through_to_env(tmp_path):
    path = _policy(tmp_path, {}, name="empty.json")
    assert _resolve(policy_file=str(path), env={"GH_OPS_MERGE_METHOD": "rebase"}) == {
        "method": "rebase", "source": "env"}


def test_cli_subprocess_policy_errors_are_one_line(tmp_path):
    help_run = _cli(["pr-merge", "--help"])
    assert help_run.returncode == 0
    assert "--policy-file" in help_run.stdout and "--require-merge-commit" in help_run.stdout
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    unknown = _policy(tmp_path, {EXAMPLE: "fast-forward"}, name="unknown.json")
    chosen = _policy(tmp_path, {EXAMPLE: "merge"}, name="chosen.json")
    cases = [
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd", "--require-merge-commit"], {},
         "resolved squash from default"),
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd", "--require-merge-commit"],
         {"GH_OPS_MERGE_METHOD": "  rebase "}, "resolved rebase from env"),
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd", "--require-merge-commit"],
         {"GH_OPS_MERGE_METHOD": "   "}, "resolved squash from default"),
        (["pr-merge", EXAMPLE, "11", "--sha", "xyz", "--require-merge-commit"],
         {"GH_OPS_MERGE_METHOD": "merge"}, "SHA must be 4-40"),
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd", "--policy-file", str(unknown), "--require-merge-commit"],
         {"GH_OPS_MERGE_METHOD": "merge"}, f"merge policy value for {EXAMPLE}"),
        (["pr-merge", EXAMPLE, "11", "--sha", "xyz", "--policy-file", str(chosen),
          "--require-merge-commit"], {"GH_OPS_MERGE_METHOD": "squash"}, "SHA must be 4-40"),
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd", "--method", "squash", "--policy-file",
          str(_policy(tmp_path, {EXAMPLE: "merge"})), "--require-merge-commit"], {}, "resolved squash from cli"),
        (["pr-merge", EXAMPLE, "11", "--sha", "xyz", "--method", "merge", "--require-merge-commit"],
         {"GH_OPS_MERGE_POLICY_FILE": str(bad)}, "SHA must be 4-40"),
        (["pr-merge", EXAMPLE, "11", "--sha", "xyz", "--method", "merge", "--policy-file", str(bad)],
         {}, "JSON object"),
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd", "--policy-file", "  "], {}, "path is empty"),
        (["pr-merge", EXAMPLE, "11", "--sha", "abcd"], {"GH_OPS_MERGE_METHOD": "fast-forward"},
         "GH_OPS_MERGE_METHOD must be one of"),
        (["--json-errors", "pr-merge", EXAMPLE, "11", "--sha", "abcd", "--policy-file", str(bad)], {},
         "JSON object"),
    ]
    for args, extra, needle in cases:
        proc = _cli(args, extra)
        assert proc.returncode == 2, (args, proc.stderr, proc.stdout)
        assert needle in proc.stderr
        assert proc.stderr.count("\n") == 1
        assert "\n" not in proc.stderr.strip()
        if args[0] == "--json-errors":
            body = json.loads(proc.stdout)
            assert body["ok"] is False and body["exit_code"] == 2 and needle in body["error"]
        else:
            assert proc.stdout == ""


def test_cli_uses_os_environ_when_resolver_env_is_omitted(monkeypatch, tmp_path, clean_merge_env):
    path = _policy(tmp_path, {EXAMPLE: "merge"}, name="env-policy.json")
    monkeypatch.setenv("GH_OPS_MERGE_POLICY_FILE", f"  {path}  ")
    monkeypatch.setenv("GH_OPS_MERGE_METHOD", "squash")
    assert gh_ops.resolve_merge_method(EXAMPLE) == {"method": "merge", "source": "policy"}
    monkeypatch.delenv("GH_OPS_MERGE_POLICY_FILE")
    monkeypatch.setenv("GH_OPS_MERGE_METHOD", "  rebase ")
    assert gh_ops.resolve_merge_method(EXAMPLE) == {"method": "rebase", "source": "env"}
    monkeypatch.setenv("GH_OPS_MERGE_METHOD", "   ")
    assert gh_ops.resolve_merge_method(EXAMPLE) == {"method": "squash", "source": "default"}


def _branch_routes(state):
    """Routes for branch-delete against octo/demo; state tracks the ref."""
    ref_path = "/repos/octo/demo/git/ref/heads/feat/x"

    def get_ref(parts, body):
        if state["present"]:
            return reply({"ref": "refs/heads/feat/x", "object": {"sha": HEAD, "type": "commit"}})
        return reply({"message": "Not Found"}, status=404)

    def delete_ref(parts, body):
        state["present"] = False
        return reply(None, status=204)

    return {
        ("GET", ref_path): get_ref,
        ("DELETE", "/repos/octo/demo/git/refs/heads/feat/x"): delete_ref,
        ("GET", "/repos/octo/demo"): reply({"default_branch": "main"}),
        ("GET", "/repos/octo/demo/pulls"): reply([]),
        ("GET", "/repos/octo/demo/branches"): lambda parts, body: reply(
            [{"name": "feat/x", "commit": {"sha": HEAD}}] if state["present"] else []),
    }


def test_branch_delete_plan_and_write():
    state = {"present": True}
    client, stub = client_for(_branch_routes(state))
    planned = gh_ops.branch_delete(REPO, "feat/x", client=client)
    assert planned["ok"] and planned["status"] == "would_delete" and planned["tip_sha"] == HEAD
    assert "DELETE" not in stub.methods
    done = gh_ops.branch_delete(REPO, "feat/x", expect_tip_sha=HEAD, write=True, client=client)
    assert done["ok"] and done["status"] == "verified" and done["deleted"] is True
    assert "DELETE" in stub.methods


def test_branch_delete_already_absent_is_idempotent():
    state = {"present": False}
    client, stub = client_for(_branch_routes(state))
    out = gh_ops.branch_delete(REPO, "feat/x", write=True, client=client)
    assert out["ok"] and out["status"] == "already_absent" and out["deleted"] is False
    assert "DELETE" not in stub.methods


def test_branch_delete_refuses_default_branch_and_tip_mismatch():
    routes = _branch_routes({"present": True})
    routes[("GET", "/repos/octo/demo/git/ref/heads/main")] = reply(
        {"ref": "refs/heads/main", "object": {"sha": HEAD, "type": "commit"}})
    client, stub = client_for(routes)
    out = gh_ops.branch_delete(REPO, "main", write=True, client=client)
    assert not out["ok"] and out["status"] == "default_branch"
    out = gh_ops.branch_delete(REPO, "feat/x", expect_tip_sha=OTHER, write=True, client=client)
    assert not out["ok"] and out["status"] == "tip_mismatch"
    assert "DELETE" not in stub.methods


def test_branch_delete_refuses_open_pr_head():
    routes = _branch_routes({"present": True})
    routes[("GET", "/repos/octo/demo/pulls")] = reply([{"number": 7}])
    client, stub = client_for(routes)
    out = gh_ops.branch_delete(REPO, "feat/x", write=True, client=client)
    assert not out["ok"] and out["status"] == "open_pr_head" and out["open_prs"] == [7]
    assert "DELETE" not in stub.methods

@pytest.mark.parametrize(("path", "payload"), [
    ("/repos/octo/demo", {}),
    ("/repos/octo/demo/pulls", [None]),
])
def test_branch_delete_requires_default_and_pr_evidence(path, payload):
    routes = _branch_routes({"present": True})
    routes[("GET", path)] = reply(payload)
    client, stub = client_for(routes)
    with pytest.raises(gh_ops.GhOpsError):
        gh_ops.branch_delete(REPO, "feat/x", write=True, client=client)
    assert "DELETE" not in stub.methods


def test_branch_delete_checks_the_tip_again_before_write():
    routes = _branch_routes({"present": True})
    tips = iter([HEAD, OTHER])
    routes[("GET", "/repos/octo/demo/git/ref/heads/feat/x")] = lambda *_: reply(
        {"ref": "refs/heads/feat/x", "object": {"type": "commit", "sha": next(tips)}})
    client, stub = client_for(routes)
    result = gh_ops.branch_delete(REPO, "feat/x", expect_tip_sha=HEAD, write=True, client=client)
    assert result["status"] == "tip_mismatch"
    assert "DELETE" not in stub.methods


def test_branch_state_delegates_to_gh_identity_branch_ref(monkeypatch):
    seen = {}

    def fake_branch_ref(repository, branch, **kwargs):
        seen["args"] = (repository, branch)
        return {"exists": True, "sha": HEAD}

    monkeypatch.setattr(gh_identity, "branch_ref", fake_branch_ref, raising=False)
    assert gh_ops._branch_state(None, REPO, "feat/x") == ("present", HEAD)
    assert seen["args"] == (REPO, "feat/x")
    monkeypatch.setattr(gh_identity, "branch_ref",
                        lambda repository, branch, **k: {"exists": False, "sha": None})
    assert gh_ops._branch_state(None, REPO, "feat/x") == ("absent", None)

    def boom(repository, branch, **k):
        raise gh_identity.Error("permission_or_rate_limit")

    monkeypatch.setattr(gh_identity, "branch_ref", boom)
    with pytest.raises(gh_ops.GhOpsError):
        gh_ops._branch_state(None, REPO, "feat/x")

@pytest.mark.parametrize("payload", [None, [], "nope", {"exists": "yes"}, {"exists": 1}, {"exists": None}])
def test_branch_state_rejects_a_non_bool_identity_result(monkeypatch, payload):
    monkeypatch.setattr(gh_identity, "branch_ref", lambda *args, **kwargs: payload, raising=False)
    with pytest.raises(gh_ops.GhOpsError, match="unexpected shape"):
        gh_ops._branch_state(None, REPO, "feat/x")


@pytest.mark.parametrize("sha", [None, 7, "abcd", "g" * 40, "a" * 39, "a" * 41])
def test_branch_state_rejects_a_non_sha_identity_result(monkeypatch, sha):
    monkeypatch.setattr(gh_identity, "branch_ref", lambda *args, **kwargs: {"exists": True, "sha": sha}, raising=False)
    with pytest.raises(gh_ops.GhOpsError, match="unexpected shape"):
        gh_ops._branch_state(None, REPO, "feat/x")


def test_branch_state_rest_listing_proves_absence_and_rejects_bad_rows():
    ref = "/repos/octo/demo/git/ref/heads/feat/x"
    branches = "/repos/octo/demo/branches"
    client, _ = client_for({("GET", ref): reply({"message": "no"}, 500)})
    with pytest.raises(gh_ops.GhOpsError, match="HTTP 500"):
        gh_ops._branch_state(client, REPO, "feat/x")
    client, _ = client_for({
        ("GET", ref): reply({"message": "missing"}, 404),
        ("GET", branches): reply([{"name": "other", "commit": {"sha": HEAD}}]),
    })
    assert gh_ops._branch_state(client, REPO, "feat/x") == ("absent", None)
    client, _ = client_for({
        ("GET", ref): reply({"message": "missing"}, 404),
        ("GET", branches): reply([{"name": "feat/x", "commit": {"sha": HEAD}}]),
    })
    assert gh_ops._branch_state(client, REPO, "feat/x") == ("present", HEAD)
    bad_rows = (
        [{"name": ""}],
        [None],
        [{"name": "feat/x", "commit": {"sha": HEAD}}, {"name": "feat/x", "commit": {"sha": OTHER}}],
        [{"name": "feat/x", "commit": {"sha": "zz"}}],
        [{"name": "feat/x", "commit": "no"}],
    )
    for rows in bad_rows:
        client, _ = client_for({
            ("GET", ref): reply({"message": "missing"}, 404),
            ("GET", branches): reply(rows),
        })
        with pytest.raises(gh_ops.GhOpsError):
            gh_ops._branch_state(client, REPO, "feat/x")
    client, _ = client_for({("GET", ref): reply({"ref": "refs/heads/other", "object": {"type": "blob", "sha": HEAD}})})
    with pytest.raises(gh_ops.GhOpsError, match="unexpected shape"):
        gh_ops._branch_state(client, REPO, "feat/x")


def test_branch_delete_cli_rejects_a_bad_repository_before_network():
    proc = run_cli(SCRIPTS / "tools/gh_ops.py", "branch-delete", "not a repo", "feat", python_options=("-S",), cwd=SCRIPTS)
    assert proc.returncode == 2 and proc.stdout == ""
    assert "repository must look like" in proc.stderr


def test_branch_state_uses_verified_rest_lookup_with_older_vendor(monkeypatch):
    monkeypatch.delattr(gh_identity, "branch_ref", raising=False)
    routes = _branch_routes({"present": True})
    client, stub = client_for(routes)
    monkeypatch.setattr(gh_ops, "_client", lambda _: client)
    assert gh_ops._branch_state(None, REPO, "feat/x") == ("present", HEAD)
    assert stub.methods == ["GET"]
