import { tx } from "./i18n.js";
import { $, clock, closePop, h, icon, KIND, mins, plural, request, secs, setPopClose, SPEEDS, toast, TRANSITIONS } from "./api.js";
import {
  alternativePreviewFrames, buildSaveBody, buildTakePreviewBody, canSmooth, clipChanged, clipPreviewFrames,
  cameraHolds, cloneDraft, deriveTimeline, describeCameraMove, EASE_LABELS, hasSourceRange, hidesAny, isSilent, joinWords, motionChanged, mutedParts, nameOf,
  said, setSilent, wordSpan,
} from "./draft.js";
import { formatGain, formatLook, isPictureClip, round2, sentenceCase } from "./editor-utils.js";
import { followShots } from "./follow-shots.js";
import { motionTitle } from "./motion-title.js";
import { cutInTwo, longestTransition } from "./timeline-edit.js";

export function createClips(context, studio) {
  const { draft, draftField, draftPreview, el, isCurrent, mutate, numberValue, seek, server, ui } = context;

  function shotReasonText(shot, r) {
    if (r.code === "preview") {
      const [mw, mh] = r.media_size || shot.media_size || [0, 0];
      const [fw, fh] = r.final_size || shot.size || [0, 0];
      const sizeStr = mw !== fw || mh !== fh
        ? tx("clips.xScaledXToX", mw, mh, r.scale ?? round2(Math.max(fw / (mw || 1), fh / (mh || 1))), fw, fh)
        : `${mw}x${mh}`;
      return tx("clips.previewFramesRenderFinalFramesBefore", sizeStr);
    }
    if (r.code === "frames_changed") {
      if (r.detail?.includes("missing")) return tx("clips.framesMissingOrUnreadableOnDisk");
      return tx("clips.framesChangedOnDiskSinceThis");
    }
    if (r.code === "source_changed") {
      const names = (r.paths || []).map((p) => p.split("/").pop()).join(", ");
      if (names) {
        if (r.missing?.length && r.missing.length === (r.paths || []).length) return tx("clips.projectInputsMissing", names);
        return tx("clips.projectInputsChanged", names);
      }
      return sentenceCase(r.detail);
    }
    return sentenceCase(r.detail);
  }

  function shotDetails(c) {
    if (c.removed || !c.shot) return null;
    const shot = c.shot;
    const projName = shot.project ? shot.project.split("/").pop() : null;
    let idLine = projName
      ? tx("clips.fromTake", projName, shot.take, shot.stage)
      : tx("clips.shotTake", shot.id, shot.take, shot.stage);
    if (shot.stage === "preview" && shot.media_size && shot.size
      && (shot.media_size[0] !== shot.size[0] || shot.media_size[1] !== shot.size[1])) {
      idLine += tx("clips.xForX", shot.media_size[0], shot.media_size[1], shot.size[0], shot.size[1]);
    }
    const markEntries = Object.entries(shot.marks || {});
    const marksEl = markEntries.length
      ? h("div", { class: "shot-marks" }, h("span", {}, tx("clips.marks")), ...markEntries.map(([name, t]) => (
        t != null && Number.isFinite(t)
          ? h("button", {
            type: "button", class: "small num",
            onclick: (e) => { e.stopPropagation(); studio.stage.pause(); seek(t); },
          }, `${name} ${clock(t)}`)
          : h("span", { class: "muted" }, tx("clips.outsideClip", name))
      )))
      : null;
    const warnEl = shot.status !== "ok" && shot.reasons?.length
      ? h("div", { class: "notice warn", role: "note" }, shot.reasons.map((r) => h("p", {}, shotReasonText(shot, r))))
      : null;
    return h("div", { class: "shot-details" },
      h("span", { class: "shot-id", title: shot.project || idLine }, idLine),
      marksEl, warnEl);
  }

  function formatSpeed(v) {
    return `${+Number(v).toFixed(2)}x`;
  }

  function timingFields(c, idx, name) {
    const num = (value, label, applyVal) => h("input", {
      type: "number", step: 0.01, min: 0, "aria-label": label, disabled: c.removed,
      ...draftField(+(+value).toFixed(2), (n, v) => applyVal(n.clips[idx], v), numberValue),
    });
    return hasSourceRange(c) ? [
      num(c.in, tx("clips.startOfInItsFileSeconds", name), (x, v) => { x.in = v; }),
      num(c.out, tx("clips.endOfInItsFileSeconds", name), (x, v) => { x.out = v; }),
    ] : [num(c.newD ?? c.d, tx("ui.lengthOfSeconds", name), (x, v) => { x.d = x.newD = v; })];
  }

  function mediaBody(c, idx) {
    const name = nameOf(c);
    const [start, end] = timingFields(c, idx, name);
    const times = h("div", { class: "times" }, end ? [tx("ui.from"), start, tx("layers.to"), end, tx("layers.s")] : [tx("clips.lasts"), start, tx("layers.s")]);
    return h("div", { class: "media-row" },
      c.t !== undefined ? h("img", { class: "shot", alt: "", loading: "lazy", src: `/api/clips/${server.clipId}/thumb?t=${(c.t + c.d / 2).toFixed(2)}&v=${server.clip.version}` }) : null,
      h("div", {}, h("b", {}, name), h("span", { class: "kind" }, `${KIND[c.kind]}${c.mute === false ? tx("clips.withItsSound") : ""}`),
        c.made ? h("span", { class: "kind made", title: tx("clips.fromTheRecordOfHowThis") }, sourceNote(c.made)) : null),
      times, shotDetails(c));
  }

  // A source note with each web address shortened to its site's name, linked to the full address.
  function sourceNote(text) {
    return text.split(/(https?:\/\/[^\s,]+)/).map((part) => {
      if (!/^https?:\/\//.test(part)) return part;
      let site = part;
      try { site = new URL(part).hostname.replace(/^www\./, ""); } catch { /* keep the address as written */ }
      return h("a", { href: part, target: "_blank", rel: "noreferrer", title: part, onclick: (e) => e.stopPropagation() }, site);
    });
  }

  function selectRow(i) {
    if (ui.selected === i && ui.selectedAudio === null && ui.selectedOverlay === null && ui.selectedSubtitle === null) return;
    ui.selectedSubtitle = null;
    ui.selected = i;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    for (const row of el.script.querySelectorAll(".passage[data-k]")) row.classList.toggle("selected", +row.dataset.k === i);
    syncPassageRows();
    studio.shell.updateStageNote();
    studio.viewer.drawTime();
    if (ui.sideTab === "clip" && server.clip) studio.assistant.drawSide();
  }

  function splitEligibility(d, i) {
    const c = d?.clips[i];
    const activeList = (d?.clips || []).map((row, idx) => ({ row, idx })).filter(({ row }) => !row.removed);
    const pos = activeList.findIndex(({ idx }) => idx === i);
    const prev = pos > 0 ? activeList[pos - 1] : null;
    const next = pos >= 0 && pos < activeList.length - 1 ? activeList[pos + 1] : null;
    const splitEligible = Boolean(c && !c.removed && c.kind === "clip" && !c.mute && (c.speed || 1) === 1 && !c.reverse);
    const jBlocked = !splitEligible || !prev ? "ineligible"
      : c.transition?.type
        ? tx("clips.removeTheTransitionOnThisCut")
        : prev.row.l_cut > 0
          ? tx("clips.clipAlreadyHasAnLCut", prev.idx + 1)
          : prev.row.kind === "clip" && !prev.row.mute && ((prev.row.speed || 1) !== 1 || prev.row.reverse)
            ? tx("clips.clipPlaysAtAnotherSpeedOr", prev.idx + 1)
            : null;
    const lBlocked = !splitEligible || !next ? "ineligible"
      : next.row.transition?.type
        ? tx("clips.removeTheTransitionOnTheNext")
        : next.row.j_cut > 0
          ? tx("clips.clipAlreadyHasAJCut", next.idx + 1)
          : next.row.kind === "clip" && !next.row.mute && ((next.row.speed || 1) !== 1 || next.row.reverse)
            ? tx("clips.clipPlaysAtAnotherSpeedOr", next.idx + 1)
            : null;
    return { pos, prev, next, splitEligible, jBlocked, lBlocked };
  }

  function clipSoundsBlock(c, i, derived, scopeEl = el.script) {
    if (c.removed) return null;
    const sounds = attachedSoundsFor(i, derived);
    if (!sounds.length) return null;
    return h("div", { class: "clip-sounds" },
      h("span", {}, tx("clips.attachedSounds")),
      ...sounds.map(({ raw: a, derived: da, audioIdx }) => {
        const level = a.under != null ? tx("clips.dbUnder", a.under) : `${a.gain > 0 ? "+" : ""}${a.gain} dB`;
        return h("div", { class: "clip-sound-item", "data-clip-sound": audioIdx },
          h("span", { class: "clip-sound-name", title: a.name }, a.name),
          a.removed
            ? h("span", { class: "muted" }, tx("ui.removed"))
            : da?.lost
              ? h("span", { class: "clip-sound-lost" }, tx("clips.lostItsMoment"))
              : h("span", { class: "num" }, tx("clips.at", mins(a.pin.at))),
          h("span", { class: "num" }, level),
          h("span", { class: "clip-sound-actions" },
            h("button", {
              type: "button", class: "quiet small",
              "aria-label": tx("clips.showInSoundSettings", a.name),
              onclick: () => studio.viewer.showSetting(`[data-audio="${audioIdx}"]`),
            }, tx("ui.sound")),
            h("button", {
              type: "button", class: "quiet small",
              "aria-label": `${a.removed ? tx("ui.restore") : tx("ui.remove")} ${a.name}`,
              onclick: () => {
                mutate((n) => { n.audio[audioIdx].removed = !n.audio[audioIdx].removed; }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
                const sel = scopeEl === el.side
                  ? `.clip-item .clip-sound-item[data-clip-sound="${audioIdx}"] .clip-sound-actions button:last-child`
                  : `.passage[data-k="${i}"] .clip-sound-item[data-clip-sound="${audioIdx}"] .clip-sound-actions button:last-child`;
                scopeEl.querySelector(sel)?.focus({ preventScroll: true });
              },
            }, a.removed ? tx("ui.restore") : tx("ui.remove"))));
      }));
  }

  function syncPassageRows() {
    const d = draft();
    if (!server.clip || !d || (ui.scriptTab && ui.scriptTab !== "clip")) return;
    const derived = ui.timeline || deriveTimeline(server.clip, d);
    for (const row of el.script.querySelectorAll(".passage[data-k]")) {
      const i = Number(row.dataset.k);
      const c = d.clips[i];
      if (!c) continue;
      row.classList.toggle("rough", !c.removed && clipChanged(server.clip, c));
      const head = row.querySelector(".passage-head");
      if (head) {
        const oldOpts = head.querySelector(".passage-opts");
        const nextOpts = optionNote(c, i, derived);
        if (oldOpts && nextOpts) oldOpts.replaceWith(nextOpts);
        else if (oldOpts) oldOpts.remove();
        else if (nextOpts) {
          const tools = head.querySelector(".tools");
          if (tools) head.insertBefore(nextOpts, tools);
          else head.append(nextOpts);
        }
      }
      const optsWrap = row.querySelector(".clip-opts");
      if (optsWrap && !optsWrap.querySelector(".clip-sounds")?.contains(document.activeElement)) {
        const oldSounds = optsWrap.querySelector(".clip-sounds");
        const nextSounds = clipSoundsBlock(c, i, derived);
        if (oldSounds && nextSounds) oldSounds.replaceWith(nextSounds);
        else if (oldSounds) oldSounds.remove();
        else if (nextSounds) optsWrap.append(nextSounds);
      }
    }
  }

  function attachedSoundsFor(clipIdx, derived) {
    const d = draft();
    const c = d?.clips[clipIdx];
    if (!d || !c || c.removed) return [];
    const byIdx = new Map((derived?.audio || []).map((a) => [a.draftAudioIndex, a]));
    const out = [];
    d.audio.forEach((raw, audioIdx) => {
      if (!raw.pin) return;
      if (!raw.removed) {
        const da = byIdx.get(audioIdx);
        if (da && da.ownerDraftIndex === clipIdx) out.push({ raw, derived: da, audioIdx });
      } else {
        const ancClip = raw.anchor?.clip;
        const matches = ancClip != null
          ? (c.i === ancClip && c.source === raw.pin.source)
          : (c.source === raw.pin.source);
        if (matches) out.push({ raw, derived: null, audioIdx });
      }
    });
    return out;
  }

  function describeClipZoom(zoom) {
    if (!Array.isArray(zoom) || zoom.length !== 2) return "";
    const [z0, z1] = zoom;
    if (z1 > z0 + 0.02) return tx("ui.pushInX", z1.toFixed(1));
    if (z0 > z1 + 0.02) return z1 <= 1.02 ? tx("ui.pullOut") : tx("ui.pullOutToX", z1.toFixed(1));
    return z0 > 1.02 ? tx("ui.zoomX", z0.toFixed(1)) : "";
  }

  function framingSummaryText(c) {
    if (c.camera) {
      const move = describeCameraMove(c.camera);
      const easeName = (EASE_LABELS[c.camera.ease || "ease_in_out"] || tx("ui.slowStartAndEnd")).toLowerCase();
      return `${move}${cameraHolds(c.camera) ? "" : `, ${easeName}`}`;
    }
    if (Array.isArray(c.zoom) && c.zoom.length === 2) {
      return tx("clips.zoomXToX", c.zoom[0].toFixed(1), c.zoom[1].toFixed(1));
    }
    if (c.own_focus === "follow") return tx("ui.follow");
    if (Array.isArray(c.own_focus)) return tx("clips.customCrop");
    if (c.own_fit) return tx("clips.fit", { pad: tx("format.bars"), blur: tx("format.blur"),
      crop: tx("format.crop"), auto: tx("format.automatic") }[c.own_fit] || c.own_fit);
    return tx("ui.default");
  }

  // What a clip's options and status are set to, shown while its row is not selected.
  function optionNote(c, i, derived) {
    if (c.removed) return null;
    const warns = [];
    const notes = [];
    if (c.shot?.status === "needs_refresh") {
      const codes = new Set((c.shot.reasons || []).map((r) => r.code));
      if (codes.has("frames_changed")) warns.push(tx("clips.stale"));
      else if (codes.has("source_changed")) warns.push(tx("clips.sourceChanged"));
      else if (codes.has("timing_moved") || codes.has("protect_trimmed") || codes.has("range_outside")) warns.push(tx("clips.timingChanged"));
    }
    const sounds = attachedSoundsFor(i, derived).filter((s) => !s.raw.removed);
    const lostCount = sounds.filter((s) => s.derived?.lost).length;
    const activeCount = sounds.length - lostCount;
    if (lostCount === 1) warns.push(tx("clips.soundLostItsMoment"));
    else if (lostCount > 1) warns.push(tx("clips.soundsLostTheirMoment", lostCount));

    if (c.shot?.status === "preview") notes.push(tx("ui.preview"));
    if (c.alternative) notes.push(c.take === "alternative" ? tx("clips.alternativeActive") : tx("clips.hasAlternative"));
    if (c.camera) {
      const camText = describeCameraMove(c.camera);
      if (camText) notes.push(camText);
    }
    const { pos, jBlocked, lBlocked } = splitEligibility(draft(), i);
    if (c.kind !== "title" && pos > 0 && c.transition?.type) {
      notes.push(`${TRANSITIONS.find(([v]) => v === c.transition.type)?.[1] || c.transition.type} ${secs(c.transition.d)}`);
    }
    if (c.kind !== "title" && (c.speed || 1) !== 1) notes.push(formatSpeed(c.speed));
    if (c.j_cut > 0 && !jBlocked) notes.push(tx("ui.jCut", secs(c.j_cut)));
    if (c.l_cut > 0 && !lBlocked) notes.push(tx("ui.lCut", secs(c.l_cut)));
    if (activeCount > 0) notes.push(plural(activeCount, tx("clips.sound")));

    if (c.stabilize) notes.push(tx("clips.stabilized"));
    if (c.smooth && canSmooth(server.clip, c)) notes.push(tx("clips.smooth"));
    if (hidesAny(server.clip, draft(), c)) notes.push(tx("clips.blurred"));
    let lookTitle = "";
    if (!c.camera) {
      const zText = describeClipZoom(c.zoom);
      if (zText) notes.push(zText);
    }
    if (c.look && Object.keys(c.look).length) {
      notes.push(tx("clips.graded"));
      lookTitle = formatLook(c.look);
    }
    if (!c.mute && typeof c.gain === "number" && Math.abs(c.gain) >= 0.05) {
      notes.push(formatGain(c.gain));
    }
    const silent = mutedParts(server.clip, c).length;
    if (silent) notes.push(plural(silent, tx("clips.mutedPart")));
    if (!c.camera && c.own_fit) {
      notes.push({ pad: tx("clips.fitBars"), blur: tx("clips.fitBlur"), crop: tx("clips.fitCrop"), auto: tx("clips.fitAutomatic") }[c.own_fit] || tx("clips.fitLabel", c.own_fit));
    }
    if (!c.camera) {
      if (c.split) notes.push(tx("clips.splitCrop"));
      else if (c.own_focus === "follow") notes.push(tx("ui.follow"));
      else if (Array.isArray(c.own_focus)) notes.push(tx("clips.customCrop"));
    }

    if (!warns.length && !notes.length) return null;
    const titleParts = [...warns, ...notes];
    const fullTitle = `${titleParts.join(", ")}${lookTitle ? ` (${lookTitle})` : ""}`;
    return h("span", { class: "passage-opts", title: fullTitle },
      warns.length ? h("span", { class: "opt-warn" }, warns.join(", ")) : null,
      warns.length && notes.length ? ", " : null,
      notes.length ? notes.join(", ") : null);
  }

  function parseSplitSeconds(text) {
    if (text === "") return null;
    const v = Number(text);
    if (!Number.isFinite(v) || v < 0 || v > 5) return undefined;
    return v === 0 ? null : round2(v);
  }

  function toggleAlternative(idx, announce = false) {
    const c = draft()?.clips[idx];
    if (!c || c.removed || !c.alternative?.fits || ui.busy) return;
    const nextTake = c.take === "alternative" ? "original" : "alternative";
    mutate((n) => { n.clips[idx].take = nextTake; }, { redrawScript: true, redrawSide: true });
    if (announce) {
      toast(nextTake === "alternative" ? tx("clips.switchedClipToAlternative", idx + 1) : tx("clips.switchedClipToOriginal", idx + 1));
    }
  }

  function clipPreviewBounds(idx, padSec = 0) {
    const d = draft();
    if (!d || !server.clip) return null;
    return clipPreviewFrames(server.clip, d, idx, padSec, ui.timeline);
  }

  function openRangePreview(bounds, clipIndex = 0, opts = {}) {
    if (!studio.layers.validLayers()) return;
    studio.script.stopListening();
    studio.stage.pause();
    const body = {
      ...buildSaveBody(server.clip, draft()),
      version: server.clip.version,
      ...(bounds ? { preview_frames: bounds } : {}),
    };
    draftPreview.open(server.clip.id, body, clipIndex, 0, true, opts);
  }

  function compareAlternative(idx) {
    const d = draft();
    const c = d?.clips[idx];
    if (!c?.alternative?.fits || ui.busy) return;
    const bounds = alternativePreviewFrames(server.clip, d, idx, ui.timeline);
    const buildBodyForTake = (take) => buildTakePreviewBody(server.clip, draft(), idx, take, bounds);
    studio.script.stopListening();
    studio.stage.pause();
    const activeTake = c.take || "original";
    draftPreview.open(server.clip.id, buildBodyForTake(activeTake), null, 0, true, {
      title: tx("clips.compareClipInContext", idx + 1),
      compare: {
        clipIndex: idx,
        activeTake,
        buildBodyForTake,
        onUseTake: (take) => {
          if ((draft()?.clips[idx]?.take || "original") !== take) {
            mutate((n) => { n.clips[idx].take = take; }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
          }
          const scopeEl = studio.shell.hasScriptPane() ? el.script : el.side;
          const altSel = studio.shell.hasScriptPane() ? `.passage[data-k="${idx}"] .clip-alt-toggle` : '.clip-item .clip-alt-toggle';
          scopeEl.querySelector(altSel)?.focus({ preventScroll: true });
        },
      },
    });
  }

  function openFramingEditor(idx) {
    ui.selected = idx;
    ui.selectedAudio = null;
    ui.selectedOverlay = null;
    for (const row of el.script.querySelectorAll(".passage[data-k]")) row.classList.toggle("selected", +row.dataset.k === idx);
    studio.shell.updateStageNote();
    studio.viewer.drawTime();
    ui.pane = "side";
    ui.sideTab = "clip";
    ui.prevSideTab = "clip";
    studio.assistant.drawSide();
    const sec = el.side.querySelector('details[data-sec="framing"]');
    if (!sec) return;
    sec.open = true;
    const target = sec.querySelector('.sec-body button:not(:disabled), .sec-body input:not(:disabled), .sec-body select:not(:disabled), .sec-body [tabindex="0"]') || sec.querySelector("summary");
    studio.shell.drawTabs();
    if (target) target.focus({ preventScroll: true });
    sec.scrollIntoView({ block: "start" });
  }

  function openTitle(index) {
    const base = draft(), clip = base.clips[index];
    const size = studio.framing.outputDimensions(server.clip, base.set).join("x");
    const selected = studio.inspector.selectedClipIndex(base) ?? studio.layers.atPlayhead().r;
    const insert = selected < 0 ? base.clips.length : selected + 1;
    studio.stage.pause();
    const hasMix = !!clip?.motion?.sync || base.audio.some(track => !track.removed)
      || base.clips.some(item => item.kind === "clip" && !item.removed && !item.mute);
    function applyTitle(n, { title, motion, background, duration }) {
      const properties = { title, motion, background, d: duration, newD: duration };
      if (clip) Object.assign(n.clips[index], properties);
      else n.clips.splice(insert, 0, { ...properties, kind: "title", i: null, transition: null, words: [],
        label: title[0], mute: true, removed: false });
    }
    async function previewMix(spec, signal) {
      const next = cloneDraft(base);
      applyTitle(next, spec);
      const st = server.clip;
      followShots(st, next);
      const span = clipPreviewFrames(st, next, clip ? index : insert);
      const limit = Math.round((st.fps || 30) * Math.min(3, spec.duration));
      const first = span?.[0] || 0;
      const bounds = [first, Math.min(span?.[1] ?? Infinity, first + limit)];
      const response = await request(`/api/clips/${st.id}/preview`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...buildSaveBody(st, next), version: st.version, preview_frames: bounds }), signal,
      });
      if (!response.ok) throw Error((await response.json()).error);
      return (await response.formData()).get("video");
    }
    motionTitle({ clip, size, isCurrent, hasMix, previewMix, onSave: spec => {
      if (draft() !== base || ui.busy) throw Error(tx("clips.theDraftChangedCloseTheTitle"));
      mutate(n => applyTitle(n, spec), { redrawScript: true, redrawSide: true });
      studio.viewer.showPassage(clip ? index : insert);
    } });
  }

  function clipOptions(c, i, derived, times = null) {
    if (c.removed) return null;
    const d = draft();
    const rows = [];
    if (c.motion) {
      rows.push(h("button", { type: "button", class: "small", onclick: () => openTitle(i) }, tx("ui.editMotionTitle")));
    }
    const inSide = !!times;
    const scopeEl = inSide ? el.side : el.script;
    const focusPrefix = inSide ? ".clip-item " : `.passage[data-k="${i}"] `;

    // 1. Story beat input, shown only when the edit uses story beats.
    const hasStory = (Array.isArray(d.story) && d.story.length > 0)
      || d.clips.some((x) => !x.removed && typeof x.story === "string" && x.story.trim());
    if (hasStory) {
      rows.push(h("label", { class: "clip-opt-story" },
        h("span", {}, tx("clips.storyBeat")),
        h("input", {
          type: "text", maxlength: 80, list: "story-beats-list",
          placeholder: tx("clips.addABeatSuchAsSetup"),
          "aria-label": tx("clips.storyBeatForClip", i + 1),
          ...draftField(c.story || "", (n, v) => { n.clips[i].story = v; }, String, (val) => {
            const span = el.script.querySelector(`.passage[data-k="${i}"] .passage-story`);
            const trimmed = val.trim();
            if (span) {
              span.textContent = trimmed;
              span.title = trimmed;
              span.hidden = !trimmed;
            }
          }),
        })));
    }

    // The inspector groups playback fields with source times. The script keeps them inline.
    let playback = null;
    if (c.kind !== "title") {
      const tr = c.transition || null;
      const trOpts = tr?.type && !TRANSITIONS.some(([v]) => v === tr.type) ? [...TRANSITIONS, [tr.type, tr.type]] : TRANSITIONS;
      const longest = () => Math.min(3, longestTransition(ui.timeline || derived, i, server.clip.fps));
      const type = h("select", {
        "data-field": "transition", "aria-label": tx("clips.howClipComesIn", i + 1),
        onchange: (e) => {
          mutate((n) => {
            n.clips[i].transition = e.target.value ? { type: e.target.value, d: n.clips[i].transition?.d || Math.min(0.5, longest()) } : null;
          }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
          scopeEl.querySelector(`${focusPrefix}select[data-field="transition"]`)?.focus({ preventScroll: true });
        },
      }, trOpts.map(([v, label]) => h("option", { value: v, selected: (tr?.type || "") === v }, label)));
      const dur = tr ? h("input", {
        type: "number", min: 0.1, max: longest(), step: 0.1, title: tx("clips.transitionUpTo", longest()),
        "aria-label": tx("clips.lengthOfTheTransitionIntoClip", i + 1),
        ...draftField(Math.min(tr.d, longest()), (n, v) => { if (n.clips[i]?.transition) n.clips[i].transition = { ...n.clips[i].transition, d: v }; },
          (text) => { const v = numberValue(text); return v >= 0.1 && v <= longest() ? v : undefined; }),
      }) : null;
      const curSpeed = c.speed || 1;
      const speedOpts = SPEEDS.includes(curSpeed) ? SPEEDS : [...SPEEDS, curSpeed].sort((a, b) => a - b);
      const speed = hasSourceRange(c) ? h("label", {}, tx("clips.speed"), h("select", {
        "data-field": "speed", "aria-label": tx("clips.speedOfClip", i + 1),
        onchange: (e) => {
          mutate((n) => { n.clips[i].speed = +e.target.value; }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
          scopeEl.querySelector(`${focusPrefix}select[data-field="speed"]`)?.focus({ preventScroll: true });
        },
      }, speedOpts.map((v) => h("option", { value: v, selected: curSpeed === v }, formatSpeed(v))))) : null;

      let jCutEl = null;
      let lCutEl = null;
      const { prev, next, splitEligible, jBlocked, lBlocked } = splitEligibility(d, i);
      if (splitEligible) {
        if (prev) {
          jCutEl = h("label", { class: "num", title: jBlocked || null }, inSide ? tx("clips.jCutS") : tx("clips.jCut"), h("input", {
            type: "number", min: 0, max: 5, step: 0.1,
            "data-field": "j-cut", "aria-label": tx("clips.jCutIntoClipSeconds", i + 1),
            disabled: !!jBlocked,
            title: jBlocked || null,
            ...draftField(c.j_cut ?? null, (n, v) => { n.clips[i].j_cut = v; }, parseSplitSeconds, (val) => {
              const prevL = el.script.querySelector(`.passage[data-k="${prev.idx}"] input[data-field="l-cut"]`);
              if (prevL) {
                const blocked = val > 0 ? tx("clips.clipAlreadyHasAJCut", i + 1) : null;
                prevL.disabled = !!blocked;
                prevL.title = blocked || "";
              }
            }),
          }), inSide ? null : tx("ui.secondsUnit"));
        }
        if (next) {
          lCutEl = h("label", { class: "num", title: lBlocked || null }, inSide ? tx("clips.lCutS") : tx("clips.lCut"), h("input", {
            type: "number", min: 0, max: 5, step: 0.1,
            "data-field": "l-cut", "aria-label": tx("clips.lCutAfterClipSeconds", i + 1),
            disabled: !!lBlocked,
            title: lBlocked || null,
            ...draftField(c.l_cut ?? null, (n, v) => { n.clips[i].l_cut = v; }, parseSplitSeconds, (val) => {
              const nextJ = el.script.querySelector(`.passage[data-k="${next.idx}"] input[data-field="j-cut"]`);
              if (nextJ) {
                const blocked = val > 0 ? tx("clips.clipAlreadyHasAnLCut", i + 1) : null;
                nextJ.disabled = !!blocked;
                nextJ.title = blocked || "";
              }
            }),
          }), inSide ? null : tx("ui.secondsUnit"));
        }
      }

      const hasPrevious = inSide ? !!prev : i > 0;
      if (hasPrevious || speed || jCutEl || lCutEl) {
        const transition = hasPrevious ? h("label", { class: tr ? "with-duration" : null }, inSide ? tx("clips.transition") : tx("clips.in"), type) : null;
        playback = h("div", { class: inSide ? "clip-fields" : "clip-opt-row" },
          transition, transition && dur ? h("label", { class: "num" }, inSide ? tx("ui.durationS") : null, dur, inSide ? null : tx("ui.secondsUnit")) : null,
          speed, jCutEl, lCutEl,
          said(c) && curSpeed !== 1 ? h("span", { class: "hint" }, tx("clips.atAnotherSpeedThisClipIs")) : null);
        if (!inSide) rows.push(playback);
      }
    }

    const moving = ["clip","sequence"].includes(c.kind) && c.take !== "alternative" && !c.removed;
    const motion = (field, label) => h("label", {class:"opt"}, h("input", {
      type:"checkbox", "data-field":field, checked:!!c[field],
      onchange:e=>{
        mutate(n=>{ n.clips[i][field]=e.target.checked; }, {redrawScript:studio.shell.hasScriptPane(),redrawSide:true});
        scopeEl.querySelector(`${focusPrefix}input[data-field="${field}"]`)?.focus({preventScroll:true});
      },
    }), label);
    const motions = moving ? [canSmooth(server.clip, c) && motion("smooth", tx("clips.smooth")), motion("stabilize", tx("clips.stabilize")),
      motionChanged(c, server.clip.clips[c.i]) && h("span", {class:"hint"}, tx("clips.seeMotion"))] : null;
    if (motions && !inSide) rows.push(h("div", {class:"clip-opt-row"}, motions));

    // In the inspector, Framing is already beside Timing.
    const hasCustomFraming = !inSide && isPictureClip(c) && Boolean(c.camera || (Array.isArray(c.zoom) && c.zoom.length === 2) || c.own_focus || c.own_fit);
    const lookNote = c.look && Object.keys(c.look).length ? tx("clips.look", formatLook(c.look)) : "";
    const gainNote = !c.mute && typeof c.gain === "number" && Math.abs(c.gain) >= 0.05 ? tx("clips.clipGain", formatGain(c.gain)) : "";
    if (hasCustomFraming || lookNote || gainNote) {
      rows.push(h("div", { class: "clip-opt-row" },
        hasCustomFraming ? [
          h("span", { class: "clip-framing-summary" }, tx("ui.framingPrefix") + framingSummaryText(c)),
          h("button", { type: "button", class: "small", onclick: () => openFramingEditor(i) }, tx("clips.editFraming")),
        ] : null,
        lookNote ? h("span", { class: "hint" }, lookNote) : null,
        gainNote ? h("span", { class: "hint num" }, gainNote) : null));
    }

    const silent = mutedParts(server.clip, c);
    if (silent.length) {
      rows.push(h("div", { class: "clip-opt-row" }, h("span", {}, tx("compare.mutedParts")), silent.map((part) => {
        const words = (c.words || []).filter((w) => isSilent({ mute_at: [part] }, (w.s + w.e) / 2));
        const name = words.length ? `“${joinWords(words.map((w) => w.w))}”` : `${part.map((t) => t.toFixed(2)).join("–")} s`;
        return h("button", { type: "button", class: "small clip-unmute num", "aria-label": tx("clips.unmute", name), title: tx("clips.unmute", name),
          onclick: () => {
            mutate((n) => setSilent(n.clips[i], part, false), { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
            scopeEl.querySelector(`${focusPrefix}.clip-unmute`)?.focus({ preventScroll: true });
          } }, name, " ", icon("x"));
      })));
    }

    // 4. Alternative take controls.
    if (c.alternative) {
      const alt = c.alternative;
      const activeAlt = c.take === "alternative";
      const shortfallMsg = !alt.fits
        ? (alt.shortfall > 0 ? tx("clips.sShort", (+alt.shortfall).toFixed(1)) : (alt.reason || tx("clips.doesNotFitThisSlot")))
        : "";
      rows.push(h("div", { class: "clip-opt-row" },
        h("span", {}, `${activeAlt ? tx("clips.showingAlternative") : tx("ui.alternative")}: ${alt.label}`),
        shortfallMsg ? h("span", { class: "clip-opt-warn num" }, shortfallMsg) : null,
        h("button", {
          type: "button", class: "small clip-alt-toggle", disabled: !alt.fits || !!ui.busy,
          onclick: () => {
            toggleAlternative(i);
            scopeEl.querySelector(`${focusPrefix}.clip-alt-toggle`)?.focus({ preventScroll: true });
          },
        }, activeAlt ? tx("clips.switchBackToOriginal") : tx("clips.tryTheAlternative")),
        h("button", {
          type: "button", class: "small", disabled: !alt.fits || !!ui.busy,
          onclick: () => compareAlternative(i),
        }, tx("clips.compareInContext"))));
    }

    // 5. Attached sounds list.
    const soundsEl = clipSoundsBlock(c, i, derived, scopeEl);
    if (soundsEl) rows.push(soundsEl);

    const options = rows.length ? h("div", { class: "clip-opts" }, rows) : null;
    return inSide ? [studio.inspector.section("clip-item", tx("ui.timing"), studio.inspector.clipTimeText(i, c, derived), times, playback, motions), options] : options;
  }

  function swap(i, j, from) {
    mutate((n) => { [n.clips[i], n.clips[j]] = [n.clips[j], n.clips[i]]; }, {
      redrawScript: studio.shell.hasScriptPane(),
      redrawSide: ui.sideTab !== "assistant",
    });
    // Keep the keyboard on the moved clip's button, or the other one at either end of the list.
    if (!studio.shell.hasScriptPane()) {
      el.side.querySelector(".clip-item-action")?.focus({ preventScroll: true });
      return;
    }
    const tools = el.script.querySelector(`.passage[data-k="${j}"] .tools`);
    (tools?.querySelector(`[data-move="${from}"]:not(:disabled)`) || tools?.querySelector('[data-move]:not(:disabled)'))?.focus({ preventScroll: true });
  }

  function openPop(anchor, clipIdx, w) {
    const pop = $("pop");
    closePop();
    anchor.classList.add("open");
    setPopClose(() => { pop.hidden = true; anchor.classList.remove("open"); setPopClose(null); });
    const c = draft().clips[clipIdx];
    const act = (label, fn) => h("button", {
      type: "button",
      onclick: () => { closePop(); mutate((n) => fn(n, n.clips[clipIdx]), { redrawScript: true, redrawSide: true }); },
    }, label);
    const items = [];
    if (w.k <= c.last) {
      items.push(w.k === c.first
        ? h("button", { type: "button", disabled: true }, tx("clips.startsHereAlready"))
        : act(tx("clips.startThePassageHere"), (_, x) => { x.first = w.k; }));
    }
    if (w.k >= c.first) {
      items.push(w.k === c.last
        ? h("button", { type: "button", disabled: true }, tx("clips.endsHereAlready"))
        : act(tx("clips.endThePassageHere"), (_, x) => { x.last = w.k; }));
    }
    if (w.k >= c.first && w.k <= c.last && c.first < c.last) {
      items.push(act(tx("clips.leaveThisWordOut"), (n, x) => {
        if (w.k === x.first) x.first += 1;
        else if (w.k === x.last) x.last -= 1;
        else n.clips.splice(clipIdx, 1, ...cutInTwo(server.clip, n, x, { last: w.k - 1 }, { first: w.k + 1 }));
      }));
    }
    if (w.k >= c.first && w.k <= c.last && !c.mute) {
      const silent = isSilent(c, (w.s + w.e) / 2);
      items.push(act(silent ? tx("clips.unmuteThisWord") : tx("clips.muteThisWord"), (_, x) => setSilent(x, wordSpan(c.words, w), !silent)));
    }
    const key = `${c.source}|${w.k}`;
    const prevFix = draft().fixes[key]?.text ?? w.w;
    const input = h("input", { type: "text", value: prevFix, "aria-label": tx("clips.correctTheSpellingOf", w.w) });
    const form = h("form", {
      onsubmit: (e) => {
        e.preventDefault();
        const v = input.value.trim();
        closePop();
        const nextText = v && v !== w.w ? v : w.w;
        if (nextText === prevFix) return;
        mutate((n) => {
          if (v && v !== w.w) n.fixes[key] = { source: c.source, k: w.k, on: w.s, text: v };
          else delete n.fixes[key];
        }, { redrawScript: true, redrawSide: true });
      },
    }, input, h("button", { type: "submit" }, tx("clips.fix")));
    pop.replaceChildren(...items, form);
    pop.hidden = false;
    placePop(anchor, pop);
    pop.querySelector("button:not(:disabled), input")?.focus();
    pop.onkeydown = (e) => { if (e.key === "Escape") { closePop(); anchor.focus(); } };
  }

  function placePop(anchor, pop) {
    const r = anchor.getBoundingClientRect();
    const p = pop.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - p.width - 8))}px`;
    const y = r.bottom + 6 + p.height > innerHeight ? r.top - p.height - 6 : r.bottom + 6;
    pop.style.top = `${Math.max(8, y)}px`;
  }

  function actionPopover(id, label, trigger, ...children) {
    trigger.setAttribute("popovertarget", id);
    const pop = h("div", { id, popover: "auto", role: "group", "aria-label": label, class: "pop",
      onbeforetoggle: (e) => {
        if (e.newState === "open") requestAnimationFrame(() => placePop(trigger, pop));
      },
    }, children);
    pop.querySelector("button:enabled, input:enabled")?.setAttribute("autofocus", "");
    return pop;
  }

  return {
    actionPopover, clipOptions, clipPreviewBounds, framingSummaryText, mediaBody, openPop,
    openRangePreview, openTitle, optionNote, placePop, selectRow, shotDetails, sourceNote, swap,
    syncPassageRows, timingFields, toggleAlternative,
  };
}
