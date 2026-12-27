// All requests go through the real HTTP server. Count decoded frames outside the application.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { server, request } = require("./studio_fixture.cjs");

async function drag(page, target, dx, touch) {
  await target.scrollIntoViewIfNeeded();
  const r = await target.boundingBox();
  const x = r.x + r.width / 2, y = r.y + r.height / 2;
  assert.ok(await target.evaluate(el=>{
    const b=el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2));
  }),"Edge obscured: "+target);
  if (touch) {
    const session = await page.context().newCDPSession(page);
    const finger = (type, move) => session.send("Input.dispatchTouchEvent",{
      type, touchPoints:type==="touchEnd" ? [] : [{ x:x+move, y }] });
    await finger("touchStart",0);
    await finger("touchMove",dx / 2);
    await finger("touchMove",dx);
    await page.locator(".trim-tip").waitFor();
    await finger("touchEnd");
    await session.detach();
  } else {
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x+dx,y,{steps:6});
    await page.locator(".trim-tip").waitFor();
    await page.mouse.up();
  }
  await page.locator(".trim-tip").waitFor({state:"hidden"});
}
async function workflow(browser,width,colorScheme,zh) {
  const phone = width === 390;
  const context = await browser.newContext({ viewport:{width,height:900},colorScheme,hasTouch:phone,isMobile:phone,locale:zh?"zh-CN":"en-US",reducedMotion:"reduce" });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror",err=>errors.push(err.message));
  const {url}=await request("short-" + width + "-" + colorScheme + (zh?"-zh":""));
  const video=page.locator(".clip.v");
  const button=(english,chinese)=>page.getByRole("button",{name:zh?chinese:english,exact:true});
  const undo = button("Undo","撤销");
  const lane=page.locator(".lane").first();
  const handle=(selector, edge)=>page.locator(selector).first().locator('[data-edge="'+edge+'"]');
  const save=button("Save and render","保存并渲染");
  const act=async loc=>phone ? loc.tap() : loc.click();
  await page.goto(url);
  await video.first().waitFor();
  assert.equal(await video.count(),2);
  assert.ok(await undo.isDisabled());
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const ticks = page.locator(".ruler span:visible");
  assert.ok(await ticks.evaluateAll(labels=>labels.length>1 && labels.every(label=>
    label.offsetTop + label.offsetHeight <= label.parentElement.clientHeight)), "Time and unit stay on one line");
  const format = page.locator('[data-sec="format"] .sec-value');
  assert.ok((await format.textContent()).includes(zh ? "跟随, 留边" : "Follow, bars"));
  const capture=async name=>{
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+
      "/"+name+"-"+width+"-"+colorScheme+(zh?"-zh":"")+".png",fullPage:true});
  };
  const px=(await lane.boundingBox()).width/6.12;
  const trim=async()=>drag(page,handle(".clip.v","end"),-px*.5,phone);
  await capture("start");
  await act(button("Snap","吸附")); // exact frame clamp is tested separately from the beat magnet
  let resume;
  const holdSource = width === 900 && colorScheme === "dark";
  if (holdSource) {
    await page.waitForFunction(()=>document.querySelector(".screen > video").readyState >= 2);
    const pending = new Promise(resolve=>resume=resolve);
    await page.route("**/api/source/*",async route=>{
      await pending;
      await route.continue();
    });
  }
  await trim();
  assert.ok(await save.isEnabled());
  if (holdSource) {
    try {
      await page.locator(".draft-source").first().waitFor({state:"attached"});
      assert.ok(await page.locator(".screen > video").isVisible());
      assert.ok(await page.locator(".draft-picture").isHidden());
    } finally { resume(); }
  }
  await page.locator(".draft-source:visible").first().waitFor();
  assert.ok(await page.locator(".screen > video").isHidden());
  await capture("trim");
  await act(undo);
  assert.ok(await undo.isDisabled() && await save.isDisabled());
  await act(button("Redo","重做"));
  await act(undo);
  if(width===1440) {
    const start=handle(".clip.v","start");
    const b=await start.boundingBox();
    await page.mouse.move(b.x+b.width/2,b.y+b.height/2);
    await page.mouse.down();
    await page.mouse.move(b.x+80,b.y+10);
    await page.keyboard.press("Escape");
    await page.mouse.up();
    assert.ok(await undo.isDisabled());
    await video.first().press("Period");
    assert.ok(await save.isEnabled());
    await act(undo);
    for(const [track,edge] of [[".clip.t","start"],[".clip.subtitle","end"],[".clip.m","start"]]){
      await drag(page,handle(track,edge),px*.25,false);
      assert.ok(await save.isEnabled(),track);
      await act(undo);
      await drag(page,page.locator(track).first(),px*.25,false);
      assert.ok(await save.isEnabled(),track);
      await act(undo);
    }
    for(const track of [".clip.v",".clip.t",".clip.subtitle",".clip.m"]){
      const items=page.locator(track), count=await items.count();
      await items.first().focus();
      await page.keyboard.press("Delete");
      assert.equal(await items.count(),count-1,track);
      if(count>1) assert.ok(await items.first().evaluate(el=>el===document.activeElement),"The item in its place has the focus");
      await page.keyboard.press("Meta+z");
      assert.equal(await items.count(),count,track);
      if(count>1) assert.ok(await items.first().evaluate(el=>el===document.activeElement),"Undo leaves the focus on the timeline");
    }
    const shape=page.getByLabel(zh?"画幅":"Shape",{exact:true}), first=await shape.inputValue();
    await page.locator('[data-sec="format"] summary').focus();
    await page.keyboard.press("Space"); // on a heading it opens the section and does not play
    await page.waitForFunction(()=>JSON.parse(localStorage.getItem("framx.inspector"))?.format);
    await page.keyboard.press("Tab");
    await shape.selectOption("1080x1080");
    assert.ok(await shape.evaluate(el=>el===document.activeElement),"The shape menu keeps the focus");
    await page.keyboard.press("Meta+z");
    assert.equal(await shape.inputValue(),first);
    // A clicked item goes too, also after a jump to the next cut. The next press leaves the rest alone.
    await video.nth(1).click();
    await page.locator(".transport button").last().click();
    for(const key of ["Backspace","Backspace"]) await page.keyboard.press(key);
    assert.equal(await video.count(),1);
    await act(undo);
    const before=await video.first().getAttribute("aria-label");
    await drag(page,video.first(),px*3,false);
    assert.notEqual(await video.first().getAttribute("aria-label"),before);
    await act(undo);
    assert.equal(await video.first().getAttribute("aria-label"),before);
  }
  await trim();
  const steady=page.getByRole("checkbox",{name:zh?"画面防抖":"Stabilize clip",exact:true});
  await act(steady);
  assert.ok(await steady.isChecked());
  await act(undo);
  assert.ok(!await steady.isChecked());
  await act(steady);
  await capture("stabilize");
  const saved=page.waitForResponse(r=>r.url().endsWith("/save"));
  await act(save);
  const response=await saved;
  assert.ok(response.ok(),(await response.text()).slice(0,250));
  const result=await response.json();
  assert.equal(result.state.frames,132);
  assert.equal(result.state.clips[0].stabilize,true);
  assert.equal(result.state.clips[1].stabilize,undefined);
  assert.equal((await request("read")).frames,132);
  await save.waitFor();
  await page.reload();
  await video.first().waitFor();
  assert.ok(await steady.isChecked());
  await act(steady);
  assert.ok(await save.isEnabled());
  await act(undo);
  assert.equal(await video.count(),2);
  assert.equal(await page.locator("#total").innerText(),"0:05.5");
  if(width===1440 && !zh) {
    const smooth=page.getByRole("checkbox",{name:"Smooth motion",exact:true});
    await video.nth(1).click();
    assert.equal(await smooth.count(),0);
    await page.getByLabel("Speed of clip 2",{exact:true}).selectOption("0.5");
    await smooth.check();
    await act(undo);
    assert.ok(!await smooth.isChecked());
    await smooth.check();
    await capture("smooth");
    const slowed=page.waitForResponse(r=>r.url().endsWith("/save"),{timeout:60000}); // the first smooth shot of a size alone takes 10 s
    await page.keyboard.press("Meta+s");
    assert.deepEqual((await (await slowed).json()).state.clips.map(c=>c.smooth),[undefined,true]);
    assert.equal((await request("read")).frames,204);
    await page.getByText(zh?"已渲染":"Rendered").first().waitFor();
    assert.ok(await smooth.isChecked()); // the second shot is still selected
  }
  assert.deepEqual(errors,[]);
  console.log(width,colorScheme,"one undo, 132 decoded frames, reload");
  await context.close();
}

