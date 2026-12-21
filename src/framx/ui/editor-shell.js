import { ACTIVE, api, h, icon, plural, toast, topbar } from "./api.js";
import { SIDE_TABS } from "./editor-utils.js";

export function createShell(context, studio) {
  const {
    addNote, askNote, board, dirty, discardDraft, draft, editSaved, el, firstReview, mtabs, previewDraft,
    proposal, savedChip, server, session, shell, stageNote, stepHistory, ui, video,
  } = context;

  // ----- drawing -----
  function hasScriptPane() {
    if (server.clip) return server.clip.clips.some((c) => c.words.length) || (server.sentences?.length || 0) > 0;
    return Boolean(server.run?.talk !== false && (server.videoId || server.sentences?.length || server.picks?.length));
  }

  function syncLayout() {
    const scriptVisible = hasScriptPane();
    shell.classList.toggle("no-script", !scriptVisible);
    shell.classList.toggle("with-assets",!!server.clip && !scriptVisible && !ui.binFolded);
    el.script.hidden = !server.clip && !scriptVisible;
    if (!scriptVisible && server.clip && ui.selected == null && draft()?.clips.length) ui.selected = 0;
  }

  function drawAll() { syncLayout(); drawTop(); studio.viewer.drawStage(); studio.viewer.drawTimeline(); studio.assistant.drawSide(); studio.script.drawScript(); drawTabs(); studio.viewer.follow(); }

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
    studio.assistant.drawSide();
    drawTabs();
  }

  function buildSideHead() {
    return h("div", { class: "side-head" },
      tabs(SIDE_TABS, ui.sideTab, (v) => { ui.sideTab = v; ui.prevSideTab = v; studio.assistant.drawSide(); drawTabs(); }, "Panels", "side-panel"),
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
    if (!scriptVisible && !server.clip && pane === "script") pane = "side";
    if (session.listening && pane === "side" && mtabs.offsetWidth) studio.script.stopListening();
    if (pane === "side" && mtabs.offsetWidth && shell.dataset.pane === "script") studio.assets.stop();
    shell.dataset.pane = pane;
    shell.classList.toggle("awaiting-reply", !server.clip && server.run?.status === "waiting");
    const focusedTab = mtabs.contains(document.activeElement)
      ? document.activeElement.closest?.("[data-tab]")?.dataset.tab
      : null;
    const current = pane === "script" ? (scriptVisible ? "script" : "assets") : ui.sideTab;
    const scriptName = scriptHasWords() ? "Clip script" : "Clips";
    const list = [
      ...(scriptVisible ? [["script", scriptName]] : server.clip ? [["assets", "Assets"]] : []),
      ["assistant", "Assistant"],
      ["clip", "Inspector"],
    ];
    mtabs.replaceChildren(h("div", { class: "side-head" },
      tabs(list, current, (v) => {
        if (v === "script" || v === "assets") ui.pane = "script";
        else { ui.pane = "side"; ui.sideTab = v; ui.prevSideTab = v; studio.assistant.drawSide(); }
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
      const selIdx = studio.stage.paused() && ui.selected != null ? ui.selected : -1;
      const selClip = selIdx >= 0 && !d.clips[selIdx]?.removed ? d.clips[selIdx] : null;
      let focusIdx = selClip ? selIdx : -1;
      let focusClip = selClip;
      if (!focusClip) {
        const { r } = studio.layers.atPlayhead();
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
    ui.noteDialog?.sync();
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
    if (!loaded) { topbar({ crumb, actions: [studio.project.candidateSwitch()] }); return; }
    const waiting = server.reviewing;
    // One primary action: hand the review back as it is, or save the edit, which hands it back too.
    const primary = waiting && !isDirtyNow && !ui.busy
      ? h("button", { class: "primary", onclick: finishReview }, "Done reviewing")
      : h("button", { class: "primary", "aria-label": ui.busy || "Save and render",
        title: waiting && !ui.busy ? "Renders the clip and tells your agent the review is done" : null,
        disabled: !isDirtyNow || !!ui.busy, onclick: () => studio.project.saveEdit() },
      ui.busy ? [h("span", { class: "spin" }), h("span", { class: "save-detail" }, ui.busy)]
        : h("span", {}, "Save", h("span", { class: "save-detail" }, " and render")));
    topbar({
      crumb,
      actions: [
        studio.project.candidateSwitch(),
        waiting ? h("span", { class: "waiting" }, h("span", { class: "dot ok" }), h("span", { class: "label" }, "Your agent is waiting")) : null,
        server.clip.compared_to && !isDirtyNow && !server.clip.changed && !server.clip.replaced
          ? h("button", { class: "quiet compare-saved", "aria-label": "Compare versions",
            title: "Compare with " + server.clip.compared_to, disabled: !!ui.busy,
            onclick: () => { video.pause(); studio.script.stopListening(); proposal.saved(server.clip); } },
            icon("compare"), h("span", {class:"label"}, "Compare")) : null,
        isDirtyNow ? h("button", { class: "quiet", disabled: !!ui.busy, onclick: discardDraft }, "Discard") : null,
        h("button", { class: "quiet icon", title: "Undo (Cmd+Z)", "aria-label": "Undo", disabled: !!ui.busy || !session.hist?.past.length, onclick: () => stepHistory(false, true) }, icon("undo")),
        h("button", { class: "quiet icon", title: "Redo (Cmd+Shift+Z)", "aria-label": "Redo", disabled: !!ui.busy || !session.hist?.future.length, onclick: () => stepHistory(true, true) }, icon("redo")),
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
      if (ui.sideTab === "clip") studio.assistant.drawSide();
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
  }

  function keepScroll(pane, fill) {
    const old = el[pane].querySelector(".pane");
    const top = old ? old.scrollTop : 0;
    fill();
    const now = el[pane].querySelector(".pane");
    if (now) now.scrollTop = top;
  }

  return {
    buildSideHead, drawAll, drawSideTabs, drawTabs, drawTop, hasScriptPane, keepScroll, scriptHasWords,
    tabs, toggleReference, updateStageNote,
  };
}
