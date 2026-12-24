// Studio in WebKit, the engine of Safari. There a video needs longer to start than in Chrome, and a file may sound only after a key press
// or a click, so a live draft can stutter or fall silent there alone. It also has colours, transparency and blends of its own.
const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, shutil, tempfile
from pathlib import Path
from PIL import Image, ImageDraw
from framx import app, headless, local_cut, runs
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src, movie = local_cut.MOVIE.resolve(), Path(root)/"Cuts.mp4"
    files = [shutil.copy(src,f"{root}/{k}.mp4") for k in range(4)] # each shot needs a file of its own
    cuts = {"size":"640x360","captions":False,"video":[{"source":f,"in":a,"out":a+2.5} for f,a in zip(files,(1,5,3,8))],
        "audio":[{"source":str(src),"in":2,"start":6,"role":"music"}]}
    first = headless.edit_video(movie, timeline=cuts)
    shorter = Path(root)/"Shorter.mp4"
    headless.edit_video(shorter, base=movie, version=first["version"], timeline={**cuts,"video":cuts["video"][:1]+cuts["video"][2:]})
    looks, photo = Path(root)/"Looks.mp4", f"{root}/photo.png"
    Image.linear_gradient("L").resize((640,360)).convert("RGB").save(photo)
    for k in range(30):
        picture = Image.new("RGBA",(640,360))
        ImageDraw.Draw(picture).rectangle([80,60,560,300],fill=(230,160,60,140))
        picture.save(f"{root}/clear-{k:02d}.png")
    clear = {"pattern":root+"/clear-%02d.png","count":30,"fps":30}
    headless.edit_video(looks, timeline={"size":"640x360","fps":30,"captions":False,"video":[{"image":photo,"duration":1},{"color":"#3060a0","duration":1},
        {"sequence":clear,"background":"#305030"},{"source":str(src),"in":3,"out":4,"fit":"blur","region":[.2,0,.4,1]},{"source":str(src),"in":5,"out":6}],
        "overlays":[{"image":photo,"start":4,"end":5,"box":[.1,.1,.6,.8],"fit":"cover","blend":"screen"}]})
    server = app.App()
    print(json.dumps([server.clip_url(path) for path in (movie,looks,shorter)]))
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

