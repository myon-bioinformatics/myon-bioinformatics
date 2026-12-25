# Canonical GitHub operations

`gh_ops.py` and `tests/test_gh_ops.py` are maintained in this parent repository.
They were transferred from browser-test-kit; consumers must enroll the shared
source and parent LICENSE using `vendor_sync`, rather than maintain forks or
separate copies of the generic operation/parity tests.

```sh
python -S tools/vendor_sync.py check --manifest vendor.lock.json
python -S tools/gh_ops.py --help
python -S tools/gh_ops.py --json-errors pr-merge OWNER/REPO 24 --sha HEAD_SHA --min-checks 3
```

📖 Reads go to GHI (`gh_identity.py`): `ghi pr-status`, `ghi comments`, `ghi checks`,
`ghi wait-checks`, `ghi runs`, `ghi search`, `ghi get`. `gh_ops.py` keeps only the
reads a write needs as its own preconditions.

Flags are matched in full. `--json` prints the result on stdout and leaves stdout
empty when the command exits 2. `--json-errors` adds one object
`{ok: false, error, exit_code, hint}` on stdout for that exit 2 and keeps the
stderr line. Exit 1 is unchanged: the result object is printed and `ok` is false.

The tool is stdlib-only. Its GHI dependency is canonically enrolled under
`vendor/gh_identity.py` with a separate license and vendor lock. In a consumer,
the same unmodified source supports an adjacent enrolled `gh_identity.py` (also
compatible with installation as top-level modules). An unavailable enrolled
module is an import error; no package/environment fallback or download occurs.

