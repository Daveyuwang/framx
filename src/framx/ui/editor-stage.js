// Keep a single playhead across the saved player, the editable picture and the tracks.
import { tx } from "./i18n.js";
import { h, icon, toast } from "./api.js";
import { clipSourceRange, frameAt, inFrame, reshapes, stepTime } from "./draft.js";
import { clamp, parseSize, round3 } from "./editor-utils.js";
import { GUIDES, cameraBox, frameIn, shapeOf, viewAt, viewPoint } from "./stage-geometry.js";
import { createLayers } from "./stage-layers.js";
import { canCompose, createMedia, mediaURL } from "./stage-media.js";

export function createStage(context, studio) {
  const { draft, savedChip, server, shell, togglePlay, ui, video } = context;
  const picture = h("div", { class:"draft-picture", hidden:true, "aria-hidden":"true", onclick:togglePlay });
  const edit = h("div", { class:"edit-plane" });
  const guide = h("div", { class:"safe-guides", hidden:true, "aria-hidden":"true" }, h("i"));
  const plane = h("div", { class:"stage-plane" }, picture, edit, guide);
  const safe = h("select", { "aria-label":tx("stage.safeArea"), title:tx("stage.approximateGuidesOnlyControlsVaryAcross"),
    onchange:resize }, GUIDES.map(([value, label])=>h("option",{value},label)));
  const safeTool = h("label", { class:"safe-tool", title:tx("stage.safeArea") }, icon("guides"),safe);
  const cropTool = h("button", { class:"crop-tool", "aria-label":tx("stage.cropOnCanvas"), title:tx("stage.cropOnCanvas"),
    "aria-pressed":"false", onclick:toggleCrop },icon("crop"));
  const tools = h("div", { class:"stage-tools" },cropTool,safeTool);
  const media = createMedia(picture,invalidate,failed);
  const layers = createLayers(edit,context,studio,{ pause,transient,failed });
  const observer = new ResizeObserver(resize);
  let screen, owner, timeline, frame, dims, bounds;
  let live = false, playing = false, available = false, dragging = false;
  let unplayable = null; // the address of a file that the browser cannot play
  let cropping = null, at = 0, start = 0, raf = 0, pending = 0;

  // The small nudge into the displayed frame must not add up over successive seeks.
  let requested = 0, landed = 0;
  const time = () => live ? at : video.paused && video.currentTime === landed ? requested : video.currentTime || 0;
  const step = (direction, byFrame) => stepTime(time(), server.clip.fps, direction, byFrame);
  const paused = () => live ? !playing : video.paused;
  // A playhead that stands still is where the movie's frame under it starts.
  const now = () => paused() && owner ? round3(frameAt(time(),owner.fps)/owner.fps) : time();
  const moment = () => clamp(now(),0,Math.max(0,timeline.total-1/owner.fps));
  const uses = url => [draft().clips,draft().overlays,draft().audio].flat().some(row=>!row.removed && mediaURL(row) === url);
  const span = () => timeline.segs.findLast(s=>s.t <= moment()+.0006) || timeline.segs[0];

  function mount(parent) {
    if (parent === screen) return;
    observer.disconnect();
    screen = parent;
    screen.append(plane,tools);
    observer.observe(parent);
  }

  function sync() {
    if (!screen || !ui.timeline || !server.clip || !draft()) return;
    if (owner !== server.clip) {
      owner = server.clip;
      requested = landed = 0;
      timeline = null;
      stop();
      live = dragging = false;
      cropping = unplayable = null;
      layers.clear();
      media.clear();
    }
    if (timeline !== ui.timeline) {
      timeline = ui.timeline;
      if (unplayable && !uses(unplayable)) unplayable = null; // the edit goes on without it
      available = !unplayable && canCompose(owner,draft(),timeline);
    }
    if (cropping && (!available || span()?.draftIndex !== cropping.index)) cropping = null;
    const shouldPlayDraft = !!(available && (timeline.dirty || dragging || cropping));
    if (live !== shouldPlayDraft) {
      if (shouldPlayDraft) {
        at = time();
        video.pause();
      } else {
        stop();
        media.clear();
        if (Math.abs(video.currentTime-at) > .001) seekPlayer(at);
      }
      live = shouldPlayDraft;
    }
    if (live) {
      at = clamp(at,0,timeline.total);
      if (playing) start = performance.now()-at*1000;
    }
    frame = live ? shapeOf(owner,draft()) : parseSize(owner.size) || shapeOf(owner,draft());
    resize();
  }

  function failed(node) {
    if (!live || unplayable || !shell.isConnected) return;
    unplayable = node.getAttribute("src");
    queueMicrotask(()=>{
      timeline = null;
      sync();
      toast(tx("stage.thisSourceNeedsARenderedPreview"),true);
      refresh();
    });
  }

  function resize() {
    if (!frame || !timeline || !screen || !shell.isConnected) return;
    const size = cropping ? draft().clips[cropping.index].picture : frame;
    dims = frameIn(screen.clientWidth,screen.clientHeight,size);
    plane.style.width = dims[0]+"px";
    plane.style.height = dims[1]+"px";
    const [key, name, rect] = GUIDES.find(([k])=>k===safe.value) || GUIDES[0];
    guide.dataset.guide = key;
    guide.hidden = !rect || !!cropping;
    safeTool.classList.toggle("on",!!rect);
    safeTool.title = tx("stage.safeAreaPrefix") + name;
    bounds = guide.hidden ? [0,0,1,1] : rect;
    Object.assign(guide.firstChild.style, {
      left:bounds[0]*100+"%",top:bounds[1]*100+"%",right:(1-bounds[2])*100+"%",bottom:(1-bounds[3])*100+"%",
    });
    safeTool.hidden = !!cropping;
    cropTool.setAttribute("aria-pressed",String(!!cropping));
    cropTool.setAttribute("aria-label",cropping ? tx("stage.finishCrop") : tx("stage.cropOnCanvas"));
    cropTool.title = cropping ? tx("stage.finishCropEsc") : tx("stage.cropOnCanvas");
    cropTool.replaceChildren(icon(cropping ? "check":"crop"));
    savedChip.hidden = !timeline.dirty && !cropping && !dragging;
    const planning = studio.layout.waiting && (reshapes(owner,draft().set.size) ? tx("stage.arranging") : tx("stage.framing"));
    savedChip.textContent = cropping ? tx("ui.sourceCrop") : planning || (live ? tx("stage.liveDraft") : tx("ui.savedVideo"));
    savedChip.title = live ? tx("stage.draftTimingSoundAndTypeAre") :
      tx("ui.thePlayerShowsTheLastRender");
    render();
  }

  function render() {
    if (!timeline || owner !== server.clip || timeline !== ui.timeline || !dims?.[0] || !shell.isConnected) return;
    const seg = span();
    const row = seg && draft().clips[seg.draftIndex];
    cropTool.hidden = !available || !row?.picture || row.filtered || !paused() || !!ui.busy;
    const t = moment();
    const ready = live && media.draw(owner,draft(),timeline,seg,t,frame,playing,cropping);
    picture.hidden = !ready;
    screen.classList.toggle("live",!!ready);
    let crop = null;
    if (cropping && row) {
      const key = cropping.animate && row.camera ? ui.camBox : null;
      const at = clipSourceRange(owner,row)[0]+(t-seg.t)*(row.speed || 1), view = viewAt(seg.view,at);
      const point = view && viewPoint(view,at,(t-seg.t)/seg.d);
      const box = cameraBox(row,frame,t-seg.t,seg.d,{ focus:point || row.own_focus || draft().set.focus, key, fps:owner.fps });
      const [, ,w,h] = cameraBox({picture:row.picture},frame,0,seg.d);
      crop = { ...cropping, key, box, limit:[w/4,h/4] };
    }
    layers.draw(t,frame,dims,!paused(),live,crop,bounds,available && !ui.busy);
  }

  function toggleCrop() {
    pause();
    if (cropping) cropping = null;
    else {
      const index = span()?.draftIndex, row = draft().clips[index];
      if (!available || !row?.picture || row.filtered) return;
      const animate = !!row.camera && row.camera.from.some((v,i)=>v !== row.camera.to[i]);
      cropping = { kind:"crop",index,animate };
      ui.selected = index;
      ui.selectedOverlay = ui.selectedAudio = ui.selectedSubtitle = null;
      if (ui.sideTab === "clip") studio.assistant.drawSide();
    }
    sync();
    studio.viewer.drawTime();
  }
  function transient(value) { dragging = value; sync(); }
  // Fetch the frame under a selected layer while the inspector opens.
  // Keep playing the saved movie until an edit actually starts.
  function prime(t) {
    if (live || !available || !timeline || owner !== server.clip) return;
    const seg = timeline.segs.findLast(s=>s.t <= t+.0006);
    if (seg) media.prime(owner,draft().clips[seg.draftIndex],seg.draftIndex,t-seg.t);
  }
  function invalidate() {
    if (!pending && !playing && live) pending = requestAnimationFrame(()=>{ pending = 0; if (live) render(); });
  }
  function refresh() {
    studio.viewer.drawPlayhead();
    studio.viewer.drawTime();
    studio.viewer.follow();
  }
  function stop() {
    playing = false;
    cancelAnimationFrame(raf);
    raf = 0;
  }
  function pause() {
    video.pause();
    if (!playing) return;
    stop();
    refresh();
  }
  function seekPlayer(t) {
    const end = video.duration || server.clip.duration;
    requested = clamp(t,0,end);
    video.currentTime = Math.min(inFrame(requested,server.clip.fps),end);
    landed = video.currentTime;
  }
  function seek(t) {
    if (cropping) toggleCrop();
    if (!live) return seekPlayer(t);
    at = clamp(t,0,timeline.total);
    start = performance.now() - at*1000;
    for (const node of plane.querySelectorAll("video, audio")) node.pause(); // each starts again at its new place
    refresh();
  }
  function tick() {
    if (!playing || !shell.isConnected) return;
    at = Math.min((performance.now()-start)/1000,timeline.total);
    if (at >= timeline.total) stop();
    refresh();
    start += 1000*media.late(); // the time follows the picture, which can start late
    if (playing) raf = requestAnimationFrame(tick);
  }
  function toggle() {
    if (cropping) toggleCrop();
    if (!live) return false;
    if (playing) { pause(); return true; }
    studio.script.stopListening();
    studio.assets.stop();
    if (at >= timeline.total-.001) at = 0;
    media.allow(timeline);
    start = performance.now() - at*1000;
    playing = true;
    tick();
    return true;
  }
  function cancel() {
    if (layers.cancel()) return true;
    if (!cropping) return false;
    toggleCrop();
    return true;
  }
  function hide() { if (document.hidden && live) pause(); }
  document.addEventListener("visibilitychange",hide);
  function dispose() {
    document.removeEventListener("visibilitychange",hide);
    observer.disconnect();
    stop();
    cancelAnimationFrame(pending);
    timeline = null;
    screen = null;
    layers.clear();
    media.clear();
  }
  return { mount, sync, render, time:now, step, paused, pause, toggle, seek, prime, cancel, dispose, get live() { return live; } };
}
