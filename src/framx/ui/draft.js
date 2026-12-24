// Preview clocks, source positions and track geometry. Pure functions, no DOM.
import {
  aspect, buildSaveBody, clipDuration, clipTimingChanged, cloneDraft, endCard, fittingTransitions, hasSourceRange, hideChanged, isDirty, isPart, joinWords, lead,
  nameOf, normClipStory, overhangs, overlayChanged, placedHere, playsOn, reshapes, round3, said, sameCamera, silenceChanged, sourceRange,
  speechClipsUnchanged, subtitleChanged, subtitleProblem, titleChanged,
} from "./draft-model.js";
export * from "./draft-model.js";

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

// The movie's frame at a time. A time rounded to milliseconds still means its frame.
export const frameAt = (t, fps) => Math.floor((t + .0006) * fps);
// The first frame from a time on, where a layer that starts then begins to show.
export const nextFrame = (t, fps) => Math.ceil((t - .0006) * fps) / fps;
// Where a player has to stop to show the frame at a time. At the exact start of a frame it can still show the one before.
export const inFrame = (t, fps) => Math.max(t, frameAt(t, fps) && frameAt(t, fps) / fps + .0002);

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

/**
 * Derive live timeline tracks directly from the rendered clip + editable draft.
 * Unchanged clips keep exact rendered positions; edited, reordered, or added items show immediately
 * with `rough: true` so the user sees every change before clicking Save and render.
 */
// The nearest whole number and, as in framx, the even one of two that are equally near.
function nearest(x) {
  const whole = Math.round(x);
  return whole % 2 && Math.abs(x - whole) > .5 - 1e-6 ? whole + Math.sign(x - whole) : whole;
}

