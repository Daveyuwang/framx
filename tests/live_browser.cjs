// The live picture of an edit beside the movie that framx renders of it.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const livePicture = require("./live_picture.cjs");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile
from pathlib import Path
import numpy as np
from PIL import Image
from framx import app, follow, headless, local_cut, runs
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src = str(local_cut.MOVIE.resolve())
    photo = Path(root)/"Photo.mp4"
    Image.new("RGB",(64,36),(110,110,110)).save(root+"/grey.png")
    headless.edit_video(photo, timeline={"size":"640x360","video":[{"image":root+"/grey.png","duration":3}],"captions":False,
        "overlays":[{"text":"🎬 f{x} in C:/new and שלום","position":"top","start":0,"end":3}],
        "subtitles":[{"text":"See https://example.com/a/long/address/of/a/page.html 🔥","start":0,"end":3}]})
    frames = Path(root)/"Frames.mp4"
    for k in range(60):
        still = Image.new("RGBA",(64,36),(110,110,110,255))
        still.paste((240,240,240,255),(k,0,k+4,36))
        still.convert("RGB").save(f"{root}/solid-{k:02d}.png")
        still.putalpha(Image.linear_gradient("L").rotate(90).resize((64,36)))
        still.save(f"{root}/clear-{k:02d}.png")
    numbered = lambda name: {"sequence":{"pattern":f"{root}/{name}-%02d.png","count":60,"fps":20}}
    headless.edit_video(frames, timeline={"size":"640x360","video":[{**numbered("clear"),"background":"#803020"}],"captions":False,
        "overlays":[{**numbered("solid"),"box":[.1,.1,.4,.4],"start":0,"end":3},{**numbered("clear"),"box":[.1,.6,.8,.3],"start":0,"end":3,"fit":"cover"}]})
    still = Path(root)/"Still.mp4"
    headless.edit_video(still, timeline={"size":"640x360","video":[{"image":root+"/clear-30.png","duration":3,"background":"#803020","look":{"brightness":.1,"saturation":.5}}],"captions":False,
        "overlays":[{"image":root+"/solid-10.png","box":[.1,.1,.4,.4],"start":0,"end":3,"blend":"multiply"}]})
    plates = Path(root)/"Plates.mp4"
    headless.edit_video(plates, timeline={"size":"640x360","video":[{"image":root+"/grey.png","duration":3}],"captions":False,"overlays":[
        {"text":"Ada Lovelace, Countess\\nAnalyst","position":"bottom-left","size":.09,"background":"#0F2A3FE6","start":0,"end":3},
        {"text":"One\\nlonger second line","position":"center","size":.1,"background":"#F4EEDCE6","color":"#101620","start":0,"end":3},
        {"text":"海边散步和日落\\n周日","position":"top-right","size":.09,"background":"#101620C8","start":0,"end":3}]})
    for k in range(100): # each picture names its number in seven dark or light fields
        bars = Image.new("L",(640,360),90)
        for b in range(7): bars.paste(235 if k>>b & 1 else 20,(40+80*b,120,120+80*b,240))
        bars.save(f"{root}/bars-{k:02d}.png")
    count = str(Path(root)/"Count.mp4")
    headless.edit_video(count, timeline={"video":[{"sequence":{"pattern":root+"/bars-%02d.png","count":100,"fps":25}}],"fps":25,"captions":False})
    cuts = Path(root)/"Cuts.mp4"
    headless.edit_video(cuts, timeline={"fps":30,"captions":False,"video":[{"source":count,"in":a,"out":b,"speed":speed}
        for a,b,speed in ((.313,.825,1),(1.007,1.519,1),(2.411,3.12,1.3),(.9,1.21,.6))],
        "overlays":[{"source":count,"in":.55,"box":[.7,.7,.3,.3],"start":.41,"end":1.43,"mute":True}]})
    moves = Path(root)/"Moves.mp4"
    headless.edit_video(moves, timeline={"fps":30,"captions":False,"video":[{"source":src,"in":8,"out":10,"mute":True,"zoom":[1,1.6],"focus":[.3,.6]},
        {"source":src,"in":1,"out":3,"mute":True,"camera":{"from":[.4,.5,1.1],"to":[.6,.5,1.7],"ease":"linear"},"look":{"saturation":.2,"contrast":1.3,"brightness":-.1}}]})
    # As if two people walked through the picture, too far apart for a tall crop, so the picture stands smaller on black.
    follow.subjects = lambda movie, start, end, every=None, **_: [{"faces":[[x+.2*(t-8),.3,.1,.15] for x in (.05,.45)],"people":[]}
        for t in np.arange(start,end,every or 1/follow.FPS)]
    tall = Path(root)/"Tall.mp4"
    headless.edit_video(tall, timeline={"size":"360x640","fps":30,"captions":False,"video":[{"source":src,"in":8,"out":10,"mute":True}]})
    mixes = Path(root)/"Mixes.mp4"
    kinds = ["dissolve","fadeblack","fadewhite","wipeup","slideleft","smoothright","circleclose","radial","zoomin"]
    headless.edit_video(mixes, timeline={"fps":30,"captions":False,"video":[{"source":src,"in":.5,"out":1.5,"mute":True},
        *({"source":src,"in":8+k/8 if k%2 else k/8,"out":9+k/8 if k%2 else 1+k/8,"mute":True,"transition":{"type":kind,"duration":.4}} for k,kind in enumerate(kinds,1))]})
    fast = Path(root)/"Fast.mp4"
    headless.edit_video(fast, timeline={"fps":30,"captions":False,"video":[{"source":src,"in":1,"out":6,"speed":2}],
        "overlays":[{"source":src,"in":3,"box":[.6,.6,.4,.4],"start":.4,"end":2.4,"mute":True}]})
    server = app.App()
    print(json.dumps([server.clip_url(path) for path in (photo,frames,still,plates,cuts,moves,tall,mixes,fast)]))
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async () => {
  const [raw] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
  const [photo, frames, still, plates, cuts, moves, tall, mixes, fast] = JSON.parse(raw.toString());
  const browser = await chromium.launch({channel:"chrome"});
  const errors = [];
  try {
    const page = await browser.newPage({viewport:{width:1440,height:860},reducedMotion:"reduce",colorScheme:"dark"});
    page.setDefaultTimeout(9000);
    page.on("pageerror", e=>errors.push(e.message));
    const button = name => page.getByRole("button",{name,exact:true});
    const {change,drafted,follows,picture,same,unfold} = livePicture(page);
    const store = async () => {
      const done = page.waitForResponse(r=>r.url().endsWith("/save"),{timeout:30000}); // it renders the movie
      await button("Save and render").click();
      const {state} = await (await done).json();
      await page.waitForFunction(()=>document.querySelector(".saved-chip").hidden);
      return state;
    };
    for (const [name, link] of Object.entries({
      photo, // as light as in the movie, with the same words over it
      frames, // numbered pictures as a shot and over it, transparent ones too
      still, // a transparent picture over its background, with a look of its own, and one that darkens it
      plates, // titles of two lines, each on one box
    })) {
      await page.goto(link);
      await page.locator(".tracks").waitFor();
      await follows(name);
    }
    // After a trim, every frame of the live picture shows the pictures that the movie will show.
    await page.goto(cuts);
    await page.locator(".clip.v").nth(1).click();
    const shown = () => page.evaluate(async ()=>{ // the numbers of the shot's picture and of the layer's
      const live = !!document.querySelector(".screen.live"), ctx = Object.assign(document.createElement("canvas"),{width:640,height:360}).getContext("2d");
      const seen = q => [...document.querySelectorAll(q)].filter(v=>!v.closest("[hidden]"));
      for (let still=0; still<3;) { // a new picture shows a frame after it is ready
        await new Promise(requestAnimationFrame);
        still = [...document.querySelectorAll(live ? ".draft-picture video, .edit-plane video" : ".screen > video")].every(v=>v.readyState>=2 && !v.seeking) ? still+1 : 0;
      }
      const videos = live ? [".draft-picture video",".edit-plane video"].map(q=>seen(q)[0]) : Array(2).fill(document.querySelector(".screen > video"));
      return videos.map((v,layer)=>{
        if (!v) return null;
        const [w,h] = [v.videoWidth,v.videoHeight];
        ctx.drawImage(v,...(layer && !live ? [.7*w,.7*h,.3*w,.3*h] : [0,0,w,h]),0,0,640,360);
        const fields = Array.from({length:7},(_,b)=>ctx.getImageData(80+80*b,180,1,1).data[1]);
        return fields.every(x=>x<60 || x>195) ? fields.reduce((n,x,b)=>n+(x>127)*2**b,0) : null; // no layer here
      });
    });
    const walk = async frames => {
      for (let k=0; k<4; k++) await page.keyboard.press("ArrowLeft");
      const seen = [];
      for (let k=0; k<frames; k++) {
        seen.push(await shown());
        await page.keyboard.press("Shift+ArrowRight");
      }
      return seen;
    };
    const cutTo = async () => { // the first picture of every shot
      for (let k=0; k<4; k++) await page.keyboard.press("ArrowLeft");
      const seen = [];
      for (let k=0; k<3; k++) {
        await page.keyboard.press("]");
        seen.push(await shown());
      }
      return seen;
    };
    const ending = page.getByLabel(/^End of .* in its file/).first();
    await ending.evaluate(unfold);
    await ending.fill("1.43");
    await page.keyboard.press("Tab");
    await page.evaluate(()=>document.activeElement.blur());
    await drafted();
    const [before,jumped] = [await walk(56),await cutTo()], movie = await store();
    const after = await walk(56);
    assert.deepEqual(before,after);
    assert.deepEqual(jumped,movie.clips.slice(1).map(c=>after[c.start_frame]));
    assert.deepEqual(await cutTo(),jumped);
    // A held frame keeps the picture on screen, and a new title shows at once.
    for (let k=0; k<7; k++) await page.keyboard.press("Shift+ArrowRight");
    const held = await shown(), here = movie.clips[3].start_frame+7;
    assert.deepEqual(held,after[here]);
    const press = async name => { // a button of a section that may be closed
      await page.locator("button",{hasText:name}).evaluate(unfold);
      await page.locator("button",{hasText:name}).click();
    };
    await press("Hold the frame at the playhead");
    await drafted();
    assert.deepEqual(await shown(),held);
    await press("Add text at the playhead");
    await page.getByLabel("Text on screen 2",{exact:true}).fill("Hold");
    await page.locator('.stage-layer[data-kind="title"]').waitFor();
    await page.evaluate(()=>document.activeElement.blur());
    await store();
    assert.deepEqual((await walk(here+20)).slice(here-1),[after[here-1],...Array(20).fill(held)]);
    // The first picture of a shot is held before the shot.
    const [opening] = await cutTo();
    for (const key of ["[","["]) await page.keyboard.press(key);
    await press("Hold the frame at the playhead");
    await page.evaluate(()=>document.activeElement.blur());
    await drafted();
    assert.deepEqual(await shown(),opening);
    assert.deepEqual((await store()).clips.slice(0,3).map(c=>c.kind),["clip","freeze","clip"]);
    assert.deepEqual((await cutTo()).slice(0,2).map(([shot])=>shot),[opening[0],opening[0]]);
    // Cut in two or held, a shot that zooms or pans looks as it did, in its own colours.
    await page.goto(moves);
    await page.locator(".clip.v").nth(1).waitFor();
    const step = async (key, times) => { for (let k=0; k<times; k++) await page.keyboard.press(key); };
    const go = async frame => {
      await step("ArrowLeft",6);
      await step("ArrowRight",Math.ceil(frame/30)-1);
      if (!frame) return;
      await step("Shift+ArrowRight",(frame+29)%30);
      await page.waitForTimeout(150); // after a row of quick steps Chrome can show the last picture a second late
      await step("Shift+ArrowRight",1);
    };
    const views = async (name, frames) => {
      const seen = [];
      for (const frame of frames) {
        await go(frame);
        seen.push(await picture(name+"-"+frame));
      }
      return seen;
    };
    const alike = async (name, frames, want) => (await views(name,frames)).forEach((shot,k)=>same(shot,want[k],name+"-"+frames[k]));
    const spots = [10,40,70,110], whole = await views("moves",spots);
    for (const frame of [90,20]) {
      await go(frame);
      await page.keyboard.press("s");
    }
    await drafted();
    await alike("moves-cut",spots,whole);
    // The next shot runs already when a cut comes, so the picture and the sound go on.
    await views("moves-start",[0]);
    const passing = page.evaluate(()=>new Promise(done=>{
      const seen = [];
      new MutationObserver((rows,watch)=>{
        const planes = rows.map(row=>row.target).filter(n=>n.matches(".draft-shot") && !n.hidden);
        seen.push(...planes.map(n=>n.querySelector("video")).map(v=>[!v.paused && !v.seeking,v.currentTime]));
        if (seen.length === 3) { watch.disconnect(); done(seen); }
      }).observe(document.querySelector(".draft-picture"),{subtree:true,attributes:true,attributeFilter:["hidden"]});
      setTimeout(()=>done(seen),9000);
    }));
    await page.evaluate(()=>document.activeElement.blur());
    await page.keyboard.press("Space");
    const passed = await passing;
    await page.keyboard.press("Space");
    [8+2/3,1,2].forEach((start,k)=>assert.ok(passed[k]?.[0] && Math.abs(passed[k][1]-start)<.1,JSON.stringify(passed)));
    await store();
    await alike("moves-cut-saved",spots,whole);
    await go(40);
    await press("Hold the frame at the playhead");
    await drafted();
    await alike("moves-held",[10,40,55],[whole[0],whole[1],whole[1]]);
    await store();
    await alike("moves-held-saved",[10,40,55],[whole[0],whole[1],whole[1]]);
    // So does one whose crop follows people in a tall frame, and it goes on from there.
    await page.goto(tall);
    await page.locator(".clip.v").first().waitFor();
    const [early,later,middle] = await views("tall",[10,45,30]), beside = [10,87,105], walked = [early,middle,later]; // held for two seconds
    await press("Hold the frame at the playhead");
    await drafted();
    await alike("tall-held",beside,walked);
    await store();
    await alike("tall-held-saved",beside,walked);
    await change();
    await alike("tall-held-live",beside,walked);
    // Transitions look as in the movie, five frames after they begin.
    await page.goto(mixes);
    await page.locator(".clip.v").nth(1).waitFor();
    const mixed = Array.from({length:9},(_,k)=>18*(k+1)+5), rendered = await views("mixes",mixed);
    await change();
    await alike("mixes-live",mixed,rendered);
    // One that the page cannot draw keeps the saved video on screen.
    await page.locator(".clip.v").nth(1).click();
    const comes = page.locator('.side select[data-field="transition"]');
    await comes.evaluate(unfold);
    await comes.selectOption("pixelize");
    await page.waitForFunction(()=>document.querySelector(".saved-chip").textContent === "Saved video");
    await comes.selectOption("wipeleft");
    const lasts = page.getByLabel("Length of the transition into clip 2, seconds",{exact:true});
    await lasts.fill("0.7"); // the shot has less beside the transition after it
    await lasts.blur();
    assert.equal(await lasts.inputValue(),"0.4");
    await lasts.fill("0.5");
    await page.evaluate(()=>document.activeElement.blur());
    await drafted();
    const chosen = [12,18,24,45], wiped = await views("mixes-chosen",chosen), {clips} = await store();
    assert.deepEqual([clips[1].transition,clips[1].start_frame],[{type:"wipeleft",d:.5},15]);
    await alike("mixes-chosen-saved",chosen,wiped);
    // A fast shot and a layer run on, instead of jumping after the clock again and again.
    await page.goto(fast);
    await page.locator(".tracks").waitFor();
    await change();
    const playing = page.evaluate(()=>new Promise(done=>{
      const seen = [], jump = ({target:v}) => { if (!v.paused && v.closest(".stage-plane")) seen.push([v.className,v.currentTime]); };
      addEventListener("seeking",jump,true);
      setTimeout(()=>{ removeEventListener("seeking",jump,true); done(seen); },2300);
    }));
    await page.keyboard.press("Space");
    const jumps = await playing;
    assert.ok(jumps.length<5,JSON.stringify(jumps));
    assert.deepEqual(errors,[]);
    console.log("Live pictures of stills, frames, cuts, moves, looks and transitions passed.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>app.stdin.end());
