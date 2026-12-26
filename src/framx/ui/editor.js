// The editor owns the session and its lifetime. Each controller owns one area of the workspace.
import { tx } from "./i18n.js";
import { $, ACTIVE, api, closePop, h, icon, toast, when } from "./api.js";
import { createDraftPreview } from "./draft-preview.js";
import {
  cloneDraft, createDraft, createHistory, fieldHistory, inFrame, isDirty, pushHistory, redoHistory, undoHistory,
} from "./draft.js";
import { createAssets } from "./editor-assets.js";
import { createAssistant } from "./editor-assistant.js";
import { createChecks } from "./editor-checks.js";
import { createClips } from "./editor-clips.js";
import { createBlur } from "./editor-blur.js";
import { createFraming } from "./editor-framing.js";
import { createInspector } from "./editor-inspector.js";
import { createLayers } from "./editor-layers.js";
import { createProject } from "./editor-project.js";
import { createScript } from "./editor-script.js";
import { createShell } from "./editor-shell.js";
import { createStage } from "./editor-stage.js";
import { createTimelineTools } from "./editor-timeline.js";
import { createViewer } from "./editor-viewer.js";
import { followShots } from "./follow-shots.js";
import { createKeeper } from "./kept-draft.js";
import { createLayout } from "./live-layout.js";
import { createProposal, firstCutReview } from "./proposal.js";
import { createStoryboard } from "./storyboard.js";
import { createReviewPin } from "./review-pin.js";
import { createVersionExport } from "./versions.js";

