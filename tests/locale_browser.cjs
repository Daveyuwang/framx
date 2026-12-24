// One preference across ports, while a different tab keeps its in-progress text.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile, json
from pathlib import Path
from framx import app, checks, edit_log, headless, lessons, local_cut, memory, render, runs, taste
from tests.helpers import make_music, make_video
# Every way a problem can be told, with the title it has in English.
PROBLEMS = [("clipped_sound", "Audio is distorted", {}), ("dead_air", "1.0 seconds of silence", {}),
    ("clipped_word", "Cut interrupts speech", {}), ("clipped_word", "Cut interrupts “世界”", dict(word="世界")),
    ("clipped_word", "Sound cut off while loud", dict(loud=True)), ("caption_unread", "Captions could not be read", {}),
    ("caption_unread", "Check this subtitle", dict(unread="line")), ("caption_unread", "Check the single words", dict(unread="words")),
    ("caption_words", "Correct the caption “世街”", dict(shown="世街", said="世界")), ("caption_words", "Caption “你好” is not what is said", dict(line="你好")),
    ("caption_listen", "Listen to “世街”", dict(shown="世街", said="世界")), ("caption_carryover", "Caption stays past the cut", {}),
    ("caption_timing", "Captions are 0.4 s behind the speech", dict(lag=.42)), ("caption_timing", "Captions are 0.4 s ahead of the speech", dict(lag=-.42)),
    ("caption_timing", "Check this subtitle start", dict(late=.8)), ("caption_timing", "Check this subtitle start", dict(late=-.8)),
    *[("subject_cut", "Subject is cut off " + at, dict(side=side, half=None)) for side, at in dict(left="on the left", right="on the right",
        top="at the top", bottom="at the bottom", edges="at multiple edges").items()],
    *[("subject_cut", f"Subject is cut off on the left of the {half} half", dict(side="left", half=half)) for half in ("top", "bottom", "left", "right")],
    ("still_picture", "Picture stands still", {}), ("frames_missing", "Frames missing", {}), ("transparency_lost", "Transparent region drawn opaque", {}),
    ("changed_after", "Changed after framx rendered it", {}), ("cue_lost", "Sound cue lost its moment", {}),
    ("flash", "A few frames of another shot flash by", {}), ("caption_under_buttons", "Captions sit under the app's buttons", {}),
    ("covers_captions", "Waveform covers the captions", dict(by="waveform")), ("covers_captions", "Text covers the captions", dict(by="text")),
    ("covers_captions", "Captions cover text in the picture", dict(by="picture")),
    ("face_shows", "A face may still show", {}),
    ("missing_subtitle", "French speech needs a subtitle", dict(language="fr")), ("music_off_bar", "Music starts between bars", dict(edge="start")),
    ("music_off_bar", "Music ends between bars", dict(edge="end")), ("music_mid_phrase", "Music cuts into a sung phrase", {}),
    ("shot_preview", "Preview shot frames in delivery", {}), ("shot_stale", "Shot frames changed after render", {}),
    ("shot_source_changed", "Shot project inputs changed", {}), ("shot_timing", "Shot timing changed", {})]
