import { clock, h, icon, KIND, plural, secs, shape, SHAPES } from "./api.js";
import {
  clipChanged, clipDuration, deriveTimeline, fieldHistory, hasSourceRange, highlighted, restyle,
  setHighlight,
} from "./draft.js";
import { clamp, OPEN_FIRST, OPEN_FIRST_VISUAL, OPEN_KEY, round3 } from "./editor-utils.js";
import { subtitleEditor } from "./subtitles.js";

export function createInspector(context, studio) {
  const {
    dirty, draft, draftField, drawDraft, el, mutate, numberValue, server, session, ui, versionExport,
  } = context;

  // Which inspector sections are open, kept between visits.
  function openSections() {
    try { return JSON.parse(localStorage.getItem(OPEN_KEY)) || {}; } catch { return {}; }
  }
  function isOpen(id, saved = openSections()) {
    return id in saved ? !!saved[id] : (studio.shell.hasScriptPane() ? OPEN_FIRST : OPEN_FIRST_VISUAL).includes(id);
  }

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

  function clipTimeText(idx, c, derived) {
    if (!c) return "";
    if (c.removed) return "Removed";
    const seg = (derived?.segs || []).find((s) => s.draftIndex === idx);
    if (seg) return `At ${derived.timingIntact ? "" : "≈ "}${clock(seg.t)} for ${secs(seg.d)}`;
    const orig = c.i !== null && c.i !== undefined ? server.clip?.clips[c.i] : null;
    return secs(clipDuration(c, orig));
  }

  function selectedClipIndex(d = draft()) {
    if (!d?.clips?.length) return null;
    if (ui.selected != null && d.clips[ui.selected]) return ui.selected;
    return studio.shell.hasScriptPane() ? null : 0;
  }

  // What each inspector section is set to, for its summary line.
  function sectionValues() {
    const d = draft(), st = server.clip, set = d.set;
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fill = { crop: "cropped", pad: "bars", blur: "blurred", auto: "automatic" }[set.fit];
    const tracks = d.audio.filter((a) => !a.removed);
    const over = d.overlays.filter((o) => !o.removed);
    const counts = [[over.filter((o) => o.kind === "text").length, "text"], [over.filter((o) => o.kind !== "text").length, "picture"]]
      .filter(([n]) => n).map(([n, word]) => plural(n, word)).join(", ");
    const ft = studio.framing.framingTarget();
    const selIdx = selectedClipIndex(d);
    const selClip = selIdx != null ? d.clips[selIdx] : null;
    const derived = ui.timeline || deriveTimeline(st, d);
    return {
      "clip-item": clipTimeText(selIdx, selClip, derived),
      format: `${set.size === "source" ? "Source size" : shape(set.size)}${reshaped && fill ? `, ${fill}` : ""}`,
      framing: ft ? studio.clips.framingSummaryText(ft.c) : "Default",
      captions: st.caption_file?.captions > 0 ? st.caption_file.name : set.captions ? "On" : "Off",
      card: d.card.filter((x) => x.trim()).join(" / ") || "None",
      sound: tracks.length === 1 ? tracks[0].name : tracks.length ? plural(tracks.length, "track") : "None",
      overlays: counts || "None",
      subtitles: plural(d.subtitles.length, "line"),
      versions: String(st.history?.length || 0),
      export: ui.exported?.clip === server.clipId && ui.exported.version === st.version ? "Exported" : "",
      next: st.reference_id ? "Reference cut" : "",
    };
  }

  // Typing in a field changes the draft without a redraw, so the summaries follow here.
  function drawSectionValues() {
    if (ui.sideTab !== "clip" || !server.clip) return;
    versionExport.update(server.clip, dirty(), !!ui.busy);
    const values = sectionValues();
    for (const node of el.side.querySelectorAll("details.sec")) node.querySelector(".sec-value").textContent = values[node.dataset.sec] || "";
  }

  function clipItemForm(idx) {
    const d = draft();
    const c = d.clips[idx];
    const derived = ui.timeline || deriveTimeline(server.clip, d);
    const beatChoices = [...new Set([
      ...(Array.isArray(d.story) ? d.story : []),
      ...d.clips.map((x) => (typeof x.story === "string" ? x.story.trim() : "")),
    ].filter(Boolean))];
    const name = c.kind === "title" ? c.title.join(" / ") : c.label.split(" [")[0];
    const original = server.clip.clips[c.i];
    const play = h("button", { class: "clip-play", title: "Play from here", "aria-label": "Play from here",
      disabled: c.removed && original?.t == null, onclick: () => studio.script.playFromClip(idx) },
      original?.t != null && !clipChanged(server.clip, c) ? h("img", { alt: "",
        src: `/api/clips/${server.clipId}/thumb?t=${(original.t + original.d / 2).toFixed(2)}&v=${server.clip.version}` }) : null,
      icon("play"));
    const earlier = d.clips.findLastIndex((row, i) => i < idx && !row.removed);
    const later = d.clips.findIndex((row, i) => i > idx && !row.removed);
    const more = h("button", { class: "quiet icon clip-item-action", title: "Clip actions", "aria-label": "Clip actions" }, icon("more"));
    const actions = c.removed
      ? h("button", { class: "small clip-item-action", onclick: () => studio.script.toggleRemoveClip(idx) }, "Restore")
      : [more, studio.clips.actionPopover("clip-actions", "Clip actions", more,
        h("button", { disabled: earlier < 0, onclick: () => studio.clips.swap(idx, earlier) },
          icon("left"), "Move earlier"),
        h("button", { disabled: later < 0, onclick: () => studio.clips.swap(idx, later) },
          icon("right"), "Move later"),
        h("button", { onclick: () => studio.script.toggleRemoveClip(idx) }, icon("trash"), "Remove clip"),
        h("div", { class: "clip-source hint" }, h("b", {}, name),
          h("p", {}, KIND[c.kind] + (c.mute === false ? " with audio" : "")),
          c.made ? h("p", {}, studio.clips.sourceNote(c.made)) : null))];

    const [startField, endField] = studio.clips.timingFields(c, idx, name);
    const times = h("div", { class: "clip-fields" }, endField ? [
      h("label", {}, "Source start (s)", startField),
      h("label", {}, "Source end (s)", endField),
    ] : h("label", {}, "Duration (s)", startField));

    const otherRemoved = d.clips
      .map((row, k) => ({ row, k }))
      .filter(({ row, k }) => row.removed && k !== idx);
    const removedList = otherRemoved.length ? h("div", { class: "removed-clips" },
      h("span", { class: "removed-clips-title" }, "Removed clips"),
      ...otherRemoved.map(({ row, k }) => {
        const rName = row.kind === "title" ? row.title.join(" / ") : row.label.split(" [")[0];
        return h("div", { class: "removed-clip-row" },
          h("span", { title: `Clip ${k + 1}, ${rName}` }, `Clip ${k + 1}, ${rName}`),
          h("button", {
            type: "button", class: "quiet small",
            onclick: () => {
              mutate((n) => { n.clips[k].removed = false; }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
              el.side.querySelector(".clip-item")?.focus({ preventScroll: true });
            },
          }, "Restore"));
      })) : null;

    return h("div", { class: "clip-item", "data-clip-item": idx, tabindex: -1, role: "group", "aria-label": `Clip ${idx + 1}` },
      beatChoices.length ? h("datalist", { id: "story-beats-list" }, beatChoices.map((b) => h("option", { value: b }))) : null,
      h("div", { class: "clip-item-head" }, play,
        h("div", { class: "clip-name" }, h("h2", { class: "num" }, `Clip ${idx + 1}${c.removed ? " removed" : ""}`),
          h("span", { title: name }, name)), actions),
      studio.clips.shotDetails(c),
      studio.clips.clipOptions(c, idx, derived, times),
      removedList);
  }

  function drawSettings(pane) {
    if (!server.clip) { pane.append(h("p", { class: "muted small" }, "Inspector is ready when the clip is rendered.")); return; }
    const d = draft();
    const set = d.set;
    const st = server.clip;
    const speech = st.clips.some((c) => c.words.length);
    const scriptVisible = studio.shell.hasScriptPane();
    const selIdx = !scriptVisible ? selectedClipIndex(d) : null;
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
      h("option", { value: v, selected: v === set.size, title: v === "source" ? st.source_size : v }, v === "source" ? `Source (${st.source_size})` : t)));
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fit = h("div", { class: "seg", role: "group", "aria-label": "Fill" }, [["auto", "Auto"], ["crop", "Crop"], ["pad", "Bars"], ["blur", "Blur"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(set.fit === v), onclick: () => mutate((n) => { n.set.fit = v; }, { redrawSide: true }) }, t)));
    const at = pictured ? (hasSourceRange(pictured) ? (pictured.in + pictured.out) / 2 : pictured.at || 0) : 0;

    // Cache the crop preview <img> element so toggling unrelated settings does not reload it.
    let focusControl = null;
    if (pictured) {
      const fKey = `${server.clipId}|${st.version}|${pictured.i}|${at.toFixed(2)}`;
      if (ui.frameKey !== fKey || !ui.frameImg) {
        ui.frameKey = fKey;
        ui.frameImg = h("img", {
          alt: "A picture from the source; the outlined part stays in the crop",
          src: `/api/clips/${server.clipId}/frame?i=${pictured.i}&t=${at.toFixed(2)}&v=${st.version}`,
        });
      }
      const curFocus = Array.isArray(set.focus) ? set.focus : [0.5, 0.5];
      const focusPtKey = (pt) => [round3(Number(pt[0]) || 0), round3(Number(pt[1]) || 0)].join(",");
      let fxInput, fyInput, fxField, fyField;
      const focusKeyEdit = fieldHistory(focusPtKey(curFocus), (n, val) => { n.set.focus = val.split(",").map(Number); });
      const syncFocusUI = () => {
        studio.checks.drawWindow(frame);
        const liveFocus = Array.isArray(draft()?.set?.focus) ? draft().set.focus : [0.5, 0.5];
        const [fx, fy] = liveFocus;
        const px = Math.round(fx * 100);
        const py = Math.round(fy * 100);
        frame.setAttribute("aria-label", `Keep in frame, ${px}% across, ${py}% down. Use arrow keys to move the crop.`);
        frame.setAttribute("aria-valuenow", String(px));
        frame.setAttribute("aria-valuetext", `${px}% across, ${py}% down`);
        if (document.activeElement !== frame) focusKeyEdit.sync(focusPtKey(liveFocus));
        if (fxInput && document.activeElement !== fxInput) { fxInput.value = String(px); fxField.sync(px); }
        if (fyInput && document.activeElement !== fyInput) { fyInput.value = String(py); fyField.sync(py); }
      };
      const frame = h("div", {
        class: "focus-frame",
        tabindex: 0,
        role: "slider",
        "aria-roledescription": "crop focus",
        "aria-valuemin": 0,
        "aria-valuemax": 100,
        title: "Click or use arrow keys to move what the crop keeps",
        onclick: (e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const pt = [round3(clamp((e.clientX - r.left) / r.width, 0, 1)), round3(clamp((e.clientY - r.top) / r.height, 0, 1))];
          const cur = Array.isArray(draft()?.set?.focus) ? draft().set.focus : [0.5, 0.5];
          if (focusPtKey(pt) === focusPtKey(cur)) return;
          mutate((n) => { n.set.focus = pt; });
          syncFocusUI();
        },
        onfocus: () => {
          const liveFocus = Array.isArray(draft()?.set?.focus) ? draft().set.focus : [0.5, 0.5];
          focusKeyEdit.sync(focusPtKey(liveFocus));
        },
        onkeydown: (e) => {
          if (e.metaKey || e.ctrlKey || e.altKey || ui.busy) return;
          const step = e.shiftKey ? 0.005 : 0.02;
          const cur = Array.isArray(draft()?.set?.focus) ? [...draft().set.focus] : [0.5, 0.5];
          const curKey = focusPtKey(cur);
          if (e.key === "ArrowLeft") cur[0] = round3(clamp(cur[0] - step, 0, 1));
          else if (e.key === "ArrowRight") cur[0] = round3(clamp(cur[0] + step, 0, 1));
          else if (e.key === "ArrowUp") cur[1] = round3(clamp(cur[1] - step, 0, 1));
          else if (e.key === "ArrowDown") cur[1] = round3(clamp(cur[1] + step, 0, 1));
          else return;
          e.preventDefault();
          e.stopPropagation();
          const nextKey = focusPtKey(cur);
          if (nextKey === curKey) return;
          const nextHist = focusKeyEdit.update(session.hist, nextKey);
          if (nextHist === session.hist) return;
          session.hist = nextHist;
          drawDraft();
          syncFocusUI();
        },
        onblur: () => focusKeyEdit.finish(),
      }, ui.frameImg, h("div", { class: "window" }));
      const parseFocusPct = (text) => {
        const v = numberValue(text);
        return v !== undefined && v >= 0 && v <= 100 ? Math.round(v) : undefined;
      };
      fxField = draftField(Math.round(curFocus[0] * 100), (n, pct) => {
        const prev = Array.isArray(n.set.focus) ? n.set.focus : [0.5, 0.5];
        n.set.focus = [round3(pct / 100), prev[1]];
      }, parseFocusPct, syncFocusUI);
      fyField = draftField(Math.round(curFocus[1] * 100), (n, pct) => {
        const prev = Array.isArray(n.set.focus) ? n.set.focus : [0.5, 0.5];
        n.set.focus = [prev[0], round3(pct / 100)];
      }, parseFocusPct, syncFocusUI);
      fxInput = h("input", {
        type: "number", min: 0, max: 100, step: 1,
        "aria-label": "Keep in frame horizontal position, percent",
        ...fxField,
      });
      fyInput = h("input", {
        type: "number", min: 0, max: 100, step: 1,
        "aria-label": "Keep in frame vertical position, percent",
        ...fyField,
      });
      ui.frameImg.onload = () => syncFocusUI();
      if (ui.frameImg.complete) queueMicrotask(() => syncFocusUI());
      else syncFocusUI();
      focusControl = h("div", { class: "focus-wrap" }, frame,
        h("div", { class: "focus-nums num" }, h("label", {}, "X %", fxInput), h("label", {}, "Y %", fyInput)));
    }

    const camClipNums = d.clips.flatMap((c, i) => (!c.removed && c.camera ? [i + 1] : []));
    const camProtectNote = camClipNums.length === 1
      ? `Clip ${camClipNums[0]} has its own camera framing and stays unchanged.`
      : camClipNums.length > 1
        ? `Clips ${camClipNums.slice(0, -1).join(", ")} and ${camClipNums.at(-1)} have their own camera framing and stay unchanged.`
        : "";
    const ft = studio.framing.framingTarget();

    const cardInputs = [0, 1, 2].map((i) => h("input", {
      type: "text", "aria-label": `End card line ${i + 1}`,
      placeholder: i === 0 ? "Title, such as the speaker's name" : "Another line (optional)",
      ...draftField(d.card[i] || "", (n, v) => { n.card[i] = v; }),
    }));

    const addSubtitle = h("button", { type: "button", onclick: studio.layers.addSubtitleHere, "data-add-subtitle": true },
      icon("plus"), "Add subtitle at playhead");
    const texts = studio.layers.textForm();
    const pictures = studio.layers.pictureForm();
    const values = sectionValues();

    const showCard = st.simple || speech || d.card.some((x) => x.trim());
    const formatSec = section("format", "Format", values.format,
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
      reshaped && set.fit === "crop" && !split && focusControl && set.focus !== "follow" ? h("div", { class: "row2" }, h("span", {}, "Keep in frame"), focusControl) : null,
      camProtectNote ? h("p", { class: "hint" }, camProtectNote) : null,
      st.simple ? h("label", { class: "row2" }, h("span", {}, "Length"), h("input", {
        type: "number", min: 1, step: 0.5, placeholder: "Keep the cuts as they are",
        ...draftField(set.length ?? null, (n, v) => { n.set.length = v; }, (text) => numberValue(text) ?? null),
      })) : null);
    const framingSec = ft && (scriptVisible || ft.idx === selIdx)
      ? section("framing", scriptVisible ? `Framing, clip ${ft.idx + 1}` : "Framing", values.framing, studio.framing.framingForm(ft)) : null;

    pane.append(h("div", { class: "inspector" },
      selIdx != null ? [clipItemForm(selIdx), framingSec,
        h("h2", { class: "video-settings" }, "Whole video")] : null,
      formatSec,
      scriptVisible ? framingSec : null,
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
      d.subtitles.length ? section("subtitles", "Subtitles", values.subtitles,
        subtitleEditor({ lines: d.subtitles, selected: ui.selectedSubtitle, draftField,
          current: () => ui.timeline || deriveTimeline(st, draft()), onSelect: studio.layers.selectSubtitle, onRemove: studio.layers.removeSubtitle, onPlay: studio.layers.previewSubtitle }),
        studio.layers.subtitleMetrics(),
        h("div", { class: "add-list" }, addSubtitle),
        h("p", { class: "hint" }, "These lines stay at fixed times, even when you trim clips.")) : null,
      showCard ? section("card", "End card", values.card, cardInputs) : null,
      section("sound", "Sound", values.sound, studio.layers.soundForm(speech)),
      section("overlays", "Text and pictures", values.overlays, texts.rows, pictures.rows,
        h("div", { class: "add-list" }, texts.add, d.subtitles.length ? null : addSubtitle,
          h("button", { type: "button", onclick: () => studio.clips.openTitle() }, icon("plus"), "Add motion title"), pictures.adds),
        h("p", { class: "hint" }, "A picture sits over the video while the sound plays on. A held frame splits its clip at the playhead. A clip from another file goes after the clip at the playhead.")),
      st.history?.length ? section("versions", "Earlier versions", values.versions, studio.layers.versionsForm()) : null,
      section("export", "Export", values.export, studio.layers.exportForm()),
      section("next", "For next time", values.next,
        h("label", { class: "field" }, h("span", { class: "field-label" }, "Note"),
          h("textarea", {
            placeholder: "What should later edits do differently? For example: keep the laughs.",
            ...draftField(d.note, (n, v) => { n.note = v; }),
          })),
        h("div", { class: "ref-row" },
          h("button", {
            type: "button", class: st.reference_id ? "ref-btn pinned" : "ref-btn", "aria-pressed": String(!!st.reference_id),
            "aria-label": st.reference_id ? "Remove reference cut" : "Use as reference cut", disabled: !!ui.busy, onclick: studio.shell.toggleReference,
          }, icon("bookmark"), st.reference_id ? "Reference" : "Use as reference"),
          h("p", { class: "hint" }, "Agents look at reference cuts when they make later clips for this purpose."))),
      st.reviews ? h("p", { class: "hint" }, `${plural(st.reviews, "saved review")} so far.`) : null));
    if (server.changes) {
      const card = studio.checks.drawChanges(server.changes);
      // After a save in this view, what changed and the remember choices come first.
      if (ui.changesFirst) { card.style.margin = "0 0 16px"; pane.prepend(card); }
      else pane.append(card);
    }
  }

  return { clipTimeText, drawSectionValues, drawSettings, section, selectedClipIndex };
}
