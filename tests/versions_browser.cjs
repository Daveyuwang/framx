// Browser export, reattach and cancel, with a local synthetic source and real encoding.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const livePicture = require("./live_picture.cjs");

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
    film = Path(root)/"Film.mp4"
    headless.edit_video(film, timeline={"size":"640x360","captions":False,"video":[{"source":src,"in":a,"out":b,"mute":True} for a,b in ((.3,2.3),(8,10))]})
    quiet = Path(root)/"Quiet.mp4"
    headless.edit_video(quiet, timeline={"size":"640x360","captions":False,"video":[{"source":str(film),"mute":True}]})
    server = app.App()
    server.clip_url(asked)
    print(json.dumps([server.url() + "#/clip/" + app.uid(out), app.uid(asked), server.url() + "#/clip/" + app.uid(plain), server.clip_url(quiet)]))
    sys.stdin.read()
    server.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async () => {
  const [raw] = await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
  const [url, asked, plain, quiet] = JSON.parse(raw.toString());
  const browser = await chromium.launch({channel:"chrome"});
  const errors = [];
  try {
    const page = await browser.newPage({viewport:{width:1440,height:860},reducedMotion:"reduce",colorScheme:"dark"});
    page.setDefaultTimeout(9000);
    page.on("pageerror", e=>errors.push(e.message));
    const {drafted,follows,picture,same} = livePicture(page);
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
    const savedSet = (await (await page.request.get(new URL("/api/clips/"+url.split("/").at(-1)+"/versions",url).href)).json()).job.result;
    const chosen = savedSet.review_points[0];
    assert.ok(chosen.at > 1 && chosen.at < 3);
    await page.waitForFunction(frame=>{
      const frames = [...document.querySelectorAll(".review-still img")];
      return frames.length === 2 && frames.every(n=>n.naturalWidth>0 && n.src.includes("frame="+frame+"&version="));
    },chosen.frame);
    assert.equal(await page.locator(".review-reason").textContent(),"Title");
    assert.equal(await page.getByText("Streams decoded",{exact:true}).count(),2);
    const expand = button("Compare sizes");
    await expand.press("Enter");
    const comparison = page.getByRole("dialog",{name:"Compare sizes"});
    await comparison.waitFor();
    assert.equal(await comparison.locator(".review-times button").count(),3);
    assert.equal(await comparison.locator(".review-still").count(),2);
    await comparison.getByRole("button",{name:"Play around this frame"}).press("Enter");
    await page.waitForFunction(()=>[...document.querySelectorAll(".review-dialog video")].every(v=>!v.paused && v.readyState>=2));
    const players = await comparison.locator("video").elementHandles();
    assert.equal(await comparison.locator("video").evaluateAll(v=>v.filter(n=>!n.muted).length),1);
    await comparison.locator(".review-times button").nth(1).press("Enter");
    assert.ok((await Promise.all(players.map(v=>v.evaluate(n=>n.paused)))).every(Boolean));
    await page.keyboard.press("Escape");
    await page.locator(".review-dialog").waitFor({state:"detached"});
    assert.ok(await expand.evaluate(n=>document.activeElement===n));
    assert.equal(await page.locator(".review-times button").nth(1).getAttribute("aria-pressed"),"true");
    await page.locator(".review-times button").first().click();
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
    const old = await placed(title2);
    await page.keyboard.press("ArrowRight");
    await follows("format-wide");
    await page.getByLabel("Note",{exact:true}).fill("");
    await page.evaluate(()=>document.activeElement.blur());
    for (let k=0; k<3; k++) await page.keyboard.press("ArrowLeft");
    await pick("1080x1920",true);
    await page.keyboard.press("ArrowRight");
    await drafted();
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
    near(await placed(title2),live[0]);
    same(drawn,await picture("format-rendered"));  // the player stays at this moment
    await follows("format-tall");
    // A finished video in one clip is framed shot by shot.
    await page.goto(quiet);
    await page.locator(".clip.v").first().waitFor();
    await format.evaluate(node=>{node.open=true;});
    await pick("1080x1920",true);
    const shots = [];
    for (const [key,times,name] of [["ArrowRight",1,"first"],["ArrowRight",2,"second"]]) {
      for (let k=0; k<times; k++) await page.keyboard.press(key);
      await drafted();
      shots.push(await picture("film-live-"+name));
    }
    const framed = page.waitForResponse(r=>r.url().endsWith("/save"));
    await button("Save and render").click();
    assert.equal((await (await framed).json()).state.clips.length,2);
    await page.waitForFunction(()=>document.querySelector(".saved-chip").hidden);
    same(shots[1],await picture("film-second"));
    for (let k=0; k<2; k++) await page.keyboard.press("ArrowLeft");
    same(shots[0],await picture("film-first"));
    assert.deepEqual(errors,[]);
    console.log("Version framing, crop drag, cancellation, reattach, playback, audio and editable timeline passed.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>app.stdin.end());
