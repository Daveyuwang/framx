// One preference across ports, while a different tab keeps its in-progress text.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile, json
from pathlib import Path
from framx import app, runs, feedback, headless, local_cut
from tests.helpers import make_music, make_video
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    feedback.remember("Light {0} Play · 暗场", "English", confirmed=True, origin="note")
    kept = dict(size="1080x1920", fit="pad", captions=True, loudness=-16, voice_clean=True, fade_in=0, fade_out=.75, caption_style=dict(size=1.3, highlight="#FFD60A", font="Inter"),
                title_style=dict(size=.12, color="#FFFFFF", bold=True), card=False, music=18, duck=True, music_fade=2,
                reframe="follow", snap="beats", length=27)
    assert set(kept) == set(feedback.TYPED)
    feedback.keep([dict(kind="defaults", field=k, value=v, purpose="LinkedIn reel") for k, v in kept.items()])
    for name in ("街头", "夜车"):
        movie = dict(output=f"{root}/{name}.mp4", source=f"{root}/{name}.mov", purpose="TikTok")
        feedback.log({**movie, "before":dict(fit="crop", cuts=[[0,40]]), "seconds":dict(before=40, after=26), "cost":dict(total=1),
            "ops":[{"op":"set","field":"fit","from":"crop","to":"blur"}, {"op":"drop","s":0,"text":"欢迎"}]})
        feedback.log_proposal_rejection(movie["output"], movie["source"], "TikTok", "", "")
    a, b = app.App(), app.App()
    print(json.dumps([a.url(), b.url("/settings")]))
    sys.stdin.readline()
    shot, logo = str(make_video(Path(root)/"镜头.mp4", duration=5)), str(local_cut.SAMPLE/"wordmark.png")
    movie = headless.edit_video(Path(root)/"成片.mp4", timeline=dict(size="640x360", fps=30, captions=False, purpose="产品介绍",
        video=[{"source":shot,"in":0,"out":2,"speed":1.25}, {"source":shot,"at":3,"duration":1}, {"title":["谢谢"],"duration":1}],
        overlays=[dict(text="标题",start=.2,end=1.5), dict(image=logo,box=[.7,.05,.2,.1],start=0,end=2)],
        subtitles=[dict(start=.5,end=1.5,text="一行字幕")],
        audio=[dict(source=str(make_music(Path(root)/"歌曲.wav")),role="music",end=3,under=18,fade_out=.8)]), check="media")["output"]
    print(json.dumps(a.clip_url(movie)))
    sys.stdin.read()
    a.server.shutdown()
    b.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

const stopped = once(fixture, "exit").then(() => { throw Error("Locale fixture stopped early"); });
const reply = async () => JSON.parse((await Promise.race([once(fixture.stdout, "data"), stopped]))[0].toString());

