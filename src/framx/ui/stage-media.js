// A fast rehearsal of ordinary cuts. The saved movie remains the reference for sound and effects.
import { h } from "./api.js";
import { clipSourceRange, hasSourceRange, hides, hidesAny, isSilent } from "./draft.js";
import { cameraBox, clipTo, followBox, partInFrame, viewPart, zoomedIn } from "./stage-geometry.js";
import { clamp } from "./editor-utils.js";

const SIDES = ["left","top","width","height"];

export const mediaURL = row => row.media_id ? "/api/source/" + encodeURIComponent(row.media_id) : null;

// Whether the page can draw a draft: every shot and layer plays as it is in its file, whole or cut as framx says.
export function canCompose(st, d, tl) {
  if ((d.set.length ?? null) !== (st.settings.length ?? null)) return false;
  if (!tl?.total || !tl.segs.length || st.changed || st.replaced || st.complex_picture || st.outside?.length) return false;
  if (tl.segs.some(s => {
    const row = d.clips[s.draftIndex];
    return !row || s.fade || row.reverse || row.split || row.take === "alternative" ||
      row.stabilize || hides(st,row).faces || row.look || !["clip","sequence","image","freeze","color"].includes(row.kind) ||
      (row.kind !== "color" && !row.media_id) || (row.camera ? row.filtered : (row.filtered || row.zoom) && !s.view);
  })) return false;
  return !tl.overlays.some(o => o.kind === "waveform" || o.filtered || o.moving || o.panel_box || o.region && (o.fit === "pad" || o.fit === "blur") ||
    (o.kind === "media" && (!o.media_id || hidesAny(st,o))));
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

export function syncMedia(node, time, speed, playing, level) {
  if (node.error) return;
  node.muted = !level;
  node.volume = clamp(level || 0,0,1);
  node.playbackRate = clamp(speed || 1,.25,4);
  const end = Number.isFinite(node.duration) ? Math.max(0,node.duration-.001) : Infinity;
  const point = clamp(time, 0, end);
  if (!node.seeking && Math.abs(node.currentTime-point) > (playing ? .085 : .002)) node.currentTime = point;
  if (playing && node.paused && point < end) node.play().catch(() => {});
  else if (!playing && !node.paused) node.pause();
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
// On a Mac Chrome shows videos with Apple's gamma, a little lighter than the same values in a canvas, a photo or a plain colour.
const SHOWN = Uint8ClampedArray.from({length:256},(_,v)=>{
  const light = (v/255)**1.961;
  return navigator.userAgentData ? 255*(light<.0031308 ? 12.92*light : 1.055*light**(1/2.4)-.055) : v;
});
export const shown = color => color?.replace(/^#[0-9a-f]{6}/i,rgb=>"#"+rgb.match(/\w\w/g).map(v=>SHOWN[parseInt(v,16)].toString(16).padStart(2,"0")).join(""));
function soften(from, to, kind) {
  const {width:w,height:h} = to.canvas, {data} = from.getImageData(0,0,w*BLOCK,h*BLOCK), image = to.createImageData(w,h), px = new Float32Array(w*h*3);
  for (let y=0,k=0; y<h*BLOCK; y++) for (let x=0; x<w*BLOCK; x++,k+=4) for (let c=0; c<3; c++) {
    px[(Math.floor(y/BLOCK)*w+Math.floor(x/BLOCK))*3+c] += data[k+c]/BLOCK**2;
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
  const cache = new Map();
  const audio = new Map();
  const covers = [];
  const around = h("canvas", { class:"draft-around", hidden:true }), small = h("canvas");
  const curve = Array.from(SHOWN,v=>v/255).join(" ");
  root.insertAdjacentHTML("beforebegin",`<svg class="sr-only" aria-hidden="true"><filter id="shown" color-interpolation-filters="sRGB">
    <feComponentTransfer>${["R","G","B"].map(c=>`<feFunc${c} type="table" tableValues="${curve}"/>`).join("")}</feComponentTransfer></filter></svg>`);
  let requested = null;
  let visible = null;
  function source(row) {
    if (row.kind === "color") return null;
    const url = mediaURL(row);
    if (!url) return null;
    if (!cache.has(url)) {
      const node = row.kind === "image" ? h("img", { draggable:false, alt:"" }) :
        h("video", { playsinline:true, muted:true, preload:"auto" });
      node.hidden = true;
      node.className = row.alpha ? "draft-source alpha" : "draft-source";
      node.addEventListener("error", () => { if (node === requested) failed(); });
      node.addEventListener(node.tagName === "IMG" ? "load" : "loadeddata", invalidate);
      node.addEventListener("loadedmetadata", invalidate);
      node.addEventListener("seeked", invalidate);
      node.src = url;
      root.append(node);
      cache.set(url,node);
      // One playing source and one ready for the next shot.
      if (cache.size > 2) {
        const evict = [...cache].find(([,v]) => v !== visible && v !== node);
        if (evict) { cache.delete(evict[0]); stop(evict[1]); }
      }
    }
    return cache.get(url);
  }

  function sourceTime(st, row, local) {
    if (!hasSourceRange(row)) return row.kind === "freeze" ? row.at : 0;
    if (!offsets.has(row)) offsets.set(row, clipSourceRange(st,row)[0]);
    return offsets.get(row) + local * (row.speed || 1);
  }

  // Where a video stops for a frame of the movie, which shows the last picture that is due before its middle.
  const stopAt = (st, row, local) => sourceTime(st,row,local) + (hasSourceRange(row) ? .5/st.fps * (row.speed || 1) - .0002 : 0);

  function prime(st, row, local) {
    const node = source(row);
    if (node?.tagName === "VIDEO") syncMedia(node, stopAt(st,row,local), 1, false, 0);
  }

  // What a picture leaves of the frame: its own edges drawn out, or its colours. A plain colour needs no canvas.
  function surround(node, view, frame, share) {
    const kind = view && !view.around.startsWith("#") && view.around;
    around.hidden = !kind;
    if (!kind) return;
    if (!around.parentElement) root.prepend(around);
    zoomedIn([0,0,1,1],view,share).forEach((v,i)=>{ around.style[SIDES[i]] = 100*v+"%"; });
    const whole = [node.videoWidth || node.naturalWidth,node.videoHeight || node.naturalHeight];
    const [ox,oy,...picture] = (view.within || [0,0,1,1]).map((v,i)=>v*whole[i%2]);
    const fill = kind === "blur" ? Math.min(...picture.map((v,i)=>v/frame[i])) : 0;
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
      soften(copy,ctx,kind);
    }
    const image = ctx.getImageData(0,0,...points);
    image.data.forEach((v,k,data)=>{ if (k%4<3) data[k] = SHOWN[v]; });
    ctx.putImageData(image,0,0);
  }

  // Blur the areas a shot hides at this moment of its file, wherever the crop puts them.
  function cover(areas, at, node, view, fill, place) {
    const picture = [node?.videoWidth || node?.naturalWidth, node?.videoHeight || node?.naturalHeight];
    const now = picture[0] ? areas.filter(([, , , , first, last])=>at >= (first ?? 0)-.001 && at < (last ?? Infinity)) : [];
    while (covers.length < now.length) {
      covers.push(h("div",{class:"draft-cover"}));
      root.append(covers.at(-1));
    }
    const {clientWidth,clientHeight} = root.parentElement; // it has its size while the picture still loads
    covers.forEach((cover,i)=>{
      cover.hidden = !now[i];
      if (!now[i]) return;
      const {box,reach} = partInFrame(now[i],view,picture,[clientWidth,clientHeight],fill,place);
      SIDES.forEach((side,k)=>{ cover.style[side] = box[k]*100+"%"; });
      cover.style.setProperty("--reach",reach.toFixed(1)+"px");
    });
  }

  function draw(st, d, tl, seg, t, frame, playing, crop) {
    const row = d.clips[seg.draftIndex];
    const next = source(row);
    if (requested !== next) requested?.pause?.();
    requested = next;
    const local = Math.max(0,playing ? t-seg.t : Math.round((t-seg.t)*st.fps)/st.fps), share = local/Math.max(.001,seg.d-1/st.fps);
    const camera = seg.camera || row.camera, view = !crop && !camera && seg.view; // as framx lays the shot out
    root.style.background = shown(row.kind === "color" ? row.color : view ? view.around.startsWith("#") && view.around || "#000" : row.background || "#000");
    if (!next) cover([]);
    else {
      if (next.error) { failed(); return; }
      const fit = (d.set.fit !== st.settings.fit && d.set.fit) || row.own_fit || st.settings.fit || "crop";
      const fill = !crop && (camera || fit === "crop");
      const at = sourceTime(st,row,local);
      const inherit = JSON.stringify(d.set.focus) === JSON.stringify(st.settings.focus);
      const focus = inherit ? row.own_focus || d.set.focus : d.set.focus;
      const follow = fill && !camera && row.tracking && focus === "follow" && frame.join("x") === st.size;
      const [x,y,w,h] = view ? viewPart(view,at) : follow ? followBox(row.tracking,at-row.tracking.in) :
        fill ? cameraBox({ ...row, camera },frame,local,seg.d,{ focus, fps:st.fps }) : [0,0,1,1];
      const place = view ? zoomedIn(view.place,view,share) : [0,0,1,1], [left,top,across,down] = place;
      Object.assign(next.style, {
        width:100*across/w+"%", height:100*down/h+"%", left:100*(left-x*across/w)+"%", top:100*(top-y*down/h)+"%",
        objectFit:fill || view ? "cover" : "contain",
        clipPath:view ? clipTo([x,y,w,h]) : "",
      });
      cover(hides(st,row).areas,at,next,[x,y,w,h],fill || view,place);
      if (next.tagName === "VIDEO") {
        const speed = row.speed || 1;
        syncMedia(next,playing ? at : stopAt(st,row,local),speed,playing && hasSourceRange(row),row.mute || crop || isSilent(row,at) ? 0 : volume(row,local,seg.d));
      }
    }
    // Keep the last decoded frame on screen while a newly inserted source starts.
    const decoded = !next || (next.tagName === "IMG" ? next.naturalWidth > 0 : next.readyState >= 2 && !next.seeking);
    if (decoded) surround(next,view,frame,share);
    if (next !== visible && decoded) {
      if (visible) visible.hidden = true;
      visible = next;
      if (visible) visible.hidden = false;
    }
    const after = tl.segs[tl.segs.indexOf(seg)+1];
    if (visible === next && after && local+1 > seg.d) {
      const item = d.clips[after.draftIndex];
      const queued = source(item);
      if (queued && queued !== next && queued.tagName === "VIDEO") {
        syncMedia(queued,stopAt(st,item,0),item.speed,false,0);
      }
    }
    const used = new Set();
    for (const a of tl.audio) {
      if (!a.media_id || a.lost || t < a.start || t >= a.end || crop) continue;
      const id = a.draftAudioIndex + ":" + a.media_id;
      used.add(id);
      if (!audio.has(id)) {
        const track = h("audio", { preload:"metadata", src:mediaURL(a) });
        track.addEventListener("error",()=>{ if (audio.get(id) === track) failed(); });
        root.append(track);
        audio.set(id,track);
      }
      const speed = a.speed || 1;
      const start = a.in || 0;
      const elapsed = (t-a.start) * speed;
      const span = a.source_duration - start;
      const at = start + (a.loop && span > 0 ? elapsed % span : elapsed);
      syncMedia(audio.get(id),at,speed,playing,isSilent(a,at) ? 0 : volume(a,t-a.start,a.end-a.start));
    }
    for (const [key,node] of audio) if (!used.has(key)) { stop(node); audio.delete(key); }
    // A solid colour is ready immediately. For the first media source keep the
    // saved player on screen until a frame at the requested source time exists.
    return !next || !!visible;
  }
  function clear() {
    requested = visible = null;
    releaseMedia(root);
    audio.clear();
    cache.clear();
  }
  return { draw, clear, prime };
}
