// All requests go through the real HTTP server. Count decoded frames outside the application.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");

const server = spawn("python", ["-u", "-c", `
import json, os, sys, subprocess, tempfile
from pathlib import Path
from framx import app, local_cut, media, render, runs

with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_DATA=root+"/data", FRAMX_CACHE=root+"/cache", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    base = Path(root)
    src = str(local_cut.MOVIE.resolve())
    short = dict(size="360x640",fps=24,captions=False,loudness=False,
        video=[{"source":src,"in":1,"out":4,"mute":True},{"source":src,"in":5,"out":8,"mute":True}],
        overlays=[dict(text="First light",start=.5,end=2,position="top")],
        subtitles=[dict(start=1,end=3,text="Keep the dial in frame.")],
        audio=[{"source":src,"role":"music","start":.5,"end":5.5,"in":1}])
    long = dict(size="320x180",fps=24,captions=False,loudness=False,video=[{"source":src,"in":0,"out":12,"mute":True}]*6)
    a = app.App()
    url = a.url()
    paths = {}
    for line in sys.stdin:
        req = line.strip()
        if req == "read":
            raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(out), "-map", "0:v:0",
                                           "-vf", "scale=1:1", "-pix_fmt","gray", "-f", "rawvideo","-"])
            print(json.dumps(dict(frames=len(raw))))
        else:
            out = base / (req + ".mp4")
            if req not in paths:
                render.render_timeline(long if req=="long" else short, str(out), use_defaults=False)
                paths[req] = out
            print(json.dumps(dict(url=url+"#/clip/"+app.uid(out))))
    a.server.shutdown()
`],{stdio:["pipe","pipe","inherit"]});

async function request(text) {
  const abort = new AbortController();
  const ready = Promise.race([once(server.stdout,"data"),once(server,"exit", {signal:abort.signal}).then(()=>{ throw Error("Fixture stopped"); })]);
  server.stdin.write(text + "\n");
  const raw = await ready;
  abort.abort();
  return JSON.parse(raw[0].toString());
}
async function drag(page, target, dx, touch) {
  await target.scrollIntoViewIfNeeded();
  const r = await target.boundingBox();
  const x = r.x + r.width / 2, y = r.y + r.height / 2;
  assert.ok(await target.evaluate(el=>{
    const b=el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2));
  }),"Edge obscured: "+target);
  if (touch) {
    const session = await page.context().newCDPSession(page);
    const finger = (type, move) => session.send("Input.dispatchTouchEvent",{
      type, touchPoints:type==="touchEnd" ? [] : [{ x:x+move, y }] });
    await finger("touchStart",0);
    await finger("touchMove",dx / 2);
    await finger("touchMove",dx);
    await page.locator(".trim-tip").waitFor();
    await finger("touchEnd");
    await session.detach();
  } else {
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x+dx,y,{steps:6});
    await page.locator(".trim-tip").waitFor();
    await page.mouse.up();
  }
  await page.locator(".trim-tip").waitFor({state:"hidden"});
}
async function workflow(browser,width,colorScheme) {
  const phone = width === 390;
  const context = await browser.newContext({ viewport:{width,height:900},colorScheme,hasTouch:phone,isMobile:phone,reducedMotion:"reduce" });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror",err=>errors.push(err.message));
  const {url}=await request("short-" + width + "-" + colorScheme);
  const video=page.locator(".clip.v");
  const button=name=>page.getByRole("button",{name,exact:true});
  const undo = button("Undo");
  const lane=page.locator(".lane").first();
  const handle=(selector, edge)=>page.locator(selector).first().locator('[data-edge="'+edge+'"]');
  const save=button("Save and render");
  const act=async loc=>phone ? loc.tap() : loc.click();
  await page.goto(url);
  await video.first().waitFor();
  assert.equal(await video.count(),2);
  assert.ok(await undo.isDisabled());
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const capture=async name=>{
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+
      "/"+name+"-"+width+"-"+colorScheme+".png",fullPage:true});
  };
  const px=(await lane.boundingBox()).width/6.12;
  const trim=async()=>drag(page,handle(".clip.v","end"),-px*.5,phone);
  await capture("start");
  await act(button("Snap")); // exact frame clamp is tested separately from the beat magnet
  await trim();
  assert.ok(await save.isEnabled());
  await capture("trim");
  await act(undo);
  assert.ok(await undo.isDisabled() && await save.isDisabled());
  await act(button("Redo"));
  await act(undo);
  if(width===1440) {
    const start=handle(".clip.v","start");
    const b=await start.boundingBox();
    await page.mouse.move(b.x+b.width/2,b.y+b.height/2);
    await page.mouse.down();
    await page.mouse.move(b.x+80,b.y+10);
    await page.keyboard.press("Escape");
    await page.mouse.up();
    assert.ok(await undo.isDisabled());
    await video.first().press("Period");
    assert.ok(await save.isEnabled());
    await act(undo);
    for(const [track,edge] of [[".clip.t","start"],[".clip.subtitle","end"],[".clip.m","start"]]){
      await drag(page,handle(track,edge),px*.25,false);
      assert.ok(await save.isEnabled(),track);
      await act(undo);
      await drag(page,page.locator(track).first(),px*.25,false);
      assert.ok(await save.isEnabled(),track);
      await act(undo);
    }
    const before=await video.first().getAttribute("aria-label");
    await drag(page,video.first(),px*3,false);
    assert.notEqual(await video.first().getAttribute("aria-label"),before);
    await act(undo);
    assert.equal(await video.first().getAttribute("aria-label"),before);
  }
  await trim();
  const saved=page.waitForResponse(r=>r.url().endsWith("/save"));
  await act(save);
  const response=await saved;
  assert.ok(response.ok(),(await response.text()).slice(0,250));
  const result=await response.json();
  assert.equal(result.state.frames,132);
  assert.equal((await request("read")).frames,132);
  await save.waitFor();
  await page.reload();
  await video.first().waitFor();
  assert.equal(await video.count(),2);
  assert.equal(await page.locator("#total").innerText(),"0:05.5");
  assert.deepEqual(errors,[]);
  console.log(width,colorScheme,"one undo, 132 decoded frames, reload");
  await context.close();
}

