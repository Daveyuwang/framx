import assert from "node:assert/strict";
import test from "node:test";
import {
  buildSaveBody, createDraft, createHistory, deriveTimeline, fieldHistory, findingTargets, highlighted,
  isDirty, playbackTarget, pushHistory, redoHistory, restyle, setHighlight, undoHistory,
} from "../src/framx/ui/draft.js";

function sampleClip() {
  return {
    duration: 5.0,
    source_size: "1920x1080",
    settings: { size: "1080x1920", fit: "crop", focus: "follow", captions: true, length: null, caption_style: null },
    clips: [
      {
        i: 0, kind: "clip", t: 0, end: 2, d: 2.0, in: 1.0, out: 3.0, speed: 1, label: "talk.mp4 [1-3]",
        source: "/tmp/talk.mp4", first: 0, last: 1, transition: null,
        words: [
          { k: 0, w: "Hello", s: 1.1, e: 1.5 },
          { k: 1, w: "world.", s: 1.6, e: 2.7 },
        ],
      },
      {
        i: 1, kind: "clip", t: 2.0, end: 5, d: 3.0, in: 5.0, out: 8.0, speed: 1, label: "talk.mp4 [5-8]",
        source: "/tmp/talk.mp4", first: 2, last: 3, transition: null,
        words: [
          { k: 2, w: "Build", s: 5.2, e: 5.8 },
          { k: 3, w: "fast.", s: 6.0, e: 7.7 },
        ],
      },
    ],
    audio: [
      { i: 0, name: "bed.wav", source: "/tmp/bed.wav", role: "music", start: 0, end: 5.0, under: 18, gain: 0, duck: 12, fade_out: 1.5, wave: [10, 20], beats: [], bars: [], parts: [] },
    ],
    overlays: [
      { i: 0, kind: "text", text: "Intro", start: 0.2, end: 1.5, position: "top" },
    ],
    cues: [[0.1, 1.8, "Hello world."], [2.1, 4.7, "Build fast."]],
    wave: [10, 40, 20],
  };
}

test("Edit here uses the audible word on the rendered cut, including speed, fades and removed rows", () => {
  const d = createDraft(sampleClip());
  d.clips.unshift({ ...d.clips[0], removed: true });
  d.clips[2].speed = 2;
  const at = (t) => playbackTarget(d, t, [[0, 2], [1.5, 3], [3, 4]], [1, 5, null]);
  assert.equal(at(1.74).index, 1);
  assert.equal(at(1.75).index, 2);
  assert.equal(at(1.75).word.w, "Build");
  assert.equal(at(2.2).word.w, "fast.");
  assert.equal(at(0.55).word, undefined); // a pause between words
  assert.deepEqual(at(3), { index: -1, word: undefined });
  assert.deepEqual(at(4), at(3));
  d.clips[2].first = 3;
  assert.equal(at(1.75).word, undefined); // a trimmed word still visible outside this cut
});

test("isDirty derives cleanly and clears when toggling back or undoing", () => {
  const st = sampleClip();
  let hist = createHistory(createDraft(st));
  assert.equal(isDirty(st, hist.present), false);

  const next = structuredClone(hist.present);
  next.set.captions = false;
  hist = pushHistory(hist, next);
  assert.equal(isDirty(st, hist.present), true);

  // Toggling back clears dirty without needing manual flags.
  const back = structuredClone(hist.present);
  back.set.captions = true;
  hist = pushHistory(hist, back);
  assert.equal(isDirty(st, hist.present), false);

  // Undo returns to dirty state; undo again returns to clean state; redo restores dirty state.
  hist = undoHistory(hist);
  assert.equal(isDirty(st, hist.present), true);
  hist = undoHistory(hist);
  assert.equal(isDirty(st, hist.present), false);
  hist = redoHistory(hist);
  assert.equal(isDirty(st, hist.present), true);
});

test("finding times use the saved cut boundaries, including overlaps and the final frame", () => {
  const st = sampleClip();
  const draft = createDraft(st);
  const targets = (at, end) => findingTargets(st, draft, { at, end });
  assert.deepEqual(targets(null), []);
  assert.deepEqual(targets(0, 2), [{ index: 0, t: 0 }]);
  assert.deepEqual(targets(2), [{ index: 1, t: 2 }]);
  assert.deepEqual(targets(5), [{ index: 1, t: 5 }]);
  assert.deepEqual(targets(5.1), []);
  st.clips[1].t = 1.5;
  assert.deepEqual(targets(1.6), [{ index: 0, t: 1.6 }, { index: 1, t: 1.6 }]);
  assert.deepEqual(targets(1, 3), [{ index: 0, t: 1 }, { index: 1, t: 1.5 }]);
});

