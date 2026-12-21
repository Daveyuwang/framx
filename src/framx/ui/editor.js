// Editor screen: separates immutable server state (`server`) from editable draft history (`hist`),
// derives dirty & timeline blocks live, and supports Undo/Redo, Discard, and Revert.
import {
  $, ACTIVE, AGENTS, KIND, RATIO, SHAPES, SPEEDS, TRANSITIONS,
  api, clock, closePop, go, h, icon, md, mins, plural, secs, setPopClose, shape, toast, topbar, when,
} from "./api.js";
import {
  EASE_LABELS, TEXT_POSITIONS, alternativePreviewFrames, buildSaveBody, buildTakePreviewBody, cameraEnlargement, cameraSpeed,
  cameraWindow, clipChanged, clipDuration, clipPreviewFrames, cloneDraft, createDraft, createHistory, deriveTimeline,
  describeCameraMove, eased, fieldHistory, findingTargets, hasSourceRange, highlighted, isDirty, joinWords,
  playbackTarget, pushHistory, redoHistory, restyle, said, sameCamera, setHighlight, spaced, undoHistory,
} from "./draft.js";
import { renderTimeline, renderTimelineHead } from "./timeline.js";
import { createDraftPreview } from "./draft-preview.js";
import { createProposal, firstCutReview } from "./proposal.js";
import { createStoryboard } from "./storyboard.js";
import { editPrompt, copyForAgent } from "./handoff.js";
import { createVersionExport } from "./versions.js";
import { motionTitle } from "./motion-title.js";
import { subtitleEditor } from "./subtitles.js";
import { frameNote, locations, MAX_NOTES, noteList, noteRequest } from "./frame-notes.js";

const REV_BY = { agent: "Agent", user: "Your save", revert: "Revert" };
const SIDE_TABS = [
  ["assistant", "Assistant", "tab-assistant"],
  ["clip", "Inspector", "tab-settings"],
];
// Where a picture goes over the video: [x, y, width, height] as shares of the frame; it fits inside, centred.
const OPEN_KEY = "framx.inspector";
const OPEN_FIRST = ["format", "captions"];
const OPEN_FIRST_VISUAL = ["clip-item"];
const PLACES = [
  ["top-right", "Top right", [0.64, 0.04, 0.32, 0.16]],
  ["top-left", "Top left", [0.04, 0.04, 0.32, 0.16]],
  ["middle", "Middle", [0.1, 0.25, 0.8, 0.5]],
  ["full", "Whole frame", [0, 0, 1, 1]],
];
const HOLD = 2; // seconds a held frame lasts unless the user changes it
const SOFT_ENLARGEMENT = 1.5;
const FAST_MOVE = 0.12;
const round2 = (v) => Math.round(v * 100) / 100;
const round3 = (v) => Math.round(v * 1000) / 1000;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const isPictureClip = (c) => Boolean(c && !c.removed && ["clip", "sequence", "freeze", "image"].includes(c.kind) && !c.split);
const formatGain = (g) => `${g > 0 ? "+" : ""}${Math.round(g * 10) / 10} dB`;
const formatLook = (look) => Object.entries(look).map(([k, v]) => `${k} ${v}`).join(", ");
function sentenceCase(text) {
  const s = String(text || "").trim().replace(/\s*->\s*/g, " to ");
  if (!s) return "";
  const cap = s[0].toUpperCase() + s.slice(1);
  return /[.!?]$/.test(cap) ? cap : `${cap}.`;
}
function parseSize(str) {
  const m = typeof str === "string" && str.match(/^(\d+)x(\d+)$/);
  return m ? [Number(m[1]), Number(m[2])] : null;
}

