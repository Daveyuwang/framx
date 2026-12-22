// Unsaved changes are stored with the project as the user works, so closing the page, or the agent session that
// serves it, loses none. Only what differs from the saved version is stored.
import { buildSaveBody, createDraft, createHistory, deriveTimeline, isDirty, pushHistory } from "./draft.js";

const TRACKS = ["clips", "audio", "overlays", "subtitles"];
const SMALL = 20_000; // characters. A browser finishes sending up to 64 KB after the page has closed.

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function pack(row, saved = {}) {
  const gone = Object.keys(saved).filter((k) => row[k] === undefined);
  return { i: row.i, set: Object.fromEntries(Object.entries(row).filter(([k, v]) => !same(v, saved[k]))), ...(gone.length ? { gone } : {}) };
}

function unpack({ set, gone = [] }, saved = {}) {
  const row = { ...structuredClone(saved), ...set };
  for (const k of gone) delete row[k];
  return row;
}

// The parts of a split clip share the saved clip's number. A new item has none and is stored whole.
function eachRow(convert, saved, from) {
  const tracks = TRACKS.map((name) => [name, from[name].map((row) => convert(row, saved[name].find((x) => x.i === row.i)))]);
  return { ...saved, ...from, set: convert(from.set, saved.set), ...Object.fromEntries(tracks) };
}

export const packDraft = (st, draft) => eachRow(pack, createDraft(st), draft);
export const unpackDraft = (st, changes) => eachRow(unpack, createDraft(st), changes);

// Unsaved changes come back as one step, so Undo shows the saved cut.
export function openHistory(st) {
  const saved = createHistory(createDraft(st));
  if (!st.draft) return saved;
  try {
    const draft = unpackDraft(st, st.draft.changes);
    deriveTimeline(st, draft); // changes this version cannot draw must not keep the project from opening
    return isDirty(st, draft) ? pushHistory(saved, draft) : saved;
  } catch {
    return saved;
  }
}

export function createKeeper({ server, session }, onFail) {
  let timer = 0, sent = "", stored = "", failed = false, last = Promise.resolve(true);

  // `save` lets an agent build on the changes without the page.
  const text = () => JSON.stringify({ start: server.clip.timeline_id, ...(isDirty(server.clip, session.hist.present) ?
    { changes: packDraft(server.clip, session.hist.present), save: buildSaveBody(server.clip, session.hist.present) } : { changes: null }) });

  // Open the version just loaded. True when it came with unsaved changes.
  function open() {
    session.hist = openHistory(server.clip);
    sent = stored = text();
    failed = false;
    return session.hist.past.length > 0;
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

  // Whether leaving loses nothing. Closing the page cuts off a large request that is still on its way.
  function safe(closing = false) {
    flush(closing);
    return !failed && (!closing || stored === sent || sent.length < SMALL);
  }

  return { flush, note, open, safe };
}
