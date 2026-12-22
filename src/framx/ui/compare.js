// Inspect corresponding decoded frames of a saved pair, in the parts both movies share.
import { tx } from "./i18n.js";
import {facts, h, icon} from "./api.js";

export function movieURL(side) {
  return `/api/clips/${side.id}/video?proof=${side.stamp}`;
}

const TRACKS = { video: tx("compare.shot"), overlays: tx("ui.overlay"), audio: tx("ui.audio"), subtitles: tx("ui.subtitles"),
  caption_words: tx("compare.captionWord"), subtitle_tracks: tx("ui.subtitleTrack") };
const FIELDS = {
  in: tx("clips.in"), out: tx("compare.out"), start: tx("ui.start"), end: tx("ui.end"), duration: tx("timeline.duration"),
  speed: tx("clips.speed"), gain: tx("layers.volume"), mute: tx("compare.muted"), mute_at: tx("compare.mutedParts"), text: tx("clipLibrary.text"),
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

const stretches = (value) => (!value ? tx("ui.none") : typeof value === "string" ? value
  : `${(Array.isArray(value[0]) ? value : [value]).map((part) => part.join("–")).join(", ")} s`);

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
  const show = parts.includes("mute_at") ? stretches : shown;
  const [before, after] = [edit.before, edit.after].map(value => show(toggle ? !!value : value));
  return h("li", {}, facts([label, h("s", {}, before), h("b", {}, after)]));
}

// What changed in the timeline, after any lines that came with it.
export function editLines({ edits, total_edits }, ...before) {
  return [before.length || edits.length ? h("ul", { class: "edit-lines" }, before, edits.map(editLine)) : null,
    total_edits > edits.length ? h("p", { class: "hint" }, tx("compare.showingTheFirst") + edits.length + tx("compare.changes")) : null];
}

// The same, closed to its count. More goes in the summary and under the list.
export function editList(result, summary = "", ...more) {
  const { total_edits } = result;
  return h("details",{class:"saved-notes"},
    h("summary",{}, total_edits === 1 ? tx("compare.1TimelineChange") : total_edits + tx("compare.timelineChanges"), summary),
    editLines(result), more);
}

export function savedNotes(result) {
  const {rules, coverage, changes, total_changes} = result;
  const failures = rules.filter(r => r.state !== "pass");
  const details = editList(result,
    rules.length ? (failures.length ? tx("compare.reviewProtections") : tx("compare.protectionsPassed")) : "",
    rules.filter(r=>r.state==="pass").map(r => h("p",{},r.reason)),
    changes.length ? h("ul",{class:"measured"},changes.slice(0,12).map(c=>{
      const interval = c.after_s || c.before_s;
      const label = ({mix:tx("compare.mix"), picture:tx("compare.picture"),timeline:tx("ui.timing")})[c.track] || c.track;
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

// The moment of the other movie that belongs to `at`. What only one of them has leads to the next part they share.
export function counterpart(alignment, at, wasBefore) {
  const [from, to] = wasBefore ? ["before_s", "after_s"] : ["after_s", "before_s"];
  const part = alignment.find(p => at < p[from][1]) || alignment.at(-1);
  return part ? part[to][0] + Math.max(0, at - part[from][0]) : 0;
}

export function frameViewer(result, { current, enter, leave }) {
  const step = result.alignment[0]?.frame_s;
  if (!step) return null;
  let count = 0;
  const parts = result.alignment.map(({before_s: a, after_s: b}) => {
    const part = {starts: [a[0], b[0]], first: count, count: Math.round(Math.min(a[1]-a[0], b[1]-b[0]) / step)};
    count += part.count;
    return part;
  });
  if (!count) return null;
  const partOf = k => parts.findLast(p => p.first <= k);
  const times = k => { const part = partOf(k); return part.starts.map(t => t + step * (k - part.first)); };
  // The shared frame at this moment of a movie, or the next one.
  const frameAt = (side, at) => {
    const part = parts.find(p => at < p.starts[side] + step * p.count - 1e-6) || parts.at(-1);
    return Math.min(part.first + part.count - 1, part.first + Math.max(0, Math.floor((at - part.starts[side]) / step + 1e-6)));
  };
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
    const k = +frame.value, [before, after] = times(k).map(t => t.toFixed(3));
    previous.disabled = !k;
    next.disabled = k >= count-1;
    label.textContent = (before === after ? "" : before + tx("compare.s")) + after + tx("ui.secondsSuffix");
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
    const at = times(+frame.value);
    for (const [i,video] of videos.entries()) {
      // Land inside the displayed frame even at a fractional frame rate.
      if (video.readyState >= 1) video.currentTime = at[i] + step * .5;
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
    const i = master(), other = videos[1-i], last = parts.at(-1);
    if (videos[i].currentTime >= last.starts[i] + last.count*step || videos.some(v=>v.ended)) return end();
    const k = Math.max(+frame.value, frameAt(i, videos[i].currentTime));
    const [here, there] = [times(k)[i], times(k)[1-i]];
    // Skip what only the audible movie has. Never seek it to chase the other decoder.
    if (!videos[i].seeking && here - videos[i].currentTime > step) videos[i].currentTime = here;
    const target = there + Math.max(0, videos[i].currentTime - here);
    if (!other.seeking && Math.abs(other.currentTime-target) > .065) other.currentTime = target;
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
        v.currentTime = times(+frame.value)[i];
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
      frame.value = frameAt(before ? 0 : 1, at);
      enter();
      notice.hidden = true;
      videos.forEach((v,i)=>{ if (!v.src) v.src = movieURL(sides[i]); });
      seek();
      frame.focus({preventScroll:true});
    } else {
      pause();
      leave(...times(+frame.value));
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
