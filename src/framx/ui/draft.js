// Pure draft state, undo stack, live timeline derivation, and save payload builder.
// Zero DOM dependencies so it runs identically in the browser and under `node --test`.

// Chinese and Japanese are written without spaces between words.
export const TIGHT = /[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]/;
export const spaced = (a, b) => !(TIGHT.test(a.slice(-1)) || TIGHT.test(b.slice(0, 1)));

export function joinWords(parts) {
  return parts.filter(Boolean).reduce((out, p) => out + (out && spaced(out, p) ? " " : "") + p, "");
}

export function lead(text, n = 6) {
  return TIGHT.test(text) ? text.slice(0, n * 2) : text.split(" ").slice(0, n).join(" ");
}

export function said(c) {
  return c.first !== null && c.first !== undefined;
}

export function hasSourceRange(c) {
  return c.kind === "clip" || c.kind === "sequence";
}

export function clipDuration(c) {
  if (said(c)) {
    const wFirst = c.words?.find((x) => x.k === c.first);
    const wLast = c.words?.find((x) => x.k === c.last);
    if (wFirst && wLast) return Math.max(0.05, (wLast.e - wFirst.s + 0.3) / (c.speed || 1));
    if (c.in !== undefined && c.out !== undefined) return Math.max(0.05, (c.out - c.in) / (c.speed || 1));
  }
  if (hasSourceRange(c)) return Math.max(0.05, ((c.out ?? 0) - (c.in ?? 0)) / (c.speed || 1));
  return Math.max(0.05, c.newD ?? c.d ?? 2);
}

export function cloneDraft(d) {
  return structuredClone(d);
}

// A dissolve changes ownership halfway through the overlap. A straight cut belongs to the incoming clip.
export function playbackTarget(draft, time, spans, sourceStarts) {
  const pos = spans.findLastIndex(([start], i) => i === 0 || time >= (spans[i - 1][1] + start) / 2);
  const active = draft.clips.flatMap((c, index) => c.removed ? [] : [index]);
  const index = active[pos] ?? -1; // the end card follows the editable clip rows
  const clip = draft.clips[index];
  let word;
  if (clip && said(clip) && sourceStarts?.[pos] != null) {
    const sourceTime = sourceStarts[pos] + (time - spans[pos][0]) * (clip.speed || 1);
    word = clip.words.findLast((w) => clip.first <= w.k && w.k <= clip.last && w.s <= sourceTime && sourceTime < w.e);
  }
  return { index, word };
}

// Findings use saved output times. A draft row keeps its original clip id even after a move or word split.
export function findingTargets(st, draft, finding) {
  if (!Number.isFinite(finding.at)) return [];
  const at = round3(finding.at);
  const track = finding.track;
  if (track?.kind === "audio") {
    const audioIndex = draft.audio.findIndex((a) => a.i === track.index && !a.removed);
    return audioIndex < 0 ? [] : [{ audioIndex, t: at }];
  }
  const until = round3(finding.end ?? at);
  const targets = [];
  function add(index, saved, start, end) {
    if (track && track.index !== saved.i) return;
    const t = Math.max(at, start);
    const onEnd = at === end && (at === round3(st.duration) || (track && end === saved.end));
    const overlaps = until > at ? t < Math.min(until, end) : start <= at && (at < end || onEnd);
    if (overlaps) targets.push({ index, t });
  }
  draft.clips.forEach((row, index) => {
    const saved = st.clips[row.i];
    if (!saved || row.removed) return;
    let start = saved.t, end = saved.end;
    if (said(row)) {
      if (row.first > saved.first) {
        const word = saved.words.find((w) => w.k === row.first);
        start = Math.max(start, round3(saved.t + word.s - saved.in));
      }
      if (row.last < saved.last) {
        const word = saved.words.find((w) => w.k === row.last);
        end = Math.min(end, round3(saved.t + word.e - saved.in));
      }
    }
    add(index, saved, start, end);
  });
  const card = st.clips[draft.cardI];
  if (card && draft.card.some((line) => line.trim())) add(-1, card, card.t, card.end);
  return targets.sort((a, b) => a.t - b.t);
}

