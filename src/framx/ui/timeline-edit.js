// All time coordinates are output seconds. Convert once, at the selected source boundary.
import { clipDuration, clipSourceRange, hasSourceRange, parseFps, said, sameCamera } from "./draft.js";
import { cameraBox, cameraTimes, shapeOf } from "./stage-geometry.js";

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const seconds = v => Math.round(v * 1e6) / 1e6;

// Seconds between two labels of the ruler: round in seconds, then in minutes and hours.
export function tickSpacing(pxPerSecond) {
  const gap = 52 / Math.max(.0001, pxPerSecond);
  return [.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200, 1800].find(t => t >= gap) || 3600 * Math.ceil(gap / 3600);
}

// From about a minute on, a cut counts minutes and seconds, as the transport does.
export const countsMinutes = span => span > 64;

export function trackItems(timeline, kind) {
  if (kind === "clips") return timeline.segs.map(s => ({ index: s.draftIndex, start: s.t, end: s.t + s.d }));
  if (kind === "subtitles") return timeline.subtitles;
  if (kind === "overlays") return timeline.overlays.map(o => ({ ...o, index: o.draftOverlayIndex }));
  return timeline.audio.map(a => ({ ...a, index: a.draftAudioIndex }));
}

export function editTarget(st, draft, timeline, kind, index, edge, playhead) {
  const row = draft[kind]?.[index];
  if (!row || row.removed || (kind === "audio" && (row.lost || row.pin))) return null;
  const items = trackItems(timeline, kind);
  const range = items.find(item => item.index === index);
  if (!range || !(range.end > range.start) || (kind === "clips" && row.take === "alternative" && edge !== "move")) return null;
  const stops = new Set([0, timeline.total, playhead]);
  for (const k of ["clips", "audio", "overlays", "subtitles"]) {
    for (const item of k === kind ? items : trackItems(timeline, k)) {
      if ((k === kind && item.index === index) || item.lost) continue;
      stops.add(item.start);
      stops.add(item.end);
      if (k === "audio") for (const t of item.beats || []) stops.add(t);
    }
  }
  return { st, row, items, edge, kind, index, start: range.start, end: range.end, total: timeline.total,
    fps: parseFps(st.fps), stops: [...stops].filter(Number.isFinite).sort((a,b)=>a-b) };
}

function snapDelta(target, delta, tolerance) {
  const { start, end, edge, stops, fps } = target;
  if (tolerance == null) return { delta };
  const anchors = edge === "move" ? [start, end] : [target[edge]];
  let nearest = tolerance;
  let guide;
  let change = Math.round(delta * fps) / fps;
  for (const base of anchors) {
    for (const stop of stops) {
      const diff = stop - (base + delta);
      if (diff > nearest) break;
      if (Math.abs(diff) < nearest) {
        nearest = Math.abs(diff);
        guide = stop;
        change = stop - base;
      }
    }
  }
  return { delta: change, guide };
}

// The shortest shot that framx takes, in whole frames: half a frame or .02 seconds of a video, .04 of a still and half a second of a title.
function shortest(row, fps) {
  const least = { clip: Math.min(.02, .5 / fps) / (row.speed || 1), sequence: 0, title: .5 }[row.kind] ?? .04;
  return Math.max(1, Math.ceil(least * fps - 1e-6)) / fps;
}

// The longest transition into a shot, in seconds. It leaves a frame of both shots, beside the transition before and the one after.
export function longestTransition({ segs }, index, fps) {
  const k = segs.findIndex((s) => s.draftIndex === index), [prev, seg, next] = [segs[k - 1], segs[k], segs[k + 1]];
  if (!prev) return 0;
  const frames = (t) => Math.round(t * fps), room = Math.min(frames(prev.d) - frames(prev.fade), frames(seg.d) - frames(next?.fade || 0));
  return Math.max(0, Math.floor((room - 1) / fps * 100) / 100);
}

