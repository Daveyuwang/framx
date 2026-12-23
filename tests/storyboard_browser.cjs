// Real local movie, draft, preview, save and agent readback. No external agent runs.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile
from pathlib import Path
from framx import app, runs, headless, local_cut
with tempfile.TemporaryDirectory() as root:
    os.environ.update(FRAMX_CACHE=root+"/cache", FRAMX_DATA=root+"/data", FRAMX_NO_BROWSER="1")
    runs.statuses = lambda: [dict(id="codex", name="Codex", ready=True)]
    output = local_cut.sample(Path(root) / "edits")
    trip, src = Path(root) / "Trip.mp4", str(local_cut.MOVIE.resolve())
    headless.edit_video(trip, timeline={"size":"640x360", "fps":24, "captions":False, "loudness":False,
        "video":[{"source":src, "in":a, "out":b, "mute":True} for a, b in ((0,2), (3,6), (7,9))],
        "overlays":[{"text":"Second", "start":2.2, "end":4.5}, {"text":"The end", "start":5.25, "end":6.75}],
        "subtitles":[{"start":.25, "end":1.75, "text":"One."}, {"start":5, "end":6.5, "text":"Three."}],
        "audio":[{"source":src, "role":"music"}, {"source":src, "role":"effect", "start":5.25, "end":5.75, "in":1}]})
    server = app.App()
    print(" ".join(server.url() + "#/clip/" + app.uid(str(movie)) for movie in (output, trip)))
    for line in sys.stdin:
        result = headless.prepare_edit(trip if line.strip() == "trip" else output)
        tl = result["timeline"]
        print(json.dumps([tl.get(k) for k in ("overlays", "subtitles", "audio")] if line.strip() == "trip"
                         else [result["version"], [v["story"] for v in tl["video"]]]))
    server.server.shutdown()
