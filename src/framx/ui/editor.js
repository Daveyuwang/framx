// Editor screen: separates immutable server state (`server`) from editable draft history (`hist`),
// derives dirty & timeline blocks live, and supports Undo/Redo, Discard, and Revert.
import {
  $, ACTIVE, AGENTS, KIND, RATIO, SHAPES, SPEEDS, TRANSITIONS,
  api, clock, closePop, go, h, icon, md, mins, plural, secs, setPopClose, shape, toast, topbar, when,
} from "./api.js";
import {
  buildSaveBody, clipChanged, cloneDraft, createDraft, createHistory, fieldHistory,
  findingTargets, hasSourceRange, highlighted, isDirty, joinWords, playbackTarget, pushHistory, redoHistory, restyle, said,
  setHighlight, spaced, undoHistory,
} from "./draft.js";
import { renderTimeline, renderTimelineHead } from "./timeline.js";
import { createDraftPreview } from "./draft-preview.js";
import { createProposal, firstCutReview } from "./proposal.js";

const REV_BY = { agent: "Agent", user: "Your save", revert: "Revert" };
// Where a picture goes over the video: [x, y, width, height] as shares of the frame; it fits inside, centred.
const OPEN_KEY = "framx.inspector";
const OPEN_FIRST = ["format", "captions"];
const PLACES = [
  ["top-right", "Top right", [0.64, 0.04, 0.32, 0.16]],
  ["top-left", "Top left", [0.04, 0.04, 0.32, 0.16]],
  ["middle", "Middle", [0.1, 0.25, 0.8, 0.5]],
  ["full", "Whole frame", [0, 0, 1, 1]],
];
const HOLD = 2; // seconds a held frame lasts unless the user changes it
const round2 = (v) => Math.round(v * 100) / 100;

