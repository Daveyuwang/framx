// Build with uv run website/build.py. Run with Node, Playwright and Chrome.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");

const dist = path.join(__dirname, "dist");
const mime = { ".jpg":"image/jpeg", ".mp4":"video/mp4", ".html":"text/html", ".css":"text/css", ".js":"text/javascript", ".woff2":"font/woff2", ".svg":"image/svg+xml", ".png":"image/png" };
const server = http.createServer((req, res) => {
  const file = path.resolve(dist, req.url.slice("/framx/".length) + (req.url.endsWith("/") ? "index.html" : ""));
  if (!req.url.startsWith("/framx/") || !file.startsWith(dist+path.sep) || !fs.existsSync(file)) {
    res.writeHead(404).end();
    return;
  }
  // Seeking needs byte ranges, which GitHub Pages serves too.
  const size = fs.statSync(file).size, range = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
  const start = range ? +range[1] : 0, end = range && range[2] ? +range[2] : size-1;
  res.writeHead(range ? 206 : 200, {"Content-Type":mime[path.extname(file)], "Accept-Ranges":"bytes", "Content-Length":end-start+1,
    ...(range && {"Content-Range":`bytes ${start}-${end}/${size}`})});
  fs.createReadStream(file, {start,end}).pipe(res);
});

async function test(browser, origin) {
  const root = origin + "/framx/";
  const errors = [];
  const page = await browser.newPage({ locale:"zh-CN", colorScheme:"light", reducedMotion:"reduce", hasTouch:true });
  page.setDefaultTimeout(5000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("response", r => { if (r.status() >= 400) errors.push(r.url()); });
  await page.context().grantPermissions(["clipboard-read","clipboard-write"], { origin });
  await page.goto(root);
  await page.waitForURL(root+"zh/");
  const slugs = await page.locator("#nav > a").evaluateAll(links => links.map(a => new URL(a.href).pathname.split("/zh/")[1]));
  assert.ok(slugs.includes("quickstart/"));
  for (const lang of ["en","zh"]) {
    for (const slug of slugs) {
      const url = root+lang+"/"+slug;
      await page.goto(url);
      await page.evaluate(() => document.fonts.ready);
      assert.equal(await page.locator("h1").count(), 1);
      assert.equal(await page.locator("#nav [aria-current]").evaluate(n => n.href), url);
      for (const img of await page.locator(".screen img").all()) {
        await img.scrollIntoViewIfNeeded();
        await img.evaluate(el => el.decode());
        assert.ok(await img.evaluate(el => el.alt && el.naturalWidth === +el.getAttribute("width")
          && el.naturalHeight === +el.getAttribute("height") && el.currentSrc === el.closest("a").href), url);
      }
      for (const width of [1440,1024,768,390,320]) {
        await page.setViewportSize({width,height:810});
        const overflow = await page.evaluate(() => [...document.querySelectorAll("html,main,article,section,td,.bar,.requests a,.demo")]
          .filter(n => n.clientWidth && n.scrollWidth > n.clientWidth + 1).map(n => n.tagName));
        assert.deepEqual(overflow, [], url+" at "+width);
      }
    }
  }
  console.log(slugs.length*2 + " pages checked at five widths.");

  for (const lang of ["en","zh"]) {
    // A tab of its own, since open videos hold connections and Chrome allows six to one server.
    const page = await browser.newPage({ reducedMotion:"reduce" });
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(root+lang+"/#examples");
    const videos = page.locator(".examples video");
    assert.equal(await videos.count(),6);
    assert.ok(await videos.evaluateAll(nodes => nodes.every(v=>v.paused && !v.controls && v.preload==="none")));
    for (const [i,d] of [6,110/24,7,6,6,5].entries()) {
      const video=videos.nth(i);
      await video.scrollIntoViewIfNeeded();
      const length=await video.evaluate(async v=>{
        const image=new Image();
        image.src=v.poster;
        await image.decode();
        v.muted=true;
        v.nextElementSibling.click();
        while (v.readyState < 3) await new Promise(r=>setTimeout(r,50));
        return v.controls && document.activeElement===v && v.duration;
      });
      assert.ok(Math.abs(length-d)<.001);
      assert.equal(await videos.evaluateAll(nodes=>nodes.filter(v=>!v.paused).length),1);
    }
    await videos.last().evaluate(v=>v.pause());
    // The revision takes over at the same moment, with its own title and the same tracks.
    const demo = page.locator(".demo"), shown = demo.locator("video:not([hidden])");
    await demo.scrollIntoViewIfNeeded();
    await demo.locator("video").evaluateAll(nodes=>nodes.forEach(v=>v.muted=true));
    assert.equal(await shown.getAttribute("data-cut"),"afterglow");
    await demo.locator("input[type=range]").evaluate(n=>{n.value=3.6;n.dispatchEvent(new Event("input",{bubbles:true}));});
    await demo.locator(".play").click();
    await page.waitForFunction(()=>document.querySelector('.demo [data-cut=afterglow]').currentTime>3.7);
    await demo.locator("label").nth(1).click();
    await page.waitForFunction(()=>{ const v=document.querySelector('.demo [data-cut=drift]'); return !v.hidden && !v.paused && v.currentTime>3.8; });
    assert.equal(await demo.locator(".title span:visible").textContent(),"Drift");
    assert.equal(await demo.locator("video").evaluateAll(nodes=>nodes.filter(v=>!v.paused).length),1);
    await page.waitForFunction(()=>parseFloat(document.querySelector(".demo").style.getPropertyValue("--at"))>63);
    await demo.locator(".play").click();
    assert.ok(await shown.evaluate(v=>v.paused));
    await demo.locator("[name=cut]").nth(1).press("ArrowUp");
    assert.equal(await shown.getAttribute("data-cut"),"afterglow");
    if (process.env.FRAMX_TEST_CAPTURE) {
      await page.goto(root+lang+"/#examples");
      await page.evaluate(()=>document.fonts.ready);
      for (const width of [1440,390]) {
        await page.setViewportSize({width,height:900});
        await page.locator("#examples").evaluate(n=>n.scrollIntoView());
        await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/site-"+lang+"-"+width+".png"});
      }
    }
    await page.close();
  }
  await page.setViewportSize({width:320,height:810});
  await page.goto(root+"zh/");
  const screen = page.locator(".screen a");
  const viewer = page.locator("#viewer");
  const thumbnail = screen.locator("img");
  await thumbnail.scrollIntoViewIfNeeded();
  await thumbnail.evaluate(img => img.decode());
  const dimensions = await thumbnail.boundingBox();
  await thumbnail.tap({position:{x:Math.floor(dimensions.width*0.92), y:50}});
  await viewer.waitFor();
  assert.ok((await viewer.locator("img").getAttribute("src")).endsWith("/editor-zh-light.png"));
  const viewport = viewer.locator(".viewport");
  assert.ok(await viewport.evaluate(el => el.scrollWidth > el.clientWidth && el.scrollLeft > 0.8 * (el.scrollWidth - el.clientWidth)));
  await page.locator("#zoom").tap();
  assert.ok(await viewport.evaluate(el => el.scrollWidth === el.clientWidth));
  await viewer.locator(".close").tap();
  await page.locator("#theme").tap();
  await page.waitForFunction(() => document.querySelector(".screen img").currentSrc.endsWith("/editor-zh.png"));
  await screen.press("Enter");
  assert.ok((await viewer.locator("img").getAttribute("src")).endsWith("/editor-zh.png"));
  await page.keyboard.press("Escape");
  assert.ok(await screen.evaluate(el => el === document.activeElement));
  await page.locator("#theme").tap();

  await page.locator(".demo .scrub").evaluate(n => n.scrollIntoView({block:"center"}));
  const start = await page.evaluate(() => scrollY);
  const cdp = await page.context().newCDPSession(page);
  const box = await page.locator(".demo input[type=range]").boundingBox();
  const x = box.x + box.width / 2, y = box.y + box.height / 2;
  for (let dy = 0; dy <= 150; dy += 15) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: dy ? "touchMove" : "touchStart", touchPoints:[{x, y:y+dy}],
    });
  }
  await cdp.send("Input.dispatchTouchEvent", {type:"touchEnd",touchPoints:[]});
  await page.waitForFunction(initial => scrollY < initial - 20, start);
  await cdp.detach();
  await page.locator("#open-nav").tap();
  await page.locator('#mobile [href$="review/"]').tap();
  await page.waitForURL(root+"zh/review/");
  await page.locator(".contents summary").tap();
  await page.locator('.contents [href="#checks"]').tap();
  await page.waitForURL(root+"zh/review/#checks");
  assert.equal(await page.locator(".contents").getAttribute("open"),null);
  await page.setViewportSize({width:1366,height:820});
  await page.locator('.toc a[href="#protect"]').click();
  await page.locator("#language").click();
  await page.waitForURL(root+"en/review/#protect");
  assert.ok(await page.locator("#protect").evaluate(h => h.getBoundingClientRect().top >= 66));
  await page.locator("#theme").click();
  await page.reload();
  assert.equal(await page.locator("#theme").getAttribute("aria-pressed"),"true");
  await page.keyboard.press("Meta+k");
  await page.locator("#search input").fill("doesnotexist9292");
  assert.equal(await page.locator("#results a").count(),0);
  await page.locator("#suggestions button").first().click();
  assert.equal(await page.locator("#search input").inputValue(),"captions");
  assert.ok(await page.locator("#results a").count() > 0);
  await page.locator("#results a").nth(1).hover();
  assert.equal(await page.locator('#results [aria-selected=true]').getAttribute("id"), "hit-1");
  await page.locator("#search input").fill("timeline");
  await page.keyboard.press("ArrowDown");
  const selected = await page.locator('#results [aria-selected=true]').evaluate(a=>a.href);
  await page.keyboard.press("Enter");
  await page.waitForURL(selected);
  await page.goto(root+"zh/");
  await page.keyboard.press("/");
  await page.locator("#search input").fill("推理强度");
  await page.keyboard.press("Enter");
  await page.waitForURL(root+"zh/agents/#model");
  await page.locator(".code button").first().click();
  const text = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(text, (await page.locator("pre code").first().textContent()).trimEnd());
  await page.goto(root+"en/commands/");
  const search = page.locator("#search input");
  await page.locator("#open-search").click();
  await search.fill("unmatched9292");
  await search.press("Escape");
  assert.equal(await page.locator("#search").isVisible(), false);
  assert.equal(await page.evaluate(() => document.activeElement.id), "open-search");
  await page.locator("#tools").evaluate(h => h.scrollIntoView());
  await page.waitForSelector('#language[href$="#tools"]');
  await page.locator("#language").click();
  await page.waitForURL(root+"zh/commands/#tools");
  const cases = [["framx check","check"],["diff_video","diff"],["framx doctor","doctor"],["fix_words","fix-words"]];
  for (const [q, name] of cases) {
    await page.keyboard.press("/");
    await search.fill(q);
    const selected = page.locator("#results [aria-selected=true]");
    assert.equal(await selected.locator("code").textContent(), "framx "+name);
    assert.equal(await selected.locator("small").textContent(), await page.locator("#cmd-"+name+" td:last-child").textContent());
    await search.press("Enter");
    await page.waitForURL("**/commands/#cmd-"+name);
    await page.waitForFunction(() => {
      const row = document.querySelector("tr:target");
      return row && row.getBoundingClientRect().top >= row.closest("table").tHead.getBoundingClientRect().bottom-1;
    });
    const lang = await page.locator("#language").getAttribute("hreflang");
    await page.locator("#language").click();
    await page.waitForURL(root+lang+"/commands/#cmd-"+name);
    await page.setViewportSize({width:320,height:620});
  }
  await page.goto(root+"en/quickstart/#chat");
  await page.locator(".ask button").first().click();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), await page.locator(".ask p").first().textContent());
  await page.goto(root);
  await page.waitForURL(root+"en/");
  await page.keyboard.press("Control+k");
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#search").isVisible(),false);
  assert.deepEqual(errors, []);
  console.log("Navigation, theme, language, keyboard search, clipboard, screenshots, requests and the revision demo passed.");
}

(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const browser = await chromium.launch({channel:"chrome"});
  try { await test(browser, "http://127.0.0.1:"+server.address().port); }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode=1; }).finally(() => server.close());
