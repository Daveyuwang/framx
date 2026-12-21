// Exercise the local saved-video and proposal paths. No model or account is needed.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u","-c",`
import json, os, sys, tempfile
from pathlib import Path
from framx import app, headless, local_cut, runs
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/editor's cache", FRAMX_DATA=root+"/剪辑 数据", FRAMX_NO_BROWSER="1",
                      FRAMX_TEST_KEY="never-copy-this")
    runs.statuses=lambda: [dict(id="codex", name="Codex", ready=True)]
    def fake(run, prompt, text, finish):
        assert "Frame locations" in prompt and 'marks={"version"' in prompt
        assert str(horizontal.resolve()) in prompt
        raise ValueError("Stopped after checking the marked prompt.")
    runs.turn = fake
    horizontal = local_cut.sample(Path(root)/"cuts")
    tall = Path(root)/"portrait.mp4"
    headless.edit_video(tall, timeline={"size":"360x640","fps":"30000/1001","captions":False,
         "video":[{"color":"#ff0000","duration":1.001},{"color":"#00ff00","duration":1.001}]}, check="media")
    a=app.App()
    print(json.dumps([a.url()+"#/clip/"+app.uid(str(p)) for p in (horizontal,tall)]))
    for line in sys.stdin:
        if line.strip()=="expire":
            os.utime(tall,None)
        print("done")
    a.server.shutdown()
