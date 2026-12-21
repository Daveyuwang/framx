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
async function run(browser,width,colorScheme) {
  const mobile=width<=900;
  const page=await browser.newPage({viewport:{width,height:900},hasTouch:mobile,colorScheme,reducedMotion:"reduce"});
  page.setDefaultTimeout(6500);
  const errors=[];
  page.on("pageerror",err=>{errors.push(err.message);console.log(err.stack);});
  const ask=text=>page.getByRole("button",{name:text,exact:true});
  const act=loc=>mobile ? loc.tap() : loc.click();
  const label="assets-"+width+"-"+colorScheme;
  const capture=async name=>{
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+label+"-"+name+".png"});
  };
  const {url}=await request(label);
  try {
    await page.goto(url);
    const assets=page.locator(".asset-bin");
    const open=async()=>{
      if(mobile) await act(page.getByRole("tab",{name:"Assets"}));
      await assets.waitFor();
    };
    await open();
    assert.equal(await assets.locator(".asset-item").count(),1);
    if (!mobile) {
      await act(ask("Hide assets"));
      assert.ok(await assets.isHidden());
      await act(ask("Show assets"));
    }
    await act(ask("Import media"));
    const angle=assets.locator(".asset-item").filter({hasText:"Angle B.mp4"});
    await angle.waitFor();
    await act(ask("Preview Angle B.mp4"));
    await page.waitForFunction(()=> {
      const v=document.querySelector(".asset-player video");
      return v && v.currentTime>0 && !v.paused;
    });
    await act(ask("Close asset preview"));
    const logo=fs.readFileSync("src/framx/sample/wordmark.png").toString("base64");
    const dropped=await page.evaluateHandle(b64=>{
      const d=new DataTransfer();
      d.items.add(new File([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],"徽标.png",{type:"image/png"}));
      return d;
    },logo);
    await assets.dispatchEvent("drop",{dataTransfer:dropped});
    await ask("Overlay 徽标.png").waitFor();
    await capture("open");
    assert.equal(await assets.locator(".asset-item").count(),4);
    assert.ok(!/(^|\s)(null|undefined)(\s|$)/.test(await assets.innerText()));
    assert.ok(await angle.evaluate(n=>n.draggable));
    const save=ask("Save and render");
    assert.ok(await save.isDisabled(),"import alone changed the movie");
    await act(ask("Overlay 徽标.png"));
    await page.locator(".clip.t").first().waitFor();
    await act(ask("Undo"));
    assert.equal(await page.locator(".clip.t").count(),0);
    await act(ask("Redo"));
    if(mobile) await act(ask("Overlay Angle B.mp4"));
    else await angle.dragTo(page.locator(".stage-plane").first(),{targetPosition:{x:64,y:80}});
    await page.locator(".clip.t").nth(1).waitFor();
    await page.waitForFunction(()=>document.querySelector(".stage-layer video")?.readyState>=2);
    await act(ask("Audio Pulse.wav"));
    await page.locator(".clip.m").waitFor();
    const lane=page.locator('[data-lane="V1"]');
    if(mobile) await act(ask("Insert Angle B.mp4"));
    else {
      const r=await lane.boundingBox();
      await angle.dragTo(lane,{targetPosition:{x:r.width*.92,y:r.height*.5}});
    }
    await page.locator(".clip.v").nth(1).waitFor();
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
  try { for(const width of [1440,390,900]) for(const theme of ["dark","light"]) await run(browser,width,theme); }
  finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;}).finally(()=>app.stdin.end());
