// Put changes the user made to one version of a cut on the version an agent made from it. Where both changed the same
// thing the user's value stays, and the agent's is one Undo away.
import {
  clipDuration, clipSourceRange, createDraft, deriveTimeline, hasSourceRange, nameOf, parseFps, reshapes, round3, said, setShape,
} from "./draft.js";
import { byHand, followShots } from "./follow-shots.js";

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const plain = (v) => v && typeof v === "object" && !Array.isArray(v);
const has = (set, ...keys) => keys.some((k) => set[k] != null);
// What cutting a shot in two leaves on its parts. If the agent took such a part out, nothing the user asked for is lost.
const SPLIT = new Set(["in", "out", "first", "last", "since", "t", "d", "newD", "transition", "j_cut", "l_cut", "take", "alternative"]);

// The number of the word that starts at `on`. It was `k` before the recording was transcribed again.
export function numberNow(words, k, on) {
  const far = (w) => Math.abs(w.s - on), same = words.find((w) => w.k === k);
  return on == null || same && far(same) < .001 ? k : words.reduce((best, w) => (best && far(best) <= far(w) ? best : w), null)?.k ?? k;
}

export function fixesNow(st, fixes) {
  return Object.fromEntries(Object.values(fixes).map((fix) => {
    const k = numberNow(st.clips.flatMap((c) => (c.source === fix.source ? c.words : [])), fix.k, fix.on);
    return [`${fix.source}|${k}`, { ...fix, k }];
  }));
}

// When each shot of a draft plays, and which moments of its file open and close it.
export function shotTimes(st, draft) {
  return deriveTimeline(st, draft).segs.map(({ draftIndex, t, d }) => {
    const row = draft.clips[draftIndex];
    const range = row && hasSourceRange(row) ? clipSourceRange(st, row) : [];
    return { index: draftIndex, t, d, range: row?.reverse ? range.reverse() : range };
  });
}

// Lay the user's rows over the agent's. places[i] lists what row i of the version they both started from is in the
// agent's. `lay` makes one row of two, or none when nothing is left of it. A row that only one side has follows the row
// before it. The order is the agent's unless the user changed it.
function weave(changes, fresh, places, lay, miss) {
  const spots = new Map(fresh.map((row, k) => [row.i, k]));
  const out = [];
  let spot = -1, high = -1, moved = false;
  changes.forEach((change, from) => {
    if (change.i == null) { out.push({ spot, from, row: structuredClone(change.set) }); return; }
    moved ||= change.i < high;
    high = Math.max(high, change.i);
    const parts = places[change.i].map((i) => spots.get(i)).filter((k) => k !== undefined);
    const rows = parts.map((k, n) => ({ spot: k, from, row: lay(fresh[k], change, n === 0, n === parts.length - 1) })).filter((x) => x.row);
    if (rows.length) spot = rows.at(-1).spot;
    else miss(change, fresh[parts[0]]);
    out.push(...rows);
  });
  const shared = new Set(places.flat());
  const own = fresh.flatMap((row, k) => (shared.has(row.i) ? [] : [{ spot: k, row }]));
  if (!moved) return [...out, ...own].sort((a, b) => a.spot - b.spot);
  for (const item of own) {
    let at = 0;
    for (let k = item.spot - 1; k >= 0 && !at; k--) at = out.findLastIndex((x) => x.spot === k) + 1;
    out.splice(at, 0, item);
  }
  return out;
}

function overlay(row, { set, gone = [] }) {
  const next = { ...structuredClone(row), ...structuredClone(set) };
  for (const k of gone) delete next[k];
  return next;
}

// One end of a shot that both sides may have moved. The tighter cut counts, and only the outer part of a shot can grow.
function edge(row, { set, was = {} }, key, tighter, outer) {
  if (!has(set, key)) return row[key];
  if (tighter(set[key], was[key]) === set[key]) return tighter(set[key], row[key]);
  return outer ? set[key] : row[key];
}

// A cut by words, with the numbers that these have in the transcript of this version.
function recounted(row, { on = [], ...change }) {
  const set = { ...change.set }, was = { ...change.was };
  for (const [i, key] of ["first", "last"].entries()) {
    if (set[key] == null || !row.words?.length) continue;
    const moved = numberNow(row.words, set[key], on[i]) - set[key];
    set[key] += moved;
    if (was[key] != null) was[key] += moved;
  }
  return { ...change, set, was };
}

function layClip(st, row, packed, first, last, lose) {
  const change = recounted(row, packed), set = { ...change.set }, spoken = said(row);
  if (!first) for (const k of ["transition", "j_cut", "take"]) delete set[k]; // of the shot's start
  if (!last) delete set.l_cut;
  if (set.take === "alternative" && !row.alternative) {
    lose(row);
    delete set.take;
  }
  const next = overlay(row, { ...change, set });
  if (hasSourceRange(row)) {
    const [head, tail] = spoken ? ["first", "last"] : ["in", "out"], [low, high] = row.reverse ? [last, first] : [first, last];
    const ends = [edge(row, change, head, Math.max, low), edge(row, change, tail, Math.min, high)];
    Object.assign(next, { first: row.first, last: row.last, in: row.in, out: row.out });
    // Cut by words on one side and by seconds on the other, or at a word this version does not list.
    if (spoken ? has(change.set, "in", "out") || !ends.every((k) => row.words.some((w) => w.k === k)) : has(change.set, "first", "last")) lose(row);
    else [next[head], next[tail]] = ends;
    if (spoken ? next.first > next.last : (next.out - next.in) / (next.speed || 1) * parseFps(st.fps) < .5) return null;
  }
  if (change.set.camera?.land > clipDuration(next, st.clips[row.i])) next.camera.land = null; // a new move ends with the shot
  return next;
}