function trimClip(target, delta, key) {
  const { st, row, index, items, edge, start, end, fps } = target;
  const head = edge === "start";
  const duration = end - start;
  const next = items[items.findIndex(item => item.index === index) + 1];
  const nextFade = next ? Math.max(0, end - next.start) : 0;
  const min = Math.min(duration, Math.max(shortest(row, fps), 1 / fps + (row.transition?.d || 0) + nextFade));
  const speed = row.speed || 1;
  const original = st.clips[row.i];
  const patch = {};
  if (said(row)) {
    const [a, b] = clipSourceRange(st, row);
    const goal = (head ? a : b) + delta;
    const k = head ? "first" : "last";
    const field = head ? "s" : "e";
    const words = row.words.filter(w => head ? w.k <= row.last : w.k >= row.first);
    if (!words.length) return null;
    patch[k] = key ? clamp(row[k] + Math.sign(delta), words[0].k, words.at(-1).k) :
      words.reduce((best, w) => Math.abs(w[field]-goal) < Math.abs(best[field]-goal) ? w : best).k;
    if (patch[k] === row[k]) return null;
  } else if (hasSourceRange(row)) {
    const bound = row.source_duration || Math.max(row.out, original?.out || 0);
    const left = head !== Boolean(row.reverse);
    const offset = (row.reverse ? -delta : delta) * speed;
    if (left) patch.in = seconds(clamp(row.in + offset, 0, row.out - min * speed));
    else patch.out = seconds(clamp(row.out + offset, row.in + min * speed, bound));
  } else {
    patch.newD = patch.d = seconds(Math.max(min, duration + (head ? -delta : delta)));
  }
  const after = { ...row, ...patch };
  const length = clipDuration(after, original);
  if (length + 1e-5 < min) return null;
  return { patch, start: head ? end - length : start, end: head ? end : start + length };
}

// Produces a small transient geometry patch. Only pointerup adds an undo step.
export function dragResult(target, offset, tolerance = null, key = false) {
  const { kind, row, index, edge, items, start, end, fps, total } = target;
  if (edge === "move" && kind === "clips") {
    const visible = items.filter(s => s.index >= 0);
    const pos = visible.findIndex(s => s.index === index);
    const centre = (start + end) / 2 + offset;
    let destination = pos;
    if (key) destination = clamp(pos + Math.sign(offset), 0, visible.length - 1);
    else {
      // Crossing the midpoint of a neighbour inserts before or after it, including at the ends.
      const handle = offset < 0 ? start + offset : end + offset;
      for (const [i, s] of visible.entries()) {
        const midpoint = (s.start + s.end) / 2;
        if (i < pos && handle <= midpoint) destination = Math.min(destination, i);
        if (i > pos && handle >= midpoint) destination = i;
      }
    }
    const to = visible[destination];
    if (!to || to.index === index) return null;
    return { to: to.index, guide: destination > pos ? to.end : to.start,
      start: centre - (end - start) / 2, end: centre + (end - start) / 2 };
  }

  const { delta, guide } = snapDelta(target, offset, tolerance);
  if (!delta) return null;
  const min = Math.min(end - start, 1 / fps);
  let result;
  if (kind === "clips") result = trimClip(target, delta, key);
  else {
    const duration = end - start;
    let left = start, right = end;
    const media = kind === "audio" || (kind === "overlays" && row.kind === "media" && !row.still);
    const speed = row.speed || 1;
    const input = row.in || 0;
    if (edge === "move") {
      left = clamp(start + delta, 0, total - duration);
      right = left + duration;
    } else if (edge === "start") {
      left = clamp(start + delta, media ? Math.max(0, start - input / speed) : 0, end - min);
    } else {
      const last = media && !row.loop && row.source_duration ? start + (row.source_duration - input) / speed : total;
      right = clamp(end + delta, start + min, Math.min(total, last));
    }
    const patch = { start: seconds(left), end: seconds(right) };
    if (media && edge === "start") patch.in = seconds(Math.max(0, input + (left - start) * speed));
    result = { ...patch, patch };
  }
  if (!result || !Object.entries(result.patch).some(([k, v]) => Math.abs((row[k] ?? -1) - v) > 1e-6)) return null;
  if ([result.start, result.end].some(t => Math.abs(t - guide) < .001)) result.guide = guide;
  return result;
}

export function applyDrag(d, { kind, index }, result) {
  if (result.to != null) {
    const [row] = d.clips.splice(index, 1);
    d.clips.splice(result.to, 0, row);
  } else Object.assign(d[kind][index], result.patch);
}

