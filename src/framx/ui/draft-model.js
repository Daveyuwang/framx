// Draft state, history, change detection and commit payloads.
// Zero DOM dependencies so it runs identically in the browser and under `node --test`.

import { tx } from "./i18n.js";

// Chinese and Japanese are written without spaces between words.
export const TIGHT = /[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]/;
// A text as the movie draws it: without its emoji, as edit.EMOJI.
export const drawn = (text) => text.replace(/(?:[\p{Emoji_Presentation}\u{1f000}-\u{1faff}][\ufe0f\u200d\u{e0020}-\u{e007f}]*)+ ?/gu, "");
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

// When the first and the last word of a passage start. Their numbers change when the recording is transcribed again.
export const wordStarts = (c) => [c.first, c.last].map((k) => c.words?.find((w) => w.k === k)?.s ?? null);

// What a shot is called: its title, else its file.
export function nameOf(c) {
  return c.kind === "title" ? c.title.join(" / ") : c.source?.split("/").pop() || c.color || tx("ui.clip");
}

export function hasSourceRange(c) {
  return c.kind === "clip" || c.kind === "sequence";
}

// The part of its file that a shot plays. Its first and its last word say where framx cuts beside them.
export function sourceRange(c, orig = null) {
  if (!said(c)) return [c.in ?? 0, c.out ?? 0];
  const cut = (k) => c.words?.find((w) => w.k === k)?.cut;
  const from = c.first === orig?.first ? orig.in : cut(c.first)?.[0] ?? c.in ?? 0;
  const to = c.last === orig?.last ? orig.out : cut(c.last)?.[1] ?? c.out ?? from;
  return [from, Math.max(from, to)];
}

export function clipDuration(c, orig = null) {
  if (!hasSourceRange(c)) return Math.max(.001, c.newD ?? c.d ?? 2);
  const [from, to] = sourceRange(c, orig);
  return Math.max(0, (to - from) / (c.speed || 1)) || .05;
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
  const track = finding.track;
  const hasAt = Number.isFinite(finding.at);
  if (track?.kind === "audio") {
    const audioIndex = draft.audio.findIndex((a) => a.i === track.index && !a.removed);
    return audioIndex < 0 ? [] : [{ audioIndex, t: hasAt ? round3(finding.at) : null }];
  }
  const overlayMatch = !track && typeof finding.detail === "string"
    ? finding.detail.match(/^overlay ([1-9]\d*):/)
    : null;
  const overlayTrackIndex = track?.kind === "overlay"
    ? track.index
    : overlayMatch ? Number(overlayMatch[1]) - 1 : null;
  if (overlayTrackIndex !== null) {
    const overlayIndex = draft.overlays.findIndex((o) => o.i === overlayTrackIndex && !o.removed);
    return overlayIndex < 0 ? [] : [{ overlayIndex, t: hasAt ? round3(finding.at) : null }];
  }
  if (!hasAt) {
    if (track?.kind === "video") {
      const out = [];
      draft.clips.forEach((row, index) => {
        if (!row.removed && row.i === track.index) out.push({ index, t: st.clips[row.i]?.t ?? null });
      });
      if (draft.cardI === track.index && draft.card.some((line) => line.trim())) {
        out.push({ index: -1, t: st.clips[draft.cardI]?.t ?? null });
      }
      return out;
    }
    return [];
  }
  const at = round3(finding.at);
  const until = round3(finding.end ?? at);
  const targets = [];
  function add(index, saved, start, end, savedEnd = saved.end) {
    if (track && track.index !== saved.i) return;
    const t = Math.max(at, start);
    const onEnd = at === end && (at === round3(st.duration) || (track && end === savedEnd));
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
    const soundStart = track?.kind === "video" && saved.j_cut && start === saved.t
      ? round3(Math.max(0, start - saved.j_cut))
      : start;
    const savedEnd = track?.kind === "video" && saved.l_cut ? round3(saved.end + saved.l_cut) : saved.end;
    const soundEnd = track?.kind === "video" && saved.l_cut && end === saved.end ? savedEnd : end;
    add(index, saved, soundStart, soundEnd, savedEnd);
  });
  const card = st.clips[draft.cardI];
  if (card && draft.card.some((line) => line.trim())) add(-1, card, card.t, card.end);
  if (!targets.length && track?.kind === "video") {
    draft.clips.forEach((row, index) => {
      if (!row.removed && row.i === track.index) targets.push({ index, t: at });
    });
    if (card && draft.cardI === track.index && draft.card.some((line) => line.trim())) {
      targets.push({ index: -1, t: at });
    }
  }
  return targets.sort((a, b) => (a.t ?? Infinity) - (b.t ?? Infinity));
}

