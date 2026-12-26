import { tx } from "./i18n.js";
import { $, ACTIVE, AGENTS, clock, closePop, h, icon, mins, secs } from "./api.js";
import { buildSaveBody, clipChanged, deriveTimeline, nextFrame, playbackTarget, said } from "./draft.js";
import { countsMinutes } from "./timeline-edit.js";
import { renderTimeline, renderTimelineHead } from "./timeline.js";

export function createViewer(context, studio) {
  const {
    board, calm, clearPreview, draft, draftPreview, el, focusBtn, nowTime, playBtn, savedChip, seek, server,
    shell, source, stageNote, tlBody, tlInfo, togglePlay, totalTime, transport, ui, unsaved, video, views,
  } = context;

  function drawStage() {
    focusBtn.hidden = transport.hidden = !server.clip;
    if (server.clip) {
      if (!el.stage.contains(video)) {
        el.stage.replaceChildren(h("div", {}, stageNote, studio.reviewPin.node), h("div", { class: "screen" }, video, savedChip));
        video.onclick = togglePlay;
        studio.stage.mount(video.parentElement);
      }
      return;
    }
    const working = server.run && ACTIVE.includes(server.run.status);
    const name = AGENTS[server.agent] || tx("viewer.theAgent");
    const box = h("div", { class: "working" });
    if (server.run?.status === "indexing" || (working && server.progress && server.progress.frac < 1)) {
      const p = server.progress || { frac: 0, msg: "starting" };
      box.append(
        h("h2", {}, tx("ui.indexingTheVideo")),
        h("div", { class: "meter", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(p.frac * 100) },
          h("i", { style: { width: `${Math.round(p.frac * 100)}%` } })),
        h("p", { class: "num" }, `${Math.round(p.frac * 100)}%, ${p.msg}`),
        h("p", { class: "small" }, server.run?.talk === false
          ? tx("viewer.findingTheShotsTakesAFew")
          : tx("viewer.transcriptionRunsOnThisMacAbout")),
      );
    } else if (working) {
      const running = Object.values(server.steps).filter((s) => s.state === "running").pop();
      const doing = running ? running.doing || running.label
        : tx("viewer.is", name, server.picks || server.plan ? tx("viewer.buildingTheEdit") : !server.run?.video ? tx("viewer.planningTheScene") : server.run?.talk === false ? tx("viewer.lookingOverTheFootage") : tx("viewer.readingTheTranscript"));
      const lit = studio.project.shownPicks();
      if (lit?.length && server.videoId && server.live === "picks") {
        const [s] = lit[lit.length - 1];
        if (!source.src) source.src = `/api/videos/${server.videoId}/file`;
        const seek = () => { source.currentTime = s + 0.05; };
        if (source.readyState >= 1) seek(); else source.onloadedmetadata = seek;
        el.stage.replaceChildren(h("div", { class: "screen" }, source,
          h("span", { class: "label num" }, tx("viewer.sourceAtPassage", mins(s), lit.length)),
          h("div", { class: "over" }, h("div", { class: "status-line chip" }, h("span", { class: "spin" }), doing))));
        return;
      }
      box.append(h("span", { class: "spin" }), h("h2", {}, doing),
        h("p", { class: "small" }, server.run?.talk === false || server.live === "plan"
          ? tx("viewer.clipsAppearOnTheTimelineAs")
          : tx("viewer.pickedPassagesLightUpInThe")));
    } else if (server.run?.status === "waiting") {
      box.append(h("h2", {}, tx("ui.waitingForYourReply")), h("p", {}, tx("viewer.replyInTheAssistantPanelTo")));
    } else if (server.run?.status === "done") {
      box.append(h("h2", {}, tx("viewer.noClipWasMade")), studio.project.retryButton());
    } else if (server.run?.status === "failed" || server.run?.status === "stopped") {
      const last = [...server.convo].reverse().find((x) => x.type === "done");
      box.append(h("h2", {}, server.run.status === "stopped" ? tx("viewer.thisRunStoppedWhenFramxClosed") : tx("viewer.theAgentStopped")),
        h("p", {}, last?.text || tx("viewer.noClipDetail")), studio.project.retryButton());
    } else if (server.run?.status === "cancelled") {
      box.append(h("h2", {}, tx("ui.cancelled")), h("p", {}, tx("viewer.noClipDetail")), studio.project.retryButton());
    } else {
      box.append(h("span", { class: "spin" }), h("p", {}, tx("viewer.loading")));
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
    const { live } = studio.stage;
    const paused = studio.stage.paused(), t = studio.stage.time();
    studio.stage.render();
    studio.blur.follow();
    nowTime.textContent = clock(t);
    totalTime.textContent = clock((live ? ui.timeline.total : video.duration) || server.clip.duration || 0);
    const label = paused ? tx("ui.play") : tx("ui.pause");
    if (playBtn.getAttribute("aria-label") !== label) {
      playBtn.replaceChildren(icon(paused ? "play" : "pause"));
      playBtn.setAttribute("aria-label", label);
    }
    const playing = live ? ui.timeline.segs.findLast(s=>s.t<=t) :
      server.clip.clips.findLast(c=>t>=c.t && t<c.t+c.d);
    if (!board.root.hidden) board.sync(ui.selected, !paused ? (live ? playing?.k : playing?.i) : null);
    const selClip = ui.selected != null ? draft()?.clips[ui.selected] : null;
    el.timeline.querySelectorAll(".clip.v").forEach((b) => {
      const isPlaying = !paused && playing && (live ? +b.dataset.draft === playing.draftIndex :
        ui.timeline?.timingIntact && +b.dataset.k === playing.i);
      const isSelected = ui.selected != null && (b.dataset.draft !== undefined
        ? +b.dataset.draft === ui.selected
        : Boolean(selClip && !selClip.removed && selClip.i != null && +b.dataset.k === selClip.i));
      b.classList.toggle("selected", isPlaying || isSelected);
    });
    syncTrackSelection();
  }

  // ----- timeline & playback sync -----
  let fillLines = null; // puts the lines of the captions on their track
  function drawTimeline() { studio.shell.keepPlace("timeline", fillTimeline); }

  function fillTimeline() {
    views.hidden = !server.clip || !draft()?.clips.length || shell.classList.contains("focus-view");
    tlBody.hidden = ui.shots && !views.hidden;
    board.root.hidden = !tlBody.hidden;
    [...views.children].forEach((b, i) => b.setAttribute("aria-pressed", String(!!i === tlBody.hidden)));
    if (tlBody.hidden) {
      studio.tracks.sync();
      tlBody.replaceChildren();
      ui.timeline = studio.layout.apply(deriveTimeline(server.clip, draft()));
      studio.stage.sync();
      drawTime();
      board.draw(server.clip, draft(), ui.timeline, ui.selected);
      drawTimelineHead();
      drawPassageTimes();
      return;
    }
    const out = renderTimeline({
      container: tlBody,
      scale: studio.tracks.scale,
      clip: server.clip,
      draft: draft(),
      live: server.live,
      plan: server.plan,
      picks: server.picks,
      shownPicks: studio.project.shownPicks() || [],
      stage: server.stage,
      target: server.clip ? server.clip.settings.length : (server.run?.length || server.target),
      sentences: server.sentences,
      calm: calm.matches,
      tlDrawn: ui.tlDrawn,
      selectedClip: ui.selected,
      selectedAudio: ui.selectedAudio,
      selectedOverlay: ui.selectedOverlay,
      selectedSubtitle: ui.selectedSubtitle, onSelectSubtitle: studio.layers.selectSubtitle,
      onSelect: (segment) => {
        if (shell.classList.contains("focus-view")) seekTimeline(segment.t);
        else selectPassage(segment);
      },
      onSelectAudioClip: (sp) => {
        if (shell.classList.contains("focus-view")) {
          seekTimeline(sp.start);
          return;
        }
        if (studio.stage.live || !ui.timeline?.dirty) seek(sp.start);
        showPassage(sp.draftIndex);
      },
      onSelectAudio: (a) => {
        if (shell.classList.contains("focus-view")) {
          if (!a.lost) seekTimeline(a.start);
          return;
        }
        if (!a.lost && (studio.stage.live || !ui.timeline?.dirty)) seek(a.start);
        ui.selectedAudio = a.draftAudioIndex;
        ui.selectedOverlay = null;
        drawTime();
        showSetting(`[data-audio="${a.draftAudioIndex}"]`);
      },
      onSelectOverlay: (o) => {
        const t = nextFrame(o.start, server.clip.fps);
        if (shell.classList.contains("focus-view")) {
          seekTimeline(t);
          return;
        }
        if (studio.stage.live || !ui.timeline?.dirty) seek(t);
        studio.stage.prime(t);
        ui.selectedOverlay = o.draftOverlayIndex;
        ui.selectedAudio = null;
        drawTime();
        showSetting(`[data-overlay="${o.draftOverlayIndex}"]`);
      },
      onSeek: seekTimeline, canScrub: () => studio.stage.live,
    });
    ui.span = out.span;
    ui.timeline = studio.layout.apply(out.derived);
    fillLines = out.drawLines;
    drawLines();
    studio.stage.sync();
    drawTime();
    ui.tlDrawn = out.tlDrawn;
    studio.tracks.sync();
    drawTimelineHead();
    drawPlayhead();
    drawPassageTimes();
  }

  function drawLines() { fillLines?.(ui.timeline); }

  function drawPassageTimes() {
    if (!ui.timeline) return;
    const labels = el.script.querySelectorAll(".passage-time");
    for (const segment of ui.timeline.segs) {
      const label = labels[segment.draftIndex];
      if (label) label.textContent = `${ui.timeline.timingIntact ? "" : "≈ "}${clock(segment.t)}, ${secs(segment.d)}`;
    }
    if (!studio.shell.hasScriptPane()) studio.inspector.drawSectionValues();
  }

  function drawTimelineHead() {
    const edited = server.clip && ui.timeline?.dirty;
    unsaved.hidden = !edited;
    if (edited) {
      unsaved.textContent = tx("viewer.unsavedChangesAbout", (countsMinutes(ui.span) ? clock : secs)(ui.timeline.total));
      unsaved.title = unsaved.textContent;
    }
    renderTimelineHead({
      head: tlInfo,
      showCount: studio.shell.hasScriptPane(),
      clip: server.clip,
      live: server.live,
      plan: server.plan,
      shownPicks: studio.project.shownPicks() || [],
      stage: server.stage,
      target: server.clip ? server.clip.settings.length : (server.run?.length || server.target),
    });
    if (!board.root.hidden) tlInfo.append(h("span", { class: "shots-hint" },
      edited ? tx("viewer.savedFrames") : tx("viewer.dragShotsToReorder")));
  }

  function drawPlayhead() {
    const ph = $("playhead");
    if (!ph || !server.clip) return;
    ph.hidden = !studio.stage.live && ui.timeline && !ui.timeline.timingIntact;
    ph.style.left = (100 * studio.stage.time() / ui.span) + "%";
    if (!studio.stage.paused()) showPlayhead(.15);
  }
  // Scroll a zoomed timeline to the playhead when it is out of view, with this share of the view before it.
  function showPlayhead(before = .5) {
    const ph = $("playhead"), port = el.timeline.querySelector(".tl-scroll");
    if (!port || !ph || ph.hidden || studio.tracks.scale <= 1) return;
    const x = ph.offsetLeft;
    if (x < port.scrollLeft || x > port.scrollLeft + port.clientWidth - 10)
      port.scrollLeft = Math.max(0,x - port.clientWidth*before);
  }

  function openDraftPreview(index = 0, fraction = 0, play = true) {
    if (!studio.layers.validLayers()) return;
    studio.script.stopListening();
    studio.stage.pause();
    draftPreview.open(server.clip.id, { ...buildSaveBody(server.clip, draft()), version: server.clip.version }, index, fraction, play);
  }

  function seekTimeline(t) {
    if (studio.stage.live || !ui.timeline?.dirty) { seek(t); return; }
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
      const t = studio.stage.time();
      const seg = studio.stage.live && ui.timeline.segs.findLast(s=>s.t<=t);
      const c = seg ? server.clip.clips[seg.k] : server.clip.clips.findLast(x=>t>=x.t && t<x.t+x.d);
      const d = draft();
      const draftClip = c && d ? d.clips.find((x) => x.i === c.i && !x.removed) : null;
      const intact = draftClip && !clipChanged(server.clip, draftClip);
      if (c && intact) {
        row = el.script.querySelector(`.passage[data-i="${c.i}"]`);
        const src = c.in + (t - (seg ? seg.t : c.t)) * (c.speed || 1);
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
      if (row && !studio.stage.paused()) row.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
    }
    studio.shell.updateStageNote();
  }

  function seekPassage(s) {
    if (studio.stage.live) { seek(s.t); return; }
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
    studio.script.drawScript();
  }

  function editAtPlayhead(time, spans, sourceStarts) {
    studio.script.stopListening();
    clearPreview();
    closePop();
    const { index, word } = playbackTarget(draft(), time, spans, sourceStarts);
    showPassage(index, word);
  }

  function showPassage(index, word) {
    if (index === -1) {
      showSetting('[data-card-line="1"]');
      return;
    }
    if (!studio.shell.hasScriptPane()) {
      ui.selected = index;
      ui.selectedAudio = null;
      ui.selectedOverlay = null;
      ui.pane = "side";
      ui.sideTab = "clip";
      ui.prevSideTab = "clip";
      studio.shell.updateStageNote();
      drawTime();
      studio.assistant.drawSide();
      const item = el.side.querySelector(".clip-item");
      const timing = item?.querySelector('details[data-sec="clip-item"]');
      if (timing) timing.open = true;
      studio.shell.drawTabs();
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
    studio.script.drawScript();
    studio.shell.updateStageNote();
    drawTime();
    if (ui.sideTab === "clip" && server.clip) studio.assistant.drawSide();
    const row = el.script.querySelector(`.passage[data-k="${index}"]`);
    if (!row) return;
    const button = word && row.querySelector(`[data-word="${word.k}"]`);
    focusTarget(button || row);
    if (button) studio.clips.openPop(button, index, word);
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
    studio.assistant.drawSide();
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
    studio.shell.drawTabs();
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start" });
  }

  return {
    drawLines, drawPassageTimes, drawPlayhead, drawStage, drawTime, drawTimeline, editAtPlayhead, follow,
    openDraftPreview, seekPassage, seekTimeline, selectPassage, showPassage, showPlayhead, showSetting,
    syncTrackSelection,
  };
}
