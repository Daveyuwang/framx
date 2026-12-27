const { once } = require("node:events");
const { spawn } = require("node:child_process");

const server = spawn("python", ["-u", "-c", `
import json, os, sys, subprocess, tempfile, copy, shutil
from pathlib import Path
from framx import app, follow, headless, local_cut, media, render, runs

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
    long = dict(size="320x180",fps=24,captions=False,loudness=False,video=[{"source":src,"in":0,"out":12}]*6)
    hour = dict(size="160x90",fps=5,captions=False,loudness=False,video=[*[{"source":src,"at":3,"duration":600}]*6,{"title":"The end","duration":60}])
    stage = copy.deepcopy(short)
    stage["overlays"] = [dict(text="Light",start=.1,end=2.5,position="top",size=.09,background="#101010CC"),
        dict(image=str(local_cut.SAMPLE/"wordmark.png"),box=[.1,.43,.29,.16],start=.2,end=2.8),
        {"source":src,"in":9,"mute":True,"box":[0,0,1,1],"fit":"cover","start":4,"end":5.5}]
    stage["subtitles"][0]["text"] = "One dial."
    stage["subtitles"].append(dict(start=4,end=5.5,text="Then listen."))
    stage["audio"][0]["fade_in"] = .5  # the example enters partway through a bar
    a = app.App()
    url = a.url()
    paths = {}
    for line in sys.stdin:
        req = line.strip()
        if req == "edit":
            result = headless.prepare_edit(out)
            tl = result["timeline"]
            print(json.dumps(dict(title=tl["overlays"][0],logo=tl["overlays"][1],subtitle=tl["subtitles"][0],
                                  style=tl.get("caption_style"),camera=tl["video"][0].get("camera"))))
        elif req == "proof":
            from framx import capcheck, revision
            diff = revision.compare(before,out,{"version":1,"preserve":[{"track":"mix"}]})
            report = capcheck.check_text(out,use_cloud=False)
            if directory := os.getenv("FRAMX_TEST_CAPTURE"):
                shutil.copy2(before,Path(directory)/before.name)
                shutil.copy2(out,Path(directory)/"saved.mp4")
                (Path(directory)/"check.txt").write_text(report)
                (Path(directory)/"diff.json").write_text(json.dumps(diff,ensure_ascii=False,indent=2))
            print(json.dumps(dict(check=report[:350],mix=diff["rules"][0]["state"],
                                  picture=any(c["track"]=="picture" for c in diff["changes"]))))
        elif req == "read":
            raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(out), "-map", "0:v:0",
                                           "-vf", "scale=1:1", "-pix_fmt","gray", "-f", "rawvideo","-"])
            print(json.dumps(dict(frames=len(raw))))
        else:
            out = base / (req + ".mp4")
            if req.startswith("short"):  # as if a title ran across this footage. A crop that follows it leaves bars to keep it whole
                follow.subjects = lambda video, start, end, **_: [{"text": [.2, .8]}] * round((end - start) * follow.FPS)
            if req not in paths:
                plan = stage if req.startswith("stage") else long if req=="long" else hour if req=="hour" else short
                if req.startswith("step-"):
                    plan = dict(long, fps=req[5:].replace("-", "/"), video=long["video"][:1])
                if req == "plate":
                    plan = copy.deepcopy(stage)
                    plan["overlays"][0] = dict(text="Maya Chen\\nProducer",style="lower-third",start=0,end=2.5)
                render.render_timeline(plan, str(out), use_defaults=False)
                before = base / "before.mp4"
                if plan is stage:
                    shutil.copy2(out,before)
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
module.exports = { server, request };
