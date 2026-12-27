import { tx } from "./i18n.js";
import { clock, h, icon, KIND, languageName, plural, secs, shape, SHAPES } from "./api.js";
import {
  clipChanged, clipDuration, deriveTimeline, fieldHistory, followsCrop, hasSourceRange, highlighted, nameOf, onlyShot, restyle,
  setHighlight, setShape, shownFit,
} from "./draft.js";
import { clamp, hasPicture, OPEN_FIRST, OPEN_FIRST_VISUAL, OPEN_KEY, round3 } from "./editor-utils.js";
import { subtitleEditor } from "./subtitles.js";
import { widenedFollow } from "./stage-geometry.js";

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
    if (c.removed) return tx("ui.removed");
    const seg = (derived?.segs || []).find((s) => s.draftIndex === idx);
    if (seg) return tx("inspector.atFor", derived.timingIntact ? "" : "≈ ", clock(seg.t), secs(seg.d));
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
    const follows = followsCrop(st, set);
    const widened = follows && set.size === st.size && d.clips.some(c =>
      !c.removed && !c.camera && !c.own_fit && !Array.isArray(c.own_focus) && widenedFollow(c.tracking));
    const crop = follows ? tx("ui.follow") + (widened ? ", " + tx("format.bars") : "") : tx("format.cropped");
    const fill = { crop, pad: tx("format.bars"), blur: tx("format.blurred"), auto: tx("format.automatic") }[shownFit(st, set)];
    const tracks = d.audio.filter((a) => !a.removed);
    const over = d.overlays.filter((o) => !o.removed);
    const counts = [[over.filter((o) => o.kind === "text").length, tx("inspector.text")],
      [over.filter((o) => o.kind !== "text").length, tx("inspector.picture")]]
      .filter(([n]) => n).map(([n, word]) => plural(n, word)).join(", ");
    const ft = studio.framing.framingTarget(), bt = studio.framing.framingTarget(hasPicture);
    const selIdx = selectedClipIndex(d);
    const selClip = selIdx != null ? d.clips[selIdx] : null;
    const derived = ui.timeline || deriveTimeline(st, d);
    return {
      "clip-item": clipTimeText(selIdx, selClip, derived),
      format: `${set.size === "source" ? tx("inspector.sourceSize") : shape(set.size)}${reshaped && fill ? `, ${fill}` : ""}`,
      framing: ft ? studio.clips.framingSummaryText(ft.c) : tx("ui.default"),
      blur: bt ? studio.blur.summary(bt.c) : "",
      captions: st.caption_file?.captions > 0 ? st.caption_file.name : set.captions ? tx("ui.on") : tx("ui.off"),
      card: d.card.filter((x) => x.trim()).join(" / ") || tx("ui.none"),
      sound: tracks.length === 1 ? tracks[0].name : tracks.length ? plural(tracks.length, tx("inspector.track")) : tx("ui.none"),
      overlays: counts || tx("ui.none"),
      subtitles: plural(d.subtitles.filter((x) => !x.removed).length, tx("inspector.line")),
      "subtitle-tracks": (st.subtitle_tracks || []).map((track) => languageName(track.language)).join(", "),
      versions: `${st.history?.length || 0}${st.history?.some((save) => save.draft) ? `, ${tx("inspector.unsavedChanges")}` : ""}`,
      export: ui.exported?.clip === server.clipId && ui.exported.version === st.version ? tx("inspector.exported") : "",
      next: st.reference_id ? tx("inspector.referenceCut") : "",
    };
  }

  // Typing in a field changes the draft without a redraw, so the summaries follow here.
  function drawSectionValues() {
    if (ui.sideTab !== "clip" || !server.clip) return;
    versionExport.update(server.clip, dirty(), !!ui.busy);
    studio.layers.backupForm();
    studio.layers.drawLate();
    const values = sectionValues();
    drawItems(values);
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
    const name = nameOf(c);
    const original = server.clip.clips[c.i];
    const play = h("button", { class: "clip-play", title: tx("ui.playFromHere"), "aria-label": tx("ui.playFromHere"),
      disabled: c.removed && original?.t == null, onclick: () => studio.script.playFromClip(idx) },
      original?.t != null && !clipChanged(server.clip, c) ? h("img", { alt: "",
        src: `/api/clips/${server.clipId}/thumb?t=${(original.t + original.d / 2).toFixed(2)}&v=${server.clip.version}` }) : null,
      icon("play"));
    const earlier = d.clips.findLastIndex((row, i) => i < idx && !row.removed);
    const later = d.clips.findIndex((row, i) => i > idx && !row.removed);
    const only = onlyShot(d, c);
    const more = h("button", { class: "quiet icon clip-item-action", title: tx("inspector.clipActions"), "aria-label": tx("inspector.clipActions") }, icon("more"));
    const actions = c.removed
      ? h("button", { class: "small clip-item-action", onclick: () => studio.script.toggleRemoveClip(idx) }, tx("ui.restore"))
      : [more, studio.clips.actionPopover("clip-actions", tx("inspector.clipActions"), more,
        h("button", { disabled: earlier < 0, onclick: () => studio.clips.swap(idx, earlier) },
          icon("left"), tx("inspector.moveEarlier")),
        h("button", { disabled: later < 0, onclick: () => studio.clips.swap(idx, later) },
          icon("right"), tx("inspector.moveLater")),
        h("button", { disabled: only, title: only ? tx("clips.keepOne") : null, onclick: () => studio.script.toggleRemoveClip(idx) },
          icon("trash"), tx("inspector.removeClip")),
        h("div", { class: "clip-source hint" }, h("b", {}, name),
          h("p", {}, KIND[c.kind] + (c.mute === false ? tx("inspector.withAudio") : "")),
          c.made ? h("p", {}, studio.clips.sourceNote(c.made)) : null))];

    const [startField, endField] = studio.clips.timingFields(c, idx, name);
    const times = h("div", { class: "clip-fields" }, endField ? [
      h("label", {}, tx("inspector.sourceStartS"), startField),
      h("label", {}, tx("inspector.sourceEndS"), endField),
    ] : h("label", {}, tx("ui.durationS"), startField));

    const otherRemoved = d.clips
      .map((row, k) => ({ row, k }))
      .filter(({ row, k }) => row.removed && k !== idx);
    const removedList = otherRemoved.length ? h("div", { class: "removed-clips" },
      h("span", { class: "removed-clips-title" }, tx("inspector.removedClips")),
      ...otherRemoved.map(({ row, k }) => {
        const rName = nameOf(row);
        return h("div", { class: "removed-clip-row" },
          h("span", { title: tx("inspector.clip", k + 1, rName) }, tx("inspector.clip", k + 1, rName)),
          h("button", {
            type: "button", class: "quiet small",
            onclick: () => {
              mutate((n) => { n.clips[k].removed = false; }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
              el.side.querySelector(".clip-item")?.focus({ preventScroll: true });
            },
          }, tx("ui.restore")));
      })) : null;

    return h("div", { class: "clip-item", "data-clip-item": idx, tabindex: -1, role: "group", "aria-label": tx("ui.clipNumber", idx + 1) },
      beatChoices.length ? h("datalist", { id: "story-beats-list" }, beatChoices.map((b) => h("option", { value: b }))) : null,
      h("div", { class: "clip-item-head" }, play,
        h("div", { class: "clip-name" }, h("h2", { class: "num" }, tx("inspector.clipStatus", idx + 1, c.removed ? tx("inspector.removed") : "")),
          h("span", { title: name }, name)), actions),
      studio.clips.shotDetails(c),
      studio.clips.clipOptions(c, idx, derived, times),
      removedList);
  }

  // What there is to caption, and whether the agent's own script does it.
  function spoken(st) {
    const speech = st.clips.some((c) => c.words.length);
    return { speech, timed: Boolean(st.caption_words?.length || speech || st.track_speech?.length || st.cues?.length),
      ownCaptions: st.caption_file?.captions > 0 };
  }

  function captionChoice() {
    const preset = draft().set.caption_style?.preset || "";
    return h("label", { class:"row2" }, h("span",{},tx("inspector.captionStyleLabel")),
      h("select", {
        "aria-label": tx("inspector.captionPreset"),
        onchange: ({target}) => mutate(n => {
          const previous = n.set.caption_style;
          const choice = target.value || null;
          // A preset sets the emphasis. Preserve independent type, colour and placement changes.
          restyle(n.set, {preset: choice, highlight: typeof previous?.highlight === "string" &&
            (!choice || choice === "karaoke-highlight") ? previous.highlight : null});
        }, {redrawSide:true}),
      }, [["",tx("ui.default")], ["clean",tx("inspector.clean")], ["bold-box",tx("inspector.boldBox")],
        ["karaoke-highlight",tx("inspector.karaoke")], ["word-pop",tx("inspector.pop")],
        ["bilingual-stack",tx("inspector.stack")]].map(([value, label]) =>
          h("option", {value, selected:value === preset}, label))));
  }

  // The settings of what lies on other tracks. It follows the shots, so these are also drawn on their own.
  function itemSections(values) {
    const st = server.clip, d = draft(), { speech, timed, ownCaptions } = spoken(st);
    const addSubtitle = h("button", { type: "button", onclick: studio.layers.addSubtitleHere, "data-add-subtitle": true },
      icon("plus"), tx("inspector.addSubtitleAtPlayhead"));
    const texts = studio.layers.textForm(), pictures = studio.layers.pictureForm(), lines = d.subtitles.some((x) => !x.removed);
    return {
      subtitles: lines ? section("subtitles", tx("ui.subtitles"), values.subtitles,
        !ownCaptions && (!timed || !d.set.captions) ? captionChoice() : null,
        subtitleEditor({ lines: d.subtitles, selected: ui.selectedSubtitle, draftField,
          current: () => ui.timeline || deriveTimeline(st, draft()), onSelect: studio.layers.selectSubtitle, onRemove: studio.layers.removeSubtitle, onPlay: studio.layers.previewSubtitle }),
        studio.layers.subtitleMetrics(), timed && d.set.captions ? null : studio.layers.clearNote(),
        h("div", { class: "add-list" }, addSubtitle),
        h("p", { class: "hint" }, tx("inspector.linesMoveWithTheirShots"))) : null,
      sound: section("sound", tx("ui.sound"), values.sound, studio.layers.soundForm(speech || st.talk_on_screen),
        d.audio.length ? h("p", { class: "hint" }, tx("inspector.effectsMoveWithTheirShots")) : null),
      overlays: section("overlays", tx("inspector.textAndPictures"), values.overlays, texts.rows, pictures.rows,
        texts.rows.length || pictures.rows.length ? h("p", { class: "hint" }, tx("inspector.itemsMoveWithTheirShots")) : null,
        h("div", { class: "add-list" }, texts.add, lines ? null : addSubtitle,
          h("button", { type: "button", onclick: () => studio.clips.openTitle() }, icon("plus"), tx("inspector.addMotionTitle")), pictures.adds),
        h("p", { class: "hint" }, tx("inspector.aPictureSitsOverTheVideo"))),
    };
  }

  // Draw them again when a time typed in another section moved something or ended the video elsewhere. The field in use
  // stays as it is.
  let itemsDrawn = "";
  const followed = () => JSON.stringify([ui.timeline?.total, ...["overlays", "subtitles", "audio"].map((track) => draft()[track].map((row) => [row.placed, row.kept]))]);
  function drawItems(values) {
    const now = followed();
    if (now === itemsDrawn) return;
    itemsDrawn = now;
    for (const [id, fresh] of Object.entries(itemSections(values))) {
      const old = el.side.querySelector(`[data-sec="${id}"]`);
      if (old?.contains(document.activeElement)) continue;
      if (!old && fresh) el.side.querySelector("[data-sec=subtitle-tracks], [data-sec=card], [data-sec=sound]")?.before(fresh);
      else if (fresh) old.replaceWith(fresh);
      else old?.remove();
    }
  }

  function drawSettings(pane) {
    if (!server.clip) { pane.append(h("p", { class: "muted small" }, tx("inspector.inspectorIsReadyWhenTheClip"))); return; }
    const d = draft();
    const set = d.set;
    const st = server.clip;
    const { speech, timed, ownCaptions } = spoken(st);
    const scriptVisible = studio.shell.hasScriptPane();
    const selIdx = !scriptVisible ? selectedClipIndex(d) : null;
    const preset = set.caption_style?.preset || "";
    const pictured = st.clips.find((c) => ["clip", "sequence", "freeze", "image"].includes(c.kind));
    // two crops of one picture that the agent placed: Follow and Keep in frame would replace them with one crop
    const split = st.clips.find((c) => c.split);
    const shapeOpts = SHAPES.filter(([v]) => (v === "source" ? st.source_size : v !== st.source_size));
    if (set.size && !shapeOpts.some(([v]) => v === set.size)) shapeOpts.push([set.size, set.size]);
    const shapeSel = h("select", {
      "aria-label": tx("ui.shape"),
      onchange: (e) => mutate((n) => { setShape(st, n.set, e.target.value); }, { redrawSide: true }),
    }, shapeOpts.map(([v, t]) =>
      h("option", { value: v, selected: v === set.size, title: v === "source" ? st.source_size : v }, v === "source" ? tx("inspector.source", st.source_size) : t)));
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fit = h("div", { class: "seg", role: "group", "aria-label": tx("inspector.fill") }, [["auto", tx("ui.auto")], ["crop", tx("inspector.crop")], ["pad", tx("inspector.bars")], ["blur", tx("inspector.blur")]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(shownFit(st, set) === v), onclick: () => mutate((n) => { n.set.fit = v; }, { redrawSide: true }) }, t)));
    const at = pictured ? (hasSourceRange(pictured) ? (pictured.in + pictured.out) / 2 : pictured.at || 0) : 0;

    // Cache the crop preview <img> element so toggling unrelated settings does not reload it.
    let focusControl = null;
    if (pictured) {
      const fKey = `${server.clipId}|${st.version}|${pictured.i}|${at.toFixed(2)}`;
      if (ui.frameKey !== fKey || !ui.frameImg) {
        ui.frameKey = fKey;
        ui.frameImg = h("img", {
          alt: tx("inspector.aPictureFromTheSourceThe"),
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
        frame.setAttribute("aria-label", tx("inspector.keepInFrameAcrossDownUse", px, py));
        frame.setAttribute("aria-valuenow", String(px));
        frame.setAttribute("aria-valuetext", tx("inspector.acrossDown", px, py));
        if (document.activeElement !== frame) focusKeyEdit.sync(focusPtKey(liveFocus));
        if (fxInput && document.activeElement !== fxInput) { fxInput.value = String(px); fxField.sync(px); }
        if (fyInput && document.activeElement !== fyInput) { fyInput.value = String(py); fyField.sync(py); }
      };
      const frame = h("div", {
        class: "focus-frame",
        tabindex: 0,
        role: "slider",
        "aria-roledescription": tx("inspector.cropFocus"),
        "aria-valuemin": 0,
        "aria-valuemax": 100,
        title: tx("inspector.clickOrUseArrowKeysTo"),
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
        "aria-label": tx("inspector.keepInFrameHorizontalPositionPercent"),
        ...fxField,
      });
      fyInput = h("input", {
        type: "number", min: 0, max: 100, step: 1,
        "aria-label": tx("inspector.keepInFrameVerticalPositionPercent"),
        ...fyField,
      });
      ui.frameImg.onload = () => syncFocusUI();
      if (ui.frameImg.complete) queueMicrotask(() => syncFocusUI());
      else syncFocusUI();
      focusControl = h("div", { class: "focus-wrap" }, frame,
        h("div", { class: "focus-nums num" }, h("label", {}, tx("ui.x"), fxInput), h("label", {}, tx("ui.y"), fyInput)));
    }

    const camClipNums = d.clips.flatMap((c, i) => (!c.removed && c.camera ? [i + 1] : []));
    const camProtectNote = camClipNums.length === 1
      ? tx("inspector.clipHasItsOwnCameraFraming", camClipNums[0])
      : camClipNums.length > 1
        ? tx("inspector.clipsAndHaveTheirOwnCamera", camClipNums.slice(0, -1).join(", "), camClipNums.at(-1))
        : "";
    const ft = studio.framing.framingTarget(), bt = studio.framing.framingTarget(hasPicture);

    const cardInputs = [0, 1, 2].map((i) => h("input", {
      type: "text", "data-card-line": i + 1, "aria-label": tx("inspector.endCardLine", i + 1),
      placeholder: i === 0 ? tx("inspector.titleSuchAsTheSpeakerS") : tx("inspector.anotherLineOptional"),
      ...draftField(d.card[i] || "", (n, v) => {
        while (n.card.length < i) n.card.push(""); // a gap would come back from a stored draft as null
        n.card[i] = v;
      }),
    }));

    const values = sectionValues(), items = itemSections(values);
    itemsDrawn = followed();

    const showCard = st.simple || speech || d.card.some((x) => x.trim());
    const formatSec = section("format", tx("inspector.format"), values.format,
      st.caption_file ? h("div", { class: "row2" }, h("span", {}, tx("ui.shape")), h("p", { class: "hint" },
        tx("inspector.whichTheAgentWroteIsDrawn", st.caption_file.name)))
        : h("label", { class: "row2" }, h("span", {}, tx("ui.shape")), shapeSel),
      reshaped ? h("div", { class: "row2" }, h("span", {}, tx("inspector.fill")), fit) : null,
      reshaped && split ? h("div", { class: "row2" }, h("span", {}, tx("inspector.crop")), h("p", { class: "hint" },
        tx("inspector.clipShowsTwoCropsOfIts", split.i + 1))) : null,
      reshaped && shownFit(st, set) === "crop" && !split ? h("label", { class: "row2" }, h("span", {}, tx("ui.follow")), h("span", { class: "opt" }, h("input", {
        type: "checkbox", checked: followsCrop(st, set),
        onchange: (e) => mutate((n) => { n.set.focus = e.target.checked ? "follow" : [0.5, 0.5]; }, { redrawSide: true }),
      }), tx("inspector.moveTheCropWithThePeople"))) : null,
      reshaped && shownFit(st, set) === "crop" && !split && focusControl && !followsCrop(st, set) ? h("div", { class: "row2" }, h("span", {}, tx("inspector.keepInFrame")), focusControl) : null,
      camProtectNote ? h("p", { class: "hint" }, camProtectNote) : null,
      st.simple ? h("label", { class: "row2" }, h("span", {}, tx("inspector.length")), h("input", {
        type: "number", min: 1, step: 0.5, placeholder: tx("inspector.keepTheCutsAsTheyAre"),
        ...draftField(set.length ?? null, (n, v) => { n.set.length = v; }, (text) => numberValue(text) ?? null),
      })) : null);
    const framingSec = ft && (scriptVisible || ft.idx === selIdx)
      ? section("framing", scriptVisible ? tx("inspector.framingClip", ft.idx + 1) : tx("ui.framing"), values.framing, studio.framing.framingForm(ft)) : null;
    const blurSec = bt && (scriptVisible || bt.idx === selIdx)
      ? section("blur", scriptVisible ? tx("blur.clip", bt.idx + 1) : tx("blur.title"), values.blur, studio.blur.form(bt)) : null;

    const earlier = st.history?.length ? section("versions", tx("inspector.earlierVersions"), values.versions, studio.layers.versionsForm()) : null;
    earlier?.addEventListener("toggle", () => studio.layers.listSaves(earlier));
    studio.layers.drawLate();
    pane.append(h("div", { class: "inspector" }, studio.layers.lateNotice,
      selIdx != null ? [clipItemForm(selIdx), framingSec, blurSec,
        h("h2", { class: "video-settings" }, tx("inspector.wholeVideo"))] : null,
      formatSec,
      scriptVisible ? [framingSec, blurSec] : null,
      // captions from the agent's own script: the app cannot change them, and word fixes do not reach them
      ownCaptions ? section("captions", tx("ui.captions"), values.captions, h("p", { class: "hint" },
        tx("inspector.captionsComeFromWhichTheAgent", st.caption_file.name)))
        : timed ? section("captions", tx("ui.captions"), values.captions,
          h("label", { class: "opt" }, h("input", {
            type: "checkbox", checked: !!set.captions,
            onchange: (e) => mutate((n) => { n.set.captions = e.target.checked; }, { redrawSide: true }),
          }), tx("inspector.burnInCaptions")),
          set.captions ? [
            captionChoice(),
            preset === "bilingual-stack" && !items.subtitles ? h("p", {class:"hint"},tx("inspector.translationTrack")) : null,
            h("div", { class: "row2" }, h("span", {}, tx("ui.size")), h("div", { class: "seg", role: "group", "aria-label": tx("inspector.captionSize") },
              [[tx("inspector.sm"), 0.8], [tx("inspector.md"), null], [tx("inspector.lg"), 1.25]].map(([t, v]) => h("button", {
                type: "button", "aria-pressed": String((set.caption_style?.size ?? 1) === (v ?? 1)),
                onclick: () => mutate((n) => restyle(n.set, { size: v }), { redrawSide: true }),
              }, t)))),
            h("label", { class: "opt" }, h("input", {
              type: "checkbox", checked: preset === "bold-box" || !!set.caption_style?.background,
              onchange: (e) => mutate((n) => restyle(n.set, { background: e.target.checked ? "#000000AA" : null,
                ...(!e.target.checked && preset === "bold-box" ? {preset:"clean"} : {}) }), {redrawSide:true}),
            }), tx("inspector.onABox")),
            h("label", { class: "opt" }, h("input", {
              type: "checkbox", checked: highlighted(set),
              onchange: (e) => mutate((n) => setHighlight(st, n.set, e.target.checked)),
            }), tx("inspector.highlightWords")),
            studio.layers.clearNote(),
          ] : null) : null,
      items.subtitles,
      st.subtitle_tracks ? section("subtitle-tracks", tx("inspector.subtitleTracks"), values["subtitle-tracks"],
        st.subtitle_tracks.map((track) => h("div", { class: "row2" }, h("span", {}, track.title || languageName(track.language)),
          h("span", { class: "hint num" }, plural(track.lines, tx("inspector.line")), track.default ? `, ${tx("inspector.onByDefault")}` : ""))),
        h("p", { class: "hint" }, tx("inspector.viewersSwitchTheseOn"))) : null,
      showCard ? section("card", tx("ui.endCard"), values.card, cardInputs) : null,
      items.sound,
      items.overlays,
      earlier,
      section("export", tx("inspector.export"), values.export, studio.layers.exportForm()),
      section("next", tx("inspector.forNextTime"), values.next,
        h("label", { class: "field" }, h("span", { class: "field-label" }, tx("ui.note")),
          h("textarea", {
            placeholder: tx("inspector.whatShouldLaterEditsDoDifferently"),
            ...draftField(d.note, (n, v) => { n.note = v; }),
          })),
        h("div", { class: "ref-row" },
          h("button", {
            type: "button", class: st.reference_id ? "ref-btn pinned" : "ref-btn", "aria-pressed": String(!!st.reference_id),
            "aria-label": st.reference_id ? tx("inspector.removeReferenceCut") : tx("inspector.useAsReferenceCut"), disabled: !!ui.busy, onclick: studio.shell.toggleReference,
          }, icon("bookmark"), st.reference_id ? tx("inspector.reference") : tx("inspector.useAsReference")),
          h("p", { class: "hint" }, tx("inspector.agentsLookAtReferenceCutsWhen")))),
      st.reviews ? h("p", { class: "hint" }, tx("inspector.soFar", plural(st.reviews, tx("inspector.savedReview")))) : null));
    if (server.changes) {
      const card = studio.checks.drawChanges(server.changes);
      // After a save in this view, what changed and the remember choices come first.
      if (ui.changesFirst) { card.style.margin = "0 0 16px"; pane.prepend(card); }
      else pane.append(card);
    }
  }

  return { clipTimeText, drawSectionValues, drawSettings, section, selectedClipIndex };
}
