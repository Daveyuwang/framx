// What Studio's player shows, from the saved movie or from the live draft, to compare the two.
const assert = require("node:assert/strict");

const unfold = n => { for (let d = n.closest("details"); d; d = d.parentElement.closest("details")) d.open = true; };

function same(live, movie, name = "live") {
  const off = movie.map((v,i)=>Math.abs(v-live[i])), apart = off.reduce((a,b)=>a+b)/off.length;
  const wrong = off.filter(v=>v>60).length/off.length*100; // something elsewhere, or of another size
  assert.ok(apart<8 && wrong<2,name+": the live picture is "+apart.toFixed(1)+" levels from the movie, and "+wrong.toFixed(2)+"% of it far off");
}

module.exports = page => {
  // On a busy Mac a video shows its new picture long after it has decoded it. Note for how long it shows an earlier one.
  page.addInitScript(()=>addEventListener("seeking",({target:v})=>{
    const showed = (_, {mediaTime}) => {
      const age = v.currentTime-mediaTime;
      if (v.seeking || age<-.001 || age>1/30) v.requestVideoFrameCallback(showed);
      else delete v.moved;
    };
    v.moved = performance.now();
    v.requestVideoFrameCallback(showed);
  },true));
  const plane = page.locator(".stage-plane");
  const drafted = () => page.waitForFunction(()=>document.querySelector(".saved-chip").textContent === "Live draft" && document.querySelector(".screen.live"));
  const picture = async name => { // the frame in 180 x 320 points
    await page.waitForFunction(()=>[...document.querySelectorAll(".draft-shot:not([hidden]) .draft-source, .screen > video")]
      .every(v=>v.complete || v.readyState>=2 && !v.seeking && !(performance.now()-v.moved<1000)));
    await page.waitForTimeout(100);
    const shot = await page.screenshot({clip:await plane.boundingBox(),...(process.env.FRAMX_TEST_CAPTURE ? {path:process.env.FRAMX_TEST_CAPTURE+"/"+name+".png"} : {})});
    return page.evaluate(async raw=>{
      const image = new Image();
      image.src = "data:image/png;base64,"+raw;
      await image.decode();
      const ctx = Object.assign(document.createElement("canvas"),{width:180,height:320}).getContext("2d");
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(image,0,0,180,320);
      return [...ctx.getImageData(0,0,180,320).data].filter((_,k)=>k%4 < 3);
    },shot.toString("base64"));
  };
  const change = async () => { // something that no picture shows
    const note = page.getByLabel("Note",{exact:true});
    await note.evaluate(unfold);
    await note.fill("Slower");
    await page.evaluate(()=>document.activeElement.blur());
    await drafted();
  };
  const follows = async name => { // the live picture two seconds on, beside the movie's
    for (let k=0; k<2; k++) await page.keyboard.press("ArrowRight");
    const movie = await picture(name+"-pushed");
    await change();
    same(await picture(name+"-pushed-live"),movie,name);
  };
  return { change, drafted, follows, picture, same, unfold };
};
