// A fast rehearsal of ordinary cuts. The saved movie remains the reference for sound and effects.
import { h } from "./api.js";
import { clipSourceRange, hides, hidesAny, isSilent } from "./draft.js";
import { cameraBox, followBox, partInFrame } from "./stage-geometry.js";
import { clamp } from "./editor-utils.js";

export const mediaURL = row => row.media_id ? "/api/source/" + encodeURIComponent(row.media_id) : null;

export function canCompose(st, d, tl) {
  if ((d.set.length ?? null) !== (st.settings.length ?? null)) return false;
  if (!tl?.total || !tl.segs.length || st.changed || st.replaced || st.complex_picture || st.outside?.length) return false;
  if (tl.segs.some(s => {
    const row = d.clips[s.draftIndex];
    return !row || s.fade || row.reverse || row.split || row.region || row.take === "alternative" ||
      row.filtered || row.stabilize || hides(st,row).faces || row.look || row.zoom || !["clip","image","freeze","color"].includes(row.kind) ||
      (row.kind !== "color" && !row.media_id);
  })) return false;
  return !tl.overlays.some(o => o.kind === "waveform" || o.filtered || o.moving || o.panel_box || o.region ||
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

export function createMedia(root, invalidate, failed) {
  const offsets = new WeakMap();
  const cache = new Map();
  const audio = new Map();
  const covers = [];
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
      node.className = "draft-source";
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
    if (row.kind !== "clip") return row.kind === "freeze" ? row.at : 0;
    if (!offsets.has(row)) offsets.set(row, clipSourceRange(st,row)[0]);
    return offsets.get(row) + local * (row.speed || 1);
  }

  function prime(st, row, local) {
    const node = source(row);
    if (node?.tagName === "VIDEO") syncMedia(node, sourceTime(st,row,local), 1, false, 0);
  }

  // Blur the areas a shot hides at this moment of its file, wherever the crop puts them.
  function cover(areas, at, node, view, fill) {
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
      const {box,reach} = partInFrame(now[i],view,picture,[clientWidth,clientHeight],fill);
      ["left","top","width","height"].forEach((side,k)=>{ cover.style[side] = box[k]*100+"%"; });
      cover.style.setProperty("--reach",reach.toFixed(1)+"px");
    });
  }

  function draw(st, d, tl, seg, t, frame, playing, crop) {
    const row = d.clips[seg.draftIndex];
    const next = source(row);
    if (requested !== next) requested?.pause?.();
    requested = next;
    const local = Math.max(0,t - seg.t);
    root.style.background = row.kind === "color" ? row.color : row.background || "#000";
    if (!next) cover([]);
    else {
      if (next.error) { failed(); return; }
      const fit = (d.set.fit !== st.settings.fit && d.set.fit) || row.own_fit || st.settings.fit || "crop";
      const fill = !crop && (row.camera || fit === "crop");
      const at = sourceTime(st,row,local);
      const inherit = JSON.stringify(d.set.focus) === JSON.stringify(st.settings.focus);
      const focus = inherit ? row.own_focus || d.set.focus : d.set.focus;
      const follow = fill && !row.camera && row.tracking && focus === "follow" && frame.join("x") === st.size;
      const [x,y,w,h] = follow ? followBox(row.tracking,at-row.tracking.in) :
        fill ? cameraBox(row,frame,local,seg.d,focus) : [0,0,1,1];
      Object.assign(next.style, {
        width:100/w+"%", height:100/h+"%", left:-100*x/w+"%", top:-100*y/h+"%",
        objectFit:fill ? "cover" : "contain",
      });
      cover(hides(st,row).areas,at,next,[x,y,w,h],fill);
      if (next.tagName === "VIDEO") {
        const speed = row.speed || 1;
        syncMedia(next,at,speed,playing && row.kind === "clip",row.mute || crop || isSilent(row,at) ? 0 : volume(row,local,seg.d));
      }
    }
    // Keep the last decoded frame on screen while a newly inserted source starts.
    const decoded = !next || (next.tagName === "IMG" ? next.naturalWidth > 0 : next.readyState >= 2 && !next.seeking);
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
        syncMedia(queued,sourceTime(st,item,0),item.speed,false,0);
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
