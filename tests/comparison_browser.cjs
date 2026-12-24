// Save both movies before starting the server. The new page has no knowledge of the editing session.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import json, os, sys, tempfile
from pathlib import Path
from framx import app, headless, local_cut, review, runs, saved_comparison
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src = str(local_cut.MOVIE.resolve())
    a, b = Path(root)/"Mono.mp4", Path(root)/"Mono v2.mp4"
    v1 = headless.edit_video(a, timeline={"size":"960x540","fps":30,"video":[
        {"source":src,"in":.3,"out":1.3,"mute":True,"story":"Turn the dial"},
        {"title":["On the move."],"duration":2,"motion":{"style":"wave","label":"MONO / M01"}},
        {"source":src,"in":8,"out":10,"mute":True,"story":"Reveal the speaker"}],
        "audio":[{"source":src,"role":"music"}],"captions":False},check="media")
    v2 = headless.edit_video(b, base=a,version=v1["version"],check="media",
         replace={"/video/1/title/0":"Turn it up."},
         rules={"version":1,"preserve":[{"track":"mix"}]})
    assert v2["comparison"]["verification"] == "pass"
    cut = Path(root)/"Last shot.mp4"
    trim = headless.edit_video(cut, base=a, version=v1["version"], check="media",
        timeline={"size":"960x540","fps":30,"video":[{"source":src,"in":8,"out":10,"mute":True}],
                  "audio":[{"source":src,"role":"music","in":3}],"captions":False})
    alignment = saved_comparison.read(review.record(cut), playback=True)["alignment"]
    assert alignment[0]["before_s"] == [3,5]
    middle = Path(root)/"No title.mp4"
    headless.edit_video(middle, base=a, version=v1["version"], check="media",
        timeline={"size":"960x540","fps":30,"video":[{"source":src,"in":.3,"out":1.3,"mute":True},{"source":src,"in":8,"out":10,"mute":True}],
                  "audio":[{"source":src,"role":"music"}],"captions":False})
    server = app.App()
    print(json.dumps([server.url() + "#/clip/" + app.uid(file) for file in (b,cut,middle)]))
    hashes=[p.read_bytes() for p in (a,b)]
    if sys.stdin.readline().strip() == "move":
        assert hashes == [p.read_bytes() for p in (a,b)]
        a.rename(Path(root)/"Moved.mp4")
        print("moved")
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
      page.on("request",r=>{if(r.url().includes("/proposals/"))errors.push("unexpected proposal");});
      const [original, trimmed, middle] = JSON.parse(raw.toString());
      await page.goto(original);
      const button = name => page.getByRole("button",{name,exact:true});
      const modal = page.locator("dialog.proposed[open]");
      const compare = button("Compare versions");
      const capture = async name => {
        await page.evaluate(()=>document.fonts.ready);
        for (const el of [page.locator(".top"),modal]) {
          assert.ok(await el.evaluate(el=>el.scrollWidth<=el.clientWidth+1), name);
        }
        if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+name+".png"});
      };
      const framesReady = () => page.waitForFunction(()=>{
        const videos = [...document.querySelectorAll("dialog .pair-images video")];
        return videos.length===2 && videos.every(v=>v.readyState>=2 && !v.seeking && v.currentTime>1 && v.currentTime<3);
      });
      if (mobile) await compare.tap(); else await compare.press("Enter");
      await modal.locator("fieldset").waitFor();
      assert.equal(await button("Use this cut").count(),0);
      assert.equal(await modal.getByText("Request a repair").count(),0);
      await page.waitForFunction(()=>document.querySelector("dialog[open] fieldset > video").currentTime>1);
      await modal.locator("summary").click();
      const summary=await modal.locator(".saved-notes").textContent();
      assert.match(summary,/On the move./);
      assert.match(summary,/Turn it up./);
      assert.match(summary,/mix matches/);
      assert.match(summary,/1\.000 to 3\.000 s/);
      assert.ok((await modal.getByRole("link",{name:"Mono.mp4"}).getAttribute("href")).startsWith("#/clip/"));
      if (!mobile) await capture("comparison-changes");
      await modal.locator("summary").click();
      await button("Before").click();
      await page.waitForFunction(()=>document.querySelector("dialog[open] fieldset > video").currentTime>1);
      assert.ok(await modal.locator("fieldset > video").evaluate(v=>v.paused));
      await button("Compare frames").click();
      await framesReady();
      const frame = page.getByRole("slider",{name:"Comparison frame"});
      const t = +(await frame.inputValue());
      await frame.press("ArrowRight");
      assert.equal(+(await frame.inputValue()),t+1);
      await button("Previous frame").click();
      assert.equal(+(await frame.inputValue()),t);
      await framesReady();
      const times = await modal.locator(".pair-images video").evaluateAll(vs=>vs.map(v=>v.currentTime));
      assert.equal(times[0],times[1]);
      await capture("compare-"+width);
      const pair = modal.locator(".pair-images video");
      const audio = modal.getByRole("combobox",{name:"Comparison audio"});
      const states = () => pair.evaluateAll(vs=>vs.map(v=>[v.currentTime,v.muted,v.paused]));
      const advanced = async min => page.waitForFunction(min=>{
        const videos = [...document.querySelectorAll("dialog .pair-images video")];
        return videos.length===2 && videos.every(v=>v.currentTime > min && !v.paused)
          && Math.abs(videos[0].currentTime-videos[1].currentTime)<.1;
      }, min);
      assert.equal(await audio.inputValue(),"after");
      if (mobile) await button("Play comparison").tap(); else await frame.press("Space");
      await advanced(times[0]+.25);
      assert.deepEqual((await states()).map(v=>v[1]),[true,false]);
      await audio.selectOption("before");
      assert.deepEqual((await states()).map(v=>v[1]),[false,true]);
      const position = +(await frame.inputValue());
      assert.ok(position>t);
      await audio.selectOption("mute");
      assert.deepEqual((await states()).map(v=>v[1]),[true,true]);
      await button("Pause comparison").click();
      const paused = await states();
      assert.equal(paused[0][0],paused[1][0]);
      assert.ok(paused.every(v=>v[2]));
      const atPause = +(await frame.inputValue());
      await button("Next frame").click();
      assert.equal(+(await frame.inputValue()),atPause+1);
      await button("Split view").click();
      const reveal = page.getByRole("slider",{name:"Reveal before and after"});
      if (mobile) {
        const box = await reveal.boundingBox();
        await page.touchscreen.tap(box.x+box.width*.27,box.y+box.height*.5);
        assert.ok(+(await reveal.inputValue())<40);
      } else {
        await reveal.press("Home");
        assert.equal(await reveal.inputValue(),"0");
        await reveal.press("End");
        assert.equal(await reveal.inputValue(),"100");
        await reveal.press("Home");
        await reveal.press("PageUp");
      }
      await capture("split-"+width);
      await frame.press("End");
      await frame.press("ArrowLeft");
      await button("Play comparison").click();
      await button("Play comparison").waitFor();
      assert.equal(await frame.inputValue(),await frame.getAttribute("max"));
      await reveal.press("Space");
      await advanced(.15);
      assert.ok((await states()).every(v=>v[0]<2));
      await audio.selectOption("after");
      await button("Back to player").click();
      assert.ok((await states()).every(v=>v[2]));
      await page.waitForFunction(()=>document.querySelector("dialog[open] fieldset > video").currentTime<2);
      await button("Compare frames").click();
      await button("Play comparison").click();
      await advanced(.35);
      const playingVideos = await pair.elementHandles();
      await page.keyboard.press("Escape");
      await modal.waitFor({state:"hidden"});
      for (const video of playingVideos) assert.ok(await video.evaluate(v=>v.paused && !v.hasAttribute("src")));
      assert.ok(await compare.evaluate(el=>document.activeElement===el));
      if (width===900) {
        await page.goto(trimmed);
        await compare.click();
        await modal.locator("summary").click();
        const rows = await modal.locator(".saved-notes ul:not(.measured) li").allTextContents();
        assert.ok(rows.includes('Original shot 2 "On the move." Removed'), rows.join("\n"));
        assert.ok(rows.includes("Audio 1 in 0 s 3 s"), rows.join("\n"));
        await capture("comparison-items");
        await modal.locator("summary").click();
        await button("Compare frames").click();
        await button("Play comparison").click();
        await audio.selectOption("before");
        await page.waitForFunction(()=>{
          const [a,b] = document.querySelectorAll("dialog .pair-images video");
          return b.currentTime>.25 && !a.paused && !b.paused && Math.abs(a.currentTime-b.currentTime-3)<.1;
        });
        await frame.press("Home");
        const [a,b] = await states();
        assert.ok(a[2] && b[2] && Math.abs(a[0]-b[0]-3)<.001);
        assert.match(await modal.locator(".pair-settings .num").textContent(),/3\.000 s \/ 0\.000 s/);
        await capture("compare-trim");
        await button("Close").click();
      }
      // Two seconds were cut from the middle. Playback, single frames and both sides follow.
      if (width===1440 || width===390) {
        await page.goto(middle);
        await compare.click();
        const player = modal.locator("fieldset > video");
        await player.waitFor();
        assert.equal(await modal.getByText(/no common clock/i).count(),0);
        assert.match(await modal.locator(".comparison-time").textContent(),/^Removed from original.*0\.00 to 4\.00 s$/);
        await modal.locator("summary").click();
        assert.deepEqual(await modal.locator(".saved-notes .measured li").allTextContents(),["Timing removed from original1.000 to 3.000 s"]);
        await modal.locator("summary").click();
        await button("Full video").click();
        await button("After").click();
        await player.evaluate(v=>new Promise(done=>{ v.pause(); v.onseeked=done; v.currentTime=2; }));
        await button("Before").click();
        await page.waitForFunction(()=>Math.abs(document.querySelector("dialog[open] fieldset > video").currentTime-4)<.05);
        assert.ok(await player.evaluate(v=>v.paused));
        await button("Compare frames").click();
        assert.equal(await frame.getAttribute("max"),"89");
        assert.equal(await frame.inputValue(),"60");
        const label = modal.locator(".pair-settings .num");
        assert.match(await label.textContent(),/4\.000 s \/ 2\.000 s/);
        await frame.fill("29");
        assert.match(await label.textContent(),/^0\.967 s$/);
        await button("Next frame").click();
        assert.match(await label.textContent(),/3\.000 s \/ 1\.000 s/);
        await page.waitForFunction(()=>[...document.querySelectorAll("dialog .pair-images video")].every((v,i)=>!v.seeking && Math.abs(v.currentTime-[3,1][i]-.0167)<.01));
        await capture("compare-middle-"+width);
        for (const side of ["after","before"]) {
          await audio.selectOption(side);
          await frame.fill("15");
          await button("Play comparison").click();
          await page.waitForFunction(()=>{
            const [a,b] = document.querySelectorAll("dialog .pair-images video");
            return b.currentTime>1.3 && !a.paused && !b.paused && Math.abs(a.currentTime-b.currentTime-2)<.1;
          });
          await button("Pause comparison").click();
        }
        await button("Close").click();
        await page.goto(original);
      }
      if(width===320) {
        app.stdin.write("move\n");
        await once(app.stdout,"data");
        await compare.tap();
        await modal.getByText(/moved or is no longer readable/).waitFor();
        assert.equal(await modal.locator(".saved-notes").count(),0);
        await button("Close").click();
      }
      assert.deepEqual(errors,[]);
      await page.close();
    }
    console.log("Saved movie comparison, synchronized playback, audio switching, matched frames, keyboard, touch, no writes and stale base passed.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>app.stdin.end());
