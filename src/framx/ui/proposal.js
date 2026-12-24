import { tx } from "./i18n.js";
import { api, h, icon } from "./api.js";
import { describeFrameMove } from "./draft.js";
import { counterpart, frameViewer, movieURL, savedNotes } from "./compare.js";

// A repair has its own player. Retire the previous attempt only after the new one can play.
export function createProposal(shell, onAccept, onDiscard) {
  const title = h("h2", { id: "proposal-title" }, tx("proposal.proposedEdit"));
  const status = h("p", { class: "proposal-summary", role: "status" });
  const close = h("button", { onclick: () => dismiss(true) }, tx("ui.cancel"));
  const use = h("button", { class: "primary", hidden: true, onclick: accept }, tx("proposal.useThisCut"));
  const dialog = h("dialog", { class: "draft-preview proposed", "aria-labelledby": title.id },
    h("header", {}, title, h("div", { class: "decision" }, close, use)), status);
  shell.append(dialog);
  let active = null;
  let destroyed = false;

  function release(job, rejected = false) {
    job.events?.close();
    job.frames?.close();
    job.panel?.remove();
    if (job.player) {
      job.player.pause();
      job.player.removeAttribute("src");
      job.player.load();
    }
    if (!job.id || job.accepted) return;
    fetch(`/api/proposals/${job.id}/discard`, {
      method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ superseded: !rejected }),
    }).then((r) => r.json())
      .then((r) => { if (r.ask && shell.isConnected && !destroyed) onDiscard(r.ask); })
      .catch(() => {});
  }

  function dismiss(rejected = false) {
    if (!active || active.accepting) return;
    const job = active;
    active = null;
    release(job, rejected && job.ready);
    if (job.previous) release(job.previous);
    dialog.classList.remove("delivered");
    if (dialog.open) dialog.close();
  }
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); dismiss(); });
  const leave = () => dismiss();
  addEventListener("pagehide", leave);

  function actions(job) {
    close.textContent = job.delivered ? tx("ui.close") : job.draft ? tx("proposal.keepMyDraft") : tx("proposal.keepOriginal");
    use.hidden = !!job.delivered || !job.ready;
    use.disabled = !job.allowed || !!job.accepting;
    use.textContent = job.accepting ? tx("proposal.saving") : tx("proposal.useThisCut");
    close.disabled = !!job.accepting;
    if (job.panel) job.panel.disabled = job.accepting;
  }

  async function accept() {
    const job = active;
    if (!job?.ready || job.accepting || !job.allowed) return;
    job.accepting = true;
    actions(job);
    try {
      const result = await api(`proposals/${job.id}/accept`, {});
      job.accepted = true;
      job.accepting = false;
      dismiss();
      if (shell.isConnected && !destroyed) onAccept(result, job.firstCut);
    } catch (err) {
      job.accepting = false;
      if (destroyed) { dismiss(); return; }
      status.textContent = err.message;
      actions(job);
    }
  }

  function failed(job, message) {
    if (active !== job) return;
    status.textContent = message;
    active = job.previous || { draft: job.draft };
    release(job);
    if (active.panel) active.panel.hidden = false;
    actions(active);
    if (!active.ready) close.textContent = tx("ui.close");
  }

  function review(job, result) {
    const { changes, rules, alignment, highlights = [] } = result;
    const finding = result.self_review;
    title.textContent = job.delivered ? tx("ui.compareVersions") : finding ? tx("proposal.visualReview") : tx("proposal.proposedEdit");
    let queue = result.queue, pairing = false;
    job.allowed = !job.delivered && ["pass", "not_requested"].includes(result.verification);
    const player = job.player = h("video", { controls: true, playsinline: true });
    const before = h("button", { onclick: () => switchSide(true) }, tx("ui.before"));
    const after = h("button", { onclick: () => switchSide(false) }, tx("ui.after"));
    const prev = h("button", { onclick: () => select(index - 1) }, tx("proposal.previous"));
    const next = h("button", { onclick: () => select(index + 1) }, tx("proposal.next"));
    const whole = h("button", { onclick: () => select(full ? index : -1) }, tx("proposal.fullVideo"));
    const paired = h("button", { class: "ab", hidden: !highlights.length, title: tx("proposal.playBeforeAndAfterEachHighlight"),
      onclick: () => {
        if (pairing) { pairMode(false); player.pause(); return; }
        queue = highlights;
        select(0, true);
      } }, icon("play"), tx("proposal.playAB"));
    function pairMode(on) {
      pairing = on;
      paired.replaceChildren(icon(on ? "stop" : "play"), on ? tx("proposal.stopAB") : tx("proposal.playAB"));
    }
    const topics = h("div", { class: "topics", "aria-label": tx("proposal.reviewHighlights"), role: "group", hidden: !highlights.length || !!finding },
      highlights.map((cue, i) => h("button", {
        title: tx("ui.toS", cue.label, cue.after_s[0].toFixed(2), cue.after_s[1].toFixed(2)),
        onclick: () => { queue = highlights; select(i); },
      }, icon(cue.track === "mix" ? "music" : "film"), cue.label)));
    const all = h("button", { hidden: true, onclick: () => {
      queue = result.queue;
      select(0);
    } }, tx("proposal.allChanges"));
    const info = h("p", { class: "num comparison-time", "aria-live": "polite" });
    const text = h("textarea", { rows: 2, placeholder: tx("proposal.whatShouldTheAgentFix"), "aria-label": tx("proposal.repairRequest") });
    const repair = h("button", { onclick: () => {
      if (!text.value.trim()) { text.focus(); return; }
      if (active === job && job.ready && !job.accepting) {
        start(`proposals/${job.id}/repair`, { text: text.value.trim() }, job);
      }
    } }, tx("proposal.tryRepair"));
    const reasons = rules.map((r) => h("p", { class: r.state === "pass" ? "muted" : "blocked" },
      r.state === "unknown" ? tx("ui.unverified") : "", r.reason));
    function inspectFrame(original) {
      const at = original ? finding.at : finding.checked_at;
      const label = original ? tx("ui.original") : tx("proposal.result");
      return h("button", { class: "num small", title: original ? tx("proposal.inspectTheOriginalFrame") : tx("proposal.inspectTheReviewedFrame"),
        onclick: () => {
          pairMode(false);
          full = true;
          play(original, at, true);
        } }, icon("film"), label + " " + at.toFixed(2) + "s");
    }
    if (job.delivered) job.frames = frameViewer(result, {
      current: () => ({ before: oldSide, at: player.currentTime }),
      enter: () => {
        player.pause();
        pairMode(false);
        job.panel.classList.add("inspecting");
      },
      leave: (a, b) => {
        job.panel.classList.remove("inspecting");
        full = true;
        play(oldSide, oldSide ? a : b, true);
      },
    });
    job.panel = h("fieldset", { hidden: true },
      finding ? h("div", { class: "review-evidence" }, h("p", {}, finding.evidence),
        h("div", { class: "compare-row" }, inspectFrame(true), inspectFrame(false))) : null,
      job.delivered ? savedNotes(result) : reasons,
      !alignment.length ? h("p", { class: "blocked" }, tx("proposal.noCommonClockReviewBothFull")) : null,
      h("div", { class: "compare-row controls" }, h("div", { class: "seg" }, before, after), paired, all, whole, job.frames?.button),
      job.frames?.panel, player,
      h("div", { class: "compare-row navigation" }, prev, info, next),
      topics,
      job.delivered ? null : finding ? h("p", { class: "hint" }, tx("proposal.durationAndAudioMatchWatchBoth"))
        : h("details", {}, h("summary", {}, tx("proposal.requestARepair")), text, repair),
      job.preference ? preferencePanel(job, job.preference) : null);
    dialog.append(job.panel);
    let index = 0, full = false, oldSide = false, stop;
    function select(i, pair = false) {
      pairMode(pair);
      full = i < 0 || !!queue[0].full;
      if (i >= 0) index = i;
      const removed = !full && changes.some((c) => queue[index].ids.includes(c.id) && !c.after_s);
      const measured = job.delivered && !pair && !full
        ? changes.find(c => queue[index].ids.includes(c.id) && c.track === "picture" && c.after_s) : null;
      const at = measured ? (measured.after_s[0] + measured.after_s[1]) / 2 : undefined;
      play(pair || removed, removed ? undefined : at, job.delivered && !pair);
    }
    function switchSide(old) {
      pairMode(false);
      if (old === oldSide) return;
      play(old, counterpart(alignment, player.currentTime, oldSide), job.delivered && player.paused);
    }
    function play(old, seek, inspect = false) {
      oldSide = old;
      const w = queue[index];
      const [start, end] = full ? [0, (old ? result.base : result.candidate).duration_s]
        : old ? w.before_s : w.after_s;
      const at = seek >= start && seek < end - (inspect ? 0 : 0.1) ? seek : start;
      stop = full ? Infinity : end;
      before.setAttribute("aria-pressed", String(old));
      after.setAttribute("aria-pressed", String(!old));
      prev.hidden = next.hidden = full || queue.length === 1;
      prev.disabled = index === 0;
      next.disabled = index === queue.length - 1;
      all.hidden = queue !== highlights;
      Array.from(topics.children).forEach((button, i) =>
        button.setAttribute("aria-pressed", String(!full && queue === highlights && index === i)));
      whole.hidden = !!queue[0].full;
      whole.textContent = full ? tx("proposal.backToChanges") : tx("proposal.fullVideo");
      const kinds = changes.filter((c) => w.ids.includes(c.id)).map((c) => {
        if (c.kind === "delete") return c.track === "mix" ? tx("proposal.audioRemoved") : tx("proposal.removedFromOriginal");
        if (c.kind === "insert") return c.track === "mix" ? tx("proposal.audioAdded") : job.delivered ? tx("proposal.addedToEdit") : tx("proposal.addedToProposal");
        const value = c.offset_s != null ? " " + Math.round(c.offset_s * 1000) + tx("proposal.ms")
          : Math.abs(c.gain_db) >= 0.05 ? " " + c.gain_db.toFixed(1) + " dB" : "";
        const labels = { replace: tx("proposal.changed"), shift: tx("proposal.shifted"), mute: tx("proposal.muted"),
          resize: tx("proposal.resized"), level: tx("proposal.level"), black: tx("proposal.wentBlack"), detail_loss: tx("proposal.lostDetail") };
        return (c.track === "mix" ? tx("ui.audio") : tx("compare.picture")) + " " + (labels[c.kind] || c.kind) + value;
      });
      const unique = [...new Set(kinds)];
      const reviewed = finding?.move === "frame" || finding?.move === "camera"
        ? describeFrameMove(finding)
        : { time: tx("proposal.titleTiming"), place: tx("proposal.titlePosition"), swap: tx("proposal.shotOrder"),
          pace: tx("proposal.cutTiming"), fit: tx("proposal.showFullPicture") }[finding?.move];
      const topic = reviewed || w.label || (unique.length > 3 ? w.ids.length + tx("proposal.changes") : unique.join(", "));
      const label = full ? tx("proposal.fullReview") : queue.length === 1 ? topic : (index + 1) + tx("ui.of") + queue.length + ", " + topic;
      info.replaceChildren(h("span", {}, label), h("span", {}, (full ? "" : tx("ui.previewPrefix")) +
        start.toFixed(2) + tx("ui.to") + end.toFixed(2) + tx("ui.secondsSuffix")));
      player.setAttribute("aria-label", old ? tx("proposal.originalVideo") : job.delivered ? tx("ui.savedVideo") : tx("proposal.proposedVideo"));
      player.pause();
      player.onloadedmetadata = () => {
        if (active !== job || job.panel.classList.contains("inspecting")) return;
        player.currentTime = at;
        if (!inspect) player.play().catch(() => {});
      };
      player.src = job.delivered ? movieURL(old ? result.base : result.candidate)
        : `/api/proposals/${job.id}/${old ? "before" : "video"}`;
    }
    function advance() {
      if (active !== job || player.seeking || stop === Infinity) return;
      stop = Infinity; // Native play and seek can continue beyond a single excerpt.
      player.pause();
      if (!pairing) return;
      if (oldSide) play(false);
      else if (index + 1 < queue.length) select(index + 1, true);
      else pairMode(false);
    }
    player.ontimeupdate = () => { if (player.currentTime >= stop) advance(); };
    player.onended = () => { if (player.ended) advance(); };
    // Native timeupdate can be a quarter second late. Stop at a frame boundary during playback.
    let frame;
    function checkFrame() {
      if (player.paused || active !== job || stop === Infinity) return;
      if (player.currentTime >= stop) advance();
      else frame = player.requestVideoFrameCallback(checkFrame);
    }
    if (player.requestVideoFrameCallback) {
      player.onplaying = () => {
        if (frame != null) player.cancelVideoFrameCallback(frame);
        frame = player.requestVideoFrameCallback(checkFrame);
      };
    }
    player.onloadeddata = () => {
      if (active !== job || job.ready) return;
      job.ready = true;
      job.panel.hidden = false;
      actions(job);
      (oldSide ? after : before).focus({ preventScroll: true });
      if (job.previous) release(job.previous);
      job.previous = null;
    };
    player.onerror = () => failed(job, job.delivered ? tx("proposal.canTPlayTheseFilesReopen")
      : tx("proposal.thisBrowserCouldNotPlayThe"));
    select(0);
  }

  function preferencePanel(job, { text, purpose }) {
    const save = h("button", { onclick: async () => {
      save.disabled = true;
      try {
        await api("rules", { text, purpose });
        if (active === job) panel.replaceChildren(h("p", { role: "status" }, tx("proposal.preferenceSaved")));
      } catch (err) {
        if (active === job) { status.textContent = err.message; save.disabled = false; }
      }
    } }, tx("proposal.keepPreference"));
    const panel = h("fieldset", { class: "preference" }, h("div", {}, h("p", {}, text),
      h("p", { class: "muted small" }, purpose || tx("ui.allPurposes"))), save);
    return panel;
  }

  async function finish(job, message) {
    job.events.close();
    if (!message.ok || job.at === undefined) {
      failed(job, message.text);
      if (message.ok && job.preference && !job.previous) {
        active.panel = preferencePanel(active, job.preference);
        dialog.append(active.panel);
      }
      return;
    }
    try {
      const result = await api(`proposals/${job.id}/comparison`);
      if (active !== job) return;
      status.textContent = message.text;
      review(job, result);
    } catch (err) { failed(job, err.message); }
  }

  async function start(path, body, previous, existing) {
    const job = active = { previous, draft: previous?.draft ?? !!body.draft, firstCut: !!existing };
    if (previous) {
      previous.player.pause();
      previous.panel.hidden = true;
    }
    use.hidden = true;
    close.disabled = false;
    close.textContent = tx("ui.cancel");
    title.textContent = existing ? tx("proposal.visualReview") : previous ? tx("proposal.proposedEdit") : tx("ui.assistant");
    status.textContent = previous ? tx("proposal.checkingARepair") : existing ? tx("proposal.loadingComparison") : tx("proposal.readingYourRequest");
    if (!dialog.open) dialog.showModal();
    close.focus();
    try {
      const r = existing ? { id: existing } : await api(path, body);
      job.id = r.id;
      if (active !== job) { release(job); return; }
      job.events = new EventSource(`/api/runs/${r.id}/events`);
      job.events.onmessage = (e) => {
        if (active !== job) return;
        const ev = JSON.parse(e.data);
        if (ev.kind === "step" && ev.state === "running") {
          if (ev.id === "self-review") title.textContent = tx("proposal.visualReview");
          status.textContent = ev.doing || ev.label;
        }
        if (ev.kind === "proposal") job.at = ev.at;
        if (ev.kind === "preference") job.preference = ev;
        if (ev.kind === "done") finish(job, ev);
      };
      job.events.onerror = async () => {
        try { await api(`runs/${r.id}`); }
        catch (err) {
          if (active === job && navigator.onLine) failed(job, err.message);
        }
      };
    } catch (err) { failed(job, err.message); }
  }
  function open(clipId, request) {
    if (!active) return start(`clips/${clipId}/ask`, request);
  }
  function cleanup() {
    destroyed = true;
    removeEventListener("pagehide", leave);
    dismiss();
  }
  function compare(id) {
    if (!active) return start(null, {}, null, id);
  }
  async function saved(clip) {
    if (active) return;
    const job = active = { delivered: true };
    dialog.classList.add("delivered");
    actions(job);
    title.textContent = tx("ui.compareVersions");
    status.textContent = tx("proposal.checkingBothFiles");
    dialog.showModal();
    close.focus();
    try {
      const result = await api(`clips/${clip.id}/comparison?version=${clip.version}`);
      if (active !== job) return;
      status.replaceChildren(h("a", {href:"#/clip/"+result.base.id,title:tx("proposal.openThePreviousVersion"),
        onclick: () => dismiss()},result.base.name), " → ", result.candidate.name);
      review(job, result);
    } catch (err) { failed(job, err.message); }
  }
  return { open, compare, saved, dialog, cleanup, accepting: () => !!active?.accepting };
}