// How many seconds of drawn sound each shot has.
const soundOf=p=>p.locator('[data-lane="A1"] .clip').evaluateAll((blocks,span)=>blocks.map(b=>{
  const drawn=b.querySelector(".wave")?.getBoundingClientRect().width || 0;
  return Math.round(drawn/b.parentElement.getBoundingClientRect().width*span*10)/10;
}),72*1.02);

async function fractionalCut(browser,num,den) {
  const fps = num/den;
  const {url}=await request(`step-${num}-${den}`);
  const p=await browser.newPage({locale:"en-US",reducedMotion:"reduce"});
  p.setDefaultTimeout(12000);
  await p.goto(url);
  const clips=p.locator(".clip.v");
  await clips.first().waitFor();
  await p.waitForFunction(()=>{
    const v=document.querySelector(".screen > video");
    return v.readyState>=2 && !v.seeking;
  });
  await p.evaluate(()=>document.activeElement.blur());
  const press=async (key,n)=>{ for(let i=0;i<n;i++) await p.keyboard.press(key); };
  const frames=(await request("read")).frames;
  const video=p.locator(".screen > video");
  await video.evaluate(v=>{
    const {get,set}=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,"currentTime");
    v.interrupted=0;
    Object.defineProperty(v,"currentTime",{get,configurable:true,set(t){
      if(this.seeking) this.interrupted++;
      set.call(this,t);
    }});
  });
  await press("ArrowRight",10);
  const position=await p.locator("#playhead").evaluate(e=>parseFloat(e.style.left));
  assert.equal(Math.round(position*.0102*frames), Math.floor(10*fps));
  await p.waitForFunction(()=>{
    const v=document.querySelector(".screen > video");
    return !v.seeking && v.readyState>=2 && Math.abs(v.currentTime-10)<.001;
  });
  assert.equal(await video.evaluate(v=>v.interrupted),0,"A new seek interrupted the previous one");
  await p.keyboard.press("s");
  assert.equal(await clips.count(),2);
  await press("ArrowLeft",6); // Now stepping through the live draft
  await press("Shift+ArrowRight",3);
  await press("Shift+ArrowLeft",2);
  await p.keyboard.press("s");
  assert.equal(await clips.count(),3);
  const saved=p.waitForResponse(r=>r.url().endsWith("/save"));
  await p.getByRole("button",{name:"Save and render",exact:true}).click();
  const {state}=await (await saved).json();
  assert.deepEqual(state.clips.map(c=>c.start_frame),[0,Math.floor(4*fps)+1,Math.floor(10*fps)]);
  assert.equal((await request("read")).frames,frames);
  console.log(num+"/"+den,"second and frame steps, saved cuts, decoded frames",frames);
  await p.close();
}

