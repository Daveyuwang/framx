// Multi-track timeline renderer: draws either live agent picks/plans or the derived draft state.
import { tx } from "./i18n.js";
import { caption, clock, h, mins, plural, secs } from "./api.js";
import { deriveTimeline, hasSourceRange, lead, said } from "./draft.js";
import { speechCues } from "./stage-geometry.js";
import { countsMinutes, tickSpacing } from "./timeline-edit.js";

const TRACK_H = 40;
const SLIM_H = 26;
const TRACK_GAP = 6;

// The part of its file a shot plays, and how.
function playedPart(row) {
  if (row.kind === "freeze") return [tx("timeline.heldAt", clock(row.at))];
  if (!hasSourceRange(row)) return [];
  return [tx("timeline.partOfFile", clock(row.in), clock(row.out)), row.speed !== 1 && `${row.speed}x`,
    row.reverse && tx("timeline.reversed")].filter(Boolean);
}

// The upper and lower edge of a saved waveform, a point for each 1/20 s. Every change draws parts of it again.
const outlines = new WeakMap();
function outline(env) {
  if (!outlines.has(env)) {
    const levels = env.map((v) => Math.max(1, (v / 255) ** .6 * 46));
    outlines.set(env, [-1, 1].map((side) => levels.map((v, i) => `${i + .5} ${(50 + side * v).toFixed(1)}`)));
  }
  return outlines.get(env);
}

// The part of a saved waveform that a block of the draft still plays, in its place there.
function wave(env, saved, at, length) {
  if (!saved || !env?.length) return null;
  const { from, to, start, end } = saved;
  const [top, bottom] = outline(env).map((edge) => edge.slice(Math.max(0, Math.floor(from * 20) - 1), Math.ceil(to * 20) + 1));
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `${from * 20} 0 ${(to - from) * 20} 100`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "wave");
  svg.setAttribute("aria-hidden", "true");
  svg.style.left = `${100 * (start - at) / length}%`;
  svg.style.width = `${100 * (end - start) / length}%`;
  svg.innerHTML = `<path d="M${[...top, ...bottom.reverse()].join("L")}Z"/>`;
  return svg;
}

function shotStatusNote(status, reasons = []) {
  if (status === "preview") return tx("timeline.previewRender");
  if (status !== "needs_refresh") return "";
  if (reasons.includes("frames_changed")) return tx("timeline.staleFrames");
  if (reasons.includes("source_changed")) return tx("timeline.sourceChanged");
  if (reasons.some((r) => ["timing_moved", "protect_trimmed", "range_outside"].includes(r))) return tx("timeline.timingChanged");
  return tx("timeline.needsRefresh");
}