test("a finding follows reordered clips, surviving words of a split and the end card", () => {
  const st = sampleClip();
  st.clips.push({ i: 2, kind: "title", title: ["Thanks"], t: 5, d: 2, end: 7 });
  st.duration = 7;
  const draft = createDraft(st);
  const targets = (at, end) => findingTargets(st, draft, { at, end });
  draft.clips.reverse();
  assert.deepEqual(targets(0), [{ index: 1, t: 0 }]);
  const clip = draft.clips[1];
  draft.clips.push({ ...clip, first: 1, t: undefined });
  clip.last = 0;
  assert.deepEqual(targets(0.25), [{ index: 1, t: 0.25 }]);
  assert.deepEqual(targets(0.75), [{ index: 2, t: 0.75 }]);
  draft.clips[2].removed = true;
  assert.deepEqual(targets(0.75), []);
  assert.deepEqual(targets(4.5, 6), [{ index: 0, t: 4.5 }, { index: -1, t: 5 }]);
  draft.card = [];
  assert.deepEqual(targets(7), []);
});

test("a finding on a named track opens that track even at the cut to the next picture", () => {
  const st = sampleClip();
  const draft = createDraft(st);
  const onTrack = (kind) => findingTargets(st, draft, { at: 2, track: { kind, index: 0 } });
  assert.deepEqual(onTrack("video"), [{ index: 0, t: 2 }]);
  assert.deepEqual(onTrack("audio"), [{ audioIndex: 0, t: 2 }]);
  draft.audio[0].removed = true;
  assert.deepEqual(onTrack("audio"), []);
});

test("deriveTimeline reflects removed clips, added overlays, and transitions live as rough", () => {
  const st = sampleClip();
  const d = createDraft(st);
  const clean = deriveTimeline(st, d);
  assert.equal(clean.dirty, false);
  assert.equal(clean.segs.length, 2);
  assert.equal(clean.segs.some((s) => s.rough), false);
  assert.equal(clean.cues.length, 2);

  // Drop clip 0 and add a new text overlay.
  d.clips[0].removed = true;
  d.overlays.push({ i: null, kind: "text", text: "CTA", start: 1.0, end: 2.5, position: "bottom", removed: false });
  const live = deriveTimeline(st, d);
  assert.equal(live.dirty, true);
  assert.equal(live.segs.length, 1);
  assert.equal(live.segs[0].t, 0);
  assert.equal(live.segs[0].rough, true);
  assert.equal(live.overlays.length, 2);
  assert.equal(live.overlays[1].rough, true);
  assert.equal(live.timingIntact, false);
  assert.equal(live.cues.length, 0);
});

test("one field edit restores its starting value and redoes its final value", () => {
  const initial = createHistory({ note: "" });
  const field = fieldHistory("", (draft, value) => { draft.note = value; });
  const first = field.update(initial, "Keep");
  const final = field.update(first, "Keep the pause.");
  assert.equal(first.present.note, "Keep");
  assert.equal(final.past.length, 1);
  assert.equal(undoHistory(final).present.note, "");
  assert.equal(redoHistory(undoHistory(final)).present.note, "Keep the pause.");
  field.finish();
  assert.equal(undoHistory(field.update(final, "Keep the laugh.")).present.note, "Keep the pause.");
});

test("restoring a field in the same edit keeps earlier undo and redo steps", () => {
  const initial = createHistory({ length: 3, note: "" });
  const undone = undoHistory(pushHistory(initial, { length: 3, note: "Go shorter." }));
  const field = fieldHistory(3, (draft, value) => { draft.length = value; });
  const changed = field.update(undone, 1.5);
  assert.equal(changed.future.length, 0);
  assert.equal(field.update(changed, 3), undone);
  assert.equal(redoHistory(undone).present.note, "Go shorter.");
  const separate = pushHistory(undone, { ...undone.present, note: "Another edit" });
  const shorter = field.update(separate, 2);
  assert.deepEqual(undoHistory(shorter).present, separate.present);
  assert.equal(field.update(shorter, 3), separate);
});

test("the editor saves a sequence trim and playback speed on its original row", () => {
  const st = sampleClip();
  st.clips[0] = { ...st.clips[0], kind: "sequence", first: null, last: null, words: [], source: "/chart/%04d.png" };
  const draft = createDraft(st);
  draft.clips[0].in = 1.5;
  draft.clips[0].speed = 2;
  assert.equal(isDirty(st, draft), true);
  assert.deepEqual(buildSaveBody(st, draft).clips[0], { i: 0, in: 1.5, out: 3, speed: 2 });
});

test("buildSaveBody preserves overlay position edits and transition changes cleanly", () => {
  const st = sampleClip();
  const d = createDraft(st);
  d.overlays[0].position = "bottom";
  d.clips[1].transition = { type: "fade", d: 0.4 };
  d.clips[1].speed = 1.5;

  const body = buildSaveBody(st, d);
  assert.equal(body.overlays[0].position, "bottom");
  assert.deepEqual(body.clips[1].transition, { type: "fade", d: 0.4 });
  assert.equal(body.clips[1].speed, 1.5);
  assert.equal(body.clips[0].transition, undefined);
});


