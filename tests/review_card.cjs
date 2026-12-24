// Run with Playwright and Chrome installed. The fake host never contacts the network.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const html = require("node:child_process").execFileSync("python",
  ["-c", "from framx import mcp_app; print(mcp_app.REVIEW_CARD_HTML)"], { encoding: "utf8" });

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

// The language set in framx goes first, then the chat's.
async function words(browser, width, theme) {
  const page = await browser.newPage({ viewport: { width, height: 840 }, locale: "en-US" });
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.evaluate(({ html, theme }) => {
    const frame = document.createElement("iframe");
    frame.style.cssText = "border: none; position: fixed; inset: 0; width: 100%; height: 100%";
    const post = msg => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...msg }, "*");
    const findings = [{ kind: "clipped_word", title: "Cuts into a word", at: 4.2, end: null, facts: { word: "tide" } },
      { kind: "dead_air", title: "Dead air", at: 6, end: 9.5 }, { title: "Something newer", at: 5 },
      { kind: "flash", title: "One-frame flash", at: 11 }];
    window.show = (language, more) => post({ method: "ui/notifications/tool-result", params: { structuredContent: {
      clip: { name: "潮汐.mp4", output: "/潮汐.mp4", duration: 14.5, width: 1080, height: 1920, purpose: "抖音" }, language,
      editor_url: "http://127.0.0.1:1111/#/clip/id", frames: [], segments: [{ t: 0, d: 7, kind: "clip" }, { t: 7, d: 7.5, kind: "clip" }],
      rules: [{ id: "a", text: "字幕用黄色", active: true }, { id: "b", text: "结尾不加标志", active: false }], check: { findings }, ...more } } });
    window.chat = locale => post({ method: "ui/notifications/host-context-changed", params: { locale } });
    window.said = [];
    addEventListener("message", ({ data: { method, id, params } }) => {
      if (method === "ui/initialize") {
        post({ id, result: { hostContext: { theme, locale: "zh-CN" }, hostCapabilities: { message: {} } } });
        window.show(null);
      } else if (method === "ui/message") { window.said.push(params.content[0].text); post({ id, result: {} }); }
    });
    frame.srcdoc = html;
    document.body.append(frame);
  }, { html, theme });
  const card = page.frameLocator("iframe");
  const shown = async () => (await card.locator("#card").innerText()).replace(/\s+/g, " ");
  await card.getByRole("button", { name: "在编辑器中打开" }).waitFor({ timeout: 3000 });
  const chinese = await shown();
  for (const part of ["4 个问题待复核", "剪辑点切断了“tide”", "有 3.5 秒没有声音", "Something newer", "编辑器中还有 1 个",
    "已应用 1 条规则，1 条规则待确认", "2 个片段"]) assert.ok(chinese.includes(part), part + " missing in " + chinese);
  assert.equal(await card.locator("html").getAttribute("lang"), "zh-Hans");
  assert.ok(await card.locator("html").evaluate(e => e.scrollWidth <= e.clientWidth));
  if (process.env.FRAMX_TEST_CAPTURE) await page.screenshot({ path: `${process.env.FRAMX_TEST_CAPTURE}/card-zh-${width}.png` });
  await card.getByRole("button", { name: "完成审片" }).click();
  await card.getByText("已转到聊天，请在那里继续。").waitFor({ timeout: 3000 });
  assert.deepEqual(await page.evaluate(() => window.said), ["我看完 潮汐.mp4 了。"]);
  await page.evaluate(() => window.show("en"));
  await card.getByRole("button", { name: "Open in editor" }).waitFor({ timeout: 3000 });
  assert.match(await shown(), /4 issues to review.*Cut interrupts “tide”.*and 1 more in the editor 1 rule applied, 1 rule to confirm.*2 clips/);
  await page.evaluate(() => window.show("en", { check: { total: 14, findings: [1, 2, 3, 4].map((at) => ({ title: "Flash", at })) } }));
  assert.match(await shown(), /14 issues to review.*and 11 more in the editor/);
  await page.evaluate(() => { window.show(null, { check: { findings: [] } }); window.chat("zh-TW"); });
  assert.match(await shown(), /Checks passed/); // the choice made in framx stays
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    await Promise.all(["local", "local-disabled", "ack", "deny", "silent", "local-rejected"].map((mode, i) =>
      test(browser, i % 2 ? 560 : 320, i % 3 ? "dark" : "light", mode)));
    await Promise.all([[320, "dark"], [560, "light"]].map(([width, theme]) => words(browser, width, theme)));
  } finally { await browser.close(); }
})();
