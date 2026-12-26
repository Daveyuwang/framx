// Real local movie, draft, preview, save and agent readback. No external agent runs.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const app = spawn("python", ["-u", "-c", `
import os, sys, json, tempfile
from pathlib import Path
from framx import app, runs, headless, local_cut, media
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
    around = lambda *frames: [media.output_frame(trip, n, 24, 640, 360, False)[150:210, 240:400].astype(int) for n in frames]
    first = around(124, 132, 164)  # where "The end" shows: just before it, with it and after it
    server = app.App()
    print(" ".join(server.url() + "#/clip/" + app.uid(str(movie)) for movie in (output, trip)))
    for line in sys.stdin:
        result = headless.prepare_edit(trip if line.strip() == "trip" else output)
        tl = result["timeline"]
        print(json.dumps([tl[k] for k in ("overlays", "subtitles", "audio")]
                         + [[float(abs(a - b).mean()) for a, b in zip(around(52, 60, 92), first)]] if line.strip() == "trip"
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

    // Titles, subtitles and effects go with their shots in the same step. Music stays.
    const atRest = ["T1 0:02.2 to 0:04.5", "T1 0:05.3 to 0:06.8", "ST 0:00.3 to 0:01.8", "ST 0:05.0 to 0:06.5", "A2 0:05.3 to 0:05.8", "M1 0:00.0 to 0:07.0"];
    const followed = ["T1 0:02.3 to 0:03.8", "ST 0:00.3 to 0:01.8", "ST 0:02.0 to 0:03.5", "A2 0:02.3 to 0:02.8", "M1 0:00.0 to 0:04.0"];
    for (const touch of [true, false]) {
      const cut = await pageFor(touch ? 390 : 1440, touch, trip);
      const named = name => cut.getByRole("button", {name, exact:true});
      const press = name => touch ? named(name).tap() : named(name).click();
      const items = () => cut.locator(".clip.t, .clip.subtitle, .clip[data-track-audio]").evaluateAll(rows => rows.map(r =>
        r.closest("[data-lane]").dataset.lane + " " + r.getAttribute("aria-label").match(/[\d:.]+ to [\d:.]+/)));
      const late = cut.locator(".late-items");
      const removed = cut.locator(".stage-note");
      const unchanged = async () => {
        assert.deepEqual(await items(), atRest);
        assert.ok(await removed.isHidden());
        assert.ok(await named("Save and render").isDisabled());
      };
      await unchanged();
      await press("Shots");
      await press("Remove shot 2");
      assert.equal(await removed.locator("span").innerText(), "“Second” was removed with its shot.");
      assert.ok(await named("Restore item").isVisible());
      await press("Timeline");
      assert.deepEqual(await items(), followed);
      assert.ok(await late.isHidden());
      await capture(cut, "followed-shots-" + (touch ? 390 : 1440));
      await press("Undo");
      await unchanged();
      assert.ok(await named("Undo").isDisabled());
      await press("Redo");
      assert.deepEqual(await items(), followed);
      await press("Restore item");
      assert.ok(await removed.isHidden());
      assert.deepEqual(await cut.locator(".clip.t").allTextContents(), ["Second", "The end"]);
      await press("Undo");
      assert.deepEqual(await items(), followed);
      await press("Restore");
      await unchanged();
      // A removed subtitle can be brought back on its own, including on touch screens.
      await press("Shots");
      await press("Remove shot 1");
      assert.equal(await removed.locator("span").innerText(), "“One.” was removed with its shot.");
      await press("Restore item");
      await press("Timeline");
      assert.ok(await removed.isHidden());
      assert.deepEqual(await cut.locator(".clip.subtitle").allTextContents(), ["One.", "Three."]);
      await press("Undo");
      await press("Undo");
      await unchanged();
      if (touch) { await cut.close(); continue; }

      // The draft reopens with its three removals visible, one Undo from the saved movie.
      const stored = cut.waitForResponse(r => r.url().endsWith("/draft") && r.request().postDataJSON()?.changes?.clips[2].set.removed);
      await cut.locator(".clip.v").last().press("Delete");
      assert.ok((await stored).ok());
      await cut.reload();
      await cut.getByText(/^Unsaved changes restored/).waitFor();
      assert.equal(await removed.locator("span").innerText(), "“The end” and 2 other items were removed with their shots.");
      await press("Undo");
      await unchanged();

      // While an edge is dragged only the shot changes. The rest follows on release.
      const second = (await cut.locator(".lane").first().boundingBox()).width / 7.14;
      const edge = await cut.locator('.clip.v').nth(1).locator('[data-edge="end"]').boundingBox();
      const places = () => cut.locator(".clip:not(.v)").evaluateAll(rows => rows.map(r => r.style.cssText));
      const still = await places();
      await press("Snap");
      await cut.mouse.move(edge.x + edge.width / 2, edge.y + edge.height / 2);
      await cut.mouse.down();
      await cut.mouse.move(edge.x + edge.width / 2 - second, edge.y + edge.height / 2, {steps:8});
      await cut.locator(".trim-tip").waitFor();
      assert.deepEqual(await places(), still);
      assert.ok(await late.isHidden());
      await cut.mouse.up();
      assert.deepEqual(await items(), ["T1 0:02.2 to 0:04.0", "T1 0:04.3 to 0:05.8", "ST 0:00.3 to 0:01.8", "ST 0:04.0 to 0:05.5", "A2 0:04.3 to 0:04.8", "M1 0:00.0 to 0:06.0"]);
      await press("Undo");
      await unchanged();

      // So it does while a time is typed, also in the settings below it.
      const start = cut.getByLabel("Start of text 2, seconds");
      await cut.locator('[data-sec="overlays"] > summary').click();
      await cut.locator(".clip.v").first().click();
      const out = cut.getByLabel(/^End of .* in its file, seconds$/);
      await out.fill("1");
      assert.ok(await start.isVisible(), "The section stays open");
      assert.equal(await start.inputValue(), "4.25");
      assert.ok(await out.evaluate(n => n === document.activeElement));
      await out.fill("1.5");
      assert.equal(await start.inputValue(), "4.75");
      await press("Undo");
      await unchanged();

      // What the user placed by hand stays. If the video ends before it starts, that is said and nothing saves.
      let saves = 0;
      cut.on("request", r => { if (r.url().endsWith("/save")) saves++; });
      await cut.locator(".clip.t").nth(1).click();
      await start.fill("5.5");
      await cut.locator(".clip.v").nth(1).press("Delete");
      assert.deepEqual(await items(), ["T1 0:05.5 to 0:06.8", ...followed.slice(1)]);
      assert.equal(await late.locator("p").textContent(), "“The end” starts after the video ends. Give it an earlier start or remove it.");
      assert.ok(await late.evaluate(n => n.getBoundingClientRect().top >= n.closest(".pane").getBoundingClientRect().top), "The notice comes into view");
      assert.match(await cut.locator('[data-overlay="0"]').innerText(), /^Second\s+Restore$/);
      await capture(cut, "late-item");
      await press("Save and render");
      await cut.locator(".toast.show").waitFor();
      assert.equal(saves, 0);
      await press("Show item");
      await start.fill("2.5");
      await late.waitFor({state:"hidden"});
      for (let k = 0; k < 3; k++) await press("Undo");
      await unchanged();

      // An item added in the draft follows the shot it was added on. The saved movie shows each title on its shot.
      const ruler = await cut.locator(".ruler").boundingBox();
      await cut.mouse.click(ruler.x + 5.5 * ruler.width / 7.14, ruler.y + ruler.height / 2);
      await press("Add text at the playhead");
      await cut.keyboard.type("New");
      await cut.locator(".clip.v").nth(1).press("Delete");
      assert.deepEqual(await items(), [followed[0], "T2 0:02.5 to 0:04.0", ...followed.slice(1)]);
      const done = cut.waitForResponse(r => r.url().endsWith("/save"), {timeout:30000});
      await press("Save and render");
      assert.ok((await done).ok());
      const back = once(app.stdout, "data");
      app.stdin.write("trip\n");
      const [overlays, subtitles, audio, apart] = JSON.parse((await back)[0].toString());
      assert.deepEqual(overlays.map(o => [o.text, o.start, o.end]), [["The end", 2.25, 3.75], ["New", 2.5, 4]]);
      assert.deepEqual(subtitles.map(x => [x.text, x.start, x.end]), [["One.", .25, 1.75], ["Three.", 2, 3.5]]);
      assert.deepEqual(audio.map(a => [a.role, a.start ?? 0, a.end ?? null]), [["music", 0, null], ["effect", 2.25, 2.75]]);
      assert.ok(apart.every(x => x < 5), "In the movie the title is on its shot: " + apart); // 11 without the title
    }
    assert.deepEqual(errors, []);
    console.log("Shots, reordering, undo, draft playback, scoped handoff, items moved with their shots and saved timeline readback passed.");
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>app.stdin.end());
