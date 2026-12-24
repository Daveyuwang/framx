// Exercise the shipping UI and HTTP server with an isolated, disposable memory.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile
from framx import app, edit_log, memory, runs, storage
from tests.helpers import make_video
from pathlib import Path
from unittest.mock import patch
with tempfile.TemporaryDirectory() as folder, patch.object(runs, "statuses", return_value=[]):
    os.environ.update(FRAMX_CACHE=folder+"/cache", FRAMX_DATA=folder+"/data", FRAMX_NO_BROWSER="1")
    for i, name in enumerate(("Street scene", "Night train")):
        edit_log.log(dict(output=folder+"/"+name+".mp4", source=folder+"/"+name+".mov",
            purpose="LinkedIn launch", before={"fit":"crop","cuts":[[0,40]]},
            ops=[{"op":"set","field":"fit","from":"crop","to":"blur"},{"op":"drop","s":0,"text":"Welcome"}],
            seconds={"before":40,"after":26+2*i}, cost={"total":7+i,"words":6+i,"settings":1,"spellings":0}))
    memory.keep([dict(kind="examples", example_kind="cut", purpose="Travel reel", output=folder+"/Alps.mp4", source=folder+"/Alps.mp4", name="Alps.mp4",
        duration=34.1, size="1080x1920", imported=True, pinned=True, note="Slow start, fast end", digest=dict(mode="timeline", summary="9 clips (median 3.7 s)",
            rhythm=dict(tempo=112.5, bar=4, cuts=8, on_beat=8, on_bar=5, shot_beats=[4,8,6,8,8,6,8,8,8])))])
    # Keep both the 45 s default and the learned 27 s suggestion within the recording.
    src = make_video(Path(folder)/"test.mp4", duration=50, fps=8)
    storage.write_json(app.videos_path(), [{"path":str(src), "size":"640x360", "duration":50, "added":1}])
    a=app.App()
    print(a.url("/remembers"))
    from framx.learning import learn_rules
    for line in sys.stdin:
        if line.strip() == "learn":
            assert learn_rules("LinkedIn launch", save=True)["saved"]
            print("learned")
    a.server.shutdown()