test("moving a passage preserves the pauses outside its words in the timeline and handoff", () => {
  const st = sampleClip();
  const draft = createDraft(st);
  draft.clips.reverse();
  assert.deepEqual(buildSaveBody(st, draft).clips, [{ i: 1 }, { i: 0 }]);
  assert.deepEqual(deriveTimeline(st, draft).segs.map(c => [c.t, c.d]), [[0, 3], [3, 2]]);
});

test("adding or removing an end card clears timingIntact while keeping speech cues", () => {
  const st = sampleClip();
  const withAdded = createDraft(st);
  withAdded.card = ["Closing slide"];
  const addedTl = deriveTimeline(st, withAdded);
  assert.equal(addedTl.timingIntact, false);
  assert.equal(addedTl.cues.length, 2);

  st.clips.push({ i: 2, kind: "title", title: ["Thanks"], t: 5, d: 2, end: 7 });
  st.duration = 7;
  const editedText = createDraft(st);
  editedText.card = ["Thank you"];
  assert.equal(deriveTimeline(st, editedText).timingIntact, true);

  const removedCard = createDraft(st);
  removedCard.card = [];
  const removedTl = deriveTimeline(st, removedCard);
  assert.equal(removedTl.timingIntact, false);
  assert.equal(removedTl.cues.length, 2);
});

test("changing target length or toggling end card under a target length invalidates timingIntact and cues", () => {
  const st = sampleClip();
  const resized = createDraft(st);
  resized.set.length = 30;
  const resizedTl = deriveTimeline(st, resized);
  assert.equal(resizedTl.timingIntact, false);
  assert.equal(resizedTl.cues.length, 0);
  assert.equal(resizedTl.total, 30);
  assert.equal(resizedTl.segs.every((s) => s.rough), true);

  st.settings.length = 30;
  const cardAdded = createDraft(st);
  cardAdded.card = ["Closing"];
  const cardAddedTl = deriveTimeline(st, cardAdded);
  assert.equal(cardAddedTl.timingIntact, false);
  assert.equal(cardAddedTl.cues.length, 0);
});

test("a size change keeps the rest of the agent's caption look, highlight off included", () => {
  const st = sampleClip();
  const look = { font: "Futura", color: "#FFFFFF", highlight: false, keywords: ["build fast"], area: [0.1, 0.6] };
  st.settings.caption_style = structuredClone(look);
  const d = createDraft(st);
  assert.equal(highlighted(d.set), false);
  restyle(d.set, { size: 1.25 });
  assert.deepEqual(buildSaveBody(st, d).settings.caption_style, { ...look, size: 1.25 });
  restyle(d.set, { size: null });
  assert.equal(isDirty(st, d), false);
  d.set.caption_style.keywords.push("hello");
  d.set.caption_style.area[1] = 0.9;
  assert.deepEqual(st.settings.caption_style, look); // the draft's lists are its own
});

test("the highlight box shows what framx draws and turns it on and off without losing other keys", () => {
  const st = sampleClip();
  st.settings.caption_style = { font: "Arial", keywords: ["fast"] };
  st.settings.caption_highlight_default = false; // Chinese speech: the spoken word is not coloured
  const d = createDraft(st);
  assert.equal(highlighted(d.set), true); // key words are coloured all the same
  setHighlight(st, d.set, false);
  assert.deepEqual(buildSaveBody(st, d).settings.caption_style, { font: "Arial", keywords: ["fast"], highlight: false });
  setHighlight(st, d.set, true);
  assert.deepEqual(buildSaveBody(st, d).settings.caption_style, { font: "Arial", keywords: ["fast"] });
  assert.equal(isDirty(st, d), false);

  delete st.settings.caption_style.keywords;
  const cjk = createDraft(st);
  assert.equal(highlighted(cjk.set), false);
  setHighlight(st, cjk.set, true);
  assert.equal(cjk.set.caption_style.highlight, "#FFD60A");

  st.settings.caption_style = { highlight: "#00E5FF" };
  const own = createDraft(st);
  setHighlight(st, own.set, false);
  setHighlight(st, own.set, true);
  assert.equal(own.set.caption_style.highlight, "#00E5FF"); // the agent's colour comes back

  st.settings.caption_style = null;
  delete st.settings.caption_highlight_default; // a render from before the setting: framx colours the spoken word
  const plain = createDraft(st);
  assert.equal(highlighted(plain.set), true);
  setHighlight(st, plain.set, false);
  setHighlight(st, plain.set, true);
  assert.equal(buildSaveBody(st, plain).settings.caption_style, null);
});

