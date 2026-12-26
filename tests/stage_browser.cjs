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
async function lowerThird(browser) {
  const page = await browser.newPage({viewport:{width:1440,height:900},locale:"en-US",reducedMotion:"reduce"});
  page.setDefaultTimeout(9000);
  try {
    const {url} = await request("plate");
    await page.goto(url);
    const title = page.locator('.stage-layer[data-kind="title"]');
    await title.click();
    const field = page.locator('textarea[data-field="overlay"]');
    assert.equal(await field.inputValue(),"Maya Chen\nProducer");
    await field.fill("Maya Chen\nSenior researcher, Pacific Marine Institute");
    await page.locator(".composed [data-kind=title]").waitFor();
    assert.ok(await title.evaluate(n => n.offsetWidth < .9*n.parentElement.clientWidth));
    const text = "Maya Chen\nField producer";
    await field.fill(text);
    const rows = page.locator('.composed [data-kind="title"] .layer-content span');
    await rows.last().waitFor();
    assert.deepEqual(await rows.allTextContents(),text.split("\n"));
    const [name,role] = await rows.evaluateAll(items=>items.map(item=>{
      const {fontWeight,fontSize} = getComputedStyle(item);
      return [+fontWeight,parseFloat(fontSize),item.getBoundingClientRect().y];
    }));
    assert.ok(name[0]>role[0] && name[1]>role[1] && name[2]<role[2]);
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/lower-third.png"});
    const saved = page.waitForResponse(r=>r.url().endsWith("/save"));
    await page.getByRole("button",{name:"Save and render",exact:true}).click();
    assert.ok((await saved).ok());
    const disk = await request("edit");
    assert.equal(disk.title.text,text);
    assert.equal(disk.title.style,"lower-third");
    await page.reload();
    await title.click();
    assert.equal(await field.inputValue(),text);
  } finally { await page.close(); }
}
async function workflow(browser,width,colorScheme,zh) {
  const mobile=width===390;
  const context=await browser.newContext({viewport:{width,height:900},colorScheme,hasTouch:mobile,isMobile:mobile,
    reducedMotion:"reduce",locale:zh?"zh-CN":"en-US"});
  const page=await context.newPage();
  page.setDefaultTimeout(6500);
  const log=[], errors=[];
  page.on("pageerror",e=>{errors.push(e.message);console.error(e.stack);});
  page.on("request",r=>{if(r.method()==="POST")log.push(r.url().split("/").pop());});
  const name="stage-"+width+"-"+colorScheme+(zh?"-zh":"");
  const {url}=await request(name);
  const capture=async label=>{
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.FRAMX_TEST_CAPTURE) await page.screenshot({path:process.env.FRAMX_TEST_CAPTURE+"/"+name+"-"+label+".png",fullPage:true});
  };
  const act=loc=>mobile ? loc.tap() : loc.click();
  const button=(english,chinese)=>page.getByRole("button",{name:zh?chinese:english,exact:true});
  const title=page.locator('.stage-layer[data-kind=title]');
  const logo=page.locator('.stage-layer[data-kind=picture]');
  const line=page.locator('.stage-layer[data-kind=subtitle]');
  const save=button("Save and render","保存并渲染"),undo=button("Undo","撤销");
  const labels={"Title X":"标题 X","Title Y":"标题 Y","Title size":"标题大小","Picture X":"图片 X",
    "Picture Width":"图片 宽","Subtitle bottom":"字幕底部"};
  const metric=name=>page.getByLabel(zh?labels[name]+"（百分比）":name+" percent",{exact:true}).first();
  const guide=page.getByLabel(zh?"安全区":"Safe area",{exact:true});
  const content=page.locator(".stage-plane");
  const st=page.locator(".clip.subtitle").first();
  const waitSource=()=>page.waitForFunction(()=> {
    const v=document.querySelector(".screen.live .draft-shot:not([hidden]) video.draft-source");
    return v && !v.seeking && v.readyState>=2 && Math.abs(v.currentTime-2)<.04;
  });
  try {
    await page.goto(url);
    await st.waitFor();
    let release;
    if (width===900 && colorScheme==="dark") {
      const pending = new Promise(resolve=>release=resolve);
      await page.route("**/api/source/*",async route=>{
        await pending;
        await route.continue();
      });
    }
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
    const text=page.getByLabel(zh?"字幕文字":"Subtitle text",{exact:true});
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
    if (release) {
      assert.ok(await page.locator(".screen > video").isVisible());
      assert.ok(await line.isVisible());
      await capture("loading");
      release();
    }
    await waitSource();
    assert.deepEqual(log.slice(requests).filter(name=>name !== "draft"),[]); // it only stores the change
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
    await act(button("Redo","重做"));
    assert.equal(Number(await metric("Title X").inputValue()),x);
    const place = i => page.locator(`[data-overlay="${i}"] .layer-position select`);
    assert.equal(await place(0).inputValue(),"");
    await place(0).selectOption("center");
    assert.equal(await place(0).evaluate(n=>n===document.activeElement),true);
    assert.equal(Number(await metric("Title Y").inputValue()),50);
    assert.equal(await title.evaluate(n=>n.style.top),"50%");
    await metric("Title X").fill(String(x));
    assert.equal(await metric("Title X").evaluate(n=>n===document.activeElement),true);
    assert.equal(await place(0).inputValue(),"");
    await metric("Title Y").fill("28");
    assert.equal(await title.evaluate(n=>n.style.top),"28%");
    await drag(page,title.locator('[data-corner=se]'),w*.035,h*.015,mobile);
    const size=Number(await metric("Title size").inputValue());
    assert.ok(size>9 && size<20,"resize "+size);
    const look=page.locator('[data-overlay="0"]'), drawn=k=>title.locator(".layer-content").evaluate((n,k)=>getComputedStyle(n)[k],k);
    const boxed=look.getByLabel(zh?"加底框":"On a box",{exact:true}), bold=look.getByLabel(zh?"加粗":"Bold",{exact:true});
    await look.getByLabel(zh?"颜色":"Colour",{exact:true}).fill("#ffd60a");
    assert.equal(await drawn("color"),"rgb(255, 219, 6)");  // as Chrome shows this colour in a movie on a Mac
    assert.notEqual(await drawn("backgroundColor"),"rgba(0, 0, 0, 0)");
    await boxed.uncheck();
    assert.equal(await drawn("backgroundColor"),"rgba(0, 0, 0, 0)");
    await bold.uncheck();
    assert.equal(await drawn("fontWeight"),"400");
    await act(undo);
    assert.equal(await drawn("fontWeight"),"700","undo redraws the picture");
    assert.ok(await bold.isChecked() && !await boxed.isChecked());
    await bold.press("Space");
    assert.equal(await bold.evaluate(n=>n===document.activeElement),true);
    await drag(page,logo,w*.32,h*.02,mobile);
    assert.equal(await place(1).inputValue(),"");
    const row=page.locator('[data-overlay="1"] .layer-times');
    assert.ok(await row.evaluate(n=>n.scrollWidth<=n.clientWidth+1));
    assert.equal(await row.locator("select").last().locator("option:checked").textContent(),zh?"正常":"Normal");
    const left=Number(await metric("Picture X").inputValue());
    assert.ok(left>38 && left<46,"logo movement "+left);
    await drag(page,logo.locator('[data-corner=se]'),w*.06,h*.04,mobile);
    assert.ok(Number(await metric("Picture Width").inputValue())>29);
    await drag(page,line,0,-h*.07,mobile);
    const bottom=Number(await metric("Subtitle bottom").inputValue());
    assert.ok(bottom<70 && bottom>61,"subtitle bottom "+bottom);
    // B-roll over the whole frame stays under the words, also while it is selected.
    const roll=page.locator(".clip.t",{hasText:"mono.mp4"});
    await act(roll);
    await page.locator(".stage-layer[data-kind=picture].active video").waitFor();
    await line.scrollIntoViewIfNeeded();
    assert.ok(await line.evaluate(n=>{
      const r=n.getBoundingClientRect();
      return n.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
    }),"B-roll covers the subtitles");
    await capture("roll");
    await act(st);
    await waitSource();
    await text.fill("Turn it up.");
    await capture("compose");
    assert.ok(await content.evaluate(n=>n.getBoundingClientRect().top>=0),"typing hid the picture");
    await act(button("Crop on canvas","在画布上裁切"));
    const box=page.locator('.stage-layer[data-kind=crop]');
    await box.waitFor();
    const cr=await box.boundingBox();
    await drag(page,box,cr.width*.2,0,mobile);
    await act(button("Finish crop","完成裁切"));
    await waitSource();
    await guide.selectOption("none");
    await act(button("Play","播放"));
    await page.waitForFunction(()=> {
      const music=document.querySelector(".draft-picture audio"), video=document.querySelector("video.draft-source");
      return music && video && !music.paused && !video.paused && !music.muted && video.muted &&
        Math.abs(music.currentTime-video.currentTime+.5)<.15;
    });
    await act(button("Pause","暂停"));
    assert.deepEqual([...new Set(log.slice(requests))],["draft"]); // the changes are stored, nothing is rendered
    const response=page.waitForResponse(r=>r.url().endsWith("/save"));
    await act(save);
    const res=await response;
    assert.ok(res.ok(),(await res.text()).slice(0,400));
    const result=(await res.json()).state;
    assert.equal(result.frames,144);
    const disk=await request("edit");
    assert.deepEqual(disk.title.position,[x/100,.28].map(v=>+v.toFixed(3)));
    assert.ok(Math.abs(disk.title.size*100-size)<.01);
    assert.deepEqual([disk.title.color,disk.title.background,disk.title.bold],["#FFD60A","none",false]);
    assert.ok(Math.abs(disk.logo.box[0]*100-left)<.01);
    assert.ok(Math.abs(disk.style.position*100-bottom)<.01);
    assert.equal(disk.subtitle.text,"Turn it up.");
    assert.equal(disk.title.text,"Light"); // Also the English name of the light theme.
    assert.ok(disk.camera.from[0]>.5);
    await save.waitFor();
    const card=page.locator(".changes"), lines=await card.locator(".edit-lines li").allTextContents();
    const has=(...parts)=>assert.ok(lines.some(line=>parts.every(part=>line.includes(part))),parts+" missing in "+lines.join("; "));
    has(zh?"叠加 1":"Overlay 1",zh?"位置":"position");
    has(zh?"叠加 2":"Overlay 2",zh?"位置":"position");
    has(zh?"字幕 1":"Subtitles 1","Turn it up.");
    await card.scrollIntoViewIfNeeded();
    await capture("changes");
    await page.reload();
    await act(st);
    await title.waitFor();
    assert.equal(await title.evaluate(n=>n.style.top),"28%");
    assert.equal(await text.inputValue(),"Turn it up.");
    assert.ok(await save.isDisabled());
    await capture("saved");
    const versions=page.locator('[data-sec="versions"]'), now=versions.locator('[data-save="now"]');
    await act(versions.locator("summary").first());
    await act(now.locator(".saves summary"));
    await now.getByText("#FFD60A",{exact:true}).waitFor();
    const listed=await now.locator(".saves").innerText();
    assert.match(listed,zh?/字幕 1 文字\s+One dial\.\s+Turn it up\./:/Subtitles 1 text\s+One dial\.\s+Turn it up\./);
    assert.match(listed,zh?/镜头 1 运镜\s+无\s+固定画面, \d+%, 50%\s/:/Shot 1 camera move\s+None\s+Fixed frame, \d+%, 50%\s/);
    assert.equal(await versions.locator('[data-save="v1"] .saves').count(),0);
    await capture("versions");
    // Reuse the live player to annotate an exact location. Only the explicit handoff shares it.
    await act(button("Add frame note","添加画面批注"));
    const frame=button("Mark a point on the frame","标记画面中的位置");
    await act(frame);
    const note=page.getByRole("textbox",{name:zh?"画面批注":"Frame note",exact:true});
    await note.fill("Light {0}");
    await capture("note");
    await act(button("Attach note","添加批注"));
    await act(button("Remove frame note 1","移除画面批注 1"));
    if(width===1440 && zh && colorScheme==="dark") {
      await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{value:{writeText:async v=>{window.copied=v;}}}));
      await page.locator(".composer textarea").fill("Keep the title {0}");
      await button("Protect parts of the edit","保护部分剪辑").click();
      await page.getByLabel("保留混音").check();
      await page.getByLabel("允许剪短").check();
      await page.keyboard.press("Escape");
      await page.getByText("保留混音，允许剪短",{exact:true}).waitFor();
      await button("Copy for agent","复制给智能体").click();
      const prompt=await page.evaluate(()=>window.copied);
      assert.match(prompt,/Keep the title \{0\}/);
      assert.match(prompt,/"track":\s*"mix"/);
      assert.match(prompt,/"scope":\s*"retained"/);
    }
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
    await lowerThird(browser);
    for(const zh of [true,false]) for(const width of [1440,390,900])
      for(const scheme of ["dark","light"]) await workflow(browser,width,scheme,zh);
  } finally { await browser.close(); }
})().catch(err=>{ console.error(err); process.exitCode=1; }).finally(()=>server.stdin.end());
