// Replay the shareable report offline. Optionally check the full screening on a machine with the trial movies.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

async function test(browser, folder, width, screening) {
  const page = await browser.newPage({ viewport: { width, height: 960 }, reducedMotion: "reduce" });
  const problems = [];
  page.setDefaultTimeout(8000);
  page.on("pageerror", e => problems.push(e.message));
  page.on("request", r => {
    if (!/^(file|blob):/.test(r.url())) problems.push(r.url().slice(0, 20));
  });
  const url = pathToFileURL(path.join(folder, "index.html")).href;
  const item = s => page.locator(s).first();
  const click = s => item(s).click();
  const fits = async () => assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  try {
    await page.goto(url + "#round-4/table");
    const edition = item(".edition");
    assert.equal(await edition.locator("a").count(), 3);
    assert.equal(await edition.locator('a[aria-current="page"]').getAttribute("href"), "#round-4/table");
    assert.doesNotMatch(await edition.innerText(), /NaN|undefined|Infinity/);
    await click('.edition a[href="#new-tasks/table"]');
    await page.waitForSelector('.edition a[aria-current="page"][href="#new-tasks/table"]');
    await click('.edition a[href="#round-4/table"]');
    await page.waitForSelector('.edition a[aria-current="page"][href="#round-4/table"]');
    await page.selectOption("#taskStage", "fresh");
    assert.equal(await page.locator("#taskCosts tbody tr").count(), 6);
    assert.equal(await item("#taskCosts [data-pair]").getAttribute("data-j"), "2");
    assert.match(await item("#taskCosts").innerText(), /新会话接手/);
    const time = await page.evaluate(() => window.STUDY.reports.find(r => r.tag === "round-4")
      .pairs[0].framx.turns[2].seconds.toFixed(1));
    assert.equal((await item("#taskCosts tbody td:nth-child(3)").innerText()).trim(), time + " s");
    await fits();
    await click("#taskCosts [data-pair]");
    await page.waitForURL(/#round-4\/films\/[^/]+\/field\/3\//);
    await click('[data-view="table"]');
    await page.selectOption("#taskStage", "follow_up");
    assert.equal(await item("#taskCosts [data-pair]").getAttribute("data-j"), "1");
    assert.match(await item("#taskCosts").innerText(), /两次修改合计/);
    await page.selectOption("#taskStage", "changes");
    await click("#mixHistory summary");
    assert.equal(await page.locator("#mixHistory tbody tr").count(), 5);
    assert.doesNotMatch(await item("#mixHistory").innerText(), /NaN|undefined|Infinity/);
    await fits();
    await click("#allRounds summary");
    await page.selectOption("#chartStage", "fresh");
    await page.selectOption("#chartMetric", "uncached");
    assert.equal(await page.locator(".runline").count(), await page.locator("#runs option").count());
    await click(".runline");
    assert.equal(await item("#chartStage").inputValue(), "fresh");
    assert.equal(await item("#chartMetric").inputValue(), "uncached");
    assert.equal(await item("#allRounds").evaluate(node => node.open), true);
    assert.doesNotMatch(await item("#table").innerText(), /NaN|undefined|Infinity/);
    await fits();
    await click("[data-pair]");
    await click('[data-turn="2"]');
    assert.match(page.url(), /\/films\/[^/]+\/[^/]+\/3\//);
    assert.ok((await item("#prompt").textContent()).length > 20);
    assert.equal(await page.locator(".note").count(), 2);
    await fits();
    await page.goto(url + "#round-12/table");
    await click("#secondPass summary");
    await page.selectOption("#orderStage", "fresh");
    await page.selectOption("#orderMetric", "uncached");
    assert.equal(await page.locator("#orderRows tbody [data-run]").count(), 12);
    assert.match(await item("#orderRows").innerText(), /新会话接手的未缓存输入/);
    assert.doesNotMatch(await item("#orderRows").innerText(), /NaN|undefined|Infinity/);
    const expected = await page.evaluate(() => {
      const report = window.STUDY.reports.find(r => r.tag === "round-11");
      const delta = report.summary.fresh.uncached.median_pct;
      return (delta > 0 ? "−" : delta < 0 ? "+" : "") + Math.abs(delta).toFixed(1) + "%";
    });
    assert.equal(await item("#orderRows tfoot td:nth-child(3)").textContent(), expected);
    await fits();
    await click("#orderRows tbody tr:first-child td:nth-child(3) button");
    await page.waitForURL(/#round-11\/films\/[^/]+\/field\/3\//);
    await page.goto(url + "#recheck/table");
    await click("#earlierBriefs summary");
    assert.equal(await page.locator("#earlierBriefs tbody tr").count(), 8);
    assert.doesNotMatch(await item("#earlierBriefs").innerText(), /NaN|undefined|Infinity/);
    await fits();
    await click("#earlierBriefs a");
    await page.waitForURL(/#new-tasks\/films\/[^/]+\/survey\/3\/1\/ab/);
    await page.waitForFunction(() => document.querySelector("#turns [aria-pressed=true]")?.dataset.turn === "2");
    await fits();
    if (screening) {
      await page.goto(url + "#round-4/films/f4/field/3/1/xy");
      await page.waitForFunction(() => {
        const players = [...document.querySelectorAll("video")];
        return players.length === 2 && players.every(v => v.readyState >= 2 && !v.seeking);
      });
      assert.equal(await page.locator(".note, #resumeProject").count(), 0);
      await page.selectOption("#speed", "0.5");
      await click("#play");
      await page.waitForFunction(() => [...document.querySelectorAll("video")]
        .every(v => !v.paused && v.playbackRate === 0.5 && v.currentTime > 0.12 && v.currentTime < 2));
      await click("#play");
      await fits();
      await click('[data-pick="X"]');
      await click("#nextVote");
      assert.match(page.url(), /\/field\/3\/2\/xy$/);
      assert.deepEqual(await page.locator("video").evaluateAll(movies => movies.map(v => v.playbackRate)), [0.5, 0.5]);
      await page.selectOption("#speed", "1");
      await click('[data-pick="Y"]');
      await click('[data-view="table"]');
      const [download] = await Promise.all([page.waitForEvent("download"), click("#exportVotes")]);
      const votes = JSON.parse(fs.readFileSync(await download.path()));
      assert.deepEqual(votes.map(r => r.choice).sort(), ["alone", "framx"]);
    } else {
      assert.equal(await page.locator("video, a[href$='.mp4'], #resumeProject").count(), 0);
      assert.ok(await item("#blind").isHidden());
      assert.ok(await item("#screen").isHidden());
      await page.reload();
      assert.equal(await item('[data-turn="2"]').getAttribute("aria-pressed"), "true");
    }
    await click('[data-view="method"]');
    await fits();
    assert.deepEqual(problems, []);
    console.log(width, screening ? "screening" : "metrics", "OK");
  } finally {
    await page.close();
  }
}

(async () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "framx-report-"));
  const folder = path.join(base, "viewer");
  const browser = await chromium.launch({ channel: "chrome", headless: true, args: ["--disable-audio-output"] });
  try {
    execFileSync("python", ["-m", "eval.codex_rounds.viewer", folder]);
    for (const width of [1280, 390, 320]) {
      await test(browser, folder, width, false);
      if (process.argv[2]) await test(browser, path.resolve(process.argv[2]), width, true);
    }
  } finally {
    await browser.close();
    fs.rmSync(base, { recursive: true, force: true });
  }
})().catch(e => {
  console.error(e);
  process.exitCode = 1;
});