export function createDraft(st) {
  const last = st.clips[st.clips.length - 1];
  const card = last && last.kind === "title" ? last : null;
  const set = {
    ...st.settings,
    focus: Array.isArray(st.settings.focus) ? [...st.settings.focus] : st.settings.focus,
    caption_style: structuredClone(st.settings.caption_style || null),
  };
  if (st.source_size && (!set.size || set.size === st.source_size)) set.size = "source";
  return {
    clips: st.clips
      .filter((c) => c !== card)
      .map((c) => ({ ...c, transition: c.transition ? { ...c.transition } : null, removed: false })),
    audio: st.audio.map((a) => ({ ...a, removed: false })),
    overlays: st.overlays.map((o) => ({ ...o, position: Array.isArray(o.position) ? [...o.position] : o.position, removed: false })),
    card: card ? [...card.title] : [],
    cardI: card ? card.i : null,
    fixes: {},
    set,
    note: "",
  };
}

const HIGHLIGHT = "#FFD60A"; // framx's own highlight colour

// Change part of the caption look, keeping every other key the agent or the user set.
export function restyle(set, change) {
  set.caption_style = { ...set.caption_style, ...change };
}

// Whether the captions colour words. With no highlight of its own, framx colours the key words when there are any,
// else the spoken word unless the speech is Chinese or Japanese (the state's caption_highlight_default).
export function highlighted(set) {
  const cs = set.caption_style || {};
  if (cs.highlight === false) return false;
  return Boolean(cs.highlight) || Boolean(cs.keywords?.length) || set.caption_highlight_default !== false;
}

// Highlights turned back on take the colour the clip was rendered with, else framx's own default where it colours words.
export function setHighlight(st, set, on) {
  const saved = st.settings.caption_style?.highlight;
  const byDefault = highlighted({ ...set, caption_style: { ...set.caption_style, highlight: null } });
  const colour = typeof saved === "string" ? saved : byDefault ? null : HIGHLIGHT;
  restyle(set, { highlight: on ? colour : false });
}

export function createHistory(initial) {
  return { past: [], present: cloneDraft(initial), future: [] };
}

export function pushHistory(hist, next, limit = 50) {
  return {
    past: [...hist.past.slice(-(limit - 1)), cloneDraft(hist.present)],
    present: cloneDraft(next),
    future: [],
  };
}

// Keep a single undo step while a field is being typed or a slider dragged.
export function fieldHistory(value, apply) {
  let startValue, before, latest;
  return {
    update(hist, nextValue) {
      if (nextValue === value) return hist;
      if (hist !== latest) {
        before = hist;
        startValue = value;
      }
      value = nextValue;
      if (value === startValue) latest = before;
      else {
        latest = hist === before ? pushHistory(hist, hist.present) : { ...hist, present: cloneDraft(hist.present) };
        apply(latest.present, value);
      }
      return latest;
    },
    finish() { before = latest = null; },
  };
}

export function undoHistory(hist) {
  if (!hist.past.length) return hist;
  const prev = hist.past[hist.past.length - 1];
  return {
    past: hist.past.slice(0, -1),
    present: cloneDraft(prev),
    future: [cloneDraft(hist.present), ...hist.future],
  };
}

export function redoHistory(hist) {
  if (!hist.future.length) return hist;
  const [next, ...rest] = hist.future;
  return {
    past: [...hist.past, cloneDraft(hist.present)],
    present: cloneDraft(next),
    future: rest,
  };
}

function sameTransition(a, b) {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return a.type === b.type && Math.abs((a.d ?? 0) - (b.d ?? 0)) < 1e-4;
}

export function clipChanged(st, c) {
  if (c.i === null || c.i === undefined) return true;
  const orig = st.clips[c.i];
  if (!orig || c.removed) return true;
  if ((c.speed || 1) !== (orig.speed || 1)) return true;
  if (!sameTransition(c.transition, orig.transition)) return true;
  if (said(c)) return c.first !== orig.first || c.last !== orig.last;
  if (hasSourceRange(c)) return Math.abs(c.in - orig.in) > 1e-4 || Math.abs(c.out - orig.out) > 1e-4;
  return c.newD !== undefined && Math.abs(c.newD - orig.d) > 1e-4;
}

