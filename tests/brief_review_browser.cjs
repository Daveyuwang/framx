// First cut through opt-in review. Use real render records and SSE, with no external agent traffic.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const source = String.raw`
import json, os, sys, tempfile
from pathlib import Path
from framx import app, render, review_agent, review_preview, runs
from tests.helpers import make_video

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp).resolve()
    os.environ.update(FRAMX_CACHE=tmp+"/cache", FRAMX_DATA=tmp+"/data", FRAMX_NO_BROWSER="1")
    app.settings_path().parent.mkdir(parents=True, exist_ok=True)
    app.settings_path().write_text(json.dumps({"agent":"codex","clips":str(folder)}))
    src = make_video(folder / "window.mp4", duration=7, size="640x360", fps=24)
    runs.statuses = lambda: [dict(id=k, name=runs.NAMES[k], ready=True, detail="Ready") for k in ("codex","claude")]
    review_preview.order = lambda n: list(range(n))
    sent = set()
    def answer(meta, prompt, schema, image, cancel, timeout):
        assert timeout == 30 and meta["agent"] == "codex"
        assert prompt not in sent
        sent.add(prompt)
        if "pause here" in prompt:
            cancel.wait(10)
            raise ValueError("Cancelled")
        return dict(choice="B", frame=72, risk=False, reason="The title clears before the subject crosses."), dict(seconds=1)
    review_agent.ask = answer
    pending = []
    def make(run):
        run.set(status="working", turns=1)
        path = run.meta["output"]
        render.render_timeline(dict(fps=24, size="640x360", loudness=False, captions=False,
            video=[{"source":str(src),"in":0,"out":6,"mute":True}],
            overlays=[dict(text="Morning",start=0,end=6,size=.08)]), path, use_defaults=False)
        run.emit("clip", output=path, id=runs.uid(path))
        if "1440 dark" in run.meta["want"]:
            pending.append(run)
            return
        run.finish_turn("done",True,"Ready",secs=1)
    runs.start = make
    a=app.App()
    print(a.url("/new"))
    for line in sys.stdin:
        if line.strip() == "finish":
            pending.pop().finish_turn("done",True,"Ready",secs=1)
    a.server.shutdown()
    for proposal in list(a.proposals.values()):
        proposal.close()
`;
const fixture = spawn("python", ["-u", "-c", source], { stdio: ["pipe", "pipe", "inherit"] });
(async () => {
  const [url] = await Promise.race([once(fixture.stdout, "data"), once(fixture, "exit").then(() => { throw Error("App stopped"); })]);
  const browser = await chromium.launch({ channel: "chrome" });
  const errors = [];
  try {
    for (const [width, scheme] of [[1440, "dark"], [900, "light"], [390, "dark"], [390, "light"]]) {
      const touch = width < 500;
      const ctx = await browser.newContext({ viewport: { width, height: touch ? 844 : 930 }, hasTouch: touch,
        reducedMotion: touch ? "reduce" : "no-preference", colorScheme: scheme });
      ctx.setDefaultTimeout(9000);
      const page = await ctx.newPage();
      const requests = [];
      page.on("pageerror", err => errors.push(err.message));
      page.on("request", r => {
        if (r.method() === "POST" && /\/(runs|ask)$/.test(r.url())) requests.push(r.postDataJSON());
      });
      const button = name => page.getByRole("button", { name, exact:true });
      const act = loc => touch ? loc.tap() : loc.click();
      const fit = async (name, selector) => {
        const node = page.locator(selector).first();
        await node.scrollIntoViewIfNeeded();
        assert.ok(await node.evaluate(n => n.scrollWidth <= n.clientWidth + 1
          && n.getBoundingClientRect().right <= innerWidth + 1 && document.documentElement.scrollWidth <= innerWidth),
          name + " overflows at " + width);
        if (process.env.FRAMX_CAPTURE_DIR) await page.screenshot({
          path: process.env.FRAMX_CAPTURE_DIR + "/" + name + "-" + scheme + "-" + width + ".png" });
      };
      const goal = "An atmospheric opener. " + width + " " + scheme;
      const start = async (prompt) => {
        await page.goto(url.toString().trim());
        const box = page.getByRole("checkbox", { name:"Review the first cut against my brief" });
        await page.getByLabel("Describe the clip", { exact:true }).fill(prompt);
        await act(page.locator(".brief-options > summary"));
        assert.equal(await box.isChecked(), false);
        await box.check();
        await act(button("30 s"));
        assert.ok(await box.isDisabled() && !(await box.isChecked()));
        await act(button("6 s"));
        await box.check();
        await act(page.getByRole("radio", { name:/Claude Code/ }));
        assert.equal(await box.isChecked(), false);
        await act(page.getByRole("radio", { name:/Codex/ }));
        if (touch) await act(box);
        else await box.press("Space");
        assert.match(await page.locator("#first-review-hint").textContent(), /Codex.*one call/);
        await fit("first-brief", ".first-review");
        await act(button("Make the clip"));
        await page.waitForURL(/#\/run\//);
        assert.equal(requests.at(-1).review_first_cut, true);
        assert.equal(requests.at(-1).want, prompt);
      };
      await start(goal);
      const compare = button("Compare cuts");
      if (width === 1440) {
        // Exercise a live event after the player is mounted, alongside the already-finished cases.
        await page.waitForFunction(() => Array.from(document.querySelectorAll("video"))
          .some(v => v.readyState >= 1 && Math.abs(v.duration - 6) < .1));
        assert.equal(await compare.count(), 0);
        fixture.stdin.write("finish\n");
      }
      await compare.waitFor();
      assert.equal(await page.locator("dialog[open]").count(), 0);
      await fit("first-compare", ".first-cut-review");
      await page.reload();
      await compare.waitFor();
      assert.equal(requests.length, 1);
      if (width === 1440) {
        const tab = name => page.getByRole("tab", {name, exact:true});
        await tab("Inspector").click();
        const shape = page.locator("select[aria-label=Shape]");
        await shape.evaluate(node => { node.closest("details").open = true; });
        await shape.selectOption("1080x1080");
        await tab("Assistant").click();
        assert.ok(await compare.isDisabled());
        await button("Undo").click();
        assert.ok(await compare.isEnabled());
      }
      const field = page.getByLabel("Ask the assistant");
      assert.equal(await field.inputValue(), "");
      assert.equal(await page.getByRole("combobox", { name: "Agent", exact: true }).inputValue(), "codex");
      assert.match(await page.locator(".review-disclosure").textContent(), /Codex.*two extra calls/);
      await field.fill("Does the framing match my original brief?");
      await act(compare);
      await button("Use this cut").waitFor();
      await fit("first-result", ".proposed[open]");
      await act(button(width === 900 ? "Use this cut" : "Keep original"));
      await page.locator(".proposed[open]").waitFor({state:"hidden"});
      if (width === 900) await act(page.getByRole("tab", { name: "Assistant", exact: true }));
      assert.equal(await field.inputValue(), "Does the framing match my original brief?");
      assert.equal(requests.length, 1);
      if (width === 1440) {
        await start("An atmospheric opener, pause here");
        await act(button("Stop review"));
        await page.locator(".first-cut-review").waitFor({state:"hidden"});
      }
      await ctx.close();
    }
    assert.deepEqual(errors, []);
    console.log("First-cut review passed for desktop and touch, light and dark.");
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; }).finally(() => fixture.stdin.end());
