"use strict";

// Run against a native-table.md benchmark generated with --preview --table-slide 2.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const os = require("node:os");
const { execFileSync } = require("node:child_process");
const { pathToFileURL } = require("node:url");

const resultDir = process.env.FORMAT_LAB_PPTX_RESULT;

test("PPTX evidence needs a complete, hash-matching set of rendered images", {
  skip: resultDir ? false : "Set FORMAT_LAB_PPTX_RESULT to a rendered native-table benchmark directory",
}, async () => {
  const { chromium } = require(process.env.PLAYWRIGHT_NODEJS_PATH || "playwright");
  const source = fs.readFileSync(path.join(__dirname, "fixtures/format-lab/native-table.md"), "utf8");
  const report = JSON.parse(fs.readFileSync(path.join(resultDir, "benchmark.json"), "utf8"));
  assert.equal(report.rendering.status, "passed");
  assert.equal(report.preview_pages.length, 2);
  const images = report.preview_pages.map(entry => path.join(resultDir, entry.file));
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    const page = await browser.newPage();
    // 🗃️ the page is PySaiyanWeBoo's formatlab component: build.py writes it (with the CLIs beside it) into a fresh folder
    const site = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "format-lab-")), "site");
    execFileSync(process.env.PYTHON || "python3", [path.join(__dirname, "../tools/format-lab/build.py"), site], { stdio: "inherit" });
    await page.goto(pathToFileURL(path.join(site, "index.html")).href);
    await page.locator("[data-fl-source]").fill(source);

    async function importReport(record) {
      await page.locator(".ui-tab").first().click();
      await page.locator("[data-fl-pptx]").setInputFiles({
        name: "benchmark.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(record)),
      });
      await page.locator("[data-fl-deck-summary]").waitFor({ state: "visible" });
    }

    await importReport({ ...report, rendering: { status: "not_run", requested: false }, preview_pages: [] });
    assert.match(await page.locator("[data-fl-deck-summary]").textContent(), /最終描画 未実施/);
    assert.equal(await page.locator("[data-fl-deck]").isVisible(), false);

    await importReport({ ...report, schema: "format-lab-pptx/1", preview_error: "missing renderer" });
    assert.match(await page.locator("[data-fl-deck-summary]").textContent(), /構造検査 成功.*最終描画 失敗.*終了コード 0/);
    assert.equal(await page.locator("[data-fl-deck]").isVisible(), false);

    await importReport({ ...report, preview_pages: report.preview_pages.slice(0, 1) });
    assert.match(await page.locator("[data-fl-deck-summary]").textContent(), /最終描画 ページ数不一致/);
    assert.equal(await page.locator("[data-fl-deck]").isVisible(), false);

    await importReport(report);
    assert.equal(await page.locator("[data-fl-deck-status]").textContent(), "PNG未照合");

    const picker = page.locator("[data-fl-deck-images]");
    await picker.setInputFiles(images.slice(0, 1));
    await page.getByText(/PNGページ不足/).waitFor();
    assert.equal(await page.locator("[data-fl-deck-pages] img").count(), 0);

    await picker.setInputFiles([
      { name: path.basename(images[0]), mimeType: "image/png", buffer: fs.readFileSync(images[0]) },
      { name: path.basename(images[1]), mimeType: "image/png", buffer: fs.readFileSync(images[0]) },
    ]);
    await page.getByText(/PNGのSHA-256不一致/).waitFor();
    assert.equal(await page.locator("[data-fl-deck-pages] img").count(), 0);

    await picker.setInputFiles(images.slice().reverse());
    await page.getByText("全2ページのPNGを照合済み").waitFor();
    assert.deepEqual(await page.locator("[data-fl-deck-pages] figcaption").allTextContents(), ["1 / 2", "2 / 2"]);
  } finally {
    await browser.close();
  }
});

test("published page and offline ZIP preserve the Markdown preview contract", async () => {
  const { chromium } = require(process.env.PLAYWRIGHT_NODEJS_PATH || "playwright");
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "formatlab-contract-"));
  const python = process.env.PYTHON || "python3";
  const site = path.join(temp, "site");
  const offline = path.join(temp, "offline");
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    execFileSync(python, [path.join(__dirname, "../tools/format-lab/build.py"), site]);
    execFileSync(python, ["-m", "zipfile", "-e", path.join(site, "format-lab.zip"), offline]);
    const source = [
      "| Link | Code |", "| --- | --- |", "| [bad](javascript:1) | `[hidden](./no)` |",
      "", "[guide][id]", "", "[id]: ./manual", "", "~~~js", "<raw>", "~~~",
    ].join("\n");
    for (const root of [site, offline]) {
      const page = await browser.newPage();
      await page.goto(pathToFileURL(path.join(root, "index.html")).href);
      await page.locator("[data-fl-source]").fill(source);
      const preview = page.locator("[data-fl-preview]");
      assert.deepEqual(await preview.locator("td").allTextContents(), ["bad", "[hidden](./no)"]);
      assert.equal(await preview.locator("pre code.language-js").textContent(), "<raw>\n");
      const exported = await page.locator("[data-fl-code]").textContent();
      assert.doesNotMatch(exported, /(?:href|src)="javascript:/i);
      assert.deepEqual(await page.locator("[data-fl-refs] code").allTextContents(), [
        "🌐 外部リンク　javascript:1", "📄 ファイル　./manual",
      ]);
      await page.close();
    }
  } finally {
    await browser.close();
    fs.rmSync(temp, { recursive: true, force: true });
  }
});
