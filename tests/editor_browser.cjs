// Run from the repo root with Chrome, Playwright and the framx Python environment on PATH.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const fixture = spawn("python", ["-u", "-c", `
import json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from framx import app, headless, render, review, runs
from tests.helpers import make_video
with tempfile.TemporaryDirectory() as folder, patch.object(runs, "statuses", return_value=[]):
    os.environ.update(FRAMX_CACHE=folder+"/cache", FRAMX_DATA=folder+"/data", FRAMX_NO_BROWSER="1")
    src = make_video(Path(folder)/"source.mp4", duration=6, fps=24)
    out = Path(folder)/"cut.mp4"
    render.render_timeline(dict(size="640x360", fps=24, captions=False,
        video=[{"source":str(src), "in":t, "out":t+2} for t in (0,2,4)]), out)
    a = app.App()
    alias = Path(folder)/"exports"
    alias.symlink_to(Path(folder), target_is_directory=True)
    with patch.object(app, "settings", return_value={"clips":str(alias)}):
        paths = app.output_for(None, None, 2)
    pair = runs.new_run("codex", None, "A product commercial", None, 6, "1920x1080", paths)
    # A pair saved by the earlier preview still opens. It cannot start another joint generation.
    pair.set(video_prompt="mono", compare_prompt=True)
    for target in reversed(paths):
        render.render_timeline(dict(size="640x360", fps=24, captions=False,
            video=[{"source":str(src), "in":t, "out":t+3} for t in (0,3)]), Path(target))
        a.clip_url(target)
        pair.emit("clip", id=runs.uid(target), output=target)
    pair.set(status="working")
    print(json.dumps([a.clip_url(out), a.url("/run/"+pair.id), a.clip_url(paths[0])]))
    sys.stdin.readline()
    pair.finish_turn("done", True, "Ready")
    sys.stdin.readline()
    told = headless.prepare_edit(out)["unsaved"]
    headless.edit_video(Path(folder)/"next.mp4", video=out, unsaved=True, add_text={"text":"Next", "end":1}, check="media")
    made = review.record(Path(folder)/"next.mp4")["timeline"]
    print(json.dumps([told["total_edits"], [c["in"] for c in made["video"]], [o["text"] for o in made["overlays"]]]))
    for text in ("Ready", "Set", "Go", "Done", "Both"):
        sys.stdin.readline()
        render.render_timeline(dict(size="640x360", fps=24, captions=False,
            video=[{"source":str(src), "in":t, "out":t+2} for t in (0,2,4)], overlays=[{"text":text, "end":2}]), out)
        print("rendered")
    sys.stdin.read()
    a.server.shutdown()
