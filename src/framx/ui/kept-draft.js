// Unsaved changes are stored with the project as the user works, so closing the page, or the agent session that
// serves it, loses none. Only what differs from the saved version is stored.
import { carryDraft, shotTimes } from "./carry-draft.js";
import { buildSaveBody, createDraft, createHistory, deriveTimeline, isDirty, pushHistory, wordStarts } from "./draft.js";

const TRACKS = ["clips", "audio", "overlays", "subtitles"];
const SMALL = 20_000; // characters. A browser finishes sending up to 64 KB after the page has closed.

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// `was` lets the changes go on a version made from the saved one (carry-draft.js).
function pack(row, saved = {}) {
  const gone = Object.keys(saved).filter((k) => row[k] === undefined);
  const set = Object.fromEntries(Object.entries(row).filter(([k, v]) => !same(v, saved[k])));
  const was = Object.fromEntries(Object.keys(set).filter((k) => saved[k] !== undefined).map((k) => [k, saved[k]]));
  return { i: row.i, set, ...(gone.length ? { gone } : {}), ...(Object.keys(was).length ? { was } : {}),
    ...(set.first != null || set.last != null ? { on: wordStarts(row) } : {}) };
}

function unpack({ set, gone = [], on = [] }, saved = {}) {
  const row = { ...structuredClone(saved), ...set };
  for (const k of gone) delete row[k];
  for (const [i, key] of ["first", "last"].entries()) if (on[i] != null) row[key] = numberNow(row.words, row[key], on[i]);
  return row;
}

// The number of the word that starts at `on`. It was `k` before the recording was transcribed again.
function numberNow(words, k, on) {
  const far = (w) => Math.abs(w.s - on), same = words.find((w) => w.k === k);
  return same && far(same) < .001 ? k : words.reduce((best, w) => (best && far(best) <= far(w) ? best : w), null)?.k ?? k;
}

// The parts of a split clip share the saved clip's number. A new item has none and is stored whole.
function eachRow(convert, saved, from) {
  const tracks = TRACKS.map((name) => [name, from[name].map((row) => convert(row, saved[name].find((x) => x.i === row.i)))]);
  return { ...saved, ...from, set: convert(from.set, saved.set), ...Object.fromEntries(tracks) };
}

export function packDraft(st, draft) {
  const saved = createDraft(st);
  return { ...eachRow(pack, saved, draft), shots: shotTimes(st, draft), was: { card: saved.card } };
}

export function unpackDraft(st, { shots, was, ...changes }) {
  const fixes = Object.values(changes.fixes).map((fix) => {
    const words = st.clips.flatMap((c) => (c.source === fix.source ? c.words : []));
    return { ...fix, k: fix.on == null ? fix.k : numberNow(words, fix.k, fix.on) };
  });
  return eachRow(unpack, createDraft(st), { ...changes, fixes: Object.fromEntries(fixes.map((fix) => [`${fix.source}|${fix.k}`, fix])) });
}

// Unsaved changes come back as one step, so Undo shows the saved cut.
export function openHistory(st, onLost = () => {}) {
  const saved = createHistory(createDraft(st));
  if (!st.draft) return saved;
  try {
    const draft = unpackDraft(st, st.draft.changes);
    deriveTimeline(st, draft); // changes this version cannot draw must not keep the project from opening
    return isDirty(st, draft) ? pushHistory(saved, draft) : saved;
  } catch {
    onLost(st.draft.time);
    return saved;
  }
}

export function createKeeper({ server, session }, onFail, onLost) {
  let timer = 0, sent = "", stored = "", failed = false, last = Promise.resolve(true), offer = null;

  // `save` lets an agent build on the changes without the page.
  const text = () => JSON.stringify({ start: server.clip.timeline_id, ...(isDirty(server.clip, session.hist.present) ?
    { changes: packDraft(server.clip, session.hist.present), save: buildSaveBody(server.clip, session.hist.present) } : { changes: null }) });

  // Open the version just loaded. True when it came with unsaved changes.
  function open() {
    session.hist = openHistory(server.clip, onLost);
    sent = stored = text();
    failed = false;
    offer = findWaiting(server.clip);
    return session.hist.past.length > 0;
  }

  // Changes made to an earlier version before an agent continued from it, laid over the version it made.
  function findWaiting(st) {
    if (!st.waiting) return null;
    const { on, time } = st.waiting;
    try {
      const found = carryDraft(st, st.waiting), fits = isDirty(st, found.draft);
      return fits || found.lost.length ? { ...found, fits, on, time } : null;
    } catch {
      return { fits: false, lost: [], on, time };
    }
  }

  // Take them over in one step, or leave them where they are. Either way this version does not offer them again.
  function add() {
    session.hist = pushHistory(session.hist, offer.draft);
    flush().then((kept) => kept && leave());
  }

  function leave() {
    offer = null;
    fetch(`/api/clips/${server.clipId}/draft`, { method: "POST", body: JSON.stringify({ settle: true }),
      headers: { "Content-Type": "application/json" } }).catch(() => {});
  }

  function note() {
    if (server.clip && !timer) timer = setTimeout(() => flush(), 400);
  }

  async function send(id, body) {
    try {
      const r = await fetch(`/api/clips/${id}/draft`, { method: "POST", body, keepalive: body.length < SMALL,
        headers: { "Content-Type": "application/json" } });
      const { error } = await r.json();
      if (error) throw new Error(error);
      stored = body;
      failed = false;
    } catch (err) {
      sent = ""; // the next change tries again
      if (!failed) onFail(err);
      failed = true;
    }
    return !failed;
  }

  // Resolves to whether the changes are stored. A closing page cannot wait for the request before this one.
  function flush(closing = false) {
    clearTimeout(timer);
    timer = 0;
    const body = server.clip && session.hist ? text() : sent;
    if (body !== sent) {
      const id = server.clipId;
      sent = body;
      last = closing ? send(id, body) : last.then(() => send(id, body));
    }
    return last;
  }

  // A save in another tab clears the changes stored for the version both had open. Store the ones made here again.
  function again() {
    sent = "";
    return flush();
  }

  // Whether leaving loses nothing. Closing the page cuts off a large request that is still on its way.
  function safe(closing = false) {
    flush(closing);
    return !failed && (!closing || stored === sent || sent.length < SMALL);
  }

  return { add, again, flush, leave, note, offer: () => offer, open, safe };
}
