// Decode untrusted SVG drawings as a narrow graphics format. Never navigate to model output.
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const sha = bytes => createHash("sha256").update(bytes).digest("hex");
const encoder = execFileSync("python", ["-c","from framx.media import ffmpeg; print(ffmpeg())"], {encoding:"utf8"}).trim();
const [root, ...requested] = process.argv.slice(2);
const work = path.resolve(root, "art");
const delivery = path.resolve(root, "exports");

// This runs in a script-disabled, network-disabled page. Only allow local fragment references.
function decode(source) {
  if (typeof source !== "string" || source.length>100000 || /<!DOCTYPE|<!ENTITY|<\?xml-stylesheet/i.test(source))
    return "invalid document";
  const doc = new DOMParser().parseFromString(source, "image/svg+xml");
  const root = doc.documentElement;
  if (doc.querySelector("parsererror") || root.localName!=="svg") return "invalid XML";
  const allowed = new Set(("svg defs g path rect circle ellipse line polyline polygon symbol use clipPath mask " +
    "linearGradient radialGradient stop pattern marker title desc metadata animate animateTransform animateMotion mpath set " +
    "filter feGaussianBlur feOffset feMerge feMergeNode feColorMatrix feBlend feComposite feFlood feDropShadow " +
    "feComponentTransfer feFuncR feFuncG feFuncB feFuncA feTurbulence feDisplacementMap").split(" "));
  const elements = doc.querySelectorAll("*");
  if (elements.length>2500) return "too many elements";
  for (const n of elements) {
    if (n.namespaceURI!=="http://www.w3.org/2000/svg" || !allowed.has(n.localName)) return "unsupported element";
    for (const a of n.attributes) {
      const name = a.localName.toLowerCase();
      const value = a.value;
      if (/^(on|style$|base$|src$)/.test(name) || /\\|javascript:|data:|@import/i.test(value))
        return "active attribute";
      if (name==="attributename" && !/^(?:[a-z][a-z0-9-]*)$/i.test(value)) return "invalid target";
      if (name==="attributename" && /^(?:on|href|style|id$|src|xmlns)/i.test(value)) return "active target";
      if (name==="href" && !/^#[a-z0-9_:.-]+$/i.test(value)) return "external reference";
      if (/url\s*\(/i.test(value.replace(/url\(\s*['"]?#[\w:.-]+['"]?\s*\)/gi,""))) return "nonlocal paint";
    }
  }
  const scene = document.importNode(root, true);
  scene.setAttribute("width", "960");
  scene.setAttribute("height", "540");
  document.body.replaceChildren(scene);
  scene.pauseAnimations();
  scene.setCurrentTime(0);
  return "";
}

async function encode(page, target) {
  const ff = spawn(encoder, ["-loglevel","error","-nostdin","-y","-f","image2pipe","-framerate","24","-vcodec","png",
    "-i","-","-an","-c:v","libx264","-threads","2","-preset","medium","-crf","16","-pix_fmt","yuv420p",
    "-movflags","+faststart",target],{stdio:["pipe","ignore","inherit"]});
  const finished = once(ff,"close");
  ff.stdin.on("error", () => {});
  try {
    for (let i=0; i<144; i++) {
      await page.evaluate(t=>document.querySelector("svg").setCurrentTime(t), i/24);
      const frame = await page.screenshot({type:"png",timeout:8000});
      if (!ff.stdin.write(frame)) await once(ff.stdin, "drain");
    }
    ff.stdin.end();
    const [code] = await finished;
    if (code!==0) throw Error("encoding failed");
  } finally { if (ff.exitCode==null) ff.kill(); }
}

async function render(browser, key) {
  if (!/^[0-9a-z-]+$/i.test(key)) throw Error("invalid ID");
  const trial = JSON.parse(fs.readFileSync(path.join(work,key+".json")));
  if (trial.status==="blocked") throw Error(key+" is blocked");
  const video=path.join(delivery,key+".mp4");
  const manifest=path.join(delivery,key+".json");
  const source=trial.answer?.svg;
  const input=sha(JSON.stringify([trial.status,source]));
  if (fs.existsSync(manifest)) {
    const old=JSON.parse(fs.readFileSync(manifest));
    if (old.input!==input || old.mp4!==sha(fs.readFileSync(video))) throw Error(key+" contents changed");
    return;
  }
  const ctx = await browser.newContext({viewport:{width:960,height:540},deviceScaleFactor:1,
    offline:true, javaScriptEnabled:false, serviceWorkers:"block"});
  await ctx.route("**/*", route=>route.abort());
  try {
    const page=await ctx.newPage();
    await page.setContent('<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; object-src \'none\'"><style>body{margin:0}svg{display:block}</style><body></body>');
    const failure=trial.status==="answered" ? await page.evaluate(decode,source) : trial.status;
    // A missing slot is masked in the review sheets. Delivery failure is scored separately.
    if (failure) await page.evaluate(decode,"<svg xmlns='http://www.w3.org/2000/svg'><rect width='960' height='540'/></svg>");
    await encode(page,video);
    fs.writeFileSync(manifest, JSON.stringify({input,mp4:sha(fs.readFileSync(video)),failure,
      chrome:browser.version(),playwright:require("playwright/package.json").version})+"\n");
    console.log(key,failure||"encoded");
  } finally {await ctx.close();}
}

(async()=>{
  fs.mkdirSync(delivery,{recursive:true});
  const browser=await chromium.launch({channel:"chrome"});
  try {
    const names=requested.length ? requested : fs.readdirSync(work).filter(n=>n.endsWith(".json")).map(n=>n.slice(0,-5));
    for (const name of names) await render(browser,name);
  } finally {await browser.close();}
})().catch(err=>{console.error(err.message); process.exitCode=1;});
