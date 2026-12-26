// Real project files, editor, HTTP and a fresh CLI. Only the native folder choices are supplied here.
const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const { chromium } = require("playwright");

const fixture = `
import json, os, sys, tempfile
from pathlib import Path
from framx import app, app_projects, projects, render, runs
from tests.helpers import make_video
with tempfile.TemporaryDirectory() as d:
    root = Path(d).resolve()
    runs.statuses = lambda: []
    os.environ.update(FRAMX_CACHE=d+"/before", FRAMX_DATA=d+"/notes", FRAMX_NO_BROWSER="1")
    source = make_video(root/"海岸.mp4", size="320x180")
    movie = root/"海边.mp4"
    render.render_timeline({"video":[{"source":str(source),"out":2}],
        "overlays":[{"text":"Coast","start":0,"end":1,"position":"top"}]},movie)
    projects.backup(movie, root/"Original")
    movie.unlink()
    source.unlink()
    os.environ.update(FRAMX_CACHE=d+"/after", FRAMX_DATA=d+"/data")
    (root/"Second").mkdir()
    def choose(prompt):
        other = root/"海边 backup"
        if "containing framx.json" in prompt: return other if other.exists() else root/"Original"
        if "source files" in prompt: return root/"海边 restored"/"media"
        if "restored" in prompt and other.exists(): return root/"Second"
        return root
    app_projects.choose = choose
    server = app.App()
    print(json.dumps([server.url(), str(root)]))
    sys.stdin.read()
    server.server.shutdown()
`;

async function test(browser, width, zh) {
  const app = spawn("python", ["-u", "-c", fixture], { stdio: ["pipe", "pipe", "inherit"] });
  const page = await browser.newPage({ viewport: { width, height: 920 }, reducedMotion: "reduce",
    locale: zh ? "zh-CN" : "en-US", colorScheme: width === 900 ? "light" : "dark", hasTouch: width < 400 });
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => { if (/Original|海岸|海边/.test(decodeURIComponent(r.url()))) errors.push("project path in URL"); });
  page.setDefaultTimeout(15000);
  const button = (en, cn) => page.getByRole("button", { name: zh ? cn : en, exact: true });
  const capture = async name => {
    await page.evaluate(() => document.fonts.ready);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.ok(await page.locator(".project-transfer").evaluate(node => node.scrollWidth <= node.clientWidth + 1));
    if (process.env.FRAMX_TEST_CAPTURE)
      await page.screenshot({path: process.env.FRAMX_TEST_CAPTURE + "/" + width + (zh ? "-zh-" : "-en-") + name + ".png"});
  };
  try {
    const [data] = await Promise.race([once(app.stdout, "data"), once(app, "exit").then(() => {throw Error("fixture stopped");})]);
    const [url, root] = JSON.parse(data);
    await page.goto(url);
    const choose = button("Restore backup…", "恢复备份…");
    const restore = button("Restore project", "恢复工程");
    await choose.press("Enter");
    await restore.waitFor();
    assert.ok(!fs.existsSync(root + "/海边 restored"));
    await capture("empty");
    await button("Cancel", "取消").press("Enter");
    assert.ok(await choose.evaluate(node => document.activeElement === node));
    await choose.press("Enter");
    await restore.press("Enter");
    await page.waitForURL(/#\/clip\/[0-9a-f]+$/);
    const loaded = page.url();
    await page.goto(loaded + "/export");
    const backup = button("Choose backup location…", "选择备份位置…");
    await backup.waitFor();
    if (width === 1440) {
      const format = page.locator('[data-sec="format"]');
      await format.locator("summary").first().click();
      await format.locator("select[aria-label=Shape]").selectOption("1080x1920");
      assert.ok(await backup.isDisabled());
      await button("Undo", "撤销").click();
      assert.ok(await backup.isEnabled());
    }
    await page.getByLabel(zh ? "包含原始素材" : "Include original files").uncheck();
    await backup.press("Enter");
    const confirm = button("Create backup", "创建备份");
    await confirm.waitFor();
    assert.ok(!fs.existsSync(root + "/海边 backup"));
    await page.locator(".project-transfer summary").press("Enter");
    await page.locator(".project-transfer").getByText(/海岸\.mp4$/).waitFor();
    await confirm.scrollIntoViewIfNeeded();
    await capture("preview");
    assert.doesNotMatch(await page.locator(".project-transfer").innerText(), /\b0\s+MB/);
    await page.locator(".project-transfer summary").press("Escape");
    await backup.press("Enter");
    await confirm.press("Enter");
    await page.locator(".project-transfer").getByRole("button",{name:zh ? "在访达中显示" : "Show in Finder"}).waitFor();
    assert.ok(!fs.existsSync(root + "/海边 backup/media"));
    assert.ok(fs.existsSync(root + "/海边 backup/framx.json"));
    await backup.press("Enter");
    await page.locator(".project-transfer [role=alert]").filter({hasText:zh ? "已存在" : "already exists"}).waitFor();
    await capture("conflict");
    await page.goto(url);
    await choose.press("Enter");
    await restore.waitFor();
    await capture("library");
    await restore.press("Enter");
    await page.waitForURL(/#\/clip\/[0-9a-f]+$/);
    assert.notEqual(loaded, page.url());
    const saved = JSON.parse(execFileSync("python", ["-m","framx","prepare-edit",root + "/Second/海边 restored/海边.mp4",
      "--mode","timeline","--json"], {encoding:"utf8",env:{...process.env,FRAMX_CACHE:root+"/after",FRAMX_DATA:root+"/data"}}));
    assert.equal(saved.timeline.overlays[0].text, "Coast");
    assert.equal(saved.timeline.video[0].source, root + "/海边 restored/media/1/海岸.mp4");
    assert.deepEqual(errors, []);
    console.log(width, zh ? "zh" : "en", "empty library, backup, cancel, conflict and reference restore passed");
  } catch (e) {
    console.error((await page.locator("body").innerText()).slice(-1200));
    throw e;
  } finally {
    await page.close();
    app.stdin.end();
  }
}

(async () => {
  const browser = await chromium.launch({channel:"chrome", args:["--disable-audio-output"]});
  try {
    for (const [width, zh] of [[1440, false], [900, true], [390, false], [390, true]]) await test(browser, width, zh);
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