export function deriveTimeline(st, draft) {
  const dirty = isDirty(st, draft);
  const activeClips = draft.clips.filter((c) => !c.removed);
  const framed = !reshapes(st, draft.set.size) && alike(draft.set, st.settings, ["fit", "focus"]);
  const segs = [];
  const clipAudioRough = new Map();
  const clipPlacements = [];
  // As in the movie: the lengths add up exactly, and each shot ends on the frame nearest its end.
  const fps = parseFps(st.fps), frame = (x) => nearest(x * fps), fits = fittingTransitions(st, draft);
  let t = 0, ended = 0;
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
    const fade = idx > 0 && fits.get(c)?.d || 0;
    const from = intactPrefix ? frame(orig.t) : Math.max(0, ended - frame(fade));
    t += (orig && !timingChanged && !hasSourceRange(c) ? orig.d : clipDuration(c, orig)) - frame(fade) / fps;
    ended = intactPrefix ? frame(orig.t + orig.d) : Math.max(from + 1, frame(t));
    if (frame(t) !== ended) t = ended / fps;
    const start = from / fps, d = (ended - from) / fps;
    const words = said(c)
      ? lead(joinWords((c.words || []).filter((w) => w.k >= c.first && w.k <= c.last).slice(0, 12).map((w) => w.w)) || c.text || "")
      : "";
    const draftIndex = draft.clips.indexOf(c);
    clipAudioRough.set(draftIndex, timingChanged || moved || takeChanged || silenceChanged(c, orig));
    const seg = {
      k: c.i,
      draftIndex,
      num: draftIndex + 1,
      t: round3(start),
      d: round3(d),
      card: c.kind === "title",
      fade,
      rough: timingChanged || moved || takeChanged || cameraChanged || titleChanged(c, orig) || hideChanged(c, orig),
      story: normClipStory(c) || null,
      hasAlternative: Boolean(c.alternative),
      take: c.alternative ? (activeAlt ? "alternative" : "original") : null,
      shotStatus: c.shot?.status || null,
      shotReasons: Array.isArray(c.shot?.reasons) ? c.shot.reasons.map((r) => r.code).filter(Boolean) : [],
      j_cut: c.j_cut ?? null,
      l_cut: c.l_cut ?? null,
      label: c.kind === "title" ? nameOf(c) : `${draftIndex + 1} ${words || nameOf(c)}`,
      view: framed && orig?.view || null, // as framx framed the shot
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
  });

  const cardLines = draft.card.map((x) => x.trim()).filter(Boolean);
  if (cardLines.length) {
    const origCard = draft.cardI !== null ? st.clips[draft.cardI] : null;
    const sameCard = origCard && JSON.stringify(origCard.title) === JSON.stringify(cardLines);
    const from = ended;
    ended = Math.max(from + 1, frame(t + (origCard ? origCard.d : 2.5)));
    segs.push({
      k: draft.cardI,
      draftIndex: -1,
      t: round3(from / fps),
      d: round3((ended - from) / fps),
      card: true,
      fade: 0,
      rough: !sameCard || !intactPrefix,
      label: cardLines.join(" / "),
    });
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
    : (speechFitChanged && draft.set.length > 0 ? round3(draft.set.length) : round3(ended / fps));
  const overlays = draft.overlays
    .map((o, draftOverlayIndex) => ({ o, draftOverlayIndex }))
    .filter(({ o }) => !o.removed && (o.kind !== "text" || o.text.trim()))
    .map(({ o, draftOverlayIndex }) => ({
      ...o,
      draftOverlayIndex,
      rough: overlayChanged(st, o),
      end: o.end ?? total,
      ...(o.end_offset && o.start === st.overlays[o.i]?.start && o.end === st.overlays[o.i]?.end ?
        { start: Math.max(0, total - o.end_offset), end: total } : {}),
    }));

  // Supplied lines stay on the output clock, separate from transcribed words.
  const subtitles = draft.subtitles.map((line, index) => ({
    ...line, index, rough: subtitleChanged(st, line),
    problem: subtitleProblem(line, total), end: Math.min(line.end, total),
  })).filter((line) => !line.removed).sort((a, b) => a.start - b.start);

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
      const on = total > st.duration && playsOn(st, a);
      let end;
      if (isNew || on) {
        const available = a.source_duration && !a.loop ? (a.source_duration - (a.in || 0)) / (a.speed || 1) : total;
        end = Math.min((on ? null : a.end) ?? total, start + available, total);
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
        ownerDraftIndex: null, pinAtOut: null, rough: isNew || unpinned ||
          a.start !== orig.start || a.end !== orig.end || a.in !== orig.in,
      };
    })
    .map((a) => ({ ...a, saved: savedTrack(st, a) }));

  // The saved lines hold until the speech under them moves: a clip, narration, or a talk in a split screen.
  const moved = (st.track_speech || []).some(({ kind, i }) => {
    const was = st[kind][i], now = { audio, overlays }[kind].find((x) => x.i === i);
    return !now || ["start", "end", "in"].some((key) => Math.abs((now[key] ?? 0) - (was[key] ?? 0)) > .0015);
  });
  const cues = (draft.set.captions || st.caption_file?.captions) && speechIntact && !moved ? st.cues : [];

  // Per-clip A1 sound spans reflecting J-cut and L-cut overhangs.
  const rows = [...activeClips, ...(cardLines.length ? [{ kind: "title" }] : [])];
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
    const cur = rawSpans[i], prev = rawSpans[i - 1], next = rawSpans[i + 1];
    if (!cur.sounding) continue;
    const can = overhangs(rows, rows.indexOf(cur.c));
    const jCut = can.j_cut && cur.c.j_cut > 0 ? cur.c.j_cut : 0;
    const lCut = can.l_cut && cur.c.l_cut > 0 ? cur.c.l_cut : 0;
    if (jCut) {
      const shifted = Math.max(0, cur.seg.t - jCut);
      cur.start = shifted;
      cur.j_cut = jCut;
      if (prev?.sounding) prev.end = Math.max(prev.start, Math.min(prev.end, shifted));
    }
    if (lCut) {
      const shifted = Math.min(total || (cur.seg.t + cur.seg.d + lCut), cur.seg.t + cur.seg.d + lCut);
      cur.end = shifted;
      cur.l_cut = lCut;
      if (next?.sounding) next.start = Math.min(next.end, Math.max(next.start, shifted));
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
      saved: savedSound(st, x),
    }));

  return { segs, overlays, audio, audioSpans, cues, subtitles, total, dirty, timingIntact };
}

export const alike = (a, b, keys) => keys.every((key) => JSON.stringify(a[key]) === JSON.stringify(b[key]));

// Whether only framx knows how it will frame a draft: in another shape, with another fill or focus, when a shot is new or a frame is
// held, and when a shot that moves was cut in two.
export function unframed(st, { clips, set }) {
  const apart = ([w, h]) => Math.abs(w / h / aspect(st, set.size) - 1) >= .02;
  return reshapes(st, set.size) || !alike(set, st.settings, ["fit", "focus"]) || clips.some((c) => !c.removed && (isPart(st, c)
    || (c.i ?? null) === null && c.picture && !c.camera && (c.kind === "freeze" || apart(c.picture))));
}

// Whether only framx knows the lines of a draft's captions: the speech under the saved ones moved, or a word was corrected.
export const recaptioned = (st, { clips, set, fixes }, { cues }) => Boolean(set.captions) && (!cues.length || Object.keys(fixes).length > 0)
  && (st.track_speech?.length > 0 || clips.some((c) => !c.removed && said(c)));

