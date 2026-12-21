// Frame notes live in the composer until the user sends or copies the request.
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
  const list = h("ol", {class:"frame-notes", "aria-label":"Attached frame notes", hidden:!notes.length});
  const hint = h("p", {class:"hint frame-warning", role:"alert", hidden:true});
  const rows = notes.map((note, i) => {
    const at = stamp(note.frame, note.fps);
    const name = "Edit frame note " + (i+1);
    const open = h("button", {class:"quiet small", "aria-label":name, title:note.text, onclick:()=>edit(i)},
      h("time", {}, at), h("span", {}, note.text));
    list.append(h("li", {}, open, h("button", {class:"quiet icon", "aria-label":"Remove frame note "+(i+1),
      onclick:()=>remove(i)}, icon("x"))));
    return open;
  });
  return {list, hint, update(reason) {
    hint.hidden = !reason;
    if (hint.textContent !== reason) hint.textContent = reason;
    for (const row of rows) row.disabled = !!reason;
  }};
}

export function frameNote(clip, time, note, attach) {
  const {fps, frames} = clip;
  const last = frames - 1;
  let frame = note?.frame ?? bounded(Math.floor(time*fps + .00001), last);
  let point = note?.point;
  const video = h("video", {preload:"auto", muted:true, playsinline:true, "aria-hidden":"true"});
  const pin = h("span", {class:"frame-pin", hidden:true});
  const picture = h("button", {class:"frame-picture", "aria-label":"Mark a point on the frame",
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
    }}, video, pin);
  const hint = h("span", {id:"point-hint", class:"hint", role:"status"});
  const clear = h("button", {class:"small quiet", onclick:()=>{
    setPoint();
    picture.focus();
  }}, "Clear point");
  const previous = h("button", {class:"quiet icon","aria-label":"Previous frame",onclick:()=>move(frame-1)}, icon("previous"));
  const next = h("button", {class:"quiet icon","aria-label":"Next frame",onclick:()=>move(frame+1)}, icon("next"));
  const slider = h("input", {type:"range",min:0,max:last,step:1,"aria-label":"Select frame",oninput:()=>move(+slider.value)});
  const timing = h("span", {class:"num"});
  const error = h("p", {class:"frame-warning hint", role:"alert", hidden:true});
  const text = h("textarea", {"aria-label":"Frame note", rows:2, placeholder:"Describe the change…",
    value:note?.text || "", oninput:sync, onkeydown:e=>{
      if (!e.isComposing && e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
    }});
  const submit = h("button", {class:"primary", disabled:true, onclick:save}, note ? "Update note" : "Attach note");
  const dialog = h("dialog", {class:"frame-note", "aria-labelledby":"frame-heading",
    onkeydown:e=>e.stopPropagation(), onclose:()=>{
      video.removeAttribute("src");
      video.load();
      dialog.remove();
    }},
    h("div", {class:"field-row"}, h("h2", {id:"frame-heading"},"Frame note"),
      timing, h("button", {"aria-label":"Close frame note",class:"quiet icon",onclick:()=>dialog.close()},icon("x"))),
    h("div", {class:"frame-screen"},picture),
    h("div", {class:"frame-scrub"},previous, slider, next), error,
    h("div", {class:"field-row frame-location"}, hint, clear),
    text,
    h("div", {class:"field-row frame-attach"},h("span", {class:"hint"},"Review in Assistant before sending."), submit));
  function setPoint(value) {
    point = value?.map(v=>+bounded(v).toFixed(4));
    clear.hidden = pin.hidden = !point;
    hint.textContent = "Select a point or comment on the whole frame.";
    if (point) {
      pin.style.left = point[0]*100 + "%";
      pin.style.top = point[1]*100 + "%";
      hint.textContent = Math.round(point[0]*100) + "% across, " + Math.round(point[1]*100) + "% down";
      if (picture.matches(":focus-visible")) hint.textContent += ". Use arrows to move.";
    }
  }
  function sync() {
    const ready = !video.error && video.readyState >= 2 && !video.seeking
      && Math.abs(video.currentTime*fps - (frame+.5)) < .51;
    picture.disabled = !ready;
    submit.disabled = !ready || !text.value.trim();
  }
  function move(n) {
    frame = bounded(n,last);
    slider.value = frame;
    timing.textContent = stamp(frame, fps) + " / Frame " + frame;
    slider.setAttribute("aria-valuetext", "Frame " + frame + " at " + stamp(frame, fps));
    previous.disabled = !frame;
    next.disabled = frame === last;
    // Seek inside the frame, away from the neighbouring cut even at 30000/1001 fps.
    if (video.readyState >= 1) video.currentTime = (frame+.5)/fps;
    sync();
  }
  function save() {
    sync();
    if (submit.disabled) return;
    dialog.close();
    attach({version:clip.version, id:clip.id, fps, frame, point, text:text.value.trim()});
  }
  video.onloadedmetadata = () => {
    const ratio = video.videoWidth/video.videoHeight;
    picture.style.aspectRatio = String(ratio);
    picture.style.width = "min(100%, " + (ratio*48) + "dvh)";
    move(frame);
  };
  video.onseeked = video.onloadeddata = video.oncanplay = sync;
  video.onerror = () => {
    sync();
    error.textContent = "Could not open this version. Reopen the saved video.";
    error.hidden = false;
  };
  move(frame);
  setPoint(point);
  document.body.append(dialog);
  dialog.showModal();
  // Chrome can reuse already-decoded video across elements despite Cache-Control: no-store.
  // Force the server to recheck the open file's version every time this dialog opens.
  video.src = "/api/clips/" + clip.id + "/video?version=" + clip.version + "&view=" + performance.now();
  if (matchMedia("(pointer: fine)").matches) text.focus();
  return dialog;
}
