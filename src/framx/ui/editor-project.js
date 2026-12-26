import { tx } from "./i18n.js";
import { ACTIVE, api, go, h, icon, plural, toast, when } from "./api.js";
import { buildSaveBody } from "./draft.js";

export function createProject(context, studio) {
  const { calm, dirty, draft, el, firstReview, isCurrent, keeper, kind, server, shell, tellTabs, ui } = context;
  let clipSeq = 0, retrying = false;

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
        server.progress = { frac: 1, msg: ev.speech === false ? tx("project.notTranscribed", plural(ev.shots, tx("project.shot"))) : plural(ev.sentences, tx("ui.sentence")) };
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
        if (live && ev.tool === "check_video" && ev.state === "done" && server.clip) studio.checks.refreshCheck(false);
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
        if (live && (dirty() || ui.busy)) {
          ui.newer = dirty() && ev.id === server.clipId;
          break;
        }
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
        else if (live && ev.ok) toast(server.candidates.length > 1 ? tx("project.clipsAreReadyForReview", server.candidates.length)
          : server.clipId ? tx("project.theClipIsReadyForReview") : tx("project.theAgentFinished"));
        break;
    }
    if (live) { studio.assistant.drawSide(); studio.script.drawScript(); studio.viewer.drawStage(); studio.viewer.drawTimeline(); studio.shell.drawTop(); studio.shell.drawTabs(); }
  }

  function noteCandidate(ev) {
    if (!server.candidates.some((x) => x.id === ev.id)) server.candidates.push({ id: ev.id, output: ev.output });
  }

  function candidateSwitch() {
    if (server.candidates.length < 2) return null;
    const outputs = server.run?.outputs || [];
    const paired = server.run?.compare_prompt && outputs.length === 2 && server.candidates.every(x => outputs.includes(x.output));
    const name = letter => paired ? (letter === "A" ? tx("project.aBrief") : tx("project.bIdea")) : tx("ui.clipNumber", letter);
    const letter = (x, k) => String.fromCharCode(65 + (outputs.includes(x.output) ? outputs.indexOf(x.output) : k));
    const list = server.candidates.map((x, k) => ({ ...x, letter: letter(x, k) })).sort((a, b) => a.letter.localeCompare(b.letter));
    return h("div", { class: paired ? "seg candidates paired" : "seg candidates", role: "group", "aria-label": tx("project.candidateClips") }, list.map((x) => h("button", {
      type: "button", "aria-pressed": String(x.id === server.clipId), title: x.output.split("/").pop(),
      onclick: () => {
        if (x.id === server.clipId) return;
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
    studio.script.drawScript();
    studio.viewer.drawStage();
    studio.viewer.drawTimeline();
    const first = Math.min(...fresh);
    if (Number.isFinite(first)) el.script.querySelector(`.sentence[data-i="${first}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    ui.revealTimer = setTimeout(reveal, 420);
  }

  async function loadClip(cid, draw = true, rethrow = false, start = "") {
    const seq = ++clipSeq;
    try {
      const query = new URLSearchParams(Object.entries({ eid: window.__framxEid, start }).filter(([, v]) => v));
      const st = await api(`clips/${cid}${query.size ? `?${query}` : ""}`);
      if (seq !== clipSeq || !shell.isConnected || !isCurrent()) return;
      // A late clip or done event must never reset a draft edited while the request was in flight.
      if (draw && (dirty() || ui.busy)) return;
      if (server.clipId !== cid) ui.selectedSubtitle = null;
      keeper.flush();
      server.clip = st;
      server.clipId = cid;
      server.reviewing = !!st.reviewing;
      if (openDraft()) toast(tx("project.unsavedChangesRestored", when(st.draft.time)));
      if (!ui.scriptTab || (ui.scriptTab === "source" && !dirty())) ui.scriptTab = "clip";
      studio.checks.loadPreview(st);
      if (draw) studio.shell.drawAll();
    } catch (err) {
      if (rethrow) throw err;
      if (shell.isConnected) toast(err.message, true);
    }
  }

  function openDraft() {
    ui.newer = false;
    ui.leftOut = null;
    return keeper.open();
  }

  // Changes made to the version before an agent's go on top of it, as one step to undo.
  function addWaiting() {
    const offer = keeper.offer();
    if (offer.lost.length) ui.leftOut = offer;
    keeper.add();
    studio.shell.drawAll();
    toast(tx("project.addedYourChanges"));
  }

  async function openNewest(withChanges) {
    if (ui.busy || !await keeper.flush()) return;
    await loadClip(server.clipId, false, false, withChanges ? server.clip.timeline_id : "");
    if (withChanges && keeper.offer()?.fits) addWaiting();
    else studio.shell.drawAll();
  }

  // An agent or another tab can replace the version on show. The page goes on with the new one, or says so when that would
  // drop unsaved changes.
  async function findNewest() {
    const shown = server.clip, { version } = await api(`clips/${server.clipId}`);
    if (server.clip !== shown) return;
    if (version !== shown.version && !dirty()) { await loadClip(server.clipId); return; }
    ui.newer = version !== shown.version;
    if (ui.newer) await keeper.again();
    studio.shell.updateStageNote();
  }

  async function loadTranscript() {
    const id = server.videoId, clip = server.clip;
    if (!id) return;
    const hadScript = studio.shell.hasScriptPane();
    try {
      const v = await api(`videos/${id}${clip ? "?words=1" : ""}`);
      if (!shell.isConnected || server.videoId !== id || server.clip !== clip) return;
      if (v.sentences || v.indexed) {
        server.sentences = v.sentences || [];
        server.source = v;
        if (hadScript !== studio.shell.hasScriptPane()) { studio.shell.drawAll(); return; }
        const hasSourceTab = !!el.script.querySelector('[data-tab="source"]');
        if (!clip || ui.scriptTab === "source" || hasSourceTab !== !!server.sentences.length) studio.script.drawScript();
        studio.viewer.drawTimeline();
      } else if (clip) {
        server.sentences = [];
        server.source = v;
        if (hadScript !== studio.shell.hasScriptPane()) studio.shell.drawAll();
        else studio.script.drawScript();
      }
    } catch {
      if (clip && shell.isConnected && server.videoId === id && server.clip === clip) {
        server.sentences = [];
        if (hadScript !== studio.shell.hasScriptPane()) studio.shell.drawAll();
        else studio.script.drawScript();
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

  // ----- actions -----
  // Bring "What changed" and the remember choices into view, with focus on their heading.
  function showChanges() {
    const card = el.side.querySelector(".changes");
    if (!card) return;
    card.querySelector("h3").focus({ preventScroll: true });
    card.scrollIntoView({ block: "start" });
  }

  // What is selected, by its place among the rows that a save keeps.
  function selection() {
    const place = (rows, i) => (rows?.[i] && !rows[i].removed ? rows.slice(0, i).filter((row) => !row.removed).length : null);
    const { clips, audio, overlays } = draft();
    return { selected: place(clips, ui.selected), selectedAudio: place(audio, ui.selectedAudio), selectedOverlay: place(overlays, ui.selectedOverlay) };
  }

  async function saveEdit(andCheck = false) {
    if (ui.busy || !dirty() || !studio.layers.validLayers()) return;
    let offer = false, returnToFrame;
    studio.stage.pause();
    studio.script.stopListening();
    ui.busy = andCheck ? tx("project.savingAndChecking") : tx("ui.rendering");
    el.script.inert = el.side.inert = true;
    studio.shell.drawTop(); studio.assistant.drawSide();
    try {
      const body = buildSaveBody(server.clip, draft()), chosen = selection();
      const r = await api(`clips/${server.clipId}/save`, { ...body, version: server.clip.version, check: andCheck, eid: window.__framxEid || null });
      if (!shell.isConnected) return;
      returnToFrame = studio.reviewPin.saved(r.state);
      server.clip = r.state;
      tellTabs({ saved: true });
      openDraft();
      server.changes = r;
      offer = !andCheck && !!r.proposals?.length;
      ui.sideTab = andCheck ? "checks" : "clip";
      if (!andCheck) ui.prevSideTab = "clip";
      if (andCheck || offer) ui.pane = "side";
      ui.changesFirst = true;
      ui.checkError = r.check_error ? { version: r.state.version, message: tx("project.savedTheCheckFailed", r.check_error) } : null;
      studio.checks.loadPreview(r.state);
      if (Object.values(chosen).some((i) => i != null)) Object.assign(ui, chosen);
      const sent = r.notified ? tx("project.reviewSentBackToYourAgent") : "";
      if (r.notified) server.reviewing = false;
      if (r.warning) toast(r.warning + sent, true);
      else if (!andCheck) toast((offer ? tx("project.renderedChooseWhatFramxShouldRemember") : tx("project.rendered")) + sent);
      else if (sent) toast(sent.trim());
    } catch (err) {
      if (shell.isConnected) toast(err.message, true);
      await findNewest().catch(() => {});
    } finally {
      el.script.inert = el.side.inert = false;
      ui.busy = null;
      if (shell.isConnected) {
        studio.shell.drawAll();
        returnToFrame?.();
        if (offer) showChanges();
        else if (andCheck) el.side.querySelector(".checks button")?.focus({ preventScroll: true });
      }
    }
  }

  async function revertTo(revId) {
    if (ui.busy) return;
    if (!await keeper.flush() && !confirm(tx("project.framxCouldNotStoreYourLatest"))) return;
    studio.script.stopListening();
    ui.busy = tx("project.restoring");
    el.script.inert = el.side.inert = true;
    studio.shell.drawTop();
    studio.assistant.drawSide();
    try {
      const r = await api(`clips/${server.clipId}/revert`, { id: revId });
      if (!shell.isConnected) return;
      server.clip = r.state;
      tellTabs({ saved: true });
      const restored = openDraft();
      server.changes = null;
      studio.checks.loadPreview(r.state);
      toast(r.warning || (restored ? tx("project.revertedToWithYourUnsavedChanges", revId) : tx("project.revertedTo", revId)), !!r.warning);
    } catch (err) {
      if (shell.isConnected) toast(err.message, true);
    } finally {
      el.script.inert = el.side.inert = false;
      ui.busy = null;
      if (shell.isConnected) studio.shell.drawAll();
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
    studio.shell.drawAll();
  }

  function retryButton() {
    const original = server.run?.compare_prompt || server.run?.shot_note;
    return h("button", { onclick: retry }, icon("redo"), original ? tx("project.retryOriginalOnly") : tx("project.startAgain"));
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

  return {
    addWaiting, apply, attachRun, cancel, candidateSwitch, clipCuts, findNewest, listen, loadClip, loadTranscript, noteCandidate, openDraft, openNewest,
    picked, retryButton, revertTo, saveEdit, showChanges, shownPicks,
  };
}
