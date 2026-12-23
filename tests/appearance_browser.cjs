// Exercise the local app with an isolated profile, including a second server on another port.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile, json
from framx import app, feedback as fb
with tempfile.TemporaryDirectory() as folder:
    os.environ.update(FRAMX_CACHE=folder+"/cache", FRAMX_DATA=folder+"/data", FRAMX_NO_BROWSER="1")
    for name in list(os.environ):
        if name.startswith(("FRAMX_GEN_", "FRAMX_CLOUD_", "FRAMX_VOICE_")):
            os.environ.pop(name)
    os.environ.update(FRAMX_GEN_PROVIDER="openai", FRAMX_GEN_API_KEY="label-secret", FRAMX_GEN_IMAGE_MODEL="test-image",
                      FRAMX_VOICE_PROVIDER="elevenlabs", FRAMX_VOICE_API_KEY="label-secret",
                      FRAMX_GEN_LIMIT="voice_chars=910,daily_voice_chars=2700")
    for text, purpose in [("Keep the speaker’s reaction after the punchline.", "YouTube"),
                          ("对话结束后，给人物的反应留一点时间。", "Short films")]:
        fb.remember(text, purpose, confirmed=True, origin="note")
    a, b = app.App(), app.App()
    a.use_model("claude-sonnet-5-5")
    print(json.dumps([a.url("/settings"), b.url("/remembers")]))
    sys.stdin.read()
    a.server.shutdown()
    b.server.shutdown()