async function longCut(browser,zh,width,colorScheme) {
  const {url}=await request("long");
  const p=await browser.newPage({locale:zh?"zh-CN":"en-US",viewport:{width,height:900},colorScheme,reducedMotion:"reduce"});
  p.setDefaultTimeout(10000);
  await p.goto(url);
  await p.locator(".clip.v").first().waitFor();
  const scroller=p.locator(".tl-scroll");
  const ruler=p.locator(".ruler");
  const initial=Number(await ruler.getAttribute("data-step"));
  await ruler.dispatchEvent("wheel",{deltaY:-500,ctrlKey:true,clientX:width/2,bubbles:true,cancelable:true});
  assert.ok(Number(await ruler.getAttribute("data-step"))<initial);
  const slider=p.getByLabel(zh?"时间轴缩放":"Timeline zoom");
  await slider.fill("4");
  if(width===390) {
    // With 322 usable pixels, 16× has room for seconds and 32× for half-seconds.
    assert.equal(await ruler.getAttribute("data-step"),"1");
    await slider.fill("5");
  }
  assert.equal(await ruler.getAttribute("data-step"),"0.5");
  assert.deepEqual(await soundOf(p),Array(6).fill(12));
  const seen=()=>scroller.evaluate(n=>{
    const x=document.querySelector("#playhead").offsetLeft-n.scrollLeft;
    return x>=0 && x<=n.clientWidth;
  });
  await p.evaluate(()=>document.activeElement.blur());
  for(const [key,times] of [["]",4],["ArrowLeft",20],["ArrowRight",15]]) {
    for(let k=0;k<times;k++) await p.keyboard.press(key);
    assert.ok(await seen(),"The timeline comes along with "+key);
  }
  await scroller.evaluate(n=>n.scrollLeft=n.scrollWidth*.5);
  const b=await ruler.boundingBox();
  const t=38.5;
  const seekX=b.x+(t / (72*1.02))*b.width;
  assert.ok(seekX>0 && seekX<width);
  await p.mouse.click(seekX,b.y+10);
  await p.waitForFunction(()=>Math.abs(document.querySelector(".screen video").currentTime-38.5)<.02);
  await p.keyboard.press("s");
  const items=p.locator(".clip.v");
  assert.equal(await items.count(),7);
  assert.deepEqual(await soundOf(p),[12,12,12,2.5,9.5,12,12],"Each piece keeps its part of the waveform");
  const splitWidth=(await items.nth(3).boundingBox()).width;
  assert.ok(Math.abs((splitWidth+2)*72*1.02/b.width-2.5)<.01);
  await p.keyboard.press("Meta+z");
  assert.equal(await items.count(),6);
  // Undo takes away the part that the playhead stands on.
  for(const key of ["]","]","ArrowRight","s"]) await p.keyboard.press(key);
  assert.equal(await items.count(),7);
  await p.keyboard.press("Meta+z");
  assert.equal(await items.count(),6);
  await p.getByRole("button",{name:zh?"适应时间轴":"Fit timeline"}).click();
  assert.ok(await scroller.evaluate(n=>n.scrollLeft===0 && n.scrollWidth<=n.clientWidth+1));
  console.log(zh?"zh":"en",width,colorScheme,"72 seconds, wheel, zoom, scrub, split, undo, fit");
  await p.close();
}

