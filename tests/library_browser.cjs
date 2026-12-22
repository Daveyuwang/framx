// Search a saved title with just a phrase. Reopen the matching moment, return, then try a stale link.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import os, sys, tempfile
from pathlib import Path
from framx import app, headless, local_cut, runs
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src = str(local_cut.MOVIE.resolve())
    for name, size, label in [
        ("Mono", "960x540", "On the move."), ("Mono v2", "960x540", "Turn it up."),
        ("Mono square", "540x540", "Turn it up."), ("Mono vertical", "540x960", "Turn it up.")]:
        headless.edit_video(Path(root)/(name+".mp4"),timeline={"size":size,"fps":30,"video":[
            {"source":src,"in":.3,"out":1.8,"mute":True},
            {"title":[label],"duration":2,"motion":{"style":"wave","label":"MONO / M01"}},
            {"source":src,"in":9,"out":10,"mute":True},{"color":"#000000","duration":1.5}],
            "subtitles":[{"text":"Exact cue","start":4.82,"end":5.6}] if name=="Mono" else [],
            "audio":[{"source":src,"role":"music"}],"captions":False},check="media")
    server = app.App()
    print(server.url())
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async () => {
  const [raw] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
  const browser = await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  const errors = [];
  try {
    for (const width of [1440,900,390,320]) {
      const mobile = width < 400;
      const page = await browser.newPage({viewport:{width,height:width===320 ? 650 : 900},
        hasTouch:mobile,reducedMotion:"reduce",colorScheme:mobile?"light":"dark"});
      page.setDefaultTimeout(8000);
      page.on("pageerror",e=>errors.push(e.message));
      page.on("request",r=>{if(/turn.it.up|turn%20it%20up/i.test(r.url()))errors.push("query in URL");});
      await page.goto(raw.toString().trim());
      const search = page.getByLabel("Search clips");
      const lines = page.locator(".clip-match");
      // 4.82 s is between frames. The cue must be visible, not just selected in the script.
      await search.fill("Exact cue");
      await lines.filter({hasText:"Exact cue"}).click();
      await page.waitForFunction(()=>[...document.querySelectorAll("video")].some(v=>v.readyState>=2&&!v.seeking&&v.currentTime>=4.81));
      const frame = await page.evaluate(()=>{
        const video = [...document.querySelectorAll("video")].find(v=>v.currentTime>=4.81);
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(video,0,0);
        const pixels = ctx.getImageData(0,0,canvas.width,canvas.height).data;
        return {number: Math.floor(video.currentTime*30), text: pixels.some((v,i)=>i%4===0&&v>180)};
      });
      assert.deepEqual(frame,{number:145,text:true});
      await page.goBack();
      await search.fill("On the move");
      await lines.filter({hasText:"On the move."}).waitFor();
      // A delayed old response must not replace the more recent results.
      await page.route("**/api/find-clips", async route => {
        if (route.request().postDataJSON().query === "Copy") await new Promise(r=>setTimeout(r,500));
        await route.continue().catch(()=>{});
      });
      await Promise.all([page.waitForRequest("**/api/find-clips"),search.fill("Copy")]);
      await search.fill("turn it up");
      await lines.nth(2).waitFor();
      await page.waitForFunction(()=>[...document.querySelectorAll(".tile .thumb img")].every(i=>i.complete&&i.naturalWidth));
      assert.equal(await lines.count(),3);
      assert.equal(await page.locator("mark").count(),3);
      assert.match(await lines.first().textContent(),/0:01\.5/);
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      if(process.env.FRAMX_TEST_CAPTURE)await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/library-"+width+".png",fullPage:true});
      const target = page.locator(".library-item").filter({hasText:"Mono v2"}).locator(".clip-match");
      const href = await target.getAttribute("href");
      if (mobile) await target.tap(); else await target.press("Enter");
      await page.waitForFunction(()=>[...document.querySelectorAll("video")].some(v=>v.readyState>=2&&Math.floor(v.currentTime*30)===45));
      assert.ok(page.url().endsWith(href));
      await page.goBack();
      await lines.nth(2).waitFor();
      assert.equal(await search.inputValue(),"turn it up");
      await page.locator(".clip-filter").selectOption("passed");
      await page.getByText("No clips match your search.").waitFor();
      await page.locator(".clip-filter").selectOption("all");
      await search.fill("");
      assert.equal(await lines.count(),0);
      assert.equal(await page.locator(".library-item").count(),4);
      await page.evaluate(h=>location.hash=h,href.replace(/-\d+$/,"-1"));
      await page.getByText("This clip changed. Search the library again to find that moment.").waitFor();
      await page.close();
    }
    assert.deepEqual(errors,[]);
    console.log("Library search, thumbnails, visible cue pixels, keyboard, touch, Back and stale links passed.");
  } finally { await browser.close(); }
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>app.stdin.end());
