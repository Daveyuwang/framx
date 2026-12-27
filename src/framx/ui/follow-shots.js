// Keep an item's original source moments through a run of edits. Each step starts there, even after a trim, split or removal.
// A written line also loses the words that were cut out of its shot, and has them back when the shot does.
import { clipSourceRange, deriveTimeline, hasSourceRange, nextFrame, parseFps, round3 } from "./draft.js";

// For footage use the file's clock. Stills and cards count from their first frame, including across a split.
function played(st, row, id, start, length) {
  const shot = { id, start, end: start + length };
  if (!row || !hasSourceRange(row)) {
    const from = row?.since || 0;
    return { ...shot, from, to: from + (row?.newD ?? row?.d ?? length), rate: 1 };
  }
  const [from, to] = clipSourceRange(st, row), rate = row.speed || 1;
  return row.reverse ? { ...shot, from: to, to: from, rate: -rate } : { ...shot, from, to, rate };
}

// Only infer an attachment for one unambiguous shot. Items across a cut or entirely inside a dissolve keep their times.
// Allow half a frame at a boundary for the difference between requested and rendered times.
function seat(shots, { start, end }, whole, bit) {
  if (whole && start < bit && end > shots.at(-1).end - bit) return "all";
  const match = shots.filter((shot) => start >= shot.start - bit && end <= shot.end + bit);
  if (match.length !== 1) return null;
  const shot = match[0], { id, rate } = shot;
  return {
    ids: [id], rate,
    from: start - shot.start < bit ? shot.from : shot.from + (start - shot.start) * rate,
    to: shot.end - end < bit ? shot.to : shot.from + (end - shot.start) * rate,
  };
}

// A split can leave several pieces of the same shot. Join adjacent pieces, never spanning unrelated footage.
// If the parts are moved apart, keep the longest piece for a label and the earliest source piece for a sound or video.
function playsAt(places, on, playing) {
  const runs = [];
  const shots = on.ids.flatMap((id) => places.get(id) || []).sort((a, b) => a.start - b.start);
  for (const shot of shots) {
    const from = (on.from - shot.from) / shot.rate, to = (on.to - shot.from) / shot.rate;
    const d = shot.end - shot.start, lo = Math.max(0, from);
    const hi = Math.abs(on.to - shot.to) < .001 ? d : Math.min(d, to);
    if (hi - lo < .001) continue;
    const pace = shot.rate / on.rate, start = shot.start + lo, past = (lo - from) * pace;
    let run = runs.at(-1);
    if (!run || start > run.end + .001 || past < run.past) {
      run = { start, past };
      runs.push(run);
    }
    run.end = shot.start + (playing ? Math.min(d, lo + (hi - lo) * pace) : hi);
  }
  return runs.sort((a, b) => playing ? a.past - b.past : (b.end - b.start) - (a.end - a.start))[0];
}

// What a written line still says after a cut, "" when none of its spoken words play. Only words that a shot says can go, with the
// words between them that the speech has in another spelling. A translation, a lyric or a line over narration stays as written.
function stillSaid(st, draft, { text, words = [] }) {
  if (!words.some((word) => word.said)) return text;
  const plays = ([shot, time]) => draft.clips.some((row) => {
    if (row.i !== shot || row.removed) return false;
    const [from, to] = row.take === "alternative" ? [-Infinity, Infinity] : clipSourceRange(st, row);
    return time >= from && time < to;
  });
  let end = 0;
  const parts = words.map(({ w, said }) => {
    const start = text.indexOf(w, end);
    end = start + w.length;
    return { start, line: text.slice(0, start).split("\n").length, cut: said && !plays(said) };
  });
  if (parts.some((part) => part.start < 0) || !parts.some((part) => part.cut)) return text;
  const beside = (k, step) => {
    let j = k + step;
    while (parts[j]?.line === parts[k].line && parts[j].cut === undefined) j += step;
    return parts[j]?.line === parts[k].line ? parts[j].cut : undefined;
  };
  const gone = parts.map(({ cut }, k) => {
    if (cut !== undefined) return cut;
    return beside(k, -1) && beside(k, 1);
  });
  const left = (part, k) => (gone[k] ? "" : text.slice(part.start, parts[k + 1]?.line === part.line ? parts[k + 1].start : undefined).split("\n")[0]);
  return text.split("\n").map((row, n) => parts.map((part, k) => (part.line === n + 1 ? left(part, k) : "")).join("").trim())
    .filter(Boolean).join("\n");
}

