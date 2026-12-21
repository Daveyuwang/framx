import { api, clock, h, icon, plural, toast } from "./api.js";
import { findingTargets } from "./draft.js";

export function createChecks(context, studio) {
  const { clearPreview, dirty, draft, draftPreview, seek, server, session, shell, ui, video } = context;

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
          studio.assistant.drawSide();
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
          studio.assistant.drawSide();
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
    if (!session.preview) return;
    const old = session.preview.issue;
    const same = (f) => f.title === old.title && f.at === old.at && (f.end ?? f.at) === (old.end ?? old.at);
    const match = check.findings.find(same) || (check.accepted || []).find(same);
    if (match) session.preview.issue = match;
    else { clearPreview(); video.pause(); }
  }

  async function refreshCheck(run) {
    const { id, version } = server.clip;
    if (run) {
      if (ui.busy || ui.checking === version) return;
      ui.checking = version; ui.checkError = null; studio.assistant.drawSide(); studio.shell.drawTabs();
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
        if (ui.sideTab === "checks") studio.assistant.drawSide();
        else studio.shell.drawSideTabs();
        studio.shell.drawTabs();
      }
    }
  }

  function loadPreview(clip) {
    ui.noteDialog?.close();
    studio.script.stopListening();
    draftPreview.reset();
    ui.frameKey = ui.frameImg = null;
    ui.clipFrames.clear();
    ui.camBox = "from";
    if (server.videoId !== clip.source_id || !server.source?.words) server.sentences = server.source = null;
    server.videoId = clip.source_id;
    studio.project.loadTranscript();
    clearPreview();
    ui.openFindings.clear();
    ui.selected = !studio.shell.hasScriptPane() && clip.clips.length ? 0 : null;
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
      if (session.preview?.issue === issue && !video.paused) { clearPreview(); video.pause(); }
      else playPreview(session.preview?.issue !== issue);
    } });
    const replayLabel = `Replay from ${clock(start)}: ${issue.title}`;
    const replay = h("button", { class: "small", title: replayLabel, "aria-label": replayLabel, onclick: () => {
      button.focus();
      playPreview(true);
    } }, icon("redo"));

    function updateControls() {
      const selected = session.preview?.issue === issue;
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
        session.preview = { issue, end, updateControls };
        updateControls();
      }
      const current = session.preview;
      try {
        await video.play();
        if (current === session.preview) updateControls();
      } catch (err) {
        if (current === session.preview) {
          if (fromStart) clearPreview();
          else updateControls();
          if (shell.isConnected && err.name !== "AbortError") toast(err.message, true);
        }
      }
    }
    if (session.preview?.issue === issue) session.preview.updateControls = updateControls;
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
        h("button", { class: "small", onclick: () => { ui.pane = "side"; ui.sideTab = "clip"; ui.prevSideTab = "clip"; studio.assistant.drawSide(); studio.shell.drawTabs(); studio.project.showChanges(); } },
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
            if (audioIndex !== undefined) studio.viewer.showSetting(`[data-audio="${audioIndex}"]`);
            else if (overlayIndex !== undefined) studio.viewer.showSetting(`[data-overlay="${overlayIndex}"]`);
            else studio.viewer.showPassage(index);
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
        h("button", { class: "primary", disabled: !!ui.busy || checking, onclick: () => studio.project.saveEdit(true) },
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
    if (shell.isConnected) { studio.assistant.drawSide(); studio.shell.drawTabs(); }
  }

  async function forgetAccepted(issue) {
    try {
      await api("forget", { id: issue.exception });
      toast("Forgotten. The problem is back on the list.");
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
    refreshCheck(false);
  }

  return { drawChanges, drawChecks, drawWindow, loadPreview, refreshCheck };
}
