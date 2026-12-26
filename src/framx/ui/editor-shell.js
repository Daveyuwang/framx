import { tx } from "./i18n.js";
import { ACTIVE, api, h, icon, plural, toast, topbar, when } from "./api.js";
import { SIDE_TABS } from "./editor-utils.js";

export function createShell(context, studio) {
  const {
    addNote, askNote, board, dirty, discardDraft, draft, editSaved, el, firstReview, keeper, mtabs, previewDraft,
    proposal, server, session, shell, stageNote, stepHistory, ui, video,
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

  // The timeline goes first. The note above the picture and the panels look up shots of the draft in it.
  function drawAll() { syncLayout(); studio.viewer.drawStage(); studio.viewer.drawTimeline(); drawTop(); studio.assistant.drawSide(); studio.script.drawScript(); drawTabs(); studio.viewer.follow(); }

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
      label = [h("span", { class: "spin" }), tx("ui.checking")];
      title = tx("shell.checkingTheClip");
    } else if (check && n > 0) {
      cls += " warn";
      label = [h("span", { class: "dot warn" }), h("span", { class: "num" }, plural(n, tx("ui.issue")))];
      title = tx("shell.checksToReview", plural(n, tx("ui.issue")));
    } else if (check) {
      cls += " ok";
      label = [h("span", { class: "dot ok" }), tx("ui.ready")];
      title = tx("ui.checksPassed");
    } else {
      label = tx("shell.checks");
      title = tx("shell.openChecks");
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
      tabs(SIDE_TABS, ui.sideTab, (v) => { ui.sideTab = v; ui.prevSideTab = v; studio.assistant.drawSide(); drawTabs(); }, tx("shell.panels"), "side-panel"),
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
    const scriptName = scriptHasWords() ? tx("ui.clipScript") : tx("ui.clips");
    const list = [
      ...(scriptVisible ? [["script", scriptName]] : server.clip ? [["assets", tx("ui.assets")]] : []),
      ["assistant", tx("ui.assistant")],
      ["clip", tx("ui.inspector")],
    ];
    mtabs.replaceChildren(h("div", { class: "side-head" },
      tabs(list, current, (v) => {
        if (v === "script" || v === "assets") ui.pane = "script";
        else { ui.pane = "side"; ui.sideTab = v; ui.prevSideTab = v; studio.assistant.drawSide(); }
        drawTabs();
      }, tx("shell.panels")),
      buildChecksPill(pane === "side" && ui.sideTab === "checks", () => toggleChecksPanel(true))));
    if (focusedTab) mtabs.querySelector(`[data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
  }

  function title() {
    return server.clip?.name || server.clip?.output?.split("/").pop() || server.run?.purpose
      || server.run?.video?.split("/").pop() || (server.run ? tx("shell.newScene") : tx("ui.clip"));
  }

  function shotStageMessage(c, num) {
    if (!c?.shot || c.shot.status === "ok") return "";
    const codes = new Set((c.shot.reasons || []).map((r) => r.code));
    const proj = c.shot.project ? c.shot.project.split("/").pop() : c.shot.id;
    if (codes.has("frames_changed")) {
      return tx("shell.clipFramesChangedOnDiskSince", num);
    }
    if (codes.has("source_changed")) {
      return tx("shell.clipSourceProjectChangedAfterIts", num, proj);
    }
    if (codes.has("timing_moved") || codes.has("protect_trimmed") || codes.has("range_outside")) {
      return tx("shell.clipShotTimingChangedCheckIts", num);
    }
    if (c.shot.status === "preview" || codes.has("preview")) {
      return tx("shell.clipShowsAPreviewRenderOf", num, proj);
    }
    return "";
  }

  // An agent went on from the version the user was changing. Its picture does not have those changes.
  function carryNote() {
    if (ui.newer) return [tx("shell.thereIsANewVersion"), [tx("shell.openItWithMyChanges"), () => studio.project.openNewest(true)]];
    const leftOut = ({ lost, on }) => tx("shell.someChangesDoNotFit", lost.join(", "), on);
    if (ui.leftOut) return [leftOut(ui.leftOut), [tx("ui.close"), () => { ui.leftOut = null; updateStageNote(); }]];
    const offer = keeper.offer();
    if (!offer || dirty()) return [""];
    return [offer.fits || !offer.lost.length ? tx("shell.yourUnsavedChangesAreNotIn", offer.on, when(offer.time)) : leftOut(offer),
      ...(offer.fits ? [[tx("shell.addToThisVersion"), studio.project.addWaiting]] : []),
      [tx("shell.leaveThemThere"), () => { keeper.leave(); updateStageNote(); }]];
  }

  let shownNote = "";
  function updateStageNote() {
    if (!server.clip) {
      stageNote.textContent = shownNote = "";
      stageNote.hidden = true;
      return;
    }
    // Priority 1: external modification notices.
    const outside = server.clip.outside?.length ? server.clip.outside.join("; ") : "";
    let note = server.clip.changed
      ? tx("shell.changedOutsideFramxAfterRenderingAsk")
      : server.clip.replaced ? tx("shell.changedOutsideFramxToAnotherLength")
      : outside ? tx("shell.changedOutsideFramxAfterRenderingSave", outside) : "";
    let actions = [];
    if (!note) [note, ...actions] = carryNote();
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
        else if (stale.length > 1) note = tx("shell.linkedShotsNeedARefreshBefore", stale.length);
        else if (previews.length === 1) note = shotStageMessage(previews[0].c, previews[0].num);
        else if (previews.length > 1) note = tx("shell.linkedShotsUsePreviewRenders", previews.length);
      }
      if (!note) {
        const [first, ...others] = studio.layers.removedItems();
        if (first) {
          const name = first.name.length > 48 ? first.name.slice(0, 47) + "…" : first.name;
          note = others.length ? tx("layers.removedWithShots", name, plural(others.length, tx("layers.otherItem")))
            : tx("layers.removedWithShot", name);
          actions = [[tx("layers.restoreItem"), studio.layers.restoreItem]];
        }
      }
    }
    if (shownNote !== note) {
      stageNote.replaceChildren(h("span", {}, note), ...actions.map(([label, onclick]) => h("button", { class: "small", type: "button", onclick }, label)));
      shownNote = note;
    }
    stageNote.hidden = !note;
  }

  function drawTop() {
    const loaded = !!server.clip;
    ui.noteDialog?.sync();
    studio.reviewPin.sync();
    firstReview.refresh();
    const isDirtyNow = dirty();
    keeper.note();
    const askText = !server.clip ? tx("shell.yourReplyContinuesThisConversation")
      : isDirtyNow ? tx("shell.theAgentWillUseYourUnsaved")
      : "";
    askNote.textContent = askText;
    askNote.hidden = !askText;
    ui.syncComposer?.();
    board.root.inert = !!ui.busy;
    previewDraft.hidden = !loaded || !isDirtyNow;
    editSaved.hidden = !loaded || isDirtyNow;
    addNote.hidden = !server.clip?.frames || !server.clip.fps || isDirtyNow || server.clip.changed ||
      server.clip.replaced || !!server.clip.outside?.length;
    addNote.disabled = !!ui.busy || ACTIVE.includes(server.run?.status);
    previewDraft.disabled = editSaved.disabled = !!ui.busy;
    updateStageNote();
    const crumb = [h("a", { href: "#/" }, tx("ui.library")), " / ", h("b", {}, title())];
    if (!loaded) { topbar({ crumb, actions: [studio.project.candidateSwitch()] }); return; }
    const waiting = server.reviewing;
    // One primary action: hand the review back as it is, or save the edit, which hands it back too.
    const primary = waiting && !isDirtyNow && !ui.busy
      ? h("button", { class: "primary", onclick: finishReview }, tx("shell.doneReviewing"))
      : h("button", { class: "primary", "aria-label": ui.busy || tx("shell.saveAndRender"),
        title: ui.busy ? null : waiting ? tx("shell.rendersTheClipAndTellsYour") : tx("shell.saveAndRenderCmdS"),
        "aria-keyshortcuts": "Meta+S", disabled: !isDirtyNow || !!ui.busy, onclick: () => studio.project.saveEdit() },
      ui.busy ? [h("span", { class: "spin" }), h("span", { class: "save-detail" }, ui.busy)]
        : h("span", {}, tx("shell.save"), h("span", { class: "save-detail" }, tx("shell.andRender"))));
    topbar({
      crumb,
      actions: [
        studio.project.candidateSwitch(),
        waiting ? h("span", { class: "waiting" }, h("span", { class: "dot ok" }), h("span", { class: "label" }, tx("shell.yourAgentIsWaiting"))) : null,
        server.clip.compared_to && !isDirtyNow && !server.clip.changed && !server.clip.replaced
          ? h("button", { class: "quiet compare-saved", "aria-label": tx("ui.compareVersions"),
            title: tx("shell.compareWith") + server.clip.compared_to, disabled: !!ui.busy,
            onclick: () => { video.pause(); studio.script.stopListening(); proposal.saved(server.clip); } },
            icon("compare"), h("span", {class:"label"}, tx("shell.compare"))) : null,
        isDirtyNow ? h("button", { class: "quiet", disabled: !!ui.busy, onclick: discardDraft }, tx("shell.discard")) : null,
        h("button", { class: "quiet icon", "data-history": "undo", title: tx("shell.undoCmdZ"), "aria-label": tx("ui.undo"), disabled: !!ui.busy || !session.hist?.past.length, onclick: () => stepHistory(false, true) }, icon("undo")),
        h("button", { class: "quiet icon", "data-history": "redo", title: tx("shell.redoCmdShiftZ"), "aria-label": tx("ui.redo"), disabled: !!ui.busy || !session.hist?.future.length, onclick: () => stepHistory(true, true) }, icon("redo")),
        h("button", { class: "quiet icon", title: tx("ui.showInFinder"), "aria-label": tx("ui.showInFinder"),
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
      toast(result.notified ? tx("shell.reviewSentBackToYourAgent") : tx("shell.thatReviewIsNoLongerWaiting"));
    } catch (err) { toast(err.message, true); }
  }

  async function toggleReference() {
    try {
      if (server.clip.reference_id) {
        await api("forget", { id: server.clip.reference_id });
        if (!shell.isConnected) return;
        server.clip.reference_id = null;
        toast(tx("shell.removedFromReferenceCuts"));
      } else {
        const r = await api("examples", { clip_id: server.clipId });
        if (!shell.isConnected) return;
        server.clip.reference_id = r.example.id;
        toast(tx("shell.savedAsAReferenceCutFor"));
      }
      if (ui.sideTab === "clip") studio.assistant.drawSide();
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
  }

  // Drawing a pane again keeps where it is scrolled to. For someone on the keyboard, what takes the place of the control
  // in use gets the focus. After a click it stays free, and Space plays the video.
  function keepPlace(pane, fill) {
    const root = el[pane], top = root.querySelector(".pane")?.scrollTop || 0, was = root.querySelector(":focus-visible");
    const name = (x) => x.dataset.editTrack || x.dataset.field || x.getAttribute("aria-label") || (x.closest("label") || x).textContent;
    const alike = () => [...root.querySelectorAll(was.localName)].filter((x) => name(x) === name(was));
    const place = was ? alike().indexOf(was) : -1;
    fill();
    const now = root.querySelector(".pane");
    if (now) now.scrollTop = top;
    if (!was || was.isConnected) return;
    const next = alike()[place] || alike().at(-1);
    next?.focus({ preventScroll: true });
    if (next && was.selectionStart != null) next.setSelectionRange(was.selectionStart, was.selectionEnd);
  }

  return {
    buildSideHead, drawAll, drawSideTabs, drawTabs, drawTop, hasScriptPane, keepPlace, scriptHasWords,
    tabs, toggleReference, updateStageNote,
  };
}
