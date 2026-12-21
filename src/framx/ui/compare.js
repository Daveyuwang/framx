// Inspect corresponding decoded frames of a saved pair. Use the shared part of both clocks.
import {h, icon} from "./api.js";

export function movieURL(side) {
  return `/api/clips/${side.id}/video?proof=${side.stamp}`;
}

function editLine(edit) {
  const parts = edit.path.split("/").slice(1);
  const fields = { overlays: "Overlay", video: "Shot", audio: "Audio" };
  const list = fields[parts[0]];
  const field = (list && /^\d+$/.test(parts[1]) ?
    [list + " " + (+parts[1] + 1), ...parts.slice(2)] : parts)
    .map(s => /^\d+$/.test(s) ? String(+s + 1) : s.replaceAll("_", " ")).join(" ")
    .replace(/ title 1$/, " headline").replace(/ title (\d+)$/, " line $1");
  const label = h("span",{class:"muted",title:edit.path},field);
  return h("li", {}, label, edit.action || [h("s",{}, String(edit.before)), h("b",{}, String(edit.after))]);
}

export function savedNotes(result) {
  const {edits, rules, coverage, changes, total_changes, total_edits} = result;
  const failures = rules.filter(r => r.state !== "pass");
  const details = h("details",{class:"saved-notes"},
    h("summary",{}, total_edits === 1 ? "1 timeline change" : total_edits + " timeline changes",
      rules.length ? (failures.length ? " / Review protections" : " / Protections passed") : ""),
    edits.length ? h("ul", {}, edits.map(editLine)) : null,
    total_edits > edits.length ? h("p",{class:"hint"}, "Showing the first " + edits.length + " changes.") : null,
    rules.filter(r=>r.state==="pass").map(r => h("p",{},r.reason)),
    changes.length ? h("ul",{class:"measured"},changes.slice(0,12).map(c=>{
      const interval = c.after_s || c.before_s;
      const label = ({mix:"Mix", picture:"Picture",timeline:"Timing"})[c.track] || c.track;
      return h("li", {}, h("span",{},label + (c.after_s ? "" : " removed from original")),
        h("span",{class:"num"},interval.map(t=>t.toFixed(3)).join(" to ")+" s"));
    })) : null,
    total_changes>12 ? h("p",{class:"hint"}, "Showing 12 of " + total_changes + " measured intervals.") : null,
    coverage.map(c => h("p",{class:"hint"},c.reason)));
  return [
    failures.map(r=>h("p",{class:"blocked"},r.state === "unknown" ? "Unverified. " : "", r.reason)),
    total_changes>changes.length ? h("p",{class:"hint"}, "Showing the first review window. Use Full video to check both edits.") : null,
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
  const frame = h("input", {type:"range", min:0, max:count-1, step:1, value:0, "aria-label":"Comparison frame",oninput:seek});
  const label = h("span", {class:"num"});
  const notice = h("p",{class:"blocked",role:"alert", hidden:true},
    "Can’t load these frames. Reopen the comparison to check both files.");
  const videos = sides.map((side,i) => h("video", {playsinline:true,muted:true,
    "aria-label":i ? "After frame" : "Before frame", onloadedmetadata:seek,
    onerror:failed, onended:end}));
  const panes = videos.map((v,i)=>h("figure",{},v,h("figcaption",{},i ? "After" : "Before")));
  const divider = h("input", {type:"range", min:0, max:100, value:50, "aria-label":"Reveal before and after",
    oninput:()=>{canvas.style.setProperty("--reveal", divider.value+"%");}});
  const canvas = h("div",{class:"pair-images"},panes,divider);
  const split = h("button", {class:"small",hidden:true,"aria-pressed":"false",onclick:()=>{
    const show = canvas.classList.toggle("reveal");
    split.setAttribute("aria-pressed",String(show));
    split.textContent = show ? "Separate frames" : "Split view";
  }}, "Split view");
  const shift = n => {
    frame.value = +frame.value + n;
    seek();
  };
  const previous = h("button",{class:"quiet icon","aria-label":"Previous frame",onclick:()=>shift(-1)},icon("previous"));
  const next = h("button",{class:"quiet icon","aria-label":"Next frame",onclick:()=>shift(1)},icon("next"));
  let playing = false, generation = 0, animation;
  const starts = [left[0], right[0]];
  const play = h("button",{class:"icon",disabled:true,"aria-label":"Play comparison",onclick:togglePlayback},icon("play"));
  const audio = h("select",{"aria-label":"Comparison audio",onchange:listen},
    h("option",{value:"after"},"After audio"),h("option",{value:"before"},"Before audio"),h("option",{value:"mute"},"Muted"));
  const panel = h("section",{class:"pair-frames",hidden:true,"aria-label":"Compare frames"},
    canvas,notice,h("div",{class:"pair-scrub"},play,previous,frame,next),
    h("div",{class:"pair-settings"},label,audio,split));
  const button = h("button", {onclick:toggle,"aria-expanded":"false"}, "Compare frames");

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
    label.textContent = (left[0] === right[0] ? "" : (left[0]+offset).toFixed(3)+" s / ") +
      (right[0]+offset).toFixed(3)+" s";
  }
  function pause() {
    if (!playing) return;
    playing = false;
    generation++;
    cancelAnimationFrame(animation);
    videos.forEach(v=>v.pause());
    play.setAttribute("aria-label","Play comparison");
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
    play.setAttribute("aria-label","Pause comparison");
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
    button.textContent = opening ? "Back to player" : "Compare frames";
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
