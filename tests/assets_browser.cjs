// Real local transfers and reopens. Only the system picker is substituted.
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

const app=spawn("python",["-u","-c",`
import json, os, shutil, sys, tempfile, subprocess
from pathlib import Path
from framx import app, headless, local_cut, media, render, runs
with tempfile.TemporaryDirectory() as root:
    base=Path(root)
    os.environ.update(FRAMX_DATA=root+"/data", FRAMX_CACHE=root+"/cache", FRAMX_NO_BROWSER="1")
    app.update_settings({"clips":str(base/"cuts")})
    runs.statuses = lambda: []
    mov=base/"Angle B.mp4"
    wav=base/"Pulse.wav"
    shutil.copyfile(local_cut.MOVIE,mov)
    subprocess.run([media.ffmpeg(),"-nostdin","-loglevel","error","-i",str(mov),"-t","3","-vn",str(wav)],check=True)
    app.pick=lambda kind: [str(mov),str(wav)] if kind=="assets" else []
    a=app.App()
    url=a.url()
    for line in sys.stdin:
        q=line.strip()
        if q=="read":
            tl=headless.prepare_edit(out)["timeline"]
            assert Path(tl["overlays"][0]["image"]).read_bytes()==(local_cut.SAMPLE/"wordmark.png").read_bytes()
            print(json.dumps({
                "clips":[Path(c["source"]).name for c in tl["video"]],
                "mix":[Path(c["source"]).name for c in tl["audio"]],
                "video":Path(tl["overlays"][1]["source"]).name,"fit":tl["overlays"][1]["fit"],
                "logo":Path(tl["overlays"][0]["image"]).name,
            }))
        else:
            out=base/(q+".mp4")
            plan=dict(size="480x270",fps=24,captions=False,loudness=False,
                      video=[dict(source=str(local_cut.MOVIE),mute=True,**{"in":2,"out":6})])
            render.render_timeline(plan,str(out),use_defaults=False)
            print(json.dumps({"url":url+"#/clip/"+app.uid(str(out))}))
    a.server.shutdown()
`],{stdio:["pipe","pipe","inherit"]});

