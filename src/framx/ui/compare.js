// Inspect corresponding decoded frames of a saved pair. Use the shared part of both clocks.
import { tx } from "./i18n.js";
import {facts, h, icon} from "./api.js";

export function movieURL(side) {
  return `/api/clips/${side.id}/video?proof=${side.stamp}`;
}

const TRACKS = { video: tx("compare.shot"), overlays: tx("ui.overlay"), audio: tx("ui.audio"), subtitles: tx("ui.subtitles"),
  caption_words: tx("compare.captionWord") };
const FIELDS = {
  in: tx("clips.in"), out: tx("compare.out"), start: tx("ui.start"), end: tx("ui.end"), duration: tx("timeline.duration"),
  speed: tx("clips.speed"), gain: tx("layers.volume"), mute: tx("compare.muted"), text: tx("clipLibrary.text"),
  w: tx("clipLibrary.text"), position: tx("layers.position"), box: tx("layers.position"), look: tx("compare.look"),
  size: tx("ui.size"), color: tx("layers.colour"), background: tx("ui.background"), bold: tx("layers.bold"),
  fit: tx("ui.framing"), focus: tx("inspector.cropFocus"), camera: tx("compare.cameraMove"),
  transition: tx("clips.transition"), fade_in: tx("compare.fadeIn"), fade_out: tx("layers.fadeOut"),
  captions: tx("ui.captions"), caption_style: tx("inspector.captionPreset"), loudness: tx("compare.loudness"),
  voice_clean: tx("layers.cleanVoice"), stabilize: tx("clips.stabilize"), from: tx("ui.from"), to: tx("layers.to"),
};
const named = key => FIELDS[key]?.toLowerCase() || (/^\d+$/.test(key) ? String(+key + 1) : key.replaceAll("_", " "));

function shown(value) {
  if (typeof value === "boolean") return value ? tx("ui.on") : tx("ui.off");
  if (value == null) return tx("ui.none");
  if (Array.isArray(value)) return value.map(shown).join(", ");
  return typeof value === "object" ? Object.entries(value).map(([key, part]) => `${named(key)} ${shown(part)}`).join("; ") : String(value);
}

function editLine(edit) {
  const parts = edit.path.split("/").slice(1);
  const place = path => { const [, track, index] = path.split("/"); return `${TRACKS[track].toLowerCase()} ${+index + 1}`; };
  const listed = TRACKS[parts[0]] && parts[1];
  const names = (listed ? parts.slice(2) : parts).map(named);
  // A removed item is numbered as it was in the earlier version.
  const text = edit.action === "removed" && listed && !names.length ? tx("compare.original", place(edit.path))
    : [...(listed ? [place(edit.path)] : []), ...names].join(" ")
      .replace(/ title 1$/, tx("compare.headline")).replace(/ title (\d+)$/, tx("compare.line1"));
  const label = h("span", { class: "muted", title: edit.path }, text[0].toUpperCase() + text.slice(1));
  if (edit.action) {
    const removed = edit.action === "removed";
    const what = edit.action === "moved" ? tx("compare.movedFrom", place(edit.from)) : removed ? tx("ui.removed") : tx("compare.added");
    return h("li", {}, facts([label, edit.item && h(removed ? "s" : "b", {}, edit.item), h("span", { class: "muted" }, what)]));
  }
  const toggle = [edit.before, edit.after].some(value => typeof value === "boolean");
  const [before, after] = [edit.before, edit.after].map(value => shown(toggle ? !!value : value));
  return h("li", {}, facts([label, h("s", {}, before), h("b", {}, after)]));
}

// What changed in the timeline, closed to its count. More goes in the summary and under the list.
export function editList({ edits, total_edits }, summary = "", ...more) {
  return h("details",{class:"saved-notes"},
    h("summary",{}, total_edits === 1 ? tx("compare.1TimelineChange") : total_edits + tx("compare.timelineChanges"), summary),
    edits.length ? h("ul", {}, edits.map(editLine)) : null,
    total_edits > edits.length ? h("p",{class:"hint"}, tx("compare.showingTheFirst") + edits.length + tx("compare.changes")) : null,
    more);
}

