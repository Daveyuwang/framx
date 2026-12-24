// A fast rehearsal of the edit. The saved movie remains the reference for sound and effects.
import { h } from "./api.js";
import { clipSourceRange, hasSourceRange, hides, isSilent } from "./draft.js";
import { cameraBox, clipTo, drawsLook, drawsTransition, followBox, partInFrame, transitionLooks, viewAt, viewPart, zoomedIn } from "./stage-geometry.js";
import { clamp } from "./editor-utils.js";

const SIDES = ["left","top","width","height"];
const SAFARI = navigator.vendor.startsWith("Apple");

// Safari shows a transparent WebM on black. A sequence comes as another file instead.
const blackens = row => SAFARI && row.alpha && /\.webm$/i.test(row.path || row.source);
export const mediaURL = row => row.media_id ? "/api/source/" + encodeURIComponent(row.media_id) + (SAFARI && row.sequence?.alpha ? "?hevc=1" : "") : null;

// Blur the areas that a picture hides at this second of its file. `place` says where one lies, if it shows, and `add` puts a new
// cover on the page.
export function drawCovers(covers, areas, at, node, place, add) {
  const picture = [node?.videoWidth || node?.naturalWidth, node?.videoHeight || node?.naturalHeight];
  const now = picture[0] ? areas.filter(([, , , , first, last])=>at >= (first ?? 0)-.001 && at < (last ?? Infinity)).map(area=>place(area,picture)).filter(Boolean) : [];
  while (covers.length < now.length) {
    covers.push(h("div",{class:"draft-cover"}));
    add(covers.at(-1));
  }
  covers.forEach((cover,i)=>{
    cover.hidden = !now[i];
    if (!now[i]) return;
    SIDES.forEach((side,k)=>{ cover.style[side] = now[i].box[k]*100+"%"; });
    cover.style.setProperty("--reach",now[i].reach.toFixed(1)+"px");
  });
}

// Whether the page can draw a draft: every shot and layer plays as it is in its file, whole or cut as framx says.
export function canCompose(st, d, tl) {
  if ((d.set.length ?? null) !== (st.settings.length ?? null)) return false;
  if (!tl?.total || !tl.segs.length || st.changed || st.replaced || st.complex_picture || st.outside?.length) return false;
  if (tl.segs.some(s => {
    const row = d.clips[s.draftIndex];
    return !row || s.fade && !drawsTransition(row.transition.type) || row.reverse || row.split || row.take === "alternative" ||
      row.stabilize || hides(st,d,row).faces || row.look && !drawsLook(row) || !["clip","sequence","image","freeze","color"].includes(row.kind) ||
      (row.kind !== "color" && !row.media_id) || blackens(row) || (row.camera ? row.filtered : (row.filtered || row.zoom) && !s.view);
  })) return false;
  return !tl.overlays.some(o => o.kind === "waveform" || o.filtered || o.moving || o.panel_box || o.region && (o.fit === "pad" || o.fit === "blur") ||
    (o.kind === "media" && (!o.media_id || blackens(o) || hides(st,d,d.overlays[o.draftOverlayIndex]).faces)));
}

function stop(node) {
  if (node.pause) node.pause();
  node.removeAttribute("src");
  node.load?.();
  node.remove();
}

export function releaseMedia(root) {
  root.querySelectorAll("video, audio, img").forEach(stop);
}

// How many seconds the last video and the last sound took to run after a start or a jump.
const usual = SAFARI ? .3 : .05, delays = { VIDEO:usual, AUDIO:usual }, started = new WeakMap();