const until = async test => {
  for (let k=0; k<400; k++) { if (test()) return; await new Promise(done=>setTimeout(done,30)); }
  throw Error("waited for "+test);
};
// Change something that no picture shows.
const change = async () => {
  const note = [...document.querySelectorAll("label.field")].find(label=>label.firstChild.textContent === "Note").querySelector("textarea");
  note.value = "Slower";
  note.dispatchEvent(new Event("input",{bubbles:true}));
  await until(()=>document.querySelector(".screen.live"));
};
const plays = async () => {
  await until(()=>document.querySelectorAll(".clip.v").length === 4);
  await change();
  const {get,set} = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,"currentTime"), jumps = [];
  Object.defineProperty(HTMLMediaElement.prototype,"currentTime",{ get, set(to) {
    if (!this.paused && !this.muted) jumps.push([this.tagName,get.call(this),to]);
    set.call(this,to);
  } });
  const seen = [], start = performance.now();
  await press(" ");
  await new Promise(done=>{
    const look = () => {
      const video = document.querySelector(".draft-shot:not([hidden]) video"), music = document.querySelector(".draft-picture > audio");
      seen.push([!video.paused && !video.muted,!!music && !music.paused]);
      const over = document.querySelector('[aria-label="Play"]') && performance.now()-start>1000;
      if (over || performance.now()-start>20000) done();
      else requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  });
  const took = (performance.now()-start)/1000, late = seen.slice(seen.length*.7), share = k => late.filter(x=>x[k]).length/late.length;
  return { took, jumps, sound:share(0), music:share(1), errors };
};
// Both movies of a comparison play side by side. The older one has a shot more.
const pairs = async () => {
  await until(()=>document.querySelector(".compare-saved"));
  document.querySelector(".compare-saved").click();
  await until(()=>document.querySelector("dialog[open] fieldset:not([hidden])"));
  [...document.querySelectorAll("dialog button")].find(button=>button.textContent === "Compare frames").click();
  const videos = [...document.querySelectorAll(".pair-images video")], frame = document.querySelector(".pair-scrub input"), jumps = [];
  const ready = () => until(()=>videos.every(video=>video.readyState>1 && !video.seeking));
  await ready();
  frame.value = 0;
  frame.dispatchEvent(new Event("input"));
  await ready();
  videos.forEach((video,k)=>video.addEventListener("seeking",()=>jumps.push([k ? "after" : "before",video.currentTime])));
  const start = performance.now();
  await press(" ");
  await until(()=>frame.value === frame.max);
  return { took:(performance.now()-start)/1000, jumps, errors };
};
// After a save the player stands where the draft stood.
const saves = async () => {
  await until(()=>document.querySelectorAll(".clip.v").length === 4);
  const video = document.querySelector(".screen > video"), clock = () => document.querySelector(".transport").textContent;
  await until(()=>video.readyState>1 && !video.seeking);
  await change();
  await press("]");
  await press("]");
  await until(()=>clock().startsWith("0:05"));
  [...document.querySelectorAll("button")].find(button=>button.textContent === "Save and render").click();
  await until(()=>document.querySelector(".saved-chip").hidden && video.readyState>1 && !video.seeking);
  return { clock:clock(), at:video.currentTime, errors };
};
// How far the live draft is from the movie at the start of each shot, in levels.
const compares = async () => {
  await until(()=>document.querySelectorAll(".clip.v").length === 5);
  const {x,y,width,height} = document.querySelector(".stage-plane").getBoundingClientRect(), saved = [], off = [];
  const view = async () => {
    await until(()=>[...document.querySelectorAll(".screen > video, .draft-source, .stage-layer :is(img,video)")]
      .every(node=>node.tagName === "IMG" ? node.complete : node.readyState>1 && !node.seeking));
    await new Promise(done=>setTimeout(done,200));
    return look([x,y,width,height]);
  };
  for (let k=0; k<5; k++) { if (k) await press("]"); saved.push(await view()); }
  await change();
  for (let k=4; k>=0; k--) {
    const live = await view();
    off[k] = live.reduce((sum,v,i)=>sum+Math.abs(v-saved[k][i]),0)/live.length*4/3;
    await press("[");
  }
  return { off, errors };
};

(async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(),"framx-webkit-"));
  try {
    const tool = path.join(folder,"webkit"), steps = path.join(folder,"steps.js");
    execFileSync("xcrun",["swiftc","-O","-o",tool,path.join(__dirname,"webkit.swift")],{stdio:["ignore","ignore","inherit"]});
    const [urls] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
    const [movie,looks,shorter] = JSON.parse(urls.toString());
    const run = (url,test) => {
      fs.writeFileSync(steps,`const until = ${until}, change = ${change}; return (${test})()`);
      return JSON.parse(execFileSync(tool,[url,steps],{encoding:"utf8"}));
    };
    const {off,errors} = run(looks,compares);
    assert.deepEqual(errors,[]);
    assert.ok(Math.max(...off)<4,"levels between the draft and the movie: "+off.map(v=>v.toFixed(1)).join(", "));
    const played = run(movie,plays);
    assert.deepEqual(played.errors,[]);
    assert.ok(played.took<13,"10 seconds took "+played.took.toFixed(1));
    assert.ok(played.sound>.9 && played.music>.9,`the last shots sounded for ${played.sound.toFixed(2)} of their time, the music for ${played.music.toFixed(2)}`);
    assert.ok(played.jumps.length<6,"the picture or the sound jumps: "+JSON.stringify(played.jumps));
    const pair = run(shorter,pairs);
    assert.deepEqual(pair.errors,[]);
    assert.ok(pair.took<11 && pair.jumps.length<10,`7.5 seconds took ${pair.took.toFixed(1)}, and a movie jumps: `+JSON.stringify(pair.jumps));
    const saved = run(movie,saves);
    assert.deepEqual(saved.errors,[]);
    assert.ok(saved.clock.startsWith("0:05") && Math.abs(saved.at-5)<.04,"after the save the player stands at "+saved.at);
    console.log(`In WebKit a live draft looks like the movie and plays through its cuts with sound: ${played.took.toFixed(1)} s for 10. A comparison takes ${pair.took.toFixed(1)} s for 7.5.`);
  } finally { fs.rmSync(folder,{recursive:true}); }
})().catch(e=>{console.error(e.stdout || e); process.exitCode=1;}).finally(()=>app.stdin.end());
