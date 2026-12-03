"""Both cross-version probes must produce successful, independently comparable evidence."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import compare_python_results as parity
from tools.compare_python_results import compare, main


class ResultComparisonTests(unittest.TestCase):
    def run_case(self, source, **case):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        script = work / "probe.py"
        script.write_text("import os, sys\nfrom pathlib import Path\n" + source, encoding="utf-8")
        return compare({"script": str(script), "args": [], **case}, sys.executable, sys.executable, 10)

    def test_success_with_stdin_and_isolated_tmp(self):
        result = self.run_case(
            'path = Path(os.environ["TMPDIR"]) / "unique"\n'
            'with path.open("x") as fh: fh.write("one writer")\n'
            'print(sys.stdin.read(), end="")', stdin="入力\n")
        self.assertEqual(result["stdout_bytes"], 7)
        self.assertEqual(result["output_files"], 0)

    def test_inline_api_probe(self):
        result = compare({"script": "-c", "args": ["print(6 * 7)"]}, sys.executable, sys.executable, 10)
        self.assertEqual(result["stdout_bytes"], 3)

    def test_candidate_exit_rejected_after_reference_success(self):
        with self.assertRaisesRegex(ValueError, "candidate failed: exit 7"):
            self.run_case('print("data"); sys.exit(7 if Path(os.environ["TMPDIR"]).parent.name == "candidate" else 0)')

    def test_matching_failures_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "reference failed: exit 5"):
            self.run_case('print("identical"); sys.exit(5)')

    def test_missing_evidence_rejected(self):
        for body, args, tree in (("pass", [], False), ("pass", ["{output}"], True),
                                 ("Path(sys.argv[1]).mkdir()", ["{output}"], True)):
            with self.subTest(body=body, tree=tree), self.assertRaisesRegex(ValueError, "empty|missing"):
                self.run_case(body, args=args, output_tree=tree)

    def test_stdout_mismatch(self):
        with self.assertRaisesRegex(ValueError, "stdout differs"):
            self.run_case('print(Path(os.environ["TMPDIR"]).parent.name)')

    def test_repeatable_candidates_share_one_reference_result(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        script = work / "probe.py"
        script.write_text(
            "import os\nfrom pathlib import Path\n"
            'role = Path(os.environ["TMPDIR"]).parent.name\n'
            'Path(__file__).with_name(role).touch(exist_ok=False)\n'
            'print("same output")\n', encoding="utf-8",
        )
        case = '{"script":"-c","args":["print(42)"]}'
        self.assertEqual(main([case, "--reference", sys.executable, "--candidate", sys.executable,
                               "--candidate", sys.executable]), 0)
        result = compare({"script": str(script), "args": []}, sys.executable, sys.executable, 10,
                         additional_candidates=[sys.executable])
        self.assertEqual(result["stdout_bytes"], len(b"same output\n"))
        self.assertEqual({item.name for item in work.iterdir()},
                         {"probe.py", "reference", "candidate", "candidate-2"})

    def test_second_candidate_mismatch_is_reported(self):
        case = {"script": "-c", "args": [
            "import os; from pathlib import Path; "
            'print(Path(os.environ["TMPDIR"]).parent.name == "candidate-2")',
        ]}
        with self.assertRaisesRegex(ValueError, "stdout differs .*candidate-2"):
            compare(case, sys.executable, sys.executable, 10, additional_candidates=[sys.executable])

    def test_trees_compare_paths_and_contents(self):
        setup = 'out = Path(sys.argv[1]); out.mkdir()\nrole = out.parent.name\n'
        result = self.run_case(setup + '(out / "data").write_bytes(b"\\xff")', args=["{output}"], output_tree=True)
        self.assertEqual(result["output_files"], 1)
        for body in ('(out / role).touch()', '(out / "data").write_text(role)'):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "output file .* differs"):
                self.run_case(setup + body, args=["{output}"], output_tree=True)

    def test_managed_candidates_use_one_install_and_canonical_commands(self):
        result = parity._cli_args.CommandResult(("uv",), 0, "", "", True)
        with patch.object(parity.sys, "version_info", (3, 15)), patch.object(
                parity, "run_command", return_value=result) as run:
            reference, candidates = parity.managed_commands("3.11 3.12 3.13 3.14")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0].argv,
                             ("uv", "python", "install", "3.11", "3.12", "3.13", "3.14"))
            self.assertEqual(reference.argv, (sys.executable,))
            self.assertEqual([cmd.argv for cmd in candidates],
                             [parity.uv_python_command(v).argv for v in ("3.11", "3.12", "3.13", "3.14")])

    def test_managed_candidates_fail_closed(self):
        with patch.object(parity.sys, "version_info", (3, 15)), patch.object(parity, "run_command") as run:
            for bad in ("", "3.x", "3.15", "3.12 3.12", "3.12\n3.13", "--python"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    parity.managed_commands(bad)
            run.assert_not_called()
        with patch.object(parity.sys, "version_info", (3, 12)), patch.object(parity, "run_command") as run:
            with self.assertRaisesRegex(ValueError, "3.15 driver"):
                parity.managed_commands("3.12")
            run.assert_not_called()
        result = parity._cli_args.CommandResult(("uv",), 1, "", "", True)
        with patch.object(parity.sys, "version_info", (3, 15)), patch.object(parity, "run_command", return_value=result):
            with self.assertRaisesRegex(ValueError, "installation failed"):
                parity.managed_commands("3.12")

    def test_command_comparison_preserves_non_utf8_output(self):
        executable = parity.Command((sys.executable,))
        case = {"script": "-c", "args": ["import sys; sys.stdout.buffer.write(bytes([255, 0, 10]))"]}
        result = compare(case, executable, executable, 10)
        self.assertEqual(result["stdout_bytes"], 3)
        self.assertEqual(result["stdout_sha256"], __import__("hashlib").sha256(bytes([255, 0, 10])).hexdigest())