async function longCut(browser) {
  const {url}=await request("long");
  const p=await browser.newPage({viewport:{width:1440,height:900},reducedMotion:"reduce"});
  p.setDefaultTimeout(10000);
  await p.goto(url);
  await p.locator(".clip.v").first().waitFor();
  const scroller=p.locator(".tl-scroll");
  const ruler=p.locator(".ruler");
  const initial=Number(await ruler.getAttribute("data-step"));
  await ruler.dispatchEvent("wheel",{deltaY:-500,ctrlKey:true,clientX:500,bubbles:true,cancelable:true});
  assert.ok(Number(await ruler.getAttribute("data-step"))<initial);
  await p.getByLabel("Timeline zoom").fill("4");
  assert.equal(await ruler.getAttribute("data-step"),"0.5");
  await scroller.evaluate(n=>n.scrollLeft=n.scrollWidth*.5);
  const b=await ruler.boundingBox();
  const t=38.5;
  await p.mouse.click(b.x+(t / (72*1.02))*b.width,b.y+10);
  await p.waitForFunction(()=>Math.abs(document.querySelector(".screen video").currentTime-38.5)<.02);
  await p.keyboard.press("s");
  const items=p.locator(".clip.v");
  assert.equal(await items.count(),7);
  const splitWidth=(await items.nth(3).boundingBox()).width;
  assert.ok(Math.abs((splitWidth+2)*72*1.02/b.width-2.5)<.01);
  await p.keyboard.press("Meta+z");
  assert.equal(await items.count(),6);
  await p.getByRole("button",{name:"Fit timeline"}).click();
  assert.ok(await scroller.evaluate(n=>n.scrollLeft===0 && n.scrollWidth<=n.clientWidth+1));
  console.log("72 seconds, wheel, zoom, scrub, split, undo, fit");
}
(async () => {
  const browser=await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  try {
    for(const width of [1440,390,900]) for(const theme of ["dark","light"]) await workflow(browser,width,theme);
    await longCut(browser);
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.stdin.end());