assert {kind for kind, _, _ in PROBLEMS} == set(checks.TIERS)
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    memory.remember("Light {0} Play · 暗场", "English", confirmed=True, origin="note")
    kept = dict(size="1080x1920", fit="pad", captions=True, loudness=-16, voice_clean=True, fade_in=0, fade_out=.75, caption_style=dict(size=1.3, highlight="#FFD60A", font="Inter"),
                title_style=dict(size=.12, color="#FFFFFF", bold=True), card=False, music=18, duck=True, music_fade=2,
                reframe="follow", snap="beats", length=27)
    assert set(kept) == set(taste.TYPED)
    memory.keep([dict(kind="defaults", field=k, value=v, purpose="LinkedIn reel") for k, v in kept.items()])
    for name in ("街头", "夜车"):
        movie = dict(output=f"{root}/{name}.mp4", source=f"{root}/{name}.mov", purpose="TikTok")
        edit_log.log({**movie, "before":dict(fit="crop", cuts=[[0,40]]), "seconds":dict(before=40, after=26), "cost":dict(total=1),
            "ops":[{"op":"set","field":"fit","from":"crop","to":"blur"}, {"op":"drop","s":0,"text":"欢迎"}]})
        edit_log.log_proposal_rejection(movie["output"], movie["source"], "TikTok", "", "")
    a, b = app.App(), app.App()
    print(json.dumps([a.url(), b.url("/settings")]))
    sys.stdin.readline()
    shot, logo = str(make_video(Path(root)/"镜头.mp4", duration=5)), str(local_cut.SAMPLE/"wordmark.png")
    movie = headless.edit_video(Path(root)/"成片.mp4", timeline=dict(size="640x360", fps=30, captions=False, purpose="产品介绍",
        video=[{"source":shot,"in":0,"out":2,"speed":1.25,"camera":{"from":[.4,.5,1.1],"to":[.6,.5,1.2]}}, {"source":shot,"at":3,"duration":1}, {"title":["谢谢"],"duration":1}],
        overlays=[dict(text="标题",start=.2,end=1.5), dict(image=logo,box=[.7,.05,.2,.1],start=0,end=2)],
        subtitles=[dict(start=.5,end=1.5,text="一行字幕")],
        audio=[dict(source=str(make_music(Path(root)/"歌曲.wav")),role="music",end=2.7,under=18)]), check="media")["output"]
    print(json.dumps(a.clip_url(movie)))
    sys.stdin.readline()
    found = [checks.finding(title, 'set "in" to 1.24 in /clips/a.mp4', .5, 1.5, kind=kind, track="video clip 1" if kind == "subject_cut" else None,
                            **facts) for kind, title, facts in PROBLEMS]
    movie, version = Path(movie).resolve(), str(Path(movie).stat().st_mtime_ns)
    checks.save(movie, render.record_path(movie), dict(version=version, findings=found, lessons={}, notice="No second listen", unheard=2,
                measurements=["cuts at 1.60"]))
    lessons.log(movie, found, "产品介绍")
    for issue in (found[3], next(x for x in found if x["kind"] == "still_picture")):
        checks.decide(movie, version, checks._key(issue), True, "purpose" if issue["kind"] == "still_picture" else "clip")
    print(json.dumps([title for _, title, _ in PROBLEMS]))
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
    const english=async (part,p=memory,where=".mem-content")=>(await p.locator(where).evaluate(root=>{
      root.querySelectorAll("[lang=en]").forEach(n=>{n.hidden=true;}); // the agent's text
      return [root.innerText,...[...root.querySelectorAll("[aria-label],[title]")].flatMap(n=>[n.ariaLabel,n.title])].join("\n");
    })).replace(part,"")
      .replace(/Light \{0\} Play|English|LinkedIn|TikTok|Reels|Shorts|Inter|framx|Final Cut Pro|Premiere Pro|\b(?:dB|dBFS|LUFS|BPM|MB|CC|ST|[LJ]-cut)\b|#\w{6}/g,"")
      .replace(/(?:Cmd|Ctrl|Shift|Alt|Enter|Esc)\b|\/\S+|\w+\.png|\.resolve\.fcpxml|\.fcpxml|\.otio|\.\w{3}\b/g,"").match(/[A-Za-z]{2,}/g);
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
    await editor.locator(".screen video").first().evaluate(n=>{n.currentTime=.8;});
    await editor.locator(".tl-scroll").press("s"); // the camera move goes on in the second part
    await editor.getByRole("button",{name:/^3 镜头/}).waitFor();
    await button(editor,"保存并渲染").click();
    await editor.getByText("下次也这样做？",{exact:true}).waitFor({timeout:40000});
    await editor.locator(".changes").getByText("音乐在小节中间结束").waitFor();
    assert.equal(await english("",editor,".changes"),null);
    const moved=(await editor.locator(".changes .edit-lines li").allInnerTexts()).filter(line=>line.includes("运镜"));
    assert.ok(moved.length&&moved.every(line=>/运镜 [从到]\s/.test(line)),moved.join("; ")); // nothing about the ease, which stays the same
    if (process.env.FRAMX_TEST_CAPTURE) await editor.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/editor-zh.png"});
    // What a check found, in Checks and in Memory.
    fixture.stdin.write("report\n");
    const problems=await reply(), checks=(await editor.evaluate(()=>location.href)).replace(/(#\/clip\/[^/]+).*/,"$1/checks");
    const listed=async ()=>{
      await editor.goto(checks);
      await editor.reload();
      await editor.locator(".checks .check-issue").first().waitFor();
      await editor.evaluate(()=>document.querySelectorAll(".checks details").forEach(n=>{n.open=true;}));
      return editor.locator(".check-issue summary").allInnerTexts();
    };
    assert.equal((await listed()).length,problems.length);
    if (process.env.FRAMX_TEST_CAPTURE) await editor.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/checks-zh.png"});
    assert.equal(await english("",editor,".checks"),null);
    await editor.getByRole("tab",{name:"检查器"}).click();
    await openAll();
    await editor.locator(".cam-warn").getByText("主体左侧被裁掉",{exact:true}).waitFor();
    assert.equal(await english("",editor,".cam-warns"),null);
    if (process.env.FRAMX_TEST_CAPTURE) await editor.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/framing-zh.png"});
    // The card that the library and the chat show.
    await editor.goto(checks.replace(/#\/clip\/([^/]+)\/checks/,"#/review/$1"));
    const card=editor.frameLocator(".review-frame");
    await card.getByRole("button",{name:"在编辑器中打开"}).waitFor();
    await card.getByText(/^\d+ 个问题待复核$/).waitFor();
    assert.equal(await english("",card,"body"),null);
    if (process.env.FRAMX_TEST_CAPTURE) await editor.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/card-zh.png"});
    await memory.goto(url+"#/remembers/activity");
    await memory.getByText("已接受的问题").first().waitFor();
    assert.equal(await english("",memory),null);
    await memory.goto(url+"#/remembers");
    await set("system","zh-Hans");
    await memory.reload();
    await lang(memory,"en");
    await memory.getByText("Light {0} Play · 暗场",{exact:true}).first().waitFor();
    assert.deepEqual((await listed()).sort(),problems.sort()); // the page and the agent's report name a problem alike
    if (process.env.FRAMX_TEST_CAPTURE) await editor.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/checks-en.png"});
    assert.deepEqual(errors,[]);
    assert.deepEqual(remote,[]);
    console.log("System, English and Chinese persist across ports. Draft and saved text unchanged. No English left in Chinese.");
    stopped.catch(() => {}); // it stops now because the test is over
  } finally { await browser.close(); }
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>fixture.stdin.end());