export function overlayChanged(st, o) {
  if (o.i === null || o.i === undefined) return true;
  const orig = st.overlays[o.i];
  if (!orig || o.removed) return true;
  if (o.kind !== "text") {
    return Math.abs(o.start - orig.start) > 1e-4 || Math.abs(o.end - orig.end) > 1e-4
      || JSON.stringify(o.box) !== JSON.stringify(orig.box) || (o.blend || "normal") !== (orig.blend || "normal");
  }
  return (o.text || "").trim() !== (orig.text || "").trim()
    || Math.abs(o.start - orig.start) > 1e-4
    || Math.abs(o.end - orig.end) > 1e-4
    || JSON.stringify(o.position) !== JSON.stringify(orig.position);
}

export function speechClipsUnchanged(st, draft) {
  const last = st.clips[st.clips.length - 1];
  const origClips = last && last.kind === "title" ? st.clips.slice(0, -1) : st.clips;
  const active = draft.clips.filter((c) => !c.removed);
  if (active.length !== origClips.length) return false;
  return active.every((c, idx) => c.i === origClips[idx].i && !clipChanged(st, c));
}

export function buildSaveBody(st, draft) {
  const set = draft.set;
  const was = (i) => st.clips[i];
  const clips = draft.clips.filter((c) => !c.removed).map((c, pos) => {
    const orig = c.i !== null && c.i !== undefined ? was(c.i) : null;
    const effTr = pos === 0 ? null : (c.transition || null);
    const origTr = orig ? (orig.transition || null) : null;
    const o = {
      ...(orig ? { i: c.i } : c.kind === "image" ? { image: c.source } : { source: c.source }),
      ...(!sameTransition(effTr, origTr) ? { transition: effTr } : {}),
      ...(hasSourceRange(c) && (c.speed || 1) !== ((orig && orig.speed) || 1) ? { speed: c.speed } : {}),
    };
    if (said(c)) return orig && c.first === orig.first && c.last === orig.last ? o : { ...o, first: c.first, last: c.last };
    if (hasSourceRange(c)) {
      return orig && Math.abs(orig.in - c.in) < 1e-4 && Math.abs(orig.out - c.out) < 1e-4 ? o : { ...o, in: c.in, out: c.out };
    }
    if (!orig) return { ...o, ...(c.kind === "freeze" ? { at: c.at } : {}), duration: c.newD ?? c.d };
    return c.newD === undefined || Math.abs(orig.d - c.newD) < 1e-4 ? o : { ...o, duration: c.newD };
  });
  const card = draft.card.map((x) => x.trim()).filter(Boolean);
  if (card.length) clips.push(draft.cardI === null ? { title: card } : { i: draft.cardI, title: card });

  const normStyle = (cs) => {
    if (!cs) return null;
    const cleaned = {};
    for (const [k, v] of Object.entries(cs)) if (v !== null && v !== undefined && v !== "") cleaned[k] = v;
    return Object.keys(cleaned).length ? cleaned : null;
  };

  return {
    clips,
    fixes: Object.values(draft.fixes),
    note: draft.note.trim(),
    audio: draft.audio.filter((a) => !a.removed).map((a) => ({
      ...(a.i === null || a.i === undefined ? { source: a.source } : { i: a.i }),
      fade_out: a.fade_out,
      ...(a.under !== null && a.under !== undefined ? { under: a.under, duck: a.duck } : { gain: a.gain }),
    })),
    overlays: draft.overlays.filter((o) => !o.removed && (o.kind !== "text" || o.text.trim())).map((o) => ({
      ...(o.i === null || o.i === undefined ? {} : { i: o.i }),
      ...(o.kind === "text" ? { text: o.text.trim(), start: o.start, end: o.end, position: o.position }
        : { start: o.start, end: o.end,
          // a box left as it was stays the timeline's own, which may move between two boxes
          ...(o.i === null || o.i === undefined || JSON.stringify(o.box) !== JSON.stringify(st.overlays[o.i]?.box) ? { box: o.box } : {}),
          ...(o.kind === "media" && (o.blend || "normal") !== (st.overlays[o.i]?.blend || "normal") ? { blend: o.blend || "normal" } : {}),
          ...(o.i === null || o.i === undefined ? { image: o.path } : {}) }),
    })),
    settings: {
      size: set.size,
      fit: set.fit,
      focus: set.focus,
      captions: !!set.captions,
      length: set.length ?? null,
      caption_style: normStyle(set.caption_style),
    },
  };
}

