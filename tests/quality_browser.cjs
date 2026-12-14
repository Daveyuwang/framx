// Build a tiny ballot from two neutral moving test patterns. No live trials or real votes.
const {chromium} = require("playwright");
const {execFileSync} = require("node:child_process");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const path = require("node:path");
const os = require("node:os");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(),"framx-vote-"));
const file = path.join(tmp,"blind.html");
(async () => {
  execFileSync("python",["-c",`
import base64, sys
from eval.quality.ballot import Path, build, BRIEFS, digest, write_page
from eval.quality.models import save
from eval.quality.screen import _ff
root=Path(sys.argv[1])
out=root/"exports"
out.mkdir()
checks={}
for case in BRIEFS:
 for arm in ("base","full"):
  key=f"{case}-{arm}"
  if case!="01":
   checks[key]=dict(failure="fixture")
   continue
  p=out/(key+".mp4")
  _ff("-f","lavfi","-i","testsrc2=duration=6:size=320x180:rate=24","-an","-c:v","libx264",p)
  checks[key]=dict(failure="",sha256=digest(p.read_bytes()))
save(root/"checks.json",checks)
assert build(root,root/"blind.html",seed=9)==1
_ff("-f","lavfi","-i","testsrc2=duration=1:size=180x320:rate=24","-f","lavfi","-i","anullsrc=d=1",
    "-c:v","libx264","-c:a","aac",root/"sample.mp4")
write_page(root/"sound.html", dict(seed=3,arms=["bare","framx"],reversed=[1],sound=True,excluded=0,
           rows=[dict(case="01",brief="Assembly test",reels=["sample.mp4","sample.mp4"])]))
demo="data:video/mp4;base64,"+base64.b64encode((root/"sample.mp4").read_bytes()).decode()
write_page(root/"preview.html", dict(review=True,preview=True,arms=["original","reviewed"],reversed=[0,0],
           rows=[dict(case=k,brief=k,shape="tall",reels=[demo,demo]) for k in ("One","Two")]))
`,tmp]);
  // Keep audio tracks enabled with a clock even on headless Macs without an output device.
  const browser = await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  const errors=[];
  try {
    for(const width of [390,1440]){
      const ctx=await browser.newContext({viewport:{width,height:width===390?844:960}, colorScheme:width===390?"light":"dark", reducedMotion:"reduce", offline:true});
      const p=await ctx.newPage();
      p.on("pageerror",e=>errors.push(e.message));
      p.on("request",r=>{if(/^https?:/.test(r.url()))errors.push("network request")});
      p.setDefaultTimeout(12000);
      await p.goto(pathToFileURL(file).href);
      assert.ok(await p.locator("#a").isDisabled());
      assert.ok(await p.locator("#result").isHidden());
      assert.ok(await p.evaluate(()=>document.body.scrollWidth<=innerWidth));
      await p.locator("#play").click();
      await p.waitForFunction(()=>document.querySelector("video").currentTime>.25);
      await p.locator("#play").click();
      assert.ok(await p.evaluate(()=>[...document.querySelectorAll("video")].every(v=>v.paused)));
      assert.ok(await p.locator("#next").isDisabled());
      if(process.env.FRAMX_TEST_CAPTURE)await p.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/ballot-"+width+".png",fullPage:true});
      await p.locator("#language").click();
      await p.locator("#play").click();
      await p.waitForFunction(()=>!document.getElementById("tie").disabled);
      assert.equal((await p.locator("video").evaluateAll(v=>v.every(x=>x.ended))),true);
      await p.locator("#a").click();
      await p.locator("#tie").click();
      await p.locator("#next").click();
      assert.ok(await p.locator("#result").isVisible());
      const download = p.waitForEvent("download");
      await p.locator("#save").click();
      const vote=await (await download).path();
      const data=JSON.parse(fs.readFileSync(vote));
      assert.equal(data.votes[0].preferred,"tie");
      assert.equal(data.votes[0].case,"01");
      assert.equal(data.votes.length,1);
      assert.equal(data.kind,"human");
      const tally=execFileSync("python",["-m","eval.quality.tally",vote,"--checks",path.join(tmp,"checks.json")]);
      assert.deepEqual(JSON.parse(tally).cases.primary["01"],{base:0,full:0,tie:1});
      await p.goto(pathToFileURL(path.join(tmp,"sound.html")).href);
      assert.equal(await p.locator("video:visible").count(),1);
      assert.equal(await p.locator("video:visible").evaluate(v=>v.muted),false);
      await p.locator("#play").click();
      await p.waitForFunction(()=>document.querySelector("video").ended);
      assert.ok(await p.locator("#a").isDisabled());
      await p.locator("#takes button").nth(1).click();
      assert.equal(await p.locator("video:visible").getAttribute("aria-label"),"B");
      await p.locator("#play").click();
      await p.waitForFunction(()=>!document.getElementById("a").disabled);
      await p.locator("#a").click();
      await p.locator("#next").click();
      assert.match(await p.locator("#totals").innerText(),/framx 0.4.0 1/);
      await p.goto(pathToFileURL(path.join(tmp,"preview.html")).href);
      assert.equal(await p.locator("#label").innerText(),"本地预览");
      assert.ok(await p.locator("#question").isHidden());
      assert.equal(await p.locator("[data-pick]:visible").count(),0);
      assert.ok(await p.locator("#back").isDisabled());
      await p.locator("#language").click();
      assert.match(await p.locator("#guide").innerText(),/Voting is disabled/);
      assert.deepEqual(await p.locator("figcaption").allTextContents(),["Original","Self-review"]);
      await p.locator("#play").click();
      await p.waitForFunction(()=>[...document.querySelectorAll("video")].every(v=>v.ended));
      await p.keyboard.press("1");
      await p.locator("#next").click();
      assert.equal(await p.locator("#brief").innerText(),"Two");
      assert.ok(await p.locator("#next").isDisabled());
      assert.ok(await p.locator("#result").isHidden());
      await p.locator("#browse").selectOption("0");
      assert.equal(await p.locator("#brief").innerText(),"One");
      assert.ok(await p.evaluate(()=>document.body.scrollWidth<=innerWidth && !document.getElementById("save").onclick));
      await ctx.close();
    }
    assert.deepEqual(errors,[]);
    console.log("Offline ballot passed on mobile and desktop.");
  } finally { await browser.close(); }
})().catch(err=>{console.error(err); process.exitCode=1;}).finally(()=>fs.rmSync(tmp,{recursive:true,force:true}));