// Bring a video or a sound to a time of its file and say how many seconds it is behind. While it runs, the time follows it if it `leads`.
// The others jump only when that brings them closer: to where the movie will be when they run again.
export function syncMedia(node, time, speed, playing, level, leads = false) {
  if (node.error) return 0;
  speed ||= 1;
  node.muted = !level;
  node.volume = clamp(level || 0,0,1);
  const end = Number.isFinite(node.duration) ? Math.max(0,node.duration-.001) : Infinity, point = clamp(time,0,end);
  const pace = clamp(speed,.25,4), runs = playing && !node.paused && pace === speed, late = point-node.currentTime;
  const [since,from] = runs && started.get(node) || [], now = performance.now(), kind = node.tagName;
  if (now > since+600) {
    delays[kind] = clamp((now-since)/1000-(node.currentTime-from)/pace,0,1);
    started.delete(node);
  }
  const jump = !node.seeking && Math.abs(late) > (!runs ? playing ? .085 : .002 : leads ? 1 : Math.max(.1,1.5*delays[kind])*pace);
  if (jump) node.currentTime = runs && late>0 ? Math.min(point+delays[kind]*pace,end) : point;
  if (node.playbackRate !== pace) node.playbackRate = pace;
  const start = playing && node.paused && !node.ended && point < end;
  if (jump || start) started.set(node,[now,node.currentTime]);
  if (start) node.play().catch(() => {});
  else if (!playing && !node.paused) node.pause();
  return runs ? late/pace : 0;
}

function volume(row, elapsed, duration) {
  const base = 10 ** ((row.under != null ? -row.under : row.gain || 0) / 20);
  const rise = row.fade_in ? elapsed / row.fade_in : 1;
  const fall = row.fade_out ? (duration-elapsed) / row.fade_out : 1;
  return base * clamp(Math.min(rise,fall),0,1);
}

// The soft surround of a picture, calculated as the movie does it: a few points, each the average of a block of the picture, averaged
// twice with those around it and dimmed. "field" keeps the colours of a whole picture, "blur" a copy of it that fills the frame.
const BLOCK = 8;
// On a Mac, Chrome and Safari show videos with Apple's gamma, a little lighter than the same values in a canvas, a photo or a plain colour.
const tone = v => {
  const light = v**1.961;
  return !SAFARI && !navigator.userAgentData ? v : light<.0031308 ? 12.92*light : 1.055*light**(1/2.4)-.055;
};
const SHOWN = Uint8ClampedArray.from({length:256},(_,v)=>255*tone(v/255));
const FILED = Uint8ClampedArray.from({length:256},(_,v)=>255*(v<11 ? v/255/12.92 : ((v/255+.055)/1.055)**2.4)**(1/1.961)); // and back
// Chrome leaves out a video with transparency.
export const unlit = row => row.alpha && !SAFARI;
export const shown = color => color?.replace(/^#[0-9a-f]{6}/i,rgb=>"#"+rgb.match(/\w\w/g).map(v=>SHOWN[parseInt(v,16)].toString(16).padStart(2,"0")).join(""));
// The look of a shot as filters that every browser can put on a video. framx moves the light along a line and scales the colours. On
// screen that line is nearly straight too, so take the one that fits best, in the order that cuts nothing off on the way.
function graded({ brightness = 0, contrast = 1, saturation = 1 }) {
  const dots = [];
  for (let v=16; v<=235; v++) {
    const to = contrast*(v-127.5)+127.5+255*brightness;
    if (to>18 && to<233) dots.push([v,to].map(x=>tone((x-16)/219)));
  }
  const [x,y] = [0,1].map(k=>dots.reduce((sum,dot)=>sum+dot[k],0)/dots.length);
  const slope = dots.reduce((sum,[from,to])=>sum+(from-x)*(to-y),0)/dots.reduce((sum,[from])=>sum+(from-x)**2,0), base = y-slope*x;
  const light = base>0 ? `contrast(${slope/(slope+2*base)}) brightness(${slope+2*base})` : `brightness(${slope/(1-2*base)}) contrast(${1-2*base})`;
  return `${light} saturate(${clamp(saturation,0,3)/slope})`;
}
function soften(from, to, kind, lit) {
  const {width:w,height:h} = to.canvas, {data} = from.getImageData(0,0,w*BLOCK,h*BLOCK), image = to.createImageData(w,h), px = new Float32Array(w*h*3);
  for (let y=0,k=0; y<h*BLOCK; y++) for (let x=0; x<w*BLOCK; x++,k+=4) for (let c=0; c<3; c++) {
    px[(Math.floor(y/BLOCK)*w+Math.floor(x/BLOCK))*3+c] += (lit ? FILED[data[k+c]] : data[k+c])/BLOCK**2;
  }
  const passes = [[w,3,h,3*w],[h,3*w,w,3]];
  for (const [n,step,lines,next] of [...passes,...passes]) for (let line=0; line<lines; line++) for (let c=0; c<3; c++) {
    const row = Array.from({length:n},(_,k)=>px[line*next+k*step+c]), at = k => row[k<0 ? -k-1 : k<n ? k : 2*n-k-1];
    row.forEach((v,k)=>{ px[line*next+k*step+c] = (at(k-2)+at(k-1)+v+at(k+1)+at(k+2))/5; });
  }
  for (let k=0; k<w*h; k++) {
    const rgb = px.subarray(3*k,3*k+3), y = .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];
    const [dim,colour] = kind === "field" ? [47.5,.76] : [clamp((y-33)/2,0,34),.92];
    image.data.set([...rgb.map(v=>y-dim+colour*(v-y)),255],4*k);
  }
  to.putImageData(image,0,0);
}

