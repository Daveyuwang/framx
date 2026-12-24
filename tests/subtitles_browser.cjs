// An agent supplies translations in request order. Edit by output time, preview a
// real excerpt, then read the saved timeline and the player's SRT independently.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import json, os, sys, tempfile
from pathlib import Path
from framx import app, headless, local_cut, review, runs, screen_text, subtitle_tracks
screen_text.places = lambda *_: [[.3, 2.1, .5]]  # as when the picture has text where the first line would be
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    out = Path(root)/"Listen.mp4"
    headless.edit_video(out, timeline={"size":"640x360","fps":"30000/1001","captions":False,
        "video":[{"source":str(local_cut.MOVIE.resolve()),"in":0,"out":8,"mute":True}],
        "subtitles":[{"start":3.14,"end":5.55,"text":"把音量调高。"},
                     {"start":0.3,"end":2.1,"text":"听见了吗？"}],
        "subtitle_tracks":[{"language":"en","lines":[[0.3,2.1,"Can you hear it?"],[3.14,5.55,"Turn it up."]]}]}, check="media")
    server = app.App()
    print(server.url() + "#/clip/" + app.uid(out))
    for line in sys.stdin:
        srt=out.with_suffix(".srt")
        tl=headless.prepare_edit(out)["timeline"]
        print(json.dumps([tl.get("subtitles"),srt.read_text() if srt.exists() else None,
                          [x[2] for x in review.record(out).get("written") or []], *subtitle_tracks.inside(out)]))
    server.server.shutdown()