The injectable Client/Response transport and explicit write preconditions
stay with the writes. Dry runs never issue an HTTP write. GHI owns every
GitHub read (PR state, comments, checks, runs, search, observation/diff), SHA
comparison and checks classification; gh_ops owns writes, their precondition
reads, workflow dispatch and operation orchestration. The [write-overlap audit](#github-write-overlap-audit) records
the other parent files that still commit, push, or call the GitHub write API.

The parent suite covers the write paths and the merge gate (success/skipped,
all-skipped, all-neutral, failure/cancellation, zero checks). Consumer tests should instead prove
locked source identity, CLI/import compatibility, and actual staging/packaging.

Parent PR #52 uses the same `vendor/gh_identity.py`/license destinations and
baseline identities; this transfer preserves that dependency contract and does
not modify its CI-status implementation. Further GHI dependency updates use
canonical promotion and compatibility tests.

## Role split: `gh_ops.py` vs `gh_identity.py`

| Concern | Owner | Examples |
|--------|--------|----------|
| Explicit GitHub writes (with their own precondition reads) | Parent `gh_ops.py` | `file-put --write`, `commit-files --write`, `pr-create --write`, `pr-merge --write`, `pr-retarget --write`, `run-rerun --write`, `branch-delete --write` |
| Local git writes on an enrolled checkout (explicit paths only) | Parent `gh_ops.py` | `git-commit --message-file msg.txt path/to/file --write` (optional `--push` with `--write`) |
| Subtree split push from a monorepo to a NEW child branch | Parent `gh_ops.py` | `subtree-push --prefix DIR --remote URL --branch sync/x` (plan), add `--write` to push |
| GitHub Pages delivery evidence (deploy API + HTTP/bytes/text) | Parent `publish_check.py` | `publish_check.py --site … --repo OWNER/OWNER.github.io` |
| Every GitHub read: PR/CI observation, comments, checks, runs, search, SHA comparison | `gh_identity.py` | `pr-status`, `observe-pr`, `comments`, `checks`, `wait-checks`, `runs`, `get` |

Consumers should vendor `gh_ops.py` and the parent `LICENSE` directly from this
repository. After `gh_ops.py` changes land on the parent default branch, each
consumer lock that pins `gh_ops.py` must be refreshed to the new commit/blob
(for example `flutter_navigation_basic`).

### Catalog baseline vs consumer locks

`vendor-catalog.toon` recommends the accepted parent main commit
`1eda992aa6fa31a902e2c06428e53ab17e8fe3c1`, matching Flutter #197's
reviewed gh_identity request/search delegation contract. The new git-commit
implementation is introduced by #96 but is not yet an adopted consumer pin.
After #96 merges, consumers may explicitly verify and materialize its main
merge commit together with the parent LICENSE. Do not pin its PR intermediate
commits. A consumer repin is separate from this parent registry change.

`gh_identity.py` remains read-oriented in child repositories: it does not replace
`gh_ops.py` for REST writes or local `git add`/`commit`/`push` workflows.

## Merge with verification (`pr-merge`)

`pr-merge` merges only when the PR is open, `clean`, its head matches `--sha`, and
the head's check runs are all completed and passing. `--ignore REGEX` drops check
names before judging (default `(?i)copilot`, so a failing Copilot review bot does not
block; `--ignore ''` keeps every check). Ignored checks never count toward
`--min-checks` and are listed under `checks.ignored`.

The merge method and `--require-merge-commit` are specified in the Japanese section below. The default method remains `squash`.

## マージ方法の方針とマージコミットの確認 (`pr-merge`)

マージ方法は次の順で決まる。

1. 明示した `--method`（`merge`、`squash`、`rebase`）
2. 方針ファイルの、そのリポジトリ (`OWNER/REPO`) のエントリ
3. 環境変数 `GH_OPS_MERGE_METHOD`
4. 既定の `squash`

方針ファイルは `--policy-file PATH` を優先し、無ければ `GH_OPS_MERGE_POLICY_FILE` を使う。どちらも前後の空白を除き、空なら未設定である。`GH_OPS_MERGE_METHOD` も同様に空白を除き、空なら未設定である。`--method` を明示し、かつ `--policy-file` を付けないときは、環境変数の方針ファイルは読まない。

方針ファイルは JSON オブジェクトで、キーは `OWNER/REPO`、値は `merge`、`squash`、`rebase` のいずれかである。オブジェクトでない JSON と、未知の値は、1行のエラーになり、PUT は行わない。

ドライランの表示には、決まった方法とその出典が出る。出典は `cli`（明示した `--method`）、`policy`（方針ファイル）、`env`（`GH_OPS_MERGE_METHOD`）、`default`（既定の `squash`）である。

`--require-merge-commit` は、決まった方法が `merge` でないとき、どの PUT よりも前にエラーになる。`--write` でマージしたあとは、そのマージコミットを GET し、親がちょうど 2 つで、`parents[1]` が検証済みの head SHA と一致しない限り、0 以外で終了する。出力には `merge_sha`、`parent_count`、`parents`、`html_url` が加わる。

```text
python -S tools/gh_ops.py pr-merge example-owner/example-repo 11 --sha <sha> --policy-file policy.json
python -S tools/gh_ops.py pr-merge example-owner/example-repo 11 --sha <sha> --method merge --require-merge-commit --write
```

```json
{"example-owner/example-repo": "merge"}
```

## Network Git limits (`fetch-guard`)

| Operation | One communication | Attempts plus backoff |
| --- | --- | --- |
| `git-commit --push`, subtree's verified push | 60 seconds | 300 seconds total, at most five attempts |
| `sync-main` fetch / push | 300 seconds each | No retry; fetch and push are separate communications |
| Subtree fetch / clone / ls-remote | Existing subtree `timeout` argument (600 seconds by default) | Separate bounded calls; this is not an overall subtree deadline |

The push helper uses a monotonic deadline. Each attempt is capped at the smaller
of its per-attempt timeout and the remaining total budget; retry waits consume
the same budget. No attempt starts after that deadline. `timeout` and
`total_timeout` are separate Python helper arguments, both positive and finite.
Timeouts and transient connection errors may retry; authentication failures,
host-key failures and rejected pushes stop immediately with the original error.
No force-push or refspec policy is changed.

Network Git receives closed stdin, `GIT_TERMINAL_PROMPT=0`,
`GCM_INTERACTIVE=never`, empty Git/SSH AskPass settings, and
`SSH_ASKPASS_REQUIRE=never`. Guards override inherited/caller prompt settings;
credentials and unrelated environment settings remain available. The default
OpenSSH command uses `BatchMode=yes` only when neither environment variables nor
Git configuration select a custom transport. The priority of `GIT_SSH_COMMAND`,
effective `core.sshCommand` (in the target cwd/environment), and `GIT_SSH` is
preserved, including identity files and wrappers. The configuration lookup shares
the communication budget. Custom transports/helpers must
implement their own noninteractive behavior. Their waiting is still bounded by
the process deadline and they cannot use this process's controlling terminal
on POSIX (a new session is used).

On timeout the real runner kills the POSIX process group or uses Windows
`taskkill /T /F` before killing Git. Output is captured in regular temporary
files rather than pipes, so a transport retaining an output handle cannot make
pipe-draining or Windows reader-thread cleanup wait indefinitely. Cleanup may
add up to one second on POSIX or two on Windows, plus OS scheduling and process
creation overhead. A push timeout can occur after the remote accepted a write;
callers must inspect the remote state before trying a different write. Subtree
push retains its empty-lease/new-branch and post-write verification guards.

Local `add`, `commit`, `status`, `diff`, `rev-parse` and `merge` gain no new
timeout or environment restrictions. Existing subtree local-operation limits
are retained. A whole multi-operation workflow should use its own job timeout;
the 300-second retry budget is not an overall workflow deadline.

Regression tests use a local HTTP/HTTPS server returning a real 401 challenge
and an AskPass positive control, a successful local Git HTTP remote, connection
refusal, an SSH transport with a hanging child, and a deterministic clock for
retry/deadline cases. They require no external network or real credentials.

## PR base retarget (`pr-retarget`)

Stacked pull requests often need their base branch moved (for example from a
feature branch to `main` after the parent PR merged). Planning is the default;
`--write` PATCHes the base only after preconditions pass.

```text
python -S tools/gh_ops.py pr-retarget OWNER/REPO 71 --base main
python -S tools/gh_ops.py pr-retarget OWNER/REPO 71 --base main --write
```

- Compare uses `NEW_BASE...OLD_BASE` (`ahead_by`): commits on the old base that
  are not reachable from the new base would join the PR diff, so `--write` is
  refused unless `--allow-unmerged-commits`. When `ahead_by > 0` but the branch
  tips share the same tree (typical after a squash merge), the unmerged commit
  check is skipped. GitHub may still show parent-branch commits in the PR diff
  (merge-base semantics) even when the trees match; retarget only gates on
  reachability/tree equality, not on diff display.
- A compare response without `ahead_by`, with a null or non-numeric `ahead_by`,
  or with a negative `ahead_by`, is treated like a compare failure (fail-closed).
- Compare failures (for example a deleted old base) refuse `--write` unless
  `--allow-compare-failure`.
- Immediately before PATCH, the PR is re-read: it must still be open with the
  same `base_ref`, head SHA, and old-base tip SHA as at compare time. Optional
  `--expect-head-sha` adds a head pin. Any mismatch refuses without PATCH.
- After PATCH, the PR is read again; `base_ref` must equal `--base` or the
  command exits 1 (`verification_mismatch`).

## Subtree push (`subtree-push`)

```text
python -S tools/gh_ops.py subtree-push --root MONOREPO --prefix DIR --remote URL --branch sync/x          # plan only
python -S tools/gh_ops.py subtree-push --root MONOREPO --prefix DIR --remote URL --branch sync/x --write  # push
```

The read-only split is vendored `gh_identity.git_subtree_split` (stale-split detection,
filter-branch fallback, and subtree-cache cleanup). The pre-push tree gate calls the
private `gh_identity._subtree_push_split_tree_gate` at this pin; there is no public
function that only re-checks a split tree. Ancestor and path reads use
`gh_identity._git_is_ancestor`, `_commit_root_tree`, and `_git_tree_paths`.
`gh_identity._subtree_push_guards` is not called: with no compare ref it returns
instead of failing, its remote-tip parser accepts only 40-hex SHAs, and it cannot
allow a child-only path. Those checks stay in `gh_ops`, including the 40- and
64-hex `ls-remote` parse that fails closed when `ls-remote` itself fails. The
compare tip is still fetched into the monorepo object store before the split;
the vendored guard would fetch it only into a temporary clone afterwards, and a
squash join then fails the split. A failed `git subtree split` is
`subtree_split_failed` and includes one trimmed line of git stderr. A timeout
stays `git_timeout` and is not reported as a generic split failure. The vendored
split and its filter-branch fallback share one `--timeout` budget (the same
number passed to `git_subtree_split`); a short budget can be used up by the
split before the fallback starts. Other git commands each get that timeout on
their own. The network push and the post-push read stay here.

- The split must have the same tree as `<source>:<prefix>`. `git subtree split` can
  exit 0 with a stale SHA (git 2.47.3); then a filter-branch split in a temporary clone
  is used, and it is checked again.
- The verified SHA is pushed directly as
  `git push --force-with-lease=refs/heads/<branch>: -- URL <split_sha>:refs/heads/<branch>`.
  The empty lease means "the branch must still not exist". A branch someone creates
  after the existence check (even at an ancestor, which a plain push would fast-forward)
  makes the push fail. There is no `git subtree push` (it re-splits), no `--force` and no `+`.
- Error messages name the ref involved (`refs/heads/<branch>`, `remote ref <compare>`).
- Only a NEW branch: main/master, the remote default branch and existing branches are refused.
- The remote compare ref (`--compare-ref`, default: the remote default branch, then
  main/master/trunk) must be resolved and be an ancestor of the split. An explicit
  `--compare-ref` is never replaced by a fallback: a missing ref stops both plan and
  write with `compare_ref_not_found`. If no comparison can be selected, both stop
  with `compare_ref_unavailable` before fetching or splitting. Empty remotes cannot
  be bootstrapped with this command; establish a comparison branch first. Failed
  remote reads or compare-tip fetches also stop without pushing. Paths that exist only on the
  child are refused unless `--child-only-path GLOB` allows them (none by default).
- The compare tip is fetched object-only before splitting (`--no-write-fetch-head
  --no-tags`, no destination ref). After a `--squash` join, `git subtree split` otherwise
  fails with `could not rev-parse split hash`.
- With `--write` the tree is checked once more right before the push. Network errors
  are retried with the `git-commit` loop, and afterwards the remote branch must equal
  `split_sha`. Any unexpected git result refuses the push (exit 2).

Flow for a child repository that was joined with `git subtree add --squash`:

1. `subtree-push ... --branch sync/x --write` from the monorepo.
2. Review and merge `sync/x` in the child repository.
3. In the monorepo: `git subtree pull --prefix=DIR --squash URL main` to re-anchor.
   The next split then descends from the child's main, so the next push is a fast-forward.

## Several files in one commit without a clone (`commit-files`)

```sh
python -S tools/gh_ops.py commit-files OWNER/REPO --branch my-branch --file docs/a.md --file src/x.py=/tmp/x.py --delete old.txt --message "msg"
python -S tools/gh_ops.py commit-files OWNER/REPO --branch my-branch --file docs/a.md --message "msg" --expect-head "$(git rev-parse origin/my-branch)" --write
```

Use `--stdin-json` to pipe generated content directly into a single commit. The
input is one JSON array with a repository path, encoding and string content per
entry. Use `utf-8` for text or standard unwrapped `base64` for exact bytes.
The example plans two files. Add `--write` to apply.

```sh
printf '%s' '[{"path":"docs/note.md","encoding":"utf-8","content":"hello\n"},{"path":"test.bin","encoding":"base64","content":"AP8="}]' |
  python -S tools/gh_ops.py commit-files OWNER/REPO --branch my-branch --stdin-json --message "Add fixtures"
```

A blob already listed in the fetched tree or uploaded earlier in the same
commit is reused by SHA, including when the destination path differs.

If the Git blob SHA is already known, an entry can contain only `path` and
`blob_sha`. The full 40-hex SHA and byte size are verified from the destination
branch tree. This copies the bytes under a new path without fetching or uploading
the blob. If the SHA is absent from the returned tree (including a truncated
listing), supply content instead. A mixed batch is validated before writing.

The same blobs/tree/commit/ref sequence as a connector `create_tree` call, but planned
first: each path is listed as `new`, `changed`, `unchanged`, `delete` or `absent` with
its size and Git blob SHA, and a dry run issues no write. Like `file-put`, the default
branch is refused unless `--allow-default-branch`. `--write` uploads only changed blobs,
creates one commit on the current head and moves the branch fast-forward only
(`force: false`); `--expect-head` takes the full 40-hex SHA and refuses unless the branch tip is exactly that commit (a short prefix is rejected, since a moved branch could still match it). Verification re-reads
the branch and the new tree and compares every blob SHA with the local bytes. A
refused ref update leaves an unreferenced commit, which is harmless; re-plan and retry.
At most 100 paths and 10 MiB per file. `file-put` remains the one-file contents-API path.

## Coordinated updates and PR consolidation (`fleet-apply`)

`fleet-apply` takes one JSON manifest for several repositories. Repeated entries
for the same repository are grouped before network access: their files share one
commit and one target PR. Conflicting contents for the same path, conflicting
metadata, write/delete overlaps, missing local inputs and unknown entry fields
are rejected before any remote request. Up to 100 repositories, 100 paths and
100 explicit source PRs per repository are accepted; each file is at most 10 MiB.

```json
{
  "schema": "gh-ops-fleet/1",
  "repositories": [
    {
      "repository": "OWNER/project-a",
      "target_pr": 149,
      "sources": [150, 151],
      "title": "Combine adapters, dependency override and documentation",
      "append_body": "Validation: record the tests actually run here.",
      "files": {
        "README.md": {"from": "prepared/project-a/README.md"},
        "docs/scope.txt": {"text": "Multiple changes, one PR.\n"}
      },
      "deletes": ["docs/obsolete.txt"]
    },
    {
      "repository": "OWNER/project-b",
      "branch": "work/coordinated-update",
      "title": "Apply coordinated update",
      "files": {"tool.py": {"from": "prepared/project-b/tool.py"}}
    }
  ]
}
```

```sh
# Inspect every repository before making changes.
python -S tools/gh_ops.py fleet-apply --manifest fleet.json
# Run independent repositories in parallel; dependent steps within each stay ordered.
python -S tools/gh_ops.py --json fleet-apply --manifest fleet.json --jobs 4 --write > receipt.json
```

`from` paths are relative to the manifest's directory. File inputs are complete
prepared file contents, grouped into the existing `commit-files` Git Data API
operation; they are not unified-diff strings. `message` optionally sets that
commit's message, and `base` defaults to `main`. `append_body` keeps existing PR
text. Files do not need a local checkout of their destination repository.

The workflow is:

1. Plan every repository using read-only requests. Reuse the explicitly selected
   `target_pr`, otherwise the PR for the requested branch, otherwise the sole
   open PR against the selected base. With several candidates, require an
   explicit target; unrelated PRs are never silently designated as sources.
2. Create a work branch only when needed. Refuse the default/base branch and
   refuse a branch already attached to another open PR. Merge each explicitly
   listed source's captured **full head SHA** into the work branch, verifying
   ancestry. A conflict stops that repository before any source PR is closed.
3. Apply all grouped files in one verified commit. Reuse the target PR, or
   re-query the branch immediately before creating one. Update title/body once
   and record each source number/SHA in a consolidated-scope section.
4. Re-read all sources and prove their captured heads are ancestors of the final
   target head. For each still-open source, post and read back its consolidation
   comment, re-check both heads, then close and read back that PR. Sources already
   closed remain closed. The target remains open for review and CI.

Exact repeats skip unchanged file commits, source merges, body blocks, existing
comments and already-closed PRs. Re-running after a lost PR-create response first
looks up the existing branch's PR. A failure in one repository does not stop
independent repositories. Exit 1 means at least one repository is blocked or needs
inspection; `--json` includes completed steps, closed PRs, the failed stage and
remaining sources. The default output gives one compact status per repository.

This is a resumable sequence, not a transaction across repositories. Earlier
verified work is retained after failure. Inspect uncertain receipts before
rerunning: the command never blindly retries a mutation. Parallel invocations on
the same repository are unsupported; GitHub PR creation/PATCH and branch merges
have no atomic compare-and-swap. Immediate re-reads detect observed changes but
cannot exclude changes between the last check and the write. Source ancestry
requires captured commits, so squash/cherry-pick equivalence without those commits
is not accepted as closure evidence. Fork PR heads are currently refused.
Dry runs list requested work; they do not predict every merge conflict. No CI is
run by this command, and ancestry/receipt success does not mean CI success or a
merge to the default branch.

## Fleet facts as Issues (`fleet-issues`)

`fleet-issues` turns the remaining items of a `vendor_fleet_plan.py report` into
Issues of the hub repository, one per fact. The fact key (`updated|vendor|
xprobe:xprobe.py|blob →9d9071f`) is the common identifier: it sits in the body as
`<!-- fleet-key: … -->`, and matching is by that key only, never by title or
number, so a renumbered report does not duplicate an Issue. An existing Issue
keeps its `FLEET-n` number even when the report numbered the fact differently;
new facts take numbers no Issue holds. Labels are applied only when the
repository has them: `bug` for failure / blocked / unavailable / insufficient,
`enhancement` for updated, plus `fleet` when it exists.

```sh
python -S tools/vendor_fleet_plan.py report --fetch --out fleet.json
python -S tools/gh_ops.py fleet-issues fleet.json --repo OWNER/HUB                    # plan: 🆕 ✏️ ♻️ ⏭️
python -S tools/gh_ops.py fleet-issues fleet.json --repo OWNER/HUB --severities failure,insufficient --write
python -S tools/gh_ops.py fleet-issues fleet.json --repo OWNER/HUB --close-resolved --write   # ✅ facts that disappeared
```

Actions: create, update (title or body changed), reopen (the fact came back after
its Issue was closed), unchanged, and with `--close-resolved` close with a comment
for open fleet Issues whose key the report no longer lists. Issues without the
marker are never touched. After `--write` every row is read back and verified.

## Edit title and body together (`pr-edit`)

```sh
python -S tools/gh_ops.py pr-edit OWNER/REPO 149 --title "Consolidated change" --append-body-file scope.md
python -S tools/gh_ops.py pr-edit OWNER/REPO 149 --title "Consolidated change" --append-body-file scope.md --write
python -S tools/gh_ops.py pr-edit OWNER/REPO 150 --state closed --write
```

`--body-file` replaces the body exactly, including UTF-8/CRLF/trailing newlines;
`--append-body-file` instead preserves existing text and appends the exact block
once, with a blank-line separator. A block counts as already appended only when
it matches the whole body or a section bounded by body edges or blank lines
(LF, CRLF or CR); `foo` inside `foobar` does not count. Internal block text and
line endings must match exactly. The two flags are mutually exclusive. A repeat
that is already satisfied does no PATCH. Appends re-read the snapshot immediately
before PATCH and stop on observed changes; this is not atomic compare-and-swap.
Mutation uncertainty, successful mutation with failed readback, and exact verified
readback have separate receipts. Existing `pr-body-set`, `pr-body-replace` and
`issue-comment --file` remain available.

## Push an already committed branch (`git-push`)

```sh
python -S tools/gh_ops.py git-push --root path/to/checkout
python -S tools/gh_ops.py git-push --root path/to/checkout --write
```

This pushes the captured HEAD SHA to the current branch on `origin`, without
creating another commit. `--remote NAME` selects a configured named remote;
`--branch NAME` sets the destination and is required for detached HEAD. The
operation has one total `--timeout` budget (default 60 seconds), makes no force,
tag or submodule push, and does not retry. Multiple push URLs are refused. The
result verifies the destination tip against the **push URL**, which may differ
from the fetch URL, and never emits credentials, remote URLs or raw transport
output. A failed/uncertain push or failed readback exits nonzero. Use shell `&&`
to proceed to metadata updates only after a verified push; do not pipe away its
exit status with `tail`.

## Create a pull request idempotently (`pr-create`)

```sh
python -S tools/gh_ops.py pr-create OWNER/REPO --head feat/x --base main --title "Title" --body-file body.md
python -S tools/gh_ops.py pr-create OWNER/REPO --head feat/x --base main --title "Title" --body-file body.md --expect-head-sha "$(git rev-parse HEAD)" --write
```

`pr-create` resolves the head branch tip SHA (`git/ref/heads/<head>`), checks
optional `--expect-head-sha`, and queries open PRs for `--head`. If an open PR
targeting `--base` already exists, it returns `status="already_exists"` with that
PR's number and URL without issuing a POST. With `--write`, it re-reads the head
branch tip SHA immediately before `POST /repos/OWNER/REPO/pulls` (refusing if the
branch moved), then reads back `/repos/OWNER/REPO/pulls/NUMBER` to verify
`state == "open"`, `head.sha`, and `base.ref`.

## Rerun a failed or cancelled workflow run (`run-rerun`)

```sh
python -S tools/gh_ops.py run-rerun OWNER/REPO 123456789
python -S tools/gh_ops.py run-rerun OWNER/REPO 123456789 --expect-head-sha "$(git rev-parse HEAD)" --write
python -S tools/gh_ops.py run-rerun OWNER/REPO 123456789 --all --write
```

`run-rerun` reads `/repos/OWNER/REPO/actions/runs/RUN_ID`, requires
`status == "completed"`, refuses runs whose `conclusion == "success"`, and checks
optional `--expect-head-sha`. By default it targets `rerun-failed-jobs`; `--all`
switches to `rerun`. Without `--write` it reports `status="planned"`.

## Cancel a queued or in-progress workflow run (`run-cancel`)

```sh
python -S tools/gh_ops.py run-cancel OWNER/REPO 123456789
python -S tools/gh_ops.py run-cancel OWNER/REPO 123456789 --expect-head-sha "$(git rev-parse HEAD)" --write
```

`run-cancel` reads `/repos/OWNER/REPO/actions/runs/RUN_ID` and checks optional
`--expect-head-sha`. If the run is already `completed`, it returns `ok=True` and
`status="already_completed"` without issuing a POST. Otherwise it plans or POSTs
`/repos/OWNER/REPO/actions/runs/RUN_ID/cancel` (`202 Accepted`).

## Delete a branch ref (`branch-delete`)

```sh
python -S tools/gh_ops.py branch-delete OWNER/REPO feat/merged-work
python -S tools/gh_ops.py branch-delete OWNER/REPO feat/merged-work --expect-tip-sha "$(git rev-parse origin/feat/merged-work)" --write
```

`branch-delete` is the cleanup counterpart of `pr-create`/`pr-merge`: it removes
a branch ref (for example after its PR merged) only after safety checks pass.
Planning is the default; `--write` issues the DELETE.

- The branch tip is captured first (`GET /repos/OWNER/REPO/git/ref/heads/BRANCH`)
  and can be pinned with `--expect-tip-sha`. A bare 404 is ambiguous, so absence
  is proven only by a complete branch listing that excludes the name (the same
  rule as `variable-delete`). An already-absent branch is an idempotent success
  (`status="already_absent"`), never an error.
- The repository default branch is refused (`status="default_branch"`), and so
  is a branch that any open pull request uses as its head
  (`status="open_pr_head"`, with the PR numbers).
- Immediately before writing, the command reads the tip again and stops if it moved during preflight. GitHub’s REST DELETE has no expected-SHA parameter. Concurrent pushes after that final read can still race with deletion.
- After the DELETE (`204`), absence is proven again before the receipt reports
  `status="verified"`; a failed or uncertain verification is reported separately
  from the mutation result, and nothing is retried blindly.
- Branch existence ownership is transferred to `gh_identity.branch_ref`
  (gh_identity #122/#123, including the complete-listing absence proof above).
  The REST adapter supports injected clients and older recommended vendor
  revisions that predate `branch_ref`.

## Submit a pull request review (`pr-review`) and toggle draft state (`pr-ready`)

```sh
python -S tools/gh_ops.py pr-review OWNER/REPO 42 --event APPROVE --expect-head-sha "$(git rev-parse HEAD)" --write
python -S tools/gh_ops.py pr-review OWNER/REPO 42 --event REQUEST_CHANGES --body-file review.md --write
python -S tools/gh_ops.py pr-ready OWNER/REPO 42 --write
python -S tools/gh_ops.py pr-ready OWNER/REPO 42 --draft --write
```

- `pr-review` pins `commit_id` to the PR's current `head.sha` (re-verified right
  before POST), requires a non-empty `--body-file` for `REQUEST_CHANGES` and
  `COMMENT`, and reads back `/repos/OWNER/REPO/pulls/NUMBER/reviews/REVIEW_ID`
  to confirm the resulting review state (`APPROVED`, `CHANGES_REQUESTED`, or
  `COMMENTED`) and `commit_id`.
- `pr-ready` transitions an open PR between draft and ready-for-review via
  GitHub GraphQL (`markPullRequestReadyForReview` / `convertPullRequestToDraft`)
  and verifies the resulting `draft` boolean via REST readback. If the PR is
  already in the requested state, it returns `status="already_satisfied"` with
  no mutation.

## Create and edit repository Issues (`issue-create`, `issue-edit`)

```sh
python -S tools/gh_ops.py issue-create OWNER/REPO --title "Bug report" --body-file issue.md --label bug --write
python -S tools/gh_ops.py issue-edit OWNER/REPO 88 --append-body-file note.md --state closed --state-reason completed --write
```

- `issue-create` verifies that every `--label` already exists in the repository
  via `GET /repos/OWNER/REPO/labels/NAME` before POSTing, so a typo never creates
  a new label implicitly (`status="rejected_missing_labels"`). After creation it
  reads back `/repos/OWNER/REPO/issues/NUMBER` to verify `state == "open"` and
  `title`.
- `issue-edit` rejects pull requests (`"pull_request" in issue`), shares
  `_apply_append_body` with `pr-edit` for idempotent `--append-body-file`
  updates, supports `--state` (`open`/`closed`) and `--state-reason`
  (`completed`/`not_planned`/`reopened`), and verifies updated fields on readback.

### Source-linked review digest (Issue #71)

Save full REST comments and pass the actual PR head to the offline reader.

```sh
python -S vendor/gh_identity.py get repos/OWNER/REPO/issues/NUMBER/comments -q per_page=100 > thread.json
python -S scripts/review_digest.py thread.json --head FULL_HEAD_SHA --keep 2
```

Each row carries its original comment ID in `covers`, URL, from/to headers, declared head,
identifiers and numbered findings. The newest two bodies are kept verbatim by default.
The compact previews returned by `ghi pr-status` omit the original body and cannot be
used as resolution evidence. For an explicit resolution, put these lines in a subsequent
comment (the number in brackets addresses one finding, starting at 1).

```text
head: FULL_HEAD_SHA
Resolved: issuecomment-123456[2] regression test passed in run 987654
```

The reader links this statement to that finding only when the declaration names the
requested full head. `reported_resolution` attributes a statement to its source
comment. CI results, approvals and thread resolution remain separate observations.

## GitHub write overlap audit

`gh_ops.py` is the parent tool for explicit GitHub and local git writes.
This audit looked for other parent scripts, modules, and workflows that still
perform the same kind of write, then checked callers in this repository,
`vendor-catalog.toon`, `vendor-consumers.json`, `vendor.lock.json`, and public
code search under the `myon-bioinformatics` account.

Every parent write path listed below still has a live caller, and deleting it
would drop unique behavior or break a locked consumer.
Child repositories were not edited.

`tests/test_gh_ops_api.py` fails if a new parent `.py`, `.yml`,
`.yaml`, `.mjs`, `.cjs`, or `.js` file outside `tests/` and `docs/` contains
a GitHub write method, `git commit`, or `git push` without being added to the
reviewed set below.

### Deleted

- `gh_workflow.py` (2026-12-06): its only consumer, Ironmate `vendor/gh_workflow.py`, was retired; `gh_ops.py workflow-dispatch` covers dispatch.

### Kept

| Path | Overlap with `gh_ops.py` | Callers found | Why it stays |
| --- | --- | --- | --- |
| `vendor_sync.py` (`_push_autofix_to_main`) | Commits the refreshed `child-heads.json` (and a followed child's `vendor-consumers.jsonl` row) to the parent default branch through the contents API (guarded by the blob the run read; no branch, pull request or dispatch since 2026-11-29). | Parent CI `run_parent_child_ci`. Tests under `tests/test_vendor_sync.py` and `tests/test_vendor_child_heads.py`. Catalog source `vendor_sync.py`. | This is one vendored file, not a separate abandoned helper. The autofix step never force-moves anything: it adds one commit on top of the file it read or refuses. `gh_ops.py` commit and push paths are fast-forward only, and a consumer that enrolls only `vendor_sync.py` cannot import `gh_ops.py`. |
| `.github/workflows/sync-readme.yml` | `git commit` and `git push` of `README.md`, which `git-commit --push` and `git-push` also do. | The workflow itself: schedule and pull requests that touch the README or `scripts/sync_readme.py`. The Python script only rewrites the local file. | The job fetches canonical profile JSON and regenerates README blocks. `gh_ops.py` does not do that fetch. |
| `.github/workflows/update-readme-stats.yml` | `git commit` and `git push` of stats card SVGs. | The workflow itself: schedule, manual dispatch, and pushes to `main` that touch the README or this workflow. | Card generation is a separate action. Only the final commit overlaps. |
| `.github/workflows/weekly-note.yml` | `git commit` and `git push` of `docs/weekly-view.md` (`scripts/publish_changes.sh`). | The workflow itself: the Monday schedule and pushes to `main` that touch `scripts/weekly_note.py`, the shared publish script or this workflow. The Python script only writes the local file. | The job runs the REST search for last week's merged pull requests across the fleet and writes the note (moved from the portfolio on 2026-12-16). Only the final commit overlaps. |
| `vendor/gh_identity.py` | Generic `gh api --method` transport, plus local git writes such as work-branch checkout, fleet pull-request creation, and subtree sync when `--write` is passed. | `vendor.lock.json`. Imported by `gh_ops.py`. `vendor-consumers.json` enrolls it for many locked consumers, including MAKIMONO, Ironmate, flutter_navigation_basic, and browser-test-kit. | The bytes are the locked enrollment. Changing them fails `vendor_sync.py check`. The upstream repository owns the file. This parent does not add writes to it. |
| `browser-test-kit` `scripts/git_commit.py` | Local `git add` and `git commit`. Push retry calls the adjacent locked `gh_ops.py`. | `browser-test-kit` `tests/python/test_git_commit.py`. No copy in this parent. Org search `filename:git_commit.py` returns that script and its test only. | The file is outside this repository. Parent `git-commit` already covers the migrated behavior (`tests/test_tools.py`). |
| `browser-test-kit` `scripts/app_digest_comment.py` | Posts one issue comment through `gh_ops.issue_comment_create` with `write=True`, after a digest marker and a size check. | `browser-test-kit` `.github/workflows/platform-apps.yml`, `tests/python/test_app_digest_comment.py`, and `tests/python/test_platform_adapter.py`. No copy in this parent. | The marker and size cap belong to that child. Removing the file there would break the platform-apps workflow. |
| Enrolled copies of `gh_ops.py` (`browser-test-kit` `scripts/gh_ops.py`, `flutter_navigation_basic` `python/vendor/gh_ops.py`, and the other `vendor-consumers.json` destinations) | They are the canonical tool, not a second implementation. | `vendor-consumers.json` entries whose source is this repository and `gh_ops.py`. Org search for `issue_comment_create` returns only these copies. | They are locked consumer pins of this file. |

### Checked and not a write overlap

Local Git observations are owned by the locked gh_identity module. The former
`git_inspector.py` re-export shim and its active catalog entry were subsequently
removed; see [the Git observation contract](tooling-policy.md#shared-git-observations) for the canonical operations.

`tools/apply_repo_patches.py` applies local mailboxes with `git am` and
refuses fetch, push, and pull-request creation. Org search finds only this
parent copy and `tests/test_tools.py`.

`publish_check.py` and `ci_status.py` only read GitHub.
