// Measure the real New clip event handlers in Chrome. Never submit a run.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");

(async () => {
  const { url, queries } = JSON.parse(fs.readFileSync(0, "utf8"));
  const browser = await chromium.launch({ channel: "chrome" });
  const samples = { open: [], replace: [], burstRequests: [], scriptsBeforeOpen: 0, searchesBeforeOpen: 0 };
  try {
    for (let i = 0; i < queries.length; i += 4) {
      const page = await browser.newPage({ reducedMotion: "reduce" });
      let scripts = 0, searches = 0;
      page.on("request", r => {
        if (r.url().endsWith("/api/video-prompts")) searches++;
        if (r.url().endsWith("/video-prompts.js")) scripts++;
      });
      await page.goto(url);
      await page.getByText("Start from a description", { exact: true }).click();
      const input = page.getByLabel("Describe the clip", { exact: true });
      await input.fill("A city in the rain");
      await page.waitForTimeout(300);
      samples.scriptsBeforeOpen += scripts;
      samples.searchesBeforeOpen += searches;
      for (const text of [null, ...queries.slice(i, i+4)]) {
        const elapsed = await input.evaluate((el, value) => new Promise((resolve, reject) => {
          const panel = document.querySelector(".video-prompts");
          const timeout = setTimeout(() => reject(Error("Missing result")), 5000);
          const observer = new MutationObserver(() => {
            if (panel.querySelector(".prompt-sheet") && !panel.querySelector("[aria-busy=true]")) {
              clearTimeout(timeout);
              observer.disconnect();
              resolve(performance.now() - start);
            }
          });
          observer.observe(panel, {childList:true, subtree:true, attributes:true});
          const start = performance.now();
          if (value === null) panel.querySelector("summary").click();
          else {
            el.value = value;
            el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertReplacementText" }));
          }
        }), text);
        samples[text === null ? "open" : "replace"].push(elapsed);
      }
      assert.equal(searches, 1 + queries.slice(i, i+4).length);
      const before = searches;
      await input.fill("");
      await input.pressSequentially("street at dusk", { delay: 120 });
      await page.locator(".prompt-sheet").waitFor();
      samples.burstRequests.push(searches - before);
      await page.close();
    }
    console.log(JSON.stringify(samples));
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