// An empty placed object marks a manual timing change, even if a later recut happens to put the shot there too.
export function byHand(row, was = row.home) {
  const last = row.placed || was;
  return row.start !== last.start || row.end !== last.end || Boolean(row.removed) !== Boolean(last.removed);
}

export function followShots(st, draft, { opening = false } = {}) {
  const tracks = ["overlays", "subtitles", "audio"];
  if (!tracks.some((track) => draft[track].length)) return;
  const { segs, total } = deriveTimeline(st, draft), fps = parseFps(st.fps), bit = .5 / fps;
  if (!segs.length) return;
  let made = Math.max(0, ...draft.clips.map((row) => row.key || 0));
  for (const row of draft.clips) if (row.i == null) row.key ??= ++made;
  const before = st.clips.map((row) => played(st, row, row.i, row.t, row.d));
  const places = new Map();
  const now = segs.map(({ k, draftIndex, t, d }) => {
    const row = draft.clips[draftIndex], id = k ?? (row ? `new ${row.key}` : "card");
    const shot = played(st, row, id, t, d);
    if (!places.has(id)) places.set(id, []);
    places.get(id).push(shot);
    return shot;
  });
  const onFrame = (t) => { const frame = Math.round(t * fps) / fps; return round3(Math.abs(t - frame) < .002 ? frame : t); };

  for (const track of tracks) for (const row of draft[track]) {
    const saved = st[track]?.[row.i], audio = track === "audio";
    if (row.end_offset || saved?.start >= st.duration || audio && (row.role !== "effect" || row.pin || saved?.pin)) continue;
    const playing = !row.loop && (audio || row.still === false), whole = track === "overlays" && !playing;
    if (!saved && !row.home) {
      row.home = { start: row.start, end: row.end, in: row.in, on: opening ? null : seat(now, row, whole, bit) };
      continue;
    }
    const was = row.home || saved;
    // `kept` is the text that a cut left of the line. Wording that the user typed stays, and so does an older draft's.
    let silent = false;
    if (track === "subtitles" && saved && row.text === (row.kept ?? saved.text) && (!opening || row.kept != null || row.placed)) {
      const text = stillSaid(st, draft, saved);
      silent = !text;
      if (text) row.text = text;
      if (row.text === saved.text) delete row.kept;
      else row.kept = row.text;
    }
    if (byHand(row, was)) {
      row.placed = {};
      continue;
    }
    const on = row.home ? row.home.on : seat(before, was, whole, bit);
    if (!on) {
      if (silent) row.placed = { start: row.start, end: row.end, removed: true };
      else delete row.placed;
      if (silent || row.removed) row.removed = silent;
      continue;
    }
    const run = on === "all" ? { start: 0, end: total, past: 0 } : playsAt(places, on, playing);
    const start = run && onFrame(run.start);
    const end = run && onFrame(Math.min(total, run.end, playing ? run.start + was.end - was.start - run.past : Infinity));
    // Save the actual end of a trimmed shot's item, including on the last shot. Otherwise a later extension of the movie
    // could bring its cut-off tail back over new footage. A full-length logo intentionally runs to the end.
    const originalEnd = on === "all" ? Math.min(was.end, total) : was.end;
    // A trim of less than half a frame can still put the last word on the next shot.
    // Keep the usual tolerance at the original edges of an untouched shot.
    const cut = track === "subtitles" && saved && on.ids.some((id) => {
      const parts = places.get(id);
      return parts?.length !== 1 || parts[0].from !== before[id].from || parts[0].to !== before[id].to;
    });
    const near = (a, b) => Math.abs(a - b) < bit && (!cut || nextFrame(a, fps) === nextFrame(b, fps));
    const moved = run && (!near(start, was.start) || !near(end, originalEnd) || playing && run.past > bit);
    // Older drafts let the editor leave items behind. Preserve that decision, including an item now past the end.
    if (opening && !row.placed && (!run || moved)) {
      row.placed = {};
      continue;
    }
    row.start = moved ? start : was.start;
    row.end = moved ? end : was.end;
    if (playing) row.in = moved ? round3((was.in || 0) + run.past * (row.speed || 1)) : was.in;
    const gone = !run || silent;
    if (gone || row.removed) row.removed = gone;
    if (!gone && !moved) delete row.placed;
    else row.placed = { start: row.start, end: row.end, removed: gone };
  }
}
