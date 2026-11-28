"""Offline regression tests for scripts/follow_main_guard.py (unittest, no deps)."""
from __future__ import annotations

import json
import os
from pathlib import Path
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

    def run_gate(self, check="true", event="schedule", ref="refs/heads/main"):
        audit = self.root / "audit.json"
        env = os.environ.copy()
        env.update({"CHECK": check, "GITHUB_EVENT_NAME": event,
                    "GITHUB_REF": ref, "RUNNER_TEMP": str(self.root)})
        p = subprocess.run([sys.executable, "-S", str(SCRIPT),
                            "--audit", str(audit),
                            "--regenerate", str(self.root / "regenerate.sh"),
                            "--source-sha", self.initial,
                            "--tool-sha", "a" * 40,
                            "--follow-json", str(self.root / "follow.json")],
                           cwd=self.repo, env=env, capture_output=True, text=True)
        return p, json.loads(audit.read_text())

    def add(self, path="changed.txt", text="change\n"):
        dest = self.repo / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)

    def remote_head(self):
        return git(self.remote, "rev-parse", "refs/heads/main")

    def concurrent_commit(self, empty=False):
        git(self.root, "clone", "-q", str(self.remote), str(self.other))
        self.configure(self.other)
        if empty:
            git(self.other, "commit", "-q", "--allow-empty", "-m", "concurrent")
        else:
            (self.other / "concurrent.txt").write_text("remote\n")
            git(self.other, "add", ".")
            git(self.other, "commit", "-q", "-m", "concurrent")
        git(self.other, "push", "-q", "origin", "HEAD:main")

    def test_normal_push_checks_once_and_records_tree(self):
        self.add()
        p, a = self.run_gate()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "pushed")
        self.assertEqual(a["check_runs"], 1)
        self.assertEqual(a["final_tree_sha"], a["validated_tree_sha"])
        self.assertEqual(self.remote_head(), a["final_commit_sha"])
        self.assertTrue(a["sources"])

    def test_no_change_skips_check_and_push(self):
        p, a = self.run_gate(check="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "unchanged")
        self.assertEqual(a["check_runs"], 0)
        self.assertEqual(self.remote_head(), self.initial)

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

    def test_empty_commit_rebase_skips_second_check(self):
        self.add()
        self.concurrent_commit(empty=True)
        p, a = self.run_gate()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["check_runs"], 1)

    def test_regeneration_failure_blocks_push(self):
        self.add()
        self.concurrent_commit()
        (self.root / "regenerate.sh").write_text("exit 9\n")
        p, a = self.run_gate()
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(a["status"], "failed")
        self.assertNotEqual(self.remote_head(), a.get("final_commit_sha"))

    def test_pull_request_preview_never_pushes(self):
        self.add()
        p, a = self.run_gate(event="pull_request", ref="refs/pull/42/merge")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(a["status"], "preview")
        self.assertFalse(a["pushed"])
        self.assertEqual(self.remote_head(), self.initial)


if __name__ == "__main__":
    unittest.main()