// The part of a shot's camera move that its frames from `begins` up to `ends` show, as timeline.camera_piece in framx divides it.
function cameraPiece(row, frame, fps, length, begins, ends) {
  const { ease, part: [p0, p1] = [0, 1] } = row.camera, still = { start: 0, land: null, ease };
  const due = (t) => (Math.abs(t * fps - Math.round(t * fps)) < 6e-4 * fps ? Math.round(t * fps) : Math.ceil(t * fps));
  const [first, end] = cameraTimes(row.camera, length / fps, fps).map(due), last = end - 1; // the frames that start and land the move
  const [from, to] = [first, last].map((k) => clamp(k, begins, ends - 1));
  const whole = { picture: row.picture, camera: { ...row.camera, start: first / fps, land: (last + 1) / fps } };
  const widest = cameraBox({ picture: row.picture }, frame)[2];
  const at = (k) => {
    const [x, y, w, h] = cameraBox(whole, frame, k / fps, length / fps, { fps });
    return [x + w / 2, y + h / 2, widest / w];
  };
  if (from === to) return { from: at(from), to: at(from), ...still };
  const share = (k) => seconds(p0 + (p1 - p0) * (k - first) / (last - first));
  return { from: at(from), to: at(to), ...still, start: (from - begins) / fps, ...(to < ends - 1 ? { land: (to + 1 - begins) / fps } : {}),
    ...(ease === "linear" ? {} : { part: [share(from), share(to)] }) };
}

// The two parts of a shot that is cut in two. `since` marks them and says where each starts in the shot, in seconds: framx goes on
// with the zoom or camera of a saved shot from there. A camera move that is not saved yet is divided here.
export function cutInTwo(st, d, row, first, second, past = 0) {
  const since = row.since || 0, orig = st.clips[row.i];
  const a = { ...row, ...first, since };
  const b = { ...structuredClone(row), ...second, since: seconds(since + past), t: undefined, transition: null };
  delete a.l_cut;
  for (const key of ["alternative", "take", "j_cut"]) delete b[key];
  if (row.camera && !sameCamera(row.camera, orig?.camera)) {
    const fps = parseFps(st.fps), [length, left, right] = [row, a, b].map((c) => Math.round(clipDuration(c, orig) * fps));
    const piece = (begins, ends) => cameraPiece(row, shapeOf(st, d), fps, length, begins, ends);
    [a.camera, b.camera] = [piece(0, left), piece(length - right, length)];
  }
  return [a, b];
}

export function splitAt(st, d, timeline, time) {
  const fps = parseFps(st.fps);
  const t = Math.round(time * fps) / fps;
  const seg = timeline.segs.findLast(s => t >= s.t - .0006 && t < s.t + s.d - .0006);
  const row = d.clips[seg?.draftIndex];
  if (!row || row.take === "alternative" || row.motion) return null;
  const count = Math.round((t - seg.t) * fps);
  const left = count / fps;
  const right = (Math.round(seg.d * fps) - count) / fps;
  if (Math.min(left, right) < shortest(row, fps) - .001 / fps || left <= (row.transition?.d || 0)) return null;
  let first, second;
  if (said(row)) {
    const point = clipSourceRange(st, row)[0] + left;
    const words = row.words.filter(w => w.k >= row.first && w.k <= row.last);
    const cuts = words.slice(1).map((w,i) => ({ k: w.k, t: (words[i].e + w.s) / 2 }));
    if (!cuts.length) return null;
    const at = cuts.reduce((best, c) => Math.abs(c.t - point) < Math.abs(best.t - point) ? c : best);
    first = { last: at.k - 1 };
    second = { first: at.k };
  } else if (hasSourceRange(row)) {
    const amount = left * (row.speed || 1);
    const at = seconds(row.reverse ? row.out - amount : row.in + amount);
    if (!(at > row.in && at < row.out)) return null;
    first = row.reverse ? { in: at } : { out: at };
    second = row.reverse ? { out: at } : { in: at };
  } else {
    first = { d: seconds(left), newD: seconds(left) };
    second = { d: seconds(right), newD: seconds(right) };
  }
  return { index: seg.draftIndex, parts: cutInTwo(st, d, row, first, second, left) };
}