// The parts of a draft, and of what a save sends, that hold speech.
export const speechIn = (st) => ["clips", "audio", "fixes", ...(st.track_speech?.some((x) => x.kind === "overlays") ? ["overlays"] : [])];

// The timeline of such a draft, with the part of each shot's picture that the frame shows (`view`, or the `camera` that moves over it),
// the lines of its captions and, in another shape, where each layer sits. `laid` is framx's last answer: the draft it was made for, and
// what it says of each row that was sent. It holds for what has not changed since, until the next one comes. A trim leaves one end of a
// shot where it was.
export function laidOut(st, draft, timeline, laid) {
  const reframed = unframed(st, draft), reworded = recaptioned(st, draft, timeline);
  if (!reframed && !reworded) return timeline;
  const fits = laid && alike(laid.draft.set, draft.set, ["size"]), framed = reframed && fits && alike(laid.draft.set, draft.set, ["fit", "focus"]);
  const segs = timeline.segs.map((seg) => {
    const row = draft.clips[seg.draftIndex];
    if (!framed || !row || seg.view && !isPart(st, row)) return seg;
    const near = laid.draft.clips.filter((c) => laid.clips.get(c) && alike(c, row, ["i", "kind", "source", "since", "camera"]));
    const was = [["in", "out", "first", "last"], ["in", "first"], ["out", "last"]].map((keys) => near.find((c) => alike(c, row, keys)));
    const says = laid.clips.get(was.find(Boolean) || near[0]);
    return !says ? seg : says.camera ? { ...seg, camera: says.camera } : { ...seg, view: says };
  });
  const lines = fits && alike(laid.draft, draft, speechIn(st)) && alike(laid.draft.set, draft.set, ["captions", "length"]) ? laid.cues : timeline.cues;
  if (!reshapes(st, draft.set.size)) return { ...timeline, segs, cues: reworded ? lines : timeline.cues };
  const overlays = timeline.overlays.map((o) => {
    const was = fits && laid.draft.overlays[o.draftOverlayIndex], own = placedHere(st, draft, o);
    const to = was && alike(was, o, ["i", "kind", "path"]) && laid.overlays.get(was);
    if (!to && !own) return o;
    return { ...o, ...to, text: to && was.text === o.text ? to.text : o.text, ...own, laid: to || null, rough: o.rough || !!own };
  });
  if (!fits) return { ...timeline, segs, overlays };
  return { ...timeline, segs, overlays, caption_look: { ...laid.caption_look, caption_style: laid.draft.set.caption_style }, cues: lines };
}

// The muted parts of its file that this clip still plays.
export function mutedParts(st, c) {
  const [from, to] = clipSourceRange(st, c);
  return c.mute ? [] : (c.mute_at || []).filter(([a, b]) => b > from && a < to);
}

export function clipSourceRange(st, c) {
  return sourceRange(c, st.clips[c.i]);
}

// The seconds of its file that a shot or a picture shows.
function secondsShown(st, row) {
  if (row.kind === "freeze") return [row.at, row.at];
  if (row.kind === "image" || row.still) return [0, Infinity];
  if (row.kind !== "media") return clipSourceRange(st, row);
  const from = row.in || 0;
  return [from, row.loop ? Infinity : from + (row.end - row.start) * (row.speed || 1)];
}

// What a shot or a picture hides: its faces, and areas as [x, y, width, height, first, last] in shares of the file's own picture
// and seconds of the file. One that nobody chose anything for hides what others hide in the seconds that it shows, as the movie
// will (hide.share), and a new one faces when the whole edit does.
export function hides(st, draft, row) {
  if (row.hide) return row.hide;
  const file = row.source || row.path, found = { faces: row.i == null && Boolean(st.hide_faces), areas: [] };
  const hiding = file && !row.sequence ? [...draft.clips, ...draft.overlays].filter((x) => x.hide && !x.removed && (x.source || x.path) === file) : [];
  if (!hiding.length) return found;
  const [start, end] = secondsShown(st, row), [near, edge] = start === end ? [1, .001] : [0, -.001]; // a held frame looks like those beside it
  for (const x of hiding) {
    const [a, b] = secondsShown(st, x), meets = (first, last) => (first ?? a - near) < end + edge && (last ?? b + near) > start - edge;
    found.faces ||= x.hide.faces && meets();
    for (const area of x.hide.areas) if (meets(area[4], area[5]) && !found.areas.some((y) => y.join() === area.join())) found.areas.push(area);
  }
  return found;
}
export const hidesAny = (st, draft, row) => { const { faces, areas } = hides(st, draft, row); return faces || areas.length > 0; };