// A motion title is a regular, reorderable shot even at the end of an edit.
export function endCard(st) {
  const last = st.clips.at(-1);
  return last?.kind === "title" && !last.motion ? last : null;
}

export const TEXT_POSITIONS = [
  ["top", tx("ui.top")], ["center", tx("ui.middle")], ["bottom", tx("ui.bottom")],
  ["top-left", tx("ui.topLeft")], ["top-right", tx("ui.topRight")],
  ["bottom-left", tx("draftModel.bottomLeft")], ["bottom-right", tx("draftModel.bottomRight")],
];

export function createDraft(st) {
  const card = endCard(st);
  const set = {
    ...st.settings,
    focus: Array.isArray(st.settings.focus) ? [...st.settings.focus] : st.settings.focus,
    caption_style: structuredClone(st.settings.caption_style || null),
  };
  if (st.source_size && (!set.size || set.size === st.source_size)) set.size = "source";
  return {
    clips: st.clips
      .filter((c) => c !== card)
      .map((c) => ({
        ...c,
        transition: c.transition ? { ...c.transition } : null,
        ...(c.camera ? { camera: structuredClone(c.camera) } : {}),
        ...(c.hide ? { hide: structuredClone(c.hide) } : {}),
        ...(c.alternative ? { alternative: structuredClone(c.alternative), take: c.take || "original" } : {}),
        removed: false,
      })),
    ...(Array.isArray(st.story) ? { story: [...st.story] } : {}),
    audio: st.audio.map((a) => ({
      ...a,
      ...(a.pin ? { pin: { ...a.pin } } : {}),
      ...(a.anchor ? { anchor: { ...a.anchor } } : {}),
      removed: false,
    })),
    overlays: st.overlays.map((o) => ({ ...o, position: Array.isArray(o.position) ? [...o.position] : o.position,
      ...(o.hide ? { hide: structuredClone(o.hide) } : {}), removed: false })),
    subtitles: (st.subtitles || []).map((line, i) => ({ ...line, i })),
    card: card ? [...card.title] : [],
    cardI: card ? card.i : null,
    fixes: {},
    set,
    note: "",
  };
}

export const aspect = (st, size) => {
  const [w, h] = ((size === "source" ? st.source_size : size) || "").split("x");
  return w / h;
};
export const reshapes = (st, size) => Math.abs(aspect(st, size) / aspect(st, st.settings.size) - 1) >= .02;

// In another shape framx fills the frame as it would in chat until the user chooses: `fit` is null.
export function setShape(st, set, size) {
  if (!reshapes(st, size)) set.fit ??= st.settings.fit;
  else if (!reshapes(st, set.size) && set.fit === st.settings.fit) set.fit = null;
  set.size = size;
}

export const shownFit = (st, set) => set.fit ?? st.other_fit;