// An hour reads in minutes and seconds, like the transport, and zooms in until single frames can be told apart.
async function hourCut(browser,zh,width,colorScheme) {
  const {url}=await request("hour");
  const p=await browser.newPage({locale:zh?"zh-CN":"en-US",viewport:{width,height:900},colorScheme,reducedMotion:"reduce"});
  p.setDefaultTimeout(10000);
  await p.goto(url);
  await p.locator(".clip.v").first().waitFor();
  const labels=p.locator(".ruler span:not(.seek-marker)");
  const whole=await labels.allTextContents();
  assert.ok(whole[0]==="0:00" && whole.includes("40:00") && whole.includes("1:00:00"),whole.join(" "));
  await p.getByLabel(zh?"时间轴缩放":"Timeline zoom").press("End");
  assert.ok((await p.locator(".lane").first().boundingBox()).width/(3660*1.02)>225,"A second is not wide enough to tell frames apart");
  await p.locator(".tl-scroll").evaluate(n=>{n.scrollLeft=n.scrollWidth/2;});
  await labels.filter({hasText:/^31:07$/}).click();
  assert.ok(await labels.count()<120,"Labels far outside the view were drawn");
  await p.waitForFunction(()=>Math.abs(document.querySelector(".screen video").currentTime-(31*60+7))<.02);
  await p.locator(".transport .num").first().filter({hasText:/^31:07\.0$/}).waitFor();
  const card=p.locator(".clip.v.card"), save=p.getByRole("button",{name:zh?"保存并渲染":"Save and render",exact:true});
  assert.ok(await p.evaluate(()=>{ // Behind a dialog the browser does not save the page either.
    const dialog=document.body.appendChild(document.createElement("dialog")), key=new KeyboardEvent("keydown",{key:"s",metaKey:true,bubbles:true,cancelable:true});
    dialog.showModal(); dialog.dispatchEvent(key); dialog.remove();
    return key.defaultPrevented;
  }));
  assert.ok(await save.isDisabled());
  await card.focus();
  await p.keyboard.press("Delete");
  await card.waitFor({state:"detached"});
  assert.ok(await save.isEnabled());
  await p.getByRole("button",{name:zh?"撤销":"Undo",exact:true}).click();
  await card.waitFor();
  console.log(zh?"zh":"en",width,colorScheme,"an hour, labels, single frames, seek");
  await p.close();
}
(async () => {
  const browser=await chromium.launch({channel:"chrome",args:["--disable-audio-output"]});
  try {
    for(const [num,den] of [[599,25],[24000,1001],[30000,1001],[60000,1001]]) await fractionalCut(browser,num,den);
    for(const zh of [true,false]) {
      for(const width of [1440,390,900]) for(const theme of ["dark","light"]) {
        await workflow(browser,width,theme,zh);
        await longCut(browser,zh,width,theme);
      }
      await hourCut(browser,zh,zh?390:1440,zh?"light":"dark");
    }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.stdin.end());