`], { stdio: ["pipe", "pipe", "inherit"] });

(async () => {
  const [data] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => {
    throw Error("The editor fixture exited early.");
  })]);
  const [url, pairUrl, originalUrl] = JSON.parse(data.toString());
  const [root, clip] = url.split("#");
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const ctx = await browser.newContext({ reducedMotion: "reduce", colorScheme: "dark" });
    ctx.setDefaultTimeout(6000);
    const errors = [];
    ctx.on("page", page => page.on("pageerror", e => errors.push(e.message)));
    const page = await ctx.newPage();
    const button = name => page.getByRole("button", { name, exact: true });
    async function sizes() {
      for (const width of [1440, 900, 390]) {
        await page.setViewportSize({ width, height: 850 });
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      }
    }
    // B was delivered first. Preserve the file-to-label mapping even after a reload.
    await page.goto(pairUrl);
    const candidates = page.getByRole("group", {name:"Candidate clips"});
    const selected = async name => candidates.getByRole("button",{name,exact:true,pressed:true}).waitFor();
    await candidates.waitFor();
    assert.equal(await button("B Idea").getAttribute("title"), "scene-b.mp4");
    assert.equal(await button("B Idea").getAttribute("aria-pressed"), "true");
    await sizes();
    const ab = await candidates.locator("button").evaluateAll(buttons => buttons.map(el => el.getBoundingClientRect()));
    assert.equal(ab[0].top, ab[1].top);
    assert.ok(ab[0].height >= 44 && ab[0].left >= 0 && ab[1].right <= 390);
    await button("A Brief").click();
    await selected("A Brief");
    assert.equal(await button("A Brief").getAttribute("title"), "scene-a.mp4");
    assert.equal(new URL(page.url()).hash, new URL(originalUrl).hash);
    await page.reload();
    await selected("A Brief");
    await page.setViewportSize({width:1440, height:850});
    await page.locator("button.clip.v").first().click();
    await button("Clip actions").click();
    await button("Remove clip").click();
    fixture.stdin.write("finish\n");
    await page.getByText("2 clips are ready for review.").waitFor();
    // Unsaved changes wait with their clip. Nothing asks before the user looks at the other one.
    const asked = [];
    page.on("dialog", dialog => { asked.push(dialog.message()); dialog.dismiss(); });
    await button("B Idea").click();
    await selected("B Idea");
    assert.ok(await button("Save and render").isDisabled());
    await button("A Brief").click();
    await page.getByText(/^Unsaved changes restored. Last edited: Today \d/).waitFor();
    assert.equal(await page.locator("button.clip.v").count(), 1);
    await button("Undo").click();
    assert.equal(await page.locator("button.clip.v").count(), 2);
    assert.ok(await button("Save and render").isDisabled());
    await button("B Idea").click();
    await selected("B Idea");
    await page.reload();
    await selected("B Idea");
    await page.goBack();
    await selected("A Brief");
    const retry = await ctx.newPage();
    await retry.route("**/api/runs/failed-pair", r => r.fulfill({json:{
      id:"failed-pair", agent:"codex", status:"failed", events:[], outputs:["A","B"],
      want:"A product commercial", video_prompt:"mono", compare_prompt:true, prompt_timing:true
    }}));
    let request;
    await retry.route("**/api/runs", r => {
      request = r.request().postDataJSON();
      return r.fulfill({json:{id:new URL(pairUrl).hash.split("/").at(-1)}});
    });
    await retry.goto(root + "#/run/failed-pair");
    await retry.getByRole("button", {name:"Retry original only"}).click();
    await retry.getByRole("group", {name:"Candidate clips"}).waitFor();
    assert.equal(request.video_prompt, undefined);
    assert.equal(request.compare_prompt, undefined);
    assert.equal(request.prompt_timing, undefined);
    assert.equal(request.want,"A product commercial");
    assert.equal(request.count, 1);
    await retry.close();
    for (const [target, tab] of [["settings","clip"],["assistant","assistant"],["checks","checks"]]) {
      await page.goto(root + "#" + clip + "/" + target);
      const attr = tab === "checks" ? '[aria-pressed=true]' : '[aria-selected=true]';
      await page.locator('.side-head [data-tab="' + tab + '"]' + attr + ':visible').first().waitFor();
    }
    await page.goto(root);
    const indexing = await ctx.newPage();
    await indexing.emulateMedia({colorScheme:"light"});
    await indexing.route("**/api/runs/index-test", r => r.fulfill({json:{
      id:"index-test", status:"indexing", agent:"codex", events:[{kind:"progress",frac:.5,msg:"Analysing"}]
    }}));
    await indexing.route("**/api/runs/index-test/events?*", r => r.fulfill({status:204}));
    await indexing.goto(root+"#/run/index-test");
    const progress = indexing.getByRole("progressbar");
    await progress.waitFor();
    assert.equal(await progress.getAttribute("aria-valuenow"), "50");
    assert.ok(await progress.evaluate(bar => {
      const brightness = el => Number(getComputedStyle(el).backgroundColor.match(/\d+/)[0]);
      return brightness(bar.firstElementChild) > 200 && brightness(bar) < 100 &&
        bar.firstElementChild.offsetWidth >= 100;
    }));
    await indexing.close();
    assert.equal(await page.locator(".notice a").evaluate(a => getComputedStyle(a).textDecorationLine), "underline");
    await page.getByLabel("Search clips").fill("missing");
    await page.getByText("No clips match your search.").waitFor();
    await page.getByLabel("Search clips").fill("cut");
    await sizes();
    const card = page.frameLocator(".review-frame");
    await page.getByRole("link", { name: "Review card for cut.mp4" }).press("Enter");
    await card.locator(".samples img").first().waitFor();
    assert.equal(await page.getByRole("group", { name: "Card theme" }).count(), 0);
    await card.locator("html[data-theme=dark]").waitFor();
    await page.emulateMedia({colorScheme:"light"});
    await card.locator("html[data-theme=light]").waitFor();
    const picture = card.locator(".frame video");
    await picture.waitFor();
    assert.equal(await picture.evaluate(v => v.videoWidth), 640);
    const seek = t => picture.evaluate((v, t) => new Promise(resolve => {
      const check = () => {
        if (!v.seeking && Math.abs(v.currentTime - t) < .005) resolve(v.paused && v.muted);
        else v.addEventListener("seeked", check, { once: true });
      };
      check();
      setTimeout(() => resolve(false), 3000);
    }), t);
    assert.ok(await seek(1.5));
    const strip = card.getByRole("slider");
    const bounds = await strip.boundingBox();
    await strip.click({ position: { x: bounds.width * 0.6, y: 4 } });
    assert.ok(await seek(6 * Math.floor(bounds.width * 0.6) / bounds.width));
    await strip.press("Escape");
    assert.ok(await seek(1.5));
    await sizes();
    await card.getByRole("slider").press("End");
    await card.getByRole("button", { name: "Open in editor" }).press("Enter");
    const time = () => +document.querySelector(".screen video")?.currentTime.toFixed(3);
    await page.waitForFunction(() => document.querySelector(".screen video")?.currentTime > 5);
    await sizes();
    await page.setViewportSize({ width: 1440, height: 850 });
    await button("Previous cut").click();
    assert.equal(await page.evaluate(time), 4);
    await page.emulateMedia({colorScheme:"dark"});
    await page.locator("html[data-theme=dark]").waitFor();
    assert.equal(await page.evaluate(time), 4);
    await page.keyboard.press("f");
    await page.locator(".focus-view").waitFor();
    await page.keyboard.press("Escape");
    const tab = name => page.getByRole("tab", { name, exact: true });
    assert.equal(await tab("Inspector").getAttribute("aria-selected"), "true");
    assert.equal(await page.locator(".tl-info button").count(), 0);
    await tab("Assistant").click();
    const editRequest = page.getByLabel("Ask the assistant");
    await button("Copy for agent").waitFor();
    await page.getByText(/Copy these instructions to your chat/).waitFor();
    assert.ok(await button("Send").isHidden());
    await editRequest.fill("End on the strongest shot.");
    const secondClip = page.locator("button.clip.v").nth(1);
    await secondClip.press("Enter");
    assert.equal(await tab("Inspector").getAttribute("aria-selected"), "true");
    assert.ok(await page.locator(".clip-item").evaluate(el => el === document.activeElement));
    assert.equal(await page.locator(".clip-name h2").textContent(), "Clip 2");
    const more = button("Clip actions");
    await more.press("Enter");
    await button("Move earlier").press("Enter");
    assert.equal(await page.locator(".clip-name h2").textContent(), "Clip 1");
    assert.ok(await more.evaluate(el => el === document.activeElement));
    await more.click();
    assert.ok(await button("Move earlier").isDisabled());
    await button("Move later").click();
    assert.ok(await button("Save and render").isDisabled());
    await tab("Assistant").click();
    assert.equal(await editRequest.inputValue(), "End on the strongest shot.");
    await secondClip.click();
    await more.click();
    await button("Remove clip").click();
    assert.ok(await button("Restore").evaluate(el => el === document.activeElement));
    await button("Restore").press("Enter");
    assert.ok(await button("Save and render").isDisabled());
    await more.click();
    await button("Remove clip").click();
    const reopen = async ticket => {
      const tab = await ctx.newPage();
      const ack = tab.waitForResponse(r => r.url().endsWith("/opened"));
      await tab.goto(root + "&launch=" + ticket + "&start=2.25#" + clip);
      assert.equal((await ack).status(), 200);
      await tab.locator("#now").getByText("0:02.3").waitFor();
      return tab;
    };
    const stored = id => page.evaluate(async id => (await (await fetch("/api/clips/" + id)).json()).draft, id);
    while (!await stored(clip.split("/").at(-1))) await page.waitForTimeout(50);
    const second = await reopen("second");
    await second.getByText(/Another tab has this clip open with unsaved changes/).waitFor();
    assert.equal(await second.locator("button.clip.v").count(), 2);
    assert.ok(await button("Save and render").isEnabled());
    await second.close();
    await page.reload();
    await page.getByText(/^Unsaved changes restored/).waitFor();
    assert.equal(await page.locator("button.clip.v").count(), 2);
    await page.goto(root + "#/");
    await page.locator(".tile", { hasText: "cut" }).getByText("Unsaved changes").waitFor();

    // An agent asked for the next change starts from the unsaved cut.
    fixture.stdin.write("continue\n");
    const [agent] = await once(fixture.stdout, "data");
    assert.deepEqual(JSON.parse(agent.toString()), [1, [0, 4], ["Next"]]);

    // An agent renders over the clip. Its version opens as it is, and takes the changes from the earlier one on request.
    const agentRenders = async () => {
      fixture.stdin.write("render\n");
      await once(fixture.stdout, "data");
    };
    const note = page.getByRole("note"), clips = page.locator("button.clip.v"), titles = page.locator("button.clip.t");
    await agentRenders();
    await page.goto(root + "#" + clip);
    await note.getByText(/^Your unsaved changes on v1 are not in this version. Last edited: Today/).waitFor();
    assert.deepEqual([await clips.count(), await titles.innerText()], [3, "Ready"]);
    await sizes();
    if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({ path: process.env.FRAMX_TEST_CAPTURE + "/waiting-390.png" });
    await page.setViewportSize({ width: 1440, height: 850 });
    if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({ path: process.env.FRAMX_TEST_CAPTURE + "/waiting-1440.png" });
    await button("Add to this version").click();
    await page.getByText("Added your changes. Undo shows this version without them.").waitFor();
    assert.deepEqual([await clips.count(), await titles.innerText(), await note.isVisible()], [2, "Ready", false]);
    await button("Undo").click();
    assert.deepEqual([await clips.count(), await note.isVisible()], [3, false]);
    await button("Redo").click();

    // It renders again while the page is open, so a save would drop its version.
    await agentRenders();
    await button("Save and render").click();
    await note.getByText("This video got a new version while you were editing. Your changes are not in it.").waitFor();
    await button("Open it with my changes").click();
    await titles.getByText("Set").waitFor();
    assert.deepEqual([await clips.count(), await note.isVisible()], [2, false]);

    // So does one the user saves in another tab, which clears the changes stored for the version both had open.
    await button("Discard").click();
    while (await stored(clip.split("/").at(-1))) await page.waitForTimeout(50);
    const other = await ctx.newPage();
    await other.goto(root + "#" + clip);
    await other.locator("button.clip.v").first().waitFor();
    await clips.last().focus(); // the first shot owns the title that the other tab is about to remove
    await page.keyboard.press("Delete");
    assert.equal(await clips.count(), 2);
    assert.equal(await titles.innerText(), "Set");
    await other.locator("button.clip.t").first().focus();
    await other.keyboard.press("Delete");
    await other.getByRole("button", { name: "Save and render", exact: true }).click();
    await note.getByText("This video got a new version while you were editing. Your changes are not in it.").waitFor();
    assert.deepEqual([await clips.count(), await titles.count()], [2, 1]);
    await button("Open it with my changes").click();
    await titles.first().waitFor({ state: "detached" });
    assert.deepEqual([await clips.count(), await note.isVisible()], [2, false]);
    await button("Save and render").click();
    await other.waitForFunction(() => document.querySelectorAll("button.clip.v").length === 2); // without changes of its own it follows
    await other.close();

    // The user comes back from the chat, where the agent made a new version. The page says so before a save does.
    const comeBack = async () => {
      const asked = page.waitForResponse(r => r.url().endsWith("/api/clips/" + clip.split("/").at(-1)));
      await page.evaluate(() => dispatchEvent(new Event("focus")));
      await asked;
    };
    await clips.first().focus();
    await page.keyboard.press("Delete");
    await comeBack();
    assert.deepEqual([await clips.count(), await note.isVisible()], [1, false]);
    // The last clip stays, and the page says why.
    await page.keyboard.press("Delete");
    await page.getByText("A video needs at least one clip. Add another before you remove this one.").waitFor();
    await clips.first().click();
    await button("Clip actions").click();
    assert.deepEqual([await clips.count(), await button("Remove clip").isDisabled()], [1, true]);
    await page.keyboard.press("Escape");
    await agentRenders();
    await comeBack();
    await note.getByText("This video got a new version while you were editing. Your changes are not in it.").waitFor();
    // Without the changes, the newest version opens as the agent made it.
    await button("Discard").click();
    await titles.getByText("Go").waitFor();
    assert.deepEqual([await clips.count(), await note.isVisible()], [3, false]);
    // A page without changes goes on with the new version where it stands.
    await button("Next cut").click();
    await agentRenders();
    await comeBack();
    await titles.getByText("Done").waitFor();
    await page.waitForFunction(() => document.querySelector(".screen video").currentTime.toFixed(1) === "2.0");

    const versions = page.locator('[data-sec="versions"]');
    await versions.getByText("6, unsaved changes").waitFor();
    await versions.locator("summary").click();
    await versions.locator('[data-save="v1"]').getByText(/^Unsaved changes here. Last edited: Today/).waitFor();
    await sizes();
    await page.setViewportSize({ width: 1440, height: 850 });
    await versions.locator('[data-save="v1"]').getByRole("button", { name: "Revert" }).click();
    await page.getByText("Reverted to v1 with your unsaved changes.").waitFor();
    assert.equal(await page.locator("button.clip.v").count(), 2);
    assert.ok(await button("Save and render").isEnabled());

    // Without framx the page says so at once, and only then asks before the user leaves.
    await page.route("**/api/clips/*/draft", r => r.abort());
    await button("Undo").click();
    await page.getByText(/^framx stopped responding, so your latest change is only on this page/).waitFor();
    assert.deepEqual(asked, []);
    await page.getByRole("link", { name: "Library", exact: true }).first().click();
    assert.deepEqual(asked, ["framx could not store your latest changes. Leave this clip and discard them?"]);
    await page.unroute("**/api/clips/*/draft");
    await button("Redo").click();
    await page.route("**/api/clips/*/save", r => r.abort());
    await button("Save and render").click();
    await page.getByText("framx stopped responding. Open it again to continue.").waitFor();
    await button("Discard").click();
    assert.equal(await page.locator("button.clip.v").count(), 3);
    await (await reopen("third")).close();

    // Both tabs remove the same title, here along with its shot and there by itself. Opening the other version keeps the
    // cut, and even Undo must not bring back a title that the other tab removed.
    await page.unroute("**/api/clips/*/save");
    await agentRenders();
    await comeBack();
    await titles.getByText("Both").waitFor();
    const concurrent = await ctx.newPage();
    await concurrent.goto(root + "#" + clip);
    const shared = concurrent.locator("button.clip.t");
    await shared.waitFor();
    await clips.first().press("Delete");
    await note.getByText("“Both” was removed with its shot.").waitFor();
    assert.deepEqual([await clips.count(), await titles.count()], [2, 0]);
    await shared.press("Delete");
    await concurrent.getByRole("button", { name: "Save and render", exact: true }).click();
    await note.getByText("This video got a new version while you were editing. Your changes are not in it.").waitFor();
    await button("Open it with my changes").click();
    await note.waitFor({ state: "hidden" });
    assert.deepEqual([await clips.count(), await titles.count()], [2, 0]);
    await button("Undo").click();
    assert.deepEqual([await clips.count(), await titles.count()], [3, 0]);
    await concurrent.close();
    await page.close();
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; }).finally(() => fixture.stdin.end());