export function createMedia(root, invalidate, failed) {
  const offsets = new WeakMap();
  const audio = new Map(), idle = []; // the tracks that sound, and elements for the next ones
  const small = h("canvas");
  const curve = Array.from(SHOWN,v=>v/255).join(" ");
  root.insertAdjacentHTML("beforebegin",`<svg class="sr-only" aria-hidden="true"><filter id="shown" color-interpolation-filters="sRGB">
    <feComponentTransfer>${["R","G","B"].map(c=>`<feFunc${c} type="table" tableValues="${curve}"/>`).join("")}</feComponentTransfer></filter></svg>`);
  // Room for two shots, each with its file, what surrounds the picture and the covers over what it hides. Both show during a transition.
  // Otherwise the second one waits with the first picture of the next shot.
  const decks = [0,1].map(()=>{
    const around = h("canvas", { class:"draft-around", hidden:true }), plane = h("div", { class:"draft-shot", hidden:true },around);
    const video = h("video", { playsinline:true, muted:true, preload:"auto" }), deck = { plane, around, video, covers:[], node:null, url:null, shot:null };
    root.append(plane);
    listen(video,deck);
    return deck;
  });
  let wanted = [], visible = [], behind = 0;

  function listen(node, deck) {
    node.addEventListener("error",()=>{ if (deck.node === node && wanted.includes(deck)) failed(node); });
    for (const event of ["load","loadeddata","loadedmetadata","seeked"]) node.addEventListener(event,invalidate);
  }
  function sound() {
    const node = h("audio", { preload:"metadata" });
    node.addEventListener("error",()=>{ if ([...audio.values()].includes(node)) failed(node); });
    return node;
  }
  function silence(id) {
    const node = audio.get(id);
    stop(node);
    audio.delete(id);
    idle.push(node);
  }
  // Safari lets a video or a sound start by itself only if it was played once right after a key press or a click.
  function allow(tl) {
    const most = Math.max(0,...tl.audio.map(a=>tl.audio.filter(b=>b.start <= a.start && a.start < b.end).length));
    while (audio.size+idle.length < most) idle.push(sound());
    for (const node of [...decks.map(x=>x.video),...audio.values(),...idle]) if (node.paused) {
      node.play().catch(()=>{});
      node.pause();
    }
  }

  // Give a shot the deck that has its file, at best at this very shot, or else one that nobody sees.
  function load(row, shot) {
    const url = row.kind === "color" ? null : mediaURL(row);
    const fits = x => (x.url === url ? x.shot === shot ? 6 : 4 : 0) + !visible.includes(x);
    const deck = decks.filter(x=>!wanted.includes(x)).reduce((a,b)=>fits(b)>fits(a) ? b : a);
    deck.shot = shot;
    if (deck.url === url) return deck;
    if (deck.node) stop(deck.node);
    if (visible.includes(deck)) show(visible.filter(x=>x !== deck));
    const node = !url ? null : row.kind === "image" ? h("img", { draggable:false, alt:"" }) : deck.video;
    Object.assign(deck,{ url, node });
    if (!node) return deck;
    if (node !== deck.video) listen(node,deck);
    node.className = unlit(row) ? "draft-source alpha" : "draft-source";
    node.src = url;
    deck.plane.append(node);
    return deck;
  }
  const decoded = ({node}) => !node || (node.tagName === "IMG" ? node.naturalWidth > 0 : node.readyState >= 2 && !node.seeking);

  function show(shots, type, done) {
    const looks = shots.length > 1 ? transitionLooks(type,done) : [];
    for (const deck of decks) {
      const k = shots.indexOf(deck);
      deck.plane.hidden = k < 0;
      Object.assign(deck.plane.style,{ zIndex:Math.max(0,k), opacity:"", clipPath:"", maskImage:"", transform:"", filter:"", ...looks[k] });
    }
    visible = shots;
  }

  function sourceTime(st, row, local) {
    if (!hasSourceRange(row)) return row.kind === "freeze" ? row.at : 0;
    if (!offsets.has(row)) offsets.set(row, clipSourceRange(st,row)[0]);
    return offsets.get(row) + local * (row.speed || 1);
  }

  // Where a video stops for a frame of the movie, which shows the last picture that is due before its middle.
  const stopAt = (st, row, local) => sourceTime(st,row,local) + (hasSourceRange(row) ? .5/st.fps * (row.speed || 1) - .0002 : 0);

  function prime(st, row, shot, local) {
    const { node } = load(row,shot);
    if (node?.tagName === "VIDEO") syncMedia(node, stopAt(st,row,local), row.speed, false, 0);
  }

  // While the movie plays, the next shot starts unseen before its first picture, to be running at the cut.
  const LEAD = .8;
  function comeIn(st, row, shot, wait, playing) {
    const deck = load(row,shot), lead = Math.min(LEAD,sourceTime(st,row,0)/(row.speed || 1));
    if (playing && hasSourceRange(row)) syncMedia(deck.node, sourceTime(st,row,-Math.min(wait,lead)), row.speed, wait < lead+delays.VIDEO, 0);
    else prime(st,row,shot,0);
    return deck;
  }

  // What a picture leaves of the frame: its own edges drawn out, or its colours. A plain colour needs no canvas.
  function surround({ node, around }, view, frame, share) {
    const kind = view && !view.around.startsWith("#") && view.around;
    around.hidden = !kind;
    if (!kind) return;
    zoomedIn([0,0,1,1],view,share).forEach((v,i)=>{ around.style[SIDES[i]] = 100*v+"%"; });
    const whole = [node.videoWidth || node.naturalWidth,node.videoHeight || node.naturalHeight];
    const [ox,oy,...picture] = (view.within || [0,0,1,1]).map((v,i)=>v*whole[i%2]);
    const fill = kind === "blur" ? Math.min(...picture.map((v,i)=>v/frame[i])) : 0;
    const lit = SAFARI && node.tagName === "VIDEO"; // it copies a video as light as it shows it
    const points = kind === "edges" ? [256,256] : frame.map(v=>fill ? Math.round(12*v/Math.min(...frame)) : 12);
    [around.width,around.height] = points;
    const ctx = around.getContext("2d",{willReadFrequently:true});
    if (kind === "edges") {
      const [x,y,w,h] = view.part.map((v,i)=>v*picture[i%2]+[ox,oy,0,0][i]);
      const [left,top,across,down] = view.place.map(v=>v*256), [right,bottom] = [left+across,top+down];
      // They reach a little under the picture, which covers them, so that nothing shows between the two.
      if (top>0) ctx.drawImage(node,x,y,w,1,left,0,across,top+2);
      if (bottom<256) ctx.drawImage(node,x,y+h-1,w,1,left,bottom-2,across,258-bottom);
      if (left>0) ctx.drawImage(node,x,y,1,h,0,top,left+2,down);
      if (right<256) ctx.drawImage(node,x+w-1,y,1,h,right-2,top,258-right,down);
    } else {
      const [w,h] = fill ? frame.map(v=>v*fill) : picture, [pw,ph] = picture, [across,down] = points.map(v=>v*BLOCK);
      const copy = small.getContext("2d",{willReadFrequently:true});
      [small.width,small.height] = [across,down];
      copy.fillRect(0,0,across,down); // black under what is transparent
      if (view.outer) for (const far of [0,1]) {
        if (view.outer === "horizontal") copy.drawImage(node,ox+far*pw*35/36,oy,pw/36,ph,far*across/2,0,across/2,down);
        else copy.drawImage(node,ox,oy+far*ph*35/36,pw,ph/36,0,far*down/2,across,down/2);
        copy.globalAlpha = far ? .35 : 1;
      }
      copy.drawImage(node,ox+(pw-w)/2,oy+(ph-h)/2,w,h,0,0,across,down);
      soften(copy,ctx,kind,lit);
    }
    if (kind === "edges" && lit) return;
    const image = ctx.getImageData(0,0,...points);
    image.data.forEach((v,k,data)=>{ if (k%4<3) data[k] = SHOWN[v]; });
    ctx.putImageData(image,0,0);
  }

  // Blur the areas a shot hides at this moment of its file, wherever the crop puts them.
  function cover({ node, plane, covers }, areas, at, view, fill, place) {
    const {clientWidth,clientHeight} = root.parentElement; // it has its size while the picture still loads
    drawCovers(covers,areas,at,node,(area,picture)=>partInFrame(area,view,picture,[clientWidth,clientHeight],fill,place),x=>plane.append(x));
  }

  // Draw one shot in its deck, with a share `loud` of its sound, and say how many seconds its video is behind.
  function drawShot(deck, st, d, seg, t, frame, playing, crop, loud, leads) {
    const row = d.clips[seg.draftIndex], { node } = deck;
    let late = 0;
    deck.early = playing && hasSourceRange(row) && node.currentTime < sourceTime(st,row,0)-.02;
    const local = Math.max(0,playing ? t-seg.t : Math.round((t-seg.t)*st.fps)/st.fps), share = local/Math.max(.001,seg.d-1/st.fps);
    const camera = seg.camera || row.camera, at = sourceTime(st,row,local);
    const view = !crop && !camera && viewAt(seg.view,at); // as framx lays the shot out
    deck.plane.style.background = shown(row.kind === "color" ? row.color : view ? view.around.startsWith("#") && view.around || "#000" : row.background || "#000");
    if (!node) cover(deck,[]);
    else {
      const fit = (d.set.fit !== st.settings.fit && d.set.fit) || row.own_fit || st.settings.fit || "crop";
      const fill = !crop && (camera || fit === "crop");
      const inherit = JSON.stringify(d.set.focus) === JSON.stringify(st.settings.focus);
      const focus = inherit ? row.own_focus || d.set.focus : d.set.focus;
      const follow = fill && !camera && row.tracking && focus === "follow" && frame.join("x") === st.size;
      const [x,y,w,h] = view ? viewPart(view,at) : follow ? followBox(row.tracking,at-row.tracking.in) :
        fill ? cameraBox({ ...row, camera },frame,local,seg.d,{ focus, fps:st.fps }) : [0,0,1,1];
      const place = view ? zoomedIn(view.place,view,share) : [0,0,1,1], [left,top,across,down] = place;
      Object.assign(node.style, {
        width:100*across/w+"%", height:100*down/h+"%", left:100*(left-x*across/w)+"%", top:100*(top-y*down/h)+"%",
        objectFit:fill || view ? "cover" : "contain",
        clipPath:view ? clipTo([x,y,w,h]) : "",
      });
      cover(deck,hides(st,d,row).areas,at,[x,y,w,h],fill || view,place);
      if (node.tagName === "VIDEO") {
        const level = row.mute || crop || deck.early || isSilent(row,at) ? 0 : loud*volume(row,local,seg.d);
        late = syncMedia(node,playing ? at : stopAt(st,row,local),row.speed,playing && hasSourceRange(row),level,leads);
      }
    }
    if (node) for (const picture of [node,deck.around]) {
      picture.style.filter = row.look ? (picture.matches("img, .alpha") ? "url(#shown) " : "")+graded(row.look) : "";
    }
    if (decoded(deck)) surround(deck,view,frame,share);
    return late;
  }

  function draw(st, d, tl, seg, t, frame, playing, crop) {
    const k = tl.segs.indexOf(seg), after = tl.segs[k+1], next = after && d.clips[after.draftIndex];
    const done = k && seg.fade && !crop ? (t-seg.t)/(Math.round(seg.fade*st.fps)/st.fps) : 1; // of the transition into this shot
    const shots = done < .999 ? [tl.segs[k-1],seg] : [seg];
    wanted = [];
    for (const s of shots) wanted.push(load(d.clips[s.draftIndex],s.draftIndex));
    const lost = wanted.find(({node})=>node?.error);
    if (lost) { failed(lost.node); return; }
    const late = shots.map((s,i)=>drawShot(wanted[i],st,d,s,t,frame,playing,crop,s === seg ? Math.min(1,done) : 1-done,s === seg)).at(-1);
    behind = Math.min(late,t-seg.t);
    // The last decoded picture stays on screen until every shot has its own, and no shot shows what comes before its first picture.
    if (wanted.every(deck=>decoded(deck) && !deck.early)) show(wanted,d.clips[seg.draftIndex].transition?.type,done);
    const coming = next && shots.length === 1 && visible === wanted && t+1.5 > after.t && comeIn(st,next,after.draftIndex,after.t-t,playing);
    for (const deck of decks) if (deck !== coming && !wanted.includes(deck) && deck.node?.paused === false) deck.node.pause();
    const used = new Set();
    for (const a of tl.audio) {
      const wait = a.start-t; // a track loads while the movie plays towards it
      if (!a.media_id || a.lost || wait > (playing ? 1.5 : 0) || t >= a.end || crop) continue;
      const id = a.draftAudioIndex + ":" + a.media_id;
      used.add(id);
      if (!audio.has(id)) {
        const track = idle.pop() || sound();
        audio.set(id,track);
        track.src = mediaURL(a);
        root.append(track);
      }
      const speed = a.speed || 1;
      const start = a.in || 0;
      const elapsed = Math.max(0,-wait) * speed;
      const span = a.source_duration - start;
      const at = start + (a.loop && span > 0 ? elapsed % span : elapsed);
      syncMedia(audio.get(id),at,speed,playing && wait < delays.AUDIO,isSilent(a,at) ? 0 : volume(a,t-a.start,a.end-a.start));
    }
    for (const id of audio.keys()) if (!used.has(id)) silence(id);
    // Until the first source has a frame at the requested time, the saved player stays on screen.
    return visible.length > 0;
  }
  function clear() {
    for (const id of audio.keys()) silence(id);
    releaseMedia(root);
    wanted = [];
    for (const deck of decks) Object.assign(deck,{ node:null, url:null, shot:null });
    show([]);
  }
  return { draw, clear, prime, allow, late:()=>behind };
}