test("held frames, pictures, clips from other files and picture overlays save as the timeline takes them", () => {
  const st = sampleClip();
  st.overlays.push({ i: 1, kind: "media", name: "logo.png", path: "/tmp/logo.png", start: 0, end: 4, box: [0.7, 0.05, 0.25, 0.1], still: true });
  const d = createDraft(st);
  assert.equal(isDirty(st, d), false, "an agent's picture overlay left as it is changes nothing");
  // the first clip split after "Hello" with a held frame between, as Hold the frame at the playhead does
  d.clips.splice(0, 1, { ...d.clips[0], last: 0 },
    { i: null, kind: "freeze", source: "/tmp/talk.mp4", at: 1.55, d: 2, newD: 2, words: [], first: null, last: null, transition: null, removed: false },
    { ...structuredClone(d.clips[0]), first: 1, t: undefined, transition: null });
  d.clips.push({ i: null, kind: "image", source: "/tmp/chart.png", d: 3, newD: 3, words: [], first: null, last: null, transition: null, removed: false });
  d.clips.push({ i: null, kind: "clip", source: "/tmp/broll.mov", in: 0, out: 4.5, speed: 1, words: [], first: null, last: null, transition: null, removed: false });
  d.overlays[1].box = [0, 0, 1, 1];
  d.overlays.push({ i: null, kind: "media", path: "/tmp/badge.png", name: "badge.png", start: 1, end: 3, box: [0.04, 0.04, 0.32, 0.16], removed: false });
  const body = buildSaveBody(st, d);
  assert.deepEqual(body.clips, [
    { i: 0, first: 0, last: 0 },
    { source: "/tmp/talk.mp4", at: 1.55, duration: 2 },
    { i: 0, first: 1, last: 1 },
    { i: 1 },
    { image: "/tmp/chart.png", duration: 3 },
    { source: "/tmp/broll.mov", in: 0, out: 4.5 },
  ]);
  assert.deepEqual(body.overlays.slice(1), [
    { i: 1, start: 0, end: 4, box: [0, 0, 1, 1] },
    { start: 1, end: 3, box: [0.04, 0.04, 0.32, 0.16], image: "/tmp/badge.png" },
  ]);
  assert.equal(isDirty(st, d), true);
});

test("saving keeps an overlay's moving box, captions order, loop and speed unless its box is moved", () => {
  const st = sampleClip();
  // the app shows a moving box at its first place; the timeline keeps the move, above_captions, loop and speed
  st.overlays.push({ i: 1, kind: "media", name: "lower-third-%04d.png", path: "/tmp/lower-third-%04d.png", start: 2, end: 8,
    box: [0.05, 0.7, 0.3, 0.2], still: false, blend: "normal" });
  const d = createDraft(st);
  assert.equal(isDirty(st, d), false);
  d.overlays[1].end = 7;
  assert.deepEqual(buildSaveBody(st, d).overlays[1], { i: 1, start: 2, end: 7 },
    "no box in the body, so the save merges the timeline's own overlay with its four fields");
  d.overlays[1].box = [0.6, 0.1, 0.3, 0.2];
  assert.deepEqual(buildSaveBody(st, d).overlays[1].box, [0.6, 0.1, 0.3, 0.2], "a box the user moves replaces the move");
});

test("picture blend changes can be previewed, reset and saved from an older render", () => {
  const st = sampleClip();
  const picture = { i: 1, kind: "media", path: "/tmp/logo.png", start: 1, end: 3, box: [0, 0, 1, 1] };
  st.overlays.push(picture);
  const d = createDraft(st);
  d.overlays[1].blend = "screen";
  assert.equal(isDirty(st, d), true);
  assert.equal(deriveTimeline(st, d).overlays[1].rough, true);
  assert.equal(buildSaveBody(st, d).overlays[1].blend, "screen");
  d.overlays[1].blend = "normal";
  assert.equal(isDirty(st, d), false);
  st.overlays[1].blend = "multiply";
  assert.equal(buildSaveBody(st, d).overlays[1].blend, "normal");
  d.overlays.push({ ...picture, i: null, blend: "add" });
  assert.equal(buildSaveBody(st, d).overlays.at(-1).blend, "add");
});

test("the agent's own captions show on the timeline while framx's are off, until the speech is re-cut", () => {
  const st = sampleClip();
  st.settings.captions = false;
  assert.equal(deriveTimeline(st, createDraft(st)).cues.length, 0);
  st.caption_file = { name: "own.ass", captions: 2 };
  assert.equal(deriveTimeline(st, createDraft(st)).cues.length, 2);
  const d = createDraft(st);
  d.clips[0].removed = true;
  assert.equal(deriveTimeline(st, d).cues.length, 0); // its lines stay at their output times, so a re-cut hides them
});
