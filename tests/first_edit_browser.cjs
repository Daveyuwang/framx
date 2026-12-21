// Real picker response, real run creation. Stub the OS dialog and subscription worker.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const fixture = String.raw`
import json, os, sys, tempfile
from pathlib import Path
from framx import app, local_cut, runs

with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    app.settings_path().parent.mkdir(parents=True, exist_ok=True)
    app.settings_path().write_text(json.dumps(dict(agent="codex", access="full", clips=root+"/edits")))
    app.pick = lambda kind: [str(local_cut.MOVIE)]
    runs.statuses = lambda: [dict(id=k, name=runs.NAMES[k], ready=True) for k in ("codex", "claude")]
    def start(run):
        assert Path(run.meta["video"]).samefile(local_cut.MOVIE)
        assert run.meta["agent"] == "codex" and run.meta["want"].startswith("Keep")
        run.finish_turn("done",True,"Request received",secs=1)
    runs.start = start
    a = app.App()
    print(a.url())
    sys.stdin.read()
    a.server.shutdown()
`;

async function flow(browser, width, scheme) {
  const server = spawn("python", ["-u", "-c", fixture], {stdio:["pipe","pipe","inherit"]});
  const touch = width === 390;
  const ctx = await browser.newContext({hasTouch:touch, isMobile:touch, reducedMotion:"reduce", colorScheme:scheme,
    viewport:{width,height:844}});
  try {
    const [raw] = await Promise.race([once(server.stdout, "data"),
      once(server,"exit").then(()=> {throw Error("First edit fixture stopped");})]);
    const page = await ctx.newPage();
    const errors = [], posts = [], taps = [];
    page.setDefaultTimeout(9000);
    page.on("pageerror", e => errors.push(e.message));
    page.on("request", r => { if (r.url().endsWith("/api/runs")) posts.push(r.postDataJSON()); });
    await page.goto(raw.toString().trim());
    const options = page.locator(".brief-options");
    const summary = options.locator("summary");
    const button = name => page.getByRole("button", {name, exact:true});
    const action = async target => touch ? target.tap() : target.click();
    const submit = button("Make the clip");
    const text = page.getByLabel("Video brief");
    const want = "Keep the wide shot and the dial. Leave the sound alone.";
    const send = async () => {
      const sent = page.waitForResponse(r=>r.url().endsWith("/api/runs"));
      await action(submit);
      return (await sent).status();
    };
    await submit.waitFor();
    assert.equal(await options.evaluate(o=>o.open), false);
    assert.equal(await options.locator("#len").isVisible(), false);
    await action(button("Choose a file…"));
    taps.push("choose");
    await page.locator(".chosen-file img").waitFor();
    assert.ok(await text.evaluate(t=>t===document.activeElement));
    await text.fill(want);
    taps.push("describe");
    await page.waitForFunction(()=>document.querySelector(".chosen-file img")?.naturalWidth > 0);
    assert.match(await summary.innerText(), /12 s · 1 clip · Source · Codex · Review off/);
    assert.equal(await options.evaluate(o=>o.open), false);
    assert.equal(await page.getByText("full access", {exact:true}).isVisible(), true);
    assert.equal(posts.length, 0);
    assert.ok(await submit.evaluate(b=>b.getBoundingClientRect().bottom<=innerHeight &&
      document.documentElement.scrollWidth<=innerWidth));
    if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({
      path:process.env.FRAMX_TEST_CAPTURE + "/ready-" + width + "-" + scheme + ".png",fullPage:true
    });
    if (width === 900) {
      // A failed submission preserves the draft. The disclosure also reflects every changed setting.
      await page.route("**/api/runs", r=>r.fulfill({status:503,json:{error:"Subscription busy"}}),{times:1});
      assert.equal(await send(),503);
      await page.getByText("Subscription busy").waitFor();
      assert.equal(await text.inputValue(),want);
      await summary.press("Enter");
      await action(button("The pictures"));
      await action(button("1:1"));
      await action(button("2"));
      await action(page.getByRole("radio",{name:/Claude Code/}));
      await page.locator("#len").fill("8");
      assert.match(await summary.innerText(),/8 s · 2 clips · 1:1 · Claude Code · Review off · Pictures/);
      await action(button("1"));
      await action(page.getByRole("radio",{name:/Codex/}));
      await action(page.locator(".first-review input"));
      await summary.press("Enter");
      assert.match(await summary.innerText(),/Review on/);
      assert.match(await page.locator(".review-notice").innerText(),/Codex.*sample frames.*one call/);
      await action(button("Remove " + await page.locator(".chosen-file b").innerText()));
      assert.equal(await text.inputValue(),want);
      assert.equal(await page.locator(".chosen-file").isVisible(),false);
      await action(button("Choose a file…"));
      await page.locator(".chosen-file img").waitFor();
      assert.match(await summary.innerText(),/Review off/);
    }
    assert.equal(await send(),200);
    taps.push("submit");
    await page.waitForURL(/#\/run\//);
    assert.equal(posts.length, width === 900 ? 2 : 1);
    assert.equal(posts.at(-1).want, want);
    assert.ok(posts.at(-1).video);
    assert.equal(posts.at(-1).review_first_cut, undefined);
    assert.equal(posts.at(-1).count,1);
    assert.equal(posts.at(-1).length,width===900 ? "8" : 12);
    assert.deepEqual(errors, []);
    console.log(width, scheme, width===900 ? "recovered" : taps.join(", "));
  } finally {
    await ctx.close();
    server.stdin.end();
    if (server.exitCode === null) await once(server,"exit");
    assert.equal(server.exitCode,0);
  }
}

(async () => {
  const browser = await chromium.launch({channel:"chrome"});
  try {
    for (const w of [1440,390,900]) for (const s of ["light","dark"]) await flow(browser,w,s);
  } finally { await browser.close(); }
})().catch(e=>{ console.error(e); process.exitCode=1; });