// Completing the first render never steals focus. Reconnect to its one review on reload.
export function firstCutReview(canCompare, open) {
  const node = h("section", { class: "msg first-cut-review", hidden: true, "aria-label": tx("proposal.firstCutReview") });
  const title = h("div", { class: "who" }, icon("search"), tx("proposal.visualReview"));
  const status = h("p", { role: "status" });
  const compare = h("button", { class: "small", hidden: true, onclick: () => {
    if (!ready || !canCompare(job)) return;
    node.hidden = true;
    open(job.id);
  } }, icon("film"), tx("proposal.compareCuts"));
  const cancel = h("button", { class: "quiet small", onclick: async () => {
    const previous = job;
    cancel.disabled = true;
    try {
      await api(`proposals/${previous.id}/discard`, {});
      if (job === previous) {
        close();
        node.hidden = true;
      }
    } catch (err) {
      if (job === previous) {
        cancel.disabled = false;
        status.textContent = err.message;
      }
    }
  } }, tx("proposal.stopReview"));
  node.append(title, status, h("div", { class: "inline" }, compare, cancel));
  let job, stream, ready = false;

  function close() {
    stream?.close();
    stream = null;
  }
  function refresh() {
    if (!ready) return;
    compare.disabled = !canCompare(job);
    status.textContent = compare.disabled ? tx("proposal.thisSuggestionAppliesOnlyToThe") : job.summary;
  }
  function watch(event) {
    if (job && job.id === event.id) return;
    close();
    job = { ...event };
    ready = false;
    node.hidden = cancel.hidden = false;
    compare.hidden = true;
    cancel.disabled = false;
    cancel.textContent = tx("proposal.stopReview");
    if (event.skipped) {
      cancel.hidden = true;
      status.textContent = tx("proposal.theFirstCutCouldNotBe");
      return;
    }
    status.textContent = tx("proposal.checkingYourFirstCut");
    const events = stream = new EventSource(`/api/runs/${job.id}/events`);
    events.onmessage = ({ data }) => {
      if (stream !== events) return;
      const ev = JSON.parse(data);
      if (ev.kind === "proposal") job.hasEdit = true;
      if (ev.kind === "step" && ev.state === "running" && ev.doing) status.textContent = ev.doing;
      if (ev.kind !== "done") return;
      close();
      if (ev.ok && job.hasEdit) {
        job.summary = ev.text;
        ready = true;
        compare.hidden = false;
        cancel.textContent = tx("proposal.keepOriginal");
        refresh();
      } else {
        status.textContent = ev.text;
        cancel.hidden = true;
      }
    };
    events.onerror = async () => {
      if (stream !== events || !navigator.onLine) return;
      try { await api(`runs/${event.id}`); }
      catch {
        if (stream === events && navigator.onLine) {
          close();
          node.hidden = true;
        }
      }
    };
  }
  return { node, watch, refresh, close };
}