async function request(text) {
  const abort = new AbortController();
  const ready=Promise.race([once(app.stdout,"data"),once(app,"exit",{signal:abort.signal}).then(()=>{throw Error("Fixture exited");})]);
  app.stdin.write(text+"\n");
  const [raw]=await ready;
  abort.abort();
  return JSON.parse(raw.toString());
}
async function run(browser,width,colorScheme,zh) {
  const mobile=width<=900;
  const page=await browser.newPage({viewport:{width,height:900},hasTouch:mobile,colorScheme,locale:zh?"zh-CN":"en-US",reducedMotion:"reduce"});
  page.setDefaultTimeout(6500);
  const errors=[];
  page.on("pageerror",err=>{errors.push(err.message);console.log(err.stack);});
  const ask=(text,cn)=>page.getByRole("button",{name:zh?cn:text,exact:true});
  const act=loc=>mobile ? loc.tap() : loc.click();
  const label="assets-"+width+"-"+colorScheme+(zh?"-zh":"");
  const capture=async name=>{
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+label+"-"+name+".png"});
  };
  const {url}=await request(label);
  try {
    await page.goto(url);
    const assets=page.locator(".asset-bin");
    const open=async()=>{
      if(mobile) await act(page.getByRole("tab",{name:zh?"素材箱":"Assets"}));
      await assets.waitFor();
    };
    await open();
    assert.equal(await assets.locator(".asset-item").count(),1);
    if (!mobile) {
      await act(ask("Hide assets","隐藏素材箱"));
      assert.ok(await assets.isHidden());
      await act(ask("Show assets","显示素材箱"));
    }
    await act(ask("Import media","导入素材"));
    const angle=assets.locator(".asset-item").filter({hasText:"Angle B.mp4"});
    await angle.waitFor();
    await act(ask("Preview Angle B.mp4","预览 Angle B.mp4"));
    await page.waitForFunction(()=> {
      const v=document.querySelector(".asset-player video");
      return v && v.currentTime>0 && !v.paused;
    });
    await act(ask("Close asset preview","关闭素材预览"));
    const logo=fs.readFileSync("src/framx/sample/wordmark.png").toString("base64");
    const dropped=await page.evaluateHandle(b64=>{
      const d=new DataTransfer();
      d.items.add(new File([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],"徽标.png",{type:"image/png"}));
      return d;
    },logo);
    await assets.dispatchEvent("drop",{dataTransfer:dropped});
    await ask("Overlay 徽标.png","叠加 徽标.png").waitFor();
    await capture("open");
    assert.equal(await assets.locator(".asset-item").count(),4);
    assert.ok(!/(^|\s)(null|undefined)(\s|$)/.test(await assets.innerText()));
    assert.ok(await angle.evaluate(n=>n.draggable));
    const save=ask("Save and render","保存并渲染");
    assert.ok(await save.isDisabled(),"import alone changed the movie");
    if(!mobile && !zh && colorScheme==="light") {
      // A file that the browser cannot play turns the live picture off only while the edit has it.
      const file="**/api/source/"+await angle.getAttribute("data-media");
      await page.route(file,route=>route.abort());
      await ask("Insert Angle B.mp4").click();
      await page.getByText("This source needs a rendered preview. Use Preview changes.").waitFor();
      await page.unroute(file);
      await ask("Undo").click();
    }
    await act(ask("Overlay 徽标.png","叠加 徽标.png"));
    await page.locator(".clip.t").first().waitFor();
    await act(ask("Undo","撤销"));
    assert.equal(await page.locator(".clip.t").count(),0);
    await act(ask("Redo","重做"));
    if(mobile) await act(ask("Overlay Angle B.mp4","叠加 Angle B.mp4"));
    else await angle.dragTo(page.locator(".stage-plane").first(),{targetPosition:{x:64,y:80}});
    await page.locator(".clip.t").nth(1).waitFor();
    await page.waitForFunction(()=>document.querySelector(".stage-layer video")?.readyState>=2);
    await act(ask("Audio Pulse.wav","音频 Pulse.wav"));
    await page.locator(".clip.m").waitFor();
    const lane=page.locator('[data-lane="V1"]');
    const current=page.locator(".draft-shot:not([hidden]) video.draft-source");
    await current.waitFor();
    const oldURL=await current.getAttribute("src");
    // Hold back the new decoder for one insertion. The old picture should remain visible.
    let release;
    const buffered=new Promise(resolve=>{ release=resolve; });
    const delay=!mobile && zh && colorScheme==="light";
    if(delay) await page.route("**/api/source/*",async route=>{
      if(route.request().resourceType()==="media" && !route.request().url().endsWith(oldURL)) await buffered;
      await route.continue();
    });
    if(mobile) await act(ask("Insert Angle B.mp4","插入 Angle B.mp4"));
    else {
      const r=await lane.boundingBox();
      await angle.dragTo(lane,{targetPosition:{x:r.width*.92,y:r.height*.5}});
    }
    await page.locator(".clip.v").nth(1).waitFor();
    if(delay) {
      try {
        assert.equal(await current.getAttribute("src"),oldURL);
        assert.ok(await current.evaluate(n=>n.readyState>=2 && !n.seeking && n.paused));
      } finally { release(); }
    }
    await page.waitForFunction(old=>{
      const v=document.querySelector(".draft-shot:not([hidden]) video.draft-source");
      return v && v.getAttribute("src")!==old && v.readyState>=2 && !v.seeking;
    },oldURL);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
      [...document.querySelectorAll(".asset-bin,.asset-item")].every(n=>n.scrollWidth<=n.clientWidth+1)));
    await capture("edit");
    const response=page.waitForResponse(r=>r.url().endsWith("/save"));
    await act(save);
    const res=await response;
    assert.ok(res.ok(),(await res.text()).slice(0,380));
    assert.deepEqual(await request("read"),{clips:["mono.mp4","Angle B.mp4"],mix:["Pulse.wav"],logo:"徽标.png",
      video:"Angle B.mp4",fit:"cover"});
    await save.waitFor();
    await page.reload();
    await open();
    assert.equal(await assets.locator(".asset-item").count(),4);
    assert.ok(await save.isDisabled());
    assert.deepEqual(errors,[]);
    console.log(label,"picked, dropped, previewed, placed on three tracks, saved and reopened");
  } catch(err) {
    await capture("error").catch(()=>{});
    console.error(label,await page.locator("#toast").allTextContents());
    throw err;
  } finally { await page.close(); }
}
(async()=>{
  const browser=await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  try {
    for(const zh of [true,false]) for(const width of [1440,390,900])
      for(const theme of ["dark","light"]) await run(browser,width,theme,zh);
  }
  finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;}).finally(()=>app.stdin.end());
