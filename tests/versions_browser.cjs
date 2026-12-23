// Browser export, reattach and cancel, with a local synthetic source and real encoding.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile
from pathlib import Path
from PIL import Image
from framx import app, headless, local_cut, runs
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    src = str(local_cut.MOVIE.resolve())
    out = Path(root)/"Master.mp4"
    label = Image.new("RGBA",(1280,720))
    label.paste((255,80,40,255),(64,96,304,156))
    label.save(root+"/label.png")
    headless.edit_video(out, timeline={"video":[
        {"source":src,"in":.3,"out":1.3,"mute":True,"story":"Turn the dial"},
        {"source":src,"in":8,"out":10,"mute":True,"story":"Reveal the speaker","zoom":[1.25,1.25],"focus":[.5,.5]}],
        "audio":[{"source":src,"role":"music"}],"captions":False,
        "overlays":[{"text":"Mono M01","position":"bottom","start":1,"end":3},
                    {"image":root+"/label.png","box":[0,0,1,1],"start":1,"end":3}]})
    asked = Path(root)/"Asked.mp4"
    headless.edit_video(asked, video=out, size="9:16")
    plain = Path(root)/"Plain.mp4"
    headless.edit_video(plain, timeline={"video":[{"source":src,"in":.3,"out":2.3,"mute":True},
        {"source":src,"in":8,"out":10,"mute":True,"region":[.1,.1,.8,.8],"zoom":[1,1.5],"focus":[.3,.6]}],
        "captions":False,"overlays":[{"text":"A radio with one dial","position":"top-left","size":.09,"start":0,"end":4},
                                     {"image":root+"/label.png","box":[0,0,1,1],"start":0,"end":4}],
        "subtitles":[{"text":"把旋钮慢慢转到最右边，再听一遍","start":0,"end":4}],"caption_style":{"preset":"bold-box"}})
    photo = Path(root)/"Photo.mp4"
    Image.new("RGB",(64,36),(110,110,110)).save(root+"/grey.png")
    headless.edit_video(photo, timeline={"size":"640x360","video":[{"image":root+"/grey.png","duration":3}],"captions":False})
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
    headless.edit_video(still, timeline={"size":"640x360","video":[{"image":root+"/clear-30.png","duration":3,"background":"#803020"}],"captions":False,
        "overlays":[{"image":root+"/solid-10.png","box":[.1,.1,.4,.4],"start":0,"end":3,"blend":"multiply"}]})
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
        {"source":src,"in":.3,"out":2.3,"mute":True,"camera":{"from":[.4,.5,1.1],"to":[.6,.5,1.7],"ease":"linear"}}]})
    server = app.App()
    server.clip_url(asked)
    print(json.dumps([server.url() + "#/clip/" + app.uid(out), app.uid(asked), *(server.url() + "#/clip/" + app.uid(path) for path in (plain,photo,frames,still,cuts,moves))]))
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async () => {
  const [raw] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
  const [url, asked, plain, photo, frames, still, cuts, moves] = JSON.parse(raw.toString());
  const browser = await chromium.launch({channel:"chrome"});
  const errors = [];
  try {
    const page = await browser.newPage({viewport:{width:1440,height:860},reducedMotion:"reduce",colorScheme:"dark"});
    page.setDefaultTimeout(9000);
    page.on("pageerror", e=>errors.push(e.message));
    await page.goto(url+"/export");
    const button = name => page.getByRole("button",{name,exact:true});
    const sizes = page.getByRole("group",{name:"Output versions"});
    const choose = ratio => sizes.getByRole("button",{name:ratio,exact:true});
    const start = button("Create versions");
    const capture = async name => {
      await page.evaluate(()=>document.fonts.ready);
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+name+".png",fullPage:name!=="version-mobile"});
    };
    await sizes.waitFor();
    assert.ok(await start.isDisabled());
    await choose("9:16").press("Enter");
    await choose("1:1").click();
    assert.ok(await start.isEnabled());
    await page.getByLabel("Version framing").selectOption("pad");
    await capture("version-options");
    await start.click();
    const progress = page.getByRole("progressbar",{name:"Export progress"});
    await progress.waitFor();
    await button("Cancel export").click();
    await page.getByText(/Stopped. Finished versions/).waitFor({timeout:15000});
    await page.getByLabel("Version framing").selectOption("blur");
    const framing = button("Check framing");
    const dlg = page.getByRole("dialog",{name:"Check framing"});
    const preview = dlg.getByRole("img",{name:"Draft of the selected version"});
    const use = dlg.getByRole("button",{name:"Use framing"});
    const draft = async (width,height) => {
      await page.waitForFunction(([w,h])=>{
        const dialog = document.querySelector(".framing-dialog");
        const frame = dialog?.querySelector(".framing-picture img");
        return frame && !frame.hidden && !dialog.querySelector(".primary").disabled &&
          frame.naturalWidth === w && frame.naturalHeight === h;
      },[width,height],{timeout:25000});
      assert.ok(await preview.isVisible());
      assert.ok(await dlg.evaluate(node=>node.scrollWidth <= node.clientWidth));
    };
    await framing.press("Enter");
    await draft(540,960);
    await dlg.getByLabel("Shot framing").selectOption("focus");
    await dlg.getByLabel("Horizontal").press("ArrowRight");
    await draft(540,960);
    assert.equal(await dlg.getByLabel("Horizontal").inputValue(),"51");
    assert.ok(!await dlg.getByLabel("Vertical").isVisible());
    const whole = await dlg.locator(".crop-source").boundingBox();
    const point = k => [whole.x+whole.width*k,whole.y+whole.height/2];
    await page.mouse.move(...point(.51));
    await page.mouse.down();
    await page.mouse.move(...point(.63),{steps:6});
    await page.mouse.up();
    await draft(540,960);
    assert.equal(await dlg.getByLabel("Horizontal").inputValue(),"63");
    await capture("framing-focus");
    await dlg.getByRole("button",{name:"1:1",exact:true}).click();
    await draft(800,800);
    assert.equal(await dlg.getByLabel("Shot framing").inputValue(),"");
    await dlg.getByRole("button",{name:"Shot 2",exact:true}).click();
    await draft(800,800);
    // The label is a small part of a transparent picture over the whole frame. This shape gives it a place of its own,
    // and it makes room for the title that the user moves beside it.
    const label = async (part,side) => +await dlg.getByLabel(`Overlay ${part} ${side} percent`).inputValue();
    await dlg.getByText("Overlay position (%)",{exact:true}).click();
    assert.ok(Math.abs(await label("position","width") - 100*244/720) < .2);
    assert.ok(Math.abs(await label("area","width") - 100*244/1280) < .2);
    await dlg.getByLabel("Text position").selectOption("top");
    await draft(800,800);
    assert.ok(await label("position","width") < 100*244/720 - 1);
    await dlg.getByLabel("Overlay position left percent").fill("10");
    await draft(800,800);
    assert.equal(await label("position","left"),10);
    await page.setViewportSize({width:390,height:844});
    await page.emulateMedia({colorScheme:"light"});
    await capture("framing-mobile");
    await dlg.getByRole("button",{name:"9:16",exact:true}).click();
    await dlg.getByLabel("Shot framing").selectOption("pad");
    await dlg.getByText("Source area (%)",{exact:true}).click();
    // The part that the wide version was zoomed to is this shot's picture here.
    const area = side => dlg.getByLabel(`Source area ${side} percent`);
    assert.deepEqual(await Promise.all(["left","top","width","height"].map(side=>area(side).inputValue())),["10","10","80","80"]);
    await area("left").fill("30");
    await dlg.getByText(/inside the frame/).waitFor();
    assert.ok(await use.isDisabled());
    await area("width").fill("70");
    await draft(540,960);
    await page.setViewportSize({width:320,height:620});
    assert.ok(await dlg.evaluate(node=>node.scrollWidth <= node.clientWidth));
    await use.click();
    await page.getByText(/Adjusted framing for/).waitFor();
    await page.setViewportSize({width:1440,height:860});
    await page.emulateMedia({colorScheme:"dark"});
    await framing.press("Enter");
    await draft(540,960);
    assert.equal(await dlg.getByLabel("Horizontal").inputValue(),"63");
    await dlg.getByLabel("Shot framing").selectOption("pad");
    await dlg.getByRole("button",{name:"Reset 9:16"}).click();
    await page.keyboard.press("Escape");
    await dlg.waitFor({state:"detached"});
    const limit = page.getByLabel("Limit per video (MB)");
    await limit.fill("0");
    await start.click();
    assert.ok(await limit.evaluate(el => !el.checkValidity()));
    assert.equal(await progress.count(),0);
    await limit.fill("0.5");
    await start.click();
    await progress.waitFor();
    await page.getByRole("link",{name:"Library", exact:true}).click();
    const link = page.getByRole("link",{name:"Master.mp4",exact:true});
    await link.first().click();
    await page.waitForURL(/\/export$/);
    await page.getByText("Video versions",{exact:true}).waitFor();
    await page.waitForSelector(".version-progress, .version-result");
    await capture("version-progress");
    const vertical = page.getByRole("link",{name:"Open 1080x1920 version"});
    await vertical.waitFor({timeout:45000});
    const square = page.getByRole("link",{name:"Open 1080x1080 version"});
    await square.waitFor();
    const squareId = (await square.getAttribute("href")).split("/").at(-1);
    await page.waitForFunction(()=>[...document.querySelectorAll(".version-result img")].every(n=>n.naturalWidth>0));
    assert.equal(await page.getByText(/Mix matched/).count(),2);
    assert.equal(await page.locator(".version-result .file-bytes").count(),2);
    for (const size of await page.locator(".file-bytes").allTextContents()) assert.ok(parseFloat(size) <= .5 && size.endsWith("MB"));
    await vertical.scrollIntoViewIfNeeded();
    await capture("version-results");
    await page.setViewportSize({width:390,height:844});
    await page.emulateMedia({colorScheme:"light"});
    await vertical.evaluate(n=>n.scrollIntoView({block:"center", behavior:"instant"}));
    assert.ok(await vertical.evaluate(n=>n.getBoundingClientRect().bottom<innerHeight));
    await capture("version-mobile");
    await vertical.press("Enter");
    await page.waitForURL(/#\/clip\/[^/]+$/);
    await page.locator(".clip.v").first().waitFor();
    const id = page.url().split("/").at(-1);
    const st = await (await page.request.get(new URL("/api/clips/"+id,url).href)).json();
    assert.equal(st.size,"1080x1920");
    assert.equal(st.clips.length,2);
    assert.deepEqual(st.clips[0].own_focus,[.63,.5]);
    assert.equal(st.clips[1].own_fit,"pad");
    assert.deepEqual(st.clips[1].region,[.3,.1,.7,.8]);
    assert.equal(st.overlays[0].position[0],.5);
    assert.ok(st.overlays[0].position[1] < .74);  // above the text a phone app draws
    const [title,mark] = (await (await page.request.get(new URL("/api/clips/"+squareId,url).href)).json()).overlays;
    assert.equal(title.position,"top");
    assert.equal(mark.box[0],.1);
    assert.ok(mark.region[2] < .2);
    assert.equal(st.duration,3);
    // A format picked in the Inspector gives the picture that an agent makes when it is asked for one.
    await page.setViewportSize({width:1440,height:860});
    await page.goto(url);
    const format = page.locator('[data-sec="format"]');
    await page.locator(".clip.v").first().waitFor();
    await format.evaluate(node=>{node.open=true;});
    await format.locator("select[aria-label=Shape]").selectOption("1080x1920");
    const fill = name => format.getByRole("button",{name,exact:true,pressed:true});
    await fill("Auto").waitFor();
    await format.getByRole("button",{name:"Crop",exact:true}).click();
    await fill("Crop").waitFor();
    assert.ok(await format.getByRole("checkbox").isChecked());  // the crop follows, as it will be rendered
    await capture("format-crop");
    await button("Undo").click();
    await fill("Auto").waitFor();
    await button("Preview changes").click();
    await page.waitForFunction(()=>document.querySelector("dialog.draft-preview video").videoHeight === 1920);
    await page.keyboard.press("Escape");
    const answer = page.waitForResponse(r=>r.url().endsWith("/save"));
    await button("Save and render").click();
    const {state} = await (await answer).json();
    const chat = await (await page.request.get(new URL("/api/clips/"+asked,url).href)).json();
    const layout = ({size,clips,overlays}) => [size,clips.map(c=>[c.own_fit,c.own_focus,c.region,c.tracking]),overlays.map(o=>[o.text,o.position,o.box,o.region])];
    assert.deepEqual(layout(state),layout(chat));
    assert.notDeepEqual(state.overlays[0].position,"bottom");
    await capture("format-saved");
    // The player shows the new format before it is rendered.
    await page.goto(plain);
    await page.locator(".clip.v").first().waitFor();
    await format.evaluate(node=>{node.open=true;});
    const plane = page.locator(".stage-plane"), title2 = page.locator('.stage-layer[data-kind="title"]'), mark2 = page.locator('.stage-layer[data-kind="picture"]');
    const pick = async (size, asks) => {
      const laid = asks && page.waitForResponse(r=>r.url().endsWith("/layout"));
      await format.locator("select[aria-label=Shape]").selectOption(size);
      await laid;
      await page.waitForFunction(()=>document.querySelector(".saved-chip").textContent !== "Fitting the new shape…");
      await page.evaluate(()=>document.activeElement.blur());
    };
    const placed = async layer => { // its centre and height as shares of the frame
      const [a,b] = [await plane.boundingBox(),await layer.boundingBox()];
      return [(b.x+b.width/2-a.x)/a.width,(b.y+b.height/2-a.y)/a.height,b.height/a.height];
    };
    const near = (a, b, by = .004) => assert.ok(a.every((v,i)=>Math.abs(v-b[i])<by),a+" / "+b);
    const picture = async name => { // the frame in 180 x 320 points
      await page.waitForFunction(()=>[...document.querySelectorAll(".draft-source:not([hidden]), .screen > video")].every(v=>v.complete || v.readyState>=2 && !v.seeking));
      await page.waitForTimeout(200);
      const shot = await page.screenshot({clip:await plane.boundingBox(),...(process.env.FRAMX_TEST_CAPTURE ? {path:process.env.FRAMX_TEST_CAPTURE+"/"+name+".png"} : {})});
      return page.evaluate(async raw=>{
        const image = new Image();
        image.src = "data:image/png;base64,"+raw;
        await image.decode();
        const ctx = Object.assign(document.createElement("canvas"),{width:180,height:320}).getContext("2d");
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(image,0,0,180,320);
        return [...ctx.getImageData(0,0,180,320).data];
      },shot.toString("base64"));
    };
    const same = (live, movie) => {
      const off = movie.map((v,i)=>Math.abs(v-live[i])), apart = off.reduce((a,b)=>a+b)/off.length;
      const wrong = off.filter(v=>v>60).length/off.length*100; // something elsewhere, or of another size
      assert.ok(apart<6 && wrong<2,"the live picture is "+apart.toFixed(1)+" levels from the movie, and "+wrong.toFixed(2)+"% of it far off");
    };
    const unfold = n => { for (let d = n.closest("details"); d; d = d.parentElement.closest("details")) d.open = true; };
    const follows = async name => { // the live picture of the shot of a part that is slowly zoomed in, beside the movie's
      for (let k=0; k<2; k++) await page.keyboard.press("ArrowRight");
      const movie = await picture(name+"-pushed");
      const note = page.getByLabel("Note",{exact:true});
      await note.evaluate(unfold);
      await note.fill("Slower");
      await page.evaluate(()=>document.activeElement.blur());
      await page.waitForFunction(()=>document.querySelector(".saved-chip").textContent === "Live draft");
      same(await picture(name+"-pushed-live"),movie);
    };
    const old = await placed(title2);
    await page.keyboard.press("ArrowRight");
    await follows("format-wide");
    await page.getByLabel("Note",{exact:true}).fill("");
    await page.evaluate(()=>document.activeElement.blur());
    for (let k=0; k<3; k++) await page.keyboard.press("ArrowLeft");
    await pick("1080x1920",true);
    await page.keyboard.press("ArrowRight");
    const live = [await placed(title2),await placed(mark2)], drawn = await picture("format-live");
    assert.ok(live[0][2]>.03 && live[0][1]<.2 && live[1][0]>.1);
    const [cx,cy] = await plane.boundingBox().then(b=>[b.width*.1,b.height*.2]);
    const at = await title2.boundingBox();
    await page.mouse.move(at.x+at.width/2,at.y+at.height/2);
    await page.mouse.down();
    await page.mouse.move(at.x+at.width/2+cx,at.y+at.height/2+cy,{steps:5});
    await page.mouse.up();
    const moved = await placed(title2);
    near(moved,[live[0][0]+.1,live[0][1]+.2,live[0][2]],.02);  // it keeps its size and line
    near(await placed(mark2),live[1]);
    await pick("source");
    near((await placed(title2)).slice(0,2),old);  // the saved format keeps its own place
    await button("Undo").click();
    near(await placed(title2),moved);
    await button("Undo").click();
    near(await placed(title2),live[0]);
    const kept = page.waitForResponse(r=>r.url().endsWith("/save"));
    await button("Save and render").click();
    assert.equal((await (await kept).json()).state.size,"1080x1920");
    await page.waitForFunction(()=>document.querySelector(".saved-chip").hidden);
    await page.keyboard.press("ArrowRight");
    near(await placed(title2),live[0]);
    same(drawn,await picture("format-rendered"));
    await follows("format-tall");
    for (const [name, link] of Object.entries({
      photo, // as light as in the movie
      frames, // numbered pictures as a shot and over it, transparent ones too
      still, // a transparent picture over its background, and one that darkens it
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
      const seen = q => [...document.querySelectorAll(q)].filter(v=>!v.hidden);
      const videos = live ? [".draft-picture video",".edit-plane video"].map(q=>seen(q)[0]) : Array(2).fill(document.querySelector(".screen > video"));
      for (let still=0; still<2;) {
        await new Promise(requestAnimationFrame);
        still = [...document.querySelectorAll(live ? ".draft-picture video, .edit-plane video" : ".screen > video")].every(v=>v.readyState>=2 && !v.seeking) ? still+1 : 0;
      }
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
    await page.waitForFunction(()=>document.querySelector(".saved-chip").textContent === "Live draft" && document.querySelector(".screen.live"));
    const [before,jumped] = [await walk(56),await cutTo()], done = page.waitForResponse(r=>r.url().endsWith("/save"));
    await button("Save and render").click();
    const movie = (await (await done).json()).state;
    await page.waitForFunction(()=>document.querySelector(".saved-chip").hidden);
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
    await page.waitForFunction(()=>document.querySelector(".screen.live"));
    assert.deepEqual(await shown(),held);
    await press("Add text at the playhead");
    await page.getByLabel("Text on screen 2",{exact:true}).fill("Hold");
    await page.locator('.stage-layer[data-kind="title"]').waitFor();
    await page.evaluate(()=>document.activeElement.blur());
    const holding = page.waitForResponse(r=>r.url().endsWith("/save"));
    await button("Save and render").click();
    await holding;
    await page.waitForFunction(()=>document.querySelector(".saved-chip").hidden);
    assert.deepEqual((await walk(here+20)).slice(here-1),[after[here-1],...Array(20).fill(held)]);
    // Cut in two or held, a shot that zooms or pans looks as it did.
    {
      await page.goto(moves);
      await page.locator(".clip.v").nth(1).waitFor();
      const go = async frame => {
        for (let k=0; k<6; k++) await page.keyboard.press("ArrowLeft");
        for (let k=0; k<frame; k++) await page.keyboard.press("Shift+ArrowRight");
      };
      const views = async (name, frames) => {
        const seen = [];
        for (const frame of frames) {
          await go(frame);
          seen.push(await picture(name+"-"+frame));
        }
        return seen;
      };
      const drafted = () => page.waitForFunction(()=>document.querySelector(".saved-chip").textContent === "Live draft" && document.querySelector(".screen.live"));
      const store = async () => {
        const done = page.waitForResponse(r=>r.url().endsWith("/save"));
        await button("Save and render").click();
        await done;
        await page.waitForFunction(()=>document.querySelector(".saved-chip").hidden);
      };
      const alike = (seen, want) => seen.forEach((shot,k)=>same(shot,want[k]));
      const spots = [10,40,70,110], whole = await views("moves",spots);
      for (const frame of [90,20]) {
        await go(frame);
        await page.keyboard.press("s");
      }
      await drafted();
      alike(await views("moves-cut",spots),whole);
      await store();
      alike(await views("moves-cut-saved",spots),whole);
      await go(40);
      await press("Hold the frame at the playhead");
      await drafted();
      alike(await views("moves-held",[10,40,55]),[whole[0],whole[1],whole[1]]);
      await store();
      alike(await views("moves-held-saved",[10,40,55]),[whole[0],whole[1],whole[1]]);
    }
    assert.deepEqual(errors,[]);
    console.log("Version framing, crop drag, cancellation, reattach, playback, audio and editable timeline passed.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>app.stdin.end());
