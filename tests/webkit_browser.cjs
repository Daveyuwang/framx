// Studio in WebKit, the engine of Safari. There a video needs longer to start than in Chrome, and a file may sound only after a key press
// or a click, so a live draft can stutter or fall silent there alone.
const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, shutil, tempfile
from pathlib import Path
from framx import app, headless, local_cut, runs
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src, movie = local_cut.MOVIE.resolve(), Path(root)/"Cuts.mp4"
    files = [shutil.copy(src,f"{root}/{k}.mp4") for k in range(4)] # each shot needs a file of its own
    headless.edit_video(movie, timeline={"size":"640x360","captions":False,"video":[{"source":f,"in":a,"out":a+2.5} for f,a in zip(files,(1,5,3,8))],
        "audio":[{"source":str(src),"in":2,"start":6,"role":"music"}]})
    server = app.App()
    print(json.dumps(server.clip_url(movie)))
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

const plays = async () => {
  const until = async test => {
    for (let k=0; k<400; k++) { if (test()) return; await new Promise(done=>setTimeout(done,30)); }
    throw Error("waited for "+test);
  };
  await until(()=>document.querySelectorAll(".clip.v").length === 4);
  const note = [...document.querySelectorAll("label.field")].find(label=>label.firstChild.textContent === "Note").querySelector("textarea");
  note.value = "Slower"; // something that no picture shows
  note.dispatchEvent(new Event("input",{bubbles:true}));
  await until(()=>document.querySelector(".screen.live"));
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

(async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(),"framx-webkit-"));
  try {
    const tool = path.join(folder,"webkit"), steps = path.join(folder,"steps.js");
    execFileSync("xcrun",["swiftc","-O","-o",tool,path.join(__dirname,"webkit.swift")],{stdio:["ignore","ignore","inherit"]});
    fs.writeFileSync(steps,`return (${plays})()`);
    const [url] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
    const played = JSON.parse(execFileSync(tool,[JSON.parse(url.toString()),steps],{encoding:"utf8"}));
    assert.deepEqual(played.errors,[]);
    assert.ok(played.took<13,"10 seconds took "+played.took.toFixed(1));
    assert.ok(played.sound>.9 && played.music>.9,`the last shots sounded for ${played.sound.toFixed(2)} of their time, the music for ${played.music.toFixed(2)}`);
    assert.ok(played.jumps.length<6,"the picture or the sound jumps: "+JSON.stringify(played.jumps));
    console.log("A live draft plays through its cuts with sound in WebKit: "+played.took.toFixed(1)+" s for 10, jumps "+played.jumps.length+".");
  } finally { fs.rmSync(folder,{recursive:true}); }
})().catch(e=>{console.error(e.stdout || e); process.exitCode=1;}).finally(()=>app.stdin.end());
