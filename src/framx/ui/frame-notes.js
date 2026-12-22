// Frame notes live in the composer until the user sends or copies the request.
import { tx } from "./i18n.js";
import { h, icon, mins } from "./api.js";

export const MAX_NOTES = 8;
const bounded = (x, max = 1) => Math.min(max, Math.max(0, x));
const outputTime = (frame, fps) => frame / fps;
function stamp(frame, fps) {
  const ms = Math.round(outputTime(frame, fps) * 1000);
  return mins(ms/1000) + "." + String(ms%1000).padStart(3, "0");
}

export function locations(notes) {
  if (!notes.length) return;
  return {version: notes[0].version, frames: notes.map(({frame, point}) => ({frame, point}))};
}

export function noteRequest(notes) {
  return notes.map(({frame, fps, point, text}, i) => {
    const where = point ? " at [" + point.join(", ") + "] from top left" : "";
    return "Note " + (i+1) + " on output frame " + frame + " (" + outputTime(frame, fps).toFixed(3) + " s)" + where + ". " + text;
  }).join("\n");
}

export function noteList(notes, edit, remove) {
  const list = h("ol", {class:"frame-notes", "aria-label":tx("frameNotes.attachedFrameNotes"), hidden:!notes.length});
  const hint = h("p", {class:"hint frame-warning", role:"alert", hidden:true});
  const rows = notes.map((note, i) => {
    const at = stamp(note.frame, note.fps);
    const name = tx("frameNotes.editFrameNote") + (i+1);
    const open = h("button", {class:"quiet small", "aria-label":name, title:note.text, onclick:()=>edit(i)},
      h("time", {}, at), h("span", {}, note.text));
    list.append(h("li", {}, open, h("button", {class:"quiet icon", "aria-label":tx("frameNotes.removeFrameNote")+(i+1),
      onclick:()=>remove(i)}, icon("x"))));
    return open;
  });
  return {list, hint, update(reason) {
    hint.hidden = !reason;
    if (hint.textContent !== reason) hint.textContent = reason;
    for (const row of rows) row.disabled = !!reason;
  }};
}

