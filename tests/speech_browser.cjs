// Exercise the real clip and transcript endpoints. Optionally use vv's synthetic narrated talk.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const live = !!process.env.FRAMX_TEST_TALK;

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile, shutil
from pathlib import Path
from framx import app, runs
from tests.helpers import make_video, make_index, sample_words
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    src=Path(root)/"Small teams.mp4"
    if os.environ.get("FRAMX_TEST_TALK"):
        shutil.copyfile(os.environ["FRAMX_TEST_TALK"],src)
    else:
        make_video(src, duration=12)
        words=[]
        for i, text in enumerate(("Hello.", "Let's decide.", "Good morning.", "Meetings matter.",
                                  "One rule.", "Say it.", "Fewer meetings.", "That worked.", "Goodbye.")):
            t=i*1.1+.15
            words.append(dict(sample_words()[0],w=text,s=t,e=t+.63,on=t,off=t+.63,cut_after=t+.85))
        make_index(src,words)
        tutorial=make_video(Path(root)/"演示.mp4",duration=110,size="240x144",fps=12)
        rows=[]
        for n in range(1,211):
            t=n*.5
            text="贴好蓝色胶带。" if n in (3,127,194) else f"第{n}句。"
            rows.append(dict(sample_words()[0],w=text,s=t,e=t+.34,on=t,off=t+.34,cut_after=t+.38))
        make_index(tutorial,rows,language="zh")
        app.add_video(str(tutorial))
    app.settings_path().parent.mkdir(parents=True, exist_ok=True)
    app.settings_path().write_text(json.dumps({"clips":root+"/edits"}))
    runs.statuses=lambda:[]
    item=app.add_video(str(src))
    if not os.environ.get("FRAMX_TEST_TALK"):
        from framx import headless
        headless.edit_video(Path(root)/"Retimed.mp4",video=src,cuts=[[.14,6.13]],speed=.943846,check="media")
        views=[{"source":str(src),"in":t,"out":t+4} for t in (6,0)]
        headless.edit_video(Path(root)/"Split.mp4",panels={"clips":views,"sound":1},size="960x270",check="media")
    a=app.App()
    print(a.url()+"#/cut/"+item["id"])
    sys.stdin.read()
    a.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async()=>{
  const [raw]=await Promise.race([once(app.stdout,"data"),once(app,"exit").then(()=>{throw Error("App exited");})]);
  const url=raw.toString().trim();
  const browser=await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  const errors=[];
  try {
    const page=await browser.newPage({viewport:{width:1440,height:900},colorScheme:"dark",reducedMotion:"reduce"});
    await page.addInitScript(()=>{
      Object.defineProperty(navigator,"clipboard",{value:{writeText:async text=>{window.lastCopy=text;}}});
    });
    page.setDefaultTimeout(10000);
    page.on("pageerror",e=>errors.push(e.message));
    page.on("request",r=>{if(r.url().endsWith("/api/runs")) errors.push("Unexpected agent run");});
    await page.goto(url);
    const button=name=>page.getByRole("button",{name,exact:true});
    const dlg=page.getByRole("dialog",{name:"Select by text"});
    const keep=n=>button("Keep sentence "+n);
    const search=page.getByLabel("Find in transcript");
    const capture=async name=>{
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.ok(await dlg.evaluate(el=>el.scrollWidth<=el.clientWidth));
      if (process.env.FRAMX_TEST_CAPTURE)
        await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+name+".png"});
    };
    await button("Select by text").click();
    if (live) {
      await button("Transcribe on this Mac").click();
      await page.getByRole("progressbar",{name:"Transcription progress"}).waitFor();
      await button("Close transcript").click();
      await button("Select by text").click();
    }
    await dlg.locator("input[type=search]:visible, [role=alert]:visible").first().waitFor({timeout:live ? 180000 : 10000});
    assert.ok(await search.isVisible(), await dlg.locator("[role=alert]").textContent());
    const action=page.getByRole("combobox",{name:"Sentence action"});
    await action.selectOption("remove");
    await button("Cut out sentence 5").click();
    await button("Play joins").click();
    await page.waitForFunction(()=>!document.querySelector(".speech-dialog video")?.paused);
    await button("Stop").click();
    await capture("speech-remove");
    await page.setViewportSize({width:320,height:640});
    await capture("speech-remove-320");
    await button("Remove selection").click();
    await dlg.waitFor({state:"hidden"});
    assert.equal(await page.locator(".cut-list li").count(),2);
    assert.ok(!(await page.getByLabel("Add captions and SRT").isChecked()));
    await button("Copy for agent").click();
    const removal = JSON.parse((await page.evaluate(()=>window.lastCopy)).split("\n").at(-1));
    assert.deepEqual(removal.remove.sentences,[5]);
    assert.ok(removal.remove.transcript && !removal.selection && !removal.cuts);
    await button("Select by text").click();
    assert.equal(await action.inputValue(),"remove");
    assert.equal(await button("Cut out sentence 5").getAttribute("aria-pressed"),"true");
    await button("Close transcript").click();
    await button("Undo").click();
    assert.equal(await page.locator(".cut-list li").count(),1);
    await page.setViewportSize({width:1440,height:900});
    await button("Select by text").click();
    assert.equal(await action.inputValue(),"keep");
    await search.fill("meetings");
    await keep(4).click();
    assert.equal(await keep(4).getAttribute("aria-pressed"),"true");
    await search.fill("");
    await keep(8).click({modifiers:["Shift"]});
    await button("Play selection").click();
    await page.waitForFunction(()=>document.querySelector(".speech-dialog video")?.currentTime>3);
    await page.locator(".speech-line.speaking").first().waitFor();
    await button("Stop").click();
    await capture("speech-picks");
    await page.setViewportSize({width:390,height:844});
    await page.emulateMedia({colorScheme:"light"});
    await search.fill("meetings");
    await capture("speech-mobile");
    await page.setViewportSize({width:320,height:640});
    await capture("speech-320");
    await button("Review selection order").click();
    await button("Move sentence 6 earlier").click();
    const ordered=page.getByRole("list",{name:"Selected sentences in order"});
    assert.equal(await ordered.locator("li>button").nth(1).getAttribute("aria-label"),"Play selection sentence 6");
    await capture("speech-order");
    await button("Move sentence 6 later").press("Enter");
    await button("Use selection").click();
    await dlg.waitFor({state:"hidden"});
    const captions=page.getByLabel("Add captions and SRT");
    await captions.waitFor();
    assert.ok(await captions.isChecked());
    assert.equal(await page.locator(".cut-list li").count(),1);
    await button("Undo").click();
    await captions.waitFor({state:"hidden"});
    await button("Redo").click();
    await button("Copy for agent").click();
    const copy=async()=>JSON.parse((await page.evaluate(()=>window.lastCopy)).split("\n").at(-1));
    const picked=await copy();
    assert.deepEqual(picked.selection.sentences,[4,5,6,7,8]);
    assert.ok(picked.video.endsWith("Small teams.mp4"));
    const library=JSON.parse((await page.evaluate(()=>window.lastCopy)).match(/^Library (.*)$/m)[1]);
    const plan=JSON.parse(execFileSync("python",["-m","framx","edit-video",picked.video+".cut.mp4",
      "--video",picked.video,"--version",picked.version,"--selection",JSON.stringify(picked.selection),
      "--captions","--dry-run","--json"],{env:{...process.env,...library},encoding:"utf8"}));
    assert.equal(plan.status,"planned");
    assert.ok(plan.speech_captions>0);
    await button("Select by text").click();
    await search.waitFor();
    assert.equal(await keep(5).getAttribute("aria-pressed"),"true");
    await page.keyboard.press("Escape");
    const start=page.getByLabel("Start in seconds");
    const original=+(await start.inputValue());
    await start.fill(String(original+.1));
    await start.press("Enter");
    await button("Copy for agent").click();
    assert.deepEqual((await copy()).cuts[0][0],original+.1);
    assert.ok(!(await copy()).selection);
    await button("Undo").click();
    await page.setViewportSize({width:1280,height:800});
    const created=page.waitForResponse(r=>r.url().endsWith("/cut"),{timeout:60000});
    await button("Create cut").click();
    const {id}=await (await created).json();
    assert.ok(id);
    await page.waitForURL("**/#/clip/"+id);
    const st=await (await page.request.get(new URL("/api/clips/"+id,url).href)).json();
    assert.equal(st.clips.length,1);
    assert.ok(st.cues.length);
    assert.ok(Math.abs(st.clips[0].in-original)<.001);
    if (!live) {
      await page.getByRole("tab",{name:"Inspector",exact:true}).click();
      const settings=page.locator('[data-sec="captions"]');
      await settings.waitFor();
      if (!await settings.evaluate(el=>el.open)) await settings.locator("summary").click();
      const choice=page.getByLabel("Caption style",{exact:true});
      await choice.selectOption("karaoke-highlight");
      assert.equal(await choice.inputValue(),"karaoke-highlight");
      const ruler=page.locator(".ruler");
      const width=(await ruler.boundingBox()).width;
      await ruler.click({position:{x:width*(st.cues[0][0]+.15)/st.duration,y:6}});
      const cue=page.locator('[data-layer="cue"] .layer-content');
      await cue.locator("span").waitFor();
      assert.ok((await cue.textContent()).includes("Meetings"));
      await choice.selectOption("word-pop");
      await cue.waitFor();
      assert.ok(await settings.locator(".seg").evaluate(el=>new Set([...el.children].map(b=>b.offsetTop)).size===1));
      if (process.env.FRAMX_TEST_CAPTURE)
        await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/caption-style.png"});
      const sound=page.locator('[data-sec="sound"]');
      if (!await sound.evaluate(el=>el.open)) await sound.locator("summary").click();
      await page.getByLabel("Clean up speech",{exact:true}).check();
      await page.getByText(/Use Preview changes to hear/).waitFor();
      const wrote=page.waitForResponse(r=>r.url().endsWith("/save"));
      await button("Save and render").click();
      assert.ok((await wrote).ok());
      await page.waitForFunction(()=>document.querySelector('[data-sec="captions"] select')?.value==="word-pop");
      const updated=await (await page.request.get(new URL("/api/clips/"+id,url).href)).json();
      assert.equal(updated.settings.caption_style.preset,"word-pop");
      assert.equal(updated.settings.voice_clean,true);
      assert.deepEqual(updated.cues.map(c=>c.slice(0,2)),st.cues.map(c=>c.slice(0,2)));
      // Mute a word from its menu, save it, then give it its sound back.
      const word=name=>page.locator(".passage").getByRole("button",{name,exact:true});
      await word("Say it.").click();
      await button("Mute this word").click();
      await word("Say it., muted").waitFor();
      await button("Unmute “Say it.”").click();
      await word("Say it.").waitFor();
      await button("Undo").click();
      await word("Say it., muted").waitFor();
      const muted=page.waitForResponse(r=>r.url().endsWith("/save"));
      await button("Save and render").click();
      assert.ok((await muted).ok());
      const silent=(await (await page.request.get(new URL("/api/clips/"+id,url).href)).json()).clips[0].mute_at;
      assert.equal(silent.length,1);
      assert.ok(silent[0][0]<5.65 && silent[0][1]>6.28);
      if (process.env.FRAMX_TEST_CAPTURE)
        await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/muted-word.png"});
      await word("Say it., muted").click();
      await page.getByRole("button",{name:"Unmute this word",exact:true}).click();
      await word("Say it.").waitFor();
      await button("Discard").click();
      await word("Say it., muted").waitFor();
      // Take a passage out and save with the playhead behind it.
      const passages=page.locator(".passage");
      await page.evaluate(()=>document.activeElement.blur());
      for (const key of ["[","ArrowRight","ArrowRight","s","ArrowRight","s"]) await page.keyboard.press(key);
      assert.equal(await passages.count(),3);
      await passages.nth(1).hover();
      await passages.nth(1).getByRole("button",{name:"Remove",exact:true}).click();
      await button("Save and render").click();
      await button("Save and render").waitFor();
      assert.ok(await button("Save and render").isDisabled());
      assert.equal(await passages.count(),2);
      // An end card with only its second line is still there after a reload.
      const line=page.locator('[data-card-line="2"]');
      const card=page.locator('[data-sec="card"]');
      if (!await card.evaluate(el=>el.open)) await card.locator("summary").click();
      const kept=page.waitForResponse(r=>r.url().endsWith("/draft"));
      await line.fill("Thank you");
      await kept;
      await page.reload();
      await page.getByText(/^Unsaved changes restored/).waitFor();
      await page.getByRole("tab",{name:"Inspector",exact:true}).click();
      assert.equal(await line.inputValue(),"Thank you");
      await button("Discard").click();
      // After a cut the live picture and the track have the caption lines that framx writes for it. Capitals tell them from the page's own.
      let written;
      await page.route("**/layout",async route=>{
        const answer=await (await route.fetch()).json();
        for (const [,,,words] of answer.cues) for (const word of words) word.w=word.w.toUpperCase();
        for (const cue of answer.cues) cue[2]=cue[2].toUpperCase();
        written=answer.cues.map(cue=>cue[2]);
        await route.fulfill({json:answer});
      });
      await passages.first().hover();
      await passages.first().getByRole("button",{name:"Remove",exact:true}).click();
      await page.evaluate(()=>document.activeElement.blur());
      for (const key of ["[","[",...Array(9).fill("Shift+ArrowRight")]) await page.keyboard.press(key);
      await page.waitForFunction(()=>/^[^a-z]+$/.test(document.querySelector('[data-layer="cue"] .layer-content')?.textContent));
      const track=await page.locator('[data-lane="CC"] .clip').evaluateAll(lines=>lines.map(line=>line.title));
      assert.ok(track.length>1);
      assert.deepEqual(track,written);
      await page.unroute("**/layout");
      const home=await (await page.request.get(new URL("/api/home",url).href)).json();
      const retimed=home.clips.find(c=>c.name==="Retimed.mp4");
      assert.ok(retimed);
      await page.goto(url.split("#")[0]+"#/clip/"+retimed.id);
      const speed=page.getByLabel("Speed of clip 1",{exact:true});
      await speed.waitFor();
      assert.equal(await speed.locator("option:checked").textContent(),"0.94x");
      const times=page.locator(".media-row .times");
      assert.doesNotMatch(await times.textContent(),/0\.94x/);
      assert.ok(await times.evaluate(el=>el.clientHeight<35 && [...el.querySelectorAll("input")].every(n=>n.validity.valid)));
      await page.getByText(/Trim retimed clips using source times/).waitFor();
      await page.getByRole("tab",{name:"Source transcript"}).click();
      await page.getByRole("button",{name:/Listen to.*Meetings matter/}).first().waitFor();
      // A sentence that is added from there shows in the live picture.
      await button("Add “Goodbye.” to the clip").click();
      await page.waitForFunction(()=>document.querySelector(".saved-chip").textContent==="Live draft");
      await button("Discard").click();
      // A talk in a split screen: turn captions on, see them on the live picture and in the export.
      const split=home.clips.find(c=>c.name==="Split.mp4");
      await page.goto(url.split("#")[0]+"#/clip/"+split.id);
      await page.getByRole("tab",{name:"Inspector",exact:true}).click();
      await settings.waitFor();
      if (!await settings.evaluate(el=>el.open)) await settings.locator("summary").click();
      await page.getByLabel("Burn in captions",{exact:true}).check();
      if (!await sound.evaluate(el=>el.open)) await sound.locator("summary").click();
      await page.getByLabel("Clean up speech",{exact:true}).check();
      const box=await ruler.boundingBox();
      await ruler.click({position:{x:box.width*.4/4,y:6}});
      await page.waitForFunction(()=>document.querySelector('[data-layer="cue"] .layer-content')?.textContent==="Hello.");
      if (process.env.FRAMX_TEST_CAPTURE)
        await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/split-captions.png"});
      const burned=page.waitForResponse(r=>r.url().endsWith("/save"));
      await button("Save and render").click();
      assert.ok((await burned).ok());
      let shown=[];
      for (let k=0;k<60 && !shown.length;k++) {
        await page.waitForTimeout(250);
        const now=await (await page.request.get(new URL("/api/clips/"+split.id,url).href)).json();
        shown=now.settings.voice_clean ? now.cues.map(c=>c[2]) : [];
      }
      assert.equal(shown[0],"Hello.");
      const tutorial=home.videos.find(v=>v.name==="演示.mp4");
      await page.goto(url.split("#")[0]+"#/cut/"+tutorial.id);
      await button("Select by text").click();
      const active=dlg.locator(".speech-line[aria-current=true]");
      await search.fill("不存在");
      await dlg.getByText(/No matching sentences/).waitFor();
      await search.fill("蓝色胶带");
      assert.equal(await active.getAttribute("data-index"),"2");
      await search.press("Shift+Enter");
      assert.equal(await active.getAttribute("data-index"),"193");
      await search.press("Enter");
      assert.equal(await active.getAttribute("data-index"),"2");
      await button("Next match").click();
      assert.equal(await active.getAttribute("data-index"),"126");
      assert.equal(await active.locator("mark").textContent(),"蓝色胶带");
      await keep(127).click();
      await keep(128).click({modifiers:["Shift"]});
      assert.equal(await page.evaluate(()=>String(getSelection())),"");
      await page.setViewportSize({width:320,height:640});
      await page.waitForFunction(()=>{
        const box=document.querySelector(".speech-lines").getBoundingClientRect();
        const row=document.querySelector(".speech-line[aria-current=true]").getBoundingClientRect();
        return row.top>=box.top && row.bottom<=box.bottom;
      });
      await capture("speech-zh-search");
      await button("Previous match").click();
      assert.equal(await active.getAttribute("data-index"),"2");
      await button("Next match").click();
      await search.fill("");
      assert.equal(await keep(127).getAttribute("aria-pressed"),"true");
      await button("Show earlier").click();
      assert.equal(await keep(128).getAttribute("aria-pressed"),"true");
      await button("Show more").click();
      await keep(200).waitFor();
      await button("Use selection").click();
      await dlg.waitFor({state:"hidden"});
      await button("Copy for agent").click();
      assert.deepEqual((await copy()).selection.sentences,[127,128]);
    }
    assert.deepEqual(errors,[]);
    console.log("Speech selection, audition, manual adjustment, handoff and captioned export passed.",st.duration,st.cues.length);
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>app.stdin.end());