export function isDirty(st, draft) {
  if (!st || !draft) return false;
  if (draft.note.trim() || Object.keys(draft.fixes).length) return true;
  return JSON.stringify(buildSaveBody(st, draft)) !== JSON.stringify(buildSaveBody(st, createDraft(st)));
}

/**
 * Derive live timeline tracks directly from the rendered clip + editable draft.
 * Unchanged clips keep exact rendered positions; edited, reordered, or added items show immediately
 * with `rough: true` so the user sees every change before clicking Save and render.
 */
export function deriveTimeline(st, draft) {
  const dirty = isDirty(st, draft);
  const activeClips = draft.clips.filter((c) => !c.removed);
  const segs = [];
  let t = 0;
  let intactPrefix = true;

  activeClips.forEach((c, idx) => {
    const orig = c.i !== null && c.i !== undefined ? st.clips[c.i] : null;
    const changed = clipChanged(st, c);
    const moved = !orig || orig.i !== idx;
    if (changed || moved) intactPrefix = false;
    const fade = idx > 0 && c.transition ? c.transition.d : 0;
    const d = orig && !changed ? orig.d : clipDuration(c);
    const start = intactPrefix && orig ? orig.t : Math.max(0, t - fade);
    const words = said(c)
      ? lead(joinWords((c.words || []).filter((w) => w.k >= c.first && w.k <= c.last).slice(0, 12).map((w) => w.w)) || c.text || "")
      : "";
    segs.push({
      k: c.i,
      draftIndex: draft.clips.indexOf(c),
      t: round3(start),
      d: round3(d),
      card: c.kind === "title",
      fade,
      rough: changed || moved,
      label: c.kind === "title" ? c.title.join(" / ") : `${idx + 1} ${words || c.label || c.source?.split("/").pop() || "clip"}`,
    });
    t = start + d;
  });

  const cardLines = draft.card.map((x) => x.trim()).filter(Boolean);
  if (cardLines.length) {
    const origCard = draft.cardI !== null ? st.clips[draft.cardI] : null;
    const sameCard = origCard && JSON.stringify(origCard.title) === JSON.stringify(cardLines);
    const d = origCard ? origCard.d : 2.0;
    const start = intactPrefix && origCard ? origCard.t : t;
    segs.push({
      k: draft.cardI,
      draftIndex: -1,
      t: round3(start),
      d: round3(d),
      card: true,
      fade: 0,
      rough: !sameCard || !intactPrefix,
      label: cardLines.join(" / "),
    });
    t = start + d;
  }

  const origCard = draft.cardI !== null ? st.clips[draft.cardI] : null;
  const cardTimingUnchanged = Boolean(origCard) === Boolean(cardLines.length);
  const canFitLength = st.simple !== false;
  const lengthChanged = canFitLength && (draft.set.length ?? null) !== (st.settings.length ?? null);
  const speechFitChanged = lengthChanged || (canFitLength && !cardTimingUnchanged && Boolean(draft.set.length));
  if (speechFitChanged) {
    for (const s of segs) s.rough = true;
  }

  const total = !dirty
    ? st.duration
    : (speechFitChanged && draft.set.length > 0 ? round3(draft.set.length) : round3(Math.max(0, t)));
  const overlays = draft.overlays
    .filter((o) => !o.removed && (o.kind !== "text" || o.text.trim()))
    .map((o) => ({
      ...o,
      rough: overlayChanged(st, o),
      end: o.end ?? total,
    }));

  const audio = draft.audio
    .filter((a) => !a.removed)
    .map((a) => {
      const isNew = a.i === null || a.i === undefined;
      const start = a.start ?? 0;
      const end = isNew ? Math.max(start + 0.5, total) : Math.min(total || a.end, a.end);
      return { ...a, start, end, rough: isNew };
    });

  const speechIntact = speechClipsUnchanged(st, draft) && !speechFitChanged;
  const cues = (draft.set.captions || st.caption_file?.captions) && speechIntact ? st.cues : [];
  const timingIntact = speechIntact && cardTimingUnchanged;
  return { segs, overlays, audio, cues, total, dirty, timingIntact };
}

function round3(v) {
  return Math.round(v * 1000) / 1000;
}
