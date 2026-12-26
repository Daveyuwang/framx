// New clip to a motion title, a second shot, edit, undo, play, save and independent readback.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile
from pathlib import Path
from framx import app, runs, headless
from tests.helpers import make_music
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    bed = make_music(Path(root)/"Evening in the park - broadcast edition.wav", duration=1.5)
    app.pick = lambda kind: [str(bed)] if kind == "music" else []
    app.settings_path().parent.mkdir(exist_ok=True)
    app.settings_path().write_text(json.dumps({"clips":root+"/movies"}))
    server = app.App()
    print(server.url() + "#/new/description")
    for line in sys.stdin:
        output, = Path(root+"/movies").glob("*/*.mp4")
        result = headless.prepare_edit(output)
        print(json.dumps([result["version"],result["timeline"]]))
    server.server.shutdown()
`], {stdio:["pipe", "pipe", "inherit"]});

(async () => {
  const [raw] = await Promise.race([once(app.stdout, "data"), once(app, "exit").then(() => {throw Error("App exited");})]);
  const browser = await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  const errors = [];
  const page = await browser.newPage({viewport:{width:1440,height:900}, reducedMotion:"reduce", hasTouch:true, colorScheme:"dark"});
  page.setDefaultTimeout(9000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => { if (r.url().endsWith("/api/runs")) errors.push("started an agent"); });
  const button = name => page.getByRole("button", {name,exact:true});
  const capture = async name => {
    await page.evaluate(()=>document.fonts.ready);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      [...document.querySelectorAll("dialog[open],.motion-fields,.motion-row")].every(n => n.scrollWidth <= n.clientWidth+1)), name);
    if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE + "/" + name + ".png", fullPage:true});
  };
  const read = async () => {
    const result = once(app.stdout, "data");
    app.stdin.write("read\n");
    return JSON.parse((await result)[0].toString());
  };
  const preview = async () => {
    await page.waitForFunction(() => {
      const v = document.querySelector(".motion-picture video");
      return v && v.readyState >= 2 && v.style.opacity === "1";
    });
  };
  try {
    await page.goto(raw.toString().trim());
    await button("Motion title").press("Enter");
    await preview();
    await page.getByLabel("Supporting text").fill("An experiment in sound");
    await page.getByRole("textbox",{name:"Label",exact:true}).fill("FIELD NOTES  /  01");
    await preview();
    await capture("motion-desktop");
    await button("Play preview").click();
    await page.waitForFunction(() => {
      const v = document.querySelector(".motion-picture video");
      return !v.paused && v.currentTime > .1;
    });
    await button("Pause preview").click();
    await button("Marquee").press("Enter");
    await page.getByLabel("Headline", {exact:true}).fill("City lights");
    await page.getByLabel("Supporting text").fill("Live at the theatre");
    await preview();
    assert.equal(await button("Marquee").getAttribute("aria-pressed"),"true");
    await capture("motion-marquee");
    await button("Ripple").press("Enter");
    await page.getByLabel("Headline",{exact:true}).fill("Open water");
    await preview();
    assert.equal(await button("Ripple").getAttribute("aria-pressed"),"true");
    assert.equal(await page.getByLabel("Accent colour",{exact:true}).inputValue(),"#bcefe7");
    await capture("motion-ripple");
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("dialog[open]").count(),0);
    await page.emulateMedia({colorScheme:"light"});
    await page.setViewportSize({width:390,height:844});
    await button("Motion title").tap();
    await button("Wave").tap();
    await page.getByLabel("Title shape").selectOption("1080x1920");
    const title = page.getByLabel("Headline",{exact:true});
    await title.fill("");
    assert.ok(await button("Create clip").isDisabled());
    await title.fill("让声音流动");
    await page.getByLabel("Supporting text").fill("随时随地，听见细节。");
    await page.getByLabel("Title duration in seconds").fill("1.5");
    await preview();
    assert.ok(await page.locator(".motion-picture video").evaluate(v=>v.videoWidth < v.videoHeight));
    await capture("motion-mobile");
    await page.setViewportSize({width:320,height:700});
    await button("Marquee").tap();
    await preview();
    await capture("motion-320");
    await button("Ripple").tap();
    await title.fill("无界");
    await preview();
    await capture("motion-ripple-320");
    await title.fill("让声音流动");
    await button("Wave").tap();
    await preview();
    const follow = page.getByRole("checkbox", {name:"Move with the soundtrack"});
    await button("Add audio…").tap();
    await follow.waitFor();
    await preview();
    assert.ok(await follow.isChecked());
    await button("Bars").tap();
    await preview();
    assert.ok(await follow.isChecked());
    await capture("motion-bars-320");
    await button("Wave").tap();
    await preview();
    const picture = await page.locator(".motion-picture").boundingBox();
    const check = await follow.boundingBox();
    assert.ok(picture.y >= 0 && check.y + check.height < (await button("Create clip").boundingBox()).y);
    await capture("motion-audio-320");
    await page.getByLabel("Title duration in seconds").fill("2");
    assert.ok(await button("Create clip").isDisabled());
    await button("Remove audio").click();
    await preview();
    assert.equal(await follow.count(),0);
    await button("Add audio…").click();
    await follow.waitFor();
    await preview();
    assert.equal(await page.getByLabel("Title duration in seconds").inputValue(),"1.5");
    await button("Play with sound").click();
    await page.waitForFunction(() => {
      const v = document.querySelector(".motion-picture video");
      return !v.paused && !v.muted && v.currentTime > .1;
    });
    await button("Create clip").tap();
    await page.waitForURL(/#\/clip\//,{timeout:30000});
    await page.setViewportSize({width:1440,height:900});
    await button("Edit motion title").waitFor();
    const [first, tl] = await read();
    assert.equal(tl.video[0].title[0],"让声音流动");
    assert.equal(tl.video[0].motion.style,"wave");
    assert.equal(tl.video[0].motion.sync,"mix");
    assert.equal(tl.audio.length,1);
    assert.ok(tl.audio[0].source.endsWith("broadcast edition.wav"));
    assert.equal(tl.size,"1080x1920");
    await button("Edit motion title").click();
    await title.fill("流动的声音");
    await preview();
    assert.ok(await follow.isChecked());
    await capture("motion-mix-edit");
    await button("Apply changes").click();
    assert.ok(await button("Save and render").isEnabled());
    await button("Undo").click();
    assert.ok(await button("Save and render").isDisabled());
    await button("Redo").click();
    await page.locator('details[data-sec="overlays"] summary').click();
    await button("Add motion title").click();
    await button("Stack").click();
    await title.fill("Layer by layer");
    await page.getByLabel("Title duration in seconds").fill("1");
    await preview();
    await button("Add title").click();
    await button("Shots").click();
    assert.equal(await page.locator(".shot-tile").count(),2);
    await button("Save and render").click();
    await page.waitForFunction(()=>[...document.querySelectorAll("button")].some(b=>b.textContent.trim()==="Save and render" && b.disabled),
      undefined, {timeout:30000});
    const [second, saved] = await read();
    assert.notEqual(first,second);
    assert.equal(saved.video[0].motion.sync,"mix");
    assert.equal(saved.audio[0].source,tl.audio[0].source);
    assert.deepEqual(saved.video.map(c=>[c.title[0],c.motion.style]),[["流动的声音","wave"],["Layer by layer","stack"]]);
    await page.reload();
    await button("Edit motion title").waitFor();
    await page.waitForFunction(()=>document.querySelector(".screen video")?.readyState>=2);
    await capture("motion-edit");
    assert.deepEqual(errors,[]);
    console.log("Motion title preview, no-agent creation, touch, keyboard, undo and two-shot readback passed.");
  } catch(e) {
    console.error(errors,await page.evaluate(()=>document.body.innerText.slice(-650)));
    throw e;
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e.stack); process.exitCode = 1; }).finally(() => app.stdin.end());