export function savedNotes(result) {
  const {rules, coverage, changes, total_changes} = result;
  const failures = rules.filter(r => r.state !== "pass");
  const details = editList(result,
    rules.length ? (failures.length ? tx("compare.reviewProtections") : tx("compare.protectionsPassed")) : "",
    rules.filter(r=>r.state==="pass").map(r => h("p",{},r.reason)),
    changes.length ? h("ul",{class:"measured"},changes.slice(0,12).map(c=>{
      const interval = c.after_s || c.before_s;
      const label = ({mix:tx("compare.mix"), picture:tx("ui.picture"),timeline:tx("ui.timing")})[c.track] || c.track;
      return h("li", {}, h("span",{},label + (c.after_s ? "" : tx("compare.removedFromOriginal"))),
        h("span",{class:"num"},interval.map(t=>t.toFixed(3)).join(tx("ui.to"))+tx("ui.secondsSuffix")));
    })) : null,
    total_changes>12 ? h("p",{class:"hint"}, tx("compare.showing12Of") + total_changes + tx("compare.measuredIntervals")) : null,
    coverage.map(c => h("p",{class:"hint"},c.reason)));
  return [
    failures.map(r=>h("p",{class:"blocked"},r.state === "unknown" ? tx("ui.unverified") : "", r.reason)),
    total_changes>changes.length ? h("p",{class:"hint"}, tx("compare.showingTheFirstReviewWindowUse")) : null,
    details
  ];
}

