// One preference across ports, while a different tab keeps its in-progress text.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile, json
from framx import app, runs, feedback
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: []
    feedback.remember("Light {0} Play · 暗场", "English", confirmed=True, origin="note")
    a, b = app.App(), app.App()
    print(json.dumps([a.url(), b.url("/settings")]))
    sys.stdin.read()
    a.server.shutdown()
    b.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async () => {
  const [data] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => {
    throw Error("Locale fixture stopped early");
  })]);
  const [url, settings] = JSON.parse(data.toString());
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
    await sizes(memory,"memory");
    await set("system","zh-Hans");
    await memory.reload();
    await lang(memory,"en");
    await memory.getByText("Light {0} Play · 暗场",{exact:true}).first().waitFor();
    assert.deepEqual(errors,[]);
    assert.deepEqual(remote,[]);
    console.log("System, English and Chinese persist across ports. Draft and saved text unchanged.");
  } finally { await browser.close(); }
})().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>fixture.stdin.end());