export function frameNote(clip, video, el, current, note, attach) {
  const time = video.currentTime;
  const plane = el.stage.querySelector(".stage-plane");
  const cameFrom = document.activeElement;
  const events = new AbortController();
  const { signal } = events;
  let verified = false, saving = false;
  const {fps, frames} = clip;
  const last = frames - 1;
  let frame = note?.frame ?? bounded(Math.floor(time*fps + .00001), last);
  let point = note?.point;
  const pin = h("span", {class:"frame-pin", hidden:true});
  const picture = h("button", {class:"frame-picture", "aria-label":tx("frameNotes.markAPointOnTheFrame"),
    "aria-describedby":"point-hint", disabled:true, onclick:e=>{
      if (!e.detail) { setPoint(point || [.5,.5]); return; }
      const r = picture.getBoundingClientRect();
      setPoint([(e.clientX-r.left)/r.width, (e.clientY-r.top)/r.height]);
    }, onkeydown:e=>{
      const by = e.shiftKey ? .05 : .01;
      const delta = {ArrowLeft:[-by,0],ArrowRight:[by,0],ArrowUp:[0,-by],ArrowDown:[0,by]}[e.key];
      if (!delta) return;
      e.preventDefault();
      setPoint((point || [.5,.5]).map((v,i)=>v+delta[i]));
    }}, pin);
  const hint = h("span", {id:"point-hint", class:"hint", role:"status"});
  const clear = h("button", {class:"small quiet", onclick:()=>{
    setPoint();
    picture.focus();
  }}, tx("frameNotes.clearPoint"));
  const previous = h("button", {class:"quiet icon","aria-label":tx("ui.previousFrame"),onclick:()=>move(frame-1)}, icon("previous"));
  const next = h("button", {class:"quiet icon","aria-label":tx("ui.nextFrame"),onclick:()=>move(frame+1)}, icon("next"));
  const slider = h("input", {type:"range",min:0,max:last,step:1,"aria-label":tx("frameNotes.selectFrame"),oninput:()=>move(+slider.value)});
  const timing = h("span", {class:"num"});
  const error = h("p", {class:"frame-warning hint", role:"alert", hidden:true});
  const text = h("textarea", {"aria-label":tx("frameNotes.frameNote"), rows:2, placeholder:tx("frameNotes.describeTheChange"),
    value:note?.text || "", oninput:sync, onkeydown:e=>{
      if (!e.isComposing && e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
    }});
  const submit = h("button", {class:"primary", disabled:true, onclick:save}, note ? tx("frameNotes.updateNote") : tx("frameNotes.attachNote"));
  const dismiss = h("button", {"aria-label":tx("frameNotes.closeFrameNote"), class:"quiet icon", onclick:()=>close()}, icon("x"));
  const dialog = h("dialog", {class:"frame-note", "aria-labelledby":"frame-heading","aria-modal":"false"},
    h("div",{class:"note-position"},
      h("div",{class:"field-row"},h("h3",{id:"frame-heading"},tx("frameNotes.frameNote")),timing, dismiss),
      h("div",{class:"frame-scrub"},previous, slider, next),
      h("div",{class:"field-row frame-location"},hint, clear)),
    h("div",{class:"note-body"},text,error,
      h("div", {class:"field-row frame-attach"},h("span",{class:"hint"},tx("frameNotes.reviewBeforeSending")), submit)));
  function setPoint(value) {
    point = value?.map(v=>+bounded(v).toFixed(4));
    clear.hidden = pin.hidden = !point;
    hint.textContent = tx("frameNotes.selectAPointOrCommentOn");
    if (point) {
      pin.style.left = point[0]*100 + "%";
      pin.style.top = point[1]*100 + "%";
      hint.textContent = Math.round(point[0]*100) + tx("frameNotes.across") + Math.round(point[1]*100) + tx("frameNotes.down");
      if (picture.matches(":focus-visible")) hint.textContent += tx("frameNotes.useArrowsToMove");
    }
  }
  function sync() {
    if (verified) {
      error.hidden = current();
      if (!error.hidden) error.textContent = tx("frameNotes.undoChangesToMarkThisSaved");
    }
    const ready = verified && !saving && current() && !video.error && video.readyState >= 2 && !video.seeking
      && Math.abs(video.currentTime*fps - (frame+.5)) < .51;
    picture.disabled = !ready;
    submit.disabled = !ready || !text.value.trim();
  }
  function move(n) {
    frame = bounded(n,last);
    slider.value = frame;
    timing.textContent = stamp(frame, fps) + tx("frameNotes.frame") + frame;
    slider.setAttribute("aria-valuetext", tx("frameNotes.framePrefix") + frame + tx("frameNotes.at") + stamp(frame, fps));
    previous.disabled = !frame;
    next.disabled = frame === last;
    // Seek inside the frame, away from the neighbouring cut even at 30000/1001 fps.
    if (video.readyState >= 1) video.currentTime = (frame+.5)/fps;
    sync();
  }
  function close(keep = false) {
    if (signal.aborted) return;
    events.abort();
    picture.remove();
    dialog.close();
    dialog.remove();
    if (keep || !video.isConnected || !current()) return;
    if (video.readyState >= 1) video.currentTime = time;
    cameFrom?.focus({preventScroll:true});
  }
  function expired() {
    verified = false;
    error.textContent = tx("frameNotes.couldNotOpenThisVersionReopen");
    error.hidden = false;
    sync();
  }
  // Version-check the open file descriptor. A decoded frame in the browser can outlive its file.
  async function verify() {
    try {
      const res = await fetch("/api/clips/"+clip.id+"/video?version="+encodeURIComponent(clip.version), {
        cache:"no-store", headers:{Range:"bytes=0-0"}, signal,
      });
      if (res.status!==206 || !current()) throw new Error();
      await res.arrayBuffer();
      verified = true;
      sync();
      return true;
    } catch {
      if (!signal.aborted) expired();
      return false;
    }
  }
  async function save() {
    sync();
    if (submit.disabled) return;
    saving = true;
    sync();
    const valid = await verify();
    saving = false;
    sync();
    if (!valid || submit.disabled || signal.aborted) return;
    close(true);
    attach({version:clip.version, id:clip.id, fps, frame, point, text:text.value.trim()});
  }
  document.addEventListener("keydown",e=>{
    if (e.key!=="Escape" || e.isComposing || document.querySelector("dialog:modal")) return;
    e.preventDefault();
    e.stopPropagation();
    close();
  },{signal,capture:true});
  video.addEventListener("loadedmetadata",()=>move(frame),{signal});
  video.addEventListener("error",expired,{signal});
  for (const event of ["seeked","seeking","loadeddata","canplay","timeupdate"])
    video.addEventListener(event,sync,{signal});
  // show() keeps the document interactive. The only decoder is the main saved player.
  plane.append(picture);
  el.timeline.prepend(dialog);
  dialog.show();
  move(frame);
  setPoint(point);
  verify();
  if (matchMedia("(pointer: fine)").matches) text.focus({preventScroll:true});
  return { get open() { return dialog.open; }, close, sync };
}
