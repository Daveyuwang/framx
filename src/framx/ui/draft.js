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

export function clipDuration(c, orig = null) {
  if (said(c)) {
    const wFirst = c.words?.find((x) => x.k === c.first);
    const wLast = c.words?.find((x) => x.k === c.last);
    if (wFirst && wLast) {
      const wPrev = c.words?.find((x) => x.k === c.first - 1);
      const wNext = c.words?.find((x) => x.k === c.last + 1);
      const sameFirst = orig && c.first === orig.first && orig.in !== undefined;
      const sameLast = orig && c.last === orig.last && orig.out !== undefined;
      const srcIn = sameFirst ? orig.in : Math.max(wPrev ? (wPrev.e + wFirst.s) / 2 : 0, wFirst.s - 0.15);
      const srcOut = sameLast ? orig.out : Math.min(wNext ? (wLast.e + wNext.s) / 2 : Infinity, wLast.e + 0.15);
      return Math.max(0.05, (srcOut - srcIn) / (c.speed || 1));
    }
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
function endCard(st) {
  const last = st.clips.at(-1);
  return last?.kind === "title" && !last.motion ? last : null;
}

export const TEXT_POSITIONS = [
  ["top", "Top"], ["center", "Middle"], ["bottom", "Bottom"],
  ["top-left", "Top left"], ["top-right", "Top right"],
  ["bottom-left", "Bottom left"], ["bottom-right", "Bottom right"],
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
    overlays: st.overlays.map((o) => ({ ...o, position: Array.isArray(o.position) ? [...o.position] : o.position, removed: false })),
    subtitles: (st.subtitles || []).map((line, i) => ({ ...line, i })),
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
  linear: "Constant",
  ease_in: "Slow start",
  ease_out: "Slow end",
  ease_in_out: "Slow start and end",
};

export function eased(p, ease = "ease_in_out") {
  const x = Math.min(1, Math.max(0, p));
  if (ease === "linear") return x;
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
    const e = eased(p, cam.ease || "ease_in_out");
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

export function describeCameraMove(cam) {
  if (!cam || !Array.isArray(cam.from) || !Array.isArray(cam.to)) return "";
  const dx = (Number(cam.to[0]) || 0) - (Number(cam.from[0]) || 0);
  const dy = (Number(cam.to[1]) || 0) - (Number(cam.from[1]) || 0);
  const z1 = Number(cam.to[2]) || 1;
  const dz = z1 - (Number(cam.from[2]) || 1);
  if (Math.abs(dx) < 0.01 && Math.abs(dy) < 0.01 && Math.abs(dz) < 0.02) {
    return z1 > 1.02 ? `Hold ${z1.toFixed(1)}x` : "Fixed frame";
  }
  if (Math.abs(dz) >= 0.02 && Math.abs(dx) < 0.04 && Math.abs(dy) < 0.04) {
    if (dz > 0) return `Push in ${z1.toFixed(1)}x`;
    return z1 <= 1.02 ? "Pull out" : `Pull out to ${z1.toFixed(1)}x`;
  }
  const dir = Math.abs(dx) >= Math.abs(dy)
    ? (dx > 0 ? "Pan right" : "Pan left")
    : (dy > 0 ? "Tilt down" : "Tilt up");
  if (Math.abs(dz) >= 0.05) {
    return dz > 0
      ? `${dir}, push in ${z1.toFixed(1)}x`
      : `${dir}, ${z1 <= 1.02 ? "pull out" : `pull out to ${z1.toFixed(1)}x`}`;
  }
  return dir;
}

export function describeFrameMove(finding) {
  if (!finding) return "Framing";
  if (finding.camera) {
    const cam = describeCameraMove(finding.camera);
    if (cam) return cam;
  }
  const vals = finding.values;
  if (finding.move === "camera" && Array.isArray(vals) && vals.length === 2) {
    const [axis, sign] = vals.map(Number);
    if (axis === 0 && sign < 0) return "Pan left";
    if (axis === 0 && sign > 0) return "Pan right";
    if (axis === 1 && sign < 0) return "Tilt up";
    if (axis === 1 && sign > 0) return "Tilt down";
  }
  if (Array.isArray(vals) && vals.length === 4) {
    const [ax, ay, z0, z1] = vals.map(Number);
    if ([ax, ay, z0, z1].every(Number.isFinite)) {
      if (z1 > z0 + 0.02) return `Push in ${z1.toFixed(1)}x`;
      if (z0 > z1 + 0.02) return z1 <= 1.02 ? "Pull out" : `Pull out to ${z1.toFixed(1)}x`;
      const before = finding.before || {};
      const prevZoom = Array.isArray(before.zoom) ? before.zoom.map(Number).filter(Number.isFinite) : [];
      const maxPrevZoom = prevZoom.length ? Math.max(...prevZoom) : 1;
      if (Math.abs(z0 - 1) < 1e-4 && Math.abs(z1 - 1) < 1e-4 && maxPrevZoom > 1.02) return "Widen framing";
      if (Array.isArray(before.focus) && before.focus.length === 2) {
        const [bx, by] = before.focus.map(Number);
        if (Number.isFinite(bx) && Number.isFinite(by)) {
          const dx = ax - bx;
          const dy = ay - by;
          if (Math.abs(dx) >= 0.04 || Math.abs(dy) >= 0.04) {
            return Math.abs(dx) >= Math.abs(dy)
              ? (dx > 0 ? "Pan right" : "Pan left")
              : (dy > 0 ? "Tilt down" : "Tilt up");
          }
        }
      }
      if (z0 > 1.02) return `Zoom ${z0.toFixed(1)}x`;
    }
  }
  return "Framing";
}

export function parseFps(fps) {
  if (typeof fps === "number") return Number.isFinite(fps) && fps > 0 ? fps : 30;
  if (typeof fps === "string") {
    const parts = fps.split("/");
    if (parts.length === 2) {
      const num = Number(parts[0]);
      const den = Number(parts[1]);
      if (Number.isFinite(num) && Number.isFinite(den) && num > 0 && den > 0) return num / den;
    }
    const n = Number(fps);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return 30;
}

export function previewRangeOffset(previewFrames, fps) {
  if (!Array.isArray(previewFrames) || previewFrames.length !== 2) return 0;
  const start = Number(previewFrames[0]);
  return Number.isFinite(start) && start > 0 ? start / parseFps(fps) : 0;
}

export function previewRangeWindow(previewFrames, fps) {
  if (!Array.isArray(previewFrames) || previewFrames.length !== 2) return null;
  const rate = parseFps(fps);
  const start = Math.max(0, Number(previewFrames[0]) / rate);
  const end = Math.max(start, Number(previewFrames[1]) / rate);
  return Number.isFinite(start) && Number.isFinite(end) ? [start, end] : null;
}

export function previewSeekTime(spans, clipIndex = 0, fraction = 0, offset = 0) {
  if (clipIndex === null || clipIndex === undefined) return 0;
  const span = spans?.[clipIndex] || spans?.[0];
  if (!span) return 0;
  return Math.max(0, span[0] + fraction * (span[1] - span[0]) - offset);
}

function slotTimingUnchanged(st, draft, derived) {
  if (derived?.timingIntact) return true;
  const origClips = endCard(st) ? st.clips.slice(0, -1) : st.clips;
  const active = draft.clips.filter((c) => !c.removed);
  if (active.length !== origClips.length) return false;
  if (!active.every((c, idx) => c.i === origClips[idx].i && !clipTimingChanged(st, c))) return false;
  const origCard = draft.cardI !== null ? st.clips[draft.cardI] : null;
  const cardLines = draft.card.map((x) => x.trim()).filter(Boolean);
  const cardUnchanged = Boolean(origCard) === Boolean(cardLines.length);
  const canFitLength = st.simple !== false;
  const lengthChanged = canFitLength && (draft.set.length ?? null) !== (st.settings.length ?? null);
  return cardUnchanged && !lengthChanged;
}

export function clipPreviewFrames(st, draft, clipIndex, padSec = 0, derived = null) {
  const c = draft?.clips?.[clipIndex];
  if (!st || !c || c.removed) return null;
  const d = derived || deriveTimeline(st, draft);
  const fps = parseFps(st.fps);
  const slotsIntact = slotTimingUnchanged(st, draft, d);
  if (slotsIntact && c.start_frame != null && c.frames > 0) {
    const totalFrames = st.frames || Math.max(1, Math.round((st.duration || d.total || 1) * fps));
    const pad = padSec > 0 ? Math.round(padSec * fps) : 0;
    const a = Math.max(0, c.start_frame - pad);
    const b = Math.min(totalFrames, c.start_frame + c.frames + pad);
    return b > a ? [a, b] : null;
  }
  const seg = d.segs.find((s) => s.draftIndex === clipIndex);
  if (!seg) return null;
  const estTotal = Math.max(1, Math.floor((d.total || st.duration || 1) * fps));
  const a = Math.max(0, Math.floor((seg.t - padSec) * fps));
  const b = Math.min(estTotal, Math.ceil((seg.t + seg.d + padSec) * fps));
  if (a === 0 && b >= estTotal) return null;
  return b > a ? [a, b] : null;
}

export function alternativePreviewFrames(st, draft, clipIndex, derived = null) {
  const c = draft?.clips?.[clipIndex];
  if (!st || !c || c.removed || !c.alternative?.fits) return null;
  const d = derived || deriveTimeline(st, draft);
  if (slotTimingUnchanged(st, draft, d) && Array.isArray(c.alternative.neighbour_frames) && c.alternative.neighbour_frames.length === 2) {
    return [...c.alternative.neighbour_frames];
  }
  return clipPreviewFrames(st, draft, clipIndex, 1, d);
}

export function buildTakePreviewBody(st, draft, clipIndex, take, bounds = null) {
  const copy = cloneDraft(draft);
  if (copy.clips[clipIndex]) copy.clips[clipIndex].take = take;
  return {
    ...buildSaveBody(st, copy),
    version: st.version,
    ...(bounds ? { preview_frames: bounds } : {}),
  };
}

function normCamera(cam) {
  if (!cam || !Array.isArray(cam.from) || !Array.isArray(cam.to)) return null;
  const pt = (p) => [round4(Number(p[0]) || 0), round4(Number(p[1]) || 0), round4(Number(p[2]) || 1)];
  const start = cam.start != null && cam.start !== "" ? round3(Number(cam.start)) : 0;
  const land = cam.land != null && cam.land !== "" ? round3(Number(cam.land)) : null;
  return { from: pt(cam.from), to: pt(cam.to), start, land, ease: cam.ease || "ease_in_out" };
}

export function sameCamera(a, b) {
  const na = normCamera(a);
  const nb = normCamera(b);
  if (!na && !nb) return true;
  if (!na || !nb) return false;
  return na.ease === nb.ease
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
    ...(nc.start > 0 ? { start: nc.start } : {}),
    ...(nc.land !== null ? { land: nc.land } : {}),
  };
}

function sameTransition(a, b) {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return a.type === b.type && Math.abs((a.d ?? 0) - (b.d ?? 0)) < 1e-4;
}

function normClipStory(c) {
  return typeof c?.story === "string" ? c.story.trim() : "";
}

function normOutline(story) {
  return Array.isArray(story) ? story.map((x) => (typeof x === "string" ? x.trim() : "")).filter(Boolean) : [];
}

function clipTimingChanged(st, c) {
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

function titleChanged(c, orig) {
  return c.kind === "title" && (JSON.stringify(c.title) !== JSON.stringify(orig?.title)
    || c.background !== orig?.background || JSON.stringify(c.motion) !== JSON.stringify(orig?.motion));
}

export function clipChanged(st, c) {
  if (clipTimingChanged(st, c)) return true;
  const orig = st.clips[c.i];
  if (titleChanged(c, orig) || normClipStory(c) !== normClipStory(orig)) return true;
  if (!sameCamera(c.camera, orig.camera)) return true;
  return (c.take || "original") !== (orig.take || "original");
}

function subtitleChanged(st, line) {
  const original = st.subtitles?.[line.i];
  return !original || line.start !== original.start || line.end !== original.end || line.text !== original.text;
}

export function subtitleProblem(line, total) {
  if (!line.text.trim()) return "Write a subtitle or remove the empty line.";
  if (line.end <= line.start) return "End must come after start.";
  if (line.start >= total) return "This subtitle starts after the video ends.";
  return "";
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
  const origClips = endCard(st) ? st.clips.slice(0, -1) : st.clips;
  const active = draft.clips.filter((c) => !c.removed);
  if (active.length !== origClips.length) return false;
  return active.every((c, idx) => c.i === origClips[idx].i && !clipTimingChanged(st, c)
    && (c.take || "original") === (origClips[idx].take || "original"));
}

export function buildSaveBody(st, draft) {
  const set = draft.set;
  const was = (i) => st.clips[i];
  const seenOrig = new Set();
  const clips = draft.clips.filter((c) => !c.removed).map((c, pos) => {
    const orig = c.i !== null && c.i !== undefined ? was(c.i) : null;
    const firstOfOrig = c.i === null || c.i === undefined || !seenOrig.has(c.i);
    if (c.i !== null && c.i !== undefined) seenOrig.add(c.i);
    const effTr = pos === 0 ? null : (c.transition || null);
    const origTr = orig ? (orig.transition || null) : null;
    const clipStory = normClipStory(c);
    const origStory = normClipStory(orig);
    const camChanged = !sameCamera(c.camera, orig?.camera);
    const o = {
      ...(orig ? { i: c.i } : c.kind === "title" ? {} : c.kind === "image" ? { image: c.source } : { source: c.source }),
      ...(titleChanged(c, orig) ? { title: c.title, ...(c.motion ? { motion: c.motion, background: c.background } : {}) } : {}),
      ...(!sameTransition(effTr, origTr) ? { transition: effTr } : {}),
      ...(hasSourceRange(c) && (c.speed || 1) !== ((orig && orig.speed) || 1) ? { speed: c.speed } : {}),
      ...(c.j_cut != null ? { j_cut: c.j_cut } : orig?.j_cut != null ? { j_cut: null } : {}),
      ...(c.l_cut != null ? { l_cut: c.l_cut } : orig?.l_cut != null ? { l_cut: null } : {}),
      ...(clipStory ? { story: clipStory } : origStory ? { story: null } : {}),
      ...(camChanged ? { camera: cameraPayload(c.camera) } : {}),
      ...(firstOfOrig && c.take === "alternative" ? { take: "alternative" } : {}),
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

  const draftStory = normOutline(draft.story);
  const origOutline = normOutline(st.story);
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
        } : {}),
      };
    }),
    ...(draft.subtitles.length !== (st.subtitles?.length || 0) || draft.subtitles.some((line, i) =>
      line.i !== i || subtitleChanged(st, line)) ? {
      subtitles: draft.subtitles.map(({ start, end, text }) => ({ start, end, text })),
    } : {}),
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
  const clipAudioRough = new Map();
  const clipPlacements = [];
  let t = 0;
  let intactPrefix = true;

  const seenOrig = new Set();
  activeClips.forEach((c, idx) => {
    const orig = c.i !== null && c.i !== undefined ? st.clips[c.i] : null;
    const firstOfOrig = c.i === null || c.i === undefined || !seenOrig.has(c.i);
    if (c.i !== null && c.i !== undefined) seenOrig.add(c.i);
    const timingChanged = clipTimingChanged(st, c);
    const activeAlt = firstOfOrig && c.take === "alternative";
    const takeChanged = Boolean(orig) && (activeAlt ? "alternative" : "original") !== (orig.take || "original");
    const cameraChanged = !sameCamera(c.camera, orig?.camera);
    const moved = !orig || orig.i !== idx;
    if (timingChanged || moved) intactPrefix = false;
    const fade = idx > 0 && c.transition ? c.transition.d : 0;
    const d = orig && !timingChanged ? orig.d : clipDuration(c, orig);
    const start = intactPrefix && orig ? orig.t : Math.max(0, t - fade);
    const words = said(c)
      ? lead(joinWords((c.words || []).filter((w) => w.k >= c.first && w.k <= c.last).slice(0, 12).map((w) => w.w)) || c.text || "")
      : "";
    const draftIndex = draft.clips.indexOf(c);
    clipAudioRough.set(draftIndex, timingChanged || moved || takeChanged);
    const seg = {
      k: c.i,
      draftIndex,
      num: draftIndex + 1,
      t: round3(start),
      d: round3(d),
      card: c.kind === "title",
      fade,
      rough: timingChanged || moved || takeChanged || cameraChanged || titleChanged(c, orig),
      story: normClipStory(c) || null,
      hasAlternative: Boolean(c.alternative),
      take: c.alternative ? (activeAlt ? "alternative" : "original") : null,
      shotStatus: c.shot?.status || null,
      shotReasons: Array.isArray(c.shot?.reasons) ? c.shot.reasons.map((r) => r.code).filter(Boolean) : [],
      j_cut: c.j_cut ?? null,
      l_cut: c.l_cut ?? null,
      label: c.kind === "title" ? c.title.join(" / ") : `${draftIndex + 1} ${words || c.label || c.source?.split("/").pop() || "clip"}`,
    };
    segs.push(seg);
    if (c.kind === "clip" && c.source && !activeAlt) {
      const [srcIn, srcOut] = clipSourceRange(st, c);
      clipPlacements.push({
        draftIndex,
        origIndex: c.i,
        source: c.source,
        srcIn,
        srcOut,
        t: start,
        d,
        speed: c.speed || 1,
        reverse: Boolean(c.reverse),
      });
    }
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

  const speechIntact = speechClipsUnchanged(st, draft) && !speechFitChanged;
  const timingIntact = speechIntact && cardTimingUnchanged;

  const total = !dirty || timingIntact
    ? st.duration
    : (speechFitChanged && draft.set.length > 0 ? round3(draft.set.length) : round3(Math.max(0, t)));
  const overlays = draft.overlays
    .map((o, draftOverlayIndex) => ({ o, draftOverlayIndex }))
    .filter(({ o }) => !o.removed && (o.kind !== "text" || o.text.trim()))
    .map(({ o, draftOverlayIndex }) => ({
      ...o,
      draftOverlayIndex,
      rough: overlayChanged(st, o),
      end: o.end ?? total,
    }));

  // Supplied lines stay on the output clock, separate from transcribed words.
  const subtitles = draft.subtitles.map((line, index) => ({
    ...line, index, rough: subtitleChanged(st, line),
    problem: subtitleProblem(line, total), end: Math.min(line.end, total),
  })).sort((a, b) => a.start - b.start);
  const cues = (draft.set.captions || st.caption_file?.captions) && speechIntact ? st.cues : [];

  const audio = draft.audio
    .map((a, draftAudioIndex) => ({ a, draftAudioIndex }))
    .filter(({ a }) => !a.removed)
    .map(({ a, draftAudioIndex }) => {
      const orig = a.i !== null && a.i !== undefined ? st.audio[a.i] : null;
      if (a.pin) {
        return { ...resolvePinnedAudio(a, orig, clipPlacements, draft.clips, total, timingIntact), draftAudioIndex };
      }
      const isNew = a.i === null || a.i === undefined;
      const unpinned = Boolean(orig?.pin);
      const hasRange = a.start != null && a.end != null && a.end > a.start;
      const start = hasRange ? a.start : (a.start ?? 0);
      let end;
      if (isNew) {
        end = Math.max(start + 0.5, total);
      } else if (unpinned && !hasRange) {
        const srcDur = a.source_duration ?? orig.source_duration ?? a.anchor?.duration ?? null;
        const rawIn = a.request_in ?? orig.request_in ?? a.anchor?.in ?? a.in ?? 0;
        const speed = a.speed || orig.speed || 1;
        const dur = srcDur != null ? Math.max(0.05, (srcDur - rawIn) / speed) : 0.5;
        end = a.loop ? total : Math.min(total || dur, start + dur);
      } else {
        end = Math.min(total || a.end, a.end);
      }
      end = Math.max(start, end);
      return {
        ...a, draftAudioIndex, start, end: round3(end),
        ...(unpinned ? { lost: false } : {}),
        ownerDraftIndex: null, pinAtOut: null, rough: isNew || unpinned,
      };
    });

  // Per-clip A1 sound spans reflecting J-cut and L-cut overhangs.
  const nonCardSegs = segs.filter((s) => !s.card && s.draftIndex >= 0);
  const rawSpans = nonCardSegs.map((seg) => {
    const c = draft.clips[seg.draftIndex];
    const orig = c?.i !== null && c?.i !== undefined ? st.clips[c.i] : null;
    const sounding = c?.kind === "clip" && !c.mute;
    return {
      seg, c, orig, sounding,
      start: seg.t,
      end: round3(seg.t + seg.d),
      j_cut: 0,
      l_cut: 0,
      audioRough: Boolean(clipAudioRough.get(seg.draftIndex)) || speechFitChanged,
    };
  });
  for (let i = 0; i < rawSpans.length; i++) {
    const cur = rawSpans[i];
    if (!cur.sounding) continue;
    const eligible = (cur.c.speed || 1) === 1 && !cur.c.reverse;
    const prev = i > 0 ? rawSpans[i - 1] : null;
    const next = i + 1 < rawSpans.length ? rawSpans[i + 1] : null;
    const prevAllowsJ = Boolean(prev) && !cur.c.transition?.type && !(prev.l_cut > 0)
      && !(prev.sounding && ((prev.c.speed || 1) !== 1 || prev.c.reverse));
    const nextAllowsL = Boolean(next) && !next.c.transition?.type
      && !(next.sounding && ((next.c.speed || 1) !== 1 || next.c.reverse));
    const jCut = eligible && cur.c.j_cut > 0 && prevAllowsJ ? cur.c.j_cut : 0;
    const lCut = eligible && cur.c.l_cut > 0 && nextAllowsL ? cur.c.l_cut : 0;
    if (jCut) {
      const shifted = Math.max(0, cur.seg.t - jCut);
      cur.start = shifted;
      cur.j_cut = jCut;
      if (prev.sounding) prev.end = Math.max(prev.start, Math.min(prev.end, shifted));
    }
    if (lCut) {
      const shifted = Math.min(total || (cur.seg.t + cur.seg.d + lCut), cur.seg.t + cur.seg.d + lCut);
      cur.end = shifted;
      cur.l_cut = lCut;
      if (next.sounding) next.start = Math.min(next.end, Math.max(next.start, shifted));
    }
  }
  for (let i = 0; i < rawSpans.length; i++) {
    const cur = rawSpans[i];
    if (!cur.sounding || cur.audioRough) continue;
    const prevL = i > 0 ? rawSpans[i - 1].l_cut : 0;
    const origPrevL = cur.orig && cur.orig.i > 0 ? (st.clips[cur.orig.i - 1]?.l_cut || 0) : 0;
    const nextJ = i + 1 < rawSpans.length ? rawSpans[i + 1].j_cut : 0;
    const origNextJ = cur.orig && cur.orig.i + 1 < st.clips.length ? (st.clips[cur.orig.i + 1]?.j_cut || 0) : 0;
    if (Math.abs(prevL - origPrevL) > 1e-4 || Math.abs(nextJ - origNextJ) > 1e-4) {
      cur.audioRough = true;
    }
  }
  const audioSpans = rawSpans
    .filter((x) => x.sounding && x.end > x.start + 1e-4)
    .map((x) => ({
      draftIndex: x.seg.draftIndex,
      k: x.seg.k,
      start: round3(x.start),
      end: round3(x.end),
      cutStart: x.seg.t,
      cutEnd: round3(x.seg.t + x.seg.d),
      j_cut: x.j_cut,
      l_cut: x.l_cut,
      rough: x.audioRough,
    }));

  return { segs, overlays, audio, audioSpans, cues, subtitles, total, dirty, timingIntact };
}

function clipSourceRange(st, c) {
  const orig = c.i !== null && c.i !== undefined ? st.clips[c.i] : null;
  if (said(c)) {
    const sameFirst = orig && c.first === orig.first;
    const sameLast = orig && c.last === orig.last;
    const wFirst = c.words?.find((x) => x.k === c.first);
    const wLast = c.words?.find((x) => x.k === c.last);
    const wPrev = c.words?.find((x) => x.k === c.first - 1);
    const wNext = c.words?.find((x) => x.k === c.last + 1);
    const srcIn = sameFirst ? orig.in : (wFirst ? Math.max(wPrev ? (wPrev.e + wFirst.s) / 2 : 0, wFirst.s - 0.15) : (c.in ?? 0));
    const srcOut = sameLast ? orig.out : (wLast ? Math.min(wNext ? (wLast.e + wNext.s) / 2 : Infinity, wLast.e + 0.15) : (c.out ?? srcIn));
    return [srcIn, Math.max(srcIn, srcOut)];
  }
  return [c.in ?? 0, c.out ?? 0];
}

function resolvePinnedAudio(a, orig, clipPlacements, draftClips, total, timingIntact) {
  const isNew = a.i === null || a.i === undefined;
  const pin = a.pin;
  const fallbackOwner = () => {
    const ancClip = orig?.anchor?.clip ?? a.anchor?.clip ?? null;
    if (ancClip != null) {
      const idx = draftClips.findIndex((c) => !c.removed && c.i === ancClip && c.source === pin.source && c.take !== "alternative");
      return idx >= 0 ? idx : null;
    }
    const idx = draftClips.findIndex((c) => !c.removed && c.source === pin.source && c.take !== "alternative");
    return idx >= 0 ? idx : null;
  };
  const findMatch = () => {
    const strict = clipPlacements.filter((x) => x.source === pin.source
      && (x.reverse ? (x.srcIn + 1e-6 < pin.at && pin.at <= x.srcOut + 1e-6)
        : (x.srcIn - 1e-6 <= pin.at && pin.at < x.srcOut - 1e-6)));
    const loose = strict.length ? strict : clipPlacements.filter((x) => x.source === pin.source
      && x.srcIn - 1e-6 <= pin.at && pin.at <= x.srcOut + 1e-6);
    return loose[0];
  };
  const samePin = Boolean(
    orig
    && JSON.stringify(pin) === JSON.stringify(orig.pin)
    && (a.in ?? 0) === (orig.in ?? 0)
    && Boolean(a.loop) === Boolean(orig.loop)
    && (a.speed || 1) === (orig.speed || 1),
  );
  if (!isNew && timingIntact && samePin) {
    const lost = Boolean(orig.lost);
    const ancClip = orig.anchor?.clip;
    const fastMatch = !lost
      ? ((ancClip != null ? clipPlacements.find((x) => x.origIndex === ancClip) : null) || findMatch())
      : null;
    const ownerDraftIndex = !lost ? (fastMatch?.draftIndex ?? fallbackOwner()) : fallbackOwner();
    const pinAtOut = !lost
      ? (orig.anchor?.resolved_at != null ? round3(orig.anchor.resolved_at) : round3(orig.start ?? 0))
      : null;
    return {
      ...a,
      start: lost ? 0 : (orig.start ?? 0),
      end: lost ? 0 : Math.min(total || orig.end, orig.end),
      in: lost ? (a.request_in ?? orig.request_in ?? 0) : (orig.in ?? 0),
      lost,
      ownerDraftIndex,
      pinAtOut,
      rough: false,
    };
  }
  const match = findMatch();
  if (!match) {
    return { ...a, start: 0, end: 0, lost: true, ownerDraftIndex: fallbackOwner(), pinAtOut: null, rough: isNew || !orig?.lost };
  }
  const playedEnd = match.reverse ? match.srcIn + match.d * match.speed : match.srcOut;
  const atClamped = Math.min(Math.max(pin.at, match.srcIn), playedEnd);
  const tAt = match.reverse
    ? (match.t + match.d) - (atClamped - match.srcIn) / match.speed
    : match.t + (atClamped - match.srcIn) / match.speed;
  const speed = a.speed || orig?.speed || 1;
  const rawIn = a.request_in ?? orig?.request_in ?? a.anchor?.in ?? a.in ?? 0;
  const sync = pin.sync ?? a.anchor?.sync ?? rawIn;
  const leadSec = Math.max(0, (sync - rawIn) / speed);
  let start = tAt - leadSec;
  let cut = rawIn;
  if (start < 0) {
    cut = rawIn + (-start) * speed;
    start = 0;
  }
  const srcDur = a.source_duration ?? orig?.source_duration ?? a.anchor?.duration ?? null;
  let avail;
  if (srcDur != null) {
    if (cut >= srcDur) {
      return { ...a, start: 0, end: 0, lost: true, ownerDraftIndex: fallbackOwner(), pinAtOut: null, rough: isNew || !orig?.lost };
    }
    avail = (srcDur - cut) / speed;
  } else if (orig && !orig.lost && orig.end > orig.start) {
    avail = Math.max(0, ((orig.in ?? rawIn) - cut) / speed + (orig.end - orig.start));
  } else {
    avail = 0.5;
  }
  let endRaw;
  if (pin.until != null) {
    if (!match.reverse && pin.until <= match.srcOut + 1e-6) {
      endRaw = Math.min(total, match.t + (Math.min(pin.until, match.srcOut) - match.srcIn) / match.speed);
    } else {
      endRaw = Math.min(total, match.t + match.d);
    }
    if (!a.loop && srcDur != null) endRaw = Math.min(endRaw, start + avail);
  } else if (a.loop) {
    endRaw = total;
  } else {
    endRaw = Math.min(total, start + avail);
  }
  if (start >= total || endRaw <= start) {
    return { ...a, start: 0, end: 0, lost: true, ownerDraftIndex: fallbackOwner(), pinAtOut: null, rough: isNew || !orig?.lost };
  }
  const sOut = round3(start);
  const eOut = round3(endRaw);
  const moved = isNew || Boolean(orig?.lost)
    || Math.abs(sOut - (orig?.start ?? 0)) > 1e-3 || Math.abs(eOut - (orig?.end ?? 0)) > 1e-3;
  return { ...a, start: sOut, end: eOut, in: round3(cut), lost: false, ownerDraftIndex: match.draftIndex, pinAtOut: round3(tAt), rough: moved };
}

function round3(v) {
  return Math.round(v * 1000) / 1000;
}

function round4(v) {
  return Math.round(v * 10000) / 10000;
}