// Where a saved shot's moments stand in its row of the draft: how far its start lies after the row's own, and how many
// seconds each of its seconds takes.
function shift(st, row) {
  const was = st.clips[row?.i];
  if (!was || !hasSourceRange(row)) return [0, 1];
  const [from, to] = clipSourceRange(st, row), speed = row.speed || 1;
  return [(was.reverse ? to - was.out : was.in - from) / speed, (was.speed || 1) / speed];
}

// The part of the saved movie, from and to, that holds the sound of a shot, and when the draft plays it. The drawn waveform
// moves along with a cut, a trim or a new order. Sound that the movie does not have yet stays blank.
function savedSound(st, { seg, c, orig: was, start, end }) {
  if (!was || was.mute || (c.take || "original") !== (was.take || "original")) return null;
  const [head, pace] = shift(st, c), zero = seg.t + head - was.t * pace;
  const from = Math.max((start - zero) / pace, was.t - (was.j_cut || 0) + (st.clips[was.i - 1]?.l_cut || 0));
  const to = Math.min((end - zero) / pace, was.end + (was.l_cut || 0) - (st.clips[was.i + 1]?.j_cut || 0));
  return to > from ? { from, to, start: zero + from * pace, end: zero + to * pace } : null;
}

// The same for a sound track.
function savedTrack(st, a) {
  const was = st.audio[a.i], speed = a.speed || 1;
  if (!was || was.lost || a.lost || (was.speed || 1) !== speed) return null;
  const late = a.start - was.start - ((a.in || 0) - (was.in || 0)) / speed;
  const from = Math.max(a.start - late, was.start), to = Math.min(a.end - late, was.end);
  return to > from ? { from, to, start: from + late, end: to + late } : null;
}

// Where the part of the saved movie from a to b plays in the draft, or null when none of it is left.
// A new order can scatter that part. The piece that begins it counts, with whatever still adjoins it.
function playsAt(st, draft, segs, a, b) {
  const pieces = segs.flatMap((seg) => {
    const was = st.clips[seg.k], row = draft.clips[seg.draftIndex];
    const lo = Math.max(a, was?.t), hi = Math.min(b, was?.end);
    if (!(hi - lo > .02)) return [];
    const [head, pace] = shift(st, row); // a trimmed head takes its moments along
    const at = (t) => seg.t + Math.max(0, Math.min(seg.d, head + (t - was.t) * pace));
    return at(hi) - at(lo) > .02 ? [{ start: at(lo), end: at(hi), from: lo }] : [];
  }).sort((x, y) => x.start - y.start);
  const runs = [];
  for (const piece of pieces) {
    const run = runs.at(-1);
    if (run && piece.start - run.end < .02) {
      run.end = Math.max(run.end, piece.end);
      run.from = Math.min(run.from, piece.from);
    } else runs.push(piece);
  }
  return runs.sort((x, y) => x.from - y.from)[0] || null;
}

// Titles, pictures, subtitles and effects that no longer sit on the shots they were saved on, with what puts them
// back. Music, narration and whatever the user placed in this draft keep their output times.
export function strays(st, draft, { segs, total } = deriveTimeline(st, draft)) {
  const near = (x, y) => Math.abs(x - y) < .5 / parseFps(st.fps);
  return ["overlays", "subtitles", "audio"].flatMap((kind) => draft[kind].flatMap((row, index) => {
    const was = st[kind]?.[row.i];
    const last = row.placed || was;
    if (!was || was.start >= st.duration || row.end_offset || row.start !== last.start || row.end !== last.end
      || Boolean(row.removed) !== Boolean(last.removed)
      || (kind === "audio" && (row.role !== "effect" || row.pin || was.pin))) return [];
    const now = playsAt(st, draft, segs, was.start, was.end);
    if (now ? !row.removed && near(now.start, row.start) && near(now.end, Math.min(row.end, total)) : row.removed) return [];
    const moving = was.in != null && !was.loop && (kind === "audio" || row.still === false);
    const to = now ? {
      start: round3(now.start), end: round3(now.end), removed: false,
      ...(moving ? { in: round3(was.in + (now.from - was.start) * (was.speed || 1)) } : {}),
    } : { removed: true };
    return [{ kind, index, to, late: row.start >= total }];
  }));
}

// Put them back in one step, as an agent's recut does. What was on a removed shot leaves and returns with it.
export function followShots(st, draft) {
  for (const { kind, index, to } of strays(st, draft)) {
    const row = Object.assign(draft[kind][index], to);
    row.placed = { start: row.start, end: row.end, removed: row.removed };
  }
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