`], {stdio:["pipe","pipe","inherit"]});

(async () => {
  const [data] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => {
    throw Error("Appearance fixture stopped early");
  })]);
  const [url, second] = JSON.parse(data.toString());
  const browser = await chromium.launch({ channel: "chrome" });
  const errors = [];
  try {
    const ctx = await browser.newContext({colorScheme:"light", reducedMotion:"reduce"});
    ctx.setDefaultTimeout(10000);
    ctx.on("page", p => p.on("pageerror", err => errors.push(err.message)));
    const page = await ctx.newPage();
    const theme = (p, value) => p.locator("html[data-theme=" + value + "]").waitFor();
    const mode = name => page.getByRole("radio", {name, exact:true});
    const stable = () => page.locator(".theme-options:not([aria-busy])").waitFor();
    async function sizes(p, name) {
      for (const width of [1440, 900, 690, 390, 320]) {
        await p.setViewportSize({ width, height: 890 });
        await p.evaluate(() => document.fonts.ready);
        const overflows = await p.evaluate(() => [...document.querySelectorAll("html,.pref-layout,.pref-nav,.pref-nav button,.setup-row,.setting-row,.theme-choice,.mem-row")]
          .filter(n => n.clientWidth && n.scrollWidth > n.clientWidth + 1).map(n => n.className || "page"));
        assert.deepEqual(overflows, [], name + " " + width + "px");
        if (process.env.FRAMX_MEMORY_PROOF) await p.screenshot({path:process.env.FRAMX_MEMORY_PROOF + "/" + name + width + ".png",fullPage:true});
      }
    }
    const contrast = p => p.evaluate(() => {
      const css = getComputedStyle(document.documentElement);
      function luminance(token) {
        const rgb = css.getPropertyValue("--" + token).trim().slice(1);
        const channels = (rgb.length === 3 ? rgb.replace(/./g,"$&$&") : rgb).match(/../g).map(channel => {
          const x = parseInt(channel,16) / 255;
          return x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4;
        });
        return channels[0] * .2126 + channels[1] * .7152 + channels[2] * .0722;
      }
      const issues = [];
      for (const [fg, bgs] of Object.entries({
        ink:["bg","panel","raised","hover","cc"], muted:["bg","panel","raised","hover"],
        faint:["bg","panel","raised"], "accent-text":["bg","panel","raised","hover","accent-soft"],
        amber:["bg","panel","amber-soft"], red:["bg","panel","red-soft"], "green-text":["panel","green-soft"],
        "on-accent":["accent","accent-hover"], "marker-text":["panel","bg","accent-soft"],
        "on-stage":["stage","video-track","video-selected","title-track"], "stage-muted":["stage"],
      })) for (const bg of bgs) {
        const [a,b] = [luminance(fg),luminance(bg)].sort((a,b) => a-b);
        if (!((b + .05)/(a + .05) >= 4.5)) issues.push([fg,bg,(b + .05)/(a + .05)]);
      }
      return issues;
    });
    await page.goto(url);
    await theme(page, "light");
    await page.getByRole("button", {name:"Check again"}).waitFor();
    assert.ok(await mode("System").isChecked());
    await sizes(page,"settingsLight");
    assert.deepEqual(await contrast(page), []);
    const claude = page.locator("#agent-claude");
    const header = claude.locator(":scope > summary");
    const model = claude.getByRole("combobox", {name:"Model",exact:true});
    const effort = claude.getByRole("combobox", {name:"Reasoning effort",exact:true});
    const saved = () => page.locator("#agent-claude:not([aria-busy])").waitFor();
    const custom = "claude-studio-preview-2077";
    const fieldId = claude.getByRole("textbox", {name:"Custom model ID"});
    await header.press("Enter");
    assert.deepEqual(await model.locator('optgroup[label=Presets] option').allTextContents(),
      ["Opus 5.5","Sonnet 5.5","Haiku 5.5"]);
    await model.selectOption("claude-opus-5-5");
    await saved();
    await effort.selectOption("high");
    await saved();
    assert.equal(await header.locator(".model-summary").isVisible(),false);
    const connection = claude.locator(".connection");
    assert.equal(await connection.locator("dl").isVisible(),false);
    await connection.locator("summary").press("Enter");
    assert.equal(await connection.getByText("claude-opus-5-5").isVisible(),true);
    await sizes(page,"connection");
    await connection.locator("summary").press("Space");
    await header.press("Enter");
    await header.locator(".effort").waitFor();
    assert.equal(await header.locator(".effort").innerText(),"high");
    await header.press("Space");
    await sizes(page,"modelsLight");
    await model.selectOption("+add");
    await fieldId.fill(custom);
    await effort.selectOption("medium");
    await saved();
    assert.equal(await fieldId.inputValue(),custom);
    await effort.selectOption("high");
    await saved();
    await model.selectOption("claude-sonnet-5-5");
    await saved();
    assert.equal(await fieldId.isVisible(), false);
    await model.selectOption("claude-opus-5-5");
    await saved();
    await model.selectOption("+add");
    assert.equal(await fieldId.inputValue(), custom);
    await fieldId.press("Escape");
    assert.equal(await model.inputValue(),"claude-opus-5-5");
    await model.selectOption("+add");
    await fieldId.fill("invalid --flag");
    await fieldId.press("Enter");
    await claude.getByRole("alert").filter({hasText:/without spaces or flags/}).waitFor();
    assert.equal(await model.inputValue(),"claude-opus-5-5");
    await fieldId.fill(custom);
    assert.equal(await claude.getByRole("alert").isVisible(), false);
    await fieldId.press("Enter");
    await saved();
    assert.equal(await model.inputValue(),custom);
    await model.selectOption("auto");
    await saved();
    await page.reload();
    await header.click();
    await model.selectOption(custom);
    await saved();
    assert.equal(await effort.inputValue(),"high");
    await claude.getByRole("button",{name:"Remove model"}).click();
    await saved();
    assert.equal(await model.inputValue(),"auto");
    assert.equal(await model.locator("option[value='"+custom+"']").count(),0);
    await page.goto(url.split("#")[0]+"#/settings/agents/codex");
    await page.locator("#agent-codex[open]").waitFor();
    const codex = page.locator("#model-codex");
    await codex.selectOption("+add");
    const unsaved = page.locator("#agent-codex input");
    await unsaved.fill("unsubmitted-model");
    // Another app process or an agent may write the profile while Settings stays open.
    await page.evaluate(async () => {
      const response = await fetch("/api/settings",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({agents:{claude:{model:"claude-opus-5-5",effort:"xhigh"}}})});
      if (!response.ok) throw Error("external patch failed");
    });
    await header.getByText("Opus 5.5").waitFor();
    assert.equal(await unsaved.inputValue(),"unsubmitted-model");
    await unsaved.press("Escape");
    await header.click();
    await ctx.setOffline(true);
    await effort.selectOption("low");
    await saved();
    assert.equal(await effort.inputValue(),"xhigh");
    await ctx.setOffline(false);
    assert.ok(!(await page.locator("body").innerText()).includes("\u00b7"));
    await page.emulateMedia({colorScheme:"dark"});
    await theme(page, "dark");
    assert.deepEqual(await contrast(page), []);
    await mode("System").press("ArrowRight");
    await stable();
    assert.ok(await mode("Light").isChecked());
    await theme(page, "light");
    const memory = await ctx.newPage();
    await memory.goto(url.split("#")[0]+"#/remembers");
    await theme(memory, "light");
    await memory.getByRole("button", {name:"Add rule"}).click();
    const field = memory.getByRole("textbox", {name:"Rule",exact:true});
    await field.fill("Unsaved editing rule");
    await mode("Dark").check();
    await stable();
    await theme(memory, "dark");
    assert.equal(await field.inputValue(), "Unsaved editing rule");
    await field.press("Escape");
    await sizes(memory, "rulesDark");
    await page.emulateMedia({colorScheme:"light"});
    await page.reload();
    await theme(page,"dark");
    await page.getByRole("button", {name:"Check again"}).waitFor();
    await sizes(page,"settingsDark");
    await header.click();
    await model.selectOption("+add");
    await sizes(page,"customDark");
    await fieldId.press("Escape");
    const other = await ctx.newPage();
    await other.goto(second);
    await theme(other,"dark");
    await page.setViewportSize({width:1440,height:890});
    const cloud = page.getByRole("button", {name:"Cloud services"});
    await cloud.click();
    await page.locator('.pref-nav button[aria-current=location]').filter({hasText:"Cloud services"}).waitFor();
    await page.getByText("Cloud listener",{exact:false}).first().click();
    await page.getByText(/FRAMX_CLOUD_BASE_URL/).waitFor();
    const imageModel = page.getByText(/test-image/);
    assert.ok(!(await imageModel.innerText()).includes("null"));
    await imageModel.click();
    await page.getByText(/8 images per folder/).waitFor();
    await page.locator(".setup-row summary").filter({hasText:"Cloud narration"}).click();
    await page.getByText(/910 characters/).waitFor();
    assert.ok(!(await page.content()).includes("label-secret"));
    await page.getByRole("button", {name:"Agents",exact:true}).click();
    const access = page.getByLabel("Tool access", {exact:true});
    await access.focus();
    await access.selectOption("own");
    await page.locator("#setting-access:enabled").waitFor(); // disabled until it is saved
    await page.getByText(/Actions that need approval are blocked/).waitFor();
    assert.ok(await access.evaluate(el => document.activeElement === el));
    const agent = page.getByLabel("Default agent", {exact:true});
    await agent.selectOption("codex");
    await page.getByText("Default agent saved.").waitFor();
    await page.getByRole("button", {name:"Check again"}).click();
    await page.getByText("Agent status updated.").waitFor();
    await page.reload();
    assert.equal(await access.inputValue(),"own");
    assert.equal(await agent.inputValue(),"codex");
    // Native radio activation in one task forces overlapping input before the first response.
    await page.locator(".theme-options").evaluate(form => {
      for (const value of ["light", "system", "dark", "light"]) form.querySelector("input[value="+value+"]").click();
    });
    await stable();
    await page.reload();
    await theme(page,"light");
    assert.ok(await mode("Light").isChecked());
    await mode("System").check();
    await stable();
    await theme(page,"light");
    await theme(memory,"light");
    await ctx.setOffline(true);
    await mode("Dark").click();
    await page.getByText(/Could not save the appearance/).waitFor();
    assert.ok(await mode("System").isChecked());
    await theme(page,"light");
    await ctx.setOffline(false);
    // The disclosure animates on a native pseudo-element. Observe actual layout in both directions.
    const motion = await ctx.newPage();
    await motion.goto(url);
    const moving = motion.locator("#agent-claude");
    await moving.waitFor();
    const heights = async row => {
      const height = () => row.getBoundingClientRect().height;
      const samples = [height()];
      const start = performance.now();
      row.querySelector("summary").click();
      samples.push(height());
      while (performance.now() - start < 260) {
        await new Promise(requestAnimationFrame);
        samples.push(height());
      }
      return samples;
    };
    const instant = await moving.evaluate(heights);
    assert.ok(instant[1] > instant[0] && instant[1] === instant.at(-1));
    await motion.emulateMedia({reducedMotion:"no-preference"});
    await moving.locator(".state-tag").filter({hasNotText:"Checking"}).waitFor();
    for (const [row, direction] of [[moving,-1],[moving,1],[moving.locator(".connection"),1],
                                    [moving.locator(".connection"),-1],[moving,-1],[moving,1]]) {
      const samples = await row.evaluate(heights);
      const start = samples[0], end = samples.at(-1);
      assert.ok(samples.some(mid => (mid - start)*direction > 0 && (end - mid)*direction > 0),
        "Disclosure heights: " + samples);
    }
    await moving.evaluate(async row => {
      const button = row.querySelector("summary");
      for (let i=0; i<4; i++) {
        button.click();
        await new Promise(requestAnimationFrame);
      }
      await Promise.allSettled(row.getAnimations({subtree:true}).map(a => a.finished));
    });
    assert.ok(await motion.locator("#model-claude").isVisible());
    await motion.close();
    const touch = await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true,colorScheme:"dark"});
    const phone = await touch.newPage();
    await phone.goto(url);
    await phone.getByRole("radio", {name:"Light",exact:true}).tap();
    await phone.locator(".theme-options:not([aria-busy])").waitFor();
    await theme(phone, "light");
    await phone.locator("#agent-claude > summary").tap();
    await phone.locator("#model-claude").waitFor();
    await phone.getByRole("button", {name:"Storage",exact:true}).tap();
    await phone.getByRole("heading", {name:"Storage",exact:true}).waitFor();
    assert.ok(await phone.evaluate(() => scrollY > 0));
    await touch.close();
    assert.deepEqual(errors, []);
    console.log("Appearance, contrast, storage, live updates, agent settings and offline rollback passed.");
  } finally { await browser.close(); }
})().catch(err => { console.error(err.stack); process.exitCode = 1; }).finally(() => fixture.stdin.end());
