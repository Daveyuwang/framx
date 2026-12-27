// Exercise the first session with an empty library and no editor agent installed.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile
from pathlib import Path
from framx import app, runs
from tests.helpers import make_video
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    src = make_video(Path(root)/"source.mp4",duration=6)
    app.settings_path().parent.mkdir(parents=True, exist_ok=True)
    app.settings_path().write_text(json.dumps({"clips":root+"/edits"}))
    runs.statuses = lambda: []
    app.pick = lambda kind: [str(src)]
    a = app.App()
    print(a.url())
    sys.stdin.read()
    a.server.shutdown()
`], { stdio: ["pipe", "pipe", "inherit"] });

(async () => {
  const [raw] = await Promise.race([once(app.stdout, "data"), once(app, "exit").then(() => { throw Error("App exited"); })]);
  const url = raw.toString().trim();
  // Keep the playback clock independent of a physical audio output on a headless Mac.
  const browser = await chromium.launch({channel: "chrome", args: ["--disable-audio-output"]});
  const errors = [];
  try {
    const page = await browser.newPage({reducedMotion: "reduce"});
    page.setDefaultTimeout(9000);
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {value:{writeText: async text => {window.lastCopy = text;}}});
    });
    page.on("pageerror", e => errors.push(e.message));
    page.on("request", r => { if (r.url().endsWith("/api/runs")) errors.push("Unexpected run"); });
    const button = name => page.getByRole("button", {name, exact:true});
    const capture = async name => {
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name);
      if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({
        path: process.env.FRAMX_TEST_CAPTURE + "/" + name + ".png", fullPage:true
      });
    };
    await page.goto(url);
    await button("Play sample").waitFor();
    await page.waitForFunction(() => document.querySelectorAll(".sample-strip img").length === 4 &&
      [...document.querySelectorAll(".starter img")].every(img => img.naturalWidth > 0));
    for (const width of [1440, 900, 390, 320]) for (const colorScheme of ["light", "dark"]) {
      await page.setViewportSize({width,height:844});
      await page.emulateMedia({colorScheme});
      await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r()))));
      assert.equal(await page.locator(".top").evaluate(n=>n.getBoundingClientRect().top),0);
      await capture("first-" + width + "-" + colorScheme);
    }
    await button("Product reveal").press("Enter");
    const brief = page.getByLabel("Video brief");
    assert.match(await brief.inputValue(), /pocket speaker/);
    const request = "做一条沿街看夜景的短片 / 12s";
    await brief.fill(request);
    await brief.press("Control+Enter");
    assert.equal(await brief.inputValue(), request);
    assert.ok(!decodeURIComponent(page.url()).includes(request));
    assert.equal(await page.locator("button[type=submit]").evaluate(b => b.disabled && b.hidden), true);
    const copy = button("Copy for agent");
    assert.ok(await copy.evaluate(b => b.getBoundingClientRect().bottom <= innerHeight));
    await copy.click();
    const prompt = await page.evaluate(() => window.lastCopy);
    assert.ok(prompt.includes(request) && prompt.startsWith("$framx"));
    assert.deepEqual(Object.keys(JSON.parse(prompt.match(/^Library (.*)$/m)[1])).sort(),["FRAMX_CACHE","FRAMX_DATA"]);
    assert.ok(!prompt.includes(new URL(url).searchParams.get("k")));
    await page.locator(".brief-options > summary").press("Enter");
    await page.getByRole("checkbox", {name: "Show me a plan before making anything"}).check();
    await copy.press("Enter");
    assert.match(await page.evaluate(()=>window.lastCopy),/Wait for my reply/);
    await page.getByRole("link", {name:"Settings",exact:true}).click();
    await page.waitForURL("**/#/settings");
    await page.goBack();
    assert.equal(await page.getByLabel("Video brief").inputValue(), request);
    await page.getByRole("button", {name:/Play shot 3/}).press("Enter");
    await page.waitForFunction(() => {
      const v = document.querySelector(".starter video");
      return v && !v.paused && v.currentTime > 4.5;
    });
    await page.setViewportSize({width:1440,height:900});
    await button("Edit sample").click();
    await page.waitForURL(/#\/clip\//, {timeout:30000});
    await page.locator(".clip.v").first().waitFor();
    assert.equal(await page.locator(".clip.v").count(), 4);
    await page.waitForLoadState("networkidle");
    await capture("sample-edit");
    const ctx = await browser.newContext({hasTouch:true, viewport:{width:390,height:844}, reducedMotion:"reduce"});
    const phone = await ctx.newPage();
    phone.on("pageerror", e => errors.push(e.message));
    const tap = name => phone.getByRole("button",{name,exact:true}).tap();
    await phone.goto(url);
    let resume;
    const slow = new Promise(resolve=>{resume=resolve;});
    await phone.route("**/api/agents", async route=>{await slow; await route.continue();});
    await tap("Choose a file…");
    await phone.locator(".brief-options > summary").tap();
    assert.equal(await phone.getByLabel("Length in seconds").inputValue(),"6");
    await phone.getByLabel("Length in seconds").fill("18");
    await phone.getByText(/A longer cut may need extra material/).waitFor();
    await phone.getByText("Checking connected agents…").waitFor();
    await phone.evaluate(() => Object.defineProperty(navigator, "clipboard", {value: null}));
    await tap("Copy for agent");
    const fallback = phone.getByLabel("Text for your agent");
    assert.match(await fallback.inputValue(), /source\.mp4/);
    assert.ok(await fallback.evaluate(e => e.readOnly && e.selectionEnd === e.value.length));
    resume();
    await phone.getByText(/Paste your brief/).waitFor({state:"hidden"});
    await phone.getByText(/connect an agent/).waitFor();
    assert.equal(await phone.getByLabel("Length in seconds").inputValue(),"18");
    assert.ok(await fallback.isVisible());
    await phone.getByLabel("Length in seconds").fill("6");
    assert.ok(await fallback.isHidden());
    await tap("Quick cut");
    await phone.getByLabel("Start in seconds").waitFor();
    await phone.waitForFunction(() => Array.from(document.querySelectorAll(".trim-pictures img")).every(i => i.naturalWidth > 0));
    const handle = phone.getByRole("slider", {name:"Trim start"});
    await handle.press("ArrowRight");
    assert.equal(await phone.getByLabel("Start in seconds").inputValue(), "0.033");
    await tap("Undo");
    for (const slider of [handle, phone.getByLabel("Source playhead")]) {
      await slider.focus();
      for (let i=0;i<30;i++) await phone.keyboard.press("ArrowRight");
      assert.equal(await phone.getByLabel("Source playhead").inputValue(), "1");
      await phone.waitForFunction(() => {
        const v = document.querySelector(".cut-picture video");
        return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - 1) < .001;
      });
      await phone.keyboard.press("Home");
    }
    assert.equal(await phone.getByLabel("Start in seconds").inputValue(), "0");
    const dragHandle = async (fn) => {
      const b = await handle.boundingBox();
      await fn(b.x + b.width/2, b.y + b.height/2);
      assert.ok(+await phone.getByLabel("Start in seconds").inputValue() > 0.5);
      await tap("Undo");
      assert.equal(await phone.getByLabel("Start in seconds").inputValue(),"0");
    };
    await dragHandle(async (x,y) => {
      await phone.mouse.move(x, y);
      await phone.mouse.down();
      await phone.mouse.move(x+50, y, {steps: 6});
      await phone.mouse.up();
    });
    const touch = await ctx.newCDPSession(phone);
    await dragHandle(async (x,y) => {
      const finger = (type, delta) => touch.send("Input.dispatchTouchEvent", {
        type, touchPoints: type === "touchEnd" ? [] : [{x:x+delta, y}]
      });
      await finger("touchStart", 0);
      await finger("touchMove", 30);
      await finger("touchMove", 60);
      await finger("touchEnd");
    });
    await phone.getByLabel("Source playhead").fill("3");
    await tap("Add range");
    assert.equal(await phone.locator(".cut-list li").count(),2);
    await tap("Undo");
    await phone.getByLabel("Source playhead").fill("2");
    await tap("Split here");
    await tap("Move range 2 earlier");
    await tap("Undo");
    await tap("Redo");
    await tap("Remove range 2");
    await phone.getByLabel("End in seconds").fill("5");
    await phone.getByLabel("End in seconds").press("Enter");
    await phone.getByText("1 range, 3.0 s").waitFor();
    await tap("Play cut");
    await phone.waitForFunction(() => document.querySelector(".cut-picture video")?.currentTime > 2);
    await tap("Stop");
    assert.ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    if (process.env.FRAMX_TEST_CAPTURE) {
      await phone.evaluate(()=>scrollTo(0,0));
      await phone.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/cut-mobile.png",fullPage:true});
    }
    const created = phone.waitForResponse(r=>r.url().endsWith("/cut"));
    await tap("Create cut");
    const {id} = await (await created).json();
    await phone.waitForURL("**/#/clip/"+id);
    const result = await (await ctx.request.get(new URL("/api/clips/"+id, url).href)).json();
    assert.equal(result.clips.length,1);
    assert.equal(result.duration,3);
    assert.deepEqual(errors, []);
    console.log("Offline first visit, sample playback and edits, brief handoff and Quick cut passed.");
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => app.stdin.end());
