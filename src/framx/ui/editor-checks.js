import { tx } from "./i18n.js";
import { api, clock, facts, h, icon, plural, toast } from "./api.js";
import { findingTargets, inFrame } from "./draft.js";
import { clipsFor, editLines, preference } from "./edit-list.js";
import { problem } from "./problems.js";

// What each box after a save keeps.
const KEEPS = {
  defaults: preference,
  glossary: (p) => tx("checks.spellThisWay", p.term),
  rules: (p) => tx("checks.yourNote", p.text),
  examples: (p) => (p.example_kind === "cut" ? tx("inspector.useAsReferenceCut")
    : p.instruction ? tx("checks.thisRevisionAsAnExample", p.instruction) : tx("checks.whatYouChangedAsAnExample")),
};

export function createChecks(context, studio) {
  const { clearPreview, dirty, draft, draftPreview, goTo, server, session, shell, ui, video } = context;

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
    const keepList = h("div", { class: "keep" }, props.map((p, i) => h("label", {}, boxes[i], h("span", {}, KEEPS[p.kind](p)))));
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
          toast(k.kept.length ? tx("checks.keptForNextTime", plural(k.kept.length, tx("checks.preference"))) : tx("checks.nothingNewToKeep"));
        } catch (err) { if (shell.isConnected) toast(err.message, true); }
      },
    }, tx("checks.keepSelected"));
    const problems = r.problems || [];
    return h("div", { class: `changes panel card-pad${inline ? " inline-changes" : ""}`, style: inline ? undefined : { marginTop: "16px" } },
      h("h3", { tabindex: -1 }, tx("checks.whatChanged")),
      r.instruction && !c ? h("p", { class: "muted small" }, tx("checks.fromYourRequest", r.instruction)) : null,
      r.changes?.length || r.total_edits ? editLines(r) : h("p", { class: "muted" }, tx("checks.nothingChanged")),
      c ? h("p", { class: "muted small num" }, tx("checks.editCostOfSpeech", c.total, plural(c.words, tx("checks.word")), plural(c.settings, tx("checks.setting")), plural(c.spellings, tx("checks.captionWord")), c.clips ? `, ${plural(c.clips, tx("checks.timelineChange"))}` : "")) : null,
      problems.length ? h("ul", { class: "report" }, problems.map((x) => h("li", { style: { color: "var(--red)" } },
        typeof x === "string" ? x : facts([problem(x).title, x.at != null && h("span", { class: "num" }, clock(x.at))])))) : null,
      props.length ? [h("h3", {}, tx("checks.rememberForNextTime")),
        h("p", { class: "hint facts" }, facts([tx("checks.appliesTo"), clipsFor(r.group ?? props.at(-1).purpose)])), keepList, keepBtn] : null,
      ask ? drawAsk(r, ask) : null,
      r.answered ? h("p", { class: "small" }, tx("checks.keptFor", clipsFor(r.answered.group), [r.answered.text && `“${r.answered.text}”`, r.answered.seconds && tx("checks.aboutS", r.answered.seconds)].filter(Boolean).join(", "))) : null,
      r.kept !== undefined || r.answered ? h("p", { class: "small" }, h("a", { href: "#/remembers" }, tx("checks.seeWhatFramxRemembers"))) : null);
  }

  function drawAsk(r, q) {
    const about = clipsFor(q.group), question = q.content ? tx("checks.whatShouldTheyKeep", about) : tx("checks.howLongShouldTheyBe", about);
    let pickedId = null;
    const ready = () => { send.disabled = !(text?.value.trim() || +secInput?.value > 0); };
    const text = q.content ? h("textarea", {
      rows: 2, placeholder: tx("checks.forExampleKeepTheMainArgument"),
      "aria-label": question, oninput: ready,
    }) : null;
    const secInput = q.length ? h("input", {
      type: "number", min: 1, step: 1, placeholder: q.kept ? String(Math.round(q.kept)) : "",
      oninput: ready, "aria-label": tx("ui.lengthOfSeconds", about),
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
          toast(tx("checks.keptLaterClipsForThisPurpose"));
        } catch (err) { if (shell.isConnected) toast(err.message, true); send.disabled = false; }
      },
    }, tx("checks.rememberThis"));
    const guesses = q.guesses.length ? h("div", { class: "guesses" }, h("p", { class: "hint" }, tx("checks.theAgentSReadingOfYour")),
      q.guesses.map((g) => h("button", {
        type: "button", class: "quiet small guess",
        onclick: () => { pickedId = g.id; text.value = g.text; ready(); text.focus(); },
      }, g.text))) : null;
    const length = secInput ? h("label", { class: "check num" }, q.content ? tx("checks.lengthAbout") : tx("checks.about"), secInput, tx("checks.seconds")) : null;
    ready();
    return h("div", { class: "ask" }, h("h3", {}, question),
      h("p", { class: "hint" }, q.content
        ? tx("checks.oneAnswerInYourWordsTeaches")
        : tx("checks.framxLearnsTheLengthFromThe")),
      q.kept ? h("p", { class: "hint num" }, tx("checks.yourKeptClipsRunAboutS", Math.round(q.kept))) : null,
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
        toast(tx("checks.theVideoHasChangedReopenThe"), true);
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

  let opened = null;
  function loadPreview(clip) {
    // Another version of the same clip opens where the last one stood.
    const at = clip.id === opened ? Math.min(inFrame(studio.stage.time(), clip.fps), clip.duration) : 0;
    opened = clip.id;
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
    video.poster = `/api/clips/${clip.id}/thumb?t=${at}&v=${clip.version}`;
    video.src = `/api/clips/${clip.id}/video?v=${clip.version}`;
    if (at) video.currentTime = at;
  }

  function issueControls(issue) {
    if (issue.at == null) return null;
    const at = Math.min(issue.at, server.clip.duration);
    const start = Math.max(0, at - 1.5);
    const end = Math.min(server.clip.duration, start + 8, (issue.end ?? at) + 1.5);
    const range = tx("ui.range", clock(start), clock(end)), { title } = problem(issue);
    const button = h("button", { class: "small", onclick: () => {
      if (session.preview?.issue === issue && !video.paused) { clearPreview(); video.pause(); }
      else playPreview(session.preview?.issue !== issue);
    } });
    const replayLabel = tx("checks.replayFrom", clock(start), title);
    const replay = h("button", { class: "small", title: replayLabel, "aria-label": replayLabel, onclick: () => {
      button.focus();
      playPreview(true);
    } }, icon("redo"));

    function updateControls() {
      const selected = session.preview?.issue === issue;
      const paused = selected && video.paused;
      const action = paused ? tx("checks.resumePreview") : selected ? tx("checks.stopPreview") : tx("checks.preview", range);
      button.title = `${action}: ${title}`;
      button.setAttribute("aria-label", button.title);
      button.replaceChildren(icon(selected && !paused ? "stop" : "play"));
      if (paused) button.append(tx("ui.resume"));
      replay.hidden = !paused;
    }
    async function playPreview(fromStart) {
      if (fromStart) {
        goTo(start);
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
      h("button", { class: "small num", "aria-label": tx("checks.goTo", clock(at), title), onclick: () => goTo(at) }, clock(at)), button, replay);
  }

  // The user reads what to do, then the agent's own text with the measurements and paths behind it.
  function explained(issue) {
    const { title, help } = problem(issue), detail = h("span", { lang: "en" }, issue.detail);
    return [h("summary", {}, title), help ? h("p", { class: "small" }, help) : null,
      h("p", { class: "muted small" }, help ? [tx("checks.forYourAgent"), detail] : detail)];
  }

  function drawChecks(pane) {
    if (!server.clip) { pane.append(h("p", { class: "muted small" }, tx("checks.checksAreAvailableAfterRendering"))); return; }
    const check = server.clip.check;
    const checking = ui.checking === server.clip.version;
    const form = h("div", { class: "form checks" });
    pane.append(form);
    // Save and check opens this tab, so point to the remember choices that the save left in Settings.
    if (ui.changesFirst && server.changes?.proposals?.length && !dirty()) {
      form.append(h("div", { class: "notice" }, h("span", {}, tx("checks.framxCanRememberSomethingFromThis")),
        h("button", { class: "small", onclick: () => { ui.pane = "side"; ui.sideTab = "clip"; ui.prevSideTab = "clip"; studio.assistant.drawSide(); studio.shell.drawTabs(); studio.project.showChanges(); } },
          tx("checks.chooseWhatToKeep"))));
    }
    if (check) {
      const n = check.findings.length, accepted = check.accepted || [];
      form.append(h("h2", { class: "status-line" }, h("span", { class: `dot ${n ? "warn" : "ok"}` }),
        n ? tx("ui.toReview", plural(n, tx("ui.issue"))) : accepted.length ? tx("checks.checksPassedAccepted", plural(accepted.length, tx("checks.problem"))) : tx("ui.checksPassed")));
      // A report from an earlier framx has the notice only in the agent's words.
      if (check.notice) form.append(h("p", { class: "notice" }, check.unheard == null ? check.notice
        : check.unheard ? tx("checks.captionsNotSettled", plural(check.unheard, tx("checks.captionLine"))) : tx("checks.noSpeechToCheck")));
      const ordered = [...check.findings].sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity));
      for (const issue of ordered) {
        const key = JSON.stringify([issue.detail, issue.at, issue.end]);
        const links = findingTargets(server.clip, draft(), issue).map(({ index, audioIndex, overlayIndex, t }) => {
          const label = audioIndex !== undefined ? tx("checks.showAudioTrack", audioIndex + 1)
            : overlayIndex !== undefined ? tx("checks.showOverlay", overlayIndex + 1)
            : index === -1 ? tx("checks.showEndCard") : tx("ui.showClip", index + 1);
          return h("button", { class: "small", onclick: () => {
            video.pause();
            if (Number.isFinite(t)) goTo(t);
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
        } }, explained(issue),
          links.length ? h("div", { class: "finding-clips" }, links) : null,
          !issue.asked && issue.scopes?.length ? h("div", { class: "finding-clips" },
            h("span", { class: "small muted" }, tx("checks.orLeaveItAsItIs")), acceptButtons(issue, check)) : null);
        form.append(h("div", { class: "check-issue" },
          details, issueControls(issue)));
        // The agent may only ask; its reason sits next to the preview, labelled as the agent's.
        if (issue.asked) form.append(h("div", { class: "notice" }, h("div", {},
          h("p", {}, h("b", {}, tx("checks.theAgentAsksYouToAccept")), tx("checks.itsReason", issue.asked.why)),
          issue.asked.state === "declined" ? h("p", { class: "small muted" }, tx("checks.youDeclinedYouCanStillAccept")) : null,
          h("div", { class: "finding-clips" }, acceptButtons(issue, check),
            issue.asked.state === "asked" ? h("button", { class: "small", onclick: () => decide(issue, "decline") }, tx("checks.decline")) : null))));
      }
      if (accepted.length) form.append(h("h3", {}, tx("checks.acceptedByYou")));
      for (const issue of accepted) {
        const how = issue.scope === "purpose" ? tx("checks.forClipsLike", issue.like) : tx("checks.forThisClip");
        form.append(h("div", { class: "check-issue" },
          h("details", {}, explained(issue)), issueControls(issue)),
        h("div", { class: "finding-clips" },
          h("span", { class: "small muted" }, tx("checks.acceptedOnTheCheckListsIt", how, issue.decided.time)),
          h("button", { class: "small", onclick: () => forgetAccepted(issue) }, tx("ui.forget"))));
      }
      form.append(h("details", {}, h("summary", {}, tx("checks.measurements")),
        h("ul", { class: "report muted", lang: "en" }, check.measurements.map((line) => h("li", {}, line))),
        check.note ? h("p", { class: "small muted", lang: "en" }, check.note) : null));
    } else {
      form.append(h("h2", {}, tx("checks.thisRenderHasnTBeenChecked")));
    }
    if (ui.checkError?.version === server.clip.version) form.append(h("p", { class: "notice error", role: "alert" }, ui.checkError.message));
    if (dirty()) {
      form.append(h("p", { class: "small muted" }, tx("checks.checksApplyToTheSavedVideo")),
        h("button", { class: "primary", disabled: !!ui.busy || checking, onclick: () => studio.project.saveEdit(true) },
          ui.busy || tx("checks.saveAndCheck")));
    } else {
      form.append(h("button", { disabled: checking || !!ui.busy, onclick: () => refreshCheck(true) },
        checking ? h("span", { class: "spin" }) : null, checking ? tx("ui.checking") : check ? tx("ui.checkAgain") : tx("checks.checkTheClip")));
    }
  }

  function acceptButtons(issue, check) {
    return [
      issue.scopes?.includes("clip") ? h("button", { class: "small", onclick: () => decide(issue, "accept", "clip") }, tx("checks.acceptForThisClip")) : null,
      issue.scopes?.includes("purpose") ? h("button", {
        class: "small", title: tx("checks.laterClipsWhosePurposeIsLike", check.purpose),
        onclick: () => decide(issue, "accept", "purpose"),
      }, tx("checks.acceptForClipsLikeThis")) : null,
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
      toast(action === "decline" ? tx("checks.declinedTheProblemStays") : tx("checks.acceptedTheCheckListsItAs"));
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
    if (shell.isConnected) { studio.assistant.drawSide(); studio.shell.drawTabs(); }
  }

  async function forgetAccepted(issue) {
    try {
      await api("forget", { id: issue.exception });
      toast(tx("checks.forgottenTheProblemIsBackOn"));
    } catch (err) { if (shell.isConnected) toast(err.message, true); }
    refreshCheck(false);
  }

  return { drawChanges, drawChecks, drawWindow, loadPreview, refreshCheck };
}