export function renderTimeline({ container, clip, draft, live, plan, picks, shownPicks, stage, target, sentences, calm,
  tlDrawn, scale = 1, selectedClip = null, selectedAudio = null, selectedOverlay = null,
  selectedSubtitle = null, onSelectSubtitle, onSelect, onSelectAudioClip, onSelectAudio, onSelectOverlay, onSeek, canScrub = () => false }) {
  const rows = [];
  let yCursor = 0;
  const lane = (name, title, slim, ariaLabel) => {
    const l = h("div", { class: "lane", "data-lane":name });
    const yTop = yCursor;
    yCursor += (slim ? SLIM_H : TRACK_H) + TRACK_GAP;
    rows.push(h("div", {
      class: `track${slim ? " slim" : ""}`,
      role: "group",
      "aria-label": ariaLabel || title,
      title,
    }, h("b", { "aria-hidden": "true" }, name), l));
    return { el: l, yTop };
  };
  const V = lane("V1", tx("ui.video"), false, tx("timeline.videoTrackV1"));
  let segs = [];
  let total = 0;
  let allRough = false;
  let derived = null, drawLines = null;

  if (clip && draft) {
    derived = deriveTimeline(clip, draft);
    segs = derived.segs;
    total = derived.total;
  } else if (live === "plan" && plan) {
    let t = 0;
    plan.clips.forEach((c, i) => {
      segs.push({ k: i, draftIndex: i, num: i + 1, t, d: c.d, card: c.card, rough: plan.stage === "rough", label: c.card ? c.name : `${i + 1} ${c.name}` });
      t += c.d;
    });
    total = t;
    allRough = plan.stage === "rough";
  } else if (picks) {
    let t = 0;
    shownPicks.forEach(([s, e], i) => {
      const first = (sentences || []).find((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s));
      segs.push({ k: i, draftIndex: i, num: i + 1, t, d: e - s, rough: stage === "rough", label: `${i + 1} ${first ? lead(first.text) : ""}` });
      t += e - s;
    });
    total = t;
    allRough = stage === "rough";
  }

  const span = clip ? Math.max(total, .1) * 1.02 : Math.max(total, target || 0, 10) * 1.04;
  const pct = (t) => `${(100 * t) / span}%`;
  const box = (t, d) => ({ left: pct(t), width: `calc(${pct(Math.max(0.05, d))} - 2px)` });
  const width = Math.max(container.clientWidth - 68, 1) * (clip ? scale : 1);
  const pxPerSec = width / span;
  const grown = clip ? Infinity : (tlDrawn ?? 0);
  const growing = [];

  for (const s of segs) {
    const style = box(s.t, s.d);
    const start = !s.card && (s.k ?? 0) >= grown && !calm ? { left: pct(s.t), width: "0px" } : style;
    const row = draft?.clips[s.draftIndex];
    let visibleText = s.label;
    if (!s.card && s.story) visibleText = `${s.num} ${s.story}`;
    else if (!s.card && row && !said(row)) {
      visibleText = s.d * pxPerSec < 84 ? String(s.num) : s.label;
    }
    const descParts = [s.label, ...(row && !said(row) ? playedPart(row) : [])];
    if (!s.card && s.story) descParts.push(s.story);
    if (s.hasAlternative) descParts.push(s.take === "alternative" ? tx("timeline.showingAlternative") : tx("timeline.hasAlternative"));
    const shotNote = shotStatusNote(s.shotStatus, s.shotReasons);
    if (shotNote) descParts.push(shotNote);
    const fullDesc = descParts.join(", ");
    const shotCls = s.shotStatus === "preview" ? " shot-preview" : s.shotStatus === "needs_refresh" ? " shot-stale" : "";
    const altCls = s.hasAlternative ? ` has-alt${s.take === "alternative" ? " alt-active" : ""}` : "";
    const selCls = selectedClip !== null && s.draftIndex === selectedClip ? " selected" : "";
    const v = h("button", {
      type: "button",
      class: `clip v${s.card ? " card" : ""}${s.rough || allRough ? " rough" : ""}${altCls}${shotCls}${selCls}`,
      style: start,
      "data-k": s.k ?? -1,
      "data-draft": s.draftIndex ?? -1,
      title: fullDesc,
      "aria-label": fullDesc,
      onclick: (e) => { e.stopPropagation(); onSelect(s); },
    }, h("span", { class: "clip-text" }, visibleText));
    // Reuse the clip-list thumbnail. Only show it while its saved source range still matches.
    const original = clip?.clips[s.k];
    if (original && row && !s.card && original.t != null && s.d * pxPerSec > 100 &&
        original.in === row.in && original.out === row.out && !row.removed && !s.rough) {
      v.prepend(h("img", { alt: "", loading: "lazy", draggable: false,
        src: `/api/clips/${clip.id}/thumb?t=${(original.t + original.d / 2).toFixed(2)}&v=${clip.version}` }));
    }
    V.el.append(v);
    if (s.fade) V.el.append(h("span", { class: "xfade", title: tx("timeline.fadesInOver", secs(s.fade)), style: { left: pct(s.t), width: pct(s.fade) } }));
    if (start !== style) growing.push([v, style]);
  }

  const over = h("div", { class: "tl-over" });
  if (clip && derived) {
    if (derived.overlays.length) {
      // Place simultaneous layers on separate tracks so each stays selectable.
      const tracks = [];
      for (const o of [...derived.overlays].sort((a,b)=>a.start-b.start)) {
        let T = tracks.find(row=>row.end<=o.start);
        if (!T) {
          const name = "T"+(tracks.length+1);
          T = lane(name, tx("timeline.textAndPicturesOverTheVideo"), true, tx("timeline.textAndPictureOverlaysTrack")+name);
          tracks.push(T);
        }
        T.end = o.end;
        const label = o.text || o.name || tx("ui.overlay");
        const kindWord = o.kind === "text" ? tx("timeline.textOverlay") : tx("timeline.pictureOverlay");
        const desc = tx("timeline.to", kindWord, label, clock(o.start), clock(o.end));
        const selCls = selectedOverlay === o.draftOverlayIndex ? " selected" : "";
        T.el.append(h("button", {
          type: "button",
          class: `clip t${o.rough ? " rough" : ""}${selCls}`,
          "data-track-overlay": o.draftOverlayIndex,
          title: desc,
          "aria-label": desc,
          style: box(o.start, Math.max(0.1, o.end - o.start)),
          onclick: (e) => { e.stopPropagation(); onSelectOverlay?.(o); },
        }, label));
      }
    }
    const lines = (timeline) => draft.set.captions ? speechCues(clip, draft, timeline) : timeline.cues; // as the picture shows them
    if (lines(derived).length) {
      const C = lane("CC", tx("ui.captions"), true, tx("timeline.captionsTrackCc"));
      drawLines = (timeline) => C.el.replaceChildren(...lines(timeline).map(([s, e, text]) =>
        h("span", { class: "clip c", title: text, style: box(s, e - s) }, caption(text, (e - s) * pxPerSec - 12))));
    }
    if (derived.subtitles.length) {
      const S = lane("ST", tx("ui.subtitles"), false, tx("timeline.subtitlesTrackSt"));
      for (const [i, line] of derived.subtitles.entries()) {
        const { start, end, text, index } = line;
        if (start >= derived.total) continue;
        const label = text.trim() || tx("timeline.newSubtitle");
        const desc = tx("timeline.subtitleTo", i + 1, clock(start), clock(end), label);
        S.el.append(h("button", {
          type: "button", "data-track-subtitle": index,
          class: `clip subtitle${line.rough ? " rough" : ""}${index === selectedSubtitle ? " selected" : ""}`,
          "aria-label": desc, title: desc,
          style: box(start, Math.max(0, end - start)),
          onclick: (e) => { e.stopPropagation(); onSelectSubtitle?.(index); },
        }, label));
      }
    }
    const hasClipSound = clip.wave.some((v) => v > 2) || derived.audioSpans.some((sp) => sp.j_cut > 0 || sp.l_cut > 0);
    if (hasClipSound) {
      const A = lane("A1", tx("timeline.theClipsOwnSound"), false, tx("timeline.clipSoundTrackA1"));
      if (derived.audioSpans.length) {
        for (const sp of derived.audioSpans) {
          const dur = Math.max(0.05, sp.end - sp.start);
          const hasJ = sp.j_cut > 0 && sp.cutStart > sp.start + 1e-4 && sp.cutStart < sp.end;
          const hasL = sp.l_cut > 0 && sp.cutEnd < sp.end - 1e-4 && sp.cutEnd > sp.start;
          const seg = segs.find((x) => x.draftIndex === sp.draftIndex);
          const clipNum = seg?.num ?? (sp.draftIndex + 1);
          const parts = [tx("timeline.clipSound", clipNum), tx("ui.range", clock(sp.start), clock(sp.end))];
          if (sp.j_cut > 0) parts.push(tx("ui.jCut", secs(sp.j_cut)));
          if (sp.l_cut > 0) parts.push(tx("ui.lCut", secs(sp.l_cut)));
          const desc = parts.join(", ");
          A.el.append(h("button", {
            type: "button",
            class: `clip a${sp.rough ? " rough" : ""}${hasJ ? " overhang-j" : ""}${hasL ? " overhang-l" : ""}`,
            "data-draft": sp.draftIndex,
            title: desc,
            "aria-label": desc,
            style: box(sp.start, dur),
            onclick: (e) => { e.stopPropagation(); onSelectAudioClip?.(sp); },
          },
          wave(clip.wave, sp.saved, sp.start, dur),
          hasJ ? h("span", { class: "cut-tick cut-j", "aria-hidden": "true", style: { left: `${((sp.cutStart - sp.start) / dur) * 100}%` } }) : null,
          hasL ? h("span", { class: "cut-tick cut-l", "aria-hidden": "true", style: { left: `${((sp.cutEnd - sp.start) / dur) * 100}%` } }) : null));
        }
      } else if (derived.timingIntact) {
        A.el.append(h("span", { class: "clip a", style: box(0, clip.duration) },
          wave(clip.wave, { from: 0, to: clip.duration, start: 0, end: clip.duration }, 0, clip.duration)));
      }
    }
    let musics = 0;
    let others = 1;
    [...derived.audio].sort((a, b) => (a.role === "music") - (b.role === "music")).forEach((a) => {
      const code = a.role === "music" ? `M${++musics}` : `A${++others}`;
      const laneAria = a.role === "music" ? tx("timeline.musicTrack", code, a.name) : tx("timeline.soundTrack", code, a.name);
      const laneTitle = `${a.name}${a.under !== null && a.under !== undefined ? tx("timeline.dbUnderTheVoices", a.under) : ""}`;
      const M = lane(code, laneTitle, false, laneAria);
      const isSelected = selectedAudio === a.draftAudioIndex;
      if (a.lost) {
        const reason = a.anchor?.reason ? `, ${a.anchor.reason}` : "";
        const desc = tx("timeline.lostSound", a.name, reason);
        M.el.append(h("button", {
          type: "button",
          class: `clip a pinned lost${isSelected ? " selected" : ""}`,
          "data-track-audio": a.draftAudioIndex,
          title: desc,
          "aria-label": desc,
          style: { left: "0%" },
          onclick: (e) => { e.stopPropagation(); onSelectAudio?.(a); },
        }, tx("timeline.lost", a.name)));
        return;
      }
      const dur = Math.max(0.1, a.end - a.start);
      const at = (t) => `${(100 * (t - a.start)) / dur}%`;
      const descParts = [a.name, tx("ui.range", clock(a.start), clock(a.end))];
      if (a.pin) {
        const ownerSeg = a.ownerDraftIndex != null ? segs.find((x) => x.draftIndex === a.ownerDraftIndex) : null;
        const ownerNum = ownerSeg?.num ?? (a.ownerDraftIndex != null ? a.ownerDraftIndex + 1 : null);
        descParts.push(ownerNum ? tx("timeline.pinnedToClipAt", ownerNum, mins(a.pin.at)) : tx("timeline.pinnedAt", mins(a.pin.at)));
      }
      if (a.under !== null && a.under !== undefined) descParts.push(tx("ui.dbUnderTheVoices", a.under));
      const desc = descParts.join(", ");
      M.el.append(h("button", {
        type: "button",
        class: `clip a${a.role === "music" ? " m" : ""}${a.pin ? " pinned" : ""}${a.rough ? " rough" : ""}${isSelected ? " selected" : ""}`,
        "data-track-audio": a.draftAudioIndex,
        title: desc,
        "aria-label": desc,
        style: box(a.start, dur),
        onclick: (e) => { e.stopPropagation(); onSelectAudio?.(a); },
      },
      wave(clip.audio[a.i]?.wave, a.saved, a.start, dur),
      ...(!a.rough && a.parts?.length > 1 ? a.parts.map(([t, p]) => h("span", { class: "part", style: { left: at(t) } }, p)) : []),
      dur * pxPerSec >= 36 ? h("span", { class: "name" }, a.name) : null));

      if (a.pin && a.pinAtOut != null) {
        const connTop = TRACK_H - 3;
        const connHeight = Math.max(8, (M.yTop + 3) - connTop);
        const showConn = (selectedClip !== null && selectedClip === a.ownerDraftIndex)
          || (selectedAudio !== null && selectedAudio === a.draftAudioIndex);
        over.append(h("span", {
          class: "pin-connector",
          "aria-hidden": "true",
          "data-owner-draft": a.ownerDraftIndex ?? "",
          "data-track-audio": a.draftAudioIndex,
          hidden: !showConn,
          style: { left: pct(a.pinAtOut), top: `${connTop}px`, height: `${connHeight}px` },
        }));
      }
    });
    const music = derived.audio.find((a) => !a.rough && a.bars?.length);
    if (music) {
      const gap = music.beats.length > 1 ? music.beats[1] - music.beats[0] : 1;
      const bars = new Set(music.bars);
      for (const b of gap * pxPerSec >= 9 ? music.beats : music.bars) {
        over.append(h("i", { class: `beat${bars.has(b) ? " bar" : ""}`, style: { left: pct(b) } }));
      }
    }
  } else if (live === "plan" && plan?.audio.length) {
    plan.audio.forEach((a, k) => {
      lane(`M${k + 1}`, a.name, false, tx("timeline.musicTrackM", k + 1, a.name)).el.append(
        h("span", { class: `clip a m${allRough ? " rough" : ""}`, style: box(a.start, (a.end ?? total) - a.start) },
          h("span", { class: "name" }, a.name)));
    });
  } else if (!clip && segs.length) {
    const A = lane("A1", tx("ui.sound"), false, tx("timeline.clipSoundTrackA1"));
    for (const s of segs) A.el.append(h("span", { class: `clip a${allRough ? " rough" : ""}`, style: box(s.t, s.d) }));
  }

  over.append(h("span", { class: "playhead", id: "playhead", hidden: !clip }));
  const tracks = h("div", { class: "tracks" }, rows, over);
  const step = tickSpacing(pxPerSec);
  const rulerEl = h("div", { class: "ruler", "data-step": step });
  const cursor = h("span", { class: "seek-marker", hidden: true, "aria-hidden": "true" });
  if (clip) {
    const position = e => {
      const r = V.el.getBoundingClientRect();
      const t = Math.max(0, Math.min(total, ((e.clientX - r.left) / r.width) * span));
      cursor.style.left = pct(t);
      cursor.textContent = countsMinutes(span) ? clock(t) : secs(t);
      cursor.hidden = false;
      return t;
    };
    rulerEl.onpointerleave = () => { cursor.hidden = true; };
    rulerEl.onpointerdown = e => {
      if (!e.isPrimary || e.button !== 0) return;
      rulerEl.setPointerCapture(e.pointerId);
      const t = position(e);
      if (!derived?.dirty || canScrub()) onSeek(t);
    };
    rulerEl.onpointermove = e => {
      const t = position(e);
      if ((!derived?.dirty || canScrub()) && rulerEl.hasPointerCapture(e.pointerId)) onSeek(t);
    };
    rulerEl.onpointerup = e => {
      if (derived?.dirty && !canScrub() && rulerEl.hasPointerCapture(e.pointerId)) onSeek(position(e));
      cursor.hidden = true;
    };
    rulerEl.onpointercancel = () => { cursor.hidden = true; };
  }
  tracks.onclick = (e) => {
    if (!clip) return;
    const r = V.el.getBoundingClientRect();
    onSeek(Math.max(0, Math.min(total, ((e.clientX - r.left) / r.width) * span)));
  };

  const scroller = h("div", { class: "tl-scroll", tabindex: -1 }, h("div", { class: "tl-inner", style: { minWidth: `${width + 68}px` } }, rulerEl, tracks));
  const previous = container.querySelector(".tl-scroll");
  const oldScroll = [previous?.scrollLeft || 0, previous?.scrollTop || 0];
  container.replaceChildren(scroller);
  scroller.scrollTo(...oldScroll);
  // Zoomed in, a long cut has thousands of labels. Draw those in view and a screen to each side.
  let labelled = [0, 0];
  const drawLabels = () => {
    const from = scroller.scrollLeft / pxPerSec, room = scroller.clientWidth / pxPerSec;
    if (from >= labelled[0] && Math.min(span, from + room) <= labelled[1]) return;
    labelled = [Math.max(0, from - room), Math.min(span, from + 2 * room)];
    const labels = [];
    for (let k = Math.ceil(labelled[0] / step); k * step < labelled[1]; k++) {
      const t = k * step;
      labels.push(h("span", { class: t ? null : "zero", style: { left: pct(t) } },
        !countsMinutes(span) ? tx("timeline.s", t) : t % 1 ? clock(t) : mins(t)));
    }
    rulerEl.replaceChildren(...labels, cursor);
  };
  scroller.addEventListener("scroll", drawLabels, { passive: true });
  drawLabels();
  if (growing.length) {
    void scroller.offsetWidth;
    for (const [v, style] of growing) Object.assign(v.style, style);
  }
  return { span, tlDrawn: clip ? 0 : segs.length, derived, drawLines };
}

// What the bar above the tracks says beside the transport: clip count, target, and live-edit progress.
export function renderTimelineHead({ head, showCount, clip, live, plan, shownPicks, stage, target }) {
  const parts = [];
  if (clip) {
    if (showCount) parts.push(h("b", { class: "num" }, plural(clip.clips.length, tx("timeline.clipCount"))));
    if (target) parts.push(h("span", { class: "num" }, tx("timeline.target", secs(target))));
  } else {
    const planned = live === "plan" && plan
      ? plan.clips.reduce((t, c) => t + c.d, 0)
      : (shownPicks || []).reduce((t, [s, e]) => t + e - s, 0);
    parts.push(h("b", { class: "num" }, secs(planned)), target ? h("span", { class: "num" }, tx("timeline.of", secs(target))) : null);
    if (shownPicks?.length || plan) {
      parts.push(h("span", {}, (live === "plan" ? plan.stage : stage) === "rough" ? tx("timeline.roughNotRenderedYet") : tx("timeline.plannedNotRenderedYet")));
    }
  }
  head.replaceChildren(...parts.filter(Boolean));
}
