// Real app, private renders and comparisons. Stub only the two model answers.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const fixture = spawn("python", ["-u", "-c", `
import os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from framx import app, render, review_agent, runs, self_review
from tests.helpers import make_video

def answer(meta, text, schema, image, cancel, timeout):
    assert image.startswith(bytes([255,216]))
    if "Hold for cancel" in text:
        assert cancel.wait(12)
        raise ValueError("Cancelled")
    if "Invalid reply" in text:
        raise ValueError("Could not read the answer. Your edit is unchanged.")
    if "choice" in schema["properties"]:
        return dict(choice="B", frame=29, risk=False, reason="A clean ending."), dict(seconds=1)
    if "Keep this" in text:
        return dict(move="keep", target="", frame=0, values=[], reason="The ending already reads."), dict(seconds=1)
    return dict(move="time", target="t1", frame=12, values=[2,3],
                reason="The title gives the name away before the reveal."), dict(seconds=1)

with tempfile.TemporaryDirectory() as folder, patch.object(runs, "statuses", return_value=[]), \\
        patch.object(review_agent,"ask",answer), patch.object(self_review.secrets,"choice",return_value="B"):
    os.environ.update(FRAMX_CACHE=folder+"/cache", FRAMX_DATA=folder+"/data", FRAMX_NO_BROWSER="1")
    src = make_video(Path(folder)/"scene.mp4",duration=4,size="640x360",fps=24)
    out = Path(folder)/"A quiet entrance.mp4"
    render.render_timeline(dict(size="640x360", fps=24, captions=False, loudness=False,
        video=[{"source":str(src), "in":0, "out":3}],
        overlays=[{"text":"AFTER HOURS","position":"center","size":.085,"start":.5,"end":3,"background":"#161616"}]), out)
    a = app.App()
    print(a.clip_url(out)+"/assistant")
    sys.stdin.read()
    a.server.shutdown()
`], { stdio: ["pipe", "pipe", "inherit"] });

(async () => {
  const [url] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => {
    throw Error("Self-review fixture failed to start");
  })]);
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const errors = [];
    for (const [width, scheme] of [[390, "dark"], [900, "light"], [1440, "dark"], [1440, "light"]]) {
      const ctx = await browser.newContext({ viewport: { width, height: 850 }, hasTouch: width < 500,
        reducedMotion: scheme === "light" ? "reduce" : "no-preference", colorScheme: scheme });
      ctx.setDefaultTimeout(8500);
      const page = await ctx.newPage();
      page.on("pageerror", e => errors.push(e.message));
      const requests = [];
      page.on("request", req => { if (req.url().endsWith("/ask")) requests.push(req.postDataJSON()); });
      const button = name => page.getByRole("button", { name, exact: true });
      const dialog = page.locator("dialog.proposed[open]");
      const fit = async label => {
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        for (const sel of [".ask-modes", ".composer", ".review-disclosure", ".proposed[open]", ".proposed[open] fieldset"]) {
          const el = page.locator(sel).first();
          if (await el.isVisible()) {
            assert.ok(await el.evaluate(n => n.scrollWidth <= n.clientWidth + 1 && n.getBoundingClientRect().right <= innerWidth + 1),
              label + " overflow at " + width + " " + sel);
          }
        }
        if (process.env.FRAMX_CAPTURE_DIR) await page.screenshot({
          path: process.env.FRAMX_CAPTURE_DIR + "/" + label + "-" + scheme + "-" + width + ".png" });
      };
      await page.goto(url.toString().trim());
      await button("Self-review").waitFor();
      const edit = page.getByLabel("Ask the agent for changes");
      await edit.fill("Leave this draft here");
      if (width < 500) await button("Self-review").tap();
      else await button("Self-review").press("Enter");
      const goal = page.getByLabel("Visual goal");
      assert.equal(await button("Clean up the sound").count(), 0);
      await button("Framing").click();
      assert.match(await goal.inputValue(), /main subject/);
      await goal.fill("Keep this");
      await page.getByLabel("Review agent").selectOption("codex");
      assert.match(await page.locator(".review-disclosure").textContent(), /Codex/);
      await button("Edit").click();
      assert.equal(await edit.inputValue(), "Leave this draft here");
      await button("Self-review").click();
      assert.equal(await goal.inputValue(), "Keep this");
      assert.equal(requests.length, 0);
      await goal.press("Control+Enter");
      await dialog.getByText(/already reads/).waitFor();
      assert.equal(requests[0].self_review, true);
      assert.equal(requests[0].agent, "codex");
      assert.ok(requests[0].saved_version);
      assert.equal(await button("Use this cut").count(), 0);
      await button("Close").click();
      if (width === 1440 && scheme === "dark") {
        await button("Edit").click();
        await page.getByText("Protect parts of the edit").click();
        await page.getByLabel("Keep the picture").check();
        await button("Self-review").click();
        assert.ok(await button("Review").isDisabled());
        await goal.press("Control+Enter");
        assert.equal(requests.length, 1);
        await button("Edit").click();
        await page.getByLabel("Keep the picture").uncheck();
        await button("Self-review").click();
        await goal.fill("Hold for cancel");
        await button("Review").click();
        await dialog.getByText(/Checking the cut/).waitFor();
        await button("Cancel").click();
        await goal.fill("Invalid reply");
        await button("Review").click();
        await dialog.getByText(/Could not read/).waitFor();
        await button("Close").click();
      }
      await goal.fill("Save the name for the final second.");
      await fit("composer");
      await button("Review").click();
      await dialog.getByText(/gives the name/).waitFor();
      await dialog.getByText("Title timing", { exact: true }).waitFor();
      await fit("comparison");
      await page.getByTitle("Inspect the original frame").click();
      await page.waitForFunction(() => {
        const v = document.querySelector(".proposed video");
        return v.paused && Math.abs(v.currentTime - .5) < .04;
      });
      assert.equal(await button("Before").getAttribute("aria-pressed"), "true");
      await page.getByTitle("Inspect the reviewed frame").click();
      await page.waitForFunction(() => {
        const v = document.querySelector(".proposed video");
        return v.paused && Math.abs(v.currentTime - 29 / 24) < .04;
      });
      assert.equal(await button("After").getAttribute("aria-pressed"), "true");
      await button("Play A/B").click();
      await button("Stop A/B").click();
      if (scheme === "light" && width === 1440) {
        const accept = page.waitForResponse(r => r.url().endsWith("/accept"));
        await button("Use this cut").click();
        assert.equal((await accept).status(), 200);
      } else await button("Keep original").click();
      await dialog.waitFor({ state: "hidden" });
      await ctx.close();
    }
    assert.deepEqual(errors, []);
    console.log("Self-review checks passed");
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => fixture.stdin.end());