export async function editor(kind, id, panel, isCurrent = () => true) {
  // Immutable/server-owned state vs user-editable draft history vs lightweight view state.
  const server = {
    run: null, agent: null, model: null, convo: [], steps: {}, progress: null,
    picks: null, stage: null, target: null, plan: null, live: null,
    clip: null, clipId: kind === "clip" ? id : null, sentences: null, source: null, videoId: null,
    changes: null, candidates: [],
    reviewing: false, // an agent waits for this review to end
  };
  let hist = null; // { past, present, future } when a clip is loaded
  const ui = {
    scriptTab: null, sideTab: "assistant", pane: null, selected: null,
    query: "", busy: null, checking: null, checkError: null, shown: null, revealTimer: null, flash: null,
    es: null, span: 10, tlDrawn: 0, nowWord: null, nowRow: null,
    frameImg: null, frameKey: null, openFindings: new Set(), changesFirst: false,
  };

  const draft = () => hist?.present ?? null;
  const dirty = () => isDirty(server.clip, draft());

  const el = {
    script: h("section", { class: "script", "aria-label": "Clips" }),
    stage: h("section", { class: "stage", "aria-label": "Preview" }),
    side: h("section", { class: "side", "aria-label": "Assistant and settings" }),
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
  const proposal = createProposal(shell, (result) => {
    const st = result.state;
    server.clip = st;
    hist = createHistory(createDraft(st));
    visual.edit = "";
    server.changes = result.cost ? result : null;
    ui.sideTab = "clip";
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
  const visual = { active: false, goal: null, edit: "", agent: null };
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
  const focusBtn = h("button", { class: "quiet icon focus-toggle", "aria-label": "Focus viewer",
    "aria-pressed": "false", "aria-keyshortcuts": "f", title: "Focus viewer (F)", onclick: toggleViewer }, icon("expand"));
  const transport = h("div", { class: "transport", hidden: true }, nowTime, cutButton(false), playBtn, cutButton(true), totalTime);
  const tlInfo = h("div", { class: "tl-info" });
  const tlBody = h("div", { class: "tl-body" });
  el.timeline.append(h("div", { class: "tl-bar" }, tlInfo, transport, h("div", { class: "tl-actions" }, unsaved, editSaved, previewDraft, focusBtn)), tlBody);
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
    fn(next);
    if (selected) ui.selected = next.clips.indexOf(selected);
    hist = pushHistory(hist, next);
    drawDraft(redraw);
  }

  function drawDraft({ redrawScript = false, redrawSide = false } = {}) {
    drawTop();
    drawTimeline();
    if (redrawScript) drawScript();
    if (redrawSide || ui.sideTab === "checks") drawSide();
    else drawSectionValues();
    follow();
  }

  function draftField(value, apply, parse = String) {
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
      drawDraft();
    }
    return {
      value: value ?? "",
      oninput: update,
      onchange: (e) => { update(e); edit.finish(); },
      onblur: (e) => {
        const input = e.currentTarget;
        if (input.validity.badInput || parse(input.value) === undefined) input.value = String(lastValid ?? "");
        edit.finish();
      },
    };
  }

  function numberValue(text) {
    return text === "" ? undefined : Number(text);
  }

  function stepHistory(redo, fromButton = false) {
    if (!hist || ui.busy) return;
    const next = redo ? redoHistory(hist) : undoHistory(hist);
    if (next === hist) return;
    closePop();
    hist = next;
    ui.selected = null;
    drawAll();
    if (fromButton) {
      const live = (name) => $("top").querySelector(`[aria-label="${name}"]:not(:disabled)`);
      (live(redo ? "Redo" : "Undo") || live(redo ? "Undo" : "Redo"))?.focus();
    }
    toast(redo ? "Redid change." : "Undid last change.");
  }

  function discardDraft() {
    if (!server.clip || !dirty() || ui.busy) return;
    closePop();
    hist = createHistory(createDraft(server.clip));
    ui.selected = null;
    drawAll();
    toast("Discarded unsaved changes.");
  }

  const onKey = (e) => {
    if (!shell.isConnected || !isCurrent()) return;
    if (draftPreview.dialog.open || proposal.dialog.open) return;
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
    if (inField || listening || !server.clip || e.metaKey || e.ctrlKey || e.altKey) return;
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
      seek(video.currentTime + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 / 30 : 1));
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
      if (panel === "settings" || panel === "assistant") {
        ui.sideTab = panel === "settings" ? "clip" : panel;
        ui.pane = "side";
      } else if (panel === "checks" || server.clip.check?.findings.length) { ui.sideTab = "checks"; ui.pane = "side"; }
      const last = server.clip.runs[0];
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

  // A launch acknowledgement belongs to this click, not to an earlier tab that may have closed.
  if (kind === "clip" && server.clipId === id) {
    const ticket = window.__framxLaunch;
    const start = window.__framxStart === null ? null : Number(window.__framxStart);
    window.__framxLaunch = window.__framxStart = null;
    if (Number.isFinite(start)) seek(start);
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
        if (live && server.run?.status === "waiting") { ui.sideTab = "assistant"; ui.pane = "side"; }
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
    try {
      const v = await api(`videos/${id}${clip ? "?words=1" : ""}`);
      if (!shell.isConnected || server.videoId !== id || server.clip !== clip) return;
      if (v.sentences || v.indexed) {
        server.sentences = v.sentences || [];
        server.source = v;
        const hasSourceTab = !!el.script.querySelector('[data-tab="source"]');
        if (!clip || ui.scriptTab === "source" || hasSourceTab !== !!server.sentences.length) drawScript();
        drawTimeline();
      } else if (clip) {
        server.sentences = [];
        server.source = v;
        drawScript();
      }
    } catch {
      if (clip && shell.isConnected && server.videoId === id && server.clip === clip) {
        server.sentences = [];
        drawScript();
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
  function drawAll() { drawTop(); drawStage(); drawSide(); drawTimeline(); drawScript(); drawTabs(); follow(); }

  function checksLabel() {
    const n = server.clip?.check?.findings.length;
    return n ? `Checks (${n})` : "Checks";
  }

  function tabs(list, current, onPick, label) {
    return h("div", { class: "tabs", role: "tablist", "aria-label": label }, list.map(([v, t]) =>
      h("button", { role: "tab", "data-tab": v, "aria-selected": String(v === current), onclick: () => onPick(v) },
        v === "checks" ? checksLabel() : t)));
  }

  function drawTabs() {
    const pane = ui.pane || (server.clip ? "script" : "side");
    if (listening && pane === "side" && mtabs.offsetWidth) stopListening();
    shell.dataset.pane = pane;
    shell.classList.toggle("awaiting-reply", !server.clip && server.run?.status === "waiting");
    const current = pane === "script" ? "script" : ui.sideTab;
    mtabs.replaceChildren(tabs([["script", "Clips"], ["assistant", "Assistant"], ["clip", "Settings"], ["checks", "Checks"]], current, (v) => {
      if (v === "script") ui.pane = "script";
      else { ui.pane = "side"; ui.sideTab = v; drawSide(); }
      drawTabs();
    }, "Panels"));
  }

  function title() {
    return server.clip?.name || server.clip?.output?.split("/").pop() || server.run?.purpose
      || server.run?.video?.split("/").pop() || (server.run ? "New scene" : "Clip");
  }

  function drawTop() {
    const loaded = !!server.clip;
    firstReview.refresh();
    const isDirtyNow = dirty();
    askNote.textContent = !server.clip ? "Your reply continues this conversation." : isDirtyNow
      ? "Review changes against your unsaved draft."
      : "You’ll review the cut before saving.";
    previewDraft.hidden = savedChip.hidden = !loaded || !isDirtyNow;
    editSaved.hidden = !loaded || isDirtyNow;
    previewDraft.disabled = editSaved.disabled = !!ui.busy;
    // the file changed outside framx after it was rendered: Save renders the edit again without that change
    const outside = server.clip?.outside?.length ? server.clip.outside.join("; ") : "";
    const changedNote = server.clip?.changed
      ? "Changed outside framx after rendering. Ask the agent to adopt that change before you save here."
      : server.clip?.replaced ? "Changed outside framx to another length or size. Ask the agent to render it again."
      : outside ? `Changed outside framx after rendering (${outside}). Save and Revert render it without that change.` : "";
    stageNote.textContent = changedNote;
    stageNote.hidden = !changedNote;
    const crumb = [h("a", { href: "#/" }, "Library"), " / ", h("b", {}, title()),
      server.clip?.settings.purpose ? h("span", { class: "context" }, server.clip.settings.purpose) : null];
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
    const tab = ui.scriptTab || (server.clip ? "clip" : "source");
    ui.nowWord = ui.nowRow = null;
    keepScroll("script", () => {
      const pane = h("div", { class: "pane" });
      const spoken = server.sentences ? server.sentences.length > 0 : server.run ? server.run.talk !== false : !!server.videoId;
      const list = [["clip", !server.clip || server.clip.clips.some((c) => c.words.length) ? "Clip script" : "Clips"],
        ...(spoken ? [["source", "Source transcript"]] : [])];
      el.script.replaceChildren(tabs(list, spoken ? tab : "clip", (v) => { ui.scriptTab = v; drawScript(); }, "Clips view"), pane);
      if (tab === "source" && spoken) drawSource(pane);
      else { stopListening(); drawClipScript(pane); }
    });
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
    list.forEach((c, i) => {
      const tools = h("span", { class: "tools" },
        h("button", { class: "quiet icon", disabled: c.removed && c.t === undefined && server.clip.clips[c.i]?.t === undefined,
          title: "Play from here", "aria-label": "Play from here", onclick: () => {
            const clips = draft().clips;
            if (dirty() && !clips[i].removed) openDraftPreview(clips.slice(0, i).filter((row) => !row.removed).length);
            else { seek(c.t ?? server.clip.clips[c.i]?.t ?? 0); video.play().catch(() => {}); }
          } }, icon("play")),
        h("button", { class: "quiet icon", disabled: i === 0, title: "Move up", "aria-label": "Move up", onclick: () => swap(i, i - 1, "Move up") }, icon("up")),
        h("button", { class: "quiet icon", disabled: i === list.length - 1, title: "Move down", "aria-label": "Move down", onclick: () => swap(i, i + 1, "Move down") }, icon("down")),
        h("button", { class: "quiet", onclick: () => {
          mutate((n) => { n.clips[i].removed = !n.clips[i].removed; }, { redrawScript: true });
          el.script.querySelector(`.passage[data-k="${i}"] .tools button:last-child`)?.focus({ preventScroll: true });
        } }, c.removed ? "Restore" : "Remove"));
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
      const time = h("span", { class: "passage-time" }, c.removed ? "Removed" : "");
      const rough = !c.removed && clipChanged(server.clip, c);
      const row = h("div", {
        class: `passage${c.removed ? " removed" : ""}${rough ? " rough" : ""}${ui.selected === i ? " selected" : ""}`,
        "data-k": i, "data-i": c.i ?? "", role: "group", tabindex: -1, "aria-label": `Clip ${i + 1}`,
        // Keyboard focus selects the row. A pointer selects on click, so nothing moves under a press.
        onfocusin: (e) => { if (e.target.matches(":focus-visible") && !e.target.matches("input, select, textarea")) selectRow(i); },
      },
      h("span", { class: "k" }, String(i + 1)),
      h("div", {}, h("div", { class: "passage-head num" }, time, optionNote(c, i), tools), body, clipOptions(c, i)));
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
      : "Change a clip's times or order, or take it out. For anything bigger, ask the agent."));
  }

  function mediaBody(c, idx) {
    const num = (value, label, applyVal) => h("input", {
      type: "number", step: 0.1, min: 0, "aria-label": label, disabled: c.removed,
      ...draftField(+(+value).toFixed(2), (n, v) => applyVal(n.clips[idx], v), numberValue),
    });
    const name = c.kind === "title" ? c.title.join(" / ") : c.label.split(" [")[0];
    const times = hasSourceRange(c)
      ? h("div", { class: "times" }, "From", num(c.in, `Start of ${name} in its file, seconds`, (x, v) => { x.in = v; }),
        "to", num(c.out, `End of ${name} in its file, seconds`, (x, v) => { x.out = v; }), "s", c.speed !== 1 ? `at ${c.speed}x` : "")
      : h("div", { class: "times" }, "Lasts", num(c.newD ?? c.d, `Length of ${name}, seconds`, (x, v) => { x.d = x.newD = v; }), "s");
    return h("div", { class: "media-row" },
      c.t !== undefined ? h("img", { class: "shot", alt: "", loading: "lazy", src: `/api/clips/${server.clipId}/thumb?t=${(c.t + c.d / 2).toFixed(2)}&v=${server.clip.version}` }) : null,
      h("div", {}, h("b", {}, name), h("span", { class: "kind" }, `${KIND[c.kind]}${c.mute === false ? ", with its sound" : ""}`),
        c.made ? h("span", { class: "kind made", title: "From the record of how this file was made, beside it" }, sourceNote(c.made)) : null), times);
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
    if (ui.selected === i) return;
    ui.selected = i;
    for (const row of el.script.querySelectorAll(".passage[data-k]")) row.classList.toggle("selected", +row.dataset.k === i);
  }

  // What a clip's options are set to, shown while its row is not selected.
  function optionNote(c, i) {
    if (c.removed || c.kind === "title") return null;
    const tr = i > 0 && c.transition?.type
      ? `${TRANSITIONS.find(([v]) => v === c.transition.type)?.[1] || c.transition.type} ${secs(c.transition.d)}` : "";
    const speed = (c.speed || 1) !== 1 ? `${c.speed}x` : "";
    return tr || speed ? h("span", { class: "passage-opts" }, [tr, speed].filter(Boolean).join(", ")) : null;
  }

  function clipOptions(c, i) {
    if (c.removed || c.kind === "title") return null;
    const tr = c.transition || null;
    const trOpts = tr?.type && !TRANSITIONS.some(([v]) => v === tr.type) ? [...TRANSITIONS, [tr.type, tr.type]] : TRANSITIONS;
    const type = h("select", {
      "aria-label": `How clip ${i + 1} comes in`,
      onchange: (e) => mutate((n) => {
        n.clips[i].transition = e.target.value ? { type: e.target.value, d: n.clips[i].transition?.d || 0.5 } : null;
      }, { redrawScript: true }),
    }, trOpts.map(([v, label]) => h("option", { value: v, selected: (tr?.type || "") === v }, label)));
    const dur = tr ? h("label", { class: "num" }, h("input", {
      type: "number", min: 0.1, max: 3, step: 0.1,
      "aria-label": `Length of the transition into clip ${i + 1}, seconds`,
      ...draftField(tr.d, (n, v) => { if (n.clips[i]?.transition) n.clips[i].transition = { ...n.clips[i].transition, d: v }; },
        (text) => { const v = numberValue(text); return v >= 0.1 && v <= 3 ? v : undefined; }),
    }), "s") : null;
    const curSpeed = c.speed || 1;
    const speedOpts = SPEEDS.includes(curSpeed) ? SPEEDS : [...SPEEDS, curSpeed].sort((a, b) => a - b);
    const speed = hasSourceRange(c) ? h("label", {}, "Speed", h("select", {
      "aria-label": `Speed of clip ${i + 1}`,
      onchange: (e) => mutate((n) => { n.clips[i].speed = +e.target.value; }, { redrawScript: true }),
    }, speedOpts.map((v) => h("option", { value: v, selected: curSpeed === v }, `${v}x`)))) : null;
    return h("div", { class: "clip-opts" }, i > 0 ? h("label", {}, "In", type, dur) : null, speed,
      said(c) && (c.speed || 1) !== 1 ? h("span", { class: "hint" }, "At another speed, this clip is edited by its times once rendered.") : null);
  }

  function swap(i, j, from) {
    mutate((n) => { [n.clips[i], n.clips[j]] = [n.clips[j], n.clips[i]]; }, { redrawScript: true });
    // Keep the keyboard on the moved row: the same button, or the other one at either end of the list.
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
      onclick: () => { closePop(); mutate((n) => fn(n, n.clips[clipIdx]), { redrawScript: true }); },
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
          n.clips.splice(clipIdx + 1, 0, { ...cloneDraft(x), first: w.k + 1, t: undefined, transition: null });
          x.last = w.k - 1;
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
        }, { redrawScript: true });
      },
    }, input, h("button", { type: "submit" }, "Fix"));
    pop.replaceChildren(...items, form);
    pop.hidden = false;
    const r = anchor.getBoundingClientRect();
    const p = pop.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - p.width - 8))}px`;
    pop.style.top = `${r.bottom + 6 + p.height > innerHeight ? r.top - p.height - 6 : r.bottom + 6}px`;
    pop.querySelector("button:not(:disabled), input")?.focus();
    pop.onkeydown = (e) => { if (e.key === "Escape") { closePop(); anchor.focus(); } };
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
    el.timeline.querySelectorAll(".clip.v").forEach((b) =>
      b.classList.toggle("selected", ui.timeline?.timingIntact && !!playing && +b.dataset.k === playing.i && !video.paused));
  }

  function drawSide() {
    const tab = ui.sideTab;
    const previous = el.side.querySelector('[role="tab"][aria-selected="true"]')?.dataset.tab;
    keepScroll("side", () => {
      const pane = h("div", { class: previous && tab !== previous ? "pane panel-enter" : "pane" });
      el.side.replaceChildren(tabs([["assistant", "Assistant"], ["clip", "Settings"], ["checks", "Checks"]], tab,
        (v) => { ui.sideTab = v; drawSide(); drawTabs(); }, "Panels"), pane);
      if (tab === "assistant") { pane.classList.add("chat"); drawConvo(pane); el.side.append(askBox()); pane.scrollTop = pane.scrollHeight; }
      else if (tab === "clip") drawSettings(pane);
      else drawChecks(pane);
    });
    if (tab === "assistant") { const p = el.side.querySelector(".pane"); p.scrollTop = p.scrollHeight; }
  }

  function suggestions() {
    const suggest = (symbol, label, request) => h("button", {
      class: "suggestion", title: request, onclick: () => {
        const text = el.side.querySelector(".composer textarea");
        if (!text) return;
        const next = text.value + (text.value.trim() ? "\n" : "") + request;
        if (visual.active && next.length > 800) return toast("Keep the review goal under 800 characters.", true);
        text.value = next;
        text.dispatchEvent(new Event("input"));
        text.focus();
        text.setSelectionRange(text.value.length, text.value.length);
      },
    }, icon(symbol), label, icon("plus"));
    return visual.active
      ? h("section", { class: "suggestions panel-enter" },
        h("h2", {}, "What should the viewer notice?"),
        h("p", { class: "muted small" }, "Review one visual choice. Preview a change only if it helps."),
        suggest("expand", "Framing", "Keep the main subject and its entire movement in view."),
        suggest("film", "Pacing", "Give each action room to finish before the next shot begins."),
        suggest("next", "Final reveal", "Let the ending land as a surprise. Avoid giving it away early."))
      : h("section", { class: "suggestions" },
        h("h2", {}, "What would you change?"),
        h("p", { class: "muted small" }, "Choose a starting point or write your own request."),
        suggest("film", "Tighten the opening", "Start closer to the first action. Keep the ending."),
        suggest("music", "Clean up the sound", "Reduce background noise while preserving voices, music and picture."),
        suggest("next", "Refine the ending", "Finish on the strongest shot. Remove any unnecessary closing title."));
  }

  function drawConvo(pane) {
    const name = AGENTS[server.agent] || "Agent";
    const box = h("div", { class: "convo" });
    if (!server.run) box.append(suggestions());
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

  function askBox() {
    const working = server.run && ACTIVE.includes(server.run.status);
    if (working) {
      const what = server.run.status === "indexing" ? "framx is indexing the video" : `${AGENTS[server.agent]} is working`;
      return h("div", { class: "pane-foot" }, h("div", { class: "ask-row" },
        h("span", { class: "status-line" }, h("span", { class: "spin" }), what),
        h("button", { class: "quiet", onclick: cancel }, icon("stop"), "Cancel")));
    }
    if (!server.clip && server.run?.status !== "waiting") return h("div");
    const reviewing = () => !!server.clip && visual.active;
    const text = h("textarea", {
      placeholder: server.clip ? "Ask for changes…" : "Reply to the agent…", "aria-label": server.clip ? "Ask the agent for changes" : "Reply to the agent", "aria-describedby": askNote.id, rows: 2,
      onkeydown: (e) => { if (!e.isComposing && e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); },
      oninput: () => {
        if (server.clip) visual[reviewing() ? "goal" : "edit"] = text.value;
        if (reviewing()) describe();
      },
    });
    // A follow-up goes to the agent that made the clip. A clip from elsewhere picks one.
    const agent = server.run
      ? h("span", { class: "composer-agent" }, AGENTS[server.agent])
      : h("select", { class: "composer-agent", "aria-label": "Agent", onchange: (e) => { server.agent = e.target.value; } },
        Object.entries(AGENTS).map(([k, v]) => h("option", { value: k, selected: (server.agent || "claude") === k }, v)));
    const protect = ["mix", "picture"].map((track) => {
      const input = h("input", { type: "checkbox", checked: ui[track + "Lock"], onchange: () => {
        ui[track + "Lock"] = input.checked;
        update();
      } });
      return h("label", { class: "inline" }, input, track === "mix" ? "Keep the audio mix" : "Keep the picture");
    });
    const retained = h("label", { class: "inline" }, h("input", { type: "checkbox", checked: ui.retained,
      onchange: (e) => { ui.retained = e.target.checked; update(); } }), "Allow trims at either end");
    const rulesLabel = h("summary");
    function update() {
      const names = [ui.mixLock && "audio mix", ui.pictureLock && "picture"].filter(Boolean);
      retained.hidden = !names.length;
      rulesLabel.textContent = names.length ? "Keep " + names.join(" and ") + (ui.retained ? " after trims" : "") : "Protect parts of the edit";
    }
    update();
    const btn = h("button", { class: server.clip ? "small" : "primary small", title: "Send (Cmd+Enter)", onclick: send }, icon("send"), "Send");
    const visionAgent = h("select", { class: "composer-agent", "aria-label": "Review agent", onchange: () => {
      visual.agent = visionAgent.value;
      describe();
    } }, ["claude", "codex"].map(k => h("option", { value: k, selected: (visual.agent || server.agent) === k }, AGENTS[k])));
    const note = h("p", { class: "hint review-disclosure", id: "review-disclosure" });
    const protections = h("details", { class: "protections small" }, rulesLabel, protect, retained);
    const editMode = h("button", { onclick: () => mode(false) }, icon("film"), "Edit");
    const reviewMode = h("button", { onclick: () => mode(true) }, icon("search"), "Self-review");
    const modes = h("div", { class: "seg ask-modes", role: "group", "aria-label": "Assistant mode" }, editMode, reviewMode);
    const fromBrief = () => !!server.run?.want?.trim() && !server.run.base && text.value.trim() === server.run.want.trim();
    function describe() {
      note.textContent = ui.pictureLock
        ? "The picture is locked. Unlock it in Edit to try a visual change."
        : fromBrief() ? `Original brief. Only if a change looks promising, ${AGENTS[visionAgent.value]} gets the brief and sampled frames in one call. Audio stays local.`
        : `Sends your goal, shot and title details, and sampled frames to ${AGENTS[visionAgent.value]}. Up to two calls. Audio stays local.`;
    }
    function mode(on) {
      const changed = visual.active !== on;
      visual.active = on;
      if (changed) el.side.querySelector(".suggestions")?.replaceWith(suggestions());
      if (visual.goal === null) {
        const brief = server.run?.want?.trim() || "";
        visual.goal = brief.length <= 800 ? brief : "";
      }
      editMode.setAttribute("aria-pressed", String(!on));
      reviewMode.setAttribute("aria-pressed", String(on));
      agent.hidden = protections.hidden = askNote.hidden = on;
      note.hidden = visionAgent.hidden = !on;
      text.value = on ? visual.goal : visual.edit;
      text.placeholder = on ? "Describe the intended effect…" : "Ask for changes…";
      text.setAttribute("aria-label", on ? "Visual goal" : "Ask the agent for changes");
      text.setAttribute("aria-describedby", on ? note.id : askNote.id);
      if (on) text.maxLength = 800;
      else text.removeAttribute("maxlength");
      btn.replaceChildren(icon(on ? "search" : "send"), on ? "Review" : "Send");
      btn.disabled = on && !!ui.pictureLock;
      btn.title = on ? "Review the cut (Cmd+Enter)" : "Send (Cmd+Enter)";
      describe();
    }
    if (server.clip) mode(visual.active);
    else askNote.hidden = false;
    async function send() {
      if (btn.disabled) return;
      const t = text.value.trim();
      if (!t) { text.focus(); return; }
      if (server.clip) {
        video.pause();
        stopListening();
        const base = dirty() ? { draft: { ...buildSaveBody(server.clip, draft()), version: server.clip.version } }
          : { saved_version: server.clip.version };
        const preserve = ["mix", "picture"].filter((track) => ui[track + "Lock"]).map((track) => ({ track, scope: ui.retained ? "retained" : "absolute" }));
        const action = reviewing() ? { self_review: true, agent: visionAgent.value, ...(fromBrief() ? { original_brief: true } : {}) } : { agent: server.agent || "claude" };
        proposal.open(server.clipId, { text: t, ...action, ...base,
          rules: preserve.length ? { version: 1, preserve } : undefined });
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
      server.clip ? [modes, protections] : null,
      h("div", { class: "composer", onclick: (e) => { if (e.target === e.currentTarget) text.focus(); } },
        text, h("div", { class: "composer-foot" }, agent, server.clip ? visionAgent : null, btn)),
      server.clip ? note : null, askNote);
  }

  // Which inspector sections are open, kept between visits.
  function openSections() {
    try { return JSON.parse(localStorage.getItem(OPEN_KEY)) || {}; } catch { return {}; }
  }
  function isOpen(id, saved = openSections()) { return id in saved ? !!saved[id] : OPEN_FIRST.includes(id); }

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

  // What each inspector section is set to, for its summary line.
  function sectionValues() {
    const d = draft(), st = server.clip, set = d.set;
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fill = { crop: "cropped", pad: "bars", blur: "blurred" }[set.fit];
    const tracks = d.audio.filter((a) => !a.removed);
    const over = d.overlays.filter((o) => !o.removed);
    const counts = [[over.filter((o) => o.kind === "text").length, "text"], [over.filter((o) => o.kind !== "text").length, "picture"]]
      .filter(([n]) => n).map(([n, word]) => plural(n, word)).join(", ");
    return {
      format: `${set.size === "source" ? "Source size" : shape(set.size)}${reshaped && fill ? `, ${fill}` : ""}`,
      captions: st.caption_file?.captions > 0 ? st.caption_file.name : set.captions ? "On" : "Off",
      card: d.card.filter((x) => x.trim()).join(" / ") || "None",
      sound: tracks.length === 1 ? tracks[0].name : tracks.length ? plural(tracks.length, "track") : "None",
      overlays: counts || "None",
      versions: String(st.history?.length || 0),
      export: ui.exported?.clip === server.clipId && ui.exported.version === st.version ? "Exported" : "",
      next: st.reference_id ? "Reference cut" : "",
    };
  }

  // Typing in a field changes the draft without a redraw, so the summaries follow here.
  function drawSectionValues() {
    if (ui.sideTab !== "clip" || !server.clip) return;
    const values = sectionValues();
    for (const node of el.side.querySelectorAll("details.sec")) node.querySelector(".sec-value").textContent = values[node.dataset.sec] || "";
  }

  function drawSettings(pane) {
    if (!server.clip) { pane.append(h("p", { class: "muted small" }, "Settings appear when the clip is rendered.")); return; }
    const d = draft();
    const set = d.set;
    const st = server.clip;
    const speech = st.clips.some((c) => c.words.length);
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
      h("option", { value: v, selected: v === set.size }, v === "source" ? `${t}, ${st.source_size}` : (t === v ? v : `${t}, ${v}`))));
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fit = h("div", { class: "seg", role: "group", "aria-label": "Fill" }, [["crop", "Crop"], ["pad", "Bars"], ["blur", "Blur"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(set.fit === v), onclick: () => mutate((n) => { n.set.fit = v; }, { redrawSide: true }) }, t)));
    const at = pictured ? (hasSourceRange(pictured) ? (pictured.in + pictured.out) / 2 : pictured.at || 0) : 0;

    // Cache the crop preview <img> element so toggling unrelated settings does not reload it.
    let frame = null;
    if (pictured) {
      const fKey = `${server.clipId}|${st.version}|${pictured.i}|${at.toFixed(2)}`;
      if (ui.frameKey !== fKey || !ui.frameImg) {
        ui.frameKey = fKey;
        ui.frameImg = h("img", {
          alt: "A picture from the source; the outlined part stays in the crop",
          src: `/api/clips/${server.clipId}/frame?i=${pictured.i}&t=${at.toFixed(2)}&v=${st.version}`,
        });
      }
      frame = h("div", {
        class: "focus-frame", title: "Click what the crop should keep",
        onclick: (e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const pt = [+((e.clientX - r.left) / r.width).toFixed(3), +((e.clientY - r.top) / r.height).toFixed(3)];
          mutate((n) => { n.set.focus = pt; });
          drawWindow(frame);
        },
      }, ui.frameImg, h("div", { class: "window" }));
      ui.frameImg.onload = () => drawWindow(frame);
      if (ui.frameImg.complete) queueMicrotask(() => drawWindow(frame));
    }

    const cardInputs = [0, 1, 2].map((i) => h("input", {
      type: "text", "aria-label": `End card line ${i + 1}`,
      placeholder: i === 0 ? "Title, such as the speaker's name" : "Another line (optional)",
      ...draftField(d.card[i] || "", (n, v) => { n.card[i] = v; }),
    }));

    const texts = textForm();
    const pictures = pictureForm();
    const values = sectionValues();

    pane.append(h("div", { class: "inspector" },
      section("format", "Format", values.format,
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
        reshaped && set.fit === "crop" && !split && frame && set.focus !== "follow" ? h("div", { class: "row2" }, h("span", {}, "Keep in frame"), frame) : null,
        st.simple ? h("label", { class: "row2" }, h("span", {}, "Length"), h("input", {
          type: "number", min: 1, step: 0.5, placeholder: "Keep the cuts as they are",
          ...draftField(set.length ?? null, (n, v) => { n.set.length = v; }, (text) => numberValue(text) ?? null),
        })) : null),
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
      section("card", "End card", values.card, cardInputs),
      section("sound", "Sound", values.sound, soundForm(speech)),
      section("overlays", "Text and pictures", values.overlays, texts.rows, pictures.rows,
        h("div", { class: "add-list" }, texts.add, pictures.adds),
        h("p", { class: "hint" }, "A picture sits over the video while the sound plays on. A held frame splits its clip at the playhead. A clip from another file goes after the clip at the playhead.")),
      st.history?.length ? section("versions", "Earlier versions", values.versions, versionsForm()) : null,
      section("export", "Finish in another app", values.export, exportForm()),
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
      h("p", { class: "hint" }, `${st.reviews ? `${plural(st.reviews, "saved review")} so far.` : "Not reviewed yet."} Changes here render to the same file.`)));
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
    return h("div", { class: "range" }, input, out);
  }

  function soundForm(speech) {
    const st = server.clip;
    const rows = draft().audio.map((a, idx) => {
      const under = a.under !== null && a.under !== undefined;
      return h("div", { class: `sound${a.removed ? " removed" : ""}`, role: "group", tabindex: -1,
        "data-audio": idx, "aria-label": `Audio track ${idx + 1}: ${a.name}` },
        h("div", { class: "sound-head" }, icon("music"), h("b", { title: a.name }, a.name),
          h("span", { class: "meta num" }, a.tempo ? `${Math.round(a.tempo)} BPM` : a.role === "music" ? "" : a.role),
          h("button", { class: "quiet small", type: "button", onclick: () => mutate((n) => { n.audio[idx].removed = !n.audio[idx].removed; }, { redrawSide: true }) },
            a.removed ? "Restore" : "Remove")),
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
          h("label", { class: "check num" }, "Fade out over", h("input", {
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
    }, icon("music"), "Add music…");
    const level = st.sound.loudness !== null && st.sound.loudness !== undefined
      ? h("p", { class: "hint num" }, `The whole clip plays at ${st.sound.loudness.toFixed(1)} LUFS, peaks ${st.sound.peak.toFixed(1)} dBFS.`) : null;
    return [rows, h("div", {}, add), level];
  }

  function textForm() {
    const time = (idx, key, label, val) => h("input", {
      type: "number", min: 0, step: 0.1, "aria-label": label,
      ...draftField(+(+val).toFixed(2), (n, v) => { n.overlays[idx][key] = v; }, (text) => Number(text) >= 0 ? numberValue(text) : undefined),
    });
    const rows = draft().overlays.map((o, idx) => (o.kind !== "text" ? null : h("div", { class: `sound${o.removed ? " removed" : ""}` },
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
          ...[["top", "top"], ["center", "middle"], ["bottom", "bottom"]].map(([v, label]) =>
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
        if (k !== undefined && k < row.last) parts = [{ ...row, last: k }, { ...cloneDraft(row), first: k + 1, t: undefined, transition: null }];
      } else if (!saved.reverse && at - row.in >= 0.1 && row.out - at >= 0.1) {
        parts = [{ ...row, out: at }, { ...cloneDraft(row), in: at, t: undefined, transition: null }];
      }
      if (parts) n.clips.splice(r, 1, parts[0], hold, parts[1]);
      else n.clips.splice(r + 1, 0, hold);
    }, { redrawScript: true, redrawSide: true });
    toast(`Holds the frame at ${clock(t)} for ${HOLD} s. Change how long under Clips.`);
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
    }, { redrawScript: true });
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
    const rows = draft().overlays.map((o, idx) => (o.kind === "text" ? null : h("div", { class: `sound${o.removed ? " removed" : ""}` },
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
      h("p", { class: "hint" }, unsaved
        ? "Save first: the project follows the saved clip."
        : "Writes a project next to the clip: an .fcpxml for Final Cut Pro and DaVinci Resolve, an .otio for Premiere Pro, and the captions as an .srt. Its clips point at your original files."),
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
      ui.checking = version; ui.checkError = null; drawSide();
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
        else el.side.querySelector('[data-tab="checks"]').textContent = checksLabel();
        drawTabs();
      }
    }
  }

  function loadPreview(clip) {
    stopListening();
    draftPreview.reset();
    ui.frameKey = ui.frameImg = null;
    if (server.videoId !== clip.source_id || !server.source?.words) server.sentences = server.source = null;
    server.videoId = clip.source_id;
    loadTranscript();
    clearPreview();
    ui.openFindings.clear();
    ui.selected = null;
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
        h("button", { class: "small", onclick: () => { ui.pane = "side"; ui.sideTab = "clip"; drawSide(); drawTabs(); showChanges(); } },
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
        const links = findingTargets(server.clip, draft(), issue).map(({ index, audioIndex, t }) => {
          const label = audioIndex !== undefined ? `Show audio track ${audioIndex + 1}`
            : index === -1 ? "Show end card" : `Show clip ${index + 1}`;
          return h("button", { class: "small", onclick: () => {
            video.pause();
            seek(t);
            if (audioIndex !== undefined) showSetting(`[data-audio="${audioIndex}"]`);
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
      onSelect: (segment) => {
        if (shell.classList.contains("focus-view")) seekTimeline(segment.t);
        else selectPassage(segment);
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
  }

  function drawTimelineHead() {
    const edited = server.clip && ui.timeline?.dirty;
    unsaved.hidden = !edited;
    if (edited) unsaved.textContent = `Unsaved changes, about ${secs(ui.timeline.total)}`;
    renderTimelineHead({
      head: tlInfo,
      container: tlBody,
      clip: server.clip,
      live: server.live,
      plan: server.plan,
      shownPicks: shownPicks() || [],
      stage: server.stage,
      target: server.clip ? server.clip.settings.length : (server.run?.length || server.target),
    });
  }

  function drawPlayhead() {
    const ph = $("playhead");
    if (!ph || !server.clip) return;
    ph.hidden = ui.timeline && !ui.timeline.timingIntact;
    ph.style.left = `${(100 * (video.currentTime || 0)) / ui.span}%`;
  }

  function openDraftPreview(index = 0, fraction = 0, play = true) {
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
  }

  function selectPassage(s) {
    if (server.clip) {
      const saved = server.clip.clips[s.k];
      if (saved) {
        const row = draft().clips[s.draftIndex];
        let at = saved.t;
        if (row?.kind === "clip") {
          const first = said(row) && row.first !== saved.first ? row.words.find((w) => w.k === row.first)?.s : undefined;
          const offset = saved.reverse ? saved.out - row.out : (first ?? row.in) - saved.in;
          at += Math.max(0, Math.min(saved.d, offset / (saved.speed || 1)));
        }
        seek(at);
      }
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
    ui.pane = "script";
    ui.scriptTab = "clip";
    ui.selected = index;
    drawScript();
    const row = el.script.querySelector(`.passage[data-k="${index}"]`);
    const button = word && row.querySelector(`[data-word="${word.k}"]`);
    focusTarget(button || row);
    if (button) openPop(button, index, word);
  }

  function showSetting(selector) {
    ui.pane = "side";
    ui.sideTab = "clip";
    drawSide();
    const target = el.side.querySelector(selector);
    const sec = target.closest("details");
    if (sec) sec.open = true;
    focusTarget(target);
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
    if (ui.busy || !dirty()) return;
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
      toast(`Reverted to ${revId}.`);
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
