// Real local lookups. Never launch an editor agent in a browser test.
const assert = require("node:assert/strict");
const {chromium} = require("playwright");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile
from framx import app, runs
with tempfile.TemporaryDirectory() as folder:
    os.environ.update(FRAMX_CACHE=folder+"/cache", FRAMX_DATA=folder+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses=lambda: [dict(id="codex", name="Codex", ready=True, detail="Available")]
    app.videos=lambda: [dict(id="abc",name="Demo.mp4",duration=30,size="960x540",indexed=True)]
    a=app.App()
    print(a.url("/new"))
    sys.stdin.read()
    a.server.shutdown()
`], {stdio: ["pipe", "pipe", "inherit"]});

(async () => {
  const [data] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => {throw Error("App stopped");})]);
  const url = data.toString().trim();
  const browser = await chromium.launch({channel:"chrome"});
  const errors = [];
  try {
    for (const width of [1440, 900, 390]) for (const colorScheme of ["light", "dark"]) {
      const touch = width === 390;
      const ctx = await browser.newContext({colorScheme, hasTouch:touch, reducedMotion:touch ? "reduce" : "no-preference",
        viewport:{width,height:touch ? 844 : 1040}});
      const p = await ctx.newPage();
      p.setDefaultTimeout(6000);
      p.on("pageerror", err => errors.push(err.message));
      let submitted, requests=0;
      await p.route("**/api/runs", async route => {
        submitted=route.request().postDataJSON();
        await route.fulfill({status:400, json:{error:"Stopped before agent start"}});
      });
      p.on("request", r => { if (r.url().endsWith("/api/video-prompts")) requests++; });
      await p.goto(url);
      const click = async l => touch ? l.tap() : l.click();
      const button = name => p.getByRole("button",{name, exact:true});
      const panel = p.locator(".video-prompts");
      await click(p.getByText("Start from a description", {exact:true}));
      const brief = p.getByLabel("Describe the clip", {exact:true});
      const input = "A cinematic Paris street folds like paper in the rain. No music.";
      await brief.fill(input);
      assert.equal(requests, 0);
      if (touch) await panel.locator("summary").tap();
      else {
        await panel.locator("summary").focus();
        await p.keyboard.press("Enter");
      }
      const title = "A fixed point in a shifting street";
      await button(title).waitFor();
      await p.locator(".prompt-sheet").getByText("No music.", {exact:true}).waitFor();
      const timing = panel.getByRole("checkbox", {name:"Include suggested timing"});
      assert.equal(await timing.isChecked(),false);
      assert.equal(await panel.locator(".prompt-sheet li:visible").count(), 0);
      assert.equal(await panel.locator(".prompt-summary").innerText(), "Original brief");
      assert.equal(await panel.locator("a").getAttribute("rel"),"noopener noreferrer");
      await click(button("Light travels across a city"));
      await click(button("Use this idea"));
      assert.equal(await panel.locator(".prompt-summary").innerText(), "Idea selected");
      await click(button(title));
      assert.equal(await panel.locator(".chosen").innerText(), "Light travels across a city");
      await click(timing);
      assert.equal(await panel.locator(".prompt-sheet li:visible").count(), 3);
      assert.equal(await panel.locator(".prompt-summary").innerText(), "Idea selected");
      await click(button("Use this idea instead"));
      assert.equal(await panel.locator(".prompt-summary").innerText(), "Idea with timing");
      assert.equal(await brief.inputValue(),input);
      await click(button("6 s"));
      await panel.locator(".num").filter({hasText:/–6 s$/}).waitFor();
      await click(button("9:16"));
      await panel.getByText(/narrow frame/).waitFor();
      assert.equal(await panel.locator("li").count(),3);
      await p.evaluate(() => document.fonts.ready);
      assert.ok(await p.evaluate(() => document.body.scrollWidth <= innerWidth));
      assert.ok(await panel.evaluate(el=>[el,...el.querySelectorAll("button, li, .prompt-sheet, summary")].every(e=>e.scrollWidth<=e.clientWidth+1)));
      assert.equal(await p.locator("html").getAttribute("data-theme"),colorScheme);
      if (touch) assert.equal(await panel.locator(".prompt-sheet").evaluate(el=>getComputedStyle(el).animationName),"none");
      if (process.env.FRAMX_TEST_CAPTURE) {
        await panel.evaluate(el=>el.getAnimations({subtree:true}).forEach(a=>a.finish()));
        await panel.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/panel-"+width+"-"+colorScheme+".png"});
        if(width===1440) await p.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/brief-"+colorScheme+".png",fullPage:true});
      }
      const compare = p.getByRole("checkbox", { name:/Keep clip A/ });
      assert.ok(await compare.isHidden());
      await click(button("2"));
      await click(compare);
      assert.equal(await compare.isChecked(), true);
      await click(button("Make 2 clips"));
      await p.getByText("Stopped before agent start",{exact:true}).waitFor();
      assert.equal(submitted.video_prompt,"paris");
      assert.equal(submitted.compare_prompt,true);
      assert.equal(submitted.prompt_timing,true);
      assert.equal(submitted.count,2);
      assert.equal(submitted.want,input);
      await click(button("Use original brief"));
      assert.ok(await compare.isHidden());
      await click(button("1"));
      const original = p.waitForResponse(/api\/runs/);
      await click(button("Make the clip"));
      await original;
      assert.equal(submitted.video_prompt,"off");
      assert.equal(submitted.compare_prompt,false);
      assert.equal(submitted.prompt_timing,false);
      if (touch) {
        const zh="没有配乐的雨后城市街景，天刚黑。";
        await brief.fill(zh);
        await button("跟着一道光穿过街景").waitFor();
        await panel.getByText(/不要配乐。/).waitFor();
        await panel.getByText(/倒影的角度/).waitFor();
        assert.equal(await panel.locator(".prompt-sheet").getAttribute("lang"),"zh");
        await p.evaluate(()=>Object.defineProperty(navigator, "clipboard", {value:undefined}));
        await click(button("Copy prompt"));
        const manual=panel.getByLabel("Brief and shot idea");
        assert.ok((await manual.inputValue()).startsWith(zh+"\n\n6 秒，9:16。"));
        assert.ok(!(await manual.inputValue()).includes("0–"));
        assert.equal(await manual.evaluate(e=>e.readOnly && e.selectionEnd===e.value.length),true);
        await click(timing);
        assert.equal(await manual.count(),0);
        await click(button("Copy prompt"));
        assert.ok((await manual.inputValue()).includes("0–"));
        await click(button("前景不动，街道翻转"));
        assert.equal(await timing.isChecked(),false);
        assert.equal(await manual.count(),0);
        assert.equal(await panel.locator(".prompt-summary").innerText(),"Original brief");
        assert.equal(await brief.inputValue(),zh);
        await brief.fill("街景，最后一秒定格。");
        await panel.getByText("沿用你指定的节奏。").waitFor();
        assert.equal(await timing.count(),0);
      }
      if (width===900 && colorScheme==="light") {
        // Only the latest brief can publish its response.
        let release;
        const wait = new Promise(r=>release=r);
        await p.route("**/api/video-prompts",async route=>{
          const rsp=await route.fetch();
          await wait;
          await route.fulfill({response:rsp});
        },{times:1});
        const slow=p.waitForRequest(/api\/video-prompts/);
        await brief.fill("a rainy candle scene");
        await slow;
        await brief.fill("a food commercial");
        await panel.getByText(/change of texture/i).first().waitFor();
        const late=p.waitForResponse(/api\/video-prompts/);
        release();
        await late;
        await p.waitForFunction(()=>!document.querySelector(".prompt-content[aria-busy]"));
        assert.doesNotMatch(await panel.innerText(),/candle/i);
        await click(button("Use this idea"));
        await p.route("**/api/video-prompts",r=>r.abort(),{times:1});
        await brief.fill("coffee");
        await click(button("Try again"));
        await button("Use this idea").waitFor();
        assert.equal(await panel.locator(".prompt-summary").innerText(),"Original brief");
        await click(button("Use this idea"));
        await brief.fill("correct a name in the captions");
        await panel.getByText(/requested edit/).waitFor();
        assert.equal(await panel.locator(".prompt-summary").innerText(),"Original brief");
        await p.getByText("Demo.mp4",{exact:true}).click();
        assert.ok(await panel.isHidden());
        await click(p.getByText("Start from a description", {exact:true}));
        assert.equal(await brief.inputValue(),"correct a name in the captions");
      }
      await ctx.close();
    }
    assert.deepEqual(errors, []);
    console.log("Video Prompts passed in both themes at 1440, 900 and 390 px.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>fixture.stdin.end());
