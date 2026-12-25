"""Offline regression tests for scripts/follow_main_guard.py (unittest, no deps)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "follow_main_guard.py"


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, text=True,
                            capture_output=True, check=True)
    return result.stdout.strip()


class FollowMainGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.remote = self.root / "remote.git"
        self.repo = self.root / "repo"
        self.other = self.root / "other"
        git(self.root, "init", "--bare", "-q", str(self.remote))
        git(self.root, "clone", "-q", str(self.remote), str(self.repo))
        self.configure(self.repo)
        (self.repo / "base.txt").write_text("base\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "branch", "-M", "main")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.initial = git(self.repo, "rev-parse", "HEAD")
        (self.root / "regenerate.sh").write_text("true\n")
        (self.root / "follow.json").write_text('{"uv_upgrade": []}\n')

    @staticmethod
    def configure(repo: Path):
        git(repo, "config", "user.name", "Test")
        git(repo, "config", "user.email", "test@example.invalid")

    def run_gate(self, check="true", event="schedule", ref="refs/heads/main", *, junit=False, before="",
                 probe_seconds=None):
        audit = self.root / "audit.json"
        env = os.environ.copy()
        env.update({"CHECK": check, "GITHUB_EVENT_NAME": event,
                    "GITHUB_REF": ref, "RUNNER_TEMP": str(self.root), "BEFORE": before,
                    "FOLLOW_MAIN_JUNIT_ENABLED": str(junit).lower(),
                    "GITHUB_OUTPUT": str(self.root / "gate-output")})
        (self.root / "gate-output").unlink(missing_ok=True)
        if before:
            env.pop("VIRTUAL_ENV", None)
            env.pop("UV_PROJECT_ENVIRONMENT", None)
        entry = [str(SCRIPT)] if probe_seconds is None else [
            "-c", "import runpy, sys; "
            "script = sys.argv.pop(1); seconds = float(sys.argv.pop(1)); "
            "gate = runpy.run_path(script); "
            "gate['main'].__globals__['MAIN_PROBE_SECONDS'] = seconds; "
            "raise SystemExit(gate['main']())",
            str(SCRIPT), str(probe_seconds),
        ]
        p = subprocess.run([sys.executable, "-S", *entry,
                            "--audit", str(audit),
                            "--regenerate", str(self.root / "regenerate.sh"),
                            "--source-sha", self.initial,
                            "--tool-sha", "a" * 40,
                            "--follow-json", str(self.root / "follow.json")],
                           cwd=self.repo, env=env, capture_output=True, text=True, timeout=30)
        return p, json.loads(audit.read_text())

    def add(self, path="changed.txt", text="change\n"):
        dest = self.repo / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)

    def remote_head(self):
        return git(self.remote, "rev-parse", "refs/heads/main")

    def concurrent_commit(self, empty=False, *, push=True):
        git(self.root, "clone", "-q", str(self.remote), str(self.other))
        self.configure(self.other)
        if empty:
            git(self.other, "commit", "-q", "--allow-empty", "-m", "concurrent")
        else:
            (self.other / "concurrent.txt").write_text("remote\n")
            git(self.other, "add", ".")
            git(self.other, "commit", "-q", "-m", "concurrent")
        if push:
            git(self.other, "push", "-q", "origin", "HEAD:main")

    def prepare_staging(self, *, requested=True, ignored=True):
        self.add(".github/workflows/ci.yml",
                 "run: python -S .vendor-sync-tools/tools/vendor_stage.py\n" if requested else "name: ordinary\n")
        if ignored:
            self.add(".gitignore", ".vendor-sync-tools/\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "declare staging contract")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.initial = self.remote_head()
        sync_tool = self.root / "follow-main-tools" / "tools" / "vendor_sync.py"
        sync_tool.parent.mkdir(parents=True)
        sync_tool.write_text("# already fetched sync\n")
        (self.root / "vendor_stage.py").write_text("# staged tool\n")
        return subprocess.run(
            ["bash", str(SCRIPT.with_name("follow_main_workflow.sh")), "stage"],
            cwd=self.repo, env=dict(os.environ, RUNNER_TEMP=str(self.root)),
            capture_output=True, text=True)

    def test_preparation_snapshots_local_candidate_tools_and_sha(self):
        tool_dir = self.repo / "scripts"
        tool_dir.mkdir()
        for name in ("follow_main_guard.py", "follow_main_workflow.sh"):
            (tool_dir / name).write_bytes(SCRIPT.with_name(name).read_bytes())
        sources = ["tools/ci_status.py", "tools/repo_cli.py", "vendor/gh_identity.py",
                   "vendor/cli_args.py", "vendor/json_structure.py", "docs/fleet-conventions.toon"]
        sources += sorted(str(p.relative_to(SCRIPT.parents[1]))
                          for p in (SCRIPT.parents[1] / "vendor/toon_format").iterdir() if p.is_file())
        for source in sources:
            self.add(source, (SCRIPT.parents[1] / source).read_text())
        self.add("tools/vendor_sync.py", "import json\nimport ci_status\n"
                 "ci_status.ghi = None\n"
                 "result = ci_status.verify_provider_main('blueprobe', 'a' * 40)\n"
                 "assert result['required_jobs'] and result['reason'] == 'observer_unavailable'\n"
                 "print(json.dumps({'uv_upgrade': []}))\n")
        self.add("tools/vendor_stage.py", "# candidate stage\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "same revision tools")
        # An uncommitted candidate policy must not replace the admitted snapshot.
        self.add("docs/fleet-conventions.toon", "schema: untrusted-worktree\n")
        p = subprocess.run(
            ["bash", str(tool_dir / "follow_main_workflow.sh"), "prepare"],
            cwd=self.repo, env=dict(os.environ, RUNNER_TEMP=str(self.root),
                                    FOLLOW_MAIN_TOOLS=str(self.repo), AFTER=""),
            capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.root / "follow-main-tool-sha.txt").read_text().strip(),
                         git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual((self.root / "follow_main_guard.py").read_bytes(),
                         (tool_dir / "follow_main_guard.py").read_bytes())
        self.assertEqual(json.loads((self.root / "follow.json").read_text()),
                         {"uv_upgrade": []})
        for source in ["tools/vendor_sync.py", *sources]:
            expected = subprocess.check_output(["git", "show", f"HEAD:{source}"], cwd=self.repo)
            self.assertEqual((self.root / "follow-main-tools" / source).read_bytes(), expected)

        # Missing policy or reader in the trusted commit fails before candidate checks.
        for source in ("docs/fleet-conventions.toon", "vendor/json_structure.py"):
            git(self.repo, "checkout", "--", ".")
            git(self.repo, "rm", "--", source)
            git(self.repo, "commit", "-qm", "missing trusted input")
            p = subprocess.run(["bash", str(tool_dir / "follow_main_workflow.sh"), "prepare"],
                               cwd=self.repo, env=dict(os.environ, RUNNER_TEMP=str(self.root),
                                                       FOLLOW_MAIN_TOOLS=str(self.repo), AFTER=""),
                               capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(source, p.stderr)
            git(self.repo, "reset", "--hard", "HEAD^")

    def test_gate_goes_red_after_the_guard_while_a_source_is_stuck(self):
        (self.root / "follow-main-source.txt").write_text(self.initial + "\n")
        (self.root / "follow-main-tool-sha.txt").write_text("a" * 40 + "\n")
        (self.root / "follow_main_guard.py").write_text("open(__file__ + '.ran', 'w').close()\n")
        def gate(follow):
            (self.root / "follow.json").write_text(json.dumps(follow))
            return subprocess.run(["bash", str(SCRIPT.with_name("follow_main_workflow.sh")), "gate"], cwd=self.repo,
                                  env=dict(os.environ, RUNNER_TEMP=str(self.root)), capture_output=True, text=True)
        for follow in ({"uv_upgrade": []}, {"uv_upgrade": [], "stuck": []}):
            self.assertEqual(gate(follow).returncode, 0)
        p = gate({"uv_upgrade": [], "stuck": ["vendor/a.py", "vendor/b.py"]})
        self.assertEqual(p.returncode, 1)
        self.assertIn("re-point it: vendor/a.py, vendor/b.py", p.stderr)
        self.assertTrue((self.root / "follow_main_guard.py.ran").exists())   # the guard (and its push) ran first

    def test_staging_tools_are_prepared_before_candidate_check(self):
        p = self.prepare_staging()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.repo / ".vendor-sync-tools/tools/vendor_sync.py").read_text(),
                         "# already fetched sync\n")
        self.assertEqual((self.repo / ".vendor-sync-tools/tools/vendor_stage.py").read_text(),
                         "# staged tool\n")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.add()
        p, audit = self.run_gate(check="test -f .vendor-sync-tools/tools/vendor_stage.py")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(audit["status"], "pushed")
        self.assertEqual(audit["validated_tree_sha"], audit["final_tree_sha"])
        self.assertNotIn(".vendor-sync-tools", git(self.repo, "ls-tree", "-r", "--name-only", "HEAD"))

    def test_no_staging_contract_does_not_fetch_tools(self):
        p = self.prepare_staging(requested=False, ignored=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.repo / ".vendor-sync-tools").exists())

    def test_staging_contract_without_ignored_path_fails_closed(self):
        p = self.prepare_staging(ignored=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((self.repo / ".vendor-sync-tools").exists())

    def assert_check_accounting(self, audit, **counts):
        totals = audit["check_publication"]
        self.assertEqual(sum(row["check_runs"] for row in totals.values()), audit["check_runs"])
        self.assertEqual(sum(row["elapsed_ms"] for row in totals.values()), audit["check_elapsed_ms"])
        self.assertEqual({key: row["check_runs"] for key, row in totals.items()},
                         {key: counts.get(key, 0) for key in totals})

    def test_final_vendor_adoption_requires_exact_admitted_rows(self):
        repository = "myon-bioinformatics/PythDRagoras"
        def row(commit, content):
            data = content.encode()
            return {"repository": repository, "ref": "main", "commit": commit,
                    "source": "pythlib/conditions.py", "destination": "vendor/tool.py",
                    "blob_sha": hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest(),
                    "sha256": hashlib.sha256(data).hexdigest()}
        old = row("1" * 40, "old\n")
        new = row("2" * 40, "new\n")
        def place(entry, content):
            self.add("vendor/tool.py", content)
            self.add("vendor.lock.json", json.dumps({"schema": "vendor-lock/1", "files": [entry]}))
        place(old, "old\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "locked baseline")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.initial = self.remote_head()
        proof = {"repository": repository, "head_sha": new["commit"], "event": "push",
                 "state": "success", "run_id": 7, "attempt": 1, "required_jobs": ["regression"]}
        advance = {"repository": repository, "head_sha": new["commit"], "state": "success",
                   "verified_ancestors": [old["commit"]]}
        receipt = {"repository": repository, "head_sha": new["commit"], "decision": "admitted",
                   "verification": proof, "advance": advance, "files": [new]}
        for case in ("missing", "different_blob", "bad_bytes", "stale_ancestry", "exact"):
            with self.subTest(case=case):
                git(self.repo, "reset", "--hard", self.initial)
                place(new, "bad\n" if case == "bad_bytes" else "new\n")
                evidence = [] if case == "missing" else [receipt]
                if case == "different_blob":
                    evidence = [dict(receipt, files=[dict(new, sha256="0" * 64)])]
                if case == "stale_ancestry":
                    evidence = [dict(receipt, advance=dict(advance, verified_ancestors=["3" * 40]))]
                (self.root / "follow.json").write_text(json.dumps({"upstream_ci": evidence}))
                p, audit = self.run_gate()
                if case == "exact":
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(audit["vendor_adoptions"], ["vendor/tool.py"])
                    self.assertEqual(audit["vendor_adoptions_base_sha"], self.initial)
                    self.assertEqual(self.remote_head(), audit["final_commit_sha"])
                else:
                    self.assertNotEqual(p.returncode, 0)
                    self.assertEqual(audit["status"], "failed")
                    self.assertIn("vendor publication gate:", audit["error"])
                    self.assertEqual(self.remote_head(), self.initial)

    def test_normal_push_checks_once_and_records_tree(self):
        self.add()
        p, a = self.run_gate()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(a["final_tree_sha"], a["validated_tree_sha"])
        self.assertEqual(self.remote_head(), a["final_commit_sha"])
        self.assertTrue(a["sources"])
        self.assert_check_accounting(a, published_exact=1)
        self.assertEqual((self.root / "gate-output").read_text(),
                         f'result_commit_sha={a["final_commit_sha"]}\nresult_tree_sha={a["final_tree_sha"]}\n')

    def test_no_change_skips_check_and_push(self):
        p, a = self.run_gate(check="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "unchanged")
        self.assertEqual(a["check_runs"], 0)
        self.assert_check_accounting(a)
        self.assertEqual(self.remote_head(), self.initial)
        self.assertEqual((self.root / "gate-output").read_text(),
                         f'result_commit_sha={self.initial}\nresult_tree_sha={git(self.repo, "rev-parse", "HEAD^{tree}")}\n')

    def test_missing_check_blocks_push(self):
        self.add()
        p, a = self.run_gate(check="")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["status"], "failed")
        self.assertEqual(self.remote_head(), self.initial)

    def test_failed_check_blocks_push(self):
        self.add()
        p, a = self.run_gate(check="exit 13")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(self.remote_head(), self.initial)

    def test_success_without_current_candidate_junit_blocks_push(self):
        for command in ("true", ': > "$RUNNER_TEMP/follow-main-junit.xml"',
                        'ln -s "$RUNNER_TEMP/follow.json" "$RUNNER_TEMP/follow-main-junit.xml"'):
            with self.subTest(command=command):
                git(self.repo, "reset", "--hard", self.initial)
                self.add()
                (self.root / "follow-main-junit.xml").write_text("<testsuite/>")
                p, audit = self.run_gate(check=command, junit=True)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("required candidate JUnit", audit["error"])
                self.assertEqual(audit["last_check_exit_code"], 0)
                self.assertIsNone(audit["junit_commit_sha"])
                self.assertIsNone(audit["validated_commit_sha"])
                self.assertEqual(self.remote_head(), self.initial)

    def test_successful_candidate_junit_identifies_pushed_commit(self):
        self.add()
        p, a = self.run_gate(
            check='printf "<testsuite/>" > "$RUNNER_TEMP/follow-main-junit.xml"',
            junit=True,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["junit_commit_sha"], self.remote_head())
        self.assertEqual(a["junit_commit_sha"], a["final_commit_sha"])
        self.assertNotEqual(a["junit_commit_sha"], self.initial)
        self.assertTrue((self.root / "follow-main-junit.xml").is_file())
        self.assertIn(f'tested_commit_sha={a["final_commit_sha"]}\n',
                      (self.root / "gate-output").read_text())

    def test_failed_candidate_junit_identifies_candidate_not_event_sha(self):
        self.add()
        p, a = self.run_gate(
            check='printf "<testsuite/>" > "$RUNNER_TEMP/follow-main-junit.xml"; exit 7',
            junit=True,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["last_check_exit_code"], 7)
        self.assertEqual(a["junit_commit_sha"], git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(a["last_check_commit_sha"], a["junit_commit_sha"])
        self.assertNotEqual(a["junit_commit_sha"], self.initial)
        self.assertEqual(self.remote_head(), self.initial)
        self.assertEqual((self.root / "gate-output").read_text(),
                         "tested_commit_sha=" + a["junit_commit_sha"] + "\n")

    def test_failed_recheck_cannot_publish_stale_junit_from_first_candidate(self):
        self.add()
        self.concurrent_commit()
        remote = self.remote_head()
        p, a = self.run_gate(
            check='test ! -e concurrent.txt || exit 7; printf "<testsuite/>" > "$RUNNER_TEMP/follow-main-junit.xml"',
            junit=True,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["check_runs"], 2)
        self.assertEqual(a["last_check_exit_code"], 7)
        self.assertNotEqual(a["last_check_commit_sha"], a["validated_commit_sha"])
        self.assertIsNone(a["junit_commit_sha"])
        self.assertFalse((self.root / "follow-main-junit.xml").exists())
        self.assertEqual((self.root / "gate-output").read_text(), "tested_commit_sha=\n")
        self.assertEqual(self.remote_head(), remote)

    def test_dirty_candidate_report_has_no_verified_checkout_identity(self):
        self.add()
        p, a = self.run_gate(
            check='printf "<testsuite/>" > "$RUNNER_TEMP/follow-main-junit.xml"; printf drift >> changed.txt',
            junit=True,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertIsNone(a["junit_commit_sha"])
        self.assertEqual((self.root / "gate-output").read_text(), "tested_commit_sha=\n")
        self.assertEqual(self.remote_head(), self.initial)

    def test_check_mutation_blocks_push(self):
        self.add()
        p, a = self.run_gate(check="printf drift >> changed.txt")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["status"], "failed")
        self.assertEqual(self.remote_head(), self.initial)

    def test_new_generated_file_is_included(self):
        self.add("build/generated.json", '{"generated": true}\n')
        p, a = self.run_gate()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("build/generated.json",
                      git(self.repo, "ls-tree", "-r", "--name-only", "HEAD"))

    def test_workflow_changes_excluded_before_check(self):
        self.add(".github/workflows/ci.yml", "name: changed\n")
        p, a = self.run_gate(check="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "unchanged")
        self.assertEqual(self.remote_head(), self.initial)

    def test_rebase_change_requires_second_check(self):
        self.add()
        self.concurrent_commit()
        p, a = self.run_gate()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["check_runs"], 2)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["final_tree_sha"], a["validated_tree_sha"])
        self.assertIn("concurrent.txt",
                      git(self.repo, "ls-tree", "-r", "--name-only", "HEAD"))

    def test_empty_commit_rebase_rechecks_exact_commit(self):
        self.add()
        self.concurrent_commit(empty=True)
        p, a = self.run_gate(check='printf "<testsuite name=\\\"%s\\\"/>\\n" "$(git rev-parse HEAD)" > "$RUNNER_TEMP/follow-main-junit.xml"', junit=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["check_runs"], 2)
        first, second = a["check_history"]
        self.assertEqual(first["tree_sha"], second["tree_sha"])
        self.assertNotEqual(first["commit_sha"], second["commit_sha"])
        self.assertEqual(second["commit_sha"], a["validated_commit_sha"])
        self.assertEqual(a["validated_commit_sha"], a["junit_commit_sha"])
        self.assertEqual(a["junit_commit_sha"], a["final_commit_sha"])
        self.assertEqual(self.remote_head(), a["final_commit_sha"])
        self.assertEqual((self.root / "follow-main-junit.xml").read_text().strip(),
                         f'<testsuite name="{a["final_commit_sha"]}"/>')
        self.assert_check_accounting(a, not_published=1, published_exact=1)
        self.assertEqual((self.root / "gate-output").read_text(),
                         f'tested_commit_sha={a["final_commit_sha"]}\nresult_commit_sha={a["final_commit_sha"]}\nresult_tree_sha={a["final_tree_sha"]}\n')

    def test_regeneration_failure_blocks_push(self):
        self.add()
        self.concurrent_commit()
        (self.root / "regenerate.sh").write_text("exit 9\n")
        p, a = self.run_gate()
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["status"], "failed")
        self.assertNotEqual(self.remote_head(), a.get("final_commit_sha"))

    def subtree_candidate(self):
        child = self.root / "child"
        git(self.root, "init", "-q", str(child))
        self.configure(child)
        (child / "child.txt").write_text("child\n")
        git(child, "add", ".")
        git(child, "commit", "-qm", "child")
        child_sha = git(child, "rev-parse", "HEAD")
        git(self.repo, "subtree", "add", "--prefix=child", str(child), child_sha)
        candidate = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^2"), child_sha)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD:child"),
                         git(child, "rev-parse", "HEAD^{tree}"))
        return candidate, child_sha

    def test_subtree_only_candidate_checks_and_preserves_second_parent(self):
        candidate, child = self.subtree_candidate()
        p, a = self.run_gate(check="test -f child/child.txt")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(a["base_sha"], self.initial)
        self.assertEqual(a["prepared_commit_sha"], candidate)
        self.assertEqual(a["validated_commit_sha"], candidate)
        self.assertEqual(self.remote_head(), candidate)
        self.assertEqual(git(self.remote, "rev-parse", "main^2"), child)

    def test_subtree_and_vendor_changes_share_the_final_checked_tree(self):
        candidate, child = self.subtree_candidate()
        self.add("vendor/tool.py")
        p, a = self.run_gate(check="test -f child/child.txt && test -f vendor/tool.py")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(a["validated_tree_sha"], a["final_tree_sha"])
        self.assertEqual(git(self.remote, "rev-parse", "main^"), candidate)
        self.assertEqual(git(self.remote, "rev-parse", "main^^2"), child)

    def test_subtree_failure_or_concurrent_main_never_pushes(self):
        candidate, child = self.subtree_candidate()
        p, a = self.run_gate(check="exit 7")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.remote_head(), self.initial)
        self.concurrent_commit()
        remote = self.remote_head()
        p, a = self.run_gate(check="exit 99", junit=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("history-preserving", a["error"])
        self.assertEqual(a["conflict_phase"], "before_check")
        self.assertEqual(a["precheck_remote_sha"], remote)
        self.assertEqual(a["check_runs"], 0)
        self.assertEqual(a["check_elapsed_ms"], 0)
        self.assertIsNone(a["junit_commit_sha"])
        self.assertFalse((self.root / "follow-main-junit.xml").exists())
        self.assertEqual(self.remote_head(), remote)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), candidate)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^2"), child)

    def test_subtree_race_without_native_replan_retains_junit(self):
        candidate, child = self.subtree_candidate()
        self.concurrent_commit(push=False)
        remote = git(self.other, "rev-parse", "HEAD")
        check = ('printf "<testsuite/>" > "$RUNNER_TEMP/follow-main-junit.xml"; '
                 'git -C ' + shlex.quote(str(self.other)) + ' push -q origin HEAD:main')
        p, a = self.run_gate(check=check, junit=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["conflict_phase"], "after_check")
        self.assertEqual(a["precheck_remote_sha"], self.initial)
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(a["check_elapsed_ms"], a["check_history"][0]["elapsed_ms"])
        self.assertEqual(a["last_check_exit_code"], 0)
        self.assertEqual(a["validated_commit_sha"], candidate)
        self.assertEqual(a["junit_commit_sha"], candidate)
        self.assert_check_accounting(a, not_published=1)
        self.assertTrue((self.root / "follow-main-junit.xml").is_file())
        self.assertFalse(a["pushed"])
        self.assertEqual(self.remote_head(), remote)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^2"), child)
        self.assertNotIn("result_commit_sha=", (self.root / "gate-output").read_text())

    def native_regeneration(self, child):
        (self.root / "regenerate.sh").write_text(
            'if [ "${1:-}" = stage ]; then exit 0; fi\n'
            'git -c user.name=Test -c user.email=test@example.invalid subtree add '
            '--prefix=child ' + shlex.quote(str(self.root / "child")) + ' ' + child + '\n')

    def test_history_preflight_replans_before_first_check(self):
        candidate, child = self.subtree_candidate()
        self.native_regeneration(child)
        self.concurrent_commit()
        remote = self.remote_head()
        p, a = self.run_gate(check="test -f concurrent.txt && test -f child/child.txt",
                             before="native")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(a["base_sha"], remote)
        self.assertEqual(len(a["history_replans"]), 1)
        self.assertEqual(a["history_replans"][0]["discarded_commit_sha"], candidate)
        self.assertEqual(a["history_replans"][0]["check_runs"], 0)
        self.assertEqual(a["history_replans"][0]["conflict_phase"], "before_check")
        self.assertEqual(a["history_replans"][0]["check_elapsed_ms"], 0)
        self.assertEqual(a["precheck_remote_sha"], remote)
        self.assertEqual(git(self.remote, "rev-parse", "main^1"), remote)
        self.assertEqual(git(self.remote, "rev-parse", "main^2"), child)
        self.assertEqual(a["validated_tree_sha"], a["final_tree_sha"])

    def test_history_push_race_replans_and_keeps_previous_junit(self):
        candidate, child = self.subtree_candidate()
        self.native_regeneration(child)
        git(self.root, "clone", "-q", str(self.remote), str(self.other))
        self.configure(self.other)
        (self.other / "concurrent.txt").write_text("remote\n")
        git(self.other, "add", ".")
        git(self.other, "commit", "-qm", "concurrent")
        remote = git(self.other, "rev-parse", "HEAD")
        command = (
            'if [ ! -f concurrent.txt ]; then git -C ' + shlex.quote(str(self.other))
            + ' push -q origin HEAD:main; fi; '
            'printf "<testsuite name=\\"%s\\"/>" "$(git rev-parse HEAD)" '
            '> "$RUNNER_TEMP/follow-main-junit.xml"'
        )
        p, a = self.run_gate(check=command, before="native", junit=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["check_runs"], 2)
        self.assertEqual(a["retry_count"], 1)
        self.assertEqual(a["history_replans"][0]["conflict_phase"], "after_check")
        self.assertEqual(a["check_elapsed_ms"], sum(row["elapsed_ms"] for row in a["check_history"]))
        self.assertEqual([row["commit_sha"] for row in a["check_history"]],
                         [candidate, self.remote_head()])
        old = self.root / "follow-main-attempts/1/follow-main-junit.xml"
        self.assertIn(candidate, old.read_text())
        self.assertIn(self.remote_head(), (self.root / "follow-main-junit.xml").read_text())
        self.assertEqual(a["history_replans"][0]["junit_commit_sha"], candidate)
        self.assertEqual(a["junit_commit_sha"], self.remote_head())
        self.assertEqual(git(self.remote, "rev-parse", "main^1"), remote)
        self.assertEqual(git(self.remote, "rev-parse", "main^2"), child)

    @unittest.skipUnless(os.name == "posix", "process-group cancellation requires POSIX")
    def test_stale_running_check_stops_and_replans_without_partial_junit(self):
        candidate, child = self.subtree_candidate()
        self.native_regeneration(child)
        self.concurrent_commit(push=False)
        expected = git(self.other, "rev-parse", "HEAD")
        command = (
            'if [ ! -f concurrent.txt ]; then '
            'printf "<partial" > "$RUNNER_TEMP/follow-main-junit.xml"; '
            'git -C ' + shlex.quote(str(self.other)) + ' push -q origin HEAD:main; '
            'exec sleep 60; fi; '
            'printf "<testsuite name=\\"%s\\"/>" "$(git rev-parse HEAD)" '
            '> "$RUNNER_TEMP/follow-main-junit.xml"'
        )
        p, a = self.run_gate(check=command, before="native", junit=True, probe_seconds=0.05)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        first, final = a["check_history"]
        self.assertEqual(first["commit_sha"], candidate)
        self.assertEqual(first["superseded_by"], expected)
        self.assertIsNone(first["exit_code"])
        self.assertEqual(a["history_replans"][0]["conflict_phase"], "during_check")
        self.assertIsNone(a["history_replans"][0]["junit_commit_sha"])
        self.assertFalse((self.root / "follow-main-attempts/1/follow-main-junit.xml").exists())
        self.assertEqual(git(self.remote, "rev-parse", "main^1"), expected)
        self.assertEqual(git(self.remote, "rev-parse", "main^2"), child)
        self.assertEqual(final["commit_sha"], self.remote_head())
        self.assertEqual(final["exit_code"], 0)
        self.assertIn(self.remote_head(), (self.root / "follow-main-junit.xml").read_text())
        self.assert_check_accounting(a, not_published=1, published_exact=1)

    def test_two_history_push_races_account_each_candidate_only_once(self):
        candidate, child = self.subtree_candidate()
        self.native_regeneration(child)
        self.concurrent_commit(push=False)
        first = git(self.other, "rev-parse", "HEAD")
        (self.other / "second.txt").write_text("second remote change\n")
        git(self.other, "add", ".")
        git(self.other, "commit", "-qm", "second concurrent update")
        second = git(self.other, "rev-parse", "HEAD")
        push = 'git -C ' + shlex.quote(str(self.other)) + ' push -q origin '
        command = (
            'if [ ! -f concurrent.txt ]; then ' + push + first + ':main; '
            'elif [ ! -f second.txt ]; then ' + push + second + ':main; fi; '
            'printf "<testsuite name=\\\"%s\\\"/>" "$(git rev-parse HEAD)" '
            '> "$RUNNER_TEMP/follow-main-junit.xml"'
        )
        p, a = self.run_gate(check=command, before="native", junit=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["check_runs"], 3)
        self.assertEqual(len(a["history_replans"]), 2)
        for archived, actual in zip(a["history_replans"], a["check_history"]):
            self.assertEqual(archived["check_runs"], 1)
            self.assertEqual(archived["check_elapsed_ms"], actual["elapsed_ms"])
            self.assertEqual(archived["last_check_commit_sha"], actual["commit_sha"])
            self.assertEqual(archived["junit_commit_sha"], actual["commit_sha"])
        self.assertEqual(a["history_replans"][0]["discarded_commit_sha"], candidate)
        self.assert_check_accounting(a, not_published=2, published_exact=1)
        self.assertEqual(a["check_publication"]["not_published"]["elapsed_ms"],
                         sum(row["elapsed_ms"] for row in a["check_history"][:-1]))
        self.assertEqual(git(self.remote, "rev-parse", "main^1"), second)
        self.assertEqual(git(self.remote, "rev-parse", "main^2"), child)

    def test_replanned_candidate_stale_before_check_has_no_previous_check_time(self):
        candidate, child = self.subtree_candidate()
        self.native_regeneration(child)
        self.concurrent_commit(push=False)
        first = git(self.other, "rev-parse", "HEAD")
        (self.other / "second.txt").write_text("second remote change\n")
        git(self.other, "add", ".")
        git(self.other, "commit", "-qm", "second concurrent update")
        second = git(self.other, "rev-parse", "HEAD")
        push = 'git -C ' + shlex.quote(str(self.other)) + ' push -q origin '
        regenerate = self.root / "regenerate.sh"
        regenerate.write_text(regenerate.read_text() +
                              'if [ ! -f second.txt ]; then ' + push + second + ':main; fi\n')
        command = (
            'if [ ! -f concurrent.txt ]; then ' + push + first + ':main; fi; '
            'printf "<testsuite name=\\\"%s\\\"/>" "$(git rev-parse HEAD)" '
            '> "$RUNNER_TEMP/follow-main-junit.xml"'
        )
        p, a = self.run_gate(check=command, before="native", junit=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(len(a["history_replans"]), 2)
        self.assertEqual(a["history_replans"][0]["discarded_commit_sha"], candidate)
        unchecked = a["history_replans"][1]
        self.assertEqual(unchecked["conflict_phase"], "before_check")
        self.assertEqual(unchecked["check_runs"], 0)
        self.assertEqual(unchecked["check_elapsed_ms"], 0)
        self.assertIsNone(unchecked["last_check_commit_sha"])
        self.assertIsNone(unchecked["junit_commit_sha"])
        self.assert_check_accounting(a, not_published=1, published_exact=1)
        self.assertEqual(git(self.remote, "rev-parse", "main^1"), second)
        self.assertEqual(git(self.remote, "rev-parse", "main^2"), child)

    def test_history_replan_refuses_changed_workflow_contract(self):
        candidate, child = self.subtree_candidate()
        self.native_regeneration(child)
        git(self.root, "clone", "-q", str(self.remote), str(self.other))
        self.configure(self.other)
        path = self.other / ".github/workflows/ci.yml"
        path.parent.mkdir(parents=True)
        path.write_text("name: new contract\n")
        git(self.other, "add", ".")
        git(self.other, "commit", "-qm", "changed workflow")
        git(self.other, "push", "-q", "origin", "HEAD:main")
        remote = self.remote_head()
        p, a = self.run_gate(before="native")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("workflow contract", a["error"])
        self.assertEqual(a["check_runs"], 0)
        self.assertEqual(self.remote_head(), remote)

    def test_precommitted_root_workflows_cannot_bypass_gate(self):
        self.add(".github/workflows/ci.yml", "name: changed\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "protected workflow")
        p, a = self.run_gate()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("protected root workflows", a["error"])
        self.assertEqual(a["check_runs"], 0)
        self.assertEqual(self.remote_head(), self.initial)

    def test_pull_request_preview_never_pushes(self):
        self.add()
        p, a = self.run_gate(event="pull_request", ref="refs/pull/42/merge")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "preview")
        self.assertFalse(a["pushed"])
        self.assert_check_accounting(a, preview=1)
        self.assertEqual(self.remote_head(), self.initial)
        self.assertEqual((self.root / "gate-output").read_text(), "")


if __name__ == "__main__":
    unittest.main()
