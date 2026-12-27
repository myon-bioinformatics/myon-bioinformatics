"""Use IRONMATE_CHECKOUT and tools on PATH to enable the real rendering test."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pysaiyanweboo as pswb
from pswlib import studio

from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "format-lab" / "pptx_bench.py"
FIXTURE = ROOT / "tests" / "fixtures" / "format-lab" / "native-table.md"
SPEC = importlib.util.spec_from_file_location("pptx_bench", CLI)
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)
VERIFY_SPEC = importlib.util.spec_from_file_location("format_lab_verify", CLI.with_name("verify.py"))
verify = importlib.util.module_from_spec(VERIFY_SPEC)
VERIFY_SPEC.loader.exec_module(verify)
CELLS = ("HeaderAlpha", "HeaderBeta", "RowOneAlpha", "RowOneBeta", "RowTwoAlpha", "RowTwoBeta")


class PptxBenchmarkTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.ironmate = Path(work.name)
        (self.ironmate / "ironmate.py").touch()
        self.output = self.ironmate / "result"

    def benchmark(self, *, generated=True, pipeline_exit=0, inspected=True, preview=True, pages=(1, 2),
                  render_error=None):
        argv = [str(FIXTURE), "--ironmate", str(self.ironmate), "--out", str(self.output)]
        if preview:
            argv.append("--preview")

        def run(command, **kwargs):
            if command[0] == sys.executable:
                self.assertEqual(Path(command[1]), self.ironmate / 'ironmate.py')
                self.assertEqual(command[2], 'pipeline')
                deck = Path(command[command.index("-o") + 1])
                if generated:
                    deck.write_bytes(b"generated PPTX")
                inspection = {"inspection": {"slides": [{"slide": 1}, {"slide": 2}]}}
                return subprocess.CompletedProcess(command, pipeline_exit,
                                                   json.dumps(inspection) if inspected else "{}", "")
            if render_error:
                raise render_error
            if command[0] == "soffice":
                (Path(command[-2]) / "slides.pdf").write_bytes(b"generated PDF")
            else:
                for number in pages:
                    Path(f"{command[-1]}-{number}.png").write_bytes(studio.studio_png_encode(64, 64, bytes((number * 64, 128, 192, 255)) * 4096))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(bench.subprocess, "run", side_effect=run):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = bench.main(argv)
        report = json.loads((self.output / "benchmark.json").read_text())
        self.assertEqual(code, report["exit_code"])
        return report

    def stages(self, report):
        return tuple(report[stage]["status"] for stage in ("generation", "inspection", "rendering"))

    def test_old_pipeline_script_is_not_a_fallback(self):
        (self.ironmate / "ironmate.py").unlink()
        (self.ironmate / "pptx_pipeline.py").touch()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            bench.main([str(FIXTURE), "--ironmate", str(self.ironmate),
                        "--out", str(self.output)])
        self.assertEqual(error.exception.code, 2)
        self.assertFalse(self.output.exists())

    def test_generation_failure(self):
        report = self.benchmark(generated=False, pipeline_exit=2)
        self.assertEqual(self.stages(report), ("failed", "not_run", "not_run"))
        self.assertEqual(report["exit_code"], 2)
        self.assertFalse((self.output / "slides.pptx").exists())

    def test_pipeline_failure_after_emitting_a_deck(self):
        report = self.benchmark(pipeline_exit=2)
        self.assertEqual(self.stages(report), ("passed", "failed", "not_run"))
        self.assertEqual(report["exit_code"], 2)

    def test_missing_inspection(self):
        report = self.benchmark(inspected=False)
        self.assertEqual(self.stages(report), ("passed", "failed", "not_run"))
        self.assertEqual(report["exit_code"], 1)

    def test_optional_rendering_is_unverified(self):
        report = self.benchmark(preview=False)
        self.assertEqual(self.stages(report), ("passed", "passed", "not_run"))
        self.assertEqual(report["status"], "unverified")
        self.assertEqual(report["exit_code"], 0)
        self.assertNotIn("preview_pages", report)

    def test_failed_rendering_matches_cli_exit(self):
        report = self.benchmark(render_error=FileNotFoundError("soffice"))
        self.assertEqual(self.stages(report), ("passed", "passed", "failed"))
        self.assertIn("soffice", report["rendering"]["error"])
        self.assertEqual(report["exit_code"], 1)
        self.assertTrue((self.output / "slides.pptx").is_file())
        self.assertNotIn("preview_pages", report)

    def test_missing_page_is_not_published(self):
        report = self.benchmark(pages=(1,))
        self.assertEqual(self.stages(report), ("passed", "passed", "page_count_mismatch"))
        self.assertEqual(report["exit_code"], 1)
        self.assertNotIn("preview_pages", report)
        self.assertFalse((self.output / "slide-1.png").exists())

    def test_wrong_page_index_fails_even_when_count_matches(self):
        report = self.benchmark(pages=(1, 3))
        self.assertEqual(self.stages(report), ("passed", "passed", "page_count_mismatch"))
        self.assertEqual(report["exit_code"], 1)

    def test_complete_rendering_records_order_and_hashes(self):
        report = self.benchmark()
        self.assertEqual(self.stages(report), ("passed", "passed", "passed"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual([entry["file"] for entry in report["preview_pages"]], ["slide-1.png", "slide-2.png"])
        for entry in report["preview_pages"]:
            self.assertEqual(entry["sha256"], bench.sha256(self.output / entry["file"]))

    def test_pptx_receipt_integrity_in_existing_offline_cli(self):
        report = self.benchmark()
        files = [self.output / entry["file"] for entry in report["preview_pages"]]
        self.assertEqual(verify.verify_report_files(report, FIXTURE, files[::-1])["pages"],
                         ["slide-1.png", "slide-2.png"])
        self.assertEqual(verify.verify_report_files(report, FIXTURE, files[:1])["reason"], "missing_png")
        bad_source = self.ironmate / "wrong.md"
        bad_source.write_text("different", encoding="utf-8")
        self.assertEqual(verify.verify_report_files(report, bad_source, files)["reason"], "source_sha256_mismatch")
        legacy = {**report, "schema": "format-lab-pptx/1"}
        self.assertTrue(verify.verify_report_files(legacy, FIXTURE, files)["match"])
        self.assertEqual(verify.pptx_stages({**legacy, "preview_error": "failed"})["rendering"], "failed")
        self.assertEqual(verify.pptx_stages({**report, "preview_pages": report["preview_pages"][:1]})["rendering"],
                         "page_count_mismatch")
        self.assertEqual(verify.pptx_stages({**report, "rendering": {"status": "not_run", "requested": False}})["rendering"],
                         "not_run")
        with self.assertRaises(ValueError):
            verify.pptx_stages({**report, "preview_pages": report["preview_pages"][::-1]})
        with self.assertRaises(ValueError):
            verify.verify_report_files(report, FIXTURE, [files[0], files[0]])
        # Test the actual offline CLI, not an independently rewritten parser.
        command = [sys.executable, str(CLI.with_name("verify.py")), str(self.output / "benchmark.json"),
                   "--source", str(FIXTURE), "--pages", *(str(path) for path in files[::-1])]
        proc = subprocess.run(command, capture_output=True, text=True, check=True, timeout=15)
        self.assertTrue(json.loads(proc.stdout)["match"])
        files[1].write_bytes(files[0].read_bytes())
        self.assertEqual(verify.verify_report_files(report, FIXTURE, files)["reason"], "png_sha256_mismatch")
        proc = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(json.loads(proc.stdout)["match"])

    def test_cli_requires_a_report_and_its_source(self):
        report = self.benchmark()
        verify_cli = CLI.with_name("verify.py")
        for argv in ([str(self.output / "benchmark.json")],                           # 🧾 --source is required
                     [str(FIXTURE), "--source", str(FIXTURE)]):                       # not a benchmark.json
            proc = subprocess.run([sys.executable, str(verify_cli), *argv], capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(proc.stdout, "")
        self.assertEqual(report["status"], "passed")


class FormatLabPageTests(unittest.TestCase):
    """🗃️ The format lab is one Markdown＋TOON manuscript (tools/format-lab/index.md), drawn for a page and a rich terminal."""

    MANUSCRIPT = CLI.with_name("index.md")
    CLIS = ("inspect_format.py", "pptx_bench.py", "verify.py")

    def blocks(self):
        from repo_cli import load_vendor_module
        markdown, structure = load_vendor_module("markdown"), load_vendor_module("json_structure")
        return [block for fence in markdown.extract_code_blocks(self.MANUSCRIPT.read_text(encoding="utf-8")) if fence["info"] == "toon"
                for block in structure.parse_toon(fence["code"])["blocks"]]

    def test_manuscript_names_every_cli_stage_and_reason_of_the_receipt(self):
        rows = {block.get("caption"): block["rows"] for block in self.blocks() if block["type"] == "table"}
        self.assertEqual([row[1] for row in rows["🧰 CLI"]], list(self.CLIS))                # 📄 every CLI, each once
        links = next(block["items"] for block in self.blocks() if block["type"] == "links")
        self.assertEqual([link["href"] for link in links], list(self.CLIS))
        tables = {caption: [row[0] for row in table] for caption, table in rows.items()}
        self.assertEqual([row.rsplit(" ", 1)[1] for row in tables["🧾 benchmark.json の 3 段階"]],
                         ["generation", "inspection", "rendering"])
        reasons = set(re.findall(r'"reason": "([a-z0-9_]+)"', CLI.with_name("verify.py").read_text(encoding="utf-8")))
        self.assertEqual(set(tables["🧾 verify.py の match: false"]), reasons)
        badges = next(block["items"] for block in self.blocks() if block["type"] == "badges")
        self.assertEqual({item["text"] if isinstance(item, dict) else item for item in badges}, verify.STATES)

    def test_page_zip_and_terminal_come_from_the_same_manuscript(self):
        from scripts import build_audit_pages as producer
        with tempfile.TemporaryDirectory() as work:
            stage = Path(work)
            producer.publish_markdown(stage, self.MANUSCRIPT, pswb, "tools/format-lab/index.html", title="🗃️ フォーマットラボ",
                                      bundle="format-lab.zip", beside=self.CLIS)
            folder = stage / "tools/format-lab"
            for name in ("index.md", *self.CLIS):
                self.assertEqual((folder / name).read_bytes(), self.MANUSCRIPT.with_name(name).read_bytes(), name)
            with ZipFile(folder / "format-lab.zip") as archive:                         # 📦 offline: the manuscript and its CLIs
                self.assertEqual(sorted(archive.namelist()), sorted(("index.md", *self.CLIS)))
                self.assertEqual(archive.read("verify.py"), CLI.with_name("verify.py").read_bytes())
            page = (folder / "index.html").read_text(encoding="utf-8")
            for href in ('href="index.md" download', 'href="format-lab.zip" download', 'href="../../favicon.ico"',
                         'src="../../pswb-scroll.js"', *(f'href="{name}"' for name in self.CLIS)):
                self.assertIn(href, page)
            self.assertNotIn("<script>", page.split("<main", 1)[1].split("</main>", 1)[0])      # 🌐 the page runs nothing of its own
            self.assertNotIn("```toon", page)
            for reason in ("source_sha256_mismatch", "missing_png", "unexpected_png", "png_sha256_mismatch"):
                self.assertIn(f"<td>{reason}</td>", page)
        terminal = producer.rich_markdown(self.MANUSCRIPT.read_text(encoding="utf-8"), terminal=True, color=False)
        self.assertNotIn("\x1b", terminal)
        for text in ("🗃️ フォーマットラボ", "│ 🧾 照合", "png_sha256_mismatch", "[page_count_mismatch]"):
            self.assertIn(text, terminal)
        self.assertNotIn("blocks[", terminal)                                            # 🖥️ drawn, not the TOON source


class NativeTableRenderingTests(unittest.TestCase):
    def test_markdown_to_visible_native_table(self):
        checkout = os.environ.get("IRONMATE_CHECKOUT")
        if not checkout:
            self.skipTest("Set IRONMATE_CHECKOUT to an Ironmate checkout with the #285 fix")
        required = ("marp", "soffice", "pdftoppm", "pdftotext")
        missing = [name for name in required if shutil.which(name) is None]
        if missing:
            self.fail("Missing rendering tools: " + ", ".join(missing))
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "result"
            result = run_cli(CLI, str(FIXTURE), "--ironmate", checkout,
                             "--table-slide", "2", "--preview", "--out", str(output),
                             timeout=500)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((output / "benchmark.json").read_text())
            self.assertEqual(report["rendering"]["status"], "passed")
            self.assertEqual(len(report["preview_pages"]), 2)
            for entry in report["preview_pages"]:
                self.assertEqual(entry["sha256"], bench.sha256(output / entry["file"]))
            with ZipFile(output / "slides.pptx") as package:
                slide = ElementTree.fromstring(package.read("ppt/slides/slide2.xml"))
                table = slide.find(".//{*}graphicData[@uri='http://schemas.openxmlformats.org/drawingml/2006/table']/{*}tbl")
                self.assertIsNotNone(table)
                self.assertEqual(tuple(node.text for node in table.findall(".//{*}t")), CELLS)
            # Only slide 2 has the native table. Marp renders the source table on slide 1.
            rendered = subprocess.check_output(["pdftotext", "-f", "2", "-l", "2",
                                                str(output / "slides.pdf"), "-"], text=True, timeout=20)
            for cell in CELLS:
                self.assertIn(cell, rendered.split())

