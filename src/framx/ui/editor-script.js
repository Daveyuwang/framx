import { ACTIVE, h, icon, mins, secs, toast } from "./api.js";
import { clipChanged, deriveTimeline, joinWords, said, spaced } from "./draft.js";

export function createScript(context, studio) {
  const {
    calm, dirty, draft, el, mutate, seek, sentenceAudio, server, session, sourceLine, sourceMonitor,
    sourceTime, ui, video,
  } = context;

  function drawScript() {
    studio.assets.stop();
    if (!studio.shell.hasScriptPane()) {
      stopListening();
      ui.nowWord = ui.nowRow = null;
      if (server.clip) studio.assets.drawBin();
      else el.script.replaceChildren();
      return;
    }
    const tab = ui.scriptTab || (server.clip ? "clip" : "source");
    const focusedTab = el.script.querySelector(':scope > .tabs')?.contains(document.activeElement)
      ? document.activeElement.closest?.('[role="tab"]')?.dataset.tab
      : null;
    ui.nowWord = ui.nowRow = null;
    studio.shell.keepScroll("script", () => {
      const hasWords = studio.shell.scriptHasWords();
      const scriptName = hasWords ? "Clip script" : "Clips";
      el.script.setAttribute("aria-label", scriptName);
      const spoken = server.sentences ? server.sentences.length > 0 : server.run ? server.run.talk !== false : !!server.videoId;
      const activeTab = tab === "assets" && server.clip ? tab : spoken ? tab : "clip";
      const pane = h("div", {
        class: "pane",
        id: "script-panel",
        role: "tabpanel",
        "aria-labelledby": `tab-script-${activeTab}`,
      });
      const list = [
        ["clip", scriptName, "tab-script-clip"],
        ...(spoken ? [["source", "Source transcript", "tab-script-source"]] : []),
        ...(server.clip ? [["assets", "Assets", "tab-script-assets"]] : []),
      ];
      el.script.replaceChildren(studio.shell.tabs(list, activeTab, (v) => { ui.scriptTab = v; drawScript(); },
        hasWords ? "Script view" : "Clips view", "script-panel"), pane);
      if (activeTab === "assets") { stopListening(); studio.assets.fill(pane); }
      else if (tab === "source" && spoken) drawSource(pane);
      else { stopListening(); drawClipScript(pane); }
    });
    if (focusedTab) el.script.querySelector(`.tabs [data-tab="${focusedTab}"]`)?.focus({ preventScroll: true });
    studio.viewer.drawPassageTimes();
    studio.viewer.follow();
  }

  function labelListenButton(button, sentence) {
    const active = session.listening?.sentence.i === sentence.i;
    const label = `${active ? "Stop listening to" : "Listen to"} “${sentence.text}” at ${mins(sentence.s)}`;
    button.title = label;
    button.setAttribute("aria-label", label);
    button.classList.toggle("listening", active);
    button.replaceChildren(icon(active ? "stop" : "play"), mins(sentence.s));
  }

  function stopListening() {
    if (!session.listening) return;
    const { sentence } = session.listening;
    session.listening = null;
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
    const same = session.listening?.sentence.i === sentence.i;
    stopListening();
    if (same) return;
    studio.stage.pause();
    const take = { sentence };
    session.listening = take;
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
      if (session.listening !== take) return;
      stopListening();
      if (err.name !== "AbortError") toast("Could not play the original recording.", true);
    }
  }

  sentenceAudio.addEventListener("ended", () => { if (sentenceAudio.ended) stopListening(); });
  sentenceAudio.addEventListener("error", () => {
    if (session.listening && sentenceAudio.error) { stopListening(); toast("Could not play the original recording.", true); }
  });

  function drawSource(pane) {
    if (!server.sentences) {
      pane.append(h("div", { class: "status-line" }, server.progress && server.progress.frac < 1 ? h("span", { class: "spin" }) : null,
        server.progress && server.progress.frac < 1 ? "The transcript appears when indexing finishes." : "Loading the transcript…"));
      return;
    }
    const results = h("div", { class: "source-list" });
    const renderRows = () => {
      const cuts = server.clip ? studio.project.clipCuts() : studio.project.shownPicks();
      const marks = studio.project.picked(cuts);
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
      if (session.listening && !results.querySelector(`[data-i="${session.listening.sentence.i}"]`)) stopListening();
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
    studio.viewer.showPassage(draft().clips.length - 1);
  }

  function playFromClip(i) {
    const clips = draft()?.clips;
    const c = clips?.[i];
    if (!c) return;
    if (studio.stage.live) {
      const span = ui.timeline.segs.find(s=>s.draftIndex===i);
      if (!span) return;
      seek(span.t);
      if (studio.stage.paused()) studio.stage.toggle();
      return;
    }
    if (dirty() && !c.removed) {
      const activePos = clips.slice(0, i).filter((row) => !row.removed).length;
      const derivedNow = ui.timeline || deriveTimeline(server.clip, draft());
      const totalDur = derivedNow.total || server.clip.duration || 0;
      const bounds = totalDur > 10 ? studio.clips.clipPreviewBounds(i, 1) : null;
      if (bounds) {
        studio.clips.openRangePreview(bounds, activePos, {
          title: `Draft preview, clip ${i + 1}`,
          onFullPreview: () => studio.viewer.openDraftPreview(activePos, 0, true),
        });
      } else {
        studio.viewer.openDraftPreview(activePos);
      }
    } else {
      seek(c.t ?? server.clip.clips[c.i]?.t ?? 0);
      video.play().catch(() => {});
    }
  }

  function toggleRemoveClip(i) {
    mutate((n) => { n.clips[i].removed = !n.clips[i].removed; }, {
      redrawScript: studio.shell.hasScriptPane(),
      redrawSide: ui.sideTab !== "assistant",
    });
    if (studio.shell.hasScriptPane()) {
      el.script.querySelector(`.passage[data-k="${i}"] .tools button:last-child`)?.focus({ preventScroll: true });
    } else {
      el.side.querySelector(".clip-item-action")?.focus({ preventScroll: true });
    }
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
      const marks = studio.project.shownPicks() || [];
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
    const derived = ui.timeline || deriveTimeline(server.clip, d);
    const beatChoices = [...new Set([
      ...(Array.isArray(d.story) ? d.story : []),
      ...list.map((x) => (typeof x.story === "string" ? x.story.trim() : "")),
    ].filter(Boolean))];
    pane.append(h("datalist", { id: "story-beats-list" }, beatChoices.map((b) => h("option", { value: b }))));
    list.forEach((c, i) => {
      const tools = h("span", { class: "tools" },
        h("button", { class: "quiet icon", disabled: c.removed && c.t === undefined && server.clip.clips[c.i]?.t === undefined,
          title: "Play from here", "aria-label": "Play from here", onclick: () => playFromClip(i) }, icon("play")),
        h("button", { class: "quiet icon", disabled: i === 0, title: "Move up", "aria-label": "Move up", onclick: () => studio.clips.swap(i, i - 1, "Move up") }, icon("up")),
        h("button", { class: "quiet icon", disabled: i === list.length - 1, title: "Move down", "aria-label": "Move down", onclick: () => studio.clips.swap(i, i + 1, "Move down") }, icon("down")),
        h("button", { class: "quiet", onclick: () => toggleRemoveClip(i) }, c.removed ? "Restore" : "Remove"));
      let body;
      if (!said(c)) body = studio.clips.mediaBody(c, i);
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
          b.onclick = (e) => studio.clips.openPop(e.currentTarget, i, w);
          body.append(b, c.words[j + 1] && spaced(w.w, c.words[j + 1].w) ? " " : "");
        });
      }
      const storyText = !c.removed && typeof c.story === "string" ? c.story.trim() : "";
      const storyEl = h("span", { class: "passage-story", title: storyText || null, hidden: !storyText }, storyText);
      const time = h("span", { class: "passage-time" }, c.removed ? "Removed" : "");
      const rough = !c.removed && clipChanged(server.clip, c);
      const row = h("div", {
        class: `passage${c.removed ? " removed" : ""}${rough ? " rough" : ""}${ui.selected === i ? " selected" : ""}`,
        "data-k": i, "data-i": c.i ?? "", role: "group", tabindex: -1, "aria-label": `Clip ${i + 1}`,
        // Keyboard focus selects the row. A pointer selects on click, so nothing moves under a press.
        onfocusin: (e) => { if (e.target.matches(":focus-visible") && !e.target.matches("input, select, textarea")) studio.clips.selectRow(i); },
      },
      h("span", { class: "k" }, String(i + 1)),
      h("div", {}, h("div", { class: "passage-head num" }, storyEl, time, studio.clips.optionNote(c, i, derived), tools), body, studio.clips.clipOptions(c, i, derived)));
      // In the capture phase, so the row settles before a word opens its menu.
      row.addEventListener("click", () => studio.clips.selectRow(i), true);
      pane.append(row);
    });
    if (d.card.some((x) => x.trim())) {
      pane.append(h("div", { class: "passage" }, h("span", { class: "k card" }, icon("film")),
        h("div", {}, h("div", { class: "passage-head num" }, "End card"),
          h("p", { class: "words" }, d.card.filter((x) => x.trim()).join(" / ")))));
    }
    pane.append(h("p", { class: "hint", style: { marginTop: "12px" } }, list.some(said)
      ? "Click a word to start or end its clip there, leave it out, or fix its spelling. Grey words sit just outside the cut."
      : server.sentences?.length && list.some(c => c.kind === "clip" && c.speed !== 1)
        ? "Trim retimed clips using source times. Open Source transcript to hear the original recording."
        : "Change a clip’s times here, or open Shots to reorder clips."));
  }

  return { drawScript, playFromClip, stopListening, toggleRemoveClip };
}