export async function editor(kind, id, panel, isCurrent = () => true) {
  const studio = {};
  // Immutable/server-owned state vs user-editable draft history vs lightweight view state.
  const server = {
    run: null, agent: null, model: null, convo: [], steps: {}, progress: null, connections: null,
    picks: null, stage: null, target: null, plan: null, live: null,
    clip: null, clipId: kind === "clip" ? id : null, sentences: null, source: null, videoId: null,
    changes: null, candidates: [],
    reviewing: false, // an agent waits for this review to end
  };
  const session = { hist: null, listening: null, preview: null };
  let peers; // the other tabs that have this clip open
  const tellTabs = (data) => peers?.postMessage(data);
  const ui = {
    scriptTab: null, sideTab: "assistant", prevSideTab: "assistant", pane: null, selected: null, selectedAudio: null, selectedOverlay: null, selectedSubtitle: null,
    query: "", busy: null, checking: null, checkError: null, shown: null, revealTimer: null, flash: null,
    es: null, span: 10, tlDrawn: 0, nowWord: null, nowRow: null,
    frameImg: null, frameKey: null, clipFrames: new Map(), camBox: "from",
    openFindings: new Set(), changesFirst: false, request: "", requestAgent: null,
    shots: false, askShot: null, syncComposer: null, notes: [], noteDialog: null, newer: false, leftOut: null,
  };

  const draft = () => session.hist?.present ?? null;
  const dirty = () => isDirty(server.clip, draft());
  const keeper = createKeeper({ server, session },
    (err) => toast(err instanceof TypeError ? tx("editor.framxStoppedYourLatestChange") : err.message, true),
    (time) => toast(tx("editor.unsavedChangesCouldNotBeRestored", when(time)), true));

  const el = {
    script: h("section", { class: "script", "aria-label": tx("ui.clips") }),
    stage: h("section", { class: "stage", "aria-label": tx("ui.preview") }),
    side: h("section", { class: "side", "aria-label": tx("editor.assistantAndInspector") }),
    timeline: h("section", { class: "timeline", "aria-label": tx("ui.timeline") }),
  };
  const mtabs = h("div", { class: "mtabs" });
  const sourceTime = h("span", { class: "muted small" });
  const sourceLine = h("p", { class: "listen-line" });
  const sourceMonitor = h("section", { class: "stage source-monitor", hidden: true, "aria-label": tx("editor.sourceAudio") },
    h("div", {}, sourceTime, sourceLine, h("button", { class: "small", onclick: () => studio.script.stopListening() }, icon("stop"), tx("editor.stopListening"))));
  const shell = h("div", { class: "editor" }, el.script, el.stage, sourceMonitor, el.side, el.timeline, mtabs);
  $("view").replaceChildren(shell);
  const draftPreview = createDraftPreview(shell, (...args) => studio.viewer.editAtPlayhead(...args));
  const versionExport = createVersionExport(() => {
    studio.stage.pause();
    studio.script.stopListening();
  });
  const proposal = createProposal(shell, (result, firstCut) => {
    const st = result.state;
    server.clip = st;
    tellTabs({ saved: true });
    studio.project.openDraft();
    if (!firstCut) { ui.request = ""; ui.askShot = null; ui.notes = []; }
    server.changes = result.cost ? result : null;
    ui.sideTab = "clip";
    ui.prevSideTab = "clip";
    ui.changesFirst = true;
    const offer = !!server.changes?.proposals?.length;
    if (offer) ui.pane = "side";
    studio.checks.loadPreview(st);
    studio.shell.drawAll();
    if (offer) studio.project.showChanges();
    toast(result.warning || tx("editor.savedTheProposedCut"), !!result.warning);
  }, (ask) => {
    server.clip.asks.push(ask);
    const convo = ui.sideTab === "assistant" && el.side.querySelector(".convo");
    if (convo) {
      convo.append(studio.assistant.askLine(ask));
      convo.parentElement.scrollTop = convo.parentElement.scrollHeight;
    }
  });
  // Says what Send will do; drawTop keeps it in step with the draft.
  const askNote = h("p", { class: "hint", id: "ask-mode" });
  const firstReview = firstCutReview(
    job => server.clipId === job.clip && server.clip?.version === job.version && !dirty() && !ui.busy
      && !server.clip.changed && !server.clip.replaced && !proposal.dialog.open,
    id => { video.pause(); studio.script.stopListening(); proposal.compare(id); },
  );
  proposal.dialog.addEventListener("close", firstReview.refresh);
  // The bar above the tracks: what the edit holds, the transport, and what to do at the playhead.
  const editSaved = h("button", { class: "small", hidden: true, title: tx("editor.openTheWordOrClipAt"), onclick: () => {
    video.pause();
    if (shell.classList.contains("focus-view")) toggleViewer();
    const clips = server.clip.clips;
    studio.viewer.editAtPlayhead(video.currentTime, clips.map((c) => [c.t, c.end]), clips.map((c) => c.mute || c.reverse ? null : c.in));
  } }, tx("ui.editHere"));
  const previewDraft = h("button", { class: "small", hidden: true, onclick: () => studio.viewer.openDraftPreview() }, icon("play"), tx("ui.previewChanges"));
  const unsaved = h("span", { class: "tl-unsaved num", hidden: true });
  const playBtn = h("button", { class: "play", "aria-label": tx("ui.play"), onclick: togglePlay }, icon("play"));
  const nowTime = h("span", { class: "num", id: "now" }, "0:00.0");
  const totalTime = h("span", { class: "num", id: "total" });
  const cutButton = (forward) => {
    const label = forward ? tx("editor.nextCut") : tx("editor.previousCut");
    const key = forward ? "]" : "[";
    return h("button", { class: "quiet icon jump", "aria-label": label, "aria-keyshortcuts": key,
      title: `${label} (${key})`, onclick: () => jumpCut(forward) }, icon(forward ? "next" : "previous"));
  };
  const addNote = h("button", { class: "quiet small add-note", "aria-label": tx("editor.addFrameNote"), hidden: true,
    "aria-keyshortcuts": "m", title: tx("editor.addFrameNoteM"), onclick: () => studio.assistant.markFrame() },
    icon("comment"), h("span", {}, tx("ui.note")));
  const focusBtn = h("button", { class: "quiet icon focus-toggle", "aria-label": tx("editor.focusViewer"),
    "aria-pressed": "false", "aria-keyshortcuts": "f", title: tx("editor.focusViewerF"), onclick: toggleViewer }, icon("expand"));
  const transport = h("div", { class: "transport", hidden: true }, nowTime, cutButton(false), playBtn, cutButton(true), totalTime);
  const tlInfo = h("div", { class: "tl-info" });
  const tlBody = h("div", { class: "tl-body" });
  const views = h("div", { class: "seg tl-modes", role: "group", "aria-label": tx("editor.editView"), hidden: true },
    [tx("ui.timeline"), tx("editor.shots")].map((name, i) => h("button", { class: "small", onclick: () => {
      ui.shots = !!i;
      studio.viewer.drawTimeline();
      studio.viewer.drawTime();
    } }, name)));
  const board = createStoryboard({
    onSelect: (i, segment) => {
      if (i === -1) { studio.viewer.selectPassage(segment); return; }
      studio.stage.pause();
      if (segment) studio.viewer.seekPassage(segment);
      if (!studio.shell.hasScriptPane()) { ui.sideTab = ui.prevSideTab = "clip"; ui.pane = "side"; }
      studio.clips.selectRow(i);
      if (!studio.shell.hasScriptPane() && !el.side.querySelector(".clip-item")) studio.assistant.drawSide();
      studio.shell.drawTabs();
    },
    onPlay: (i) => { studio.clips.selectRow(i); studio.script.playFromClip(i); },
    onMove: (from, to) => {
      if (ui.busy) return;
      ui.selected = from;
      ui.selectedAudio = ui.selectedOverlay = null;
      mutate(n => {
        const [moved] = n.clips.splice(from, 1);
        n.clips.splice(to, 0, moved);
      }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: ui.sideTab !== "assistant" });
    },
    onToggle: (...args) => studio.script.toggleRemoveClip(...args),
    onAsk: (...args) => studio.assistant.askAboutShot(...args),
  });
  el.timeline.append(h("div", { class: "tl-bar" }, h("div", { class: "tl-views" }, views, addNote, tlInfo),
    transport, h("div", { class: "tl-actions" }, unsaved, editSaved, previewDraft, focusBtn)), tlBody, board.root);
  // Stage labels distinguish source playback from rendered proof.
  const savedChip = h("span", { class: "saved-chip", hidden: true, title: tx("ui.thePlayerShowsTheLastRender") }, tx("ui.savedVideo"));
  const stageNote = h("p", { class: "stage-note", role: "note", "aria-live": "polite", hidden: true });

  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const video = h("video", { preload: "metadata", playsinline: true });
  const source = h("video", { preload: "metadata", playsinline: true, muted: true, class: "source" });
  const sentenceAudio = h("audio", { preload: "none", hidden: true });
  shell.append(sentenceAudio);

  let raf = 0;

  function clearPreview() {
    const previous = session.preview;
    session.preview = null;
    previous?.updateControls();
  }
  function seek(t) {
    studio.script.stopListening();
    clearPreview();
    if (studio.stage.seek(t)) return;
    video.currentTime = Math.max(0, Math.min(inFrame(t, server.clip.fps), video.duration || server.clip.duration));
  }
  // For keys and Checks: the timeline comes along.
  function goTo(t) {
    seek(t);
    studio.viewer.drawPlayhead();
    studio.viewer.showPlayhead();
  }
  function jumpCut(forward) {
    if (!server.clip) return;
    studio.stage.pause();
    const t = studio.stage.time();
    const rows = studio.stage.live ? ui.timeline.segs : server.clip.clips;
    const cuts = rows.map(c => c.t).filter(Number.isFinite);
    const end = studio.stage.live ? ui.timeline.total : server.clip.duration;
    goTo(forward ? cuts.find(c => c > t + .01) ?? end : cuts.reverse().find(c => c < t - .01) ?? 0);
  }
  function toggleViewer() {
    const focus = shell.classList.toggle("focus-view");
    focusBtn.setAttribute("aria-pressed", String(focus));
    focusBtn.title = focus ? tx("editor.showEditingPanelsEsc") : tx("editor.focusViewerF");
    focusBtn.replaceChildren(icon(focus ? "collapse" : "expand"));
    closePop();
    studio.viewer.drawTimeline();
  }
  function togglePlay() {
    if (studio.stage.toggle()) return;
    if (video.paused) video.play().catch(() => {});
    else video.pause();
  }
  function tick() {
    if (!shell.isConnected) return;
    if (session.preview && !video.seeking && video.currentTime >= session.preview.end) {
      const end = session.preview.end;
      video.pause();
      seek(end);
    }
    studio.viewer.drawPlayhead(); studio.viewer.drawTime(); studio.viewer.follow();
  }
  function animate() {
    tick();
    raf = video.paused || !shell.isConnected ? 0 : requestAnimationFrame(animate);
  }
  video.addEventListener("play", () => {
    if (!video.paused) { studio.script.stopListening(); studio.assets.stop(); }
    session.preview?.updateControls();
    if (!raf) raf = requestAnimationFrame(animate);
    studio.viewer.drawTime();
  });
  video.addEventListener("pause", () => { session.preview?.updateControls(); tick(); });
  video.addEventListener("ended", () => { if (video.ended) clearPreview(); });
  video.addEventListener("timeupdate", tick);
  video.addEventListener("seeked", tick);
  video.addEventListener("loadedmetadata", () => {
    tick();
    // Swap the 480px poster for the first frame, which Safari decodes only when asked to. A time selected in the review card or in
    // Checks takes precedence.
    if (video.paused && !video.seeking && video.currentTime === 0) video.currentTime = 0;
  });

  // Mutate draft through one funnel so Undo/Redo, topbar buttons, and the live timeline stay in sync. The items on other
  // tracks follow their shots in the same step.
  function mutate(fn, redraw) {
    if (!session.hist || ui.busy) return;
    const next = cloneDraft(session.hist.present);
    const selected = next.clips[ui.selected];
    const selectedAudio = ui.selectedAudio != null ? next.audio[ui.selectedAudio] : null;
    const selectedOverlay = ui.selectedOverlay != null ? next.overlays[ui.selectedOverlay] : null;
    fn(next);
    followShots(server.clip, next);
    if (selected) {
      const idx = next.clips.indexOf(selected);
      ui.selected = idx >= 0 ? idx : null;
    }
    if (selectedAudio) {
      const idx = next.audio.indexOf(selectedAudio);
      ui.selectedAudio = idx >= 0 ? idx : null;
    }
    if (selectedOverlay) {
      const idx = next.overlays.indexOf(selectedOverlay);
      ui.selectedOverlay = idx >= 0 ? idx : null;
    }
    session.hist = pushHistory(session.hist, next);
    drawDraft(redraw);
  }

  // An item that was removed, or left with its shot, is no longer selected.
  function deselectGone({ audio, overlays, subtitles }) {
    for (const [key, rows] of [["selectedAudio", audio], ["selectedOverlay", overlays], ["selectedSubtitle", subtitles]]) {
      if (!rows[ui[key]] || rows[ui[key]].removed) ui[key] = null;
    }
  }

  function drawDraft({ redrawScript = false, redrawSide = false, keepSide = false } = {}) {
    deselectGone(session.hist.present);
    studio.shell.drawTop();
    studio.viewer.drawTimeline();
    if (redrawScript) studio.script.drawScript();
    else studio.clips.syncPassageRows();
    if (redrawSide || ui.sideTab === "checks" || (!keepSide && ui.sideTab === "clip" && server.clip && !el.side.contains(document.activeElement))) studio.assistant.drawSide();
    else studio.inspector.drawSectionValues();
    studio.viewer.follow();
  }

  function draftField(value, apply, parse = String, onUpdate = null) {
    const edit = fieldHistory(value, (n, v) => { apply(n, v); followShots(server.clip, n); });
    let lastValid = value ?? "";
    function update(e) {
      const input = e.currentTarget;
      if (!session.hist || ui.busy || input.validity.badInput) return;
      const nextValue = parse(input.value);
      if (nextValue === undefined) return;
      lastValid = nextValue;
      const next = edit.update(session.hist, nextValue);
      if (next === session.hist) return;
      session.hist = next;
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
    if (!session.hist || ui.busy) return;
    const next = redo ? redoHistory(session.hist) : undoHistory(session.hist);
    if (next === session.hist) return;
    const prevSel = ui.selected;
    closePop();
    session.hist = next;
    ui.selected = !studio.shell.hasScriptPane() && next.present.clips.length
      ? Math.min(prevSel ?? 0, next.present.clips.length - 1)
      : null;
    deselectGone(next.present);
    studio.shell.drawAll();
    if (fromButton) {
      const live = (name) => $("top").querySelector(`[data-history="${name}"]:not(:disabled)`);
      (live(redo ? "redo" : "undo") || live(redo ? "undo" : "redo"))?.focus();
    }
    toast(redo ? tx("editor.redidChange") : tx("editor.undidLastChange"));
  }

  function discardDraft() {
    if (!server.clip || !dirty() || ui.busy) return;
    const prevSel = ui.selected;
    closePop();
    session.hist = createHistory(createDraft(server.clip));
    ui.selected = !studio.shell.hasScriptPane() && session.hist.present.clips.length
      ? Math.min(prevSel ?? 0, session.hist.present.clips.length - 1)
      : null;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    studio.shell.drawAll();
    if (ui.newer) studio.project.openNewest(false);
    toast(tx("editor.discardedUnsavedChanges"));
  }

  const onKey = (e) => {
    if (!shell.isConnected || !isCurrent()) return;
    const taken = e.defaultPrevented, saves = (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s" && !e.shiftKey && !e.altKey && server.clip;
    if (saves) e.preventDefault(); // the browser would save the page
    if (taken || document.querySelector("dialog[open]")) return;
    const activeEl = document.activeElement;
    const tag = activeEl?.tagName;
    const inTextField = tag === "TEXTAREA" || (tag === "INPUT" && !["checkbox", "radio", "range", "button", "submit"].includes(activeEl.type));
    const inField = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
    const presses = ["BUTTON", "SUMMARY"].includes(tag); // Space presses a button and opens a section
    if (session.listening && (e.key === "Escape" || (e.key === " " && !inField && !presses))) {
      e.preventDefault();
      studio.script.stopListening();
      return;
    }
    if (saves) {
      if (!e.repeat) studio.project.saveEdit();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && !inTextField && server.clip) {
      e.preventDefault();
      stepHistory(e.shiftKey);
      return;
    }
    if (e.ctrlKey && !e.metaKey && !e.altKey && !inField && !session.listening && server.clip
      && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      const selRow = activeEl?.closest?.(".passage.selected");
      const selIdx = selRow ? Number(selRow.dataset.k) : ui.selected;
      const c = selIdx != null ? draft()?.clips[selIdx] : null;
      if ((selRow || !studio.shell.hasScriptPane()) && c && !c.removed && c.alternative?.fits && !ui.busy) {
        e.preventDefault();
        studio.clips.toggleAlternative(selIdx, true);
        if (selRow) el.script.querySelector(`.passage[data-k="${selIdx}"]`)?.focus({ preventScroll: true });
        else if (activeEl?.closest?.(".clip-alt-toggle")) el.side.querySelector('.clip-item .clip-alt-toggle')?.focus({ preventScroll: true });
        return;
      }
    }
    if (e.key === "Escape" && studio.stage.cancel()) { e.preventDefault(); return; }
    if (inField || session.listening || !server.clip) return;
    studio.tracks.keydown(e);
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key.toLowerCase() === "m" && !e.repeat && !addNote.hidden && !addNote.disabled) {
      e.preventDefault();
      studio.assistant.markFrame();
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
    if (e.key === " " && !presses) {
      e.preventDefault();
      togglePlay();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (tag === "BUTTON" && !e.target.closest(".transport, .tracks")) return;
      e.preventDefault();
      goTo(studio.stage.time() + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 / (server.clip.fps || 30) : 1));
    }
  };
  let lastWidth = 0;
  const timelineSize = new ResizeObserver(() => {
    if (!shell.isConnected || tlBody.clientWidth === lastWidth) return;
    lastWidth = tlBody.clientWidth;
    studio.viewer.drawTimeline();
    studio.viewer.drawTime();
  });
  timelineSize.observe(tlBody);
  const onLeave = (e) => { if (!keeper.safe(true)) e.preventDefault(); };
  const onHide = () => { if (document.hidden) keeper.flush(true); };
  const findNewest = () => { if (server.clip && !ui.busy) studio.project.findNewest().catch(() => {}); };
  video.addEventListener("error", findNewest); // the player cannot read on in a movie that was replaced

  function teardown() {
    studio.assets.dispose();
    studio.stage.dispose();
    studio.tracks.cancel();
    studio.reviewPin.dispose();
    versionExport.dispose();
    ui.noteDialog?.close();
    timelineSize.disconnect();
    peers?.close();
    studio.script.stopListening();
    draftPreview.reset();
    firstReview.close();
    proposal.cleanup();
    clearTimeout(ui.revealTimer);
    if (ui.es) { ui.es.close(); ui.es = null; }
    removeEventListener("keydown", onKey);
    removeEventListener("focus", findNewest);
    removeEventListener("beforeunload", onLeave);
    document.removeEventListener("visibilitychange", onHide);
    cancelAnimationFrame(raf);
    raf = 0;
    for (const v of [video, source, sentenceAudio]) { v.pause(); v.removeAttribute("src"); v.load(); }
  }

  // One instance per open project. Only event handlers cross between controllers.
  const context = {
    addNote, askNote, board, calm, clearPreview, dirty, discardDraft, draft, draftField, draftPreview,
    drawDraft, editSaved, el, firstReview, focusBtn, goTo, isCurrent, keeper, kind, mtabs, mutate, nowTime, numberValue,
    playBtn, previewDraft, proposal, savedChip, seek, sentenceAudio, server, session, shell, source,
    sourceLine, sourceMonitor, sourceTime, stageNote, stepHistory, tlBody, tlInfo, togglePlay, toggleViewer,
    tellTabs, totalTime, transport, ui, unsaved, versionExport, video, views,
  };
  studio.project = createProject(context, studio);
  studio.shell = createShell(context, studio);
  studio.script = createScript(context, studio);
  studio.clips = createClips(context, studio);
  studio.viewer = createViewer(context, studio);
  studio.tracks = createTimelineTools(context, studio);
  studio.stage = createStage(context, studio);
  studio.assets = createAssets(context, studio);
  studio.assistant = createAssistant(context, studio);
  studio.inspector = createInspector(context, studio);
  studio.framing = createFraming(context, studio);
  studio.blur = createBlur(context, studio);
  studio.layers = createLayers(context, studio);
  studio.layout = createLayout(context, studio);
  studio.checks = createChecks(context, studio);
  studio.reviewPin = createReviewPin(context, studio);

  // Initial load
  try {
    if (kind === "run") {
      const run = await api(`runs/${id}`);
      if (!isCurrent()) { teardown(); return; }
      server.run = run;
      server.agent = run.agent;
      server.videoId = run.video_id;
      for (const ev of run.events) studio.project.apply(ev, false);
      if (server.clipId) await studio.project.loadClip(server.clipId, false, true);
      if (!isCurrent()) { teardown(); return; }
      if (ACTIVE.includes(run.status)) studio.project.listen(run.events.length);
    } else {
      await studio.project.loadClip(id, false, true);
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
      if (!panel && !last && !server.clip.asks?.length && !studio.shell.hasScriptPane()) {
        ui.sideTab = ui.prevSideTab = "clip";
      }
      if (last) {
        const run = await api(`runs/${last.id}`);
        if (!isCurrent()) { teardown(); return; }
        server.run = run;
        server.agent = run.agent;
        for (const ev of run.events) if (ev.kind !== "clip") studio.project.apply(ev, false); else studio.project.noteCandidate(ev);
        if (ACTIVE.includes(run.status)) studio.project.listen(run.events.length);
      }
    }
  } catch (err) {
    teardown();
    throw err;
  }
  addEventListener("keydown", onKey);
  addEventListener("focus", findNewest);
  addEventListener("beforeunload", onLeave);
  document.addEventListener("visibilitychange", onHide);
  if (!server.clip && server.videoId) studio.project.loadTranscript();
  studio.shell.drawAll();
  if (panel === "export" && server.clip) studio.viewer.showSetting('[data-sec="export"] > summary');

  // A launch acknowledgement belongs to this click, not to an earlier tab that may have closed.
  if (kind === "clip" && server.clipId === id) {
    const ticket = window.__framxLaunch;
    const start = window.__framxStart === null ? null : Number(window.__framxStart);
    window.__framxLaunch = window.__framxStart = null;
    const matched = /^(at|frame)-(\d+)-(\d+)$/.exec(panel);
    if (panel?.startsWith("review-")) studio.reviewPin.open(panel);
    else if (matched) {
      const [, unit, value, version] = matched;
      const valid = unit === "at" || (server.clip.fps && +value < server.clip.frames);
      if (valid && version === server.clip.version && !server.clip.changed && !server.clip.replaced && !server.clip.outside?.length) {
        seek(unit === "frame" ? (+value + .5) / server.clip.fps : +value / 1000);
      } else toast(tx("editor.thisClipChangedSearchTheLibrary"), true);
    } else if (Number.isFinite(start)) seek(start);
    if (ticket) api(`clips/${id}/opened`, { ticket }).catch(() => {});
    if (typeof BroadcastChannel !== "undefined") {
      peers = new BroadcastChannel(`framx-clip-${id}`);
      const started = performance.now();
      peers.onmessage = ({ data }) => {
        if (!isCurrent() || !shell.isConnected || server.clipId !== id) return;
        if (data.saved) findNewest();
        else if (data.request) {
          // A different review can have its own waiting agent. Never redirect its Done action.
          const matches = data.eid === window.__framxEid && data.version === server.clip.version;
          if (matches) window.focus();
          if (matches && document.hasFocus() && Number.isFinite(data.start) && !dirty() && !proposal.dialog.open) seek(data.start);
          peers.postMessage({ reply: data.request, unsaved: dirty() || proposal.dialog.open,
            focused: document.hasFocus() && matches });
        } else if (ticket && data.reply === ticket && performance.now() - started < 1500) {
          // Browsers may decline focus. Leave the fresh editor usable in that case.
          if (data.focused && document.hidden && keeper.safe(true) && !proposal.dialog.open && history.length === 1) window.close();
          else if (data.unsaved) toast(tx("editor.anotherTabHasThisClipOpen"), true);
        }
      };
      if (ticket) peers.postMessage({ request: ticket, eid: window.__framxEid, version: server.clip.version, start });
    }
  }

  // The app asks this before an in-app link or Back leaves the editor.
  teardown.canLeave = () => ui.busy || proposal.accepting()
    ? confirm(tx("editor.framxIsStillWorkingOnThis"))
    : keeper.safe() || confirm(tx("editor.framxCouldNotStoreYourLatest"));
  return teardown;
}