export async function editor(kind, id, panel, isCurrent = () => true) {
  // Immutable/server-owned state vs user-editable draft history vs lightweight view state.
  const server = {
    run: null, agent: null, model: null, convo: [], steps: {}, progress: null, connections: null,
    picks: null, stage: null, target: null, plan: null, live: null,
    clip: null, clipId: kind === "clip" ? id : null, sentences: null, source: null, videoId: null,
    changes: null, candidates: [],
    reviewing: false, // an agent waits for this review to end
  };
  let hist = null; // { past, present, future } when a clip is loaded
  const ui = {
    scriptTab: null, sideTab: "assistant", prevSideTab: "assistant", pane: null, selected: null, selectedAudio: null, selectedOverlay: null, selectedSubtitle: null,
    query: "", busy: null, checking: null, checkError: null, shown: null, revealTimer: null, flash: null,
    es: null, span: 10, tlDrawn: 0, nowWord: null, nowRow: null,
    frameImg: null, frameKey: null, clipFrames: new Map(), camBox: "from",
    openFindings: new Set(), changesFirst: false, request: "", requestAgent: null,
    shots: false, askShot: null, syncComposer: null, notes: [], noteDialog: null,
  };

  const draft = () => hist?.present ?? null;
  const dirty = () => isDirty(server.clip, draft());

  const el = {
    script: h("section", { class: "script", "aria-label": "Clips" }),
    stage: h("section", { class: "stage", "aria-label": "Preview" }),
    side: h("section", { class: "side", "aria-label": "Assistant and inspector" }),
    timeline: h("section", { class: "timeline", "aria-label": "Timeline" }),
  };
  const mtabs = h("div", { class: "mtabs" });
  const sourceTime = h("span", { class: "muted small" });
  const sourceLine = h("p", { class: "listen-line" });
  const sourceMonitor = h("section", { class: "stage source-monitor", hidden: true, "aria-label": "Source audio" },
    h("div", {}, sourceTime, sourceLine, h("button", { class: "small", onclick: () => stopListening() }, icon("stop"), "Stop listening")));
  const shell = h("div", { class: "editor" }, el.script, el.stage, sourceMonitor, el.side, el.timeline, mtabs);
  $("view").replaceChildren(shell);
  const draftPreview = createDraftPreview(shell, editAtPlayhead);
  const versionExport = createVersionExport();
  const proposal = createProposal(shell, (result, firstCut) => {
    const st = result.state;
    server.clip = st;
    hist = createHistory(createDraft(st));
    if (!firstCut) { ui.request = ""; ui.askShot = null; ui.notes = []; }
    server.changes = result.cost ? result : null;
    ui.sideTab = "clip";
    ui.prevSideTab = "clip";
    ui.changesFirst = true;
    const offer = !!server.changes?.proposals?.length;
    if (offer) ui.pane = "side";
    loadPreview(st);
    drawAll();
    if (offer) showChanges();
    toast(result.warning || "Saved the proposed cut.", !!result.warning);
  }, (ask) => {
    server.clip.asks.push(ask);
    const convo = ui.sideTab === "assistant" && el.side.querySelector(".convo");
    if (convo) {
      convo.append(askLine(ask));
      convo.parentElement.scrollTop = convo.parentElement.scrollHeight;
    }
  });
  // Says what Send will do; drawTop keeps it in step with the draft.
  const askNote = h("p", { class: "hint", id: "ask-mode" });
  const firstReview = firstCutReview(
    job => server.clipId === job.clip && server.clip?.version === job.version && !dirty() && !ui.busy
      && !server.clip.changed && !server.clip.replaced && !proposal.dialog.open,
    id => { video.pause(); stopListening(); proposal.compare(id); },
  );
  proposal.dialog.addEventListener("close", firstReview.refresh);
  // The bar above the tracks: what the edit holds, the transport, and what to do at the playhead.
  const editSaved = h("button", { class: "small", hidden: true, title: "Open the word or clip at the playhead", onclick: () => {
    video.pause();
    if (shell.classList.contains("focus-view")) toggleViewer();
    const clips = server.clip.clips;
    editAtPlayhead(video.currentTime, clips.map((c) => [c.t, c.end]), clips.map((c) => c.mute || c.reverse ? null : c.in));
  } }, "Edit here");
  const previewDraft = h("button", { class: "small", hidden: true, onclick: () => openDraftPreview() }, icon("play"), "Preview changes");
  const unsaved = h("span", { class: "tl-unsaved num", hidden: true });
  const playBtn = h("button", { class: "play", "aria-label": "Play", onclick: togglePlay }, icon("play"));
  const nowTime = h("span", { class: "num", id: "now" }, "0:00.0");
  const totalTime = h("span", { class: "num", id: "total" });
  const cutButton = (forward) => {
    const label = forward ? "Next cut" : "Previous cut";
    const key = forward ? "]" : "[";
    return h("button", { class: "quiet icon jump", "aria-label": label, "aria-keyshortcuts": key,
      title: `${label} (${key})`, onclick: () => jumpCut(forward) }, icon(forward ? "next" : "previous"));
  };
  const addNote = h("button", { class: "quiet small add-note", "aria-label": "Add frame note", hidden: true,
    "aria-keyshortcuts": "m", title: "Add frame note (M)", onclick: () => markFrame() },
    icon("comment"), h("span", {}, "Note"));
  const focusBtn = h("button", { class: "quiet icon focus-toggle", "aria-label": "Focus viewer",
    "aria-pressed": "false", "aria-keyshortcuts": "f", title: "Focus viewer (F)", onclick: toggleViewer }, icon("expand"));
  const transport = h("div", { class: "transport", hidden: true }, nowTime, cutButton(false), playBtn, cutButton(true), totalTime);
  const tlInfo = h("div", { class: "tl-info" });
  const tlBody = h("div", { class: "tl-body" });
  const views = h("div", { class: "seg tl-modes", role: "group", "aria-label": "Edit view", hidden: true },
    ["Timeline", "Shots"].map((name, i) => h("button", { class: "small", onclick: () => {
      ui.shots = !!i;
      drawTimeline();
      drawTime();
    } }, name)));
  const board = createStoryboard({
    onSelect: (i, segment) => {
      if (i === -1) { selectPassage(segment); return; }
      video.pause();
      if (segment) seekPassage(segment);
      if (!hasScriptPane()) { ui.sideTab = ui.prevSideTab = "clip"; ui.pane = "side"; }
      selectRow(i);
      if (!hasScriptPane() && !el.side.querySelector(".clip-item")) drawSide();
      drawTabs();
    },
    onPlay: (i) => { selectRow(i); playFromClip(i); },
    onMove: (from, to) => {
      if (ui.busy) return;
      ui.selected = from;
      ui.selectedAudio = ui.selectedOverlay = null;
      mutate(n => {
        const [moved] = n.clips.splice(from, 1);
        n.clips.splice(to, 0, moved);
      }, { redrawScript: hasScriptPane(), redrawSide: ui.sideTab !== "assistant" });
    },
    onToggle: toggleRemoveClip,
    onAsk: askAboutShot,
  });
  el.timeline.append(h("div", { class: "tl-bar" }, h("div", { class: "tl-views" }, views, addNote, tlInfo),
    transport, h("div", { class: "tl-actions" }, unsaved, editSaved, previewDraft, focusBtn)), tlBody, board.root);
  // The player keeps showing the last render while a draft is unsaved.
  const savedChip = h("span", { class: "saved-chip", hidden: true, title: "The player shows the last render. Preview changes plays your edits." }, "Saved video");
  const stageNote = h("p", { class: "stage-note", role: "note", hidden: true });

  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const video = h("video", { preload: "metadata", playsinline: true });
  const source = h("video", { preload: "metadata", playsinline: true, muted: true, class: "source" });
  const sentenceAudio = h("audio", { preload: "none", hidden: true });
  shell.append(sentenceAudio);
  let listening = null;
  let raf = 0;
  let preview = null;
  function clearPreview() {
    const previous = preview;
    preview = null;
    previous?.updateControls();
  }
  function seek(t) {
    stopListening();
    clearPreview();
    video.currentTime = Math.max(0, Math.min(t, video.duration || server.clip.duration));
  }
  function jumpCut(forward) {
    if (!server.clip) return;
    video.pause();
    const t = video.currentTime;
    const cuts = server.clip.clips.map(c => c.t).filter(Number.isFinite);
    seek(forward ? cuts.find(c => c > t + .01) ?? server.clip.duration : cuts.reverse().find(c => c < t - .01) ?? 0);
  }
  function toggleViewer() {
    const focus = shell.classList.toggle("focus-view");
    focusBtn.setAttribute("aria-pressed", String(focus));
    focusBtn.title = focus ? "Show editing panels (Esc)" : "Focus viewer (F)";
    focusBtn.replaceChildren(icon(focus ? "collapse" : "expand"));
    closePop();
    drawTimeline();
  }
  function togglePlay() {
    if (video.paused) video.play().catch(() => {});
    else video.pause();
  }
  function tick() {
    if (!shell.isConnected) return;
    if (preview && !video.seeking && video.currentTime >= preview.end) {
      const end = preview.end;
      video.pause();
      seek(end);
    }
    drawPlayhead(); drawTime(); follow();
  }
  function animate() {
    tick();
    raf = video.paused || !shell.isConnected ? 0 : requestAnimationFrame(animate);
  }
  video.addEventListener("play", () => {
    if (!video.paused) stopListening();
    preview?.updateControls();
    if (!raf) raf = requestAnimationFrame(animate);
    drawTime();
  });
  video.addEventListener("pause", () => { preview?.updateControls(); tick(); });
  video.addEventListener("ended", () => { if (video.ended) clearPreview(); });
  video.addEventListener("timeupdate", tick);
  video.addEventListener("seeked", tick);
  video.addEventListener("loadedmetadata", tick);
  video.addEventListener("loadeddata", () => {
    // Swap the 480px poster for the decoded first frame, even before the first Play.
    // A time selected in the review card or in Checks takes precedence.
    if (video.paused && !video.seeking && video.currentTime === 0 && video.readyState >= 2) video.currentTime = 0;
  });

  // Mutate draft through one funnel so Undo/Redo, topbar buttons, and the live timeline stay in sync.
  function mutate(fn, redraw) {
    if (!hist || ui.busy) return;
    const next = cloneDraft(hist.present);
    const selected = next.clips[ui.selected];
    const selectedAudio = ui.selectedAudio != null ? next.audio[ui.selectedAudio] : null;
    const selectedOverlay = ui.selectedOverlay != null ? next.overlays[ui.selectedOverlay] : null;
    fn(next);
    if (selected) {
      const idx = next.clips.indexOf(selected);
      ui.selected = idx >= 0 ? idx : null;
    }
    if (selectedAudio) {
      const idx = next.audio.indexOf(selectedAudio);
      ui.selectedAudio = idx >= 0 && !selectedAudio.removed ? idx : null;
    }
    if (selectedOverlay) {
      const idx = next.overlays.indexOf(selectedOverlay);
      ui.selectedOverlay = idx >= 0 && !selectedOverlay.removed ? idx : null;
    }
    hist = pushHistory(hist, next);
    drawDraft(redraw);
  }

  function drawDraft({ redrawScript = false, redrawSide = false, keepSide = false } = {}) {
    drawTop();
    drawTimeline();
    if (redrawScript) drawScript();
    else syncPassageRows();
    if (redrawSide || ui.sideTab === "checks" || (!keepSide && ui.sideTab === "clip" && server.clip && !el.side.contains(document.activeElement))) drawSide();
    else drawSectionValues();
    follow();
  }

  function draftField(value, apply, parse = String, onUpdate = null) {
    const edit = fieldHistory(value, apply);
    let lastValid = value ?? "";
    function update(e) {
      const input = e.currentTarget;
      if (!hist || ui.busy || input.validity.badInput) return;
      const nextValue = parse(input.value);
      if (nextValue === undefined) return;
      lastValid = nextValue;
      const next = edit.update(hist, nextValue);
      if (next === hist) return;
      hist = next;
      drawDraft({ keepSide: el.side.contains(input) });
      if (onUpdate) onUpdate(nextValue);
    }
    const props = {
      value: value ?? "",
      oninput: update,
      onchange: (e) => { update(e); edit.finish(); },
      onblur: (e) => {
        const input = e.currentTarget;
        if (input.validity.badInput || parse(input.value) === undefined) input.value = String(lastValid ?? "");
        edit.finish();
      },
    };
    Object.defineProperty(props, "sync", {
      value: (v) => { lastValid = v ?? ""; edit.sync(v); },
      enumerable: false,
    });
    return props;
  }

  function numberValue(text) {
    return text === "" ? undefined : Number(text);
  }

  function stepHistory(redo, fromButton = false) {
    if (!hist || ui.busy) return;
    const next = redo ? redoHistory(hist) : undoHistory(hist);
    if (next === hist) return;
    const prevSel = ui.selected;
    closePop();
    hist = next;
    ui.selected = !hasScriptPane() && next.present.clips.length
      ? Math.min(prevSel ?? 0, next.present.clips.length - 1)
      : null;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    drawAll();
    if (fromButton) {
      const live = (name) => $("top").querySelector(`[aria-label="${name}"]:not(:disabled)`);
      (live(redo ? "Redo" : "Undo") || live(redo ? "Undo" : "Redo"))?.focus();
    }
    toast(redo ? "Redid change." : "Undid last change.");
  }

  function discardDraft() {
    if (!server.clip || !dirty() || ui.busy) return;
    const prevSel = ui.selected;
    closePop();
    hist = createHistory(createDraft(server.clip));
    ui.selected = !hasScriptPane() && hist.present.clips.length
      ? Math.min(prevSel ?? 0, hist.present.clips.length - 1)
      : null;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    drawAll();
    toast("Discarded unsaved changes.");
  }

  const onKey = (e) => {
    if (!shell.isConnected || !isCurrent()) return;
    if (e.defaultPrevented || document.querySelector("dialog[open]")) return;
    const activeEl = document.activeElement;
    const tag = activeEl?.tagName;
    const inTextField = tag === "TEXTAREA" || (tag === "INPUT" && !["checkbox", "radio", "range", "button", "submit"].includes(activeEl.type));
    const inField = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
    if (listening && (e.key === "Escape" || (e.key === " " && !inField && tag !== "BUTTON"))) {
      e.preventDefault();
      stopListening();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && !inTextField && server.clip) {
      e.preventDefault();
      stepHistory(e.shiftKey);
      return;
    }
    if (e.ctrlKey && !e.metaKey && !e.altKey && !inField && !listening && server.clip
      && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      const selRow = activeEl?.closest?.(".passage.selected");
      const selIdx = selRow ? Number(selRow.dataset.k) : ui.selected;
      const c = selIdx != null ? draft()?.clips[selIdx] : null;
      if ((selRow || !hasScriptPane()) && c && !c.removed && c.alternative?.fits && !ui.busy) {
        e.preventDefault();
        toggleAlternative(selIdx, true);
        if (selRow) el.script.querySelector(`.passage[data-k="${selIdx}"]`)?.focus({ preventScroll: true });
        else if (activeEl?.closest?.(".clip-alt-toggle")) el.side.querySelector('.clip-item .clip-alt-toggle')?.focus({ preventScroll: true });
        return;
      }
    }
    if (inField || listening || !server.clip || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key.toLowerCase() === "m" && !e.repeat && !addNote.hidden && !addNote.disabled) {
      e.preventDefault();
      markFrame();
      return;
    }
    if (e.key.toLowerCase() === "f" || (e.key === "Escape" && shell.classList.contains("focus-view"))) {
      e.preventDefault();
      toggleViewer();
      focusBtn.focus({ preventScroll: true });
      return;
    }
    if (e.key === "[" || e.key === "]") {
      e.preventDefault();
      jumpCut(e.key === "]");
      return;
    }
    if (e.key === " " && tag !== "BUTTON") {
      e.preventDefault();
      togglePlay();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (tag === "BUTTON" && !e.target.closest(".transport, .tracks")) return;
      e.preventDefault();
      seek(video.currentTime + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 / (server.clip.fps || 30) : 1));
    }
  };
  let lastWidth = 0;
  const timelineSize = new ResizeObserver(() => {
    if (!shell.isConnected || tlBody.clientWidth === lastWidth) return;
    lastWidth = tlBody.clientWidth;
    drawTimeline();
    drawTime();
  });
  timelineSize.observe(tlBody);
  const onLeave = (e) => { if (dirty()) e.preventDefault(); };

  let peers;
  function teardown() {
    versionExport.dispose();
    ui.noteDialog?.close();
    timelineSize.disconnect();
    peers?.close();
    stopListening();
    draftPreview.reset();
    firstReview.close();
    proposal.cleanup();
    clearTimeout(ui.revealTimer);
    if (ui.es) { ui.es.close(); ui.es = null; }
    removeEventListener("keydown", onKey);
    removeEventListener("beforeunload", onLeave);
    cancelAnimationFrame(raf);
    raf = 0;
    for (const v of [video, source, sentenceAudio]) { v.pause(); v.removeAttribute("src"); v.load(); }
  }

  let clipSeq = 0, retrying = false;

  // Initial load
  try {
    if (kind === "run") {
      const run = await api(`runs/${id}`);
      if (!isCurrent()) { teardown(); return; }
      server.run = run;
      server.agent = run.agent;
      server.videoId = run.video_id;
      for (const ev of run.events) apply(ev, false);
      if (server.clipId) await loadClip(server.clipId, false, true);
      if (!isCurrent()) { teardown(); return; }
      if (ACTIVE.includes(run.status)) listen(run.events.length);
    } else {
      await loadClip(id, false, true);
      if (!isCurrent()) { teardown(); return; }
      if (panel === "settings" || panel === "export" || panel === "assistant") {
        ui.sideTab = panel === "assistant" ? "assistant" : "clip";
        ui.prevSideTab = ui.sideTab;
        ui.pane = "side";
      } else if (panel === "checks") {
        ui.sideTab = "checks";
        ui.pane = "side";
      }
      const last = server.clip.runs[0];
      if (!panel && !last && !server.clip.asks?.length && !hasScriptPane()) {
        ui.sideTab = ui.prevSideTab = "clip";
      }
      if (last) {
        const run = await api(`runs/${last.id}`);
        if (!isCurrent()) { teardown(); return; }
        server.run = run;
        server.agent = run.agent;
        for (const ev of run.events) if (ev.kind !== "clip") apply(ev, false); else noteCandidate(ev);
        if (ACTIVE.includes(run.status)) listen(run.events.length);
      }
    }
  } catch (err) {
    teardown();
    throw err;
  }
  addEventListener("keydown", onKey);
  addEventListener("beforeunload", onLeave);
  if (!server.clip && server.videoId) loadTranscript();
  drawAll();
  if (panel === "export" && server.clip) showSetting('[data-sec="export"] > summary');

  // A launch acknowledgement belongs to this click, not to an earlier tab that may have closed.
  if (kind === "clip" && server.clipId === id) {
    const ticket = window.__framxLaunch;
    const start = window.__framxStart === null ? null : Number(window.__framxStart);
    window.__framxLaunch = window.__framxStart = null;
    const matched = /^(at|frame)-(\d+)-(\d+)$/.exec(panel);
    if (matched) {
      const [, unit, value, version] = matched;
      const valid = unit === "at" || (server.clip.fps && +value < server.clip.frames);
      if (valid && version === server.clip.version && !server.clip.changed && !server.clip.replaced && !server.clip.outside?.length) {
        seek(unit === "frame" ? (+value + .5) / server.clip.fps : +value / 1000);
      } else toast("This clip changed. Search the library again to find that moment.", true);
    } else if (Number.isFinite(start)) seek(start);
    if (ticket) api(`clips/${id}/opened`, { ticket }).catch(() => {});
    if (typeof BroadcastChannel !== "undefined") {
      peers = new BroadcastChannel(`framx-clip-${id}`);
      const started = performance.now();
      peers.onmessage = ({ data }) => {
        if (!isCurrent() || !shell.isConnected || server.clipId !== id) return;
        if (data.request) {
          // A different review can have its own waiting agent. Never redirect its Done action.
          const matches = data.eid === window.__framxEid && data.version === server.clip.version;
          if (matches) window.focus();
          if (matches && document.hasFocus() && Number.isFinite(data.start) && !dirty() && !proposal.dialog.open) seek(data.start);
          peers.postMessage({ reply: data.request, unsaved: dirty() || proposal.dialog.open,
            focused: document.hasFocus() && matches });
        } else if (ticket && data.reply === ticket && performance.now() - started < 1500) {
          // Browsers may decline focus. Leave the fresh editor usable in that case.
          if (data.focused && document.hidden && !dirty() && !proposal.dialog.open && history.length === 1) window.close();
          else if (data.unsaved) toast("Another tab has unsaved changes. This tab shows the saved cut.", true);
        }
      };
      if (ticket) peers.postMessage({ request: ticket, eid: window.__framxEid, version: server.clip.version, start });
    }
  }

  function listen(from) {
    if (ui.es) ui.es.close();
    ui.es = new EventSource(`/api/runs/${server.run.id}/events?from=${from - 1}`);
    ui.es.onmessage = (m) => { apply(JSON.parse(m.data), true); };
    ui.es.onerror = () => {
      if (server.run && !ACTIVE.includes(server.run.status) && ui.es) {
        ui.es.close();
        ui.es = null;
      }
    };
  }

  function apply(ev, live) {
    switch (ev.kind) {
      case "status":
        if (live && server.run) server.run.status = ev.status;
        break;
      case "progress":
        if (!server.progress) server.convo.push({ type: "index" });
        server.progress = ev;
        break;
      case "indexed":
        if (!server.progress) server.convo.push({ type: "index" });
        server.progress = { frac: 1, msg: ev.speech === false ? `${plural(ev.shots, "shot")}, not transcribed` : plural(ev.sentences, "sentence") };
        if (live) loadTranscript();
        break;
      case "user":
        server.convo.push({ type: "user", text: ev.text, at: ev.t });
        break;
      case "agent":
        server.model = ev.model;
        break;
      case "say":
        server.convo.push({ type: "say", text: ev.text, error: ev.error });
        break;
      case "step": {
        const known = server.steps[ev.id];
        server.steps[ev.id] = { ...(known || {}), ...ev, began: known ? known.began : ev.t };
        if (!known) {
          const lastItem = server.convo[server.convo.length - 1];
          if (lastItem && lastItem.type === "steps") lastItem.ids.push(ev.id);
          else server.convo.push({ type: "steps", ids: [ev.id] });
        }
        if (live && ev.tool === "check_video" && ev.state === "done" && server.clip) refreshCheck(false);
        break;
      }
      case "cuts": {
        const before = server.picks || [];
        server.picks = ev.cuts;
        server.stage = ev.stage;
        server.live = "picks";
        if (ev.target) server.target = ev.target;
        if (!live || server.clip || calm.matches) { ui.shown = ev.cuts.length; break; }
        let same = 0;
        while (same < before.length && same < ev.cuts.length
          && Math.abs(before[same][0] - ev.cuts[same][0]) < 0.05
          && Math.abs(before[same][1] - ev.cuts[same][1]) < 0.05) same++;
        ui.shown = Math.min(ui.shown ?? 0, same);
        clearTimeout(ui.revealTimer);
        ui.revealTimer = setTimeout(reveal, 60);
        break;
      }
      case "plan":
        server.plan = ev;
        server.live = "plan";
        break;
      case "brief-review":
        if (kind === "run" && !ui.pane && !ev.skipped) ui.pane = "side";
        firstReview.watch(ev);
        break;
      case "clip": {
        noteCandidate(ev);
        // A run that makes several candidates opens the first; the others wait in the switcher.
        const several = (server.run?.outputs?.length || 0) > 1;
        if (several && server.clipId && ev.id !== server.clipId) break;
        if (live && (dirty() || ui.busy)) break;
        server.clipId = ev.id;
        if (live) loadClip(ev.id, true);
        break;
      }
      case "changes":
        server.convo.push({ type: "changes", data: ev });
        server.changes = ev;
        ui.changesFirst = false;  // an agent's edit, not a save made in this view
        break;
      case "done":
        if (!server.clipId && ev.ok && ev.text && server.convo.at(-1)?.text !== ev.text) {
          server.convo.push({ type: "say", text: ev.text });
        }
        server.convo.push({ type: "done", ok: ev.ok, text: ev.text, secs: ev.secs });
        if (ui.es) { ui.es.close(); ui.es = null; }
        if (live && server.clipId && !dirty() && !ui.busy) loadClip(server.clipId, true);
        if (live && server.run?.status === "waiting") { ui.sideTab = "assistant"; ui.prevSideTab = "assistant"; ui.pane = "side"; }
        else if (live && ev.ok) toast(server.candidates.length > 1 ? `${server.candidates.length} clips are ready for review.`
          : server.clipId ? "The clip is ready for review." : "The agent finished.");
        break;
    }
    if (live) { drawSide(); drawScript(); drawStage(); drawTimeline(); drawTop(); drawTabs(); }
  }

  function noteCandidate(ev) {
    if (!server.candidates.some((x) => x.id === ev.id)) server.candidates.push({ id: ev.id, output: ev.output });
  }

  function candidateSwitch() {
    if (server.candidates.length < 2) return null;
    const outputs = server.run?.outputs || [];
    const paired = server.run?.compare_prompt && outputs.length === 2 && server.candidates.every(x => outputs.includes(x.output));
    const name = letter => paired ? (letter === "A" ? "A Brief" : "B Idea") : `Clip ${letter}`;
    const letter = (x, k) => String.fromCharCode(65 + (outputs.includes(x.output) ? outputs.indexOf(x.output) : k));
    const list = server.candidates.map((x, k) => ({ ...x, letter: letter(x, k) })).sort((a, b) => a.letter.localeCompare(b.letter));
    return h("div", { class: paired ? "seg candidates paired" : "seg candidates", role: "group", "aria-label": "Candidate clips" }, list.map((x) => h("button", {
      type: "button", "aria-pressed": String(x.id === server.clipId), title: x.output.split("/").pop(),
      onclick: () => {
        if (x.id === server.clipId) return;
        if (dirty()) { toast("Save or discard your edits before you open another clip.", true); return; }
        go(`#/clip/${x.id}`);
      },
    }, name(x.letter))));
  }

  function shownPicks() { return server.picks ? server.picks.slice(0, ui.shown ?? server.picks.length) : null; }

  function reveal() {
    if (!server.picks || server.clip || ui.shown >= server.picks.length) return;
    const was = new Set(picked(shownPicks()).keys());
    ui.shown += 1;
    const now = picked(shownPicks());
    const fresh = [...now.keys()].filter((i) => !was.has(i));
    ui.flash = new Set(fresh);
    drawScript();
    drawStage();
    drawTimeline();
    const first = Math.min(...fresh);
    if (Number.isFinite(first)) el.script.querySelector(`.sentence[data-i="${first}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    ui.revealTimer = setTimeout(reveal, 420);
  }

  async function loadClip(cid, draw = true, rethrow = false) {
    const seq = ++clipSeq;
    try {
      const eid = window.__framxEid;
      const st = await api(`clips/${cid}${eid ? `?eid=${encodeURIComponent(eid)}` : ""}`);
      if (seq !== clipSeq || !shell.isConnected || !isCurrent()) return;
      // A late clip or done event must never reset a draft edited while the request was in flight.
      if (draw && (dirty() || ui.busy)) return;
      if (server.clipId !== cid) ui.selectedSubtitle = null;
      server.clip = st;
      server.clipId = cid;
      server.reviewing = !!st.reviewing;
      hist = createHistory(createDraft(st));
      if (!ui.scriptTab || (ui.scriptTab === "source" && !dirty())) ui.scriptTab = "clip";
      loadPreview(st);
      if (draw) drawAll();
    } catch (err) {
      if (rethrow) throw err;
      if (shell.isConnected) toast(err.message, true);
    }
  }

  async function loadTranscript() {
    const id = server.videoId, clip = server.clip;
    if (!id) return;
    const hadScript = hasScriptPane();
    try {
      const v = await api(`videos/${id}${clip ? "?words=1" : ""}`);
      if (!shell.isConnected || server.videoId !== id || server.clip !== clip) return;
      if (v.sentences || v.indexed) {
        server.sentences = v.sentences || [];
        server.source = v;
        if (hadScript !== hasScriptPane()) { drawAll(); return; }
        const hasSourceTab = !!el.script.querySelector('[data-tab="source"]');
        if (!clip || ui.scriptTab === "source" || hasSourceTab !== !!server.sentences.length) drawScript();
        drawTimeline();
      } else if (clip) {
        server.sentences = [];
        server.source = v;
        if (hadScript !== hasScriptPane()) drawAll();
        else drawScript();
      }
    } catch {
      if (clip && shell.isConnected && server.videoId === id && server.clip === clip) {
        server.sentences = [];
        if (hadScript !== hasScriptPane()) drawAll();
        else drawScript();
      }
    }
  }

  function picked(cuts) {
    const out = new Map();
    if (!cuts || !server.sentences) return out;
    cuts.forEach(([s, e], k) => {
      for (const x of server.sentences) {
        const overlap = Math.min(e, x.e) - Math.max(s, x.s);
        if (overlap > 0.5 * (x.e - x.s) && !out.has(x.i)) out.set(x.i, { k: k + 1, first: !([...out.values()].some((v) => v.k === k + 1)) });
      }
    });
    return out;
  }

  function clipCuts() {
    const d = draft();
    if (!d) return null;
    return d.clips.filter((c) => !c.removed && c.kind === "clip" && c.source_id === server.videoId && (c.speed || 1) === 1).map((c) => [c.in, c.out]);
  }

  // ----- drawing -----
  function hasScriptPane() {
    if (server.clip) return server.clip.clips.some((c) => c.words.length) || (server.sentences?.length || 0) > 0;
    return Boolean(server.run?.talk !== false && (server.videoId || server.sentences?.length || server.picks?.length));
  }

  function syncLayout() {
    const scriptVisible = hasScriptPane();
    shell.classList.toggle("no-script", !scriptVisible);
    el.script.hidden = !scriptVisible;
    if (!scriptVisible && server.clip && ui.selected == null && draft()?.clips.length) ui.selected = 0;
  }

  function drawAll() { syncLayout(); drawTop(); drawStage(); drawTimeline(); drawSide(); drawScript(); drawTabs(); follow(); }

  function scriptHasWords() {
    return !server.clip || server.clip.clips.some((c) => c.words.length);
  }

  function tabs(list, current, onPick, label, controls = null) {
    return h("div", { class: "tabs", role: "tablist", "aria-label": label }, list.map(([v, t, tabId]) =>
      h("button", {
        type: "button",
        role: "tab",
        id: tabId || null,
        "data-tab": v,
        "aria-selected": String(v === current),
        "aria-controls": controls || null,
        onclick: () => onPick(v),
      }, t)));
  }

  function buildChecksPill(active, onPick, controls = null) {
    if (!server.clip) return null;
    const check = server.clip.check;
    const checking = ui.checking === server.clip.version;
    const n = check?.findings?.length || 0;
    let cls = "check-pill";
    let label;
    let title;
    if (checking) {
      cls += " checking";
      label = [h("span", { class: "spin" }), "Checking…"];
      title = "Checking the clip";
    } else if (check && n > 0) {
      cls += " warn";
      label = [h("span", { class: "dot warn" }), h("span", { class: "num" }, plural(n, "issue"))];
      title = `Checks: ${plural(n, "issue")} to review`;
    } else if (check) {
      cls += " ok";
      label = [h("span", { class: "dot ok" }), "Ready"];
      title = "Checks passed";
    } else {
      label = "Checks";
      title = "Open checks";
    }
    return h("button", {
      type: "button",
      class: cls,
      id: controls ? "tab-checks" : null,
      "data-tab": "checks",
      "aria-pressed": String(active),
      "aria-controls": controls || null,
      title,
      onclick: () => onPick("checks"),
    }, label);
  }

  function toggleChecksPanel(fromMobile = false) {
    if (ui.sideTab === "checks" && (!fromMobile || shell.dataset.pane === "side")) {
      ui.sideTab = ui.prevSideTab || "assistant";
    } else {
      if (ui.sideTab !== "checks") ui.prevSideTab = ui.sideTab;
      ui.sideTab = "checks";
      if (fromMobile) ui.pane = "side";
    }
    drawSide();
    drawTabs();
  }

  function buildSideHead() {
    return h("div", { class: "side-head" },
      tabs(SIDE_TABS, ui.sideTab, (v) => { ui.sideTab = v; ui.prevSideTab = v; drawSide(); drawTabs(); }, "Panels", "side-panel"),
      buildChecksPill(ui.sideTab === "checks", () => toggleChecksPanel(false), "side-panel"));
  }

  function drawSideTabs() {
    const old = el.side.querySelector(":scope > .side-head");
    const focusedTab = old && old.contains(document.activeElement)
      ? document.activeElement.closest?.("[data-tab]")?.dataset.tab
      : null;
    const next = buildSideHead();
    if (old) old.replaceWith(next);
    else el.side.prepend(next);
    if (focusedTab) next.querySelector(`[data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
  }

  function drawTabs() {
    syncLayout();
    const scriptVisible = hasScriptPane();
    let pane = ui.pane || (scriptVisible && server.clip ? "script" : "side");
    if (!scriptVisible && pane === "script") pane = "side";
    if (listening && pane === "side" && mtabs.offsetWidth) stopListening();
    shell.dataset.pane = pane;
    shell.classList.toggle("awaiting-reply", !server.clip && server.run?.status === "waiting");
    const focusedTab = mtabs.contains(document.activeElement)
      ? document.activeElement.closest?.("[data-tab]")?.dataset.tab
      : null;
    const current = pane === "script" ? "script" : ui.sideTab;
    const scriptName = scriptHasWords() ? "Clip script" : "Clips";
    const list = [
      ...(scriptVisible ? [["script", scriptName]] : []),
      ["assistant", "Assistant"],
      ["clip", "Inspector"],
    ];
    mtabs.replaceChildren(h("div", { class: "side-head" },
      tabs(list, current, (v) => {
        if (v === "script") ui.pane = "script";
        else { ui.pane = "side"; ui.sideTab = v; ui.prevSideTab = v; drawSide(); }
        drawTabs();
      }, "Panels"),
      buildChecksPill(pane === "side" && ui.sideTab === "checks", () => toggleChecksPanel(true))));
    if (focusedTab) mtabs.querySelector(`[data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
  }

  function title() {
    return server.clip?.name || server.clip?.output?.split("/").pop() || server.run?.purpose
      || server.run?.video?.split("/").pop() || (server.run ? "New scene" : "Clip");
  }

  function shotStageMessage(c, num) {
    if (!c?.shot || c.shot.status === "ok") return "";
    const codes = new Set((c.shot.reasons || []).map((r) => r.code));
    const proj = c.shot.project ? c.shot.project.split("/").pop() : c.shot.id;
    if (codes.has("frames_changed")) {
      return `Clip ${num} frames changed on disk since this cut was rendered. Save and render to update.`;
    }
    if (codes.has("source_changed")) {
      return `Clip ${num} source project (${proj}) changed after its take was rendered.`;
    }
    if (codes.has("timing_moved") || codes.has("protect_trimmed") || codes.has("range_outside")) {
      return `Clip ${num} shot timing changed. Check its marks before rendering.`;
    }
    if (c.shot.status === "preview" || codes.has("preview")) {
      return `Clip ${num} shows a preview render of ${proj}.`;
    }
    return "";
  }

  function updateStageNote() {
    if (!server.clip) {
      stageNote.textContent = "";
      stageNote.hidden = true;
      return;
    }
    // Priority 1: external modification notices.
    const outside = server.clip.outside?.length ? server.clip.outside.join("; ") : "";
    let note = server.clip.changed
      ? "Changed outside framx after rendering. Ask the agent to adopt that change before you save here."
      : server.clip.replaced ? "Changed outside framx to another length or size. Ask the agent to render it again."
      : outside ? `Changed outside framx after rendering (${outside}). Save and Revert render it without that change.` : "";
    const d = draft();
    if (!note && d) {
      // Priority 2: active clip under the playhead (or selected clip while paused).
      const selIdx = video.paused && ui.selected != null ? ui.selected : -1;
      const selClip = selIdx >= 0 && !d.clips[selIdx]?.removed ? d.clips[selIdx] : null;
      let focusIdx = selClip ? selIdx : -1;
      let focusClip = selClip;
      if (!focusClip) {
        const { r } = atPlayhead();
        if (r >= 0 && !d.clips[r]?.removed) {
          focusIdx = r;
          focusClip = d.clips[r];
        }
      }
      if (focusClip?.shot && focusClip.shot.status !== "ok") {
        note = shotStageMessage(focusClip, focusIdx + 1);
      }
      // Priority 3: any other non-removed clip in the edit is stale or preview.
      if (!note) {
        const stale = [];
        const previews = [];
        d.clips.forEach((c, idx) => {
          if (c.removed || !c.shot || c.shot.status === "ok") return;
          if (c.shot.status === "needs_refresh") stale.push({ c, num: idx + 1 });
          else if (c.shot.status === "preview") previews.push({ c, num: idx + 1 });
        });
        if (stale.length === 1) note = shotStageMessage(stale[0].c, stale[0].num);
        else if (stale.length > 1) note = `${stale.length} linked shots need a refresh before final delivery.`;
        else if (previews.length === 1) note = shotStageMessage(previews[0].c, previews[0].num);
        else if (previews.length > 1) note = `${previews.length} linked shots use preview renders.`;
      }
    }
    if (stageNote.textContent !== note) stageNote.textContent = note;
    stageNote.hidden = !note;
  }

  function drawTop() {
    const loaded = !!server.clip;
    firstReview.refresh();
    const isDirtyNow = dirty();
    const askText = !server.clip ? "Your reply continues this conversation."
      : isDirtyNow ? "The agent will use your unsaved draft."
      : "";
    askNote.textContent = askText;
    askNote.hidden = !askText;
    ui.syncComposer?.();
    board.root.inert = !!ui.busy;
    previewDraft.hidden = savedChip.hidden = !loaded || !isDirtyNow;
    editSaved.hidden = !loaded || isDirtyNow;
    addNote.hidden = !server.clip?.frames || !server.clip.fps || isDirtyNow || server.clip.changed ||
      server.clip.replaced || !!server.clip.outside?.length;
    addNote.disabled = !!ui.busy || ACTIVE.includes(server.run?.status);
    previewDraft.disabled = editSaved.disabled = !!ui.busy;
    updateStageNote();
    const crumb = [h("a", { href: "#/" }, "Library"), " / ", h("b", {}, title())];
    if (!loaded) { topbar({ crumb, actions: [candidateSwitch()] }); return; }
    const waiting = server.reviewing;
    // One primary action: hand the review back as it is, or save the edit, which hands it back too.
    const primary = waiting && !isDirtyNow && !ui.busy
      ? h("button", { class: "primary", onclick: finishReview }, "Done reviewing")
      : h("button", { class: "primary", "aria-label": ui.busy || "Save and render",
        title: waiting && !ui.busy ? "Renders the clip and tells your agent the review is done" : null,
        disabled: !isDirtyNow || !!ui.busy, onclick: () => saveEdit() },
      ui.busy ? [h("span", { class: "spin" }), h("span", { class: "save-detail" }, ui.busy)]
        : h("span", {}, "Save", h("span", { class: "save-detail" }, " and render")));
    topbar({
      crumb,
      actions: [
        candidateSwitch(),
        waiting ? h("span", { class: "waiting" }, h("span", { class: "dot ok" }), h("span", { class: "label" }, "Your agent is waiting")) : null,
        server.clip.compared_to && !isDirtyNow && !server.clip.changed && !server.clip.replaced
          ? h("button", { class: "quiet compare-saved", "aria-label": "Compare versions",
            title: "Compare with " + server.clip.compared_to, disabled: !!ui.busy,
            onclick: () => { video.pause(); stopListening(); proposal.saved(server.clip); } },
            icon("compare"), h("span", {class:"label"}, "Compare")) : null,
        isDirtyNow ? h("button", { class: "quiet", disabled: !!ui.busy, onclick: discardDraft }, "Discard") : null,
        h("button", { class: "quiet icon", title: "Undo (Cmd+Z)", "aria-label": "Undo", disabled: !!ui.busy || !hist?.past.length, onclick: () => stepHistory(false, true) }, icon("undo")),
        h("button", { class: "quiet icon", title: "Redo (Cmd+Shift+Z)", "aria-label": "Redo", disabled: !!ui.busy || !hist?.future.length, onclick: () => stepHistory(true, true) }, icon("redo")),
        h("button", { class: "quiet icon", title: "Show in Finder", "aria-label": "Show in Finder",
          onclick: () => api("reveal", { path: server.clip.output }).catch((err) => toast(err.message, true)) }, icon("folder")),
        primary,
      ],
    });
  }

  async function finishReview() {
    try {
      const result = await api(`clips/${server.clip.id}/done`, { eid: window.__framxEid || null });
      server.reviewing = false;
      if (shell.isConnected) drawTop();
      toast(result.notified ? "Review sent back to your agent." : "That review is no longer waiting.");
    } catch (err) { toast(err.message, true); }
  }

  async function toggleReference() {
    try {
      if (server.clip.reference_id) {
        await api("forget", { id: server.clip.reference_id });
        if (!shell.isConnected) return;
        server.clip.reference_id = null;
        toast("Removed from reference cuts.");
      } else {
        const r = await api("examples", { clip_id: server.clipId });
        if (!shell.isConnected) return;
        server.clip.reference_id = r.example.id;
        toast("Saved as a reference cut for future clips.");
      }
      if (ui.sideTab === "clip") drawSide();
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
  }

  function keepScroll(pane, fill) {
    const old = el[pane].querySelector(".pane");
    const top = old ? old.scrollTop : 0;
    fill();
    const now = el[pane].querySelector(".pane");
    if (now) now.scrollTop = top;
  }

  function drawScript() {
    if (!hasScriptPane()) {
      stopListening();
      ui.nowWord = ui.nowRow = null;
      el.script.replaceChildren();
      return;
    }
    const tab = ui.scriptTab || (server.clip ? "clip" : "source");
    const focusedTab = el.script.querySelector(':scope > .tabs')?.contains(document.activeElement)
      ? document.activeElement.closest?.('[role="tab"]')?.dataset.tab
      : null;
    ui.nowWord = ui.nowRow = null;
    keepScroll("script", () => {
      const hasWords = scriptHasWords();
      const scriptName = hasWords ? "Clip script" : "Clips";
      el.script.setAttribute("aria-label", scriptName);
      const spoken = server.sentences ? server.sentences.length > 0 : server.run ? server.run.talk !== false : !!server.videoId;
      const activeTab = spoken ? tab : "clip";
      const pane = h("div", {
        class: "pane",
        id: "script-panel",
        role: "tabpanel",
        "aria-labelledby": `tab-script-${activeTab}`,
      });
      const list = [
        ["clip", scriptName, "tab-script-clip"],
        ...(spoken ? [["source", "Source transcript", "tab-script-source"]] : []),
      ];
      el.script.replaceChildren(tabs(list, activeTab, (v) => { ui.scriptTab = v; drawScript(); },
        hasWords ? "Script view" : "Clips view", "script-panel"), pane);
      if (tab === "source" && spoken) drawSource(pane);
      else { stopListening(); drawClipScript(pane); }
    });
    if (focusedTab) el.script.querySelector(`.tabs [data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
    drawPassageTimes();
    follow();
  }

  function labelListenButton(button, sentence) {
    const active = listening?.sentence.i === sentence.i;
    const label = `${active ? "Stop listening to" : "Listen to"} “${sentence.text}” at ${mins(sentence.s)}`;
    button.title = label;
    button.setAttribute("aria-label", label);
    button.classList.toggle("listening", active);
    button.replaceChildren(icon(active ? "stop" : "play"), mins(sentence.s));
  }

  function stopListening() {
    if (!listening) return;
    const { sentence } = listening;
    listening = null;
    sentenceAudio.pause();
    const restoreFocus = sourceMonitor.contains(document.activeElement);
    sourceMonitor.hidden = true;
    el.stage.hidden = false;
    const button = el.script.querySelector(`.sentence[data-i="${sentence.i}"] .listen`);
    if (button) {
      labelListenButton(button, sentence);
      if (restoreFocus) button.focus({ preventScroll: true });
    }
  }

  async function listenTo(sentence, button) {
    const same = listening?.sentence.i === sentence.i;
    stopListening();
    if (same) return;
    video.pause();
    const take = { sentence };
    listening = take;
    sourceTime.textContent = `Source audio at ${mins(sentence.s)}`;
    sourceLine.textContent = sentence.text;
    el.stage.hidden = true;
    sourceMonitor.hidden = false;
    labelListenButton(button, sentence);
    const url = `/api/videos/${server.videoId}/sentence-audio?i=${sentence.i}`;
    try {
      if (sentenceAudio.getAttribute("src") !== url || sentenceAudio.error) sentenceAudio.src = url;
      else sentenceAudio.currentTime = 0;
      await sentenceAudio.play();
    } catch (err) {
      if (listening !== take) return;
      stopListening();
      if (err.name !== "AbortError") toast("Could not play the original recording.", true);
    }
  }

  sentenceAudio.addEventListener("ended", () => { if (sentenceAudio.ended) stopListening(); });
  sentenceAudio.addEventListener("error", () => {
    if (listening && sentenceAudio.error) { stopListening(); toast("Could not play the original recording.", true); }
  });

  function drawSource(pane) {
    if (!server.sentences) {
      pane.append(h("div", { class: "status-line" }, server.progress && server.progress.frac < 1 ? h("span", { class: "spin" }) : null,
        server.progress && server.progress.frac < 1 ? "The transcript appears when indexing finishes." : "Loading the transcript…"));
      return;
    }
    const results = h("div", { class: "source-list" });
    const renderRows = () => {
      const cuts = server.clip ? clipCuts() : shownPicks();
      const marks = picked(cuts);
      const q = ui.query.trim().toLowerCase();
      const list = server.sentences.filter((x) => !q || x.text.toLowerCase().includes(q));
      const rough = !server.clip && server.stage === "rough";
      const nodes = list.length
        ? list.slice(0, 600).map((x) => {
          const m = marks.get(x.i);
          const listen = h("button", { class: "quiet listen", onclick: (e) => listenTo(x, e.currentTarget) });
          labelListenButton(listen, x);
          return h("div", {
            class: `sentence${m ? " in" : ""}${m && rough ? " rough" : ""}${ui.flash?.has(x.i) && !calm.matches ? " flash" : ""}`,
            "data-i": x.i,
          },
          listen,
          h("span", {}, x.text),
          m && m.first ? h("span", { class: "k", title: `Passage ${m.k}` }, String(m.k))
            : server.clip && !m ? h("button", {
              class: "quiet add", title: "Add this sentence to the clip",
              "aria-label": `Add “${x.text.slice(0, 40)}” to the clip`,
              onclick: () => addSentence(x),
            }, icon("add")) : h("span"));
        })
        : [h("p", { class: "muted small" }, "Nothing said matches. Try other words.")];
      results.replaceChildren(...nodes);
      if (listening && !results.querySelector(`[data-i="${listening.sentence.i}"]`)) stopListening();
      ui.flash = null;
    };
    const find = h("input", {
      type: "search", class: "find", placeholder: "Search what is said", value: ui.query, "aria-label": "Search the transcript",
      oninput: (e) => { ui.query = e.target.value; renderRows(); },
    });
    pane.append(find, results);
    renderRows();
  }

  function addSentence(x) {
    const source = server.source;
    const words = source.words?.slice(Math.max(0, x.w0 - source.context), x.w1 + source.context + 1) || [];
    mutate((d) => {
      d.clips.push({
        i: null, kind: "clip", source: source.path, source_id: server.videoId,
        first: x.w0, last: x.w1, words, text: x.text, in: x.s, out: x.e,
        d: x.e - x.s, speed: 1, transition: null, removed: false,
      });
    }, { redrawScript: false });
    showPassage(draft().clips.length - 1);
  }

  function playFromClip(i) {
    const clips = draft()?.clips;
    const c = clips?.[i];
    if (!c) return;
    if (dirty() && !c.removed) {
      const activePos = clips.slice(0, i).filter((row) => !row.removed).length;
      const derivedNow = ui.timeline || deriveTimeline(server.clip, draft());
      const totalDur = derivedNow.total || server.clip.duration || 0;
      const bounds = totalDur > 10 ? clipPreviewBounds(i, 1) : null;
      if (bounds) {
        openRangePreview(bounds, activePos, {
          title: `Draft preview, clip ${i + 1}`,
          onFullPreview: () => openDraftPreview(activePos, 0, true),
        });
      } else {
        openDraftPreview(activePos);
      }
    } else {
      seek(c.t ?? server.clip.clips[c.i]?.t ?? 0);
      video.play().catch(() => {});
    }
  }

  function toggleRemoveClip(i) {
    mutate((n) => { n.clips[i].removed = !n.clips[i].removed; }, {
      redrawScript: hasScriptPane(),
      redrawSide: ui.sideTab !== "assistant",
    });
    if (hasScriptPane()) {
      el.script.querySelector(`.passage[data-k="${i}"] .tools button:last-child`)?.focus({ preventScroll: true });
    } else {
      el.side.querySelector(".clip-item-action")?.focus({ preventScroll: true });
    }
  }

  function drawClipScript(pane) {
    if (!server.clip) {
      if (server.live === "plan" && server.plan) {
        server.plan.clips.forEach((c, k) => pane.append(h("div", { class: `passage${server.plan.stage === "rough" ? " rough" : ""}` },
          h("span", { class: "k" }, String(k + 1)),
          h("div", {}, h("div", { class: "passage-head num" }, secs(c.d)),
            h("p", { class: "words" }, c.card ? `Title card: ${c.name}` : c.out ? `${c.name}, ${c.in.toFixed(2)} to ${c.out.toFixed(2)} s` : c.name)))));
        return;
      }
      const marks = shownPicks() || [];
      if (!marks.length) {
        pane.append(h("p", { class: "muted small" }, server.run && ACTIVE.includes(server.run.status)
          ? "Clips appear here as the agent picks them." : "No clips yet."));
        return;
      }
      marks.forEach(([s, e], k) => {
        const text = (server.sentences || []).filter((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s)).map((x) => x.text);
        pane.append(h("div", { class: `passage${server.stage === "rough" ? " rough" : ""}` },
          h("span", { class: "k" }, String(k + 1)),
          h("div", {}, h("div", { class: "passage-head num" }, `${mins(s)} in the talk, ${secs(e - s)}`),
            h("p", { class: "words" }, joinWords(text) || "…"))));
      });
      return;
    }

    const d = draft();
    const list = d.clips;
    const derived = ui.timeline || deriveTimeline(server.clip, d);
    const beatChoices = [...new Set([
      ...(Array.isArray(d.story) ? d.story : []),
      ...list.map((x) => (typeof x.story === "string" ? x.story.trim() : "")),
    ].filter(Boolean))];
    pane.append(h("datalist", { id: "story-beats-list" }, beatChoices.map((b) => h("option", { value: b }))));
    list.forEach((c, i) => {
      const tools = h("span", { class: "tools" },
        h("button", { class: "quiet icon", disabled: c.removed && c.t === undefined && server.clip.clips[c.i]?.t === undefined,
          title: "Play from here", "aria-label": "Play from here", onclick: () => playFromClip(i) }, icon("play")),
        h("button", { class: "quiet icon", disabled: i === 0, title: "Move up", "aria-label": "Move up", onclick: () => swap(i, i - 1, "Move up") }, icon("up")),
        h("button", { class: "quiet icon", disabled: i === list.length - 1, title: "Move down", "aria-label": "Move down", onclick: () => swap(i, i + 1, "Move down") }, icon("down")),
        h("button", { class: "quiet", onclick: () => toggleRemoveClip(i) }, c.removed ? "Restore" : "Remove"));
      let body;
      if (!said(c)) body = mediaBody(c, i);
      else {
        body = h("p", { class: "words" });
        if (!c.words.length) body.textContent = c.text;
        c.words.forEach((w, j) => {
          const inside = w.k >= c.first && w.k <= c.last;
          const fixed = d.fixes[`${c.source}|${w.k}`]?.text;
          const b = h("button", {
            class: `w${inside ? " in" : ""}${fixed !== undefined || w.fixed ? " fixed" : ""}${w.unsure ? " unsure" : ""}`,
            type: "button", disabled: c.removed,
            title: w.unsure ? "The transcript was unsure of this word: listen to it" : null,
            "data-word": w.k, "data-s": w.s, "data-e": w.e,
          }, fixed ?? w.w);
          b.onclick = (e) => openPop(e.currentTarget, i, w);
          body.append(b, c.words[j + 1] && spaced(w.w, c.words[j + 1].w) ? " " : "");
        });
      }
      const storyText = !c.removed && typeof c.story === "string" ? c.story.trim() : "";
      const storyEl = h("span", { class: "passage-story", title: storyText || null, hidden: !storyText }, storyText);
      const time = h("span", { class: "passage-time" }, c.removed ? "Removed" : "");
      const rough = !c.removed && clipChanged(server.clip, c);
      const row = h("div", {
        class: `passage${c.removed ? " removed" : ""}${rough ? " rough" : ""}${ui.selected === i ? " selected" : ""}`,
        "data-k": i, "data-i": c.i ?? "", role: "group", tabindex: -1, "aria-label": `Clip ${i + 1}`,
        // Keyboard focus selects the row. A pointer selects on click, so nothing moves under a press.
        onfocusin: (e) => { if (e.target.matches(":focus-visible") && !e.target.matches("input, select, textarea")) selectRow(i); },
      },
      h("span", { class: "k" }, String(i + 1)),
      h("div", {}, h("div", { class: "passage-head num" }, storyEl, time, optionNote(c, i, derived), tools), body, clipOptions(c, i, derived)));
      // In the capture phase, so the row settles before a word opens its menu.
      row.addEventListener("click", () => selectRow(i), true);
      pane.append(row);
    });
    if (d.card.some((x) => x.trim())) {
      pane.append(h("div", { class: "passage" }, h("span", { class: "k card" }, icon("film")),
        h("div", {}, h("div", { class: "passage-head num" }, "End card"),
          h("p", { class: "words" }, d.card.filter((x) => x.trim()).join(" / ")))));
    }
    pane.append(h("p", { class: "hint", style: { marginTop: "12px" } }, list.some(said)
      ? "Click a word to start or end its clip there, leave it out, or fix its spelling. Grey words sit just outside the cut."
      : server.sentences?.length && list.some(c => c.kind === "clip" && c.speed !== 1)
        ? "Trim retimed clips using source times. Open Source transcript to hear the original recording."
        : "Change a clip’s times here, or open Shots to reorder clips."));
  }

  function shotReasonText(shot, r) {
    if (r.code === "preview") {
      const [mw, mh] = r.media_size || shot.media_size || [0, 0];
      const [fw, fh] = r.final_size || shot.size || [0, 0];
      const sizeStr = mw !== fw || mh !== fh
        ? `${mw}x${mh} scaled ${r.scale ?? round2(Math.max(fw / (mw || 1), fh / (mh || 1)))}x to ${fw}x${fh}`
        : `${mw}x${mh}`;
      return `Preview frames (${sizeStr}). Render final frames before handing over.`;
    }
    if (r.code === "frames_changed") {
      if (r.detail?.includes("missing")) return "Frames missing or unreadable on disk. Check the source files and render again.";
      return "Frames changed on disk since this cut was prepared. Save and render to update.";
    }
    if (r.code === "source_changed") {
      const names = (r.paths || []).map((p) => p.split("/").pop()).join(", ");
      if (names) {
        if (r.missing?.length && r.missing.length === (r.paths || []).length) return `Project inputs missing: ${names}.`;
        return `Project inputs changed: ${names}.`;
      }
      return sentenceCase(r.detail);
    }
    return sentenceCase(r.detail);
  }

  function shotDetails(c) {
    if (c.removed || !c.shot) return null;
    const shot = c.shot;
    const projName = shot.project ? shot.project.split("/").pop() : null;
    let idLine = projName
      ? `From ${projName}, take ${shot.take} (${shot.stage})`
      : `Shot ${shot.id}, take ${shot.take} (${shot.stage})`;
    if (shot.stage === "preview" && shot.media_size && shot.size
      && (shot.media_size[0] !== shot.size[0] || shot.media_size[1] !== shot.size[1])) {
      idLine += `, ${shot.media_size[0]}x${shot.media_size[1]} for ${shot.size[0]}x${shot.size[1]}`;
    }
    const markEntries = Object.entries(shot.marks || {});
    const marksEl = markEntries.length
      ? h("div", { class: "shot-marks" }, h("span", {}, "Marks:"), ...markEntries.map(([name, t]) => (
        t != null && Number.isFinite(t)
          ? h("button", {
            type: "button", class: "small num",
            onclick: (e) => { e.stopPropagation(); video.pause(); seek(t); },
          }, `${name} ${clock(t)}`)
          : h("span", { class: "muted" }, `${name} outside clip`)
      )))
      : null;
    const warnEl = shot.status !== "ok" && shot.reasons?.length
      ? h("div", { class: "notice warn", role: "note" }, shot.reasons.map((r) => h("p", {}, shotReasonText(shot, r))))
      : null;
    return h("div", { class: "shot-details" },
      h("span", { class: "shot-id", title: shot.project || idLine }, idLine),
      marksEl, warnEl);
  }

  function formatSpeed(v) {
    return `${+Number(v).toFixed(2)}x`;
  }

  function timingFields(c, idx, name) {
    const num = (value, label, applyVal) => h("input", {
      type: "number", step: 0.01, min: 0, "aria-label": label, disabled: c.removed,
      ...draftField(+(+value).toFixed(2), (n, v) => applyVal(n.clips[idx], v), numberValue),
    });
    return hasSourceRange(c) ? [
      num(c.in, `Start of ${name} in its file, seconds`, (x, v) => { x.in = v; }),
      num(c.out, `End of ${name} in its file, seconds`, (x, v) => { x.out = v; }),
    ] : [num(c.newD ?? c.d, `Length of ${name}, seconds`, (x, v) => { x.d = x.newD = v; })];
  }

  function mediaBody(c, idx) {
    const name = c.kind === "title" ? c.title.join(" / ") : c.label.split(" [")[0];
    const [start, end] = timingFields(c, idx, name);
    const times = h("div", { class: "times" }, end ? ["From", start, "to", end, "s"] : ["Lasts", start, "s"]);
    return h("div", { class: "media-row" },
      c.t !== undefined ? h("img", { class: "shot", alt: "", loading: "lazy", src: `/api/clips/${server.clipId}/thumb?t=${(c.t + c.d / 2).toFixed(2)}&v=${server.clip.version}` }) : null,
      h("div", {}, h("b", {}, name), h("span", { class: "kind" }, `${KIND[c.kind]}${c.mute === false ? ", with its sound" : ""}`),
        c.made ? h("span", { class: "kind made", title: "From the record of how this file was made, beside it" }, sourceNote(c.made)) : null),
      times, shotDetails(c));
  }

  // A source note with each web address shortened to its site's name, linked to the full address.
  function sourceNote(text) {
    return text.split(/(https?:\/\/[^\s,]+)/).map((part) => {
      if (!/^https?:\/\//.test(part)) return part;
      let site = part;
      try { site = new URL(part).hostname.replace(/^www\./, ""); } catch { /* keep the address as written */ }
      return h("a", { href: part, target: "_blank", rel: "noreferrer", title: part, onclick: (e) => e.stopPropagation() }, site);
    });
  }

  function selectRow(i) {
    if (ui.selected === i && ui.selectedAudio === null && ui.selectedOverlay === null && ui.selectedSubtitle === null) return;
    ui.selectedSubtitle = null;
    ui.selected = i;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    for (const row of el.script.querySelectorAll(".passage[data-k]")) row.classList.toggle("selected", +row.dataset.k === i);
    syncPassageRows();
    updateStageNote();
    drawTime();
    if (ui.sideTab === "clip" && server.clip) drawSide();
  }

  function splitEligibility(d, i) {
    const c = d?.clips[i];
    const activeList = (d?.clips || []).map((row, idx) => ({ row, idx })).filter(({ row }) => !row.removed);
    const pos = activeList.findIndex(({ idx }) => idx === i);
    const prev = pos > 0 ? activeList[pos - 1] : null;
    const next = pos >= 0 && pos < activeList.length - 1 ? activeList[pos + 1] : null;
    const splitEligible = Boolean(c && !c.removed && c.kind === "clip" && !c.mute && (c.speed || 1) === 1 && !c.reverse);
    const jBlocked = !splitEligible || !prev ? "ineligible"
      : c.transition?.type
        ? "Remove the transition on this cut to add a J-cut"
        : prev.row.l_cut > 0
          ? `Clip ${prev.idx + 1} already has an L-cut on this cut`
          : prev.row.kind === "clip" && !prev.row.mute && ((prev.row.speed || 1) !== 1 || prev.row.reverse)
            ? `Clip ${prev.idx + 1} plays at another speed or in reverse`
            : null;
    const lBlocked = !splitEligible || !next ? "ineligible"
      : next.row.transition?.type
        ? "Remove the transition on the next cut to add an L-cut"
        : next.row.j_cut > 0
          ? `Clip ${next.idx + 1} already has a J-cut on this cut`
          : next.row.kind === "clip" && !next.row.mute && ((next.row.speed || 1) !== 1 || next.row.reverse)
            ? `Clip ${next.idx + 1} plays at another speed or in reverse`
            : null;
    return { pos, prev, next, splitEligible, jBlocked, lBlocked };
  }

  function clipSoundsBlock(c, i, derived, scopeEl = el.script) {
    if (c.removed) return null;
    const sounds = attachedSoundsFor(i, derived);
    if (!sounds.length) return null;
    return h("div", { class: "clip-sounds" },
      h("span", {}, "Attached sounds"),
      ...sounds.map(({ raw: a, derived: da, audioIdx }) => {
        const level = a.under != null ? `${a.under} dB under` : `${a.gain > 0 ? "+" : ""}${a.gain} dB`;
        return h("div", { class: "clip-sound-item", "data-clip-sound": audioIdx },
          h("span", { class: "clip-sound-name", title: a.name }, a.name),
          a.removed
            ? h("span", { class: "muted" }, "Removed")
            : da?.lost
              ? h("span", { class: "clip-sound-lost" }, "Lost its moment")
              : h("span", { class: "num" }, `at ${mins(a.pin.at)}`),
          h("span", { class: "num" }, level),
          h("span", { class: "clip-sound-actions" },
            h("button", {
              type: "button", class: "quiet small",
              "aria-label": `Show ${a.name} in Sound settings`,
              onclick: () => showSetting(`[data-audio="${audioIdx}"]`),
            }, "Sound"),
            h("button", {
              type: "button", class: "quiet small",
              "aria-label": `${a.removed ? "Restore" : "Remove"} ${a.name}`,
              onclick: () => {
                mutate((n) => { n.audio[audioIdx].removed = !n.audio[audioIdx].removed; }, { redrawScript: hasScriptPane(), redrawSide: true });
                const sel = scopeEl === el.side
                  ? `.clip-item .clip-sound-item[data-clip-sound="${audioIdx}"] .clip-sound-actions button:last-child`
                  : `.passage[data-k="${i}"] .clip-sound-item[data-clip-sound="${audioIdx}"] .clip-sound-actions button:last-child`;
                scopeEl.querySelector(sel)?.focus({ preventScroll: true });
              },
            }, a.removed ? "Restore" : "Remove")));
      }));
  }

  function syncPassageRows() {
    const d = draft();
    if (!server.clip || !d || (ui.scriptTab && ui.scriptTab !== "clip")) return;
    const derived = ui.timeline || deriveTimeline(server.clip, d);
    for (const row of el.script.querySelectorAll(".passage[data-k]")) {
      const i = Number(row.dataset.k);
      const c = d.clips[i];
      if (!c) continue;
      row.classList.toggle("rough", !c.removed && clipChanged(server.clip, c));
      const head = row.querySelector(".passage-head");
      if (head) {
        const oldOpts = head.querySelector(".passage-opts");
        const nextOpts = optionNote(c, i, derived);
        if (oldOpts && nextOpts) oldOpts.replaceWith(nextOpts);
        else if (oldOpts) oldOpts.remove();
        else if (nextOpts) {
          const tools = head.querySelector(".tools");
          if (tools) head.insertBefore(nextOpts, tools);
          else head.append(nextOpts);
        }
      }
      const optsWrap = row.querySelector(".clip-opts");
      if (optsWrap && !optsWrap.querySelector(".clip-sounds")?.contains(document.activeElement)) {
        const oldSounds = optsWrap.querySelector(".clip-sounds");
        const nextSounds = clipSoundsBlock(c, i, derived);
        if (oldSounds && nextSounds) oldSounds.replaceWith(nextSounds);
        else if (oldSounds) oldSounds.remove();
        else if (nextSounds) optsWrap.append(nextSounds);
      }
    }
  }

  function attachedSoundsFor(clipIdx, derived) {
    const d = draft();
    const c = d?.clips[clipIdx];
    if (!d || !c || c.removed) return [];
    const byIdx = new Map((derived?.audio || []).map((a) => [a.draftAudioIndex, a]));
    const out = [];
    d.audio.forEach((raw, audioIdx) => {
      if (!raw.pin) return;
      if (!raw.removed) {
        const da = byIdx.get(audioIdx);
        if (da && da.ownerDraftIndex === clipIdx) out.push({ raw, derived: da, audioIdx });
      } else {
        const ancClip = raw.anchor?.clip;
        const matches = ancClip != null
          ? (c.i === ancClip && c.source === raw.pin.source)
          : (c.source === raw.pin.source);
        if (matches) out.push({ raw, derived: null, audioIdx });
      }
    });
    return out;
  }

  function describeClipZoom(zoom) {
    if (!Array.isArray(zoom) || zoom.length !== 2) return "";
    const [z0, z1] = zoom;
    if (z1 > z0 + 0.02) return `Push in ${z1.toFixed(1)}x`;
    if (z0 > z1 + 0.02) return z1 <= 1.02 ? "Pull out" : `Pull out to ${z1.toFixed(1)}x`;
    return z0 > 1.02 ? `Zoom ${z0.toFixed(1)}x` : "";
  }

  function framingSummaryText(c) {
    if (c.camera) {
      const move = describeCameraMove(c.camera);
      const easeName = (EASE_LABELS[c.camera.ease || "ease_in_out"] || "Slow start and end").toLowerCase();
      return `${move}${move === "Fixed frame" || move.startsWith("Hold ") ? "" : `, ${easeName}`}`;
    }
    if (Array.isArray(c.zoom) && c.zoom.length === 2) {
      return `Zoom ${c.zoom[0].toFixed(1)}x to ${c.zoom[1].toFixed(1)}x`;
    }
    if (c.own_focus === "follow") return "Follow";
    if (Array.isArray(c.own_focus)) return "Custom crop";
    if (c.own_fit) return `Fit ${({ pad: "bars", blur: "blur", crop: "crop", auto: "automatic" }[c.own_fit] || c.own_fit)}`;
    return "Default";
  }

  // What a clip's options and status are set to, shown while its row is not selected.
  function optionNote(c, i, derived) {
    if (c.removed) return null;
    const warns = [];
    const notes = [];
    if (c.shot?.status === "needs_refresh") {
      const codes = new Set((c.shot.reasons || []).map((r) => r.code));
      if (codes.has("frames_changed")) warns.push("Stale");
      else if (codes.has("source_changed")) warns.push("Source changed");
      else if (codes.has("timing_moved") || codes.has("protect_trimmed") || codes.has("range_outside")) warns.push("Timing changed");
    }
    const sounds = attachedSoundsFor(i, derived).filter((s) => !s.raw.removed);
    const lostCount = sounds.filter((s) => s.derived?.lost).length;
    const activeCount = sounds.length - lostCount;
    if (lostCount === 1) warns.push("Sound lost its moment");
    else if (lostCount > 1) warns.push(`${lostCount} sounds lost their moment`);

    if (c.shot?.status === "preview") notes.push("Preview");
    if (c.alternative) notes.push(c.take === "alternative" ? "Alternative active" : "Has alternative");
    if (c.camera) {
      const camText = describeCameraMove(c.camera);
      if (camText) notes.push(camText);
    }
    const { pos, jBlocked, lBlocked } = splitEligibility(draft(), i);
    if (c.kind !== "title" && pos > 0 && c.transition?.type) {
      notes.push(`${TRANSITIONS.find(([v]) => v === c.transition.type)?.[1] || c.transition.type} ${secs(c.transition.d)}`);
    }
    if (c.kind !== "title" && (c.speed || 1) !== 1) notes.push(formatSpeed(c.speed));
    if (c.j_cut > 0 && !jBlocked) notes.push(`J-cut ${secs(c.j_cut)}`);
    if (c.l_cut > 0 && !lBlocked) notes.push(`L-cut ${secs(c.l_cut)}`);
    if (activeCount > 0) notes.push(plural(activeCount, "sound"));

    let lookTitle = "";
    if (!c.camera) {
      const zText = describeClipZoom(c.zoom);
      if (zText) notes.push(zText);
    }
    if (c.look && Object.keys(c.look).length) {
      notes.push("Graded");
      lookTitle = formatLook(c.look);
    }
    if (!c.mute && typeof c.gain === "number" && Math.abs(c.gain) >= 0.05) {
      notes.push(formatGain(c.gain));
    }
    if (!c.camera && c.own_fit) {
      notes.push({ pad: "Fit: bars", blur: "Fit: blur", crop: "Fit: crop", auto: "Fit: automatic" }[c.own_fit] || `Fit: ${c.own_fit}`);
    }
    if (!c.camera) {
      if (c.split) notes.push("Split crop");
      else if (c.own_focus === "follow") notes.push("Follow");
      else if (Array.isArray(c.own_focus)) notes.push("Custom crop");
    }

    if (!warns.length && !notes.length) return null;
    const titleParts = [...warns, ...notes];
    const fullTitle = `${titleParts.join(", ")}${lookTitle ? ` (${lookTitle})` : ""}`;
    return h("span", { class: "passage-opts", title: fullTitle },
      warns.length ? h("span", { class: "opt-warn" }, warns.join(", ")) : null,
      warns.length && notes.length ? ", " : null,
      notes.length ? notes.join(", ") : null);
  }

  function parseSplitSeconds(text) {
    if (text === "") return null;
    const v = Number(text);
    if (!Number.isFinite(v) || v < 0 || v > 5) return undefined;
    return v === 0 ? null : round2(v);
  }

  function toggleAlternative(idx, announce = false) {
    const c = draft()?.clips[idx];
    if (!c || c.removed || !c.alternative?.fits || ui.busy) return;
    const nextTake = c.take === "alternative" ? "original" : "alternative";
    mutate((n) => { n.clips[idx].take = nextTake; }, { redrawScript: true, redrawSide: true });
    if (announce) {
      toast(nextTake === "alternative" ? `Switched clip ${idx + 1} to alternative.` : `Switched clip ${idx + 1} to original.`);
    }
  }

  function clipPreviewBounds(idx, padSec = 0) {
    const d = draft();
    if (!d || !server.clip) return null;
    return clipPreviewFrames(server.clip, d, idx, padSec, ui.timeline);
  }

  function openRangePreview(bounds, clipIndex = 0, opts = {}) {
    if (!validSubtitles()) return;
    stopListening();
    video.pause();
    const body = {
      ...buildSaveBody(server.clip, draft()),
      version: server.clip.version,
      ...(bounds ? { preview_frames: bounds } : {}),
    };
    draftPreview.open(server.clip.id, body, clipIndex, 0, true, opts);
  }

  function compareAlternative(idx) {
    const d = draft();
    const c = d?.clips[idx];
    if (!c?.alternative?.fits || ui.busy) return;
    const bounds = alternativePreviewFrames(server.clip, d, idx, ui.timeline);
    const buildBodyForTake = (take) => buildTakePreviewBody(server.clip, draft(), idx, take, bounds);
    stopListening();
    video.pause();
    const activeTake = c.take || "original";
    draftPreview.open(server.clip.id, buildBodyForTake(activeTake), null, 0, true, {
      title: `Compare clip ${idx + 1} in context`,
      compare: {
        clipIndex: idx,
        activeTake,
        buildBodyForTake,
        onUseTake: (take) => {
          if ((draft()?.clips[idx]?.take || "original") !== take) {
            mutate((n) => { n.clips[idx].take = take; }, { redrawScript: hasScriptPane(), redrawSide: true });
          }
          const scopeEl = hasScriptPane() ? el.script : el.side;
          const altSel = hasScriptPane() ? `.passage[data-k="${idx}"] .clip-alt-toggle` : '.clip-item .clip-alt-toggle';
          scopeEl.querySelector(altSel)?.focus({ preventScroll: true });
        },
      },
    });
  }

  function openFramingEditor(idx) {
    ui.selected = idx;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    for (const row of el.script.querySelectorAll(".passage[data-k]")) row.classList.toggle("selected", +row.dataset.k === idx);
    updateStageNote();
    drawTime();
    ui.pane = "side";
    ui.sideTab = "clip";
    ui.prevSideTab = "clip";
    drawSide();
    const sec = el.side.querySelector('details[data-sec="framing"]');
    if (!sec) return;
    sec.open = true;
    const target = sec.querySelector('.sec-body button:not(:disabled), .sec-body input:not(:disabled), .sec-body select:not(:disabled), .sec-body [tabindex="0"]') || sec.querySelector("summary");
    drawTabs();
    if (target) target.focus({ preventScroll: true });
    sec.scrollIntoView({ block: "start" });
  }

  function openTitle(index) {
    const base = draft(), clip = base.clips[index];
    const size = outputDimensions(server.clip, base.set).join("x");
    const selected = selectedClipIndex(base) ?? atPlayhead().r;
    const insert = selected < 0 ? base.clips.length : selected + 1;
    video.pause();
    const hasMix = !!clip?.motion?.sync || base.audio.some(track => !track.removed)
      || base.clips.some(item => item.kind === "clip" && !item.removed && !item.mute);
    function applyTitle(n, { title, motion, background, duration }) {
      const properties = { title, motion, background, d: duration, newD: duration };
      if (clip) Object.assign(n.clips[index], properties);
      else n.clips.splice(insert, 0, { ...properties, kind: "title", i: null, transition: null, words: [],
        label: title[0], mute: true, removed: false });
    }
    async function previewMix(spec, signal) {
      const next = cloneDraft(base);
      applyTitle(next, spec);
      const st = server.clip;
      const span = clipPreviewFrames(st, next, clip ? index : insert);
      const limit = Math.round((st.fps || 30) * Math.min(3, spec.duration));
      const first = span?.[0] || 0;
      const bounds = [first, Math.min(span?.[1] ?? Infinity, first + limit)];
      const response = await fetch(`/api/clips/${st.id}/preview`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...buildSaveBody(st, next), version: st.version, preview_frames: bounds }), signal,
      });
      if (!response.ok) throw Error((await response.json()).error);
      return (await response.formData()).get("video");
    }
    motionTitle({ clip, size, isCurrent, hasMix, previewMix, onSave: spec => {
      if (draft() !== base || ui.busy) throw Error("The draft changed. Close the title and reopen it.");
      mutate(n => applyTitle(n, spec), { redrawScript: true, redrawSide: true });
      showPassage(clip ? index : insert);
    } });
  }

  function clipOptions(c, i, derived, times = null) {
    if (c.removed) return null;
    const d = draft();
    const rows = [];
    if (c.motion) {
      rows.push(h("button", { type: "button", class: "small", onclick: () => openTitle(i) }, "Edit motion title"));
    }
    const inSide = !!times;
    const scopeEl = inSide ? el.side : el.script;
    const focusPrefix = inSide ? ".clip-item " : `.passage[data-k="${i}"] `;

    // 1. Story beat input, shown only when the edit uses story beats.
    const hasStory = (Array.isArray(d.story) && d.story.length > 0)
      || d.clips.some((x) => !x.removed && typeof x.story === "string" && x.story.trim());
    if (hasStory) {
      rows.push(h("label", { class: "clip-opt-story" },
        h("span", {}, "Story beat"),
        h("input", {
          type: "text", maxlength: 80, list: "story-beats-list",
          placeholder: "Add a beat, such as Setup",
          "aria-label": `Story beat for clip ${i + 1}`,
          ...draftField(c.story || "", (n, v) => { n.clips[i].story = v; }, String, (val) => {
            const span = el.script.querySelector(`.passage[data-k="${i}"] .passage-story`);
            const trimmed = val.trim();
            if (span) {
              span.textContent = trimmed;
              span.title = trimmed;
              span.hidden = !trimmed;
            }
          }),
        })));
    }

    // The inspector groups playback fields with source times. The script keeps them inline.
    let playback = null;
    if (c.kind !== "title") {
      const tr = c.transition || null;
      const trOpts = tr?.type && !TRANSITIONS.some(([v]) => v === tr.type) ? [...TRANSITIONS, [tr.type, tr.type]] : TRANSITIONS;
      const type = h("select", {
        "aria-label": `How clip ${i + 1} comes in`,
        onchange: (e) => {
          mutate((n) => {
            n.clips[i].transition = e.target.value ? { type: e.target.value, d: n.clips[i].transition?.d || 0.5 } : null;
          }, { redrawScript: hasScriptPane(), redrawSide: true });
          scopeEl.querySelector(`${focusPrefix}select[aria-label="How clip ${i + 1} comes in"]`)?.focus({ preventScroll: true });
        },
      }, trOpts.map(([v, label]) => h("option", { value: v, selected: (tr?.type || "") === v }, label)));
      const dur = tr ? h("input", {
        type: "number", min: 0.1, max: 3, step: 0.1,
        "aria-label": `Length of the transition into clip ${i + 1}, seconds`,
        ...draftField(tr.d, (n, v) => { if (n.clips[i]?.transition) n.clips[i].transition = { ...n.clips[i].transition, d: v }; },
          (text) => { const v = numberValue(text); return v >= 0.1 && v <= 3 ? v : undefined; }),
      }) : null;
      const curSpeed = c.speed || 1;
      const speedOpts = SPEEDS.includes(curSpeed) ? SPEEDS : [...SPEEDS, curSpeed].sort((a, b) => a - b);
      const speed = hasSourceRange(c) ? h("label", {}, "Speed", h("select", {
        "aria-label": `Speed of clip ${i + 1}`,
        onchange: (e) => {
          mutate((n) => { n.clips[i].speed = +e.target.value; }, { redrawScript: hasScriptPane(), redrawSide: true });
          scopeEl.querySelector(`${focusPrefix}select[aria-label="Speed of clip ${i + 1}"]`)?.focus({ preventScroll: true });
        },
      }, speedOpts.map((v) => h("option", { value: v, selected: curSpeed === v }, formatSpeed(v))))) : null;

      let jCutEl = null;
      let lCutEl = null;
      const { prev, next, splitEligible, jBlocked, lBlocked } = splitEligibility(d, i);
      if (splitEligible) {
        if (prev) {
          jCutEl = h("label", { class: "num", title: jBlocked || null }, inSide ? "J-cut (s)" : "J-cut", h("input", {
            type: "number", min: 0, max: 5, step: 0.1,
            "aria-label": `J-cut into clip ${i + 1}, seconds`,
            disabled: !!jBlocked,
            title: jBlocked || null,
            ...draftField(c.j_cut ?? null, (n, v) => { n.clips[i].j_cut = v; }, parseSplitSeconds, (val) => {
              const prevL = el.script.querySelector(`.passage[data-k="${prev.idx}"] input[aria-label^="L-cut"]`);
              if (prevL) {
                const blocked = val > 0 ? `Clip ${i + 1} already has a J-cut on this cut` : null;
                prevL.disabled = !!blocked;
                prevL.title = blocked || "";
              }
            }),
          }), inSide ? null : "s");
        }
        if (next) {
          lCutEl = h("label", { class: "num", title: lBlocked || null }, inSide ? "L-cut (s)" : "L-cut", h("input", {
            type: "number", min: 0, max: 5, step: 0.1,
            "aria-label": `L-cut after clip ${i + 1}, seconds`,
            disabled: !!lBlocked,
            title: lBlocked || null,
            ...draftField(c.l_cut ?? null, (n, v) => { n.clips[i].l_cut = v; }, parseSplitSeconds, (val) => {
              const nextJ = el.script.querySelector(`.passage[data-k="${next.idx}"] input[aria-label^="J-cut"]`);
              if (nextJ) {
                const blocked = val > 0 ? `Clip ${i + 1} already has an L-cut on this cut` : null;
                nextJ.disabled = !!blocked;
                nextJ.title = blocked || "";
              }
            }),
          }), inSide ? null : "s");
        }
      }

      const hasPrevious = inSide ? !!prev : i > 0;
      if (hasPrevious || speed || jCutEl || lCutEl) {
        const transition = hasPrevious ? h("label", { class: tr ? "with-duration" : null }, inSide ? "Transition" : "In", type) : null;
        playback = h("div", { class: inSide ? "clip-fields" : "clip-opt-row" },
          transition, transition && dur ? h("label", { class: "num" }, inSide ? "Duration (s)" : null, dur, inSide ? null : "s") : null,
          speed, jCutEl, lCutEl,
          said(c) && curSpeed !== 1 ? h("span", { class: "hint" }, "At another speed, this clip is edited by its times once rendered.") : null);
        if (!inSide) rows.push(playback);
      }
    }

    // In the inspector, Framing is already beside Timing.
    const hasCustomFraming = !inSide && isPictureClip(c) && Boolean(c.camera || (Array.isArray(c.zoom) && c.zoom.length === 2) || c.own_focus || c.own_fit);
    const lookNote = c.look && Object.keys(c.look).length ? `Look: ${formatLook(c.look)}` : "";
    const gainNote = !c.mute && typeof c.gain === "number" && Math.abs(c.gain) >= 0.05 ? `Clip gain: ${formatGain(c.gain)}` : "";
    if (hasCustomFraming || lookNote || gainNote) {
      rows.push(h("div", { class: "clip-opt-row" },
        hasCustomFraming ? [
          h("span", { class: "clip-framing-summary" }, "Framing: " + framingSummaryText(c)),
          h("button", { type: "button", class: "small", onclick: () => openFramingEditor(i) }, "Edit framing"),
        ] : null,
        lookNote ? h("span", { class: "hint" }, lookNote) : null,
        gainNote ? h("span", { class: "hint num" }, gainNote) : null));
    }

    // 4. Alternative take controls.
    if (c.alternative) {
      const alt = c.alternative;
      const activeAlt = c.take === "alternative";
      const shortfallMsg = !alt.fits
        ? (alt.shortfall > 0 ? `${(+alt.shortfall).toFixed(1)} s short` : (alt.reason || "Does not fit this slot"))
        : "";
      rows.push(h("div", { class: "clip-opt-row" },
        h("span", {}, `${activeAlt ? "Showing alternative" : "Alternative"}: ${alt.label}`),
        shortfallMsg ? h("span", { class: "clip-opt-warn num" }, shortfallMsg) : null,
        h("button", {
          type: "button", class: "small clip-alt-toggle", disabled: !alt.fits || !!ui.busy,
          onclick: () => {
            toggleAlternative(i);
            scopeEl.querySelector(`${focusPrefix}.clip-alt-toggle`)?.focus({ preventScroll: true });
          },
        }, activeAlt ? "Switch back to original" : "Try the alternative"),
        h("button", {
          type: "button", class: "small", disabled: !alt.fits || !!ui.busy,
          onclick: () => compareAlternative(i),
        }, "Compare in context")));
    }

    // 5. Attached sounds list.
    const soundsEl = clipSoundsBlock(c, i, derived, scopeEl);
    if (soundsEl) rows.push(soundsEl);

    const options = rows.length ? h("div", { class: "clip-opts" }, rows) : null;
    return inSide ? [section("clip-item", "Timing", clipTimeText(i, c, derived), times, playback), options] : options;
  }

  function makeContinuation(row, patch) {
    const next = { ...cloneDraft(row), ...patch, t: undefined, transition: null };
    delete next.alternative;
    delete next.take;
    delete next.j_cut;
    return next;
  }

  function swap(i, j, from) {
    mutate((n) => { [n.clips[i], n.clips[j]] = [n.clips[j], n.clips[i]]; }, {
      redrawScript: hasScriptPane(),
      redrawSide: ui.sideTab !== "assistant",
    });
    // Keep the keyboard on the moved clip's button, or the other one at either end of the list.
    if (!hasScriptPane()) {
      el.side.querySelector(".clip-item-action")?.focus({ preventScroll: true });
      return;
    }
    const tools = el.script.querySelector(`.passage[data-k="${j}"] .tools`);
    (tools?.querySelector(`[aria-label="${from}"]:not(:disabled)`) || tools?.querySelector('[aria-label^="Move"]:not(:disabled)'))?.focus({ preventScroll: true });
  }

  function openPop(anchor, clipIdx, w) {
    const pop = $("pop");
    closePop();
    anchor.classList.add("open");
    setPopClose(() => { pop.hidden = true; anchor.classList.remove("open"); setPopClose(null); });
    const c = draft().clips[clipIdx];
    const act = (label, fn) => h("button", {
      type: "button",
      onclick: () => { closePop(); mutate((n) => fn(n, n.clips[clipIdx]), { redrawScript: true, redrawSide: true }); },
    }, label);
    const items = [];
    if (w.k <= c.last) {
      items.push(w.k === c.first
        ? h("button", { type: "button", disabled: true }, "Starts here already")
        : act("Start the passage here", (_, x) => { x.first = w.k; }));
    }
    if (w.k >= c.first) {
      items.push(w.k === c.last
        ? h("button", { type: "button", disabled: true }, "Ends here already")
        : act("End the passage here", (_, x) => { x.last = w.k; }));
    }
    if (w.k >= c.first && w.k <= c.last && c.first < c.last) {
      items.push(act("Leave this word out", (n, x) => {
        if (w.k === x.first) x.first += 1;
        else if (w.k === x.last) x.last -= 1;
        else {
          const cont = makeContinuation(x, { first: w.k + 1 });
          x.last = w.k - 1;
          delete x.l_cut;
          n.clips.splice(clipIdx + 1, 0, cont);
        }
      }));
    }
    const key = `${c.source}|${w.k}`;
    const prevFix = draft().fixes[key]?.text ?? w.w;
    const input = h("input", { type: "text", value: prevFix, "aria-label": `Correct the spelling of ${w.w}` });
    const form = h("form", {
      onsubmit: (e) => {
        e.preventDefault();
        const v = input.value.trim();
        closePop();
        const nextText = v && v !== w.w ? v : w.w;
        if (nextText === prevFix) return;
        mutate((n) => {
          if (v && v !== w.w) n.fixes[key] = { source: c.source, k: w.k, text: v };
          else delete n.fixes[key];
        }, { redrawScript: true, redrawSide: true });
      },
    }, input, h("button", { type: "submit" }, "Fix"));
    pop.replaceChildren(...items, form);
    pop.hidden = false;
    placePop(anchor, pop);
    pop.querySelector("button:not(:disabled), input")?.focus();
    pop.onkeydown = (e) => { if (e.key === "Escape") { closePop(); anchor.focus(); } };
  }

  function placePop(anchor, pop) {
    const r = anchor.getBoundingClientRect();
    const p = pop.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - p.width - 8))}px`;
    const y = r.bottom + 6 + p.height > innerHeight ? r.top - p.height - 6 : r.bottom + 6;
    pop.style.top = `${Math.max(8, y)}px`;
  }

  function actionPopover(id, label, trigger, ...children) {
    trigger.setAttribute("popovertarget", id);
    const pop = h("div", { id, popover: "auto", role: "group", "aria-label": label, class: "pop",
      onbeforetoggle: (e) => {
        if (e.newState === "open") requestAnimationFrame(() => placePop(trigger, pop));
      },
    }, children);
    pop.querySelector("button:enabled, input:enabled")?.setAttribute("autofocus", "");
    return pop;
  }

  function drawStage() {
    focusBtn.hidden = transport.hidden = !server.clip;
    if (server.clip) {
      if (!el.stage.contains(video)) {
        el.stage.replaceChildren(stageNote, h("div", { class: "screen" }, video, savedChip));
        video.onclick = togglePlay;
      }
      drawTime();
      return;
    }
    const working = server.run && ACTIVE.includes(server.run.status);
    const name = AGENTS[server.agent] || "The agent";
    const box = h("div", { class: "working" });
    if (server.run?.status === "indexing" || (working && server.progress && server.progress.frac < 1)) {
      const p = server.progress || { frac: 0, msg: "starting" };
      box.append(
        h("h2", {}, "Indexing the video"),
        h("div", { class: "meter", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(p.frac * 100) },
          h("i", { style: { width: `${Math.round(p.frac * 100)}%` } })),
        h("p", { class: "num" }, `${Math.round(p.frac * 100)}%, ${p.msg}`),
        h("p", { class: "small" }, server.run?.talk === false
          ? "Finding the shots takes a few seconds per minute of video."
          : "Transcription runs on this Mac, about a minute per 8 to 10 minutes of video. It happens once per video."),
      );
    } else if (working) {
      const running = Object.values(server.steps).filter((s) => s.state === "running").pop();
      const doing = running ? running.doing || running.label
        : `${name} is ${server.picks || server.plan ? "building the edit" : !server.run?.video ? "planning the scene" : server.run?.talk === false ? "looking over the footage" : "reading the transcript"}`;
      const lit = shownPicks();
      if (lit?.length && server.videoId && server.live === "picks") {
        const [s] = lit[lit.length - 1];
        if (!source.src) source.src = `/api/videos/${server.videoId}/file`;
        const seek = () => { source.currentTime = s + 0.05; };
        if (source.readyState >= 1) seek(); else source.onloadedmetadata = seek;
        el.stage.replaceChildren(h("div", { class: "screen" }, source,
          h("span", { class: "label num" }, `Source at ${mins(s)}, passage ${lit.length}`),
          h("div", { class: "over" }, h("div", { class: "status-line chip" }, h("span", { class: "spin" }), doing))));
        return;
      }
      box.append(h("span", { class: "spin" }), h("h2", {}, doing),
        h("p", { class: "small" }, server.run?.talk === false || server.live === "plan"
          ? "Clips appear on the timeline as it builds the edit."
          : "Picked passages light up in the source transcript as it goes."));
    } else if (server.run?.status === "waiting") {
      box.append(h("h2", {}, "Waiting for your reply"), h("p", {}, "Reply in the Assistant panel to continue."));
    } else if (server.run?.status === "done") {
      box.append(h("h2", {}, "No clip was made"), retryButton());
    } else if (server.run?.status === "failed" || server.run?.status === "stopped") {
      const last = [...server.convo].reverse().find((x) => x.type === "done");
      box.append(h("h2", {}, server.run.status === "stopped" ? "This run stopped when framx closed" : "The agent stopped"),
        h("p", {}, last?.text || "No clip was made."), retryButton());
    } else if (server.run?.status === "cancelled") {
      box.append(h("h2", {}, "Cancelled"), h("p", {}, "No clip was made."), retryButton());
    } else {
      box.append(h("span", { class: "spin" }), h("p", {}, "Loading…"));
    }
    el.stage.replaceChildren(h("div", { class: "screen" }, box));
  }

  function syncTrackSelection() {
    el.timeline.querySelectorAll(".clip.a[data-track-audio]").forEach((b) => {
      b.classList.toggle("selected", ui.selectedAudio != null && +b.dataset.trackAudio === ui.selectedAudio);
    });
    el.timeline.querySelectorAll(".clip.t[data-track-overlay]").forEach((b) => {
      b.classList.toggle("selected", ui.selectedOverlay != null && +b.dataset.trackOverlay === ui.selectedOverlay);
    });
    el.timeline.querySelectorAll(".clip.subtitle").forEach((b) => {
      b.classList.toggle("selected", +b.dataset.trackSubtitle === ui.selectedSubtitle);
    });
    el.timeline.querySelectorAll(".pin-connector").forEach((conn) => {
      const ownerMatch = ui.selected != null && conn.dataset.ownerDraft !== "" && +conn.dataset.ownerDraft === ui.selected;
      const audioMatch = ui.selectedAudio != null && conn.dataset.trackAudio !== "" && +conn.dataset.trackAudio === ui.selectedAudio;
      conn.hidden = !(ownerMatch || audioMatch);
    });
  }

  function drawTime() {
    if (!server.clip) return;
    nowTime.textContent = clock(video.currentTime || 0);
    totalTime.textContent = clock(video.duration || server.clip.duration || 0);
    const label = video.paused ? "Play" : "Pause";
    if (playBtn.getAttribute("aria-label") !== label) {
      playBtn.replaceChildren(icon(video.paused ? "play" : "pause"));
      playBtn.setAttribute("aria-label", label);
    }
    const t = video.currentTime;
    const playing = [...server.clip.clips].reverse().find((c) => t >= c.t && t < c.t + c.d);
    if (!board.root.hidden) board.sync(ui.selected, ui.timeline?.timingIntact && !video.paused ? playing?.i : null);
    const selClip = ui.selected != null ? draft()?.clips[ui.selected] : null;
    el.timeline.querySelectorAll(".clip.v").forEach((b) => {
      const isPlaying = ui.timeline?.timingIntact && !!playing && +b.dataset.k === playing.i && !video.paused;
      const isSelected = ui.selected != null && (b.dataset.draft !== undefined
        ? +b.dataset.draft === ui.selected
        : Boolean(selClip && !selClip.removed && selClip.i != null && +b.dataset.k === selClip.i));
      b.classList.toggle("selected", isPlaying || isSelected);
    });
    syncTrackSelection();
  }

  function drawSide() {
    ui.syncComposer = null;
    const tab = ui.sideTab;
    const oldHead = el.side.querySelector(":scope > .side-head");
    const focusedTab = oldHead && oldHead.contains(document.activeElement)
      ? document.activeElement.closest?.("[data-tab]")?.dataset.tab
      : null;
    const previous = oldHead?.querySelector('[aria-selected="true"], [aria-pressed="true"]')?.dataset.tab;
    const tabId = tab === "checks" ? "tab-checks" : (SIDE_TABS.find(([v]) => v === tab)?.[2] || "tab-assistant");
    keepScroll("side", () => {
      const pane = h("div", {
        class: previous && tab !== previous ? "pane panel-enter" : "pane",
        id: "side-panel",
        role: "tabpanel",
        "aria-labelledby": tabId,
      });
      el.side.replaceChildren(buildSideHead(), pane);
      if (tab === "assistant") { pane.classList.add("chat"); drawConvo(pane); el.side.append(askBox()); pane.scrollTop = pane.scrollHeight; }
      else if (tab === "clip") drawSettings(pane);
      else drawChecks(pane);
    });
    if (focusedTab) el.side.querySelector(`:scope > .side-head [data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
    if (tab === "assistant") { const p = el.side.querySelector(".pane"); p.scrollTop = p.scrollHeight; }
  }

  function drawConvo(pane) {
    const name = AGENTS[server.agent] || "Agent";
    const box = h("div", { class: "convo" });
    // Proposals for a draft run outside the agent's session: place each before the turn that followed it.
    const asks = (server.clip?.asks || []).filter((a) => !server.run || a.t >= server.run.created);
    let shownAsks = 0;
    const asksBefore = (t) => { while (shownAsks < asks.length && asks[shownAsks].t < t) box.append(askLine(asks[shownAsks++])); };
    for (const item of server.convo) {
      if (item.type === "user" && item.at !== undefined) asksBefore(server.run.created + item.at);
      if (item.type === "index") {
        const p = server.progress;
        box.append(h("div", { class: "msg" }, h("div", { class: "who" }, "framx"), h("div", { class: "steps" },
          h("div", { class: "step" }, p.frac < 1 ? h("span", { class: "spin" }) : h("span", { class: "mark done" }, icon("check")),
            h("span", {}, h("span", { class: "what" }, p.frac < 1 ? "Indexing the video" : "Indexed the video"),
              h("span", { class: "detail num" }, p.frac < 1 ? `${Math.round(p.frac * 100)}%, ${p.msg}` : p.msg)), h("span")))));
      } else if (item.type === "user") box.append(h("div", { class: "msg me" }, h("div", { class: "who" }, "You"), h("p", {}, item.text)));
      else if (item.type === "say") box.append(h("div", { class: `msg${item.error ? " err" : ""}` }, h("div", { class: "who" }, name), md(item.text)));
      else if (item.type === "steps") {
        box.append(h("div", { class: "msg" }, h("div", { class: "who" }, name), h("div", { class: "steps" }, item.ids.map((sid) => {
          const s = server.steps[sid];
          const mark = s.state === "running" ? h("span", { class: "spin" }) : h("span", { class: `mark ${s.state}` }, s.state === "done" ? icon("check") : null);
          const took = s.t - s.began;
          return h("div", { class: "step" }, mark,
            h("span", {}, h("span", { class: "what" }, (s.state === "running" && s.doing) || s.label || s.tool),
              s.tool === "check_video" && s.text ? h("details", { class: "step-report" },
                h("summary", {}, "Check report"), h("p", {}, s.text)) : s.detail ? h("span", { class: "detail" }, s.detail) : null),
            h("time", {}, s.state !== "running" && took >= 0.5 ? secs(took) : ""));
        }))));
      } else if (item.type === "changes") {
        box.append(drawChanges(item.data, true));
      } else if (item.type === "done") {
        const model = server.model || server.run?.model;
        const effort = server.run?.effort;
        const finished = [`Finished in ${mins(item.secs || 0)}`, model && "on " + model,
          effort && effort !== "auto" && "with " + effort + " effort"].filter(Boolean).join(" ");
        box.append(h("div", { class: "status-line" }, item.ok ? h("span", { class: "dot ok" }) : h("span", { class: "dot bad" }),
          item.ok ? finished
            : (item.text === "Cancelled." ? "Cancelled" : `Stopped: ${item.text}`)));
      }
    }
    asksBefore(Infinity);
    box.append(firstReview.node);
    pane.append(box);
  }

  function askLine(a) {
    return h("div", { class: "status-line", title: a.summary || null },
      h("span", { class: `dot${a.outcome === "accepted" ? " ok" : ""}` }),
      `You asked for “${a.text}” and ${a.outcome === "accepted" ? "used the proposed edit" : "kept your draft"}`);
  }

  function askAboutShot(i) {
    const row = draft()?.clips[i];
    if (!row || row.removed || ui.busy) return;
    if (server.run && ACTIVE.includes(server.run.status)) {
      toast("Wait for the current edit to finish.");
      return;
    }
    stopListening();
    video.pause();
    const segment = ui.timeline?.segs.find(s => s.draftIndex === i);
    if (segment) seekPassage(segment);
    selectRow(i);
    ui.askShot = { version: server.clip.version, row };
    showComposer();
  }

  function showComposer() {
    if (shell.classList.contains("focus-view")) toggleViewer();
    ui.sideTab = ui.prevSideTab = "assistant";
    ui.pane = "side";
    drawSide();
    drawTabs();
    el.side.querySelector(".composer textarea")?.focus();
  }

  function noteProblem() {
    if (!ui.notes.length) return "";
    const c = server.clip;
    if (c?.changed || c?.replaced || c?.outside?.length || ui.notes.some(n => n.id !== c?.id || n.version !== c?.version)) {
      return "The saved video changed. Remove these notes and mark the new version.";
    }
    return dirty() ? "Undo draft changes or remove the notes from the saved video." : "";
  }

  function markFrame(index) {
    if (addNote.hidden || addNote.disabled || ui.noteDialog?.open) return;
    if (noteProblem()) { showComposer(); return; }
    if (index == null && ui.notes.length >= MAX_NOTES) {
      showComposer();
      toast("Send or remove a note before adding another.");
      return;
    }
    video.pause();
    stopListening();
    ui.noteDialog = frameNote(server.clip, video.currentTime, ui.notes[index], note => {
      if (index == null) ui.notes.push(note);
      else ui.notes[index] = note;
      if (!ui.request.trim()) ui.askShot = null;
      if (!noteProblem()) seek((note.frame+.5) / note.fps);
      showComposer();
    });
  }

  // Keep the shot attached across moves. Never silently redirect an instruction
  // to a different take, either half of a split, or the next saved version.
  function shotContext() {
    if (!ui.askShot) return null;
    const { version, row } = ui.askShot;
    const rows = draft().clips;
    if (version !== server.clip.version) return false;
    let index = rows.indexOf(row);
    if (index === -1) {
      if (row.i == null || rows.filter(c => c.i === row.i).length !== 1) return false;
      index = rows.findIndex(c => c.i === row.i);
    }
    if (rows[index].removed || rows[index].take !== row.take) return false;
    const segments = deriveTimeline(server.clip, draft()).segs;
    const pos = segments.findIndex(s => s.draftIndex === index);
    if (pos < 0) return false;
    const s = segments[pos];
    return {
      label: `Shot ${index + 1} at ${clock(s.t)}`,
      prompt: `Focus on video[${pos}] in the supplied timeline, starting around ${s.t.toFixed(3)} s.`,
    };
  }

  function askBox() {
    const working = server.run && ACTIVE.includes(server.run.status);
    if (working) {
      const what = server.run.status === "indexing" ? "framx is indexing the video" : `${AGENTS[server.agent]} is working`;
      return h("div", { class: "pane-foot" }, h("div", { class: "ask-row" },
        h("span", { class: "status-line" }, h("span", { class: "spin" }), what),
        h("button", { class: "quiet", onclick: cancel }, icon("stop"), "Cancel")));
    }
    if (!server.clip && server.run?.status !== "waiting") return h("div");
    const clip = !!server.clip;
    const text = h("textarea", {
      placeholder: clip ? "Ask for feedback or describe a change…" : "Reply to the agent…",
      "aria-label": clip ? "Ask the assistant" : "Reply to the agent",
      "aria-describedby": clip ? `${askNote.id} review-disclosure` : askNote.id, rows: 2,
      value: clip ? ui.request : "",
      onkeydown: (e) => { if (!e.isComposing && e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); },
      oninput: () => {
        if (clip) ui.request = text.value;
        if (clip) enableRequest();
        else btn.disabled = !text.value.trim();
      },
    });
    // A proposal is a private turn. A reply before the first render stays in the existing session.
    const agent = clip
      ? h("select", { class: "composer-agent", "aria-label": "Agent", onchange: () => {
        ui.requestAgent = agent.value;
        disclose();
      } }, h("option", { value: "" }, "Checking…"))
      : h("span", { class: "composer-agent" }, AGENTS[server.agent]);
    const canReview = () => ["claude", "codex"].includes(agent.value);
    const note = h("p", { class: "hint review-disclosure", id: "review-disclosure" });
    function disclose() {
      if (!agent.value) {
        note.replaceChildren(...(agent.disabled ? ["Checking connected agents…"] : [
          "Copy these instructions to your chat, or ", h("a", { href: "#/settings/agents" }, "connect an agent"), " to edit here.",
        ]));
        return;
      }
      note.textContent = canReview()
        ? `${AGENTS[agent.value]} gets your timeline. Visual reviews may share sampled frames in up to two extra calls.`
        : "For a review of sampled frames, choose Claude Code or Codex.";
    }
    const protect = ["mix", "picture"].map((track) => {
      const input = h("input", { type: "checkbox", checked: ui[track + "Lock"], onchange: () => {
        ui[track + "Lock"] = input.checked;
        update();
      } });
      return h("label", { class: "inline" }, input, track === "mix" ? "Keep the audio mix" : "Keep the picture");
    });
    const retained = h("label", { class: "inline" }, h("input", { type: "checkbox", checked: ui.retained,
      onchange: (e) => { ui.retained = e.target.checked; update(); } }), "Allow trims at either end");
    const protectButton = h("button", { class: "quiet small protect-button", title: "Protect parts of the edit",
      "aria-label": "Protect parts of the edit" }, icon("lock"), h("span", {}, "Protect"));
    const protections = actionPopover("protections", "Protect parts of the edit", protectButton,
      h("h3", {}, "Keep unchanged"), protect, retained);
    const rulesLabel = h("p", { class: "hint" });
    let context = null;
    const attachment = h("button", { class: "shot-context quiet small", hidden: true,
      "aria-label": "Remove shot context", title: "Remove shot context", onclick: () => {
        ui.askShot = null;
        update();
        text.focus();
      } });
    const attached = noteList(ui.notes, markFrame, i => {
      ui.notes.splice(i, 1);
      showComposer();
    });
    const request = () => [context?.prompt, text.value.trim(), noteRequest(ui.notes)].filter(Boolean).join("\n");
    function rules() {
      const preserve = ["mix", "picture"].filter(track => ui[track + "Lock"])
        .map(track => ({ track, scope: ui.retained ? "retained" : "absolute" }));
      return preserve.length ? { version: 1, preserve } : undefined;
    }
    const handoff = clip && copyForAgent(() => {
      if (!text.value.trim() && context) {
        return editPrompt(server.clip, context.prompt + "\nAsk me what to change before editing.", rules());
      }
      const marks = locations(ui.notes);
      const how = marks ? "\nUse prepare_edit on that movie with marks=" + JSON.stringify(marks)
        + " to inspect these exact output frames. Points are fractions from the top left." : "";
      return editPrompt(server.clip, request() + how, rules());
    }, server.clip?.library);
    if (handoff) handoff.control.className = "quiet small copy-request";
    const copyNote = h("span", { class: "hint" });
    const btn = h("button", {
      class: clip ? "small icon" : "primary small", disabled: !text.value.trim(), onclick: send,
      "aria-label": "Send", title: "Send (Cmd+Enter)",
    }, icon(clip ? "up" : "send"), clip ? null : "Send");
    function enableRequest() {
      const reason = noteProblem();
      const needShotText = ui.notes.length && context && !text.value.trim();
      attached.update(reason);
      const blocked = context === false || !!reason || !!needShotText;
      btn.disabled = blocked || (!text.value.trim() && !ui.notes.length) || !agent.value;
      const unavailable = server.clip.changed || server.clip.replaced || server.clip.outside?.length ? "This file has external changes."
        : dirty() ? "Save to copy this draft." : needShotText ? "Add a shot request or remove the shot." : "";
      handoff.control.disabled = !!unavailable || blocked;
      handoff.sync();
      copyNote.textContent = reason ? "" : unavailable;
    }
    function update() {
      context = shotContext();
      attachment.hidden = context === null;
      attachment.replaceChildren(context?.label || "Shot changed. Select it again.", icon("x"));
      attachment.classList.toggle("expired", context === false);
      if (clip) enableRequest();
      const names = [ui.mixLock && "audio mix", ui.pictureLock && "picture"].filter(Boolean);
      retained.hidden = rulesLabel.hidden = !names.length;
      rulesLabel.textContent = names.length ? "Keep " + names.join(" and ") + (ui.retained ? " after trims" : "") : "";
      protectButton.classList.toggle("active", !!names.length);
      if (protections.matches(":popover-open")) placePop(protectButton, protections);
    }
    if (clip) {
      ui.syncComposer = update;
      agent.disabled = true;
      disclose();
      update();
      server.connections ??= api("agents").catch(() => null);
      server.connections.then(data => {
        if (!agent.isConnected) return;
        const ready = (data?.agents || []).filter(a => a.ready);
        const selected = [ui.requestAgent, server.agent, data?.settings.agent].find(id => ready.some(a => a.id === id));
        agent.replaceChildren(...ready.map(a => h("option", { value: a.id, selected: a.id === selected }, a.name)));
        agent.disabled = false;
        agent.hidden = btn.hidden = !ready.length;
        disclose();
        update();
      });
    }
    async function send() {
      if (btn.disabled) return;
      const t = request();
      if (!t) { text.focus(); return; }
      if (server.clip) {
        video.pause();
        stopListening();
        const base = dirty() ? { draft: { ...buildSaveBody(server.clip, draft()), version: server.clip.version } }
          : { saved_version: server.clip.version };
        proposal.open(server.clipId, { text: t, agent: agent.value, allow_visual_review: canReview(),
          ...base, rules: rules(), marks: locations(ui.notes) });
        return;
      }
      btn.disabled = true;
      try {
        const id = server.run.id;
        await api(`runs/${id}/ask`, { text: t });
        if (shell.isConnected) await attachRun(id);
      } catch (err) {
        if (shell.isConnected) toast(err.message, true);
        btn.disabled = false;
      }
    }
    return h("div", { class: "pane-foot" },
      h("div", { class: "composer", onclick: (e) => { if (e.target === e.currentTarget) text.focus(); } },
        clip ? [attachment, attached.list, attached.hint] : null, text, clip ? rulesLabel : null,
        h("div", { class: "composer-foot" }, agent, clip ? [protectButton, protections] : null, btn)),
      askNote, clip ? note : null,
      handoff ? [h("div", { class: "ask-handoff" }, handoff.control, copyNote), handoff.fallback] : null);
  }

  // Which inspector sections are open, kept between visits.
  function openSections() {
    try { return JSON.parse(localStorage.getItem(OPEN_KEY)) || {}; } catch { return {}; }
  }
  function isOpen(id, saved = openSections()) {
    return id in saved ? !!saved[id] : (hasScriptPane() ? OPEN_FIRST : OPEN_FIRST_VISUAL).includes(id);
  }

  // One collapsible group of settings; its summary line says what the group is set to.
  function section(id, title, value, ...body) {
    return h("details", { class: "sec", "data-sec": id, open: isOpen(id), ontoggle: (e) => {
      const node = e.currentTarget;
      const saved = openSections();
      if (!node.isConnected || isOpen(id, saved) === node.open) return;
      saved[id] = node.open;
      try { localStorage.setItem(OPEN_KEY, JSON.stringify(saved)); } catch { /* the choice lasts for this draw only */ }
    } },
    h("summary", {}, h("span", { class: "sec-title" }, title), h("span", { class: "sec-value num" }, value)),
    h("div", { class: "sec-body" }, body));
  }

  function framingTarget() {
    const d = draft();
    if (!d || !server.clip) return null;
    if (ui.selected != null && isPictureClip(d.clips[ui.selected])) return { c: d.clips[ui.selected], idx: ui.selected };
    const { r } = atPlayhead();
    if (r >= 0 && isPictureClip(d.clips[r])) return { c: d.clips[r], idx: r };
    const camIdx = d.clips.findIndex((c) => isPictureClip(c) && c.camera);
    if (camIdx >= 0) return { c: d.clips[camIdx], idx: camIdx };
    const firstIdx = d.clips.findIndex(isPictureClip);
    return firstIdx >= 0 ? { c: d.clips[firstIdx], idx: firstIdx } : null;
  }

  function outputDimensions(st, set) {
    const raw = set.size === "source" ? (st.source_size || st.size) : (set.size || st.size);
    return parseSize(raw) || [1920, 1080];
  }

  function clipFrameImage(c, at) {
    const st = server.clip;
    const key = `${server.clipId}|${st.version}|${c.i}|${at.toFixed(2)}`;
    if (!ui.clipFrames.has(key)) {
      if (ui.clipFrames.size >= 12) {
        const oldest = ui.clipFrames.keys().next().value;
        ui.clipFrames.delete(oldest);
      }
      ui.clipFrames.set(key, h("img", {
        alt: `Source frame of clip ${c.i + 1}`,
        src: `/api/clips/${server.clipId}/frame?i=${c.i}&t=${at.toFixed(2)}&v=${st.version}`,
      }));
    }
    return ui.clipFrames.get(key);
  }

  function framingForm(target) {
    const { c, idx } = target;
    const st = server.clip;
    const d = draft();
    const set = d.set;
    const outSize = outputDimensions(st, set);
    const fps = st.fps || 30;
    const getClipDur = () => {
      const dNow = draft();
      const seg = (ui.timeline || deriveTimeline(st, dNow)).segs.find((s) => s.draftIndex === idx);
      const liveClip = dNow?.clips[idx] || c;
      const orig = liveClip.i !== null && liveClip.i !== undefined ? st.clips[liveClip.i] : null;
      return seg?.d ?? clipDuration(liveClip, orig);
    };
    const clipDur = getClipDur();
    const hasSavedFrame = c.i !== null && c.i !== undefined;
    const midAt = hasSourceRange(c) ? ((c.in ?? 0) + (c.out ?? 0)) / 2 : (c.at || 0);
    const img = hasSavedFrame ? clipFrameImage(c, midAt) : null;

    if (!c.camera) {
      const explain = Array.isArray(c.zoom) && c.zoom.length === 2
        ? `Uses agent zoom ${c.zoom[0].toFixed(1)}x to ${c.zoom[1].toFixed(1)}x.`
        : "This clip follows Format settings.";
      const pic0 = Array.isArray(c.picture) && c.picture[0] && c.picture[1] ? c.picture : (parseSize(st.source_size) || outSize);
      return [
        img ? h("div", { class: "camera-frame", style: { aspectRatio: `${pic0[0]} / ${pic0[1]}` } }, img)
          : h("p", { class: "hint" }, "Save once to load this clip's picture."),
        h("p", { class: "hint" }, explain),
        h("div", { class: "button-row" }, h("button", {
          type: "button", class: "small", disabled: !!ui.busy,
          onclick: () => {
            ui.camBox = "from";
            mutate((n) => {
              n.clips[idx].camera = { from: [0.5, 0.5, 1.0], to: [0.5, 0.5, 1.15], start: 0, land: null, ease: "ease_in_out" };
            }, { redrawScript: true, redrawSide: true });
            el.side.querySelector('[data-sec="framing"] .cam-seg button')?.focus({ preventScroll: true });
          },
        }, "Add camera move")),
      ];
    }

    const activeKey = ui.camBox === "to" ? "to" : "from";
    const activeName = activeKey === "from" ? "Start" : "End";
    const getPicSize = () => {
      if (Array.isArray(c.picture) && c.picture[0] && c.picture[1]) return c.picture;
      if (img?.naturalWidth && img?.naturalHeight) return [img.naturalWidth, img.naturalHeight];
      return parseSize(st.source_size) || outSize;
    };

    const seg = h("div", { class: "seg cam-seg", role: "group", "aria-label": "Active framing box" },
      [["from", "Start"], ["to", "End"]].map(([key, label]) => h("button", {
        type: "button", "aria-pressed": String(activeKey === key),
        onclick: () => {
          if (ui.camBox === key) return;
          ui.camBox = key;
          drawSide();
          el.side.querySelector(`[data-sec="framing"] .cam-seg button[aria-pressed="true"]`)?.focus({ preventScroll: true });
        },
      }, label)));

    const pathSvg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    pathSvg.setAttribute("class", "camera-path");
    pathSvg.setAttribute("aria-hidden", "true");

    const makeBox = (key) => {
      const isAct = key === activeKey;
      const name = key === "from" ? "Start" : "End";
      const box = h("div", {
        class: `cam-box ${isAct ? "active" : "inactive"}`,
        tabindex: 0,
        role: isAct ? "group" : "button",
        "aria-label": isAct ? `${name} framing box` : `Select ${name} framing box`,
      }, h("span", { class: "cam-tag" }, name));
      if (!isAct) {
        const pick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          ui.camBox = key;
          drawSide();
          el.side.querySelector('[data-sec="framing"] .cam-box.active')?.focus({ preventScroll: true });
        };
        box.addEventListener("click", pick);
        box.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") pick(e); });
        return box;
      }
      const handles = ["nw", "ne", "sw", "se"].map((corner) => h("div", {
        class: `cam-handle ${corner}`, "data-corner": corner, "aria-hidden": "true",
      }));
      box.append(...handles);

      // Keyboard nudging on active box.
      const normCamPt = (pt) => [round3(Number(pt[0]) || 0), round3(Number(pt[1]) || 0), round2(Number(pt[2]) || 1)];
      const camPtKey = (pt) => normCamPt(pt).join(",");
      const keyEdit = fieldHistory(camPtKey(c.camera[key]), (n, val) => {
        if (n.clips[idx]?.camera) n.clips[idx].camera[key] = val.split(",").map(Number);
      });
      box.addEventListener("focus", () => {
        const pt = draft()?.clips[idx]?.camera?.[key];
        if (pt) keyEdit.sync(camPtKey(pt));
      });
      box.addEventListener("blur", () => keyEdit.finish());
      box.addEventListener("keydown", (e) => {
        if (e.metaKey || e.ctrlKey || e.altKey || ui.busy) return;
        const camNow = draft()?.clips[idx]?.camera;
        if (!camNow) return;
        const pic = getPicSize();
        const curKey = camPtKey(camNow[key]);
        const cur = [...camNow[key]];
        const moveStep = e.shiftKey ? 0.005 : 0.02;
        const zoomStep = e.shiftKey ? 0.01 : 0.05;
        let changed = false;
        if (e.key === "ArrowLeft") { cur[0] -= moveStep; changed = true; }
        else if (e.key === "ArrowRight") { cur[0] += moveStep; changed = true; }
        else if (e.key === "ArrowUp") { cur[1] -= moveStep; changed = true; }
        else if (e.key === "ArrowDown") { cur[1] += moveStep; changed = true; }
        else if (e.key === "+" || e.key === "=") { cur[2] = clamp(round2(cur[2] + zoomStep), 1, 4); changed = true; }
        else if (e.key === "-" || e.key === "_") { cur[2] = clamp(round2(cur[2] - zoomStep), 1, 4); changed = true; }
        if (!changed) return;
        e.preventDefault();
        e.stopPropagation();
        const win = cameraWindow(pic, outSize, [clamp(cur[0], 0, 1), clamp(cur[1], 0, 1), cur[2]]);
        const nextPt = [round3((win[0] + win[2]) / 2), round3((win[1] + win[3]) / 2), round2(cur[2])];
        const nextKey = nextPt.join(",");
        if (nextKey === curKey) return;
        const nextHist = keyEdit.update(hist, nextKey);
        if (nextHist === hist) return;
        hist = nextHist;
        drawDraft();
        refreshFraming();
      });

      // Pointer drag (pan on box, resize zoom on corner handles).
      box.addEventListener("pointerdown", (e) => {
        if (!e.isPrimary || e.button !== 0 || ui.busy) return;
        const camStart = draft()?.clips[idx]?.camera;
        if (!camStart) return;
        const frameRect = frameEl.getBoundingClientRect();
        if (!frameRect.width || !frameRect.height) return;
        const corner = e.target.closest?.(".cam-handle")?.dataset.corner || null;
        const pic = getPicSize();
        const startWin = cameraWindow(pic, outSize, camStart[key]);
        const canPan = (startWin[2] - startWin[0]) < 1 - 1e-4 || (startWin[3] - startWin[1]) < 1 - 1e-4;
        if (!corner && !canPan) return;
        e.preventDefault();
        e.stopPropagation();
        box.focus({ preventScroll: true });
        const [pw, ph] = pic;
        const [ow, oh] = outSize;
        const [fw, fh] = (pw / ph) > (ow / oh) ? [(ow / oh) / (pw / ph), 1.0] : [1.0, (pw / ph) / (ow / oh)];
        const cx = (startWin[0] + startWin[2]) / 2;
        const cy = (startWin[1] + startWin[3]) / 2;
        const startZoom = Number(camStart[key][2]) || 1;
        const startPx = (e.clientX - frameRect.left) / frameRect.width;
        const startPy = (e.clientY - frameRect.top) / frameRect.height;
        const sx = corner && corner.includes("w") ? -1 : 1;
        const sy = corner && corner.includes("n") ? -1 : 1;
        const proj0 = corner ? Math.max(0.05, ((startPx - cx) / fw) * sx + ((startPy - cy) / fh) * sy) : 1;
        const dragEdit = fieldHistory(camPtKey(camStart[key]), (n, val) => {
          if (n.clips[idx]?.camera) n.clips[idx].camera[key] = val.split(",").map(Number);
        });
        let moved = false;
        box.setPointerCapture(e.pointerId);
        const onMove = (ev) => {
          const px = (ev.clientX - frameRect.left) / frameRect.width;
          const py = (ev.clientY - frameRect.top) / frameRect.height;
          if (!moved && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 2) return;
          moved = true;
          let nextPt;
          if (corner) {
            const proj = Math.max(0.05, ((px - cx) / fw) * sx + ((py - cy) / fh) * sy);
            const nextZ = round2(clamp(startZoom * (proj0 / proj), 1, 4));
            const win = cameraWindow(pic, outSize, [cx, cy, nextZ]);
            nextPt = [round3((win[0] + win[2]) / 2), round3((win[1] + win[3]) / 2), nextZ];
          } else {
            const dx = px - startPx;
            const dy = py - startPy;
            const win = cameraWindow(pic, outSize, [clamp(cx + dx, 0, 1), clamp(cy + dy, 0, 1), startZoom]);
            nextPt = [round3((win[0] + win[2]) / 2), round3((win[1] + win[3]) / 2), round2(startZoom)];
          }
          const nextHist = dragEdit.update(hist, nextPt.join(","));
          if (nextHist === hist) return;
          hist = nextHist;
          drawDraft();
          refreshFraming();
        };
        const onUp = () => {
          dragEdit.finish();
          box.removeEventListener("pointermove", onMove);
          box.removeEventListener("pointerup", onUp);
          box.removeEventListener("pointercancel", onUp);
        };
        box.addEventListener("pointermove", onMove);
        box.addEventListener("pointerup", onUp);
        box.addEventListener("pointercancel", onUp);
      });
      return box;
    };

    const startBox = makeBox("from");
    const endBox = makeBox("to");
    const pic0 = getPicSize();
    const frameEl = h("div", { class: "camera-frame", style: { aspectRatio: `${pic0[0]} / ${pic0[1]}` } },
      img,
      pathSvg,
      activeKey === "from" ? [endBox, startBox] : [startBox, endBox]);

    const curPt = c.camera[activeKey];
    const parsePct = (text) => {
      const v = numberValue(text);
      return v !== undefined && v >= 0 && v <= 100 ? Math.round(v) : undefined;
    };
    const parseZoom = (text) => {
      const v = numberValue(text);
      return v !== undefined && v >= 1 && v <= 4 ? round2(v) : undefined;
    };
    const xField = draftField(Math.round(curPt[0] * 100), (n, pct) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera[activeKey] = [round3(pct / 100), n.clips[idx].camera[activeKey][1], n.clips[idx].camera[activeKey][2]];
    }, parsePct, () => refreshFraming());
    const yField = draftField(Math.round(curPt[1] * 100), (n, pct) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera[activeKey] = [n.clips[idx].camera[activeKey][0], round3(pct / 100), n.clips[idx].camera[activeKey][2]];
    }, parsePct, () => refreshFraming());
    const zField = draftField(round2(curPt[2]), (n, v) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera[activeKey] = [n.clips[idx].camera[activeKey][0], n.clips[idx].camera[activeKey][1], v];
    }, parseZoom, () => refreshFraming());
    const xInput = h("input", {
      type: "number", min: 0, max: 100, step: 1,
      "aria-label": `${activeName} horizontal position, percent`,
      ...xField,
    });
    const yInput = h("input", {
      type: "number", min: 0, max: 100, step: 1,
      "aria-label": `${activeName} vertical position, percent`,
      ...yField,
    });
    const zInput = h("input", {
      type: "number", min: 1, max: 4, step: 0.05,
      "aria-label": `${activeName} zoom`,
      ...zField,
    });
    const numsRow = h("div", { class: "cam-nums num" },
      h("label", {}, "X %", xInput),
      h("label", {}, "Y %", yInput),
      h("label", {}, "Zoom", zInput));

    const swapBtn = h("button", {
      type: "button", class: "small", disabled: !!ui.busy,
      onclick: () => {
        mutate((n) => {
          const cam = n.clips[idx]?.camera;
          if (cam) [cam.from, cam.to] = [[...cam.to], [...cam.from]];
        }, { redrawScript: true, redrawSide: true });
        el.side.querySelector('[data-sec="framing"] .cam-controls button')?.focus({ preventScroll: true });
      },
    }, "Swap");
    const easeSel = h("select", {
      "aria-label": "Move ease",
      onchange: (e) => {
        mutate((n) => {
          if (n.clips[idx]?.camera) n.clips[idx].camera.ease = e.target.value;
        }, { redrawScript: true, redrawSide: true });
        el.side.querySelector('[data-sec="framing"] .cam-controls select')?.focus({ preventScroll: true });
      },
    }, Object.entries(EASE_LABELS).map(([v, label]) =>
      h("option", { value: v, selected: (c.camera.ease || "ease_in_out") === v }, label)));

    const timingWarn = h("p", { class: "notice warn cam-warn", hidden: true });
    const minSpan = 2 / fps;
    const validateTiming = (sVal, lVal) => {
      const liveDur = getClipDur();
      const effLand = lVal ?? liveDur;
      if (sVal < 0 || sVal >= liveDur) return `Start must be before clip end (${secs(liveDur)}).`;
      if (lVal !== null && lVal > liveDur + 1 / fps) return `Land must be inside the clip (${secs(liveDur)}).`;
      if (effLand <= sVal) return "Land must come after start.";
      if (effLand - sVal < minSpan - 1e-4) return `Move must last at least ${minSpan.toFixed(2)} s.`;
      return "";
    };
    const startField = draftField(c.camera.start ?? 0, (n, v) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera.start = v;
    }, (text) => {
      const v = text === "" ? 0 : Number(text);
      if (!Number.isFinite(v)) return undefined;
      const curLand = draft()?.clips[idx]?.camera?.land ?? null;
      const err = validateTiming(v, curLand);
      timingWarn.textContent = err;
      timingWarn.hidden = !err;
      return err ? undefined : round2(v);
    }, () => refreshFraming());
    const startInput = h("input", {
      type: "number", min: 0, max: round2(clipDur), step: 0.1,
      "aria-label": "Move start, seconds",
      ...startField,
      onblur: (e) => { startField.onblur(e); timingWarn.hidden = true; },
    });
    const landField = draftField(c.camera.land ?? null, (n, v) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera.land = v;
    }, (text) => {
      const v = text === "" ? null : Number(text);
      if (v !== null && !Number.isFinite(v)) return undefined;
      const curStart = Number(draft()?.clips[idx]?.camera?.start || 0);
      const err = validateTiming(curStart, v);
      timingWarn.textContent = err;
      timingWarn.hidden = !err;
      return err ? undefined : (v === null ? null : round2(v));
    }, () => refreshFraming());
    const landInput = h("input", {
      type: "number", min: 0, max: round2(clipDur), step: 0.1,
      placeholder: clipDur.toFixed(1),
      "aria-label": "Move land, seconds",
      ...landField,
      onblur: (e) => { landField.onblur(e); timingWarn.hidden = true; },
    });
    const timingRow = h("div", { class: "cam-timing num" },
      h("label", {}, "Start", h("span", { class: "cam-unit" }, startInput, "s")),
      h("label", {}, "Land", h("span", { class: "cam-unit" }, landInput, "s")));

    const warnsBox = h("div", { class: "cam-warns" });

    const actionsRow = h("div", { class: "button-row" },
      h("button", {
        type: "button", class: "small", disabled: !!ui.busy,
        onclick: () => {
          const activePos = draft().clips.slice(0, idx).filter((row) => !row.removed).length;
          openRangePreview(clipPreviewBounds(idx, 0), activePos, { title: `Framing preview, clip ${idx + 1}` });
        },
      }, icon("play"), "Preview move"),
      h("button", {
        type: "button", class: "quiet small", disabled: !!ui.busy,
        onclick: () => {
          mutate((n) => { n.clips[idx].camera = null; }, { redrawScript: true, redrawSide: true });
          el.side.querySelector('[data-sec="framing"] .sec-body button')?.focus({ preventScroll: true });
        },
      }, "Remove move"));

    function refreshFraming() {
      const liveClip = draft()?.clips[idx];
      const cam = liveClip?.camera;
      if (!cam) return;
      const pic = getPicSize();
      const [pw, ph] = pic;
      const wFrom = cameraWindow(pic, outSize, cam.from);
      const wTo = cameraWindow(pic, outSize, cam.to);
      const place = (box, win) => Object.assign(box.style, {
        left: `${win[0] * 100}%`, top: `${win[1] * 100}%`,
        width: `${(win[2] - win[0]) * 100}%`, height: `${(win[3] - win[1]) * 100}%`,
      });
      place(startBox, wFrom);
      place(endBox, wTo);

      const actBox = activeKey === "from" ? startBox : endBox;
      const actWin = activeKey === "from" ? wFrom : wTo;
      const canPanX = (actWin[2] - actWin[0]) < 1 - 1e-4;
      const canPanY = (actWin[3] - actWin[1]) < 1 - 1e-4;
      actBox.classList.toggle("pan-x", canPanX && !canPanY);
      actBox.classList.toggle("pan-xy", canPanY);
      const pt = cam[activeKey];
      actBox.setAttribute("aria-label",
        `${activeName} framing box, ${Math.round(pt[0] * 100)}% across, ${Math.round(pt[1] * 100)}% down, zoom ${Number(pt[2]).toFixed(2)}x. Arrow keys move, plus and minus zoom.`);

      // Draw A-to-B path with ease-spaced dots.
      const sx = ((wFrom[0] + wFrom[2]) / 2) * pw;
      const sy = ((wFrom[1] + wFrom[3]) / 2) * ph;
      const ex = ((wTo[0] + wTo[2]) / 2) * pw;
      const ey = ((wTo[1] + wTo[3]) / 2) * ph;
      const dist = Math.hypot(ex - sx, ey - sy);
      pathSvg.setAttribute("viewBox", `0 0 ${pw} ${ph}`);
      if (dist > pw * 0.005) {
        const stroke = Math.max(2, pw * 0.004);
        const halo = stroke * 2.2;
        const r = Math.max(3, pw * 0.007);
        const ang = Math.atan2(ey - sy, ex - sx);
        const head = Math.max(10, pw * 0.025);
        const a1x = ex - head * Math.cos(ang - 0.5);
        const a1y = ey - head * Math.sin(ang - 0.5);
        const a2x = ex - head * Math.cos(ang + 0.5);
        const a2y = ey - head * Math.sin(ang + 0.5);
        const dots = [1, 2, 3, 4, 5].map((step) => {
          const eVal = eased(step / 6, cam.ease || "ease_in_out");
          const dx = sx + (ex - sx) * eVal;
          const dy = sy + (ey - sy) * eVal;
          return `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="${(r + 1.5).toFixed(1)}" fill="var(--stage)"/>`
            + `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="${r.toFixed(1)}" fill="var(--on-stage)"/>`;
        }).join("");
        pathSvg.innerHTML =
          `<line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="var(--stage)" stroke-width="${halo.toFixed(1)}" stroke-linecap="round"/>`
          + `<line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="var(--on-stage)" stroke-width="${stroke.toFixed(1)}" stroke-linecap="round"/>`
          + `<path d="M${a1x.toFixed(1)} ${a1y.toFixed(1)} L${ex.toFixed(1)} ${ey.toFixed(1)} L${a2x.toFixed(1)} ${a2y.toFixed(1)}" fill="none" stroke="var(--stage)" stroke-width="${halo.toFixed(1)}" stroke-linecap="round" stroke-linejoin="round"/>`
          + `<path d="M${a1x.toFixed(1)} ${a1y.toFixed(1)} L${ex.toFixed(1)} ${ey.toFixed(1)} L${a2x.toFixed(1)} ${a2y.toFixed(1)}" fill="none" stroke="var(--on-stage)" stroke-width="${stroke.toFixed(1)}" stroke-linecap="round" stroke-linejoin="round"/>`
          + dots;
      } else {
        pathSvg.innerHTML = "";
      }

      const px = Math.round(pt[0] * 100);
      const py = Math.round(pt[1] * 100);
      const pz = round2(pt[2]);
      if (document.activeElement !== xInput) { xInput.value = String(px); xField.sync(px); }
      if (document.activeElement !== yInput) { yInput.value = String(py); yField.sync(py); }
      if (document.activeElement !== zInput) { zInput.value = String(pz); zField.sync(pz); }

      const liveDur = getClipDur();
      startInput.max = String(round2(liveDur));
      landInput.max = String(round2(liveDur));
      landInput.placeholder = liveDur.toFixed(1);

      // Live warnings (enlargement, fast move, subject cut).
      const warnNodes = [];
      const mag = cameraEnlargement(cam, pic, outSize);
      if (mag > SOFT_ENLARGEMENT) {
        warnNodes.push(h("p", { class: "notice warn cam-warn" },
          `Enlarges the source ${mag.toFixed(1)}x (above ${SOFT_ENLARGEMENT}x) and may look soft. Zoom out to keep detail.`));
      }
      const spd = cameraSpeed(cam, pic, outSize, liveDur, fps);
      if (spd.mean >= FAST_MOVE) {
        warnNodes.push(h("p", { class: "notice warn cam-warn" },
          `Fast move (${Math.round(spd.mean * 100)}% of the frame width per second). Give it more time or less distance.`));
      }
      const cutFindings = (st.check?.findings || []).filter((f) =>
        f.kind === "subject_cut" && f.track?.kind === "video" && liveClip.i != null && f.track.index === liveClip.i);
      if (cutFindings.length) {
        if (sameCamera(cam, st.clips[liveClip.i]?.camera)) {
          for (const f of cutFindings) {
            const m = `${f.title} ${f.detail}`.match(/\b(left|right|top|bottom)\b/i);
            const side = m ? m[1].toLowerCase() : null;
            const prep = side === "top" || side === "bottom" ? "at" : "on";
            const msg = side
              ? `Subject cut off ${prep} the ${side} edge. Move framing toward the ${side} or zoom out.`
              : `${f.title}. Adjust framing or zoom out.`;
            warnNodes.push(h("p", { class: "notice warn cam-warn" }, msg));
          }
        } else {
          warnNodes.push(h("p", { class: "hint" }, "Framing changed since the last check. Save and check to verify."));
        }
      }
      warnsBox.replaceChildren(...warnNodes);

      // Keep the selected row's framing summary and section summary in sync live.
      const sumNode = el.script.querySelector(`.passage[data-k="${idx}"] .clip-framing-summary`);
      if (sumNode) sumNode.textContent = "Framing: " + framingSummaryText(liveClip);
      drawSectionValues();
    }

    if (img) img.onload = () => refreshFraming();
    refreshFraming();

    return [seg, frameEl, numsRow, h("div", { class: "cam-controls" }, swapBtn, easeSel), timingRow, timingWarn, warnsBox, actionsRow];
  }

  function clipTimeText(idx, c, derived) {
    if (!c) return "";
    if (c.removed) return "Removed";
    const seg = (derived?.segs || []).find((s) => s.draftIndex === idx);
    if (seg) return `At ${derived.timingIntact ? "" : "≈ "}${clock(seg.t)} for ${secs(seg.d)}`;
    const orig = c.i !== null && c.i !== undefined ? server.clip?.clips[c.i] : null;
    return secs(clipDuration(c, orig));
  }

  function selectedClipIndex(d = draft()) {
    if (!d?.clips?.length) return null;
    if (ui.selected != null && d.clips[ui.selected]) return ui.selected;
    return hasScriptPane() ? null : 0;
  }

  // What each inspector section is set to, for its summary line.
  function sectionValues() {
    const d = draft(), st = server.clip, set = d.set;
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fill = { crop: "cropped", pad: "bars", blur: "blurred", auto: "automatic" }[set.fit];
    const tracks = d.audio.filter((a) => !a.removed);
    const over = d.overlays.filter((o) => !o.removed);
    const counts = [[over.filter((o) => o.kind === "text").length, "text"], [over.filter((o) => o.kind !== "text").length, "picture"]]
      .filter(([n]) => n).map(([n, word]) => plural(n, word)).join(", ");
    const ft = framingTarget();
    const selIdx = selectedClipIndex(d);
    const selClip = selIdx != null ? d.clips[selIdx] : null;
    const derived = ui.timeline || deriveTimeline(st, d);
    return {
      "clip-item": clipTimeText(selIdx, selClip, derived),
      format: `${set.size === "source" ? "Source size" : shape(set.size)}${reshaped && fill ? `, ${fill}` : ""}`,
      framing: ft ? framingSummaryText(ft.c) : "Default",
      captions: st.caption_file?.captions > 0 ? st.caption_file.name : set.captions ? "On" : "Off",
      card: d.card.filter((x) => x.trim()).join(" / ") || "None",
      sound: tracks.length === 1 ? tracks[0].name : tracks.length ? plural(tracks.length, "track") : "None",
      overlays: counts || "None",
      subtitles: plural(d.subtitles.length, "line"),
      versions: String(st.history?.length || 0),
      export: ui.exported?.clip === server.clipId && ui.exported.version === st.version ? "Exported" : "",
      next: st.reference_id ? "Reference cut" : "",
    };
  }

  // Typing in a field changes the draft without a redraw, so the summaries follow here.
  function drawSectionValues() {
    if (ui.sideTab !== "clip" || !server.clip) return;
    versionExport.update(server.clip, dirty(), !!ui.busy);
    const values = sectionValues();
    for (const node of el.side.querySelectorAll("details.sec")) node.querySelector(".sec-value").textContent = values[node.dataset.sec] || "";
  }

  function clipItemForm(idx) {
    const d = draft();
    const c = d.clips[idx];
    const derived = ui.timeline || deriveTimeline(server.clip, d);
    const beatChoices = [...new Set([
      ...(Array.isArray(d.story) ? d.story : []),
      ...d.clips.map((x) => (typeof x.story === "string" ? x.story.trim() : "")),
    ].filter(Boolean))];
    const name = c.kind === "title" ? c.title.join(" / ") : c.label.split(" [")[0];
    const original = server.clip.clips[c.i];
    const play = h("button", { class: "clip-play", title: "Play from here", "aria-label": "Play from here",
      disabled: c.removed && original?.t == null, onclick: () => playFromClip(idx) },
      original?.t != null && !clipChanged(server.clip, c) ? h("img", { alt: "",
        src: `/api/clips/${server.clipId}/thumb?t=${(original.t + original.d / 2).toFixed(2)}&v=${server.clip.version}` }) : null,
      icon("play"));
    const earlier = d.clips.findLastIndex((row, i) => i < idx && !row.removed);
    const later = d.clips.findIndex((row, i) => i > idx && !row.removed);
    const more = h("button", { class: "quiet icon clip-item-action", title: "Clip actions", "aria-label": "Clip actions" }, icon("more"));
    const actions = c.removed
      ? h("button", { class: "small clip-item-action", onclick: () => toggleRemoveClip(idx) }, "Restore")
      : [more, actionPopover("clip-actions", "Clip actions", more,
        h("button", { disabled: earlier < 0, onclick: () => swap(idx, earlier) },
          icon("left"), "Move earlier"),
        h("button", { disabled: later < 0, onclick: () => swap(idx, later) },
          icon("right"), "Move later"),
        h("button", { onclick: () => toggleRemoveClip(idx) }, icon("trash"), "Remove clip"),
        h("div", { class: "clip-source hint" }, h("b", {}, name),
          h("p", {}, KIND[c.kind] + (c.mute === false ? " with audio" : "")),
          c.made ? h("p", {}, sourceNote(c.made)) : null))];

    const [startField, endField] = timingFields(c, idx, name);
    const times = h("div", { class: "clip-fields" }, endField ? [
      h("label", {}, "Source start (s)", startField),
      h("label", {}, "Source end (s)", endField),
    ] : h("label", {}, "Duration (s)", startField));

    const otherRemoved = d.clips
      .map((row, k) => ({ row, k }))
      .filter(({ row, k }) => row.removed && k !== idx);
    const removedList = otherRemoved.length ? h("div", { class: "removed-clips" },
      h("span", { class: "removed-clips-title" }, "Removed clips"),
      ...otherRemoved.map(({ row, k }) => {
        const rName = row.kind === "title" ? row.title.join(" / ") : row.label.split(" [")[0];
        return h("div", { class: "removed-clip-row" },
          h("span", { title: `Clip ${k + 1}, ${rName}` }, `Clip ${k + 1}, ${rName}`),
          h("button", {
            type: "button", class: "quiet small",
            onclick: () => {
              mutate((n) => { n.clips[k].removed = false; }, { redrawScript: hasScriptPane(), redrawSide: true });
              el.side.querySelector(".clip-item")?.focus({ preventScroll: true });
            },
          }, "Restore"));
      })) : null;

    return h("div", { class: "clip-item", "data-clip-item": idx, tabindex: -1, role: "group", "aria-label": `Clip ${idx + 1}` },
      beatChoices.length ? h("datalist", { id: "story-beats-list" }, beatChoices.map((b) => h("option", { value: b }))) : null,
      h("div", { class: "clip-item-head" }, play,
        h("div", { class: "clip-name" }, h("h2", { class: "num" }, `Clip ${idx + 1}${c.removed ? " removed" : ""}`),
          h("span", { title: name }, name)), actions),
      shotDetails(c),
      clipOptions(c, idx, derived, times),
      removedList);
  }

  function drawSettings(pane) {
    if (!server.clip) { pane.append(h("p", { class: "muted small" }, "Inspector is ready when the clip is rendered.")); return; }
    const d = draft();
    const set = d.set;
    const st = server.clip;
    const speech = st.clips.some((c) => c.words.length);
    const scriptVisible = hasScriptPane();
    const selIdx = !scriptVisible ? selectedClipIndex(d) : null;
    const ownCaptions = st.caption_file?.captions > 0;
    const pictured = st.clips.find((c) => ["clip", "sequence", "freeze", "image"].includes(c.kind));
    // two crops of one picture that the agent placed: Follow and Keep in frame would replace them with one crop
    const split = st.clips.find((c) => c.split);
    const shapeOpts = SHAPES.filter(([v]) => (v === "source" ? st.source_size : v !== st.source_size));
    if (set.size && !shapeOpts.some(([v]) => v === set.size)) shapeOpts.push([set.size, set.size]);
    const shapeSel = h("select", {
      "aria-label": "Shape",
      onchange: (e) => mutate((n) => { n.set.size = e.target.value; }, { redrawSide: true }),
    }, shapeOpts.map(([v, t]) =>
      h("option", { value: v, selected: v === set.size, title: v === "source" ? st.source_size : v }, v === "source" ? `Source (${st.source_size})` : t)));
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fit = h("div", { class: "seg", role: "group", "aria-label": "Fill" }, [["auto", "Auto"], ["crop", "Crop"], ["pad", "Bars"], ["blur", "Blur"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(set.fit === v), onclick: () => mutate((n) => { n.set.fit = v; }, { redrawSide: true }) }, t)));
    const at = pictured ? (hasSourceRange(pictured) ? (pictured.in + pictured.out) / 2 : pictured.at || 0) : 0;

    // Cache the crop preview <img> element so toggling unrelated settings does not reload it.
    let focusControl = null;
    if (pictured) {
      const fKey = `${server.clipId}|${st.version}|${pictured.i}|${at.toFixed(2)}`;
      if (ui.frameKey !== fKey || !ui.frameImg) {
        ui.frameKey = fKey;
        ui.frameImg = h("img", {
          alt: "A picture from the source; the outlined part stays in the crop",
          src: `/api/clips/${server.clipId}/frame?i=${pictured.i}&t=${at.toFixed(2)}&v=${st.version}`,
        });
      }
      const curFocus = Array.isArray(set.focus) ? set.focus : [0.5, 0.5];
      const focusPtKey = (pt) => [round3(Number(pt[0]) || 0), round3(Number(pt[1]) || 0)].join(",");
      let fxInput, fyInput, fxField, fyField;
      const focusKeyEdit = fieldHistory(focusPtKey(curFocus), (n, val) => { n.set.focus = val.split(",").map(Number); });
      const syncFocusUI = () => {
        drawWindow(frame);
        const liveFocus = Array.isArray(draft()?.set?.focus) ? draft().set.focus : [0.5, 0.5];
        const [fx, fy] = liveFocus;
        const px = Math.round(fx * 100);
        const py = Math.round(fy * 100);
        frame.setAttribute("aria-label", `Keep in frame, ${px}% across, ${py}% down. Use arrow keys to move the crop.`);
        frame.setAttribute("aria-valuenow", String(px));
        frame.setAttribute("aria-valuetext", `${px}% across, ${py}% down`);
        if (document.activeElement !== frame) focusKeyEdit.sync(focusPtKey(liveFocus));
        if (fxInput && document.activeElement !== fxInput) { fxInput.value = String(px); fxField.sync(px); }
        if (fyInput && document.activeElement !== fyInput) { fyInput.value = String(py); fyField.sync(py); }
      };
      const frame = h("div", {
        class: "focus-frame",
        tabindex: 0,
        role: "slider",
        "aria-roledescription": "crop focus",
        "aria-valuemin": 0,
        "aria-valuemax": 100,
        title: "Click or use arrow keys to move what the crop keeps",
        onclick: (e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const pt = [round3(clamp((e.clientX - r.left) / r.width, 0, 1)), round3(clamp((e.clientY - r.top) / r.height, 0, 1))];
          const cur = Array.isArray(draft()?.set?.focus) ? draft().set.focus : [0.5, 0.5];
          if (focusPtKey(pt) === focusPtKey(cur)) return;
          mutate((n) => { n.set.focus = pt; });
          syncFocusUI();
        },
        onfocus: () => {
          const liveFocus = Array.isArray(draft()?.set?.focus) ? draft().set.focus : [0.5, 0.5];
          focusKeyEdit.sync(focusPtKey(liveFocus));
        },
        onkeydown: (e) => {
          if (e.metaKey || e.ctrlKey || e.altKey || ui.busy) return;
          const step = e.shiftKey ? 0.005 : 0.02;
          const cur = Array.isArray(draft()?.set?.focus) ? [...draft().set.focus] : [0.5, 0.5];
          const curKey = focusPtKey(cur);
          if (e.key === "ArrowLeft") cur[0] = round3(clamp(cur[0] - step, 0, 1));
          else if (e.key === "ArrowRight") cur[0] = round3(clamp(cur[0] + step, 0, 1));
          else if (e.key === "ArrowUp") cur[1] = round3(clamp(cur[1] - step, 0, 1));
          else if (e.key === "ArrowDown") cur[1] = round3(clamp(cur[1] + step, 0, 1));
          else return;
          e.preventDefault();
          e.stopPropagation();
          const nextKey = focusPtKey(cur);
          if (nextKey === curKey) return;
          const nextHist = focusKeyEdit.update(hist, nextKey);
          if (nextHist === hist) return;
          hist = nextHist;
          drawDraft();
          syncFocusUI();
        },
        onblur: () => focusKeyEdit.finish(),
      }, ui.frameImg, h("div", { class: "window" }));
      const parseFocusPct = (text) => {
        const v = numberValue(text);
        return v !== undefined && v >= 0 && v <= 100 ? Math.round(v) : undefined;
      };
      fxField = draftField(Math.round(curFocus[0] * 100), (n, pct) => {
        const prev = Array.isArray(n.set.focus) ? n.set.focus : [0.5, 0.5];
        n.set.focus = [round3(pct / 100), prev[1]];
      }, parseFocusPct, syncFocusUI);
      fyField = draftField(Math.round(curFocus[1] * 100), (n, pct) => {
        const prev = Array.isArray(n.set.focus) ? n.set.focus : [0.5, 0.5];
        n.set.focus = [prev[0], round3(pct / 100)];
      }, parseFocusPct, syncFocusUI);
      fxInput = h("input", {
        type: "number", min: 0, max: 100, step: 1,
        "aria-label": "Keep in frame horizontal position, percent",
        ...fxField,
      });
      fyInput = h("input", {
        type: "number", min: 0, max: 100, step: 1,
        "aria-label": "Keep in frame vertical position, percent",
        ...fyField,
      });
      ui.frameImg.onload = () => syncFocusUI();
      if (ui.frameImg.complete) queueMicrotask(() => syncFocusUI());
      else syncFocusUI();
      focusControl = h("div", { class: "focus-wrap" }, frame,
        h("div", { class: "focus-nums num" }, h("label", {}, "X %", fxInput), h("label", {}, "Y %", fyInput)));
    }

    const camClipNums = d.clips.flatMap((c, i) => (!c.removed && c.camera ? [i + 1] : []));
    const camProtectNote = camClipNums.length === 1
      ? `Clip ${camClipNums[0]} has its own camera framing and stays unchanged.`
      : camClipNums.length > 1
        ? `Clips ${camClipNums.slice(0, -1).join(", ")} and ${camClipNums.at(-1)} have their own camera framing and stay unchanged.`
        : "";
    const ft = framingTarget();

    const cardInputs = [0, 1, 2].map((i) => h("input", {
      type: "text", "aria-label": `End card line ${i + 1}`,
      placeholder: i === 0 ? "Title, such as the speaker's name" : "Another line (optional)",
      ...draftField(d.card[i] || "", (n, v) => { n.card[i] = v; }),
    }));

    const addSubtitle = h("button", { type: "button", onclick: addSubtitleHere, "data-add-subtitle": true },
      icon("plus"), "Add subtitle at playhead");
    const texts = textForm();
    const pictures = pictureForm();
    const values = sectionValues();

    const showCard = st.simple || speech || d.card.some((x) => x.trim());
    const formatSec = section("format", "Format", values.format,
      st.caption_file ? h("div", { class: "row2" }, h("span", {}, "Shape"), h("p", { class: "hint" },
        `${st.caption_file.name}, which the agent wrote, is drawn for this shape. Ask the agent to change the shape.`))
        : h("label", { class: "row2" }, h("span", {}, "Shape"), shapeSel),
      reshaped ? h("div", { class: "row2" }, h("span", {}, "Fill"), fit) : null,
      reshaped && split ? h("div", { class: "row2" }, h("span", {}, "Crop"), h("p", { class: "hint" },
        `Clip ${split.i + 1} shows two crops of its picture, which the agent placed. Ask the agent to change them.`)) : null,
      reshaped && set.fit === "crop" && !split ? h("label", { class: "row2" }, h("span", {}, "Follow"), h("span", { class: "opt" }, h("input", {
        type: "checkbox", checked: set.focus === "follow",
        onchange: (e) => mutate((n) => { n.set.focus = e.target.checked ? "follow" : [0.5, 0.5]; }, { redrawSide: true }),
      }), "Move the crop with the people in the picture")) : null,
      reshaped && set.fit === "crop" && !split && focusControl && set.focus !== "follow" ? h("div", { class: "row2" }, h("span", {}, "Keep in frame"), focusControl) : null,
      camProtectNote ? h("p", { class: "hint" }, camProtectNote) : null,
      st.simple ? h("label", { class: "row2" }, h("span", {}, "Length"), h("input", {
        type: "number", min: 1, step: 0.5, placeholder: "Keep the cuts as they are",
        ...draftField(set.length ?? null, (n, v) => { n.set.length = v; }, (text) => numberValue(text) ?? null),
      })) : null);
    const framingSec = ft && (scriptVisible || ft.idx === selIdx)
      ? section("framing", scriptVisible ? `Framing, clip ${ft.idx + 1}` : "Framing", values.framing, framingForm(ft)) : null;

    pane.append(h("div", { class: "inspector" },
      selIdx != null ? [clipItemForm(selIdx), framingSec,
        h("h2", { class: "video-settings" }, "Whole video")] : null,
      formatSec,
      scriptVisible ? framingSec : null,
      // captions from the agent's own script: the app cannot change them, and word fixes do not reach them
      ownCaptions ? section("captions", "Captions", values.captions, h("p", { class: "hint" },
        `Captions come from ${st.caption_file.name}, which the agent wrote. Ask the agent to change them.`))
        : speech ? section("captions", "Captions", values.captions,
          h("label", { class: "opt" }, h("input", {
            type: "checkbox", checked: !!set.captions,
            onchange: (e) => mutate((n) => { n.set.captions = e.target.checked; }, { redrawSide: true }),
          }), "Burn in captions"),
          set.captions ? [
            h("div", { class: "row2" }, h("span", {}, "Size"), h("div", { class: "seg", role: "group", "aria-label": "Caption size" },
              [["small", 0.8], ["medium", null], ["large", 1.25]].map(([t, v]) => h("button", {
                type: "button", "aria-pressed": String((set.caption_style?.size ?? 1) === (v ?? 1)),
                onclick: () => mutate((n) => restyle(n.set, { size: v }), { redrawSide: true }),
              }, t[0].toUpperCase() + t.slice(1))))),
            h("label", { class: "opt" }, h("input", {
              type: "checkbox", checked: !!set.caption_style?.background,
              onchange: (e) => mutate((n) => restyle(n.set, { background: e.target.checked ? "#000000AA" : null })),
            }), "On a box"),
            h("label", { class: "opt" }, h("input", {
              type: "checkbox", checked: highlighted(set),
              onchange: (e) => mutate((n) => setHighlight(st, n.set, e.target.checked)),
            }), "Highlight words"),
          ] : null) : null,
      d.subtitles.length ? section("subtitles", "Subtitles", values.subtitles,
        subtitleEditor({ lines: d.subtitles, selected: ui.selectedSubtitle, draftField,
          current: () => ui.timeline || deriveTimeline(st, draft()), onSelect: selectSubtitle, onRemove: removeSubtitle, onPlay: previewSubtitle }),
        h("div", { class: "add-list" }, addSubtitle),
        h("p", { class: "hint" }, "These lines stay at fixed times, even when you trim clips.")) : null,
      showCard ? section("card", "End card", values.card, cardInputs) : null,
      section("sound", "Sound", values.sound, soundForm(speech)),
      section("overlays", "Text and pictures", values.overlays, texts.rows, pictures.rows,
        h("div", { class: "add-list" }, texts.add, d.subtitles.length ? null : addSubtitle,
          h("button", { type: "button", onclick: () => openTitle() }, icon("plus"), "Add motion title"), pictures.adds),
        h("p", { class: "hint" }, "A picture sits over the video while the sound plays on. A held frame splits its clip at the playhead. A clip from another file goes after the clip at the playhead.")),
      st.history?.length ? section("versions", "Earlier versions", values.versions, versionsForm()) : null,
      section("export", "Export", values.export, exportForm()),
      section("next", "For next time", values.next,
        h("label", { class: "field" }, h("span", { class: "field-label" }, "Note"),
          h("textarea", {
            placeholder: "What should later edits do differently? For example: keep the laughs.",
            ...draftField(d.note, (n, v) => { n.note = v; }),
          })),
        h("div", { class: "ref-row" },
          h("button", {
            type: "button", class: st.reference_id ? "ref-btn pinned" : "ref-btn", "aria-pressed": String(!!st.reference_id),
            "aria-label": st.reference_id ? "Remove reference cut" : "Use as reference cut", disabled: !!ui.busy, onclick: toggleReference,
          }, icon("bookmark"), st.reference_id ? "Reference" : "Use as reference"),
          h("p", { class: "hint" }, "Agents look at reference cuts when they make later clips for this purpose."))),
      st.reviews ? h("p", { class: "hint" }, `${plural(st.reviews, "saved review")} so far.`) : null));
    if (server.changes) {
      const card = drawChanges(server.changes);
      // After a save in this view, what changed and the remember choices come first.
      if (ui.changesFirst) { card.style.margin = "0 0 16px"; pane.prepend(card); }
      else pane.append(card);
    }
  }

  function slider(value, min, max, apply, say, label) {
    const out = h("output", { class: "num" }, say(value));
    const input = h("input", { type: "range", min, max, step: 1, "aria-label": label, ...draftField(value, apply, Number) });
    input.addEventListener("input", () => { out.textContent = say(+input.value); });
    return h("div", { class: "range" }, h("span", {}, "Volume"), input, out);
  }

  function soundForm(speech) {
    const st = server.clip;
    const d = draft();
    const derived = ui.timeline || deriveTimeline(st, d);
    const derivedAudio = new Map((derived?.audio || []).map((x) => [x.draftAudioIndex, x]));
    const rows = d.audio.map((a, idx) => {
      const under = a.under !== null && a.under !== undefined;
      const da = derivedAudio.get(idx);
      let pinBlock = null;
      if (!a.removed && a.pin) {
        const unpinBtn = h("button", {
          class: "small", type: "button",
          onclick: () => {
            mutate((n) => {
              const live = deriveTimeline(server.clip, n).audio.find((x) => x.draftAudioIndex === idx);
              n.audio[idx].pin = null;
              if (live && !live.lost && live.end > live.start) {
                n.audio[idx].start = live.start;
                n.audio[idx].end = live.end;
                if (live.in != null) n.audio[idx].in = live.in;
              } else {
                n.audio[idx].start = null;
                n.audio[idx].end = null;
                n.audio[idx].in = n.audio[idx].request_in ?? server.clip.audio[n.audio[idx].i]?.request_in ?? 0;
              }
            }, { redrawScript: true, redrawSide: true });
            el.side.querySelector(`[data-audio="${idx}"]`)?.focus({ preventScroll: true });
          },
        }, "Keep at fixed time");
        if (da?.lost) {
          const reason = a.anchor?.reason ? `: ${sentenceCase(a.anchor.reason)}` : ".";
          pinBlock = [
            h("p", { class: "notice warn", role: "note" }, `Sound lost its moment${reason}`),
            h("div", { class: "sound-pin" }, unpinBtn),
          ];
        } else {
          const ownerIdx = da?.ownerDraftIndex;
          const clipNum = ownerIdx != null ? ownerIdx + 1 : (a.anchor?.clip != null ? a.anchor.clip + 1 : null);
          pinBlock = h("div", { class: "sound-pin num" },
            h("span", {}, `Pinned${clipNum ? ` to clip ${clipNum}` : ""} at ${mins(a.pin.at)}`),
            ownerIdx != null ? h("button", {
              class: "small", type: "button",
              onclick: () => {
                const live = deriveTimeline(server.clip, draft()).audio.find((x) => x.draftAudioIndex === idx);
                if (live?.ownerDraftIndex != null) showPassage(live.ownerDraftIndex);
              },
            }, `Show clip ${clipNum}`) : null,
            unpinBtn);
        }
      }
      return h("div", { class: `sound${a.removed ? " removed" : ""}`, role: "group", tabindex: -1,
        "data-audio": idx, "aria-label": `Audio track ${idx + 1}: ${a.name}` },
        h("div", { class: "sound-head" }, icon("music"), h("b", { title: a.name }, a.name),
          h("span", { class: "meta num" }, a.tempo ? `${Math.round(a.tempo)} BPM` : a.role === "music" ? "" : a.role),
          h("button", { class: a.removed ? "quiet small" : "quiet icon", type: "button",
            "aria-label": a.removed ? "Restore" : `Remove ${a.name}`, title: a.removed ? null : `Remove ${a.name}`,
            onclick: () => {
              mutate((n) => { n.audio[idx].removed = !n.audio[idx].removed; }, { redrawScript: true, redrawSide: true });
              el.side.querySelector(`[data-audio="${idx}"] .sound-head button`)?.focus({ preventScroll: true });
            },
          }, a.removed ? "Restore" : icon("trash"))),
        pinBlock,
        a.removed ? null : [
          under
            ? slider(a.under, 0, 60,
              (n, v) => { n.audio[idx].under = v; },
              (v) => `${v} dB under the voices`, `How far ${a.name} sits under the voices`)
            : slider(a.gain, -60, 24,
              (n, v) => { n.audio[idx].gain = v; },
              (v) => `${v > 0 ? "+" : ""}${v} dB`, `Level of ${a.name}`),
          under ? h("label", { class: "check" }, h("input", {
            type: "checkbox", checked: !!a.duck,
            onchange: (e) => mutate((n) => { n.audio[idx].duck = e.target.checked ? 12 : 0; }),
          }), " Come up between the voices") : null,
          h("label", { class: "check num fade-out" }, h("span", {}, "Fade out"), h("input", {
            type: "number", min: 0, max: 30, step: 0.5, "aria-label": `Fade out of ${a.name}, seconds`,
            ...draftField(a.fade_out, (n, v) => { n.audio[idx].fade_out = v; }, Number),
          }), "s"),
        ]);
    });
    const add = h("button", {
      type: "button",
      onclick: async () => {
        add.disabled = true;
        try {
          const r = await api("pick", { kind: "music" });
          if (!shell.isConnected) return;
          if (r.files.length) {
            mutate((n) => {
              for (const f of r.files) {
                n.audio.push({ i: null, name: f.name, source: f.path, role: "music", under: speech ? 18 : null, gain: 0, duck: 0, fade_out: 1.5, removed: false });
              }
            }, { redrawSide: true });
          } else {
            add.disabled = false;
          }
        } catch (err) { if (shell.isConnected) toast(err.message, true); add.disabled = false; }
      },
    }, icon("plus"), "Add music…");
    const level = st.sound.loudness !== null && st.sound.loudness !== undefined
      ? h("p", { class: "hint num" }, `The whole clip plays at ${st.sound.loudness.toFixed(1)} LUFS, peaks ${st.sound.peak.toFixed(1)} dBFS.`) : null;
    return [rows, h("div", { class: "add-list" }, add), level];
  }

  function selectSubtitle(index) {
    const line = draft().subtitles[index];
    if (!line || ui.busy) return;
    const fps = server.clip.fps || 30;
    const first = line.start === server.clip.subtitles?.[line.i]?.start ? line.frame : null;
    const t = ((first ?? Math.ceil(line.start * fps - 1e-6)) + .1) / fps;
    if (shell.classList.contains("focus-view")) { seekTimeline(t); return; }
    video.pause();
    if (ui.timeline?.timingIntact && t < server.clip.duration) seek(t);
    ui.selectedAudio = ui.selectedOverlay = null;
    ui.selectedSubtitle = index;
    syncTrackSelection();
    showSetting(".subtitle-editor textarea");
  }

  function previewSubtitle(index) {
    const { start, end } = draft().subtitles[index];
    const fps = server.clip.fps || 30;
    const first = Math.max(0, Math.floor((start - .5) * fps));
    const last = Math.ceil((Math.min(end, ui.timeline.total) + .5) * fps);
    openRangePreview([first, last], null, { title: "Subtitle preview", onFullPreview: () => openDraftPreview() });
  }

  function validSubtitles() {
    const bad = ui.timeline?.subtitles.find(line => line.problem && line.rough);
    if (!bad) return true;
    if (shell.classList.contains("focus-view")) toggleViewer();
    selectSubtitle(bad.index);
    return false;
  }

  function addSubtitleHere() {
    if (ui.busy || !validSubtitles()) return;
    video.pause();
    const { total, subtitles } = ui.timeline;
    const start = Math.round(Math.max(0, Math.min(video.currentTime, total - .1)) * 1000) / 1000;
    const next = subtitles.find(line => line.start > start);
    const end = Math.round(Math.min(total, start + 3, next?.start ?? total) * 1000) / 1000;
    ui.selectedSubtitle = draft().subtitles.length;
    mutate(n => { n.subtitles.push({ start, end, text: "", i: null }); });
    showSetting(".subtitle-editor textarea");
  }

  function removeSubtitle(index) {
    if (ui.busy) return;
    const sorted = ui.timeline.subtitles;
    const pos = sorted.findIndex(line => line.index === index);
    const next = (sorted[pos + 1] || sorted[pos - 1])?.index;
    ui.selectedSubtitle = next == null ? null : next > index ? next - 1 : next;
    mutate(n => { n.subtitles.splice(index, 1); });
    showSetting(next == null ? "[data-add-subtitle]" : ".subtitle-editor textarea");
  }

  function textForm() {
    const time = (idx, key, label, val) => h("input", {
      type: "number", min: 0, step: 0.1, "aria-label": label,
      ...draftField(+(+val).toFixed(2), (n, v) => { n.overlays[idx][key] = v; }, (text) => Number(text) >= 0 ? numberValue(text) : undefined),
    });
    const rows = draft().overlays.map((o, idx) => (o.kind !== "text" ? null : h("div", {
      class: `sound${o.removed ? " removed" : ""}`, role: "group", tabindex: -1,
      "data-overlay": idx, "aria-label": `Text overlay ${idx + 1}`,
    },
      h("div", { class: "sound-head" }, h("span", { class: "meta num" }, o.i === null ? "New text" : `${clock(o.start)} to ${clock(o.end)}`),
        h("button", {
          class: "quiet small", type: "button",
          onclick: () => mutate((n) => {
            if (n.overlays[idx].i === null) n.overlays.splice(idx, 1);
            else n.overlays[idx].removed = !n.overlays[idx].removed;
          }, { redrawSide: true }),
        }, o.removed ? "Restore" : "Remove")),
      o.removed ? null : h("input", {
        type: "text", placeholder: "What the text says", "aria-label": `Text on screen ${idx + 1}`,
        ...draftField(o.text, (n, v) => { n.overlays[idx].text = v; }),
      }),
      o.removed ? null : h("div", { class: "times" },
        "From", time(idx, "start", `Start of text ${idx + 1}, seconds`, o.start),
        "to", time(idx, "end", `End of text ${idx + 1}, seconds`, o.end), "s, at the",
        h("select", {
          "aria-label": `Where text ${idx + 1} sits`,
          onchange: (e) => { if (e.target.value) mutate((n) => { n.overlays[idx].position = e.target.value; }); },
        }, [
          ...(Array.isArray(o.position) ? [h("option", { value: "", disabled: true, selected: true }, "Custom")] : []),
          ...TEXT_POSITIONS.map(([v, label]) =>
            h("option", { value: v, selected: !Array.isArray(o.position) && o.position === v }, label)),
        ]))))).filter(Boolean);
    const add = h("button", {
      type: "button",
      onclick: () => {
        const dur = server.clip.duration || 0;
        const end = Math.round(Math.min(dur, Math.max(0.1, (video.currentTime || 0) + 3)) * 10) / 10;
        const t = Math.round(Math.max(0, Math.min(video.currentTime || 0, end - 0.1)) * 10) / 10;
        mutate((n) => {
          n.overlays.push({ i: null, kind: "text", text: "", start: t, end: Math.max(t + 0.1, end), position: "top", removed: false });
        }, { redrawSide: true });
        [...document.querySelectorAll('input[placeholder="What the text says"]')].pop()?.focus();
      },
    }, icon("plus"), "Add text at the playhead");
    return { rows, add };
  }

  // The clip under the playhead in the saved render, and its row in the draft while that row is unchanged.
  function atPlayhead() {
    const st = server.clip, t = video.currentTime || 0;
    const saved = [...st.clips].reverse().find((x) => t >= x.t && t < x.t + x.d);
    const d = draft();
    const r = saved ? d.clips.findIndex((x) => x.i === saved.i && !x.removed) : -1;
    return { t, saved, r, intact: r >= 0 && !clipChanged(st, d.clips[r]) };
  }

  function holdFrame() {
    const { t, saved, r, intact } = atPlayhead();
    if (!saved || saved.kind === "title" || saved.kind === "color") { toast("Move the playhead onto a video clip first.", true); return; }
    if (saved.kind === "sequence") { toast("To hold a sequence frame, add its numbered image as a still.", true); return; }
    if (saved.kind !== "clip") { toast("That clip is a still already: change how long it lasts instead.", true); return; }
    if (!intact) { toast("Save the changes to this clip first, then hold a frame in it.", true); return; }
    const speed = saved.speed || 1;
    const at = round2(saved.reverse ? saved.out - (t - saved.t) * speed : saved.in + (t - saved.t) * speed);
    const name = saved.source.split("/").pop();
    mutate((n) => {
      const row = n.clips[r];
      const hold = { i: null, kind: "freeze", source: row.source, at, d: HOLD, newD: HOLD, label: `${name} held at ${at}`,
        words: [], first: null, last: null, transition: null, removed: false };
      let parts = null; // the clip split at the held frame, so the hold sits where the playhead is
      if (said(row)) {
        const k = row.words.findLast((w) => w.k >= row.first && w.k <= row.last && w.s <= at)?.k;
        if (k !== undefined && k < row.last) {
          const first = { ...row, last: k };
          delete first.l_cut;
          parts = [first, makeContinuation(row, { first: k + 1 })];
        }
      } else if (!saved.reverse && at - row.in >= 0.1 && row.out - at >= 0.1) {
        const first = { ...row, out: at };
        delete first.l_cut;
        parts = [first, makeContinuation(row, { in: at })];
      }
      if (parts) n.clips.splice(r, 1, parts[0], hold, parts[1]);
      else n.clips.splice(r + 1, 0, hold);
    }, { redrawScript: true, redrawSide: true });
    toast(`Holds the frame at ${clock(t)} for ${HOLD} s. ${hasScriptPane() ? "Change how long under Clips." : "Change how long in Inspector."}`);
  }

  async function addFiles() {
    let files;
    try { files = (await api("pick", { kind: "more" })).files; } catch (err) { toast(err.message, true); return; }
    if (!files.length || !shell.isConnected) return;
    const { r } = atPlayhead();
    mutate((n) => {
      const rows = files.filter((f) => f.still || f.video).map((f) => (f.still
        ? { i: null, kind: "image", source: f.path, d: 3, newD: 3, label: f.name }
        : { i: null, kind: "clip", source: f.path, in: 0, out: round2(Math.min(f.duration || 5, 5)), speed: 1, label: f.name })
      ).map((x) => ({ ...x, words: [], first: null, last: null, transition: null, removed: false }));
      n.clips.splice(r >= 0 ? r + 1 : n.clips.length, 0, ...rows);
    }, { redrawScript: true, redrawSide: true });
    toast(files.length === 1 ? `Added ${files[0].name} after the clip at the playhead.` : `Added ${files.length} files after the clip at the playhead.`);
  }

  async function addPicture() {
    let files;
    try { files = (await api("pick", { kind: "picture" })).files; } catch (err) { toast(err.message, true); return; }
    if (!files.length || !shell.isConnected) return;
    const dur = server.clip.duration || 0;
    const t = round2(Math.max(0, Math.min(video.currentTime || 0, dur - 0.5)));
    mutate((n) => {
      n.overlays.push({ i: null, kind: "media", path: files[0].path, name: files[0].name, start: t,
        end: round2(Math.min(dur, t + 3)), box: [...PLACES[0][2]], still: true, removed: false });
    }, { redrawSide: true });
  }

  function pictureForm() {
    const time = (idx, key, label, val) => h("input", {
      type: "number", min: 0, step: 0.1, "aria-label": label,
      ...draftField(+(+val).toFixed(2), (n, v) => { n.overlays[idx][key] = v; }, (text) => Number(text) >= 0 ? numberValue(text) : undefined),
    });
    const rows = draft().overlays.map((o, idx) => (o.kind === "text" ? null : h("div", {
      class: `sound${o.removed ? " removed" : ""}`, role: "group", tabindex: -1,
      "data-overlay": idx, "aria-label": `Overlay ${idx + 1}: ${o.name}`,
    },
      h("div", { class: "sound-head" }, h("span", {}, h("b", {}, o.name), h("span", { class: "meta num" }, o.i === null ? " new" : "")),
        h("button", {
          class: "quiet small", type: "button",
          onclick: () => mutate((n) => {
            if (n.overlays[idx].i === null) n.overlays.splice(idx, 1);
            else n.overlays[idx].removed = !n.overlays[idx].removed;
          }, { redrawSide: true }),
        }, o.removed ? "Restore" : "Remove")),
      o.removed ? null : h("div", { class: "times" },
        "From", time(idx, "start", `Start of ${o.name}, seconds`, o.start),
        "to", time(idx, "end", `End of ${o.name}, seconds`, o.end), o.kind === "waveform" ? "s" : "s,",
        o.kind === "waveform" ? null : h("select", {
          "aria-label": `Where ${o.name} sits`,
          onchange: (e) => { const at = PLACES.find(([v]) => v === e.target.value); if (at) mutate((n) => { n.overlays[idx].box = [...at[2]]; }); },
        }, [
          ...(PLACES.some(([, , b]) => JSON.stringify(b) === JSON.stringify(o.box)) ? [] : [h("option", { value: "", disabled: true, selected: true }, "Where the agent put it")]),
          ...PLACES.map(([v, label, b]) => h("option", { value: v, selected: JSON.stringify(b) === JSON.stringify(o.box) }, label)),
        ]),
        o.kind === "media" ? h("label", {}, "Blend ", h("select", {
          onchange: (e) => mutate((n) => { n.overlays[idx].blend = e.target.value; }),
        }, ["normal", "multiply", "screen", "add"].map((v) =>
          h("option", { value: v, selected: v === (o.blend || "normal") }, v[0].toUpperCase() + v.slice(1))))) : null)))).filter(Boolean);
    const busy = !!ui.busy;
    return { rows, adds: [
      h("button", { type: "button", disabled: busy, onclick: addPicture }, icon("plus"), "Add a picture at the playhead…"),
      h("button", { type: "button", disabled: busy, onclick: holdFrame }, icon("pause"), "Hold the frame at the playhead"),
      h("button", { type: "button", disabled: busy, onclick: addFiles }, icon("film"), "Add a clip from another file…"),
    ] };
  }

  function versionsForm() {
    const list = server.clip?.history || [];
    if (!list.length) return [];
    return [
      h("div", { class: "items" }, list.map((rev) => h("div", { class: "ver-row" },
        h("span", { class: "k" }, rev.id),
        h("span", {}, h("b", {}, REV_BY[rev.by] || rev.by),
          h("span", { class: "meta num" }, `${secs(rev.duration)}, ${shape(rev.size)}, ${plural(rev.clips, "clip")}, ${when(rev.time)}`),
          rev.outside?.length ? h("span", { class: "meta" }, `Had changes made outside framx (${rev.outside.join("; ")}); Revert renders it without them`) : null),
        h("button", {
          class: "quiet small", type: "button", disabled: ui.busy,
          onclick: () => revertTo(rev.id),
        }, "Revert")))),
    ];
  }

  function exportForm() {
    const done = ui.exported?.clip === server.clipId && ui.exported.version === server.clip.version ? ui.exported.result : null;
    const unsaved = dirty();
    const go = h("button", {
      type: "button", disabled: !!ui.busy || !!ui.exporting || unsaved,
      onclick: async () => {
        ui.exporting = true;
        drawSide();
        try {
          const result = await api(`clips/${server.clipId}/export`, {});
          if (!shell.isConnected) return;
          ui.exported = { clip: server.clipId, version: server.clip.version, result };
        } catch (err) { if (shell.isConnected) toast(err.message, true); }
        ui.exporting = false;
        if (shell.isConnected) drawSide();
      },
    }, ui.exporting ? [h("span", { class: "spin" }), "Exporting…"] : [icon("film"), done ? "Export again" : "Export project"]);
    return [
      versionExport.update(server.clip, unsaved, !!ui.busy),
      h("h3", {}, "Editing project"),
      h("p", { class: "hint" }, unsaved
        ? "Save to export your project."
        : "Exports FCPXML, OpenTimelineIO and any subtitles next to the video. The project links to your original media."),
      h("div", { class: "button-row" }, go, done ? h("button", {
        class: "quiet", type: "button",
        onclick: () => api("reveal", { path: done.fcpxml }).catch((err) => toast(err.message, true)),
      }, icon("folder"), "Show in Finder") : null),
      done ? h("div", { class: "changes" }, h("p", { class: "hint" }, "What differs from the render"),
        h("ul", {}, done.notes.map((x) => h("li", {}, x)))) : null,
    ];
  }

  function drawWindow(frame) {
    const set = draft().set;
    const st = server.clip;
    const win = frame.querySelector(".window");
    const img = frame.querySelector("img");
    if (!win || !/^\d+x\d+$/.test(set.size || "")) return;
    const [sw, sh] = img?.naturalWidth && img?.naturalHeight
      ? [img.naturalWidth, img.naturalHeight]
      : st.source_size && /^\d+x\d+$/.test(st.source_size)
        ? st.source_size.split("x").map(Number)
        : [0, 0];
    if (!sw || !sh) return;
    const [tw, th] = set.size.split("x").map(Number);
    if (!tw || !th) return;
    const [fx, fy] = Array.isArray(set.focus) ? set.focus : [0.5, 0.5];
    const a = sw / sh;
    const b = tw / th;
    let w = 1;
    let hh = 1;
    if (b < a) w = b / a; else hh = a / b;
    const left = Math.min(Math.max(fx - w / 2, 0), 1 - w);
    const top = Math.min(Math.max(fy - hh / 2, 0), 1 - hh);
    Object.assign(win.style, { left: `${left * 100}%`, top: `${top * 100}%`, width: `${w * 100}%`, height: `${hh * 100}%` });
  }

  function drawChanges(r, inline = false) {
    const c = r.cost;
    const props = (r.proposals || []).filter((p) => p.kind !== "ask");
    const ask = (r.proposals || []).find((p) => p.kind === "ask");
    const boxes = props.map((p) => h("input", { type: "checkbox", checked: p.default_checked !== false }));
    const keepList = h("div", { class: "keep" }, props.map((p, i) => h("label", {}, boxes[i], h("span", {}, p.label))));
    const keepBtn = h("button", {
      onclick: async () => {
        try {
          const k = await api("keep", { items: props.filter((_, i) => boxes[i].checked) });
          if (!shell.isConnected) return;
          r.kept = k.kept.length;
          r.proposals = (r.proposals || []).filter((p) => p.kind === "ask");
          const pinned = (k.kept || []).find((x) => x.example_kind === "cut" && x.output === server.clip?.output);
          if (pinned && server.clip) server.clip.reference_id = pinned.id;
          drawSide();
          toast(k.kept.length ? `Kept ${plural(k.kept.length, "preference")} for next time.` : "Nothing new to keep.");
        } catch (err) { if (shell.isConnected) toast(err.message, true); }
      },
    }, "Keep selected");
    const problems = r.problems || [];
    return h("div", { class: `changes panel card-pad${inline ? " inline-changes" : ""}`, style: inline ? undefined : { marginTop: "16px" } },
      h("h3", { tabindex: -1 }, "What changed"),
      r.instruction && !c ? h("p", { class: "muted small" }, `From your request: “${r.instruction}”.`) : null,
      (r.changes || []).length ? h("ul", {}, r.changes.map((t) => h("li", {}, t))) : h("p", { class: "muted" }, "Nothing changed."),
      c ? h("p", { class: "muted small num" }, `Edit cost ${c.total}: ${plural(c.words, "word")} of speech, ${plural(c.settings, "setting")}, ${plural(c.spellings, "caption word")}${c.clips ? `, ${plural(c.clips, "clip or text change")}` : ""}.`) : null,
      problems.length ? h("ul", { class: "report" }, problems.map((t) => h("li", { style: { color: "var(--red)" } }, t))) : null,
      props.length ? [h("h3", {}, "Remember for next time?"), keepList, keepBtn] : null,
      ask ? drawAsk(r, ask) : null,
      r.answered ? h("p", { class: "small" }, `Kept for ${r.answered.group}: ${[r.answered.text && `“${r.answered.text}”`, r.answered.seconds && `about ${r.answered.seconds} s`].filter(Boolean).join(", ")}`) : null,
      r.kept !== undefined || r.answered ? h("p", { class: "small" }, h("a", { href: "#/remembers" }, "See what framx remembers")) : null);
  }

  function drawAsk(r, q) {
    let pickedId = null;
    const ready = () => { send.disabled = !(text?.value.trim() || +secInput?.value > 0); };
    const text = q.content ? h("textarea", {
      rows: 2, placeholder: "For example: keep the main argument in order and end on the conclusion; cut the jokes.",
      "aria-label": q.label, oninput: ready,
    }) : null;
    const secInput = q.length ? h("input", {
      type: "number", min: 1, step: 1, placeholder: q.kept ? String(Math.round(q.kept)) : "",
      oninput: ready, "aria-label": `Length of ${q.group}, seconds`,
    }) : null;
    const send = h("button", {
      disabled: true,
      onclick: async () => {
        send.disabled = true;
        const saidAns = { text: text?.value.trim() || "", seconds: +secInput?.value > 0 ? +secInput.value : null };
        try {
          await api("answer", { ...saidAns, purpose: q.purpose, edit: r.edit, replaces: pickedId ? [pickedId] : [] });
          if (!shell.isConnected) return;
          r.answered = { ...saidAns, group: q.group };
          r.proposals = r.proposals.filter((p) => p !== q);
          drawSide();
          toast("Kept. Later clips for this purpose follow it.");
        } catch (err) { if (shell.isConnected) toast(err.message, true); send.disabled = false; }
      },
    }, "Remember this");
    const guesses = q.guesses.length ? h("div", { class: "guesses" }, h("p", { class: "hint" }, "The agent's reading of your changes so far:"),
      q.guesses.map((g) => h("button", {
        type: "button", class: "quiet small guess",
        onclick: () => { pickedId = g.id; text.value = g.text; ready(); text.focus(); },
      }, g.text))) : null;
    const length = secInput ? h("label", { class: "check num" }, q.content ? "Length: about" : "About", secInput, "seconds") : null;
    ready();
    return h("div", { class: "ask" }, h("h3", {}, q.label),
      h("p", { class: "hint" }, q.content
        ? "One answer in your words teaches framx more than many edits. Later clips for this purpose follow it."
        : "framx learns the length from the clips you keep, and you may keep one that is near enough. Saying it keeps later clips to the length you want."),
      q.kept ? h("p", { class: "hint num" }, `Your kept clips run about ${Math.round(q.kept)} s.`) : null,
      guesses, text, length, h("div", {}, send));
  }

  // A new report holds new finding objects: point a running preview at the same problem there,
  // listed or accepted, or stop it when the problem is gone.
  function keepPreview(check) {
    if (!preview) return;
    const old = preview.issue;
    const same = (f) => f.title === old.title && f.at === old.at && (f.end ?? f.at) === (old.end ?? old.at);
    const match = check.findings.find(same) || (check.accepted || []).find(same);
    if (match) preview.issue = match;
    else { clearPreview(); video.pause(); }
  }

  async function refreshCheck(run) {
    const { id, version } = server.clip;
    if (run) {
      if (ui.busy || ui.checking === version) return;
      ui.checking = version; ui.checkError = null; drawSide(); drawTabs();
    }
    try {
      const { check } = await api(`clips/${id}/check`, run ? { version } : undefined);
      if (check && server.clip?.id === id && check.version === server.clip.version) {
        keepPreview(check);
        server.clip.check = check;
      }
      else if (run && shell.isConnected && server.clip?.version === version)
        toast("The video has changed. Reopen the clip to review the new render.", true);
    } catch (err) {
      if (run) ui.checkError = { version, message: err.message };
      else if (shell.isConnected) toast(err.message, true);
    }
    finally {
      if (run && ui.checking === version) ui.checking = null;
      if (shell.isConnected) {
        if (ui.sideTab === "checks") drawSide();
        else drawSideTabs();
        drawTabs();
      }
    }
  }

  function loadPreview(clip) {
    stopListening();
    draftPreview.reset();
    ui.frameKey = ui.frameImg = null;
    ui.clipFrames.clear();
    ui.camBox = "from";
    if (server.videoId !== clip.source_id || !server.source?.words) server.sentences = server.source = null;
    server.videoId = clip.source_id;
    loadTranscript();
    clearPreview();
    ui.openFindings.clear();
    ui.selected = !hasScriptPane() && clip.clips.length ? 0 : null;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    video.poster = `/api/clips/${clip.id}/thumb?t=0&v=${clip.version}`;
    video.src = `/api/clips/${clip.id}/video?v=${clip.version}`;
  }

  function issueControls(issue) {
    if (issue.at == null) return null;
    const at = Math.min(issue.at, server.clip.duration);
    const start = Math.max(0, at - 1.5);
    const end = Math.min(server.clip.duration, start + 8, (issue.end ?? at) + 1.5);
    const range = `${clock(start)} to ${clock(end)}`;
    const button = h("button", { class: "small", onclick: () => {
      if (preview?.issue === issue && !video.paused) { clearPreview(); video.pause(); }
      else playPreview(preview?.issue !== issue);
    } });
    const replayLabel = `Replay from ${clock(start)}: ${issue.title}`;
    const replay = h("button", { class: "small", title: replayLabel, "aria-label": replayLabel, onclick: () => {
      button.focus();
      playPreview(true);
    } }, icon("redo"));

    function updateControls() {
      const selected = preview?.issue === issue;
      const paused = selected && video.paused;
      const action = paused ? "Resume preview" : selected ? "Stop preview" : `Preview ${range}`;
      button.title = `${action}: ${issue.title}`;
      button.setAttribute("aria-label", button.title);
      button.replaceChildren(icon(selected && !paused ? "stop" : "play"));
      if (paused) button.append("Resume");
      replay.hidden = !paused;
    }
    async function playPreview(fromStart) {
      if (fromStart) {
        seek(start);
        preview = { issue, end, updateControls };
        updateControls();
      }
      const current = preview;
      try {
        await video.play();
        if (current === preview) updateControls();
      } catch (err) {
        if (current === preview) {
          if (fromStart) clearPreview();
          else updateControls();
          if (shell.isConnected && err.name !== "AbortError") toast(err.message, true);
        }
      }
    }
    if (preview?.issue === issue) preview.updateControls = updateControls;
    updateControls();
    return h("div", { class: "issue-controls" },
      h("button", { class: "small num", "aria-label": `Go to ${clock(at)}: ${issue.title}`, onclick: () => seek(at) }, clock(at)), button, replay);
  }

  function drawChecks(pane) {
    if (!server.clip) { pane.append(h("p", { class: "muted small" }, "Checks are available after rendering.")); return; }
    const check = server.clip.check;
    const checking = ui.checking === server.clip.version;
    const form = h("div", { class: "form checks" });
    pane.append(form);
    // Save and check opens this tab, so point to the remember choices that the save left in Settings.
    if (ui.changesFirst && server.changes?.proposals?.length && !dirty()) {
      form.append(h("div", { class: "notice" }, h("span", {}, "framx can remember something from this save."),
        h("button", { class: "small", onclick: () => { ui.pane = "side"; ui.sideTab = "clip"; ui.prevSideTab = "clip"; drawSide(); drawTabs(); showChanges(); } },
          "Choose what to keep")));
    }
    if (check) {
      const n = check.findings.length, accepted = check.accepted || [];
      form.append(h("h2", { class: "status-line" }, h("span", { class: `dot ${n ? "warn" : "ok"}` }),
        n ? `${plural(n, "issue")} to review` : accepted.length ? `Checks passed, ${plural(accepted.length, "problem")} accepted` : "Checks passed"));
      if (check.notice) form.append(h("p", { class: "notice" }, check.notice));
      const ordered = [...check.findings].sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity));
      for (const issue of ordered) {
        const key = JSON.stringify([issue.detail, issue.at, issue.end]);
        const links = findingTargets(server.clip, draft(), issue).map(({ index, audioIndex, overlayIndex, t }) => {
          const label = audioIndex !== undefined ? `Show audio track ${audioIndex + 1}`
            : overlayIndex !== undefined ? `Show overlay ${overlayIndex + 1}`
            : index === -1 ? "Show end card" : `Show clip ${index + 1}`;
          return h("button", { class: "small", onclick: () => {
            video.pause();
            if (Number.isFinite(t)) seek(t);
            if (audioIndex !== undefined) showSetting(`[data-audio="${audioIndex}"]`);
            else if (overlayIndex !== undefined) showSetting(`[data-overlay="${overlayIndex}"]`);
            else showPassage(index);
          } }, label);
        });
        const details = h("details", { open: ui.openFindings.has(key), ontoggle: (e) => {
          const d = e.currentTarget;
          if (d.isConnected) {
            if (d.open) ui.openFindings.add(key); else ui.openFindings.delete(key);
          }
        } }, h("summary", {}, issue.title), h("p", { class: "muted small" }, issue.detail),
          links.length ? h("div", { class: "finding-clips" }, links) : null,
          !issue.asked && issue.scopes?.length ? h("div", { class: "finding-clips" },
            h("span", { class: "small muted" }, "Or leave it as it is:"), acceptButtons(issue, check)) : null);
        form.append(h("div", { class: "check-issue" },
          details, issueControls(issue)));
        // The agent may only ask; its reason sits next to the preview, labelled as the agent's.
        if (issue.asked) form.append(h("div", { class: "notice" }, h("div", {},
          h("p", {}, h("b", {}, "The agent asks you to accept it. "), `Its reason: “${issue.asked.why}”`),
          issue.asked.state === "declined" ? h("p", { class: "small muted" }, "You declined. You can still accept it.") : null,
          h("div", { class: "finding-clips" }, acceptButtons(issue, check),
            issue.asked.state === "asked" ? h("button", { class: "small", onclick: () => decide(issue, "decline") }, "Decline") : null))));
      }
      if (accepted.length) form.append(h("h3", {}, "Accepted by you"));
      for (const issue of accepted) {
        const how = issue.scope === "purpose" ? `for clips like “${issue.like}”` : "for this clip";
        form.append(h("div", { class: "check-issue" },
          h("details", {}, h("summary", {}, issue.title), h("p", { class: "muted small" }, issue.detail)), issueControls(issue)),
        h("div", { class: "finding-clips" },
          h("span", { class: "small muted" }, `Accepted ${how} on ${issue.decided.time}. The check lists it as accepted, not fixed.`),
          h("button", { class: "small", onclick: () => forgetAccepted(issue) }, "Forget")));
      }
      form.append(h("details", {}, h("summary", {}, "Measurements"),
        h("ul", { class: "report muted" }, check.measurements.map((line) => h("li", {}, line))),
        check.note ? h("p", { class: "small muted" }, check.note) : null));
    } else {
      form.append(h("h2", {}, "This render hasn’t been checked"));
    }
    if (ui.checkError?.version === server.clip.version) form.append(h("p", { class: "notice error", role: "alert" }, ui.checkError.message));
    if (dirty()) {
      form.append(h("p", { class: "small muted" }, "Checks apply to the saved video."),
        h("button", { class: "primary", disabled: !!ui.busy || checking, onclick: () => saveEdit(true) },
          ui.busy || "Save and check"));
    } else {
      form.append(h("button", { disabled: checking || !!ui.busy, onclick: () => refreshCheck(true) },
        checking ? h("span", { class: "spin" }) : null, checking ? "Checking…" : check ? "Check again" : "Check the clip"));
    }
  }

  function acceptButtons(issue, check) {
    return [
      issue.scopes?.includes("clip") ? h("button", { class: "small", onclick: () => decide(issue, "accept", "clip") }, "Accept for this clip") : null,
      issue.scopes?.includes("purpose") ? h("button", {
        class: "small", title: `Later clips whose purpose is like “${check.purpose}” keep it too`,
        onclick: () => decide(issue, "accept", "purpose"),
      }, "Accept for clips like this") : null,
    ];
  }

  async function decide(issue, action, scope) {
    const { id, version } = server.clip;
    try {
      const { check } = await api("exceptions", {
        clip: id, version, action, scope,
        key: [issue.kind ?? null, issue.track ?? null, issue.at ?? null, issue.end ?? null, issue.title, issue.detail],
      });
      if (server.clip?.id === id && check?.version === server.clip.version) { keepPreview(check); server.clip.check = check; }
      toast(action === "decline" ? "Declined. The problem stays." : "Accepted. The check lists it as accepted, not fixed.");
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
    if (shell.isConnected) { drawSide(); drawTabs(); }
  }

  async function forgetAccepted(issue) {
    try {
      await api("forget", { id: issue.exception });
      toast("Forgotten. The problem is back on the list.");
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
    refreshCheck(false);
  }

  // ----- timeline & playback sync -----
  function drawTimeline() {
    views.hidden = !server.clip || !draft()?.clips.length || shell.classList.contains("focus-view");
    tlBody.hidden = ui.shots && !views.hidden;
    board.root.hidden = !tlBody.hidden;
    [...views.children].forEach((b, i) => b.setAttribute("aria-pressed", String(!!i === tlBody.hidden)));
    if (tlBody.hidden) {
      tlBody.replaceChildren();
      ui.timeline = deriveTimeline(server.clip, draft());
      board.draw(server.clip, draft(), ui.timeline, ui.selected);
      drawTimelineHead();
      drawPassageTimes();
      return;
    }
    const out = renderTimeline({
      container: tlBody,
      clip: server.clip,
      draft: draft(),
      live: server.live,
      plan: server.plan,
      picks: server.picks,
      shownPicks: shownPicks() || [],
      stage: server.stage,
      target: server.clip ? server.clip.settings.length : (server.run?.length || server.target),
      sentences: server.sentences,
      calm: calm.matches,
      tlDrawn: ui.tlDrawn,
      selectedClip: ui.selected,
      selectedAudio: ui.selectedAudio,
      selectedOverlay: ui.selectedOverlay,
      selectedSubtitle: ui.selectedSubtitle, onSelectSubtitle: selectSubtitle,
      onSelect: (segment) => {
        if (shell.classList.contains("focus-view")) seekTimeline(segment.t);
        else selectPassage(segment);
      },
      onSelectAudioClip: (sp) => {
        if (shell.classList.contains("focus-view")) {
          seekTimeline(sp.start);
          return;
        }
        if (!ui.timeline?.dirty) seek(sp.start);
        showPassage(sp.draftIndex);
      },
      onSelectAudio: (a) => {
        if (shell.classList.contains("focus-view")) {
          if (!a.lost) seekTimeline(a.start);
          return;
        }
        if (!a.lost && !ui.timeline?.dirty) seek(a.start);
        ui.selectedAudio = a.draftAudioIndex;
        ui.selectedOverlay = null;
        drawTime();
        showSetting(`[data-audio="${a.draftAudioIndex}"]`);
      },
      onSelectOverlay: (o) => {
        if (shell.classList.contains("focus-view")) {
          seekTimeline(o.start);
          return;
        }
        if (!ui.timeline?.dirty) seek(o.start);
        ui.selectedOverlay = o.draftOverlayIndex;
        ui.selectedAudio = null;
        drawTime();
        showSetting(`[data-overlay="${o.draftOverlayIndex}"]`);
      },
      onSeek: seekTimeline,
    });
    ui.span = out.span;
    ui.timeline = out.derived;
    ui.tlDrawn = out.tlDrawn;
    drawTimelineHead();
    drawPlayhead();
    drawPassageTimes();
  }

  function drawPassageTimes() {
    if (!ui.timeline) return;
    const labels = el.script.querySelectorAll(".passage-time");
    for (const segment of ui.timeline.segs) {
      const label = labels[segment.draftIndex];
      if (label) label.textContent = `${ui.timeline.timingIntact ? "" : "≈ "}${clock(segment.t)}, ${secs(segment.d)}`;
    }
    if (!hasScriptPane()) drawSectionValues();
  }

  function drawTimelineHead() {
    const edited = server.clip && ui.timeline?.dirty;
    unsaved.hidden = !edited;
    if (edited) {
      unsaved.textContent = `Unsaved changes, about ${secs(ui.timeline.total)}`;
      unsaved.title = unsaved.textContent;
    }
    renderTimelineHead({
      head: tlInfo,
      showCount: hasScriptPane(),
      clip: server.clip,
      live: server.live,
      plan: server.plan,
      shownPicks: shownPicks() || [],
      stage: server.stage,
      target: server.clip ? server.clip.settings.length : (server.run?.length || server.target),
    });
    if (!board.root.hidden) tlInfo.append(h("span", { class: "shots-hint" },
      edited ? "Saved frames" : "Drag shots to reorder"));
  }

  function drawPlayhead() {
    const ph = $("playhead");
    if (!ph || !server.clip) return;
    ph.hidden = ui.timeline && !ui.timeline.timingIntact;
    ph.style.left = `${(100 * (video.currentTime || 0)) / ui.span}%`;
  }

  function openDraftPreview(index = 0, fraction = 0, play = true) {
    if (!validSubtitles()) return;
    stopListening();
    video.pause();
    draftPreview.open(server.clip.id, { ...buildSaveBody(server.clip, draft()), version: server.clip.version }, index, fraction, play);
  }

  function seekTimeline(t) {
    if (!ui.timeline?.dirty) { seek(t); return; }
    const segs = ui.timeline.segs;
    const i = segs.findLastIndex((s) => s.t <= t);
    if (i >= 0) openDraftPreview(i, Math.min(1, Math.max(0, (t - segs[i].t) / segs[i].d)), false);
  }

  // Keep live word follow active on unchanged clips even when other edits are unsaved.
  function follow() {
    const tab = ui.scriptTab || (server.clip ? "clip" : "source");
    let word = null;
    let row = null;
    if (server.clip && tab === "clip") {
      const t = video.currentTime;
      const c = [...server.clip.clips].reverse().find((x) => t >= x.t && t < x.t + x.d);
      const d = draft();
      const draftClip = c && d ? d.clips.find((x) => x.i === c.i && !x.removed) : null;
      const intact = draftClip && !clipChanged(server.clip, draftClip);
      if (c && intact) {
        row = el.script.querySelector(`.passage[data-i="${c.i}"]`);
        const src = c.in + (t - c.t) * (c.speed || 1);
        for (const b of row && c.words.length ? row.querySelectorAll(".w.in") : []) {
          if (+b.dataset.s <= src + 0.04) word = b; else break;
        }
      }
    }
    if (word !== ui.nowWord) { ui.nowWord?.classList.remove("now"); word?.classList.add("now"); ui.nowWord = word; }
    if (row !== ui.nowRow) {
      ui.nowRow?.classList.remove("playing");
      row?.classList.add("playing");
      ui.nowRow = row;
      if (row && !video.paused) row.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
    }
    updateStageNote();
  }

  function seekPassage(s) {
    const saved = server.clip.clips[s.k];
    if (!saved) return;
    const row = draft().clips[s.draftIndex];
    let at = saved.t;
    if (row?.kind === "clip") {
      const first = said(row) && row.first !== saved.first ? row.words.find((w) => w.k === row.first)?.s : undefined;
      const offset = saved.reverse ? saved.out - row.out : (first ?? row.in) - saved.in;
      at += Math.max(0, Math.min(saved.d, offset / (saved.speed || 1)));
    }
    seek(at);
  }

  function selectPassage(s) {
    if (server.clip) {
      seekPassage(s);
      showPassage(s.draftIndex);
      return;
    }
    if (s.card) return;
    ui.selected = s.k;
    drawScript();
  }

  function editAtPlayhead(time, spans, sourceStarts) {
    stopListening();
    clearPreview();
    closePop();
    const { index, word } = playbackTarget(draft(), time, spans, sourceStarts);
    showPassage(index, word);
  }

  function showPassage(index, word) {
    if (index === -1) {
      showSetting('[aria-label="End card line 1"]');
      return;
    }
    if (!hasScriptPane()) {
      ui.selected = index;
      ui.selectedAudio = null;
      ui.selectedOverlay = null;
      ui.pane = "side";
      ui.sideTab = "clip";
      ui.prevSideTab = "clip";
      updateStageNote();
      drawTime();
      drawSide();
      const item = el.side.querySelector(".clip-item");
      const timing = item?.querySelector('details[data-sec="clip-item"]');
      if (timing) timing.open = true;
      drawTabs();
      if (item) {
        item.focus({ preventScroll: true });
        item.scrollIntoView({ block: "nearest" });
      }
      return;
    }
    ui.pane = "script";
    ui.scriptTab = "clip";
    ui.selected = index;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    drawScript();
    updateStageNote();
    drawTime();
    if (ui.sideTab === "clip" && server.clip) drawSide();
    const row = el.script.querySelector(`.passage[data-k="${index}"]`);
    if (!row) return;
    const button = word && row.querySelector(`[data-word="${word.k}"]`);
    focusTarget(button || row);
    if (button) openPop(button, index, word);
  }

  function showSetting(selector) {
    const audioMatch = selector.match(/^\[data-audio="(\d+)"\]$/);
    const overlayMatch = selector.match(/^\[data-overlay="(\d+)"\]$/);
    if (audioMatch || overlayMatch) ui.selectedSubtitle = null;
    if (audioMatch) {
      ui.selectedAudio = Number(audioMatch[1]);
      ui.selectedOverlay = null;
      drawTime();
    } else if (overlayMatch) {
      ui.selectedOverlay = Number(overlayMatch[1]);
      ui.selectedAudio = null;
      drawTime();
    }
    ui.pane = "side";
    ui.sideTab = "clip";
    ui.prevSideTab = "clip";
    drawSide();
    const target = el.side.querySelector(selector);
    if (!target) return;
    const sec = target.closest("details");
    if (sec) {
      sec.classList.add("reveal-target");
      sec.open = true;
    }
    focusTarget(target);
    sec?.classList.remove("reveal-target");
  }

  function focusTarget(target) {
    drawTabs();
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start" });
  }

  // ----- actions -----
  // Bring "What changed" and the remember choices into view, with focus on their heading.
  function showChanges() {
    const card = el.side.querySelector(".changes");
    if (!card) return;
    card.querySelector("h3").focus({ preventScroll: true });
    card.scrollIntoView({ block: "start" });
  }

  async function saveEdit(andCheck = false) {
    if (ui.busy || !dirty() || !validSubtitles()) return;
    let offer = false;
    stopListening();
    ui.busy = andCheck ? "Saving and checking…" : "Rendering…";
    el.script.inert = el.side.inert = true;
    drawTop(); drawSide();
    try {
      const body = buildSaveBody(server.clip, draft());
      const r = await api(`clips/${server.clipId}/save`, { ...body, version: server.clip.version, check: andCheck, eid: window.__framxEid || null });
      if (!shell.isConnected) return;
      server.clip = r.state;
      hist = createHistory(createDraft(r.state));
      server.changes = r;
      offer = !andCheck && !!r.proposals?.length;
      ui.sideTab = andCheck ? "checks" : "clip";
      if (!andCheck) ui.prevSideTab = "clip";
      if (andCheck || offer) ui.pane = "side";
      ui.changesFirst = true;
      ui.checkError = r.check_error ? { version: r.state.version, message: `Saved. The check failed. ${r.check_error}` } : null;
      loadPreview(r.state);
      const sent = r.notified ? " Review sent back to your agent." : "";
      if (r.notified) server.reviewing = false;
      if (r.warning) toast(r.warning + sent, true);
      else if (!andCheck) toast((offer ? "Rendered. Choose what framx should remember." : "Rendered.") + sent);
      else if (sent) toast(sent.trim());
    } catch (err) {
      if (shell.isConnected) toast(err.message, true);
    } finally {
      el.script.inert = el.side.inert = false;
      ui.busy = null;
      if (shell.isConnected) {
        drawAll();
        if (offer) showChanges();
        else if (andCheck) el.side.querySelector(".checks button")?.focus({ preventScroll: true });
      }
    }
  }

  async function revertTo(revId) {
    if (ui.busy) return;
    if (dirty() && !confirm("You have unsaved changes. Revert to an earlier version and discard them?")) return;
    stopListening();
    ui.busy = "Restoring…";
    el.script.inert = el.side.inert = true;
    drawTop();
    drawSide();
    try {
      const r = await api(`clips/${server.clipId}/revert`, { id: revId });
      if (!shell.isConnected) return;
      server.clip = r.state;
      hist = createHistory(createDraft(r.state));
      server.changes = null;
      loadPreview(r.state);
      toast(r.warning || `Reverted to ${revId}.`, !!r.warning);
    } catch (err) {
      if (shell.isConnected) toast(err.message, true);
    } finally {
      el.script.inert = el.side.inert = false;
      ui.busy = null;
      if (shell.isConnected) drawAll();
    }
  }

  async function cancel() {
    try { await api(`runs/${server.run.id}/cancel`, {}); } catch (err) { toast(err.message, true); }
  }

  async function attachRun(runId) {
    if (!server.run || runId !== server.run.id) { go(`#/run/${runId}`); return; }
    const run = await api(`runs/${runId}`);
    if (!shell.isConnected || !isCurrent()) return;
    server.run = run;
    server.convo = [];
    server.steps = {};
    server.progress = null;
    for (const ev of run.events) apply(ev, false);
    if (ACTIVE.includes(run.status)) listen(run.events.length);
    drawAll();
  }

  function retryButton() {
    const original = server.run?.compare_prompt || server.run?.shot_note;
    return h("button", { onclick: retry }, icon("redo"), original ? "Retry original only" : "Start again");
  }

  async function retry() {
    if (retrying || !server.run) return;
    retrying = true;
    const m = server.run;
    try {
      const r = m.base?.clip
        ? await api(`clips/${m.base.clip}/ask`, { text: m.want, agent: m.agent })
        : await api("runs", {
          video: m.video_id, want: m.want, purpose: m.purpose, length: m.length, size: m.size,
          agent: m.agent, talk: m.talk, music: m.music, more: m.more, count: m.compare_prompt || m.shot_note ? 1 : m.outputs?.length, propose: m.propose,
        });
      if (!shell.isConnected || !isCurrent()) return;
      await attachRun(r.id);
    } catch (err) {
      if (shell.isConnected && isCurrent()) toast(err.message, true);
    } finally {
      retrying = false;
    }
  }

  // The app asks this before an in-app link or Back leaves the editor.
  teardown.canLeave = () => ui.busy || proposal.accepting()
    ? confirm("framx is still working on this clip, and it finishes whether you stay or not. Leave now?")
    : !dirty() || confirm("You have unsaved changes. Leave this clip and discard them?");
  return teardown;
}