`], {stdio:["pipe", "pipe", "inherit"]});

(async () => {
  const [raw] = await Promise.race([once(app.stdout, "data"), once(app, "exit").then(() => {throw Error("App exited");})]);
  const [url, trip] = raw.toString().trim().split(" ");
  const browser = await chromium.launch({channel:"chrome"});
  const errors = [];
  const pageFor = async (width, hasTouch = false, address = url) => {
    const page = await browser.newPage({viewport:{width,height:900}, reducedMotion:"reduce", hasTouch, colorScheme: hasTouch ? "light" : "dark"});
    page.setDefaultTimeout(9000);
    page.on("pageerror", e => errors.push(e.message));
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {value:{writeText: async value => {window.copied = value;}}});
    });
    await page.goto(address);
    await page.locator(".clip.v").first().waitFor();
    return page;
  };
  const capture = async (page, name) => {
    await page.evaluate(()=>document.fonts.ready);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name);
    if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE + "/" + name + ".png", fullPage:true});
  };
  const labels = async p => p.locator(".shot-caption span:first-child").allTextContents();
  try {
    const original = ["Turn the dial", "Show the grille", "Reveal the speaker", "Name the product"];
    const moved = [original[1], original[2], original[0], original[3]];
    const page = await pageFor(1440);
    const button = name => page.getByRole("button", {name, exact:true});
    const shot = i => page.locator(".shot-select").nth(i - 1);
    const tab = name => page.getByRole("tab", {name, exact:true});
    await button("Shots").press("Enter");
    await page.waitForFunction(() => {
      const imgs = Array.from(document.querySelectorAll(".shot-frame img"));
      return imgs.length === 4 && imgs.every(i => i.naturalWidth > 0);
    });
    assert.deepEqual(await labels(page),original);
    await capture(page,"shots");
    await shot(1).press("ArrowRight");
    await page.waitForFunction(() => Math.abs(document.querySelector(".stage video").currentTime - 2.5) < .01);
    assert.equal(await shot(2).getAttribute("aria-pressed"),"true");
    assert.equal(await page.locator(".clip-name h2").textContent(),"Clip 2");
    await shot(2).press("Alt+ArrowLeft");
    assert.equal((await labels(page))[0],original[1]);
    assert.ok(await shot(1).evaluate(e => document.activeElement === e));
    await button("Undo").click();
    await shot(1).dragTo(shot(3));
    assert.deepEqual(await labels(page),moved);
    await button("Timeline").click();
    assert.match(await page.locator(".clip.v").first().getAttribute("aria-label"), /Show the grille/);
    await button("Undo").click();
    await button("Shots").click();
    assert.deepEqual(await labels(page),original);
    await button("Redo").click();
    assert.deepEqual(await labels(page),moved);
    await button("Remove shot 3").click();
    await button("Restore shot 3").click();
    await page.keyboard.press("Delete");
    await button("Restore shot 3").waitFor();
    await button("Undo").click();
    assert.deepEqual(await labels(page),moved);
    await button("Play from shot 3").click();
    await page.waitForFunction(() => {
      const v = document.querySelector(".screen.live .draft-shot:not([hidden]) .draft-source");
      return v && !v.paused && v.currentTime > .01 && v.currentTime < 2.5
        && document.querySelector("#now").textContent.startsWith("0:05");
    });
    await button("Pause").click();
    await button("Preview changes").click();
    await page.locator(".draft-preview[open] video").first().waitFor({timeout:30000});
    await page.keyboard.press("Escape");
    await button("Undo").click();
    await button("Undo").click();
    await button("Undo").click();
    assert.deepEqual(await labels(page),original);
    await button("Ask about shot 1").click();
    const field = page.getByLabel("Ask the assistant");
    await page.waitForFunction(() => document.querySelector(".stage video").currentTime === 0);
    await page.locator(".composer-agent:enabled").waitFor();
    assert.equal(await page.getByRole("combobox", { name: "Agent", exact: true }).inputValue(), "codex");
    assert.ok(await field.evaluate(e=>e===document.activeElement));
    const req = "Push in gently on the dial.";
    await field.fill(req);
    await button("Protect parts of the edit").click();
    await page.getByLabel("Keep the audio mix").check();
    await page.keyboard.press("Escape");
    const copy = button("Copy for agent");
    await copy.click();
    const prompt = await page.evaluate(()=>window.copied);
    assert.ok(prompt.startsWith("$framx"));
    assert.match(prompt,/Focus on video\[0\]/);
    assert.ok(prompt.includes(req) && prompt.includes('"track":"mix"'));
    assert.ok(prompt.includes("Mono M01.mp4") && !prompt.includes(new URL(url).searchParams.get("k")));
    assert.match(prompt,/Version \d{16,}/);
    await capture(page,"ask-shot");
    await shot(1).dragTo(shot(3));
    assert.match(await button("Remove shot context").textContent(),/Shot 3/);
    assert.ok(await copy.isDisabled());
    let draft;
    await page.route("**/api/clips/*/ask", async r => {
      draft = r.request().postDataJSON();
      await r.fulfill({status:400, json:{error:"Stopped in test before calling the agent."}});
    });
    await button("Send").click();
    await page.getByText("Stopped in test before calling the agent.", {exact:false}).waitFor();
    assert.ok(draft.draft.version && !draft.saved_version);
    assert.match(draft.text,/Focus on video\[2\]/);
    assert.deepEqual(draft.rules.preserve,[{track:"mix",scope:"absolute"}]);
    await page.keyboard.press("Escape");
    await button("Remove shot 3").click();
    assert.ok(await button("Send").isDisabled());
    await button("Restore shot 3").click();
    assert.ok(await button("Send").isEnabled());
    const save = page.waitForResponse(r=>r.url().endsWith("/save"), {timeout:30000});
    await button("Save and render").click();
    const saved = await (await save).json();
    assert.ok(saved.state);
    assert.deepEqual(saved.state.clips.map(c=>c.story),moved);
    const read = once(app.stdout,"data");
    app.stdin.write("read\n");
    assert.deepEqual(JSON.parse((await read)[0].toString()),[saved.state.version,moved]);
    await tab("Assistant").click();
    assert.ok(await button("Send").isDisabled());
    await button("Remove shot context").click();
    assert.equal(await field.inputValue(),req);
    assert.ok(await copy.isEnabled());
    await copy.click();
    assert.ok((await page.evaluate(()=>window.copied)).includes(saved.state.version));
    await page.keyboard.press("f");
    await page.locator(".focus-view .tl-scroll").waitFor();
    await page.keyboard.press("Escape");
    await shot(1).waitFor();
    const phone = await pageFor(390,true);
    const tap = name => phone.getByRole("button", {name, exact:true}).tap();
    await tap("Shots");
    await phone.waitForLoadState("networkidle");
    await capture(phone, "shots-mobile");
    await tap("Move shot 1 later");
    assert.deepEqual(await labels(phone),[moved[1], moved[0], moved[2], moved[3]]);
    await tap("Ask about shot 2");
    await phone.setViewportSize({width:320,height:720});
    await capture(phone,"ask-shot-small");
    await tap("Undo");
    await tap("Timeline");

    // Removing a shot leaves titles, subtitles and effects behind. One step takes them along, and nothing saves past the end.
    for (const touch of [true, false]) {
      const cut = await pageFor(touch ? 390 : 1440, touch, trip);
      const press = name => touch ? cut.getByRole("button", {name, exact:true}).tap() : cut.getByRole("button", {name, exact:true}).click();
      const move = cut.getByRole("button", {name:"Move with the shots", exact:true});
      const track = selector => cut.locator(selector).evaluateAll(rows => rows.map(r => r.textContent.trim()));
      let saves = 0;
      cut.on("request", r => { if (r.url().endsWith("/save")) saves++; });
      assert.ok(!await move.isVisible());
      await press("Shots");
      await press("Remove shot 2");
      await press("Save and render");
      await move.waitFor();
      assert.ok(await move.evaluate(n => n === document.activeElement));
      assert.ok(await cut.locator(".strays p").evaluate(n => {
        const b = n.getBoundingClientRect();
        return [b.top + 3, b.bottom - 3].every(y => document.elementFromPoint(b.left + 20, y) === n);
      }), "the reason is in view beside its button");
      assert.match(await cut.locator(".strays").innerText(), /3 items on other tracks would start after it ends\. Anything on a removed shot/);
      await capture(cut, "moved-shots-" + (touch ? 390 : 1440));
      if (touch) await move.tap(); else await cut.keyboard.press("Enter");
      await move.waitFor({state:"hidden"});
      assert.equal(saves, 0);
      await press("Timeline");
      assert.deepEqual(await track(".clip.t"), ["The end"]);
      assert.deepEqual(await track(".clip.subtitle"), ["One.", "Three."]);
      if (touch) { await press("Discard"); await cut.close(); continue; }
      await press("Undo");
      await move.waitFor();
      await press("Redo");
      // The shot returns with what was on it, and the draft is the saved cut again.
      await press("Restore");
      await move.click();
      assert.deepEqual(await track(".clip.t"), ["Second", "The end"]);
      assert.ok(await cut.getByRole("button", {name:"Save and render", exact:true}).isDisabled());
      await press("Undo");
      await press("Undo");
      const done = cut.waitForResponse(r => r.url().endsWith("/save"), {timeout:30000});
      await press("Save and render");
      assert.ok((await done).ok());
      const back = once(app.stdout, "data");
      app.stdin.write("trip\n");
      const [overlays, subtitles, audio] = JSON.parse((await back)[0].toString());
      assert.deepEqual(overlays.map(o => [o.text, o.start, o.end]), [["The end", 2.25, 3.75]]);
      assert.deepEqual(subtitles.map(x => [x.text, x.start, x.end]), [["One.", .25, 1.75], ["Three.", 2, 3.5]]);
      assert.deepEqual(audio.map(a => [a.role, a.start ?? 0, a.end ?? null]), [["music", 0, null], ["effect", 2.25, 2.75]]);
    }
    assert.deepEqual(errors, []);
    console.log("Shots, reordering, undo, draft playback, scoped handoff, items moved with their shots and saved timeline readback passed.");
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>app.stdin.end());
