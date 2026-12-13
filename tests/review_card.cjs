// Run with Playwright and Chrome installed. The fake host never contacts the network.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const html = require("node:fs").readFileSync("src/framx/ui/review-card.html", "utf8");

async function test(browser, width, theme, mode) {
  const page = await browser.newPage({ viewport: { width, height: 840 }, reducedMotion: "reduce" });
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.evaluate(({ html, theme, mode }) => {
    const frame = document.createElement("iframe");
    frame.style.cssText = "border: none; position: fixed; inset: 0; width: 100%; height: 100%";
    const post = msg => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...msg }, "*");
    const data = { clip: { name: "Paris.mp4", output: "/Paris.mp4", duration: 14.5, width: 1536, height: 640 },
      editor_url: "http://127.0.0.1:1111/#/clip/id", frames: [],
      check: {findings: [{at:0,title:"Opening"}, {at:4.7,title:"Audio drop"}]} };
    window.calls = [];
    window.send = () => post({ method: "ui/notifications/tool-result", params: { structuredContent: data } });
    addEventListener("message", ({ data: { method, id, params } }) => {
      if (method === "ui/initialize") {
        const hostCapabilities = mode.startsWith("local") ? { serverTools: {} } : {};
        const hostContext = mode === "deny" ? {styles:{variables:{
          "--color-background-primary":"#fcfcfc", "--color-text-primary":"#131313"
        }}} : {theme};
        post({ id, result: { hostContext, hostCapabilities } });
        window.send();
      } else if (method === "ui/open-link" || params?.arguments?.action === "open") {
        window.calls.push(method);
        if (mode === "silent") return;
        if (mode === "deny" || (mode === "local-rejected" && method === "tools/call")) post({ id, error: { code: -1 } });
        else post({ id, result: mode === "ack" ? {} : { structuredContent: {
          opened: mode === "local", editor_url: "http://127.0.0.1:2222/#/clip/id" } } });
      }
    });
    frame.srcdoc = html;
    document.body.append(frame);
  }, { html, theme, mode });
  const card = page.frameLocator("iframe");
  const button = card.getByRole("button", { name: "Open in editor" });
  if (mode === "deny") {
    assert.deepEqual(await button.evaluate(el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]),
      ["rgb(252, 252, 252)", "rgb(19, 19, 19)"]);
  }
  await button.press("Enter", { timeout: 3000 });
  const address = card.getByLabel("Editor address");
  if (mode === "local") {
    await card.getByText("Editor opened in your browser.").waitFor({ timeout: 1200 });
    assert.equal(await address.count(), 0);
    await button.press("Enter");
    await card.getByText("Editor opened in your browser.").waitFor({ timeout: 1200 });
  } else {
    if (mode === "silent") await button.press("Enter");
    await card.getByRole("status").filter({ hasText: /copy the address/i }).waitFor({ timeout: 3700 });
    assert.match(await address.inputValue(), mode === "local-disabled" ? /:2222/ : /:1111/);
    await address.focus();
    assert.ok(await address.evaluate(e => e.selectionEnd === e.value.length && e.selectionStart === 0));
    assert.ok(await button.evaluate(e => e.ownerDocument.documentElement.scrollWidth <= innerWidth));
    assert.equal(await card.getByRole("link", { name: "Open in browser" }).getAttribute("href"), await address.inputValue());
    const url = new URL(await address.inputValue());
    const issue = card.getByRole("button", {name:/Audio drop/});
    await issue.press("Enter");
    url.searchParams.set("start", "4.700");
    assert.equal(await address.inputValue(), url.href);
    assert.equal(await issue.getAttribute("aria-pressed"), "true");
    await card.getByRole("button", {name:/Opening/}).click();
    url.searchParams.set("start", "0.000");
    assert.equal(await card.getByRole("link").getAttribute("href"), url.href);
    assert.equal(await issue.getAttribute("aria-pressed"), "false");
    await page.keyboard.press("Escape");
    url.searchParams.delete("start");
    assert.equal(await address.inputValue(), url.href);
  }
  const expected = { local: ["tools/call", "tools/call"], "local-disabled": ["tools/call"],
    "local-rejected": ["tools/call", "ui/open-link"] };
  assert.deepEqual(await page.evaluate(() => window.calls), expected[mode] || ["ui/open-link"]);
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    await Promise.all(["local", "local-disabled", "ack", "deny", "silent", "local-rejected"].map((mode, i) =>
      test(browser, i % 2 ? 560 : 320, i % 3 ? "dark" : "light", mode)));
  } finally { await browser.close(); }
})();