(async () => {
  const [url, settings] = await reply();
  const browser = await chromium.launch({ channel:"chrome", args:["--disable-audio-output"] });
  const errors = [], remote = [];
  try {
    const context = await browser.newContext({locale:"zh-CN", colorScheme:"light", reducedMotion:"reduce"});
    context.setDefaultTimeout(8000);
    context.on("page", p => p.on("pageerror", e => errors.push(e.stack)));
    context.on("request", r => {
      if (/^https?:/.test(r.url()) && new URL(r.url()).hostname !== "127.0.0.1") remote.push(r.url());
    });
    const page = await context.newPage();
    const other = await context.newPage();
    const button=(p,name)=>p.getByRole("button",{name,exact:true});
    const lang=(p,code)=>p.locator("html[lang="+code+"] #view > *").first().waitFor();
    async function sizes(p, label) {
      for (const width of [1440,900,390,320]) for (const colorScheme of ["light","dark"]) {
        await p.setViewportSize({width,height:900});
        await p.emulateMedia({colorScheme});
        await p.evaluate(() => document.fonts.ready);
        assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),label+" "+width);
        if (process.env.FRAMX_TEST_CAPTURE) await p.screenshot({path:process.env.FRAMX_TEST_CAPTURE+
          "/"+label+"-"+width+"-"+colorScheme+".png"});
      }
    }
    await page.goto(url);
    const brief=page.getByLabel("视频需求");
    await button(page,"产品展示").press("Enter");
    assert.match(await brief.inputValue(),/便携音箱/);
    const copy="Light {0} Play · 保留 English，别改字幕";
    await brief.fill(copy);
    await sizes(page,"home");
    await other.goto(settings);
    await other.getByRole("heading",{name:"设置",exact:true}).waitFor();
    const select=other.getByLabel("语言",{exact:true});
    assert.equal(await select.inputValue(),"system");
    await sizes(other,"settings");
    const set=async (code,html) => {
      const loaded=other.waitForEvent("domcontentloaded");
      await other.locator("#setting-language").selectOption(code);
      await loaded;
      await lang(other,html);
      assert.equal(await other.locator("#setting-language").inputValue(),code);
      assert.equal(await brief.inputValue(),copy);
    };
    await set("en","en");
    assert.equal(await other.getByLabel("Language",{exact:true}).inputValue(),"en");
    const fresh=await browser.newPage({locale:"zh-CN"});
    await fresh.goto(url);
    await fresh.getByLabel("Video brief").waitFor();
    await set("zh","zh-Hans");
    const memory=await browser.newPage({locale:"en-US"});
    await memory.goto(url+"#/remembers");
    await lang(memory,"zh-Hans");
    await memory.getByText("Light {0} Play · 暗场",{exact:true}).first().waitFor();
    // What framx says is in the page's language. The user's words, names and the agent's rule stay as they are.
    const english=async (part,p=memory,where=".mem-content")=>(await p.locator(where).evaluate(root=>[root.innerText,
      ...[...root.querySelectorAll("[aria-label],[title]")].flatMap(n=>[n.ariaLabel,n.title])].join("\n"))).replace(part,"")
      .replace(/Light \{0\} Play|English|LinkedIn|TikTok|Reels|Shorts|Inter|framx|FCPXML|OpenTimelineIO|\b(?:dB|dBFS|LUFS|BPM|MB|CC|ST|[LJ]-cut)\b|#\w{6}/g,"")
      .replace(/(?:Cmd|Ctrl|Shift|Alt|Enter)\b|\/\S+|\w+\.png|\.\w{3}\b/g,"").match(/[A-Za-z]{2,}/g);
    assert.equal(await english(""),null);
    await sizes(memory,"memory");
    await memory.goto(url+"#/remembers/suggestions");
    await memory.getByText("你放弃了 2 个短片的改动方案",{exact:true}).waitFor();
    assert.equal(await memory.getByRole("article").count(),4);
    assert.equal(await english(/Cut opening setup.*/),null);
    await sizes(memory,"suggestions");
    // The same in the editor, from the names of the shots to what a save changed and what framx can keep from it.
    const editor=await browser.newPage({locale:"en-US",viewport:{width:1440,height:1000},reducedMotion:"reduce"});
    editor.setDefaultTimeout(8000);
    fixture.stdin.write("movie\n");
    await editor.goto(await reply());
    await lang(editor,"zh-Hans");
    assert.equal(await editor.evaluate(()=>getComputedStyle(document.body).fontFeatureSettings),"normal"); // “，” stays low
    await editor.getByRole("button",{name:"1 镜头.mp4, 原片 0:00.0 至 0:02.0, 1.25x",exact:true}).waitFor();
    await editor.getByRole("button",{name:"2 镜头.mp4, 定格于原片 0:03.0",exact:true}).waitFor();
    const openAll=()=>editor.evaluate(()=>document.querySelectorAll(".inspector details").forEach(n=>{n.open=true;}));
    await editor.getByRole("tab",{name:"检查器"}).click();
    await openAll();
    assert.equal(await english("",editor,"body"),null);
    await editor.getByLabel("画幅",{exact:true}).first().selectOption("1080x1920");
    await button(editor,"保存并渲染").click();
    await editor.getByText("下次也这样做？",{exact:true}).waitFor({timeout:40000});
    assert.equal(await english("",editor,".changes"),null);
    if (process.env.FRAMX_TEST_CAPTURE) await editor.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/editor-zh.png"});
    await memory.goto(url+"#/remembers");
    await set("system","zh-Hans");
    await memory.reload();
    await lang(memory,"en");
    await memory.getByText("Light {0} Play · 暗场",{exact:true}).first().waitFor();
    assert.deepEqual(errors,[]);
    assert.deepEqual(remote,[]);
    console.log("System, English and Chinese persist across ports. Draft and saved text unchanged. No English left in Chinese.");
    stopped.catch(() => {}); // it stops now because the test is over
  } finally { await browser.close(); }
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>fixture.stdin.end());
