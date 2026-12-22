import { tx } from "./i18n.js";
import { ACTIVE, AGENTS, api, clock, h, icon, md, mins, secs, toast } from "./api.js";
import { buildSaveBody, deriveTimeline } from "./draft.js";
import { SIDE_TABS } from "./editor-utils.js";
import { frameNote, locations, MAX_NOTES, noteList, noteRequest } from "./frame-notes.js";
import { copyForAgent, editPrompt } from "./handoff.js";

export function createAssistant(context, studio) {
  const {
    addNote, askNote, dirty, draft, el, firstReview, proposal, seek, server, shell, toggleViewer, ui, video,
  } = context;

  function drawSide() {
    ui.syncComposer = null;
    const tab = ui.sideTab;
    const oldHead = el.side.querySelector(":scope > .side-head");
    const focusedTab = oldHead && oldHead.contains(document.activeElement)
      ? document.activeElement.closest?.("[data-tab]")?.dataset.tab
      : null;
    const previous = oldHead?.querySelector('[aria-selected="true"], [aria-pressed="true"]')?.dataset.tab;
    const tabId = tab === "checks" ? "tab-checks" : (SIDE_TABS.find(([v]) => v === tab)?.[2] || "tab-assistant");
    studio.shell.keepScroll("side", () => {
      const pane = h("div", {
        class: previous && tab !== previous ? "pane panel-enter" : "pane",
        id: "side-panel",
        role: "tabpanel",
        "aria-labelledby": tabId,
      });
      el.side.replaceChildren(studio.shell.buildSideHead(), pane);
      if (tab === "assistant") { pane.classList.add("chat"); drawConvo(pane); el.side.append(askBox()); pane.scrollTop = pane.scrollHeight; }
      else if (tab === "clip") studio.inspector.drawSettings(pane);
      else studio.checks.drawChecks(pane);
    });
    if (focusedTab) el.side.querySelector(`:scope > .side-head [data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
    if (tab === "assistant") { const p = el.side.querySelector(".pane"); p.scrollTop = p.scrollHeight; }
  }

  function drawConvo(pane) {
    const name = AGENTS[server.agent] || tx("ui.agent");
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
            h("span", {}, h("span", { class: "what" }, p.frac < 1 ? tx("ui.indexingTheVideo") : tx("assistant.indexedTheVideo")),
              h("span", { class: "detail num" }, p.frac < 1 ? `${Math.round(p.frac * 100)}%, ${p.msg}` : p.msg)), h("span")))));
      } else if (item.type === "user") box.append(h("div", { class: "msg me" }, h("div", { class: "who" }, tx("assistant.you")), h("p", {}, item.text)));
      else if (item.type === "say") box.append(h("div", { class: `msg${item.error ? " err" : ""}` }, h("div", { class: "who" }, name), md(item.text)));
      else if (item.type === "steps") {
        box.append(h("div", { class: "msg" }, h("div", { class: "who" }, name), h("div", { class: "steps" }, item.ids.map((sid) => {
          const s = server.steps[sid];
          const mark = s.state === "running" ? h("span", { class: "spin" }) : h("span", { class: `mark ${s.state}` }, s.state === "done" ? icon("check") : null);
          const took = s.t - s.began;
          return h("div", { class: "step" }, mark,
            h("span", {}, h("span", { class: "what" }, (s.state === "running" && s.doing) || s.label || s.tool),
              s.tool === "check_video" && s.text ? h("details", { class: "step-report" },
                h("summary", {}, tx("assistant.checkReport")), h("p", {}, s.text)) : s.detail ? h("span", { class: "detail" }, s.detail) : null),
            h("time", {}, s.state !== "running" && took >= 0.5 ? secs(took) : ""));
        }))));
      } else if (item.type === "changes") {
        box.append(studio.checks.drawChanges(item.data, true));
      } else if (item.type === "done") {
        const model = server.model || server.run?.model;
        const effort = server.run?.effort;
        const finished = [tx("assistant.finishedIn", mins(item.secs || 0)), model && tx("assistant.on") + model,
          effort && effort !== "auto" && tx("assistant.with") + effort + tx("assistant.effort")].filter(Boolean).join(" ");
        box.append(h("div", { class: "status-line" }, item.ok ? h("span", { class: "dot ok" }) : h("span", { class: "dot bad" }),
          item.ok ? finished
            : (item.text === "Cancelled." ? tx("ui.cancelled") : tx("assistant.stopped", item.text))));
      }
    }
    asksBefore(Infinity);
    box.append(firstReview.node);
    pane.append(box);
  }

  function askLine(a) {
    return h("div", { class: "status-line", title: a.summary || null },
      h("span", { class: `dot${a.outcome === "accepted" ? " ok" : ""}` }),
      tx("assistant.youAskedForAnd", a.text, a.outcome === "accepted" ? tx("assistant.usedTheProposedEdit") : tx("assistant.keptYourDraft")));
  }

  function askAboutShot(i) {
    const row = draft()?.clips[i];
    if (!row || row.removed || ui.busy) return;
    if (server.run && ACTIVE.includes(server.run.status)) {
      toast(tx("assistant.waitForTheCurrentEditTo"));
      return;
    }
    studio.script.stopListening();
    studio.stage.pause();
    const segment = ui.timeline?.segs.find(s => s.draftIndex === i);
    if (segment) studio.viewer.seekPassage(segment);
    studio.clips.selectRow(i);
    ui.askShot = { version: server.clip.version, row };
    showComposer();
  }

  function showComposer() {
    if (shell.classList.contains("focus-view")) toggleViewer();
    ui.sideTab = ui.prevSideTab = "assistant";
    ui.pane = "side";
    drawSide();
    studio.shell.drawTabs();
    el.side.querySelector(".composer textarea")?.focus();
  }

  function noteProblem() {
    if (!ui.notes.length) return "";
    const c = server.clip;
    if (c?.changed || c?.replaced || c?.outside?.length || ui.notes.some(n => n.id !== c?.id || n.version !== c?.version)) {
      return tx("assistant.theSavedVideoChangedRemoveThese");
    }
    return dirty() ? tx("assistant.undoDraftChangesOrRemoveThe") : "";
  }

  function markFrame(index) {
    if (addNote.hidden || addNote.disabled || ui.noteDialog?.open) return;
    if (noteProblem()) { showComposer(); return; }
    if (index == null && ui.notes.length >= MAX_NOTES) {
      showComposer();
      toast(tx("assistant.sendOrRemoveANoteBefore"));
      return;
    }
    studio.stage.pause();
    studio.script.stopListening();
    studio.stage.cancel();
    const clip = server.clip;
    ui.noteDialog = frameNote(clip, video, el, () => server.clip === clip && !dirty() && !ui.busy, ui.notes[index], note => {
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
      label: tx("assistant.shotAt", index + 1, clock(s.t)),
      prompt: `Focus on video[${pos}] in the supplied timeline, starting around ${s.t.toFixed(3)} s.`,
    };
  }

  function askBox() {
    const working = server.run && ACTIVE.includes(server.run.status);
    if (working) {
      const what = server.run.status === "indexing" ? tx("assistant.framxIsIndexingTheVideo") : tx("assistant.isWorking", AGENTS[server.agent]);
      return h("div", { class: "pane-foot" }, h("div", { class: "ask-row" },
        h("span", { class: "status-line" }, h("span", { class: "spin" }), what),
        h("button", { class: "quiet", onclick: studio.project.cancel }, icon("stop"), tx("ui.cancel"))));
    }
    if (!server.clip && server.run?.status !== "waiting") return h("div");
    const clip = !!server.clip;
    const text = h("textarea", {
      placeholder: clip ? tx("assistant.askForFeedbackOrDescribeA") : tx("assistant.replyToTheAgent"),
      "aria-label": clip ? tx("assistant.askTheAssistant") : tx("assistant.replyLabel"),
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
      ? h("select", { class: "composer-agent", "aria-label": tx("ui.agent"), onchange: () => {
        ui.requestAgent = agent.value;
        disclose();
      } }, h("option", { value: "" }, tx("ui.checking")))
      : h("span", { class: "composer-agent" }, AGENTS[server.agent]);
    const canReview = () => ["claude", "codex"].includes(agent.value);
    const note = h("p", { class: "hint review-disclosure", id: "review-disclosure" });
    function disclose() {
      if (!agent.value) {
        note.replaceChildren(...(agent.disabled ? [tx("ui.checkingConnectedAgents")] : [
          tx("assistant.copyTheseInstructionsToYourChat"), h("a", { href: "#/settings/agents" }, tx("ui.connectAnAgent")), tx("assistant.toEditHere"),
        ]));
        return;
      }
      note.textContent = canReview()
        ? tx("assistant.getsYourTimelineVisualReviewsMay", AGENTS[agent.value])
        : tx("assistant.forAReviewOfSampledFrames");
    }
    const protect = ["mix", "picture"].map((track) => {
      const input = h("input", { type: "checkbox", checked: ui[track + "Lock"], onchange: () => {
        ui[track + "Lock"] = input.checked;
        update();
      } });
      return h("label", { class: "inline" }, input, track === "mix" ? tx("assistant.keepTheAudioMix") : tx("assistant.keepThePicture"));
    });
    const retained = h("label", { class: "inline" }, h("input", { type: "checkbox", checked: ui.retained,
      onchange: (e) => { ui.retained = e.target.checked; update(); } }), tx("assistant.allowTrimsAtEitherEnd"));
    const protectButton = h("button", { class: "quiet small protect-button", title: tx("assistant.protectPartsOfTheEdit"),
      "aria-label": tx("assistant.protectPartsOfTheEdit") }, icon("lock"), h("span", {}, tx("assistant.protect")));
    const protections = studio.clips.actionPopover("protections", tx("assistant.protectPartsOfTheEdit"), protectButton,
      h("h3", {}, tx("assistant.keepUnchanged")), protect, retained);
    const rulesLabel = h("p", { class: "hint" });
    let context = null;
    const attachment = h("button", { class: "shot-context quiet small", hidden: true,
      "aria-label": tx("assistant.removeShotContext"), title: tx("assistant.removeShotContext"), onclick: () => {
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
      "aria-label": tx("assistant.send"), title: tx("assistant.sendCmdEnter"),
    }, icon(clip ? "up" : "send"), clip ? null : tx("assistant.send"));
    function enableRequest() {
      const reason = noteProblem();
      const needShotText = ui.notes.length && context && !text.value.trim();
      attached.update(reason);
      const blocked = context === false || !!reason || !!needShotText;
      btn.disabled = blocked || (!text.value.trim() && !ui.notes.length) || !agent.value;
      const unavailable = server.clip.changed || server.clip.replaced || server.clip.outside?.length ? tx("assistant.thisFileHasExternalChanges")
        : dirty() ? tx("assistant.saveToCopyThisDraft") : needShotText ? tx("assistant.addAShotRequestOrRemove") : "";
      handoff.control.disabled = !!unavailable || blocked;
      handoff.sync();
      copyNote.textContent = reason ? "" : unavailable;
    }
    function update() {
      context = shotContext();
      attachment.hidden = context === null;
      attachment.replaceChildren(context?.label || tx("assistant.shotChangedSelectItAgain"), icon("x"));
      attachment.classList.toggle("expired", context === false);
      if (clip) enableRequest();
      const names = [ui.mixLock && tx("assistant.audioMix"), ui.pictureLock && tx("assistant.picture")].filter(Boolean);
      retained.hidden = rulesLabel.hidden = !names.length;
      rulesLabel.textContent = names.length ? tx("assistant.keep") + names.join(tx("assistant.and")) + (ui.retained ? tx("assistant.afterTrims") : "") : "";
      protectButton.classList.toggle("active", !!names.length);
      if (protections.matches(":popover-open")) studio.clips.placePop(protectButton, protections);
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
        if (dirty() && !studio.layers.validLayers()) return;
        studio.stage.pause();
        studio.script.stopListening();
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
        if (shell.isConnected) await studio.project.attachRun(id);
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

  return { askAboutShot, askLine, drawSide, markFrame };
}