// A crop to a much narrower shape follows its subject unless the user points at something.
export const followsCrop = (st, set) => shownFit(st, set) === "crop" && (set.focus === "follow"
  || !set.focus && reshapes(st, set.size) && aspect(st, set.size) < .8 * aspect(st, "source"));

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
  if (cs.preset && !cs.highlight) return cs.preset === "karaoke-highlight";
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
    sync(nextValue) {
      value = nextValue;
      before = latest = null;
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

export const EASE_LABELS = {
  linear: tx("draftModel.constant"),
  ease_in: tx("draftModel.slowStart"),
  ease_out: tx("draftModel.slowEnd"),
  ease_in_out: tx("ui.slowStartAndEnd"),
};

// How far a move is at p, a share of its time. A piece of a longer move goes through only `part` of that one's time.
export function eased(p, ease = "ease_in_out", part = null) {
  const x = Math.min(1, Math.max(0, p));
  if (ease === "linear") return x;
  if (part) {
    const [first, last] = part.map((q) => eased(q, ease));
    return (eased(part[0] + (part[1] - part[0]) * x, ease) - first) / (last - first);
  }
  if (ease === "ease_in") return x ** 3;
  if (ease === "ease_out") return 1 - (1 - x) ** 3;
  return x < 0.5 ? 4 * x ** 3 : 1 - ((2 - 2 * x) ** 3) / 2;
}

export function cameraWindow(picture, frame, point) {
  const [pw, ph] = picture;
  const [w, h] = frame;
  const pa = pw / ph;
  const fa = w / h;
  const [fw, fh] = pa > fa ? [fa / pa, 1.0] : [1.0, pa / fa];
  const z = Math.min(4, Math.max(1, Number(point[2]) || 1));
  const ww = fw / z;
  const wh = fh / z;
  const left = Math.min(Math.max((Number(point[0]) || 0) - ww / 2, 0), 1 - ww);
  const top = Math.min(Math.max((Number(point[1]) || 0) - wh / 2, 0), 1 - wh);
  return [left, top, left + ww, top + wh];
}

export function cameraEnlargement(cam, picture, frame) {
  if (!cam || !picture || !frame || !picture[0] || !picture[1] || !frame[0] || !frame[1]) return 1;
  const first = cameraWindow(picture, frame, cam.from);
  const last = cameraWindow(picture, frame, cam.to);
  const mag = (win) => frame[0] / ((win[2] - win[0]) * picture[0]);
  return Math.max(mag(first), mag(last));
}

export function cameraSpeed(cam, picture, frame, clipDur, fps = 30) {
  if (!cam || !picture || !frame || !picture[0] || !frame[0] || !fps) return { mean: 0, peak: 0 };
  const first = cameraWindow(picture, frame, cam.from);
  const last = cameraWindow(picture, frame, cam.to);
  if (first.every((v, i) => Math.abs(v - last[i]) < 1e-6)) return { mean: 0, peak: 0 };
  const start = Number(cam.start || 0);
  const land = cam.land != null && cam.land !== "" ? Number(cam.land) : clipDur;
  const a = Math.round(start * fps);
  const b = Math.round(land * fps);
  if (b - a < 2) return { mean: 0, peak: 0 };
  const [w, h] = frame;
  let prev = first;
  let sum = 0;
  let peak = 0;
  let count = 0;
  for (let k = a + 1; k < b; k++) {
    const p = (k - a) / (b - 1 - a);
    const e = eased(p, cam.ease || "ease_in_out", cam.part);
    const win = first.map((f, i) => (1 - e) * f + e * last[i]);
    const xs = [0, 2].map((i) => (win[i] - prev[i]) / (win[2] - win[0]));
    const ys = [1, 3].map((i) => ((win[i] - prev[i]) / (win[3] - win[1])) * (h / w));
    let step = 0;
    for (const x of xs) {
      for (const y of ys) step = Math.max(step, Math.hypot(x, y) * fps);
    }
    sum += step;
    if (step > peak) peak = step;
    count += 1;
    prev = win;
  }
  return count ? { mean: sum / count, peak } : { mean: 0, peak: 0 };
}

export function cameraHolds({ from, to }) {
  const delta = (i, fallback = 0) => Math.abs((+to[i] || fallback) - (+from[i] || fallback));
  return delta(0) < .01 && delta(1) < .01 && delta(2, 1) < .02;
}

export function describeCameraMove(cam) {
  if (!cam || !Array.isArray(cam.from) || !Array.isArray(cam.to)) return "";
  const dx = (Number(cam.to[0]) || 0) - (Number(cam.from[0]) || 0);
  const dy = (Number(cam.to[1]) || 0) - (Number(cam.from[1]) || 0);
  const z1 = Number(cam.to[2]) || 1;
  const dz = z1 - (Number(cam.from[2]) || 1);
  if (cameraHolds(cam)) {
    return z1 > 1.02 ? tx("draftModel.holdX", z1.toFixed(1)) : tx("draftModel.fixedFrame");
  }
  if (Math.abs(dz) >= 0.02 && Math.abs(dx) < 0.04 && Math.abs(dy) < 0.04) {
    if (dz > 0) return tx("ui.pushInX", z1.toFixed(1));
    return z1 <= 1.02 ? tx("ui.pullOut") : tx("ui.pullOutToX", z1.toFixed(1));
  }
  const dir = Math.abs(dx) >= Math.abs(dy)
    ? (dx > 0 ? tx("draftModel.panRight") : tx("draftModel.panLeft"))
    : (dy > 0 ? tx("draftModel.tiltDown") : tx("draftModel.tiltUp"));
  if (Math.abs(dz) >= 0.05) {
    return dz > 0
      ? tx("draftModel.pushInX", dir, z1.toFixed(1))
      : `${dir}, ${z1 <= 1.02 ? tx("draftModel.pullOut") : tx("draftModel.pullOutToX", z1.toFixed(1))}`;
  }
  return dir;
}

export function describeFrameMove(finding) {
  if (!finding) return tx("ui.framing");
  if (finding.camera) {
    const cam = describeCameraMove(finding.camera);
    if (cam) return cam;
  }
  const vals = finding.values;
  if (finding.move === "camera" && Array.isArray(vals) && vals.length === 2) {
    const [axis, sign] = vals.map(Number);
    if (axis === 0 && sign < 0) return tx("draftModel.panLeft");
    if (axis === 0 && sign > 0) return tx("draftModel.panRight");
    if (axis === 1 && sign < 0) return tx("draftModel.tiltUp");
    if (axis === 1 && sign > 0) return tx("draftModel.tiltDown");
  }
  if (Array.isArray(vals) && vals.length === 4) {
    const [ax, ay, z0, z1] = vals.map(Number);
    if ([ax, ay, z0, z1].every(Number.isFinite)) {
      if (z1 > z0 + 0.02) return tx("ui.pushInX", z1.toFixed(1));
      if (z0 > z1 + 0.02) return z1 <= 1.02 ? tx("ui.pullOut") : tx("ui.pullOutToX", z1.toFixed(1));
      const before = finding.before || {};
      const prevZoom = Array.isArray(before.zoom) ? before.zoom.map(Number).filter(Number.isFinite) : [];
      const maxPrevZoom = prevZoom.length ? Math.max(...prevZoom) : 1;
      if (Math.abs(z0 - 1) < 1e-4 && Math.abs(z1 - 1) < 1e-4 && maxPrevZoom > 1.02) return tx("draftModel.widenFraming");
      if (Array.isArray(before.focus) && before.focus.length === 2) {
        const [bx, by] = before.focus.map(Number);
        if (Number.isFinite(bx) && Number.isFinite(by)) {
          const dx = ax - bx;
          const dy = ay - by;
          if (Math.abs(dx) >= 0.04 || Math.abs(dy) >= 0.04) {
            return Math.abs(dx) >= Math.abs(dy)
              ? (dx > 0 ? tx("draftModel.panRight") : tx("draftModel.panLeft"))
              : (dy > 0 ? tx("draftModel.tiltDown") : tx("draftModel.tiltUp"));
          }
        }
      }
      if (z0 > 1.02) return tx("ui.zoomX", z0.toFixed(1));
    }
  }
  return tx("ui.framing");
}

function normCamera(cam) {
  if (!cam || !Array.isArray(cam.from) || !Array.isArray(cam.to)) return null;
  const pt = (p) => [round4(Number(p[0]) || 0), round4(Number(p[1]) || 0), round4(Number(p[2]) || 1)];
  const start = cam.start != null && cam.start !== "" ? round3(Number(cam.start)) : 0;
  const land = cam.land != null && cam.land !== "" ? round3(Number(cam.land)) : null;
  return { from: pt(cam.from), to: pt(cam.to), start, land, ease: cam.ease || "ease_in_out", ...(cam.part ? { part: cam.part } : {}) };
}

export function sameCamera(a, b) {
  const na = normCamera(a);
  const nb = normCamera(b);
  if (!na && !nb) return true;
  if (!na || !nb) return false;
  return na.ease === nb.ease && String(na.part) === String(nb.part)
    && Math.abs(na.start - nb.start) < 1e-3
    && (na.land === null) === (nb.land === null)
    && (na.land === null || Math.abs(na.land - nb.land) < 1e-3)
    && na.from.every((v, i) => Math.abs(v - nb.from[i]) < 1e-4)
    && na.to.every((v, i) => Math.abs(v - nb.to[i]) < 1e-4);
}

function cameraPayload(cam) {
  const nc = normCamera(cam);
  if (!nc) return null;
  return {
    from: nc.from,
    to: nc.to,
    ease: nc.ease,
    ...(nc.part ? { part: nc.part } : {}),
    ...(nc.start > 0 ? { start: nc.start } : {}),
    ...(nc.land !== null ? { land: nc.land } : {}),
  };
}

function sameTransition(a, b) {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return a.type === b.type && Math.abs((a.d ?? 0) - (b.d ?? 0)) < 1e-4;
}

export function normClipStory(c) {
  return typeof c?.story === "string" ? c.story.trim() : "";
}

function normOutline(story) {
  return Array.isArray(story) ? story.map((x) => (typeof x === "string" ? x.trim() : "")).filter(Boolean) : [];
}

// The transition into each shot. One that shorter times leave no room for gets shorter with them, or goes.
export function fittingTransitions(st, draft) {
  const fps = +st.fps || 30, frames = (t) => Math.round(t * fps), out = new Map();
  let room = 0, changed = false; // of the shot before, in frames
  for (const c of draft.clips.filter((row) => !row.removed)) {
    const now = clipTimingChanged(st, c), long = frames(clipDuration(c, st.clips[c.i])), asked = c.transition ? frames(c.transition.d) : 0;
    const most = Math.floor((Math.min(room, long) - 1) / fps * 100) / 100, short = asked > frames(most) && (now || changed);
    const fits = !short ? c.transition : most >= .1 ? { ...c.transition, d: most } : null;
    out.set(c, out.size ? fits : c.transition);
    [room, changed] = [long - (fits ? frames(fits.d) : 0), now];
  }
  return out;
}

export function clipTimingChanged(st, c) {
  if (c.i === null || c.i === undefined) return true;
  const orig = st.clips[c.i];
  if (!orig || c.removed) return true;
  if ((c.speed || 1) !== (orig.speed || 1)) return true;
  if (!sameTransition(c.transition, orig.transition)) return true;
  if ((c.j_cut ?? null) !== (orig.j_cut ?? null) || (c.l_cut ?? null) !== (orig.l_cut ?? null)) return true;
  if (said(c)) return c.first !== orig.first || c.last !== orig.last;
  if (hasSourceRange(c)) return Math.abs(c.in - orig.in) > 1e-4 || Math.abs(c.out - orig.out) > 1e-4;
  return c.newD !== undefined && Math.abs(c.newD - orig.d) > 1e-4;
}

export function titleChanged(c, orig) {
  return c.kind === "title" && (JSON.stringify(c.title) !== JSON.stringify(orig?.title)
    || c.background !== orig?.background || JSON.stringify(c.motion) !== JSON.stringify(orig?.motion));
}

// The parts of a clip's file that play silent, in seconds of the file.
export const isSilent = (row, t) => (row.mute_at || []).some(([from, to]) => t >= from && t <= to);
export const silenceChanged = (c, orig) => JSON.stringify(c.mute_at || []) !== JSON.stringify(orig?.mute_at || []);

// A word with up to .05 s around it, never past the middle of the pause beside it.
export function wordSpan(words, w) {
  const j = words.findIndex((x) => x.k === w.k), before = words[j - 1], after = words[j + 1];
  return [Math.max(0, w.s - .05, before ? (before.e + w.s) / 2 : 0),
    Math.min(w.e + .05, after ? (w.e + after.s) / 2 : Infinity)].map((t) => Math.round(t * 1000) / 1000);
}

export function setSilent(c, [from, to], on) {
  const parts = on ? [...(c.mute_at || []), [from, to]].sort((a, b) => a[0] - b[0])
    : (c.mute_at || []).flatMap(([a, b]) => (b <= from || a >= to ? [[a, b]]
      : [[a, from], [to, b]].filter(([x, y]) => y - x > .06))); // less is the pause beside the word
  const joined = [];
  for (const [a, b] of parts) {
    const last = joined.at(-1);
    if (last && a - last[1] < .02) last[1] = Math.max(last[1], b);
    else joined.push([a, b]);
  }
  if (joined.length) c.mute_at = joined;
  else delete c.mute_at;
}

const NOTHING = { faces: false, areas: [] };
export const LEAST_AREA = .02; // share of the picture on each side

export const hideChanged = (row, orig) => (orig ? JSON.stringify(row.hide || NOTHING) !== JSON.stringify(orig.hide || NOTHING) : Boolean(row.hide));

// What another use of the same file hides, for a new part of it.
export function hiddenIn(draft, path) {
  const row = [...draft.clips, ...draft.overlays].find((x) => (x.source || x.path) === path && (x.hide?.faces || x.hide?.areas.length));
  return row ? { hide: structuredClone(row.hide) } : {};
}

// An area pulled along, or by one of its corners, inside the picture.
export function pulledArea([x, y, w, h], dx, dy, corner = "") {
  const inside = (v, low, high) => Math.min(high, Math.max(low, v));
  let [left, top, right, bottom] = [x, y, x + w, y + h];
  if (!corner) {
    [dx, dy] = [inside(dx, -left, 1 - right), inside(dy, -top, 1 - bottom)];
    [left, top, right, bottom] = [left + dx, top + dy, right + dx, bottom + dy];
  } else {
    if (corner.includes("w")) left = inside(left + dx, 0, right - LEAST_AREA);
    else right = inside(right + dx, left + LEAST_AREA, 1);
    if (corner.includes("n")) top = inside(top + dy, 0, bottom - LEAST_AREA);
    else bottom = inside(bottom + dy, top + LEAST_AREA, 1);
  }
  [left, top, right, bottom] = [left, top, right, bottom].map(round3);
  return [left, top, round3(right - left), round3(bottom - top)];
}

const MOTION = ["stabilize", "smooth"];
export const motionChanged = (c, orig) => MOTION.some((key) => !!c[key] !== !!orig?.[key]);

// Slow footage repeats its pictures when it has too few for every frame. framx can draw the ones between.
export const canSmooth = (st, c) => ((c.speed || 1) < 1 || !!c.smooth) && c.source_fps > 0 && c.source_fps * (c.speed || 1) < .95 * st.fps;

export function clipChanged(st, c) {
  if (clipTimingChanged(st, c)) return true;
  const orig = st.clips[c.i];
  if (titleChanged(c, orig) || normClipStory(c) !== normClipStory(orig)) return true;
  if (motionChanged(c, orig) || silenceChanged(c, orig) || hideChanged(c, orig)) return true;
  if (!sameCamera(c.camera, orig.camera)) return true;
  return (c.take || "original") !== (orig.take || "original");
}

// One part of a shot that moves and was cut in two. framx works out which part of the move it shows.
export const isPart = (st, c) => c.since != null && Boolean(st.clips[c.i]?.zoom || st.clips[c.i]?.camera);

export function subtitleChanged(st, line) {
  const original = st.subtitles?.[line.i];
  return !original || line.start !== original.start || line.end !== original.end || line.text !== original.text;
}

export function subtitleProblem(line, total) {
  if (!line.text.trim()) return tx("draftModel.writeASubtitleOrRemoveThe");
  if (line.end <= line.start) return tx("draftModel.endMustComeAfterStart");
  if (line.start >= total) return tx("draftModel.thisSubtitleStartsAfterTheVideo");
  return "";
}

// The parts of a title's look that differ from the saved title. A box taken away is sent as "none".
export function changedLook(orig, o) {
  const text = v => String(v ?? "").toLowerCase();
  return Object.fromEntries(["size", "color", "background", "bold"]
    .filter(k => text(o[k]) !== text(orig?.[k])).map(k => [k, o[k] ?? "none"]));
}

// Where the user put a title or picture in a shape that the saved edit does not have. In other shapes it stays where it was.
export const placedHere = (st, d, o) => (o.layout?.shape === d.set.size && reshapes(st, d.set.size) ? o.layout : null);

// Put one somewhere. `shown` is the layer as the frame shows it, so what the user leaves alone stays as it looks.
export function putLayer(st, d, index, values, shown) {
  const row = d.overlays[index];
  if (!reshapes(st, d.set.size)) { Object.assign(row, values); return; }
  const { position, size, box, region } = shown;
  row.layout = { shape: d.set.size, ...(row.kind === "text" ? { position, size } : { box, ...(region ? { region } : {}) }), ...values };
}

export function overlayChanged(st, o) {
  if (o.i === null || o.i === undefined) return true;
  const orig = st.overlays[o.i];
  if (!orig || o.removed || hideChanged(o, orig)) return true;
  if (o.kind !== "text") {
    return Math.abs(o.start - orig.start) > 1e-4 || Math.abs(o.end - orig.end) > 1e-4
      || o.in !== orig.in || JSON.stringify(o.box) !== JSON.stringify(orig.box) || (o.blend || "normal") !== (orig.blend || "normal");
  }
  return (o.text || "").trim() !== (orig.text || "").trim() || Object.keys(changedLook(orig, o)).length > 0
    || Math.abs(o.start - orig.start) > 1e-4
    || Math.abs(o.end - orig.end) > 1e-4
    || JSON.stringify(o.position) !== JSON.stringify(orig.position);
}

export function speechClipsUnchanged(st, draft) {
  const origClips = endCard(st) ? st.clips.slice(0, -1) : st.clips;
  const active = draft.clips.filter((c) => !c.removed);
  if (active.length !== origClips.length) return false;
  return active.every((c, idx) => c.i === origClips[idx].i && !clipTimingChanged(st, c)
    && (c.take || "original") === (origClips[idx].take || "original"));
}

// Whether the sound of a shot can go over the cut before it (a J-cut) and after it (an L-cut), among the shots in their order.
export function overhangs(rows, k) {
  const sounds = (c) => c?.kind === "clip" && !c.mute, retimed = (c) => sounds(c) && ((c.speed || 1) !== 1 || c.reverse);
  const own = (i) => sounds(rows[i]) && !retimed(rows[i]);
  const after = (i) => own(i) && Boolean(rows[i + 1]) && !rows[i + 1].transition?.type && !retimed(rows[i + 1]);
  const before = k > 0 && own(k) && !rows[k].transition?.type && !retimed(rows[k - 1]) && !(rows[k - 1].l_cut > 0 && after(k - 1));
  return { j_cut: before, l_cut: after(k) };
}

// The rows of a draft that a save sends, in its order. A card without a word is left out.
export const sentClips = (draft) => draft.clips.filter((c) => !c.removed && !c.title?.every((line) => !line.trim()));
// Whether a shot is the only one left. framx makes no movie without one.
export const onlyShot = (draft, shot) => !shot.removed && sentClips(draft).every((c) => c === shot);
export const sentLayers = (draft) => draft.overlays.filter((o) => !o.removed && (o.kind !== "text" || o.text.trim()));

function sentPlace(place) {
  if (!place) return {};
  const { shape: _, ...layout } = place;
  return { layout };
}

// Whether a saved track still has no end of its own, so that it plays on when the movie gets longer.
export const playsOn = (st, a) => Boolean(a.plays_on) && a.end === st.audio[a.i]?.end;

export function buildSaveBody(st, draft) {
  const set = draft.set;
  const was = (i) => st.clips[i];
  const seenOrig = new Set();
  const card = draft.card.map((x) => x.trim()).filter(Boolean);
  const sent = sentClips(draft), rows = [...sent, ...(card.length ? [{ kind: "title" }] : [])], fits = fittingTransitions(st, draft);
  const clips = sent.map((c, pos) => {
    const orig = c.i !== null && c.i !== undefined ? was(c.i) : null;
    const firstOfOrig = c.i === null || c.i === undefined || !seenOrig.has(c.i);
    if (c.i !== null && c.i !== undefined) seenOrig.add(c.i);
    const effTr = pos === 0 ? null : fits.get(c) || null;
    const origTr = orig ? (orig.transition || null) : null;
    const clipStory = normClipStory(c);
    const origStory = normClipStory(orig);
    const camChanged = !sameCamera(c.camera, orig?.camera);
    const can = overhangs(rows, pos); // another change to the cut can rule out what the user set there
    const split = (key) => (c[key] != null && (can[key] || c[key] === orig?.[key]) ? { [key]: c[key] }
      : orig?.[key] != null ? { [key]: null } : {});
    const o = {
      ...(orig ? { i: c.i } : c.kind === "title" ? {} : c.kind === "image" ? { image: c.source } : { source: c.source }),
      ...(titleChanged(c, orig) ? { title: c.title, ...(c.motion ? { motion: c.motion, background: c.background } : {}) } : {}),
      ...(!sameTransition(effTr, origTr) ? { transition: effTr } : {}),
      ...(hasSourceRange(c) && (c.speed || 1) !== ((orig && orig.speed) || 1) ? { speed: c.speed } : {}),
      ...split("j_cut"),
      ...split("l_cut"),
      ...(clipStory ? { story: clipStory } : origStory ? { story: null } : {}),
      ...(camChanged ? { camera: cameraPayload(c.camera) } : {}),
      ...Object.fromEntries(MOTION.filter((key) => !!c[key] !== !!orig?.[key]).map((key) => [key, !!c[key]])),
      ...(silenceChanged(c, orig) ? { mute_at: c.mute_at || null } : {}),
      ...(hideChanged(c, orig) ? { hide: c.hide || NOTHING } : {}),
      ...(firstOfOrig && c.take === "alternative" ? { take: "alternative" } : {}),
    };
    const part = isPart(st, c) ? { ...o, since: c.since } : o;
    if (said(c)) return orig && c.first === orig.first && c.last === orig.last ? o : { ...part, first: c.first, last: c.last, on: wordStarts(c) };
    if (hasSourceRange(c)) {
      return orig && Math.abs(orig.in - c.in) < 1e-4 && Math.abs(orig.out - c.out) < 1e-4 ? o : { ...part, in: c.in, out: c.out };
    }
    if (!orig) return { ...o, ...(c.kind === "freeze" ? { at: c.at } : {}), duration: c.newD ?? c.d };
    return c.newD === undefined || Math.abs(orig.d - c.newD) < 1e-4 ? o : { ...part, duration: c.newD };
  });
  if (card.length) clips.push(draft.cardI === null ? { title: card } : { i: draft.cardI, title: card });

  const normStyle = (cs) => {
    if (!cs) return null;
    const cleaned = {};
    for (const [k, v] of Object.entries(cs)) if (v !== null && v !== undefined && v !== "") cleaned[k] = v;
    return Object.keys(cleaned).length ? cleaned : null;
  };

  const draftStory = normOutline(draft.story);
  const origOutline = normOutline(st.story);
  const lines = draft.subtitles.filter((line) => !line.removed);
  return {
    clips,
    ...(draftStory.length ? { story: draftStory } : origOutline.length ? { story: null } : {}),
    fixes: Object.values(draft.fixes),
    note: draft.note.trim(),
    audio: draft.audio.filter((a) => !a.removed).map((a) => {
      const orig = a.i !== null && a.i !== undefined ? st.audio[a.i] : null;
      const unpin = !a.pin && Boolean(orig?.pin);
      const hasRange = a.start != null && a.end != null && a.end > a.start;
      const origReqIn = orig?.request_in ?? orig?.in ?? 0;
      const trimmed = hasRange && (!orig || a.start !== orig.start || a.end !== orig.end || a.in !== orig.in);
      return {
        ...(a.i === null || a.i === undefined ? { source: a.source } : { i: a.i }),
        fade_out: a.fade_out,
        ...(a.under !== null && a.under !== undefined ? { under: a.under, duck: a.duck } : { gain: a.gain }),
        ...(a.pin ? { pin: { ...a.pin } } : unpin ? {
          pin: null,
          ...(hasRange
            ? {
              start: a.start,
              end: a.end,
              ...(a.in != null && Math.abs(a.in - origReqIn) > 1e-4 ? { in: a.in } : {}),
            }
            : !orig.lost && a.start == null && a.end == null
              ? { start: 0, ...(a.in != null && Math.abs(a.in - origReqIn) > 1e-4 ? { in: a.in } : {}) }
              : {}),
        } : trimmed ? { start: a.start, ...(playsOn(st, a) ? {} : { end: a.end }), ...(a.in != null ? { in: a.in } : {}) } : {}),
        ...(!orig && a.role ? { role: a.role } : {}),
      };
    }),
    ...(lines.length !== (st.subtitles?.length || 0) || lines.some((line, i) =>
      line.i !== i || subtitleChanged(st, line)) ? {
      subtitles: lines.map(({ start, end, text }) => ({ start, end, text })),
      // Only send the original slot while both ends still follow the shot. A hand move wins.
      followed_subtitles: lines.map(({ i, start, end, placed }) =>
        placed?.start === start && placed?.end === end ? i ?? null : null),
      typed_subtitles: lines.flatMap((line, i) => {
        const saved = st.subtitles?.[line.i];
        return saved?.typed || line.text !== (line.kept ?? saved?.text) ? [i] : [];
      }),
    } : {}),
    overlays: sentLayers(draft).map((o) => ({
      ...(o.i === null || o.i === undefined ? {} : { i: o.i }),
      ...sentPlace(placedHere(st, draft, o)),
      ...(o.kind === "text" ? { text: o.text.trim(), start: o.start, end: o.end, position: o.position, ...changedLook(st.overlays[o.i], o) }
        : { start: o.start, end: o.end,
          // a box left as it was stays the timeline's own, which may move between two boxes
          ...(o.i === null || o.i === undefined || JSON.stringify(o.box) !== JSON.stringify(st.overlays[o.i]?.box) ? { box: o.box } : {}),
          ...(o.kind === "media" && (o.blend || "normal") !== (st.overlays[o.i]?.blend || "normal") ? { blend: o.blend || "normal" } : {}),
          ...(o.in != null && o.in !== st.overlays[o.i]?.in ? { in: o.in } : {}),
          ...(hideChanged(o, st.overlays[o.i]) ? { hide: o.hide || NOTHING } : {}),
          ...(o.i === null || o.i === undefined ? o.still === false ? { source: o.path, ...(o.fit ? { fit:o.fit } : {}) } : { image: o.path } : {}) }),
    })),
    settings: {
      size: set.size === "source" ? st.source_size : set.size, // as shown, also when another shot comes first now
      fit: set.fit,
      focus: set.focus,
      captions: !!set.captions,
      ...(Boolean(set.voice_clean) !== Boolean(st.settings.voice_clean) ? {voice_clean:Boolean(set.voice_clean)} : {}),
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

export function round3(v) {
  return Math.round(v * 1000) / 1000;
}

function round4(v) {
  return Math.round(v * 10000) / 10000;
}
