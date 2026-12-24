// Blur faces and an area in Studio, see the area at once, save, and read the pixels of the saved movie.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");

const fixture = spawn("python", ["-u", "-c", `
import json, os, sys
from tests.test_hide import HideCase, looks, tile
from framx import app, hide, render, runs

class Fixture(HideCase):
    def runTest(self):
        os.environ["FRAMX_NO_BROWSER"] = "1"
        runs.statuses = lambda: []
        walk, a = os.path.realpath(self.recording()), app.App()
        url = a.url()
        shown = lambda movie: self.frames({"video": [{"source": str(movie)}]})
        def look(path, start, length, cancel, rate=hide.RATE):
            if str(path) == walk:
                return looks(path, start, length, cancel, rate)
            seen = tile(shown(path)) > 40  # in a finished movie
            return [[[0, 0, 1, 1]] * bool(seen[min(len(seen) - 1, int((start + i / rate) * 30))]) for i in range(round(length * rate))], []
        self.look.side_effect = look
        for line in sys.stdin:
            name = line.strip()
            movie = self.root / (name.removeprefix("read ") + ".mp4")
            if name.startswith("read "):
                pixels = shown(movie)
                print(json.dumps(dict(faces=int(tile(pixels).max()), lines=[round(float(p[150:210, 430:620, 0].std()), 2) for p in pixels[[3, 24, 45]]])))
                continue
            render.render_timeline(dict(size="640x360", fps=30, captions=False, loudness=False,
                video=[{"source": walk, "in": 0, "out": 1.8}, {"source": walk, "in": 2.2, "out": 4}],
                overlays=[{"source": walk, "in": .5, "box": [.68, .04, .28, .28], "start": .2, "end": 1.2}]), str(movie), use_defaults=False)
            print(json.dumps(dict(url=f"{url}#/clip/{app.uid(str(movie))}")))
        a.server.shutdown()

import unittest
result = unittest.TextTestRunner(stream=sys.stderr, verbosity=0).run(Fixture())
sys.exit(not result.wasSuccessful())
`], {stdio:["pipe","pipe","inherit"]});

const stopped = once(fixture, "exit").then(() => { throw Error("Blur fixture stopped early"); });
async function request(line) {
  fixture.stdin.write(line + "\n");
  return JSON.parse((await Promise.race([once(fixture.stdout, "data"), stopped]))[0].toString());
}

