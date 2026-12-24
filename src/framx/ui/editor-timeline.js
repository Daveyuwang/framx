// Direct timeline editing. Transient feedback belongs to the pointer, edits to the shared history.
import { tx } from "./i18n.js";
import { facts, h, icon, stamp, toast } from "./api.js";
import { onlyShot, parseFps, said } from "./draft.js";
import { applyDrag, countsMinutes, dragResult, editTarget, splitAt } from "./timeline-edit.js";

const TRACKS = {
  clips: [".clip.v", "data-draft", "selected"],
  overlays: [".clip.t", "data-track-overlay", "selectedOverlay"],
  subtitles: [".clip.subtitle", "data-track-subtitle", "selectedSubtitle"],
  audio: [".clip.a[data-track-audio]", "data-track-audio", "selectedAudio"],
};
const HINT = tx("timeline.dragEndsToTrimCommaAnd");
const timeLabel = t => Math.max(0,t).toFixed(3).replace(/0+$/, "").replace(/\.$/, "") + tx("ui.secondsSuffix");

export function createTimelineTools(context, studio) {
  const { draft, el, mutate, server, shell, tlBody, ui, video } = context;
  const active = () => !!server.clip && !tlBody.hidden && !shell.classList.contains("focus-view");
  const now = () => studio.stage?.time() ?? video.currentTime;
  const pause = () => { video.pause(); studio.stage?.pause(); };
  let drag = null;
  let snap = true;
  let scale = 1;
  const hint = h("span", { class: "tl-tip", id: "trim-keys" }, HINT);
  const split = h("button", { class: "small quiet", title: tx("timeline.splitAtPlayheadS"), "aria-label": tx("timeline.splitAtPlayhead"),
    "aria-keyshortcuts": "s", type: "button", onclick: razor }, icon("cut"), tx("timeline.split"));
  const magnet = h("button", { class: "small quiet", title: tx("timeline.snapToFramesEdgesAndBeats"),
    type: "button", "aria-pressed": "true", onclick: () => {
      snap = !snap;
      magnet.setAttribute("aria-pressed", String(snap));
    } }, icon("magnet"), tx("timeline.snap"));
  const fit = h("button", { class: "small quiet", type: "button", "aria-label": tx("timeline.fitTimeline"), title: tx("timeline.fitTimeline"),
    onclick: () => zoom(1) }, tx("timeline.fit"));
  const slider = h("input", { type: "range", "aria-label": tx("timeline.timelineZoom"), min: 0, max: 6, step: .05, value: 0,
    oninput: () => zoom(2 ** Number(slider.value)) });
  // At least 64×, and in a long cut far enough to tell single frames apart: 240 px for each second.
  const most = () => Math.max(6, Math.log2(240 * (ui.span || 0) / Math.max(1, tlBody.clientWidth - 68)));
  const scaleLabel = h("span", { class: "num" }, "1×");
  const tools = h("div", { class: "tl-tools", role: "group", "aria-label": tx("timeline.timelineEditing"), hidden: true },
    split, magnet, hint, h("div", { class:"tl-zoom" }, scaleLabel, slider, fit));
  const tip = h("output", { class: "trim-tip num facts", hidden: true });
  const guide = h("div", { class: "trim-guide", "aria-hidden": "true", hidden: true });
  el.timeline.insertBefore(tools, tlBody);
  shell.append(tip);
  function zoom(value, pointerX) {
    if (drag || !active()) return;
    const previous = tlBody.querySelector(".lane")?.getBoundingClientRect();
    const left = tlBody.getBoundingClientRect().left + 52;
    const width = tlBody.clientWidth - 68;
    const anchor = pointerX ?? Math.min(left + width, Math.max(left,
      previous ? previous.left + previous.width * now() / ui.span : left));
    const fraction = previous ? (anchor - previous.left) / previous.width : 0;
    scale = Math.min(2 ** most(), Math.max(1,value));
    slider.value = Math.log2(scale);
    scaleLabel.textContent = +scale.toFixed(scale < 10 ? 1 : 0) + "×";
    slider.setAttribute("aria-valuetext", scaleLabel.textContent);
    studio.viewer.drawTimeline();
    const scroller = tlBody.querySelector(".tl-scroll");
    if (scroller) {
      const w = tlBody.querySelector(".lane").getBoundingClientRect().width;
      scroller.scrollLeft = scale === 1 ? 0 : fraction * w - (anchor - left);
    }
  }
  tlBody.addEventListener("wheel", e => {
    if (!active() || !(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    zoom(scale * Math.exp(-e.deltaY * (e.deltaMode ? .10 : .004)), e.clientX);
  }, { passive: false });

  function sync() {
    tools.hidden = !active();
    split.disabled = !!ui.busy;
    if (drag && !drag.button.isConnected) cancel();
    if (tools.hidden) return;
    slider.max = most();
    for (const [kind, [selector, attr]] of Object.entries(TRACKS)) {
      for (const button of tlBody.querySelectorAll(selector)) {
        const index = Number(button.getAttribute(attr));
        const row = draft()[kind][index];
        if (!row || row.removed || (kind === "audio" && (row.lost || row.pin))) continue;
        button.classList.add("editable");
        button.dataset.editTrack = kind;
        button.setAttribute("aria-describedby", hint.id);
        if (kind === "clips" && row.take === "alternative") continue;
        for (const edge of ["start","end"]) button.append(
          h("span", { class: "track-edge", "data-edge": edge, "aria-hidden": "true" }));
      }
    }
  }

  function targetFor(btn, edge) {
    if (!active() || ui.busy || !btn) return null;
    const kind = btn.dataset.editTrack;
    const index = Number(btn.getAttribute(TRACKS[kind][1]));
    return editTarget(server.clip, draft(), ui.timeline, kind, index, edge, now());
  }

  function apply(target, result, focus) {
    const { index, kind } = target;
    if (ui.busy || !result || draft()[kind][index] !== target.row) return;
    const [selector, attr, selected] = TRACKS[kind];
    ui.selectedAudio = ui.selectedOverlay = ui.selectedSubtitle = null;
    ui[selected] = index;
    mutate(d => applyDrag(d, target, result), {
      redrawScript: studio.shell.hasScriptPane() && (kind === "clips" || kind === "audio"),
      redrawSide: ui.sideTab !== "assistant",
    });
    const button = tlBody.querySelector(selector + "[" + attr + '="' + (result.to ?? index) + '"]');
    if (focus) button?.focus({ preventScroll: true });
    button?.scrollIntoView({ block: "nearest", inline:"nearest" });
  }

  function razor() {
    if (!active() || ui.busy || drag) return;
    pause();
    const cut = splitAt(server.clip, draft(), ui.timeline, now());
    if (!cut) {
      toast(tx("timeline.placeThePlayheadInsideAClip"));
      return;
    }
    ui.selectedAudio = ui.selectedOverlay = ui.selectedSubtitle = null;
    ui.selected = cut.index;
    mutate(d => { d.clips.splice(cut.index, 1, ...cut.parts); }, {
      redrawScript: studio.shell.hasScriptPane(), redrawSide: ui.sideTab !== "assistant",
    });
    studio.clips.selectRow(cut.index + 1);
    const btn = tlBody.querySelector('.clip.v[data-draft="' + (cut.index + 1) + '"]');
    btn?.focus({ preventScroll: true });
    btn?.scrollIntoView({ block:"nearest", inline:"nearest" });
  }

  // Delete does what Remove does in an item's settings: to the item with the focus, or to the selected one while its
  // settings, the timeline with its buttons or nothing at all have the focus. Nothing on it is selected afterwards.
  function remove(e) {
    let item = e.target.closest?.(".clip");
    if (!item && (e.target.matches?.("body, .passage, .clip-item, .sound") || el.timeline.contains(e.target))) {
      const [selector, attr, key] = Object.values(TRACKS).findLast(([,, selected]) => ui[selected] != null) || TRACKS.clips;
      item = tlBody.querySelector(`${selector}[${attr}="${ui[key]}"]`);
    }
    const kind = item && Object.keys(TRACKS).find(track => item.matches(TRACKS[track][0]));
    if (!kind) return;
    const [selector, attr] = TRACKS[kind], index = Number(item.getAttribute(attr));
    const card = kind === "clips" && !draft().clips[index]; // the end card, whose lines are not a shot of the draft
    if (!card && !draft()[kind][index]) return;
    e.preventDefault();
    if (e.repeat) return;
    if (kind === "clips" && !card && onlyShot(draft(), draft().clips[index])) { toast(tx("clips.keepOne")); return; }
    pause();
    const place = [...tlBody.querySelectorAll(selector)].indexOf(item);
    ui.selectedAudio = ui.selectedOverlay = ui.selectedSubtitle = null;
    ui.selected = kind === "clips" && !card ? index : null; // the settings of a removed shot can restore it
    mutate(d => {
      if (card) d.card = d.card.map(() => "");
      else if (kind === "subtitles" || (kind === "overlays" && d.overlays[index].i === null)) d[kind].splice(index, 1);
      else d[kind][index].removed = true;
    }, {
      redrawScript: studio.shell.hasScriptPane() && (kind === "clips" || kind === "audio"),
      redrawSide: ui.sideTab !== "assistant",
    });
    const rest = tlBody.querySelectorAll(selector);
    const next = item === e.target && (rest[place] || rest[place - 1]);
    (next || tlBody.querySelector(".tl-scroll")).focus({ preventScroll: true });
  }

  function cancel() {
    const prev = drag;
    drag = null;
    if (!prev) return;
    tip.hidden = true;
    guide.hidden = true;
    prev.button.classList.remove("dragging");
    prev.button.style.cssText = prev.saved;
    if (prev.button.hasPointerCapture(prev.id)) prev.button.releasePointerCapture(prev.id);
  }

  function keydown(e) {
    if (drag && e.key === "Escape") { e.preventDefault(); cancel(); return; }
    if (drag || !active() || ui.busy || e.metaKey || e.ctrlKey) return;
    if (e.key.toLowerCase() === "s" && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      if (!e.repeat) razor();
      return;
    }
    if (["Delete","Backspace"].includes(e.key) && !e.altKey && !e.shiftKey) { remove(e); return; }
    const button = e.target.closest?.("[data-edit-track]");
    if (!button) return;
    const move = e.altKey && ["ArrowLeft","ArrowRight"].includes(e.key);
    if (!move && (e.altKey || !["Comma","Period"].includes(e.code))) return;
    const edge = move ? "move" : e.shiftKey ? "end" : "start";
    const target = targetFor(button, edge);
    if (!target) return;
    e.preventDefault();
    pause();
    const delta = (e.code === "Comma" || e.key === "ArrowLeft" ? -1 : 1) / parseFps(server.clip.fps);
    const result = dragResult(target, delta, null, true);
    if (result) apply(target, result, true);
    else toast(tx("timeline.atTheLimitOfThisClip"));
  }

  function start(e) {
    if (drag || e.button !== 0 || !e.isPrimary) return;
    const button = e.target.closest("[data-edit-track]");
    const target = targetFor(button, e.target.dataset.edge || "move");
    if (!target) return;
    const lane = button.parentElement;
    const px = lane.getBoundingClientRect().width / ui.span;
    drag = { id: e.pointerId, button, target, x: e.clientX, px, saved: button.style.cssText, moved:false };
    button.setPointerCapture(e.pointerId);
  }

  function move(e) {
    const d = drag;
    if (!d || e.pointerId !== d.id) return;
    const offset = e.clientX - d.x;
    if (!d.moved && Math.abs(offset) < (e.pointerType === "touch" ? 6 : 3)) return;
    if (!d.moved) {
      pause();
      d.moved = true;
      d.button.classList.add("dragging");
      tlBody.querySelector(".tl-over").append(guide);
    }
    const result = d.result = dragResult(d.target, offset / d.px, snap && !e.altKey ? 7 / d.px : null);
    const { start, end, to } = result || d.target;
    guide.hidden = result?.guide == null;
    if (!guide.hidden) guide.style.left = (100 * result.guide / ui.span) + "%";
    d.button.style.left = (100 * start / ui.span) + "%";
    d.button.style.width = "calc(" + (100 * (end - start) / ui.span) + "% - 2px)";
    const word = said(d.target.row) && d.target.edge !== "move";
    const where = to != null ? tx("timeline.clip") + (to + 1) : d.target.kind !== "clips" ? (countsMinutes(ui.span) ? stamp : timeLabel)(start) :
      word ? tx("timeline.wordBoundary") : tx("timeline.duration");
    tip.replaceChildren(...facts([where, timeLabel(end - start)]));
    tip.hidden = false;
    tip.style.left = Math.max(8, Math.min(innerWidth-tip.offsetWidth-8, e.clientX-tip.offsetWidth/2)) + "px";
    tip.style.top = Math.max(8, d.button.getBoundingClientRect().top-tip.offsetHeight-6) + "px";
  }

  function end(e) {
    const d = drag;
    if (!d || e.pointerId !== d.id) return;
    if (d.moved) move(e);
    cancel();
    if (!d.moved) return;
    // The synthetic click after a drag must not seek the saved movie or open a form.
    suppressClick = true;
    setTimeout(() => { suppressClick = false; }, 0);
    apply(d.target, d.result, false);
  }
  let suppressClick = false;
  tlBody.addEventListener("click", e => {
    if (suppressClick) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  tlBody.addEventListener("pointerdown", start);
  tlBody.addEventListener("pointermove", move);
  tlBody.addEventListener("pointerup", end);
  for (const type of ["pointercancel","lostpointercapture"]) tlBody.addEventListener(type,
    e => { if (drag?.id === e.pointerId) cancel(); });
  return { sync, keydown, cancel, get scale() { return scale; } };
}
