"""Use IRONMATE_CHECKOUT and tools on PATH to enable the real rendering test."""
from base64 import b64encode
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pysaiyanweboo as pswb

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
                    Path(f"{command[-1]}-{number}.png").write_bytes(pswb.studio_png_encode(64, 64, bytes((number * 64, 128, 192, 255)) * 4096))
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

    def test_format_lab_in_a_phone_browser(self):
        """📱 392×800, the published page and its offline ZIP: 🔗 the Markdown preview drops unsafe links, then 📦 a benchmark.json is
        trusted only with every page's PNG and matching SHA-256. PSWB_GIFS keeps format-lab-deck (pysaiyanweboo.gif_targets_from naming)."""
        try:
            from playwright.sync_api import expect, sync_playwright
        except ImportError:
            self.skipTest("Playwright is not installed")
        spec = importlib.util.spec_from_file_location("format_lab_build", ROOT / "tools/format-lab/build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        report = self.benchmark()
        images = [self.output / entry["file"] for entry in report["preview_pages"]]
        site, offline = build.publish(self.ironmate / "site"), self.ironmate / "offline"
        with ZipFile(site / "format-lab.zip") as archive:
            archive.extractall(offline)
        tricky = "\n".join(("| Link | Code |", "| --- | --- |", "| [bad](javascript:1) | `[hidden](./no)` |", "", "[guide][id]", "",
                            "[id]: ./manual", "", "~~~js", "<raw>", "~~~"))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 392, "height": 800})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                for root in (site, offline):                                       # 🔗 the same preview contract in both copies
                    page.goto((root / "index.html").as_uri())
                    page.locator("[data-fl-source]").fill(tricky)
                    preview = page.locator("[data-fl-preview]")
                    self.assertEqual(preview.locator("td").all_text_contents(), ["bad", "[hidden](./no)"])
                    self.assertEqual(preview.locator("pre code.language-js").text_content(), "<raw>\n")
                    self.assertNotRegex(page.locator("[data-fl-code]").text_content(), r'(?i)(?:href|src)="javascript:')
                    self.assertEqual(page.locator("[data-fl-refs] code").all_text_contents(), ["🌐 外部リンク　javascript:1", "📄 ファイル　./manual"])
                # Exercise the shipped ZIP, not a separately served successor.
                page.context.set_offline(True)
                original = FIXTURE.read_text(encoding="utf-8")
                another = "# 照合ノート\n\n[根拠](./notes.md)\n"
                sources = [("slides.md", original), ("notes.md", another)]
                documents = [
                    {"name": name, "source": source, "base64": b64encode(source.encode()).decode(), "state": "調査中"}
                    for name, source in sources
                ]
                documents[1]["checks"] = {"./notes.md": {"state": "完了", "note": "オフラインで確認"}}
                page.locator("[data-fl-import]").set_input_files({
                    "name": "workspace.json", "mimeType": "application/json",
                    "buffer": json.dumps({"version": 1, "documents": documents}).encode(),
                })
                page.get_by_role("button", name="置き換える").click()
                page.locator("[data-fl-docs]").select_option("1")
                expect(page.locator("[data-fl-source]")).to_have_value(another)
                with page.expect_download() as saved:
                    page.locator("[data-fl-export]").click()
                workspace = offline / "roundtrip.json"
                saved.value.save_as(workspace)
                restored = json.loads(workspace.read_text(encoding="utf-8"))
                self.assertEqual(restored["version"], 1)
                self.assertEqual([(d["name"], d["source"]) for d in restored["documents"]], sources)
                self.assertEqual(restored["documents"][1]["checks"], documents[1]["checks"])
                verify = [sys.executable, str(offline / "verify.py"), str(workspace)]
                checked = subprocess.run(verify, capture_output=True, text=True)
                self.assertEqual(checked.returncode, 0, checked.stderr)
                self.assertEqual([json.loads(line)["match"] for line in checked.stdout.splitlines()], [True, True])
                restored["documents"][1]["base64"] = b64encode(b"different").decode()
                workspace.write_text(json.dumps(restored), encoding="utf-8")
                checked = subprocess.run(verify, capture_output=True, text=True)
                self.assertEqual(checked.returncode, 1, checked.stderr)
                self.assertEqual([json.loads(line)["match"] for line in checked.stdout.splitlines()], [True, False])
                page.locator("[data-fl-docs]").select_option("0")

                # GIF evidence is an optional export, not a requirement for the real browser assertions.
                # The locked browser lane does not install Pillow.
                gif_dir = os.environ.get("PSWB_GIFS")
                cam = pswb.GifCamera(page) if gif_dir else None
                page.locator("[data-fl-source]").fill(FIXTURE.read_text(encoding="utf-8"))
                if cam is not None:
                    cam.hold(400)
                summary, deck, status = (page.locator(f"[data-fl-deck{part}]") for part in ("-summary", "", "-status"))

                def load(record, expected=None):                                  # 📦 import a benchmark.json from the first tab
                    page.locator(".ui-tab").first.click()
                    page.locator("[data-fl-pptx]").set_input_files({"name": "benchmark.json", "mimeType": "application/json",
                                                                     "buffer": json.dumps(record).encode()})
                    summary.wait_for(state="visible")
                    if expected:
                        self.assertRegex(summary.text_content(), expected)
                        self.assertFalse(deck.is_visible())
                    if cam is not None:
                        cam.hold(240)

                load({**report, "rendering": {"status": "not_run", "requested": False}, "preview_pages": []}, "最終描画 未実施")
                load({**report, "schema": "format-lab-pptx/1", "preview_error": "missing renderer"}, "構造検査 成功.*最終描画 失敗.*終了コード 0")
                load({**report, "preview_pages": report["preview_pages"][:1]}, "最終描画 ページ数不一致")
                load(report)
                self.assertEqual(status.text_content(), "PNG未照合")
                picker, shown = page.locator("[data-fl-deck-images]"), page.locator("[data-fl-deck-pages] img")
                picker.set_input_files(images[:1])
                page.get_by_text("PNGページ不足").wait_for()
                self.assertEqual(shown.count(), 0)
                if cam is not None:
                    cam.hold(240)
                picker.set_input_files([{"name": path.name, "mimeType": "image/png", "buffer": images[0].read_bytes()} for path in images])
                page.get_by_text("PNGのSHA-256不一致").wait_for()
                self.assertEqual(shown.count(), 0)
                if cam is not None:
                    cam.hold(240)
                picker.set_input_files(images[::-1])                                 # 🔀 any order: the pages sort by the report
                page.get_by_text("全2ページのPNGを照合済み").wait_for()
                self.assertEqual(page.locator("[data-fl-deck-pages] figcaption").all_text_contents(), ["1 / 2", "2 / 2"])
                deck.scroll_into_view_if_needed()
                if cam is not None:
                    cam.hold(400)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 392)
                self.assertEqual(errors, [])
                if cam is not None:
                    gif = pswb.encode_gif(cam.shots)
                    self.assertTrue(gif.startswith(b"GIF89a"))
                    pswb.gif_targets_from(gif_dir, ["format-lab-deck"])["format-lab-deck"].write_bytes(gif)

                # Reject invalid evidence before replacing the last record.
                notice = page.locator("[data-ui-formatlab] [data-ui-status-line]")

                def reject(record, message):
                    page.locator(".ui-tab").first.click()
                    page.locator("[data-fl-pptx]").set_input_files({
                        "name": "benchmark.json", "mimeType": "application/json",
                        "buffer": json.dumps(record).encode(),
                    })
                    expect(notice).to_have_text(message)
                    self.assertFalse(deck.is_visible())

                page.locator(".ui-tab").first.click()
                page.locator("[data-fl-source]").fill(original + "\nChanged")
                reject(report, "原稿が計測時と異なります")
                page.locator("[data-fl-source]").fill(original)
                reject({**report, "preview_pages": report["preview_pages"][::-1]},
                       "PNGのページ番号またはSHA-256が不正です")
                reject({**report, "rendering": {**report["rendering"], "requested": False}},
                       "描画の計測結果が矛盾しています")
                self.assertEqual(errors, [])
            finally:
                browser.close()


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