async function workflow(browser, width, colorScheme, zh) {
  const touch = width === 390, name = `blur-${width}-${colorScheme}${zh ? "-zh" : ""}`;
  const context = await browser.newContext({ viewport:{ width, height:900 }, colorScheme, hasTouch:touch, isMobile:touch,
    reducedMotion:"reduce", locale:zh ? "zh-CN" : "en-US" });
  const page = await context.newPage(), errors = [];
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => errors.push(e.message));
  const capture = async (label) => {
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({ path:`${process.env.FRAMX_TEST_CAPTURE}/${name}-${label}.png`, fullPage:true });
  };
  const act = (target) => (touch ? target.tap() : target.click());
  const button = (english, chinese) => page.getByRole("button", { name:zh ? chinese : english, exact:true });
  const section = page.locator('[data-sec="blur"]'), value = section.locator(".sec-value");
  const says = async (english, chinese) => assert.equal(await value.textContent(), zh ? chinese : english);
  const field = (english, chinese) => section.getByLabel(zh ? chinese : english, { exact:true });
  const x = field("Area 1, X percent", "区域 1, X（百分比）"), wide = field("Area 1, Width percent", "区域 1, 宽（百分比）");
  const start = section.locator(".cam-timing input").first(), end = section.locator(".cam-timing input").last();
  const undo = button("Undo", "撤销"), save = button("Save and render", "保存并渲染");
  const cover = page.locator(".draft-cover:visible"), box = section.locator(".cam-box.active");
  const faces = section.getByRole("checkbox", { name:zh ? "模糊人脸" : "Blur faces", exact:true });
  try {
    await page.goto((await request(name)).url);
    await says("None", "无");
    await act(section.locator("summary"));
    await act(button("Add area", "添加区域"));
    await says("1 area", "1 个区域");
    assert.ok(await box.evaluate((n) => n === document.activeElement));
    await cover.waitFor(); // on the picture at once
    await act(button("Add area", "添加区域"));
    await says("2 areas", "2 个区域");
    assert.equal(await field("Area 2, X percent", "区域 2, X（百分比）").inputValue(), "40"); // beside the first one
    await act(undo);
    await says("1 area", "1 个区域");
    await box.focus();

    // Arrow keys move the area, and their run is one step to undo. A corner leaves the opposite one where it is.
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    assert.equal(await x.inputValue(), "41");
    await act(undo);
    assert.equal(await x.inputValue(), "35");
    await box.focus();
    await page.keyboard.press("ArrowRight");
    const handle = section.locator('.cam-handle[data-corner="se"]'), before = await box.boundingBox();
    await handle.scrollIntoViewIfNeeded();
    const at = await handle.boundingBox(), [px, py] = [at.x + at.width / 2, at.y + at.height / 2];
    if (touch) {
      const cdp = await context.newCDPSession(page);
      for (const [type, by] of [["touchStart", 0], ["touchMove", 20], ["touchMove", 40], ["touchEnd"]]) await cdp.send("Input.dispatchTouchEvent",
        { type, touchPoints:by === undefined ? [] : [{ x:px + by, y:py + by / 2 }] });
    } else {
      await page.mouse.move(px, py);
      await page.mouse.down();
      await page.mouse.move(px + 40, py + 20, { steps:4 });
      await page.mouse.up();
    }
    const after = await box.boundingBox();
    assert.ok(Math.abs(after.width - before.width - 40) < 2 && Math.abs(after.height - before.height - 20) < 2, JSON.stringify([before, after]));
    assert.equal(await x.inputValue(), "37");
    await act(undo);
    assert.equal(await wide.inputValue(), "30");

    // The area covers these lines from 0.5 to 1.2 s and shows there in the live picture.
    for (const [input, text] of [[wide, "30"], [x, "67"], [field("Area 1, Y percent", "区域 1, Y（百分比）"), "40"], [start, "0.5"], [end, "1.2"]]) {
      await input.fill(text);
      await input.press("Tab");
    }
    assert.equal(await cover.count(), 0);
    await page.locator(".clip.v").first().focus();
    await page.keyboard.press("ArrowRight"); // one second on
    await cover.waitFor();
    const [plane, there] = await Promise.all([page.locator(".stage-plane"), cover].map((n) => n.boundingBox()));
    assert.ok(Math.abs((there.x - plane.x) / plane.width - .67) < .01 && Math.abs(there.width / plane.width - .3) < .01);
    await capture("area");

    // The picture in picture plays the same seconds a little earlier, so the area is covered there too before anything is saved.
    for (let k = 0; k < 12; k++) await page.keyboard.press("Shift+ArrowLeft");
    const inset = page.locator(".stage-layer .draft-cover:visible");
    await inset.waitFor();
    const small = await inset.boundingBox();
    assert.ok(Math.abs((small.x - plane.x) / plane.width - .868) < .01 && Math.abs((small.y - plane.y) / plane.height - .152) < .01
      && Math.abs(small.width / plane.width - .084) < .01, JSON.stringify([small, plane]));
    assert.equal(await cover.count(), 2);
    await capture("inset");

    // Faces are found when framx renders, so the player goes back to the saved picture.
    await act(faces);
    await says("Faces, 1 area", "人脸, 1 个区域");
    assert.equal(await cover.count(), 0);
    await act(button("Apply to all clips", "应用到所有片段"));
    assert.equal(await button("Apply to all clips", "应用到所有片段").count(), 0);
    await capture("faces");

    const response = page.waitForResponse((r) => r.url().endsWith("/save"));
    await act(save);
    const saved = await (await response).json();
    const area = [.67, .4, .3, .2, .5, 1.2];
    assert.deepEqual(saved.state.clips.map((c) => c.hide), [{ faces:true, areas:[area] }, { faces:true, areas:[] }]);
    // The picture in picture plays the same seconds, so the area is hidden there too.
    assert.deepEqual([saved.state.overlays[0].hide, saved.state.hide_faces, saved.problems], [{ faces:true, areas:[area] }, true, []]);
    await page.locator(".changes .edit-lines").first().waitFor();
    const told = (await page.locator(".changes .edit-lines").first().innerText()).replace(/\s+/g, " ");
    for (const line of zh ? ["模糊 无 人脸", "镜头 1 模糊 无 1 个区域"] : ["Blur None Faces", "Shot 1 blur None 1 area"]) assert.ok(told.includes(line), told);
    const { faces:left, lines } = await request("read " + name);
    assert.equal(left, 0);
    assert.ok(lines[1] < lines[0] / 3 && lines[1] < lines[2] / 3, JSON.stringify(lines));

    await page.reload();
    await says("Faces, 1 area", "人脸, 1 个区域");
    assert.ok(await undo.isDisabled());
    assert.equal(await start.inputValue(), "0.5");
    assert.equal(await end.inputValue(), "1.2");
    await box.focus();
    await page.keyboard.press("Delete");
    await says("Faces", "人脸");
    await capture("saved");
    await act(undo);
    assert.deepEqual(errors, []);
    console.log(name, "area", lines, "faces", left);
  } catch (e) {
    await capture("error").catch(() => {});
    throw e;
  } finally { await context.close(); }
}

(async () => {
  const browser = await chromium.launch({ channel:"chrome", args:["--disable-audio-output"] });
  try {
    for (const [width, scheme, zh] of [[1440, "light", false], [390, "dark", true], [900, "dark", false], [1440, "dark", true]]) await workflow(browser, width, scheme, zh);
  } finally { await browser.close(); }
})().catch((err) => { console.error(err); process.exitCode = 1; }).finally(() => fixture.stdin.end());