`],{stdio:["pipe","pipe","inherit"]});

(async()=>{
  const [data] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("No app");})]);
  const [url,tall] = JSON.parse(data.toString());
  const browser = await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  const errors=[];
  try {
    for (const width of [1440,900,640,561,390,320]) {
      const mobile=width<=390;
      const page = await browser.newPage({viewport:{width,height:width===320?640:900},hasTouch:mobile,
        colorScheme:mobile?"light":"dark",reducedMotion:"reduce"});
      page.setDefaultTimeout(9000);
      page.on("pageerror",e=>errors.push(e.message));
      const sent=[];
      page.on("request",r=>{
        if(r.url().endsWith("/ask")) sent.push(r.postDataJSON());
        if(r.url().includes("logo")) errors.push("Private text in URL");
      });
      await page.addInitScript(()=>Object.defineProperty(navigator,"clipboard",
        {value:{writeText: async value=>{window.copy=value;}}}));
      await page.goto(mobile?tall:url);
      const btn = name=>page.getByRole("button",{name,exact:true});
      const open = btn("Add frame note");
      const dialog = page.getByRole("dialog",{name:"Frame note"});
      const picture = btn("Mark a point on the frame");
      const text=page.getByRole("textbox",{name:"Frame note"});
      const slider=page.getByRole("slider",{name:"Select frame"});
      const next=btn("Next frame");
      const add=btn("Attach note");
      const ask=page.getByLabel("Ask the assistant");
      const copy=btn("Copy for agent");
      const send=btn("Send");
      const capture = async name=>{
        await page.evaluate(()=>document.fonts.ready);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),name);
        if (await dialog.count()) assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth+1),name);
        if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+name+".png"});
      };
      await open.waitFor();
      await page.waitForFunction(()=>document.querySelector(".stage video")?.readyState>=1);
      assert.ok(await page.locator(".tl-bar").evaluate(bar=>{
        const rect=s=>bar.querySelector(s).getBoundingClientRect();
        const views=rect(".add-note"),play=rect(".transport"),edit=rect(".tl-actions");
        return (views.bottom<=play.top || views.top>=play.bottom || views.right<=play.left+1) && play.right<=edit.left+1;
      }),"Transport overlap at "+width);
      if (width===900 || width===640 || width===561) {
        await capture("note-tools-"+width);
        await page.close();
        continue;
      }
      if (mobile) await open.tap();
      else {
        await page.locator(".stage video").evaluate(v=>{v.currentTime=10.8;});
        await page.keyboard.press("m");
      }
      await dialog.waitFor();
      assert.equal(await dialog.locator("video").count(),0);
      assert.equal(await dialog.evaluate(n=>n.matches(":modal")),false);
      assert.equal(await page.locator(".stage-plane .frame-picture").count(),1);
      assert.equal(await page.locator(".screen video").count(),1);
      const ready=()=>page.waitForFunction(()=>!document.querySelector(".frame-picture").disabled);
      await ready();
      assert.equal(await slider.inputValue(),mobile?"0":"259");
      assert.ok(await add.isDisabled());
      if (mobile) {
        const box=await picture.boundingBox();
        assert.ok(Math.abs(box.width/box.height - 9/16) < .002);
        await picture.tap({position:{x:box.width*.25,y:box.height*.75}});
        await slider.press("End");
        await ready();
        assert.equal(await slider.inputValue(),"59");
        assert.ok(await next.isDisabled());
        await slider.evaluate(el=>{el.value=29;el.dispatchEvent(new Event("input"));});
        await ready();
        const channel=()=>page.locator(".screen > video").evaluate(v=>{
          const canvas=document.createElement("canvas");
          const ctx=canvas.getContext("2d");
          ctx.drawImage(v,0,0,1,1);
          const [r,g]=ctx.getImageData(0,0,1,1).data;
          return r>g?"red":"green";
        });
        assert.equal(await channel(),"red");
        await next.tap();
        await ready();
        assert.equal(await channel(),"green");
      } else {
        const box=await picture.boundingBox();
        await picture.click({position:{x:box.width*.16,y:box.height*.46}});
        await picture.press("ArrowRight");
        await next.click();
        await btn("Previous frame").click();
        await ready();
      }
      await text.fill("Move this logo a little higher.");
      await capture("frame-note-"+width);
      assert.deepEqual(sent,[]);
      if (mobile) await add.tap();
      else await text.press("Meta+Enter");
      await dialog.waitFor({state:"hidden"});
      await ask.waitFor();
      assert.equal(await ask.inputValue(),"");
      await btn("Edit frame note 1").click();
      await ready();
      assert.equal(await slider.inputValue(),mobile?"30":"259");
      assert.equal(await text.inputValue(),"Move this logo a little higher.");
      await btn("Clear point").click();
      await text.fill("Cancel me.");
      await page.keyboard.press("Escape");
      await copy.click();
      const copied=await page.evaluate(()=>window.copy);
      assert.match(copied,/Move this logo a little higher/);
      assert.ok(!copied.includes("Cancel me") && !copied.includes(new URL(url).searchParams.get("k")));
      const marks = JSON.parse(copied.match(/marks=(.+?}) to inspect/)[1]);
      assert.equal(marks.frames[0].frame,mobile?30:259);
      assert.ok(Math.abs(marks.frames[0].point[0]-(mobile ? .25:.17))<.01);
      assert.ok(Math.abs(marks.frames[0].point[1]-(mobile ? .75:.46))<.01);
      assert.equal(marks.version,copied.match(/Version (\d+)/)[1]);
      assert.ok(!copied.includes("never-copy-this"));
      const library = JSON.parse(copied.match(/^Library (.*)$/m)[1]);
      assert.deepEqual(Object.keys(library).sort(),["FRAMX_CACHE","FRAMX_DATA"]);
      assert.ok(library.FRAMX_CACHE.endsWith("/editor's cache") && library.FRAMX_DATA.endsWith("/剪辑 数据"));
      const movie = JSON.parse(copied.match(/^Movie (.*)$/m)[1]);
      const read = JSON.parse(execFileSync("python",["-m","framx","prepare-edit",movie,"--mode","timeline",
        "--marks",JSON.stringify(marks),"--json"],{env:{...process.env,...library},encoding:"utf8"}));
      assert.equal(read.version,marks.version);
      assert.equal(read.marks.frames[0].frame,marks.frames[0].frame);
      assert.deepEqual(read.marks.frames[0].point,marks.frames[0].point);
      await open.click();
      await ready();
      await slider.press("Home");
      await text.fill("Tighten this opening.");
      await add.click();
      await btn("Edit frame note 2").click();
      await text.fill("Cut the first few frames.");
      await btn("Update note").click();
      await copy.click();
      assert.match(await page.evaluate(()=>window.copy),/Note 2 on output frame 0 .*Cut the first few frames/);
      await btn("Remove frame note 2").click();
      await ask.fill("Keep the beat.");
      await btn("Protect parts of the edit").click();
      await page.getByLabel("Keep the audio mix").check();
      await page.keyboard.press("Escape");
      await capture("attached-note-"+width);
      assert.deepEqual(sent,[]);
      if (!mobile) {
        await btn("Shots").click();
        await btn("Move shot 1 later").click();
        assert.ok(await copy.isDisabled() && await send.isDisabled());
        await page.getByText(/Undo draft changes/).waitFor();
        await btn("Undo").click();
        assert.ok(await copy.isEnabled() && await send.isEnabled());
        await send.click();
        assert.deepEqual(sent[0].marks,marks);
        assert.equal(sent[0].saved_version,marks.version);
        assert.ok(sent[0].text.includes("Keep the beat.") && sent[0].text.includes("logo"));
        assert.deepEqual(sent[0].rules.preserve,[{track:"mix",scope:"absolute"}]);
        await page.getByText("Stopped after checking the marked prompt.",{exact:false}).waitFor();
        await page.keyboard.press("Escape");
        await btn("Move shot 1 later").click();
        const done=page.waitForResponse(r=>r.url().endsWith("/save"),{timeout:30000});
        await btn("Save and render").click();
        const saved=await (await done).json();
        assert.notEqual(saved.state.version,marks.version);
        await page.getByRole("tab",{name:"Assistant"}).click();
        await page.getByText(/Remove these notes/).waitFor();
        assert.ok(await copy.isDisabled() && await send.isDisabled());
        await btn("Remove frame note 1").click();
        assert.equal(await ask.inputValue(),"Keep the beat.");
        assert.ok(await copy.isEnabled());
      } else if (width===320) {
        await btn("Edit frame note 1").click();
        await ready();
        const ack=once(app.stdout,"data");
        app.stdin.write("expire\n");
        await ack;
        await btn("Update note").click();
        await dialog.getByRole("alert").waitFor();
        assert.ok(await btn("Update note").isDisabled());
        await page.keyboard.press("Escape");
        await btn("Edit frame note 1").click();
        await dialog.getByRole("alert").waitFor();
        assert.ok(await btn("Update note").isDisabled());
      }
      await page.close();
    }
    assert.deepEqual(errors,[]);
    console.log("Frame notes, exact playback, handoff, proposal context and expired versions passed.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>app.stdin.end());
