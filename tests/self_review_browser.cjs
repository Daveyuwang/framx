// Real app, private renders and comparisons. Replay the CLI and vision answers offline.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const fixture = spawn("python", ["-u", "-c", String.raw`
import os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from framx import app, render, review_agent, runs, self_review
from tests.helpers import make_video

def answer(meta, text, schema, image, cancel, timeout):
    assert image.startswith(bytes([255,216]))
    assert meta["agent"] == "codex"
    if schema == self_review.FEEDBACK:
        assert "Does the title" in text
        return dict(frame=12, reason="The name is already visible."), dict(seconds=1)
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

with tempfile.TemporaryDirectory() as folder, patch.object(runs, "statuses", return_value=[
        dict(id=k, name=v, ready=True) for k,v in runs.NAMES.items()]), \
        patch.object(review_agent,"ask",answer), patch.object(self_review.secrets,"choice",return_value="B"):
    os.environ.update(FRAMX_CACHE=folder+"/cache", FRAMX_DATA=folder+"/data", FRAMX_NO_BROWSER="1")
    src = make_video(Path(folder)/"scene.mp4",duration=4,size="640x360",fps=24)
    out = Path(folder)/"A quiet entrance.mp4"
    render.render_timeline(dict(size="640x360", fps=24, captions=False, loudness=False,
        video=[{"source":str(src), "in":0, "out":3}],
        overlays=[{"text":"AFTER HOURS","position":"center","size":.085,"start":.5,"end":3,"background":"#161616"}]), out)
    cli = Path(folder)/"offline-codex"
    cli.write_text("#!" + sys.executable + "\n" + """
import json, sys
prompt = sys.argv[-1]
request = prompt.split("User request: ")[-1]
assert 'visual_review' in prompt
if request == "Move the title to the last second.":
    result = dict(changes=dict(overlays=[dict(text="AFTER HOURS", start=2, end=3)]), summary="Moved the title.")
elif request.startswith("Does the title"):
    assert '"suggest"' not in prompt
    result = dict(visual_review="feedback")
else:
    assert '"suggest"' in prompt
    result = dict(visual_review="suggest")
print(json.dumps(dict(type="item.completed", item=dict(type="agent_message", text=json.dumps(result)))))
""")
    cli.chmod(0o755)
    runs.find = lambda agent: str(cli)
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
        for (const sel of [".composer", ".composer-foot", ".review-disclosure", ".proposed[open]", ".proposed[open] fieldset"]) {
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
      const field = page.getByLabel("Ask the assistant");
      const send = button("Send");
      const agent = page.getByRole("combobox", { name: "Agent", exact: true });
      await field.waitFor();
      assert.equal(await page.locator(".composer textarea").count(), 1);
      assert.equal(await button("Review visuals").count(), 0);
      assert.ok(await send.isDisabled());
      await field.fill("Keep this if it reads clearly.");
      await agent.selectOption("dsh");
      assert.match(await page.locator(".review-disclosure").textContent(), /choose Claude Code or Codex/);
      await agent.selectOption("codex");
      assert.match(await page.locator(".review-disclosure").textContent(), /Codex.*sampled frames.*two extra calls/);
      assert.equal(requests.length, 0);
      await field.press("Control+Enter");
      await dialog.getByText(/already reads/).waitFor();
      assert.equal(requests[0].self_review, undefined);
      assert.equal(requests[0].allow_visual_review, true);
      assert.equal(requests[0].agent, "codex");
      assert.ok(requests[0].saved_version);
      assert.equal(await button("Use this cut").count(), 0);
      await button("Close").click();
      if (width === 1440 && scheme === "dark") {
        const protect = button("Protect parts of the edit");
        await protect.press("Enter");
        await page.getByLabel("Keep the picture").check();
        await page.keyboard.press("Escape");
        assert.ok(await protect.evaluate(el => el === document.activeElement));
        await field.fill("Does the title give away the name? Feedback only.");
        await send.click();
        await dialog.getByText("0.50 s · The name is already visible.").waitFor();
        assert.equal(await button("Use this cut").count(), 0);
        assert.equal(requests.at(-1).rules.preserve[0].track, "picture");
        await button("Close").click();
        await protect.click();
        await page.getByLabel("Keep the picture").uncheck();
        await page.keyboard.press("Escape");
        await field.fill("Hold for cancel");
        await send.click();
        await dialog.getByText(/Checking the cut/).waitFor();
        await button("Cancel").click();
        await field.fill("Invalid reply");
        await send.click();
        await dialog.getByText(/Could not read/).waitFor();
        await button("Close").click();
        await field.fill("Move the title to the last second.");
        await send.click();
        await dialog.getByText("Proposed edit", { exact: true }).waitFor();
        await button("Keep original").click();
      }
      await field.fill("Check the reveal and suggest a fix if the title gives it away.");
      await fit("composer");
      if (width < 500) await send.tap();
      else await send.click();
      await dialog.getByText("Visual review", { exact: true }).first().waitFor();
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
