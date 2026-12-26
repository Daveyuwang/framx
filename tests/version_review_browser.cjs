// Reopen a delivery in a fresh server, then repair just one size at the reviewed frame.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { execFileSync, spawn } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { chromium } = require("playwright");

const app = spawn("python", ["-u", "-c", `
import json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from framx import app, headless, runs, versions
from tests.helpers import make_video
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src = make_video(Path(root)/"Camera.mp4",duration=4)
    out = Path(root)/"Original.mp4"
    headless.edit_video(out, video=src, fps="30000/1001", cuts=[[0,2],[2,4]], sidecars="none",
        add_text={"text":"Alex\\\\nHost", "start":.5, "end":1.5, "position":"bottom-left", "style":"lower-third"},
        subtitles=[{"start":2.2,"end":3.1,"text":"Check this long line"},{"start":0,"end":.45,"text":"Hi"}])
    problems = [{"kind":"subject_cut","at":3.25,"end":3.75,"track":{"kind":"video","index":1},
                 "facts":{"side":"left"},"title":"Crop","detail":"Left edge"},
                {"kind":"caption_unread","at":None,"title":"Check","detail":"Inspect the captions."}]
    with patch("framx.delivery._full_check",side_effect=[{"scope":"full","findings":problems},{"scope":"full","findings":[]}]):
        result = versions.deliver_versions(out, Path(root)/"Set", ["360x640","480x480"], fit="pad", check="full")
    server=app.App()
    print(json.dumps([server.clip_url(out)+"/export",result]))
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async()=>{
  const [raw] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
  const [url, result] = JSON.parse(raw.toString());
  const [tall, square] = result.versions;
  const [crop, plate, caption] = result.review_points;
  assert.deepEqual(result.review_points.map(p=>p.reason),["finding","name_plate","subtitle"]);
  const master = readFileSync(result.source), sibling = readFileSync(square.output);
  const browser = await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:890},reducedMotion:"reduce"});
    const errors = [];
    page.on("pageerror",e=>errors.push(e.message));
    await page.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{writeText:async value=>{window.copy=value;}}}));
    page.setDefaultTimeout(10000);
    const tabs = page.locator(".versions-done .review-times button");
    const still = page.locator(".versions-done .review-still");
    const bar = page.locator(".review-pin");
    const at = async frame=>{
      await page.waitForFunction(f=>{
        const v = document.querySelector(".stage .screen > video");
        return v?.readyState >= 2 && !v.seeking && Math.floor(v.currentTime*30000/1001) === f;
      }, frame);
    };
    await page.goto(url);
    await tabs.first().waitFor();
    assert.match(await page.locator(".review-reason").textContent(),/left/);
    await page.locator(".review-report summary").click();
    assert.equal(await page.locator(".review-issues > div").count(),2);
    const player = page.locator(".stage .screen > video");
    await player.evaluate(v=>{ v.muted = true; return v.play(); });
    await page.locator(".review-issues button").press("Enter");
    const modal = page.locator(".review-dialog");
    await modal.waitFor();
    assert.ok(await player.evaluate(v=>v.paused), "the editor must not play through a comparison");
    await modal.locator(".review-still").first().press("Enter");
    await bar.waitFor();
    await at(crop.frame);
    await page.locator('.clip.v.selected[data-draft="1"]').waitFor();
    await page.goBack();
    await tabs.nth(2).press("Enter");
    await still.nth(1).press("Enter");
    await at(caption.frame);
    await page.locator('.clip.subtitle.selected[data-track-subtitle="0"]').waitFor();
    assert.equal(await page.locator(".subtitle-editor textarea").inputValue(),"Check this long line");
    await page.goBack();
    await tabs.nth(1).click();
    await still.first().click();
    await at(plate.frame);
    await page.locator('[data-track-overlay="0"].selected').waitFor();
    assert.ok((await bar.locator("button").first().getAttribute("title")).includes("Frame "+plate.frame));
    const targetURL = page.url();
    const position = page.locator('[data-overlay="0"] .layer-position select');
    assert.equal(await position.inputValue(),"bottom-left");
    const copy = bar.getByRole("button",{name:"Copy for agent"});
    await copy.click();
    const text = await page.evaluate(()=>window.copy);
    const marks = JSON.parse(text.match(/marks=(.+?}) to inspect/)[1]);
    const library = JSON.parse(text.match(/^Library (.*)$/m)[1]);
    assert.ok(!text.includes(new URL(url).searchParams.get("k")));
    assert.equal(JSON.parse(text.match(/^Movie (.*)$/m)[1]),tall.output);
    assert.deepEqual(marks,{version:tall.version,frames:[{frame:plate.frame}]});
    const read = JSON.parse(execFileSync("python",["-m","framx","prepare-edit",tall.output,
      "--mode","timeline","--marks",JSON.stringify(marks),"--json"],{env:{...process.env,...library},encoding:"utf8"}));
    assert.deepEqual(read.marks.frames[0].overlays,[0]);
    await position.selectOption("bottom-right");
    assert.ok(await copy.isDisabled());
    await page.locator(".stage .screen > video").evaluate(v=>{v.currentTime=2.5;});
    const returned = page.waitForResponse(r=>r.url().endsWith("/save"),{timeout:30000});
    await page.getByRole("button",{name:"Save and render"}).click();
    const {state} = await (await returned).json();
    assert.equal(state.overlays[0].position,"bottom-right");
    assert.notEqual(state.version,tall.version);
    await at(plate.frame);
    await bar.getByRole("button",{name:"Compare frames"}).click();
    await page.waitForFunction(()=>[...document.querySelectorAll(".review-changes img")].filter(n=>n.naturalWidth).length===2);
    assert.deepEqual(await page.locator(".review-changes img").evaluateAll(imgs=>imgs.map(n=>n.dataset.version)),
      [tall.version,state.version]);
    await page.keyboard.press("Escape");
    assert.deepEqual(readFileSync(result.source),master);
    assert.deepEqual(readFileSync(square.output),sibling);
    await page.goBack();
    await page.locator(".versions-done").waitFor();
    assert.equal(await still.count(),1);
    assert.equal(await tabs.count(),2);
    assert.equal(await page.locator(".review-report").count(),0);
    assert.doesNotMatch(await page.locator(".review-reason").textContent(),/left/);
    await page.goto(targetURL);
    await page.locator(".review-conflict").waitFor();
    assert.equal(await page.locator(".review-pin button").count(),0);
    assert.equal(await page.locator('[data-track-overlay="0"].selected').count(),0);
    await page.goto(url);
    await tabs.first().waitFor();
    assert.equal(await page.locator(".review-reason").textContent(),"Name plate");
    await still.first().click();
    await at(plate.frame);
    await page.locator('[data-track-overlay="0"].selected').waitFor();
    const id = page.url().split("/").at(-2);
    const kept = page.waitForResponse(r=>r.url().endsWith("/"+id+"/draft") && r.ok());
    await position.selectOption("bottom-right");
    await kept;
    await page.reload();
    await page.locator(".review-conflict").waitFor();
    assert.equal(await page.locator(".review-pin button").count(),0);
    await page.getByRole("button",{name:"Save and render"}).waitFor();
    assert.ok(await page.getByRole("button",{name:"Save and render"}).isEnabled());
    assert.deepEqual(errors,[]);
    console.log("Review links, saved frame handoff, single-size repair, comparison and conflicts passed.");
  } finally { await browser.close(); }
})().catch(err=>{ console.error(err); process.exitCode=1; }).finally(()=>app.stdin.end());