`], { stdio:["pipe","pipe","inherit"] });

(async () => {
  const [raw] = await Promise.race([once(app.stdout, "data"), once(app, "exit").then(() => { throw Error("App exited"); })]);
  const browser = await chromium.launch({channel:"chrome", args:["--disable-audio-output"]});
  const errors = [];
  try {
    for (const width of [900,390,320,1440]) {
      const mobile = width <= 390;
      const page = await browser.newPage({viewport:{width,height:width === 320 ? 640 : 900}, hasTouch:mobile,
        reducedMotion:"reduce", colorScheme:width === 900 || width === 390 ? "light" : "dark"});
      page.setDefaultTimeout(8500);
      page.on("pageerror", e => errors.push(e.message));
      page.on("request", r => {
        if (r.url().endsWith("/api/runs")) errors.push("Unexpected agent request");
      });
      await page.goto(raw.toString().trim());
      const button = name => page.getByRole("button", {name,exact:true});
      if (width !== 900) await button("Discard").click();  // the last width's changes were kept
      const text = page.getByLabel("Subtitle text", {exact:true});
      const time = field => page.getByLabel(`Subtitle ${field}, seconds`);
      const lane = page.getByRole("group", {name:"Subtitles track ST"});
      const middle = lane.getByRole("button", {name:/Subtitle 2.*把音量/});
      const capture = async name => {
        await page.evaluate(() => document.fonts.ready);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll(".subtitle-editor,.subtitle-nav,.clip-fields")].every(n => n.scrollWidth <= n.clientWidth + 1)), name);
        if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE + "/" + name + ".png"});
      };
      if (mobile) await middle.tap(); else await middle.press("Enter");
      await text.waitFor();
      assert.equal(await text.inputValue(), "把音量调高。");
      assert.ok(await text.evaluate(n => document.activeElement === n));
      await page.waitForFunction(() => {
        const video = document.querySelector(".stage video");
        return video && video.currentTime >= 3.14 && video.currentTime < 3.18 && !video.seeking;
      });
      await capture("subtitle-" + width);
      const bottom = value => page.waitForFunction(v => document.querySelector(".stage-layer[data-kind=subtitle]")?.style.top === v,value);
      await button("Previous subtitle").press("Enter");
      assert.equal(await text.inputValue(),"听见了吗？");
      await bottom("50%");
      const note = page.getByText("From 0:00.3, some lines sit elsewhere");
      await note.waitFor();
      await page.getByLabel("Subtitle bottom percent").fill("70");
      await bottom("70%");
      await note.waitFor({state:"hidden"});
      await button("Undo").click();
      await bottom("50%");
      await note.waitFor();
      await button("Next subtitle").click();
      await bottom("88%");
      assert.equal(await time("end").inputValue(),"5.55");
      await text.fill("把声音调大一点。");
      assert.equal(await lane.locator(".rough").count(),1);
      await button("Undo").click();
      assert.equal(await text.inputValue(),"把音量调高。");
      await button("Redo").click();
      assert.equal(await text.inputValue(),"把声音调大一点。");
      await time("end").fill("3");
      await page.getByText("End must come after start.",{exact:true}).waitFor();
      const saves = [];
      page.on("request", r => { if (r.url().endsWith("/save")) saves.push(r.postDataJSON()); });
      await button("Save and render").click();
      assert.equal(saves.length,0);
      await time("end").fill("5.75");
      await time("start").fill("1.2");
      const overlap = page.getByText("Two subtitles overlap here.", {exact:true});
      await overlap.waitFor();
      await time("start").fill("3.26");
      await overlap.waitFor({state:"hidden"});
      await capture("subtitle-draft-" + width);
      const prepared = page.waitForRequest(r=>r.url().endsWith("/preview"));
      if (mobile) await button("Preview subtitle").tap(); else await button("Preview subtitle").press("Enter");
      const body = (await prepared).postDataJSON();
      assert.deepEqual(body.preview_frames,[82,188]);
      assert.equal(body.subtitles[0].text,"把声音调大一点。");
      await page.waitForFunction(() => {
        const v = document.querySelector("dialog[open] video");
        return v && !v.hidden && v.currentTime > .6 && v.duration > 3.4 && v.duration < 3.6;
      });
      await capture("subtitle-preview-" + width);
      await page.keyboard.press("Escape");
      await button("Remove subtitle").click();
      assert.equal(await text.inputValue(),"听见了吗？");
      await button("Remove subtitle").click();
      assert.equal(await lane.count(),0);
      await button("Add subtitle at playhead").click();
      await text.fill("新的字幕");
      assert.equal(await lane.getByRole("button", {name:/新的字幕/}).count(),1);
      if (width === 1440) {
        const read = async () => {
          const result = once(app.stdout, "data");
          app.stdin.write("read\n");
          return JSON.parse((await result)[0].toString());
        };
        const save = async () => {
          const result = page.waitForResponse(r => r.url().endsWith("/save"));
          await button("Save and render").click();
          const res = await result;
          assert.ok(res.ok(), (await res.text()).slice(0,250));
          await button("Save and render").waitFor();
        };
        assert.ok((await read())[1].includes("把音量调高。"));
        for (let i = 0; i < 4; i++) await button("Undo").click();
        assert.equal(await lane.getByRole("button").count(),2);
        await save();
        const [lines,srt,whole,track] = await read();
        assert.deepEqual(whole,[]);
        assert.deepEqual(lines,[{start:3.26,end:5.75,text:"把声音调大一点。"},{start:.3,end:2.1,text:"听见了吗？"}]);
        assert.equal(srt, "1\n00:00:00,300 --> 00:00:02,100\n听见了吗？\n\n2\n00:00:03,260 --> 00:00:05,750\n把声音调大一点。\n\n");
        // The track for the viewer's player stays in the movie, and Inspector lists it.
        assert.deepEqual(track,{language:"en",lines:[[.3,2.1,"Can you hear it?"],[3.14,5.55,"Turn it up."]]});
        await page.reload();
        const tracks = page.locator("[data-sec=subtitle-tracks]");
        assert.equal(await tracks.locator(".sec-value").textContent(),"English");
        await tracks.locator("summary").click();
        await tracks.getByText("2 lines",{exact:true}).waitFor();
        await tracks.scrollIntoViewIfNeeded();
        await capture("subtitle-tracks-" + width);
        await lane.getByRole("button",{name:/把声音调大一点/}).click();
        // A word effect plays on these lines, on the live picture and in the export.
        const style = page.getByLabel("Caption style",{exact:true});
        const shown = page.locator(".composed [data-kind=subtitle] .layer-content");
        await style.selectOption("karaoke-highlight");
        await shown.locator("span").waitFor();
        assert.deepEqual([await shown.textContent(),await shown.locator("span").textContent()],["把声音调大一点。","把"]);
        await style.selectOption("word-pop");
        await page.waitForFunction(() => document.querySelector(".composed [data-kind=subtitle] .layer-content")?.textContent === "把");
        const pop = () => shown.evaluate(x => ({em:+(parseFloat(getComputedStyle(x).fontSize)/parseFloat(getComputedStyle(x.parentElement).fontSize)).toFixed(2),
          spill:x.scrollWidth-x.clientWidth}));
        assert.deepEqual(await pop(),{em:2,spill:0});
        await text.fill("Electroencephalographically");
        await page.waitForFunction(() => document.querySelector(".composed [data-kind=subtitle] .layer-content")?.textContent.startsWith("Electro"));
        const long = await pop();
        assert.ok(long.em<2 && long.spill<=1,JSON.stringify(long)); // a long word shrinks to fit, as in the export
        await text.fill("“再”大声 OK？");
        await page.waitForFunction(() => document.querySelector(".composed [data-kind=subtitle] .layer-content")?.textContent === "“再”");
        await capture("subtitle-words-" + width);
        await save();
        assert.deepEqual((await read())[2],["听","见","了","吗？","“再”","大","声","OK？"]);
        await button("Remove subtitle").click();
        await button("Remove subtitle").click();
        await save();
        assert.deepEqual((await read()).slice(0,3),[[],null,[]]);
      }
      await page.close();
    }
    assert.deepEqual(errors,[]);
    console.log("Subtitles passed. Keyboard and touch, preview with handles, undo, correction, save, reopen, word effects and SRT removal.");
  } finally {
    await browser.close();
  }
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>app.stdin.end());
