// Real source ranges, direct manipulation and an independent read of the saved edit.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { server, request } = require("./studio_fixture.cjs");

async function drag(page, target, dx, dy, touch) {
  await target.scrollIntoViewIfNeeded();
  const r=await target.boundingBox();
  const x=r.x+r.width/2, y=r.y+r.height/2;
  assert.ok(await target.evaluate(n=>{
    const a=n.getBoundingClientRect();
    return n.contains(document.elementFromPoint(a.left+a.width/2,a.top+a.height/2));
  }),"Layer control obscured: "+target);
  if(touch) {
    const cdp=await page.context().newCDPSession(page);
    const finger=(type,f)=>cdp.send("Input.dispatchTouchEvent",{
      type,touchPoints:type==="touchEnd"?[]:[{x:x+f*dx,y:y+f*dy}]});
    await finger("touchStart",0);
    await finger("touchMove",.5);
    await finger("touchMove",1);
    await finger("touchEnd");
    await cdp.detach();
  } else {
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x+dx,y+dy,{steps:5});
    await page.mouse.up();
  }
}
async function workflow(browser,width,colorScheme) {
  const mobile=width===390;
  const context=await browser.newContext({viewport:{width,height:900},colorScheme,hasTouch:mobile,isMobile:mobile,
    reducedMotion:"reduce",locale:"en-US"});
  const page=await context.newPage();
  page.setDefaultTimeout(6500);
  const log=[], errors=[];
  page.on("pageerror",e=>{errors.push(e.message);console.error(e.stack);});
  page.on("request",r=>{if(r.method()==="POST")log.push(r.url().split("/").pop());});
  const name="stage-"+width+"-"+colorScheme;
  const {url}=await request(name);
  const capture=async label=>{
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+name+"-"+label+".png",fullPage:true});
  };
  const act=loc=>mobile ? loc.tap() : loc.click();
  const button=name=>page.getByRole("button",{name,exact:true});
  const title=page.locator('.stage-layer[data-kind=title]');
  const logo=page.locator('.stage-layer[data-kind=picture]');
  const line=page.locator('.stage-layer[data-kind=subtitle]');
  const save=button("Save and render"),undo=button("Undo");
  const metric=name=>page.getByLabel(name+" percent",{exact:true});
  const guide=page.getByLabel("Safe area",{exact:true});
  const content=page.locator(".stage-plane");
  const st=page.locator(".clip.subtitle").first();
  const waitSource=()=>page.waitForFunction(()=> {
    const v=document.querySelector(".screen.live video.draft-source:not([hidden])");
    return v && !v.seeking && v.readyState>=2 && Math.abs(v.currentTime-2)<.04;
  });
  try {
    await page.goto(url);
    await st.waitFor();
    await act(st);
    await page.waitForFunction(()=>document.querySelector(".screen > video").currentTime>=1);
    const {width:w,height:h}=await content.boundingBox();
    assert.ok(Math.abs(w/h-9/16)<.003);
    for(const g of ["social","shorts","titles","none"]) {
      await guide.selectOption(g);
      assert.equal(await page.locator(".safe-guides").isVisible(),g!=="none");
      assert.equal(await page.locator(".safe-guides").evaluate(n=>getComputedStyle(n).pointerEvents),"none");
    }
    await guide.selectOption("social");
    const text=page.getByLabel("Subtitle text",{exact:true});
    const requests=log.length;
    const latency=await text.evaluate(async n=>{
      const start=performance.now();
      n.value="Turn it up.";
      n.dispatchEvent(new InputEvent("input",{bubbles:true,inputType:"insertText",data:"Turn it up."}));
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const layer=document.querySelector(".composed [data-kind=subtitle] .layer-content");
      return {value:layer?.innerText,visible:layer && getComputedStyle(layer).visibility,ms:Math.ceil(performance.now()-start)};
    });
    assert.equal(latency.value,"Turn it up.");
    assert.equal(latency.visible,"visible");
    assert.ok(latency.ms<100,JSON.stringify(latency));
    await waitSource();
    assert.deepEqual(log.slice(requests),[]);
    await act(undo);
    assert.ok(await save.isDisabled());
    await drag(page,title,w*.11,h*.19,mobile);
    await waitSource();
    await capture("drag");
    const x=Number(await metric("Title X").inputValue());
    const y=Number(await metric("Title Y").inputValue());
    assert.ok(x>58 && x<64 && y>28 && y<34,"unexpected title "+[x,y]);
    await act(undo);
    assert.ok(await save.isDisabled(),"one gesture is one undo step");
    await act(button("Redo"));
    assert.equal(Number(await metric("Title X").inputValue()),x);
    await metric("Title Y").fill("28");
    assert.equal(await title.evaluate(n=>n.style.top),"28%");
    await drag(page,title.locator('[data-corner=se]'),w*.035,h*.015,mobile);
    const size=Number(await metric("Title size").inputValue());
    assert.ok(size>9 && size<20,"resize "+size);
    await drag(page,logo,w*.32,h*.02,mobile);
    const left=Number(await metric("Picture X").inputValue());
    assert.ok(left>38 && left<46,"logo movement "+left);
    await drag(page,logo.locator('[data-corner=se]'),w*.06,h*.04,mobile);
    assert.ok(Number(await metric("Picture Width").inputValue())>29);
    await drag(page,line,0,-h*.07,mobile);
    const bottom=Number(await metric("Subtitle bottom").inputValue());
    assert.ok(bottom<70 && bottom>61,"subtitle bottom "+bottom);
    await text.fill("Turn it up.");
    await capture("compose");
    assert.ok(await content.evaluate(n=>n.getBoundingClientRect().top>=0),"typing hid the picture");
    await act(button("Crop on canvas"));
    const box=page.locator('.stage-layer[data-kind=crop]');
    await box.waitFor();
    const cr=await box.boundingBox();
    await drag(page,box,cr.width*.2,0,mobile);
    await act(button("Finish crop"));
    await waitSource();
    await guide.selectOption("none");
    await act(button("Play"));
    await page.waitForFunction(()=> {
      const music=document.querySelector(".draft-picture audio"), video=document.querySelector("video.draft-source");
      return music && video && !music.paused && !video.paused && !music.muted && video.muted &&
        Math.abs(music.currentTime-video.currentTime+.5)<.15;
    });
    await act(button("Pause"));
    assert.deepEqual(log.slice(requests),[]);
    const response=page.waitForResponse(r=>r.url().endsWith("/save"));
    await act(save);
    const res=await response;
    assert.ok(res.ok(),(await res.text()).slice(0,400));
    const result=(await res.json()).state;
    assert.equal(result.frames,144);
    const disk=await request("edit");
    assert.deepEqual(disk.title.position,[x/100,.28].map(v=>+v.toFixed(3)));
    assert.ok(Math.abs(disk.title.size*100-size)<.01);
    assert.ok(Math.abs(disk.logo.box[0]*100-left)<.01);
    assert.ok(Math.abs(disk.style.position*100-bottom)<.01);
    assert.equal(disk.subtitle.text,"Turn it up.");
    assert.ok(disk.camera.from[0]>.5);
    await save.waitFor();
    await page.reload();
    await act(st);
    await title.waitFor();
    assert.equal(await title.evaluate(n=>n.style.top),"28%");
    assert.equal(await text.inputValue(),"Turn it up.");
    assert.ok(await save.isDisabled());
    await capture("saved");
    assert.deepEqual(errors,[]);
    console.log(name,"subtitle ms",latency.ms,"title",[x,28,size],"reopened");
    if(width===1440 && colorScheme==="dark") {
      const audit=await request("proof");
      console.log("checks",audit);
      assert.match(audit.check,/^READY/);
      assert.equal(audit.mix,"pass");
      assert.equal(audit.picture,true);
    }
  } catch(e) {
    await capture("error").catch(()=>{});
    console.error(name,log,await page.locator(".saved-chip").allTextContents());
    throw e;
  } finally { await context.close(); }
}

(async()=>{
  const browser=await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  try {
    for(const width of [1440,390,900]) for(const scheme of ["dark","light"]) await workflow(browser,width,scheme);
  } finally { await browser.close(); }
})().catch(err=>{ console.error(err); process.exitCode=1; }).finally(()=>server.stdin.end());