export function frameViewer(result, { current, enter, leave }) {
  const alignment = result.alignment[0];
  if (!alignment || !alignment.frame_s) return null;
  const step = alignment.frame_s, left = alignment.before_s, right = alignment.after_s;
  const count = Math.round(Math.min(left[1]-left[0], right[1]-right[0]) / step);
  if (!count) return null;
  const sides = [result.base, result.candidate];
  const frame = h("input", {type:"range", min:0, max:count-1, step:1, value:0, "aria-label":tx("compare.comparisonFrame"),oninput:seek});
  const label = h("span", {class:"num"});
  const notice = h("p",{class:"blocked",role:"alert", hidden:true},
    tx("compare.canTLoadTheseFramesReopen"));
  const videos = sides.map((side,i) => h("video", {playsinline:true,muted:true,
    "aria-label":i ? tx("compare.afterFrame") : tx("compare.beforeFrame"), onloadedmetadata:seek,
    onerror:failed, onended:end}));
  const panes = videos.map((v,i)=>h("figure",{},v,h("figcaption",{},i ? tx("ui.after") : tx("ui.before"))));
  const divider = h("input", {type:"range", min:0, max:100, value:50, "aria-label":tx("compare.revealBeforeAndAfter"),
    oninput:()=>{canvas.style.setProperty("--reveal", divider.value+"%");}});
  const canvas = h("div",{class:"pair-images"},panes,divider);
  const split = h("button", {class:"small",hidden:true,"aria-pressed":"false",onclick:()=>{
    const show = canvas.classList.toggle("reveal");
    split.setAttribute("aria-pressed",String(show));
    split.textContent = show ? tx("compare.separateFrames") : tx("compare.splitView");
  }}, tx("compare.splitView"));
  const shift = n => {
    frame.value = +frame.value + n;
    seek();
  };
  const previous = h("button",{class:"quiet icon","aria-label":tx("ui.previousFrame"),onclick:()=>shift(-1)},icon("previous"));
  const next = h("button",{class:"quiet icon","aria-label":tx("ui.nextFrame"),onclick:()=>shift(1)},icon("next"));
  let playing = false, generation = 0, animation;
  const starts = [left[0], right[0]];
  const play = h("button",{class:"icon",disabled:true,"aria-label":tx("compare.playComparison"),onclick:togglePlayback},icon("play"));
  const audio = h("select",{"aria-label":tx("compare.comparisonAudio"),onchange:listen},
    h("option",{value:"after"},tx("compare.afterAudio")),h("option",{value:"before"},tx("compare.beforeAudio")),h("option",{value:"mute"},tx("compare.muted")));
  const panel = h("section",{class:"pair-frames",hidden:true,"aria-label":tx("compare.compareFrames")},
    canvas,notice,h("div",{class:"pair-scrub"},play,previous,frame,next),
    h("div",{class:"pair-settings"},label,audio,split));
  const button = h("button", {onclick:toggle,"aria-expanded":"false"}, tx("compare.compareFrames"));

  for (const slider of [frame, divider]) slider.addEventListener("keydown", event => {
    if (event.code !== "Space") return;
    event.preventDefault();
    if (!event.repeat) togglePlayback();
  });
  function listen() {
    for (const v of videos) v.muted = true;
    if (audio.value !== "mute") videos[master()].muted = false;
  }
  function master() {
    return audio.value === "before" ? 0 : 1;
  }
  function update() {
    const k = +frame.value, offset = step * k;
    previous.disabled = !k;
    next.disabled = k >= count-1;
    label.textContent = (left[0] === right[0] ? "" : (left[0]+offset).toFixed(3)+tx("compare.s")) +
      (right[0]+offset).toFixed(3)+tx("ui.secondsSuffix");
  }
  function pause() {
    if (!playing) return;
    playing = false;
    generation++;
    cancelAnimationFrame(animation);
    videos.forEach(v=>v.pause());
    play.setAttribute("aria-label",tx("compare.playComparison"));
    play.replaceChildren(icon("play"));
  }
  function seek() {
    if (panel.hidden) return;
    pause();
    const [a,b] = videos;
    play.disabled = !a.videoWidth || !b.videoWidth || !!a.error || !!b.error;
    split.hidden = play.disabled || a.videoWidth*b.videoHeight !== b.videoWidth*a.videoHeight;
    for (const [i,video] of videos.entries()) {
      // Land inside the displayed frame even at a fractional frame rate.
      if (video.readyState >= 1) video.currentTime = starts[i] + step * (+frame.value + .5);
    }
    update();
  }
  function failed() {
    if (panel.hidden) return;
    pause();
    play.disabled = videos.some(v => v.error);
    notice.hidden = false;
  }
  function end() {
    if (!playing) return;
    frame.value = count-1;
    seek();
  }
  function sync() {
    const i = master(), other = videos[1-i];
    const clock = videos[i].currentTime - starts[i];
    if (clock >= count*step || videos.some(v=>v.ended)) return end();
    // Never seek the audible track to chase the other decoder.
    const target = starts[1-i] + clock;
    if (!other.seeking && Math.abs(other.currentTime-target) > .065) other.currentTime = target;
    const k = Math.max(0, Math.floor(clock/step));
    if (k !== +frame.value) {
      frame.value = k;
      update();
    }
    animation = requestAnimationFrame(sync);
  }
  async function togglePlayback() {
    if (playing) return seek();
    if (panel.hidden || play.disabled) return;
    if (+frame.value === count-1) frame.value = 0;
    update();
    listen();
    const run = ++generation;
    notice.hidden = true;
    playing = true;
    play.setAttribute("aria-label",tx("compare.pauseComparison"));
    play.replaceChildren(icon("pause"));
    try {
      // Start at the frame boundary so the first audio samples aren't lost.
      await Promise.all(videos.map((v,i)=>{
        v.currentTime = starts[i] + step * +frame.value;
        return v.play();
      }));
      if (generation === run) sync();
    } catch {
      if (generation === run) failed();
    }
  }
  function toggle() {
    const opening = panel.hidden;
    panel.hidden = !opening;
    button.setAttribute("aria-expanded", String(opening));
    button.textContent = opening ? tx("compare.backToPlayer") : tx("compare.compareFrames");
    if (opening) {
      const {before, at} = current();
      frame.value = Math.floor((at-(before ? left : right)[0])/step+1e-6);
      enter();
      notice.hidden = true;
      videos.forEach((v,i)=>{ if (!v.src) v.src = movieURL(sides[i]); });
      seek();
      frame.focus({preventScroll:true});
    } else {
      pause();
      leave(left[0]+step*+frame.value,right[0]+step*+frame.value);
    }
  }
  function close() {
    pause();
    panel.hidden = true;
    for (const video of videos) {
      video.removeAttribute("src");
      video.load();
    }
  }
  return {button, panel, close};
}