`], {stdio: ["pipe", "pipe", "inherit"]});

(async () => {
  const [data] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => {
    throw Error("Memory fixture stopped early.");
  })]);
  const browser = await chromium.launch({channel: "chrome"});
  try {
    const context = await browser.newContext({reducedMotion: "reduce"});
    const p = await context.newPage();
    p.setDefaultTimeout(4500);
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    const btn = name => p.getByRole("button", {name, exact:true});
    const section = name => p.getByRole("navigation", {name:"Memory sections"}).getByRole("link", {name: new RegExp(name)});
    const sizes = async name => {
      for (const width of [1440, 900, 390, 320]) {
        await p.setViewportSize({width, height:890});
        await p.evaluate(() => document.fonts.ready);
        const overflows = await p.evaluate(() => [...document.querySelectorAll("html,.pref-layout,.mem-content,.mem-row,.mem-form,.mem-actions,.mem-filter,.pref-nav")]
          .filter(n => n.clientWidth && n.scrollWidth > n.clientWidth+1).map(n => n.className || "page"));
        assert.deepEqual(overflows, [], name + " " + width + "px");
        if (process.env.FRAMX_MEMORY_PROOF) await p.screenshot({path: process.env.FRAMX_MEMORY_PROOF + "/" + name + width + ".png", fullPage:true});
      }
    };
    await p.goto(data.toString().trim());
    await btn("Add rule").waitFor();
    await p.getByText("Your agent can learn as you edit").waitFor();
    assert.equal(await btn("Save rule").count(), 0);
    await sizes("empty");
    await p.getByRole("link", {name:"View 3 suggestions"}).click();
    await section("Saved").click();
    await btn("Add rule").press("Enter");
    await p.keyboard.press("Escape");
    assert.equal(await btn("Add rule").evaluate(b => document.activeElement === b), true);
    await btn("Add rule").press("Enter");
    await sizes("manual");
    await btn("Audio").press("Enter");
    const rule = p.getByRole("textbox", {name:"Rule", exact:true});
    assert.match(await rule.inputValue(), /music/);
    await p.getByLabel("Purpose (optional)").fill("YouTube");
    await rule.press("Control+Enter");
    await btn("Pause").waitFor();
    const stale = await p.context().newPage();
    await stale.goto(data.toString().trim());
    const oldPause = stale.getByRole("button", {name:"Pause"});
    await oldPause.waitFor();
    await p.emulateMedia({reducedMotion:"no-preference"});
    await btn("Pause").focus();
    const before = await p.evaluate(() => {
      window.refreshEffects = [];
      new MutationObserver(() => {
        if (document.querySelector("#view .skeleton,#view .panel-enter")) window.refreshEffects.push("replayed");
      }).observe(document.getElementById("view"), {childList:true, subtree:true});
      return scrollY;
    });
    await btn("Pause").press("Enter");
    await btn("Resume").waitFor();
    assert.deepEqual(await p.evaluate(() => window.refreshEffects), []);
    assert.equal(await p.evaluate(() => scrollY), before);
    await p.emulateMedia({reducedMotion:"reduce"});
    await oldPause.click();
    await stale.getByText(/This rule changed elsewhere/).waitFor();
    await stale.close();
    await btn("Edit").click();
    await rule.fill("Cut to the action before the music starts.");
    p.once("dialog", dialog => dialog.dismiss());
    await section("Activity").click();
    assert.match(await rule.inputValue(), /Cut to the action/);
    await btn("Save changes").click();
    await p.getByText("Cut to the action before the music starts.").waitFor();
    await btn("Resume").click();
    await btn("Pause").waitFor();
    await section("Suggestions").press("Enter");
    const duration = p.getByRole("article").filter({hasText:"27 s"});
    await duration.locator("summary").click();
    await duration.getByText("Night train.mp4").waitFor();
    await sizes("suggestions");
    await duration.getByRole("button",{name:"Dismiss"}).click();
    await p.getByText("Dismissed", {exact:false}).filter({visible:true}).first().waitFor();
    await p.locator(".mem-group > summary").click();
    await btn("Restore").click();
    await duration.getByRole("button",{name:"Keep"}).click();
    await duration.waitFor({state:"detached"});
    await section("Saved").click();
    await p.getByText("Length about 27 s").waitFor();
    await sizes("saved");
    const search = p.getByLabel("Search memory");
    await search.fill("nonexistent");
    await p.getByText("No matching items.").waitFor();
    await btn("Clear filters").press("Enter");
    assert.equal(await search.inputValue(), "");
    const scope = p.getByLabel("Filter by purpose");
    await scope.selectOption("LinkedIn clips");
    assert.equal(await btn("Pause").count(), 0);
    await scope.selectOption("");
    await btn("Forget").first().press("Enter");
    await p.keyboard.press("Escape");
    assert.equal(await btn("Forget now").count(), 0);
    assert.equal(await p.evaluate(() => document.activeElement.innerText), "Forget");
    await btn("Forget").first().click();
    await search.fill("nonexistent");
    await btn("Clear filters").click();
    assert.equal(await btn("Forget now").count(), 0);
    await btn("Forget").first().press("Enter");
    await btn("Cancel").press("Enter");
    await section("References").click();
    await p.getByRole("article").filter({hasText:"Alps.mp4"}).getByText("Cut to the beat at 112.5 BPM").waitFor();
    await sizes("references");
    await btn("Add reference clip…").click();
    await btn("Choose a video…").waitFor();
    await sizes("reference");
    await section("Activity").click();
    await p.getByRole("img", {name:/Edit cost/}).waitFor();
    await sizes("history");
    await section("Saved").click();
    await p.goto(data.toString().trim().split("#")[0] + "#/new");
    const purpose = p.getByPlaceholder("LinkedIn reel for managers");
    await p.locator(".brief-options > summary").click();
    const length = p.locator("#len");
    await purpose.fill("LinkedIn");
    await p.waitForFunction(() => document.getElementById("len")?.value === "27");
    await purpose.fill("YouTube");
    await p.getByText("1 saved rule in the agent brief").click();
    assert.equal(await length.inputValue(), "45");
    await p.getByText("Cut to the action before the music starts.").waitFor();
    await length.fill("33");
    await purpose.fill("LinkedIn");
    await p.getByText(/You usually keep about 27/).waitFor();
    assert.equal(await length.inputValue(), "33");
    assert.equal(await p.locator(".brief-memory:visible").count(), 0);
    await p.getByRole("link", {name:"framx home"}).click();
    await p.getByRole("link", {name:"Memory", exact:true}).click();
    await btn("Forget").first().click();
    await btn("Forget now").click();
    await btn("Pause").waitFor({state:"detached"});
    await p.reload();
    await p.getByText("Length about 27 s").waitFor();
    assert.equal(await btn("Pause").count(), 0);
    const learned = once(fixture.stdout, "data");
    fixture.stdin.write("learn\n");
    await learned;
    await p.reload();
    const inferred = p.getByRole("article").filter({hasText:"Learned by your agent"});
    await inferred.getByText(/Cut opening setup/).waitFor();
    await inferred.locator("summary").click();
    await inferred.getByText("Night train.mp4").waitFor();
    await sizes("learned");
    await inferred.getByRole("button", {name:"Pause"}).click();
    await btn("Resume").waitFor();
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(e => { console.error(e.stack); process.exitCode = 1; }).finally(() => fixture.stdin.end());