// Where a moment of the user's draft plays now: on the same picture, or at the join when that was cut out.
function mover(before, now) {
  return (time, atEnd = false) => {
    for (const { index, t: start, d: length, range: [from, to] } of before) {
      if (time > start + length + (atEnd ? 1e-4 : -1e-4)) continue;
      const parts = now.filter((x) => x.from === index), past = Math.max(0, time - start);
      const shares = parts.map(({ d, range: [a, b] }) => (a === undefined || from === undefined ? Math.min(1, past / d)
        : (from + (to - from) * past / length - a) / (b - a)));
      const shown = shares.findIndex((x) => x > -1e-4 && x < 1 + 1e-4), next = shown < 0 ? shares.findIndex((x) => x < 0) : shown;
      if (next >= 0) return parts[next].t + Math.max(0, Math.min(1, shares[next])) * parts[next].d;
      if (parts.length) return parts.at(-1).t + parts.at(-1).d;
      [time, atEnd] = [start + length, false]; // the agent took this shot out, so go on with the next one
    }
    return Infinity;
  };
}

// What the user changed on an item. Where it followed its shots, they may play at another time now. An empty `placed` keeps
// one that the user put back by hand where it is.
function changed({ set: { placed, kept, ...set } }) {
  if (kept != null && set.text === kept) delete set.text; // left by a cut, which this version may show another way
  if (!placed) return set;
  if (placed.start == null || byHand({ ...placed, removed: false, ...set, placed })) return { ...set, placed: {} };
  for (const k of ["start", "end", "in", "removed"]) delete set[k];
  return set;
}

function setting(now, before, next) {
  if (![now ??= {}, before ??= {}, next].every(plain)) return structuredClone(next);
  return { ...now, ...Object.fromEntries(Object.entries(next).filter(([k, v]) => !same(v, before[k]))) };
}

// Returns the draft on this version and the names of what it has no place for. `places` and `gone` come from
// timeline_diff.places, `changes` from kept-draft.js.
export function carryDraft(st, { changes, places, gone }) {
  const draft = createDraft(st), lost = new Set();
  const { set, was, card, cardI } = changes;
  for (const [k, v] of Object.entries(set.set)) draft.set[k] = setting(draft.set[k], set.was?.[k], v);
  setShape(st, draft.set, draft.set.size); // the agent may have made this shape too
  Object.assign(draft, structuredClone({ fixes: fixesNow(st, changes.fixes), note: changes.note }));
  if (!same(card, was.card)) {
    const shot = draft.clips.find((row) => places.video[cardI]?.includes(row.i)); // the agent put a shot after the end card
    if (shot) shot.title = [...card];
    else draft.card = [...card];
  }

  const lose = (row) => lost.add(row.text || row.name || nameOf(row));
  const missing = (track) => (change, row) => {
    const asked = [...Object.keys(changed(change)), ...(change.gone || [])].filter((k) => !row || !SPLIT.has(k));
    if (!asked.length || change.set.removed) return;
    if (gone[track][change.i]) lost.add(gone[track][change.i]);
    else lose(row || st.clips[draft.cardI]); // a title that ends the cut now is no shot
  };
  const clips = weave(changes.clips, draft.clips, places.video.map((to, i) => (i === cardI ? [] : to)),
    (row, change, first, last) => layClip(st, row, change, first, last, lose), missing("video"));
  draft.clips = clips.map((x) => x.row);

  const now = shotTimes(st, draft).map((shot) => ({ ...shot, from: shot.index < 0 ? -1 : clips[shot.index].from }));
  if (!now.length) throw new Error("One side removed every shot that the other kept.");
  const at = mover(changes.shots, now), total = now.at(-1).t + now.at(-1).d;
  const place = (row, { start, end }, length = row.end - row.start) => {
    if (start != null) row.start = Math.min(at(start), total);
    if (end != null) row.end = Math.min(at(end, true), total);
    if (row.end - row.start < .04) { // its picture was cut out
      row.start = Math.max(0, Math.min(row.start, total - length));
      row.end = Math.min(row.start + length, total);
    }
    for (const k of ["start", "end"]) if (row[k] != null) row[k] = round3(row[k]);
    return row;
  };
  // An item the user added goes on following its shots, by their numbers in this version.
  const placeNew = (row) => {
    const { home } = row, hand = home && byHand(row);
    const here = (id) => places.video[id] || [id === "card" ? draft.cardI ?? id : id];
    if (home && !hand) {
      if (!home.on || home.on === "all") return row;
      const ids = home.on.ids.flatMap(here);
      if (ids.length) return { ...row, home: { ...home, on: { ...home.on, ids } } };
      // As with a hand-placed item, keep the new item at the join if the agent cut its shot.
    }
    delete row.home;
    delete row.placed;
    return place(hand ? { ...row, placed: {} } : row, row);
  };
  for (const track of ["audio", "overlays", "subtitles"]) {
    draft[track] = weave(changes[track], draft[track], places[track], (row, change) => {
      const set = changed(change), next = overlay(row, { ...change, set });
      return has(set, "start", "end") ? place(next, set, row.end - row.start) : next;
    }, missing(track)).map(({ row, from }) => (from !== undefined && row.i == null ? placeNew(row) : row));
  }
  for (const row of draft.overlays) { // placed in a shape that the agent's version has
    if (!row.layout || reshapes(st, row.layout.shape)) continue;
    for (const k of ["position", "size", "box"]) if (row.layout[k] != null) row[k] = row.layout[k];
    delete row.layout;
  }
  followShots(st, draft);
  return { draft, lost: [...lost] };
}
