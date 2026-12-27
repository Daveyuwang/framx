import assert from "node:assert/strict";
import test from "node:test";
import {
  alternativePreviewFrames, buildSaveBody, buildTakePreviewBody, cameraEnlargement, cameraSpeed, cameraWindow, canSmooth,
  clipChanged, clipDuration, clipPreviewFrames, cloneDraft, createDraft, createHistory, deriveTimeline, describeCameraMove, describeFrameMove,
  eased, fieldHistory, findingTargets, followsCrop, frameAt, hiddenIn, hides, highlighted, inFrame, isDirty, isSilent, laidOut,
  mutedParts, nextFrame, parseFps, playbackTarget, previewRangeOffset, previewRangeWindow, previewSeekTime, pulledArea, pushHistory, putLayer, redoHistory,
  restyle, sameCamera, setHighlight, setShape, setSilent, shownFit, stepTime, undoHistory, unframed, wordSpan,
} from "../src/framx/ui/draft.js";
import { carryDraft } from "../src/framx/ui/carry-draft.js";
import { followShots } from "../src/framx/ui/follow-shots.js";
import { createPlayhead } from "../src/framx/ui/playhead.js";
import { createKeeper, openHistory, packDraft, unpackDraft } from "../src/framx/ui/kept-draft.js";
import { applyDrag, dragResult, editTarget, longestTransition, splitAt, tickSpacing } from "../src/framx/ui/timeline-edit.js";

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
          { k: 0, w: "Hello", s: 1.1, e: 1.5, cut: [0.95, 1.55] },
          { k: 1, w: "world.", s: 1.6, e: 2.7, cut: [1.55, 2.85] },
        ],
      },
      {
        i: 1, kind: "clip", t: 2.0, end: 5, d: 3.0, in: 5.0, out: 8.0, speed: 1, label: "talk.mp4 [5-8]",
        source: "/tmp/talk.mp4", first: 2, last: 3, transition: null,
        words: [
          { k: 2, w: "Build", s: 5.2, e: 5.8, cut: [5.05, 5.9] },
          { k: 3, w: "fast.", s: 6.0, e: 7.7, cut: [5.9, 7.85] },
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

test("The shots of a changed draft stand on the frames that the movie will have", () => {
  const shot = (i, t, d) => ({ i, kind: "clip", source: "/tmp/a.mp4", in: 1, out: 1.512, speed: 1, t, d, end: t + d, words: [], first: null, last: null, transition: null });
  const st = { ...sampleClip(), fps: 30, duration: 2.033, overlays: [], audio: [], cues: [], // 0.512 s is 15.36 frames
    clips: [shot(0, 0, .5), shot(1, .5, .533), shot(2, 1.033, .5), shot(3, 1.533, .5)] };
  const d = createDraft(st), frames = () => deriveTimeline(st, d).segs.map((s) => [s.t, s.t + s.d].map((x) => +(x * 30).toFixed(1)));
  assert.deepEqual(frames(), [[0, 15], [15, 31], [31, 46], [46, 61]]);
  d.clips[1].out -= .1; // they end at 15.36, 27.72, 43.08 and 58.44
  assert.deepEqual(frames(), [[0, 15], [15, 28], [28, 43], [43, 58]]);
  assert.equal(deriveTimeline(st, d).total, 1.933);
  d.clips[2].transition = { type: "dissolve", d: .1 };
  assert.deepEqual(frames(), [[0, 15], [15, 28], [25, 40], [40, 55]]);
});

test("A time rounded to milliseconds still means the frame that starts there", () => {
  for (const fps of [24000 / 1001, 24, 25, 30000 / 1001, 30, 50, 60]) for (let k = 0; k < 600; k++) {
    const t = Math.round(k / fps * 1000) / 1000;
    assert.equal(frameAt(t, fps), k);
    assert.ok(Math.abs(nextFrame(t, fps) - k / fps) < 1e-9);
    assert.ok(k === 0 || inFrame(t, fps) > k / fps && inFrame(t, fps) < (k + .1) / fps);
  }
  assert.equal(nextFrame(1.25, 30), 38 / 30);
});

test("Whole seconds keep their clock and single frames survive millisecond controls", () => {
  for (const fps of [599 / 25, 24000 / 1001, 30000 / 1001, 30, 60000 / 1001]) {
    let t = 0;
    for (let k = 1; k <= 3600; k++) {
      t = stepTime(t, fps, 1, false);
      assert.equal(t, k);
    }
    for (let k = 0; k < 3600; k++) t = stepTime(t, fps, -1, false);
    assert.equal(t, 0);
    for (const dir of [1, -1]) for (let k = 1; k <= 3600; k++) {
      t = Math.round(stepTime(t, fps, dir, true) * 1000) / 1000;
      assert.equal(frameAt(t, fps), dir > 0 ? k : 3600 - k);
    }
  }
});

test("A player still decoding the first key only has to show the last one", () => {
  const seeks = [];
  const video = new EventTarget();
  video.paused = true;
  Object.defineProperty(video, "currentTime", {
    get() { return seeks.at(-1) ?? 0; },
    set(t) { assert.ok(!video.seeking); video.seeking = true; seeks.push(t); },
  });
  const ready = () => { video.seeking = false; video.dispatchEvent(new Event("seeked")); };
  const player = createPlayhead(video);
  player.seek(0);
  for (let k = 1; k <= 10; k++) {
    const t = player.time() + 1;
    player.seek(t, t + .0002);
    assert.equal(player.time(), k);
  }
  assert.deepEqual(seeks, [1.0002]);
  ready();
  assert.deepEqual(seeks, [1.0002, 10.0002]);
  assert.equal(player.time(), 10);
  player.seek(4);
  player.seek(10, 10.0002);
  ready();
  assert.equal(seeks.length, 2);
  video.paused = false;
  assert.equal(player.time(), video.currentTime);
});

test("A pending frame from an old movie never moves the new movie", () => {
  const video = Object.assign(new EventTarget(), { paused: true, seeking: true, currentTime: 3 });
  const player = createPlayhead(video);
  player.seek(9);
  assert.equal(player.time(), 9);
  player.reset();
  video.currentTime = 0;
  video.seeking = false;
  video.dispatchEvent(new Event("seeked"));
  assert.equal(player.time(), 0);
  assert.equal(video.currentTime, 0);
});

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
  assert.equal(live.segs[0].num, 2); // Removed rows keep their number until save, just as in Inspector.
  assert.match(live.segs[0].label, /^2 /);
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


test("a cut on half a frame falls on the frame that framx takes", () => {
  const still = (d) => ({ i: null, kind: "color", d, newD: d, words: [], first: null, last: null, transition: null, removed: false });
  const starts = (...lengths) => {
    const st = { ...sampleClip(), fps: 30, clips: [], card: [] }, d = createDraft(st);
    d.clips = lengths.map(still);
    return deriveTimeline(st, d).segs.map((s) => Math.round(s.t * 30));
  };
  assert.deepEqual(starts(.35, .35, .35, 1), [0, 10, 21, 32]); // 10.5, 21 and 31.5 frames
  assert.deepEqual(starts(.45, .1, .45, 1), [0, 14, 16, 30]);  // 13.5, 16.5 and 30
});

test("a transition gives way to a shot that gets shorter", () => {
  const shot = (i, t, transition) => ({ i, kind: "clip", source: "/tmp/a.mp4", in: 1, out: 3, speed: 1, t, d: 2, words: [], first: null, last: null, transition });
  const st = { ...sampleClip(), fps: 30, clips: [shot(0, 0, null), shot(1, 1, { type: "fade", d: 1 }), shot(2, 2, { type: "fade", d: 1 })] };
  const saved = (out) => {
    const d = createDraft(st);
    d.clips[1].out = out;
    return [buildSaveBody(st, d).clips.map((c) => c.transition), deriveTimeline(st, d).segs.map((s) => s.fade)];
  };
  assert.deepEqual(saved(3), [[undefined, undefined, undefined], [0, 1, 1]]); // it was saved that way
  assert.deepEqual(saved(2.6), [[undefined, undefined, { type: "fade", d: .56 }], [0, 1, .56]]);
  assert.deepEqual(saved(1.1), [[undefined, null, null], [0, 0, 0]]); // three frames leave no room
});

test("a title saves only the parts of its look that changed", () => {
  const st = sampleClip();
  Object.assign(st.overlays[0], { size: 0.08, color: "#FFFFFF", background: "#101620C8", bold: true });
  const d = createDraft(st), title = d.overlays[0];
  const saved = i => buildSaveBody(st, d).overlays[i];
  const base = { i: 0, text: "Intro", start: 0.2, end: 1.5, position: "top" };
  title.color = "#ffffff"; // the same colour, as a picker writes it
  assert.equal(isDirty(st, d), false);
  assert.deepEqual(saved(0), base);
  Object.assign(title, { color: "#FFD60A", background: null, bold: false });
  assert.equal(isDirty(st, d), true);
  assert.equal(deriveTimeline(st, d).overlays[0].rough, true);
  assert.deepEqual(saved(0), { ...base, color: "#FFD60A", background: "none", bold: false });
  d.overlays.push({ i: null, kind: "text", text: "New", start: 2, end: 3, position: "top", size: 0.12, background: null, removed: false });
  assert.deepEqual(saved(1), { text: "New", start: 2, end: 3, position: "top", size: 0.12 });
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
  assert.equal(addedTl.total, 7.5); // framx shows a new card for 2.5 s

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

test("a save keeps the shape on show when another shot comes first", () => {
  const st = sampleClip(), size = (change = () => {}) => {
    const d = createDraft(st);
    change(d);
    return buildSaveBody(st, d).settings.size;
  };
  assert.equal(size((d) => { d.clips.reverse(); }), "1080x1920");
  assert.equal(size((d) => { d.set.size = "source"; }), "1920x1080"); // picked in the menu, which names it so
  st.settings.size = st.source_size;
  assert.equal(size((d) => { d.clips[0].removed = true; }), "1920x1080");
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
    { i: 0, first: 0, last: 0, on: [1.1, 1.1] },
    { source: "/tmp/talk.mp4", at: 1.55, duration: 2 },
    { i: 0, first: 1, last: 1, on: [1.6, 1.6] },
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

test("pinned audio cues follow clip moves and trims, turn lost when cut out, and keep pin/j_cut/l_cut on save", () => {
  const st = sampleClip();
  st.clips[0].l_cut = 0.4;
  st.clips[1].j_cut = 0.25;
  st.clips[1].first = null;
  st.clips[1].last = null;
  st.clips[1].words = [];
  st.clips[1].source = "/tmp/action.mov";
  st.audio.push({
    i: 1, name: "click.wav", source: "/tmp/click.wav", role: "effect",
    start: 2.95, end: 3.35, in: 0, gain: 0, under: null, duck: 0, fade_out: 0,
    pin: { source: "/tmp/action.mov", at: 6.0, sync: 0.05 },
    anchor: { clip: 1, source: "/tmp/action.mov", at: 6.0, sync: 0.05, until: null, resolved_at: 3.0, lost: false, reason: null, note: null },
    lost: false, wave: [0, 200], beats: [], bars: [], parts: [],
  });

  // Clean draft is not dirty and preserves j_cut, l_cut and pin in buildSaveBody without start/end.
  const d = createDraft(st);
  assert.equal(isDirty(st, d), false);
  const cleanBody = buildSaveBody(st, d);
  assert.equal(cleanBody.clips[0].l_cut, 0.4);
  assert.equal(cleanBody.clips[1].j_cut, 0.25);
  assert.deepEqual(cleanBody.audio[1].pin, { source: "/tmp/action.mov", at: 6.0, sync: 0.05 });
  assert.equal(cleanBody.audio[1].start, undefined);
  assert.equal(cleanBody.audio[1].end, undefined);
  const cleanTl = deriveTimeline(st, d);
  assert.equal(cleanTl.audio[1].start, 2.95);
  assert.equal(cleanTl.audio[1].end, 3.35);
  assert.equal(cleanTl.audio[1].lost, false);
  assert.equal(cleanTl.audio[1].rough, false);

  // Moving clip 1 ahead of clip 0 moves the pinned cue from 2.95-3.35 to 0.95-1.35.
  d.clips.reverse();
  const movedTl = deriveTimeline(st, d);
  assert.equal(movedTl.audio[1].start, 0.95);
  assert.equal(movedTl.audio[1].end, 1.35);
  assert.equal(movedTl.audio[1].lost, false);
  assert.equal(movedTl.audio[1].rough, true);

  // Trimming clip 1's in from 5.0 to 5.5 shifts the cue earlier by 0.5 s (0.45-0.85).
  d.clips[0].in = 5.5;
  const trimmedTl = deriveTimeline(st, d);
  assert.equal(trimmedTl.audio[1].start, 0.45);
  assert.equal(trimmedTl.audio[1].end, 0.85);
  assert.equal(trimmedTl.audio[1].lost, false);

  // Trimming past the pinned moment (in = 6.5 > at = 6.0) marks the cue lost.
  d.clips[0].in = 6.5;
  const lostTrim = deriveTimeline(st, d);
  assert.equal(lostTrim.audio[1].lost, true);
  assert.equal(lostTrim.audio[1].start, 0);
  assert.equal(lostTrim.audio[1].end, 0);

  // Removing the anchored clip also marks the cue lost.
  d.clips[0].in = 5.0;
  d.clips[0].removed = true;
  assert.equal(deriveTimeline(st, d).audio[1].lost, true);

  // Unpinning explicitly sends pin: null with start/end and marks the draft dirty.
  const u = createDraft(st);
  u.audio[1].pin = null;
  assert.equal(isDirty(st, u), true);
  assert.equal(buildSaveBody(st, u).audio[1].pin, null);
  assert.equal(buildSaveBody(st, u).audio[1].start, 2.95);
  assert.equal(buildSaveBody(st, u).audio[1].end, 3.35);
});

test("pinned cue with until follows trims and clamps to clip end in deriveTimeline", () => {
  const st = sampleClip();
  st.clips[0].first = null;
  st.clips[0].last = null;
  st.clips[0].words = [];
  st.audio.push({
    i: 1, name: "riser.wav", source: "/tmp/riser.wav", role: "effect",
    start: 0.5, end: 1.5, in: 0, gain: 0, under: null, duck: 0, fade_out: 0,
    pin: { source: "/tmp/talk.mp4", at: 1.5, until: 2.5 },
    anchor: { clip: 0, source: "/tmp/talk.mp4", at: 1.5, sync: 0, until: 2.5, resolved_at: 0.5, lost: false, reason: null, note: null },
    lost: false, wave: [10, 20], beats: [], bars: [], parts: [],
  });
  const d = createDraft(st);
  d.clips[0].out = 2.2; // trims clip 0 from [1, 3] to [1, 2.2] (length 1.2 s), clamping until 2.5 to clip end 1.2 s
  const tl = deriveTimeline(st, d);
  assert.equal(tl.audio[1].start, 0.5);
  assert.equal(tl.audio[1].end, 1.2);
  assert.equal(tl.audio[1].lost, false);
});

test("findingTargets matches cue_lost without at and clipped_word findings on J/L overhangs", () => {
  const st = sampleClip();
  st.clips[0].l_cut = 0.5;
  st.clips[1].j_cut = 0.4;
  const d = createDraft(st);
  assert.deepEqual(
    findingTargets(st, d, { kind: "cue_lost", at: null, end: null, track: { kind: "audio", index: 0 } }),
    [{ audioIndex: 0, t: null }],
  );
  assert.deepEqual(
    findingTargets(st, d, { kind: "clipped_word", at: 2.5, end: null, track: { kind: "video", index: 0 } }),
    [{ index: 0, t: 2.5 }],
  );
  assert.deepEqual(
    findingTargets(st, d, { kind: "clipped_word", at: 1.6, end: null, track: { kind: "video", index: 1 } }),
    [{ index: 1, t: 1.6 }],
  );
});

test("deriveTimeline preserves head-trimmed lead time, keeps lost cues lost on note edits, and clears lost on unpin", () => {
  const st = sampleClip();
  st.clips[0].first = null;
  st.clips[0].last = null;
  st.clips[0].words = [];
  st.audio = [
    {
      i: 0, name: "click25.wav", source: "/tmp/click25.wav", role: "effect",
      start: 0.0, end: 0.35, in: 0.15, request_in: 0.0, speed: 1, source_duration: 0.5,
      gain: 0, under: null, duck: 0, fade_out: 0,
      pin: { source: "/tmp/talk.mp4", at: 1.1, sync: 0.25 },
      anchor: { clip: 0, source: "/tmp/talk.mp4", at: 1.1, sync: 0.25, in: 0.0, duration: 0.5, until: null, resolved_at: 0.10, lost: false, reason: null, note: null },
      lost: false, wave: [0, 200], beats: [], bars: [], parts: [],
    },
    {
      i: 1, name: "short.wav", source: "/tmp/short.wav", role: "effect",
      start: 0.0, end: 0.0, in: 0.0, request_in: 0.0, speed: 1, source_duration: 0.2,
      gain: 0, under: null, duck: 0, fade_out: 0,
      pin: { source: "/tmp/talk.mp4", at: 1.0, sync: 0.2 },
      anchor: { clip: 0, source: "/tmp/talk.mp4", at: 1.0, sync: 0.2, in: 0.0, duration: 0.2, until: null, resolved_at: 0.0, lost: true, reason: "cue finishes before 0.00 s of the timeline", note: null },
      lost: true, wave: [], beats: [], bars: [], parts: [],
    },
  ];

  // Unrelated note edit must not resurrect a cue lost before 0.00 s.
  const dNote = createDraft(st);
  dNote.note = "just a note";
  const tlNote = deriveTimeline(st, dNote);
  assert.equal(tlNote.audio[1].lost, true);
  assert.equal(tlNote.audio[1].start, 0);
  assert.equal(tlNote.audio[1].end, 0);
  assert.equal(tlNote.audio[1].rough, false);

  // Inserting a 2.0 s clip before clip 0 shifts head-trimmed cue to full 1.85-2.35 s (0.25 s lead, 0.50 s length).
  const dShift = createDraft(st);
  dShift.clips.unshift({ i: null, kind: "color", d: 2.0, newD: 2.0, words: [], first: null, last: null, transition: null, removed: false });
  const tlShift = deriveTimeline(st, dShift);
  assert.equal(tlShift.audio[0].start, 1.85);
  assert.equal(tlShift.audio[0].end, 2.35);
  assert.equal(tlShift.audio[0].lost, false);
  // Previously lost-before-0 cue now lands at 1.80-2.00 s and revives accurately.
  assert.equal(tlShift.audio[1].start, 1.8);
  assert.equal(tlShift.audio[1].end, 2.0);
  assert.equal(tlShift.audio[1].lost, false);

  // Speed != 1 divides both pre-sync lead time and remaining source duration by speed.
  const dSpeed = createDraft(st);
  dSpeed.audio[0].speed = 2;
  dSpeed.clips.unshift({ i: null, kind: "color", d: 2.0, newD: 2.0, words: [], first: null, last: null, transition: null, removed: false });
  const tlSpeed = deriveTimeline(st, dSpeed);
  assert.equal(tlSpeed.audio[0].start, 1.975); // tAt=2.10, lead=0.25/2=0.125
  assert.equal(tlSpeed.audio[0].end, 2.225);   // avail=0.50/2=0.250

  // Unpinning a lost cue clears lost, marks rough, and omits start/end from buildSaveBody.
  const dUnpinLost = createDraft(st);
  dUnpinLost.audio[1].pin = null;
  const tlUnpinLost = deriveTimeline(st, dUnpinLost);
  assert.equal(tlUnpinLost.audio[1].lost, false);
  assert.equal(tlUnpinLost.audio[1].rough, true);
  assert.equal(tlUnpinLost.audio[1].start, 0);
  assert.equal(tlUnpinLost.audio[1].end, 0.2);
  const bodyUnpinLost = buildSaveBody(st, dUnpinLost);
  assert.equal(bodyUnpinLost.audio[1].pin, null);
  assert.equal(bodyUnpinLost.audio[1].start, undefined);
  assert.equal(bodyUnpinLost.audio[1].end, undefined);
});

test("story outline, clip story, alternative and take round-trip cleanly through draft, undo and buildSaveBody", () => {
  const st = sampleClip();
  st.story = ["setup", "payoff"];
  st.clips[0].story = "setup";
  st.clips[0].alternative = {
    label: "alt.mov [0-3]", kind: "clip", source: "/tmp/alt.mov", duration: 3.0,
    fits: true, shortfall: 0, neighbour_frames: [0, 150], neighbour_s: [0, 5], story: "wide setup",
  };
  st.clips[1].story = "payoff";

  const d0 = createDraft(st);
  assert.deepEqual(d0.story, ["setup", "payoff"]);
  assert.equal(d0.clips[0].story, "setup");
  assert.equal(d0.clips[0].take, "original");
  assert.deepEqual(d0.clips[0].alternative, st.clips[0].alternative);
  assert.equal(clipChanged(st, d0.clips[0]), false);
  assert.equal(isDirty(st, d0), false);

  // Clean save body keeps story labels and outline without emitting take="original".
  const cleanBody = buildSaveBody(st, d0);
  assert.deepEqual(cleanBody.story, ["setup", "payoff"]);
  assert.equal(cleanBody.clips[0].story, "setup");
  assert.equal(cleanBody.clips[0].take, undefined);
  assert.equal(cleanBody.clips[1].story, "payoff");

  // Mutating draft story or alternative does not mutate st.
  d0.story.push("epilogue");
  d0.clips[0].alternative.label = "changed";
  assert.deepEqual(st.story, ["setup", "payoff"]);
  assert.equal(st.clips[0].alternative.label, "alt.mov [0-3]");

  // Swapping take to "alternative" and editing clip story mark dirty, emit take/story, and undo cleanly.
  let hist = createHistory(createDraft(st));
  const swapped = structuredClone(hist.present);
  swapped.clips[0].take = "alternative";
  swapped.clips[0].story = "arrival";
  swapped.story = ["arrival", "payoff"];
  hist = pushHistory(hist, swapped);
  assert.equal(clipChanged(st, hist.present.clips[0]), true);
  assert.equal(isDirty(st, hist.present), true);
  const swapBody = buildSaveBody(st, hist.present);
  assert.deepEqual(swapBody.story, ["arrival", "payoff"]);
  assert.equal(swapBody.clips[0].take, "alternative");
  assert.equal(swapBody.clips[0].story, "arrival");

  // Undo restores clean state and preserves alternative metadata.
  hist = undoHistory(hist);
  assert.equal(clipChanged(st, hist.present.clips[0]), false);
  assert.equal(isDirty(st, hist.present), false);
  assert.equal(hist.present.clips[0].take, "original");
  assert.equal(hist.present.clips[0].alternative.label, "alt.mov [0-3]");

  // Clearing clip story and timeline outline emits explicit null so the server clears them.
  const cleared = createDraft(st);
  cleared.clips[1].story = "  ";
  cleared.story = [];
  assert.equal(clipChanged(st, cleared.clips[1]), true);
  assert.equal(isDirty(st, cleared), true);
  const clearBody = buildSaveBody(st, cleared);
  assert.equal(clearBody.clips[1].story, null);
  assert.equal(clearBody.story, null);

  // Plain state without story/alternative omits story and take from buildSaveBody.
  const plain = sampleClip();
  const plainBody = buildSaveBody(plain, createDraft(plain));
  assert.equal("story" in plainBody, false);
  assert.equal("story" in plainBody.clips[0], false);
  assert.equal("take" in plainBody.clips[0], false);
});

test("deriveTimeline keeps timing and cues on story edits, updates pinned audio on take swap, and splits take once", () => {
  const st = sampleClip();
  st.story = ["setup", "payoff"];
  st.clips[0].story = "setup";
  st.clips[0].alternative = {
    label: "alt.mov [0-3]", kind: "clip", source: "/tmp/alt.mov", duration: 3.0,
    fits: true, shortfall: 0, neighbour_frames: [0, 150], neighbour_s: [0, 5],
  };
  st.audio.push({
    i: 1, name: "hit.wav", source: "/tmp/hit.wav", role: "effect",
    start: 0.5, end: 1.0, in: 0, gain: 0, under: null, duck: 0, fade_out: 0,
    pin: { source: "/tmp/talk.mp4", at: 1.5 },
    anchor: { clip: 0, source: "/tmp/talk.mp4", at: 1.5, sync: 0, until: null, resolved_at: 0.5, lost: false, reason: null, note: null },
    lost: false, wave: [10, 20], beats: [], bars: [], parts: [],
  });

  // Editing only clip story keeps timingIntact, cues, exact clip durations, and pinned audio intact.
  const dStory = createDraft(st);
  dStory.clips[0].story = "arrival";
  const tlStory = deriveTimeline(st, dStory);
  assert.equal(tlStory.dirty, true);
  assert.equal(tlStory.timingIntact, true);
  assert.equal(tlStory.cues.length, 2);
  assert.equal(tlStory.total, 5.0);
  assert.deepEqual(tlStory.segs.map((s) => [s.t, s.d, s.rough]), [[0, 2, false], [2, 3, false]]);
  assert.equal(tlStory.audio[1].lost, false);
  assert.equal(tlStory.audio[1].start, 0.5);

  // Toggling take="alternative" preserves fixed slot duration, marks segment rough, and marks pinned audio lost.
  const dTake = createDraft(st);
  dTake.clips[0].take = "alternative";
  const tlTake = deriveTimeline(st, dTake);
  assert.equal(tlTake.dirty, true);
  assert.equal(tlTake.timingIntact, false);
  assert.equal(tlTake.cues.length, 0);
  assert.equal(tlTake.total, 5.0);
  assert.deepEqual(tlTake.segs.map((s) => [s.t, s.d, s.rough]), [[0, 2, true], [2, 3, false]]);
  assert.equal(tlTake.audio[1].lost, true);

  // Splitting a clip that has take="alternative" emits take="alternative" only on the first half.
  const dSplit = createDraft(st);
  dSplit.clips[0].take = "alternative";
  const part1 = { ...dSplit.clips[0], last: 0 };
  const part2 = { ...structuredClone(dSplit.clips[0]), first: 1, t: undefined, transition: null };
  dSplit.clips.splice(0, 1, part1, part2);
  const splitBody = buildSaveBody(st, dSplit);
  assert.equal(splitBody.clips[0].take, "alternative");
  assert.equal(splitBody.clips[1].take, undefined);
});

test("camera moves round-trip through draft, dirty, undo, buildSaveBody, and deriveTimeline without breaking timingIntact", () => {
  const st = sampleClip();
  st.fps = 30;
  st.frames = 150;
  st.clips[0].camera = {
    from: [0.5, 0.5, 1.0],
    to: [0.5, 0.5, 1.3],
    start: 0,
    land: 1.5,
    ease: "ease_in_out",
    windows: [[0.34, 0, 0.32, 1], [0.38, 0.12, 0.24, 0.77]],
  };
  const d0 = createDraft(st);
  assert.equal(isDirty(st, d0), false);
  assert.equal(clipChanged(st, d0.clips[0]), false);
  assert.equal("camera" in buildSaveBody(st, d0).clips[0], false);

  // Mutating draft camera does not mutate st.
  d0.clips[0].camera.to[2] = 1.6;
  assert.equal(st.clips[0].camera.to[2], 1.3);

  // Editing camera marks dirty and segment rough while keeping timingIntact and speech cues intact.
  let hist = createHistory(createDraft(st));
  const edited = structuredClone(hist.present);
  edited.clips[0].camera.to = [0.6, 0.5, 1.4];
  edited.clips[0].camera.ease = "ease_out";
  edited.clips[0].camera.start = 0.2;
  hist = pushHistory(hist, edited);
  assert.equal(clipChanged(st, hist.present.clips[0]), true);
  assert.equal(isDirty(st, hist.present), true);
  const tl = deriveTimeline(st, hist.present);
  assert.equal(tl.timingIntact, true);
  assert.equal(tl.cues.length, 2);
  assert.equal(tl.segs[0].rough, true);
  assert.equal(tl.segs[1].rough, false);
  assert.equal(tl.audioSpans[0].rough, false);
  assert.equal(tl.audioSpans[1].rough, false);
  const body = buildSaveBody(st, hist.present);
  assert.deepEqual(body.clips[0].camera, {
    from: [0.5, 0.5, 1],
    to: [0.6, 0.5, 1.4],
    ease: "ease_out",
    start: 0.2,
    land: 1.5,
  });
  assert.equal("windows" in body.clips[0].camera, false);

  // Undo restores clean state.
  hist = undoHistory(hist);
  assert.equal(isDirty(st, hist.present), false);
  assert.equal(sameCamera(hist.present.clips[0].camera, st.clips[0].camera), true);

  // Removing camera emits explicit camera: null.
  const removed = createDraft(st);
  removed.clips[0].camera = null;
  assert.equal(isDirty(st, removed), true);
  assert.equal(buildSaveBody(st, removed).clips[0].camera, null);

  // Adding a camera to a clip without one emits camera payload.
  const added = createDraft(st);
  added.clips[1].camera = { from: [0.5, 0.5, 1], to: [0.5, 0.5, 1.15], start: 0, land: null, ease: "ease_in_out" };
  assert.deepEqual(buildSaveBody(st, added).clips[1].camera, {
    from: [0.5, 0.5, 1],
    to: [0.5, 0.5, 1.15],
    ease: "ease_in_out",
  });
});

test("describeCameraMove, cameraWindow, eased, enlargement, and speed match camera math", () => {
  assert.equal(describeCameraMove({ from: [0.5, 0.5, 1.0], to: [0.5, 0.5, 1.0] }), "Fixed frame");
  assert.equal(describeCameraMove({ from: [0.5, 0.5, 1.3], to: [0.5, 0.5, 1.3] }), "Hold 1.3x");
  assert.equal(describeCameraMove({ from: [0.5, 0.5, 1.0], to: [0.5, 0.5, 1.3] }), "Push in 1.3x");
  assert.equal(describeCameraMove({ from: [0.5, 0.5, 1.4], to: [0.5, 0.5, 1.0] }), "Pull out");
  assert.equal(describeCameraMove({ from: [0.5, 0.5, 1.6], to: [0.5, 0.5, 1.2] }), "Pull out to 1.2x");
  assert.equal(describeCameraMove({ from: [0.3, 0.5, 1.2], to: [0.7, 0.5, 1.2] }), "Pan right");
  assert.equal(describeCameraMove({ from: [0.7, 0.5, 1.2], to: [0.3, 0.5, 1.2] }), "Pan left");
  assert.equal(describeCameraMove({ from: [0.5, 0.7, 1.2], to: [0.5, 0.3, 1.2] }), "Tilt up");
  assert.equal(describeCameraMove({ from: [0.5, 0.3, 1.2], to: [0.5, 0.7, 1.2] }), "Tilt down");
  assert.equal(describeCameraMove({ from: [0.3, 0.5, 1.0], to: [0.7, 0.5, 1.3] }), "Pan right, push in 1.3x");

  // Window clamping inside 16:9 picture into 9:16 frame at zoom 1.
  const w = cameraWindow([1920, 1080], [1080, 1920], [0.0, 0.5, 1.0]);
  assert.equal(w[0], 0);
  assert.ok(Math.abs((w[2] - w[0]) - (9 / 16) / (16 / 9)) < 1e-6);
  assert.equal(eased(0.5, "linear"), 0.5);
  assert.equal(eased(0.5, "ease_in"), 0.125);
  assert.equal(eased(0.5, "ease_out"), 0.875);
  assert.equal(eased(0.5, "ease_in_out"), 0.5);
  assert.deepEqual([0, 1].map((p) => eased(p, "ease_in", [0.5, 1])), [0, 1]);
  assert.equal(eased(0.5, "ease_in", [0, 0.5]), 0.125); // a piece keeps the pace of the whole move
  assert.equal(eased(0.5, "ease_in_out", [0.5, 1]), 0.875);

  // Enlargement and speed warnings.
  const softCam = { from: [0.5, 0.5, 1.0], to: [0.5, 0.5, 2.0], start: 0, land: 1.0, ease: "linear" };
  assert.ok(cameraEnlargement(softCam, [1280, 720], [1920, 1080]) > 1.5);
  const fastCam = { from: [0.1, 0.5, 1.5], to: [0.9, 0.5, 1.5], start: 0, land: 1.0, ease: "linear" };
  assert.ok(cameraSpeed(fastCam, [1920, 1080], [1920, 1080], 1.0, 30).mean >= 0.12);
});

test("deriveTimeline exposes V1 metadata, A1 J/L audioSpans, and pinned ownerDraftIndex and pinAtOut", () => {
  const st = sampleClip();
  st.clips[0].story = "Hook";
  st.clips[0].l_cut = 0.5;
  st.clips[0].shot = { id: "s1", take: "v1", stage: "preview", status: "preview", reasons: [], marks: {} };
  st.clips[1].alternative = { label: "alt.mov", kind: "clip", source: "/tmp/alt.mov", duration: 3, fits: true, shortfall: 0 };
  st.audio.push({
    i: 1, name: "whoosh.wav", source: "/tmp/whoosh.wav", role: "effect",
    start: 2.5, end: 3.1, in: 0, gain: 0, under: null, duck: 0, fade_out: 0,
    pin: { source: "/tmp/talk.mp4", at: 5.5 },
    anchor: { clip: 1, source: "/tmp/talk.mp4", at: 5.5, sync: 0, until: null, resolved_at: 2.5, lost: false, reason: null },
    lost: false, wave: [0, 100], beats: [], bars: [], parts: [],
  });
  const d = createDraft(st);
  const tl = deriveTimeline(st, d);
  assert.equal(tl.segs[0].story, "Hook");
  assert.equal(tl.segs[0].shotStatus, "preview");
  assert.equal(tl.segs[0].l_cut, 0.5);
  assert.equal(tl.segs[1].hasAlternative, true);
  assert.equal(tl.segs[1].take, "original");
  assert.equal(tl.audio[1].ownerDraftIndex, 1);
  assert.equal(tl.audio[1].pinAtOut, 2.5);
  assert.equal(tl.audio[1].draftAudioIndex, 1);
  assert.deepEqual(tl.audioSpans.map((s) => [s.draftIndex, s.start, s.end]), [[0, 0, 2.5], [1, 2.5, 5]]);

  // Trimming clip 1 past pin.at marks sound lost while retaining ownerDraftIndex on clip 1.
  d.clips[1].first = 3; // word 3 starts at 6.0 > 5.5
  const tlLost = deriveTimeline(st, d);
  assert.equal(tlLost.audio[1].lost, true);
  assert.equal(tlLost.audio[1].ownerDraftIndex, 1);
  assert.equal(tlLost.audio[1].pinAtOut, null);

  // Moving clip 0 with l_cut to the end or adding a transition suppresses the A1 overhang.
  const dBlocked = createDraft(st);
  dBlocked.clips[1].transition = { type: "fade", d: 0.5 };
  const tlBlocked = deriveTimeline(st, dBlocked);
  assert.equal(tlBlocked.audioSpans[0].l_cut, 0);
  assert.equal(tlBlocked.audioSpans[0].end, 2);
});

test("findingTargets routes linked shots, subject_cut after trims, and overlay targets", () => {
  const st = sampleClip();
  st.overlays.push({ i: 1, kind: "media", name: "hud.png", path: "/tmp/hud.png", start: 0.5, end: 2.0, box: [0, 0, 1, 1], still: true });
  const d = createDraft(st);

  // Structured overlay track and detail-prefix fallback both resolve to overlayIndex 1.
  assert.deepEqual(
    findingTargets(st, d, { kind: "shot_preview", at: 0.5, end: 2.0, track: { kind: "overlay", index: 1 }, detail: "overlay 2: preview" }),
    [{ overlayIndex: 1, t: 0.5 }],
  );
  assert.deepEqual(
    findingTargets(st, d, { kind: "shot_stale", at: 0.5, end: 2.0, track: null, detail: "overlay 2: frames changed" }),
    [{ overlayIndex: 1, t: 0.5 }],
  );
  d.overlays[1].removed = true;
  assert.deepEqual(
    findingTargets(st, d, { kind: "shot_preview", at: 0.5, end: 2.0, track: { kind: "overlay", index: 1 }, detail: "overlay 2: preview" }),
    [],
  );

  // Clip-level video findings route even when at is null or outside a word-trimmed draft sub-range.
  d.clips[0].first = 1; // trims away word 0 (0.1-0.5 s)
  assert.deepEqual(
    findingTargets(st, d, { kind: "subject_cut", at: 0.2, end: 0.4, track: { kind: "video", index: 0 } }),
    [{ index: 0, t: 0.2 }],
  );
  assert.deepEqual(
    findingTargets(st, d, { kind: "shot_stale", at: null, end: null, track: { kind: "video", index: 0 } }),
    [{ index: 0, t: 0 }],
  );
});

test("range preview helpers handle rational fps, offsets, seek times, and dirty draft bounds", () => {
  assert.equal(parseFps(24), 24);
  assert.equal(parseFps("24/1"), 24);
  assert.ok(Math.abs(parseFps("30000/1001") - 30000 / 1001) < 1e-9);
  assert.equal(parseFps(null), 30);

  // Offset and window on rational NTSC fps.
  const offset = previewRangeOffset([120, 270], "30000/1001");
  assert.ok(Math.abs(offset - 120 / (30000 / 1001)) < 1e-6);
  const win = previewRangeWindow([60, 180], 30);
  assert.deepEqual(win, [2, 6]);
  assert.equal(previewRangeWindow(null, 30), null);

  // Seeking maps full-timeline span + fraction into the range-offset video time.
  const spans = [[0, 2], [2, 5], [5, 8]];
  assert.equal(previewSeekTime(spans, 1, 0, 2), 0);
  assert.equal(previewSeekTime(spans, 1, 0.5, 2), 1.5);
  assert.equal(previewSeekTime(spans, 0, 0, 2), 0);
  assert.equal(previewSeekTime(spans, null, 0, 2), 0);

  // Exact clipPreviewFrames when slot timing is intact vs derived bounds after trim/reorder.
  const st = sampleClip();
  st.fps = 30;
  st.frames = 150;
  st.clips[0].start_frame = 0;
  st.clips[0].frames = 60;
  st.clips[1].start_frame = 60;
  st.clips[1].frames = 90;
  const d = createDraft(st);
  assert.deepEqual(clipPreviewFrames(st, d, 1, 0), [60, 150]);
  assert.deepEqual(clipPreviewFrames(st, d, 1, 1), [30, 150]);

  // Reordering shifts clip 1 to the start and derives its new frame range.
  d.clips.reverse();
  assert.deepEqual(clipPreviewFrames(st, d, 0, 0), [0, 90]);
  assert.deepEqual(clipPreviewFrames(st, d, 1, 0), [90, 150]);
  // Padding past both ends covers the full rough draft, returning null so full preview runs safely.
  assert.equal(clipPreviewFrames(st, d, 0, 5), null);
});

test("pinned sounds track ownerDraftIndex, pinAtOut, and overlay draftOverlayIndex across moves and removals", () => {
  const st = sampleClip();
  st.clips[0].first = null;
  st.clips[0].last = null;
  st.clips[0].words = [];
  st.clips[1].first = null;
  st.clips[1].last = null;
  st.clips[1].words = [];
  st.clips[1].source = "/tmp/action.mov";
  st.overlays.push({ i: 1, kind: "media", name: "badge.png", path: "/tmp/badge.png", start: 1, end: 3, box: [0, 0, 1, 1], still: true });
  st.audio.push({
    i: 1, name: "snap.wav", source: "/tmp/snap.wav", role: "effect",
    start: 2.95, end: 3.35, in: 0, gain: 0, under: null, duck: 0, fade_out: 0,
    pin: { source: "/tmp/action.mov", at: 6.0, sync: 0.05 },
    anchor: { clip: 1, source: "/tmp/action.mov", at: 6.0, sync: 0.05, until: null, resolved_at: 3.0, lost: false, reason: null },
    lost: false, wave: [0, 120], beats: [], bars: [], parts: [],
  });
  const d = createDraft(st);
  // Removing overlay 0 still preserves draftOverlayIndex = 1 on the remaining overlay.
  d.overlays[0].removed = true;
  // Reversing clips moves action.mov to draftIndex 0; pinned sound tracks ownerDraftIndex = 0 and pinAtOut = 1.0.
  d.clips.reverse();
  const tl = deriveTimeline(st, d);
  assert.equal(tl.overlays.length, 1);
  assert.equal(tl.overlays[0].draftOverlayIndex, 1);
  assert.equal(tl.audio[1].ownerDraftIndex, 0);
  assert.equal(tl.audio[1].pinAtOut, 1.0);
  assert.equal(tl.audio[1].draftAudioIndex, 1);
  assert.equal(tl.audio[1].lost, false);

  // Removing clip 0 loses the pinned sound and clears pinAtOut.
  d.clips[0].removed = true;
  const tlRemoved = deriveTimeline(st, d);
  assert.equal(tlRemoved.audio[1].lost, true);
  assert.equal(tlRemoved.audio[1].pinAtOut, null);
});

test("alternative comparison uses neighbour_frames even when alternative take is active, and builds clean take payloads", () => {
  const st = sampleClip();
  st.version = "v7";
  st.fps = 30;
  st.frames = 150;
  st.clips[0].start_frame = 0;
  st.clips[0].frames = 60;
  st.clips[1].start_frame = 60;
  st.clips[1].frames = 90;
  st.clips[1].alternative = {
    label: "wide.mov [0-3]", kind: "clip", source: "/tmp/wide.mov", duration: 3.0,
    fits: true, shortfall: 0, neighbour_frames: [30, 150], neighbour_s: [1, 5],
  };

  const d = createDraft(st);
  assert.deepEqual(alternativePreviewFrames(st, d, 1), [30, 150]);

  // Toggling take alone preserves slot timing, so neighbour_frames stays exact.
  d.clips[1].take = "alternative";
  assert.deepEqual(alternativePreviewFrames(st, d, 1), [30, 150]);

  // Building preview payloads for both takes does not mutate the live draft.
  const bounds = alternativePreviewFrames(st, d, 1);
  const origBody = buildTakePreviewBody(st, d, 1, "original", bounds);
  const altBody = buildTakePreviewBody(st, d, 1, "alternative", bounds);
  assert.equal(d.clips[1].take, "alternative");
  assert.equal(origBody.version, "v7");
  assert.deepEqual(origBody.preview_frames, [30, 150]);
  assert.equal(origBody.clips[1].take, undefined);
  assert.equal(altBody.clips[1].take, "alternative");
  assert.deepEqual(altBody.preview_frames, [30, 150]);

  // Reordering shifts the clip to the start, falling back to derived +/- 1 s range.
  d.clips.reverse();
  assert.deepEqual(alternativePreviewFrames(st, d, 0), [0, 120]);
});

test("describeFrameMove names self-review camera and frame moves by direction", () => {
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.5, 1.0, 1.25] }), "Push in 1.3x");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.5, 1.3, 1.0] }), "Pull out");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.5, 1.5, 1.2] }), "Pull out to 1.2x");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.5, 1.0, 1.0], before: { focus: [0.5, 0.5], zoom: [1.0, 1.2] } }), "Widen framing");
  assert.equal(describeFrameMove({ move: "frame", values: [0.7, 0.5, 1.0, 1.0], before: { focus: [0.5, 0.5], zoom: null } }), "Pan right");
  assert.equal(describeFrameMove({ move: "frame", values: [0.3, 0.5, 1.0, 1.0], before: { focus: [0.5, 0.5], zoom: null } }), "Pan left");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.7, 1.0, 1.0], before: { focus: [0.5, 0.5], zoom: null } }), "Tilt down");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.3, 1.0, 1.0], before: { focus: [0.5, 0.5], zoom: null } }), "Tilt up");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.5, 1.25, 1.25] }), "Zoom 1.3x");
  assert.equal(describeFrameMove({ move: "frame", values: [0.5, 0.5, 1.0, 1.0] }), "Framing");
  assert.equal(describeFrameMove({ move: "camera", camera: { from: [0.7, 0.5, 1.2], to: [0.3, 0.5, 1.2] } }), "Pan left");
  assert.equal(describeFrameMove({ move: "camera", values: [1, -1] }), "Tilt up");
  assert.equal(describeFrameMove(null), "Framing");
});

test("A shot cut at a word is as long as framx cuts it, and unpinning handles newly-lost and revived cues", () => {
  const st = sampleClip();
  st.clips[0].words = [
    { k: 0, w: "One", s: 1.0, e: 1.4, cut: [0.85, 1.41] },
    { k: 1, w: "two", s: 1.44, e: 1.8, cut: [1.41, 1.95] },
    { k: 2, w: "three", s: 2.3, e: 2.6, cut: [2.15, 2.75] },
  ];
  st.clips[0].first = 0;
  st.clips[0].last = 2;
  st.clips[0].in = 0.85;
  st.clips[0].out = 2.8;
  st.clips[0].d = 1.95;

  const length = (ends) => Math.round(100 * clipDuration({ ...st.clips[0], ...ends }, st.clips[0])) / 100;
  assert.deepEqual([length({}), length({ last: 1 }), length({ first: 1 }), length({ first: 1, last: 1 })], [1.95, 1.1, 1.39, 0.54]);

  // Unpinning a cue that became lost after removing its owner clip emits start: 0 and never inverts end < start.
  st.clips[1].first = null;
  st.clips[1].last = null;
  st.clips[1].words = [];
  st.clips[1].source = "/tmp/action.mov";
  st.audio = [
    {
      i: 0, name: "click.wav", source: "/tmp/click.wav", role: "effect",
      start: 2.95, end: 3.35, in: 0, request_in: 0, speed: 1, source_duration: 0.4,
      gain: 0, under: null, duck: 0, fade_out: 0,
      pin: { source: "/tmp/action.mov", at: 6.0, sync: 0.05 },
      anchor: { clip: 1, source: "/tmp/action.mov", at: 6.0, sync: 0.05, until: null, resolved_at: 3.0, lost: false },
      lost: false, wave: [0, 200], beats: [], bars: [], parts: [],
    },
    {
      i: 1, name: "short.wav", source: "/tmp/short.wav", role: "effect",
      start: 0.0, end: 0.0, in: 0.0, request_in: 0.0, speed: 1, source_duration: 0.2,
      gain: 0, under: null, duck: 0, fade_out: 0,
      pin: { source: "/tmp/talk.mp4", at: 1.0, sync: 0.2 },
      anchor: { clip: 0, source: "/tmp/talk.mp4", at: 1.0, sync: 0.2, in: 0.0, duration: 0.2, until: null, resolved_at: 0.0, lost: true },
      lost: true, wave: [], beats: [], bars: [], parts: [],
    },
  ];

  // Newly lost cue unpinned (start/end cleared) previews at 0..0.4 and emits start: 0.
  const dLost = createDraft(st);
  dLost.clips[1].removed = true;
  dLost.audio[0].pin = null;
  dLost.audio[0].start = null;
  dLost.audio[0].end = null;
  const tlLost = deriveTimeline(st, dLost);
  assert.equal(tlLost.audio[0].start, 0);
  assert.equal(tlLost.audio[0].end, 0.4);
  assert.deepEqual(buildSaveBody(st, dLost).audio[0], { i: 0, fade_out: 0, gain: 0, pin: null, start: 0 });

  // Revived cue (orig.lost === true) unpinned with resolved start/end emits start and end on save.
  const dRevive = createDraft(st);
  dRevive.clips.unshift({ i: null, kind: "color", d: 2.0, newD: 2.0, words: [], first: null, last: null, transition: null, removed: false });
  const beforeUnpin = deriveTimeline(st, dRevive).audio[1];
  assert.equal(beforeUnpin.lost, false);
  dRevive.audio[1].pin = null;
  dRevive.audio[1].start = beforeUnpin.start;
  dRevive.audio[1].end = beforeUnpin.end;
  dRevive.audio[1].in = beforeUnpin.in;
  const reviveBody = buildSaveBody(st, dRevive).audio[1];
  assert.equal(reviveBody.pin, null);
  assert.equal(reviveBody.start, beforeUnpin.start);
  assert.equal(reviveBody.end, beforeUnpin.end);
});

test("Supplied lines keep output times and source indices, independent of speech and picture trims", () => {
  const st = sampleClip();
  st.subtitles = [
    { start: 2.4, end: 5.9, text: "快一点。" },
    { start: 0, end: 1, text: "你好！" },
  ];
  const d = createDraft(st);
  const live = deriveTimeline(st, d);
  assert.deepEqual(live.cues, st.cues);
  assert.deepEqual(live.subtitles.map(line => [line.index, line.end]), [[1, 1], [0, 5]]);
  assert.equal(isDirty(st, d), false);
  assert.equal("subtitles" in buildSaveBody(st, d), false);
  d.set.captions = false;
  d.clips[0].removed = true;
  d.subtitles[1].text = "你好，世界！";
  assert.deepEqual(deriveTimeline(st, d).cues, []);
  const [first, last] = deriveTimeline(st, d).subtitles;
  assert.equal(first.rough, true);
  assert.equal(first.text, "你好，世界！");
  assert.equal(last.start, 2.4);
  assert.equal(last.rough, false);
  assert.equal(st.subtitles[1].text, "你好！");
  assert.deepEqual(buildSaveBody(st, d).subtitles, [st.subtitles[0], { start: 0, end: 1, text: first.text }]);
  d.subtitles.length = 0;
  assert.deepEqual(buildSaveBody(st, d).subtitles, []);
});

function tripClip() {
  const shot = (i, t, d, at) => ({ i, kind: "clip", t, end: t + d, d, in: at, out: at + d, speed: 1, label: "trip.mp4",
    source: "/tmp/trip.mp4", first: null, last: null, words: [], transition: null });
  const text = (i, words, start, end) => ({ i, kind: "text", text: words, start, end, position: "top" });
  return {
    ...sampleClip(), fps: 24, duration: 7, cues: [],
    clips: [shot(0, 0, 2, 0), shot(1, 2, 3, 3), shot(2, 5, 2, 7)],
    overlays: [text(0, "Second", 2.2, 4.5), text(1, "The end", 5.2, 6.8),
      { i: 2, kind: "media", name: "logo.png", path: "/tmp/logo.png", box: [0, 0, .1, .1], still: true, start: 0, end: 7 }],
    subtitles: [{ start: .2, end: 1.8, text: "One" }, { start: 2.5, end: 4, text: "Two" }, { start: 5.1, end: 6.9, text: "Three" }],
    audio: [{ i: 0, name: "bed.wav", role: "music", start: 0, end: 7, in: 0, under: 18, duck: 0 },
      { i: 1, name: "door.wav", role: "effect", start: 5.1, end: 5.6, in: 1, gain: 0 }],
  };
}

const played = (rows) => rows.map((x) => (x.removed ? null : [x.start, x.end]));

// One edit in Studio: the change itself, then everything on other tracks follows. Returns where the items play.
function step(st, d, edit = () => {}) {
  edit(d);
  followShots(st, d);
  return [played(d.overlays), played(d.subtitles), played(d.audio)];
}

// Cut the shot at `index` in two at a time of the movie, as the razor does.
function razor(st, d, time) {
  const { index, parts } = splitAt(st, d, deriveTimeline(st, d), time);
  d.clips.splice(index, 1, ...parts);
}

const newShot = (d) => ({ i: null, kind: "image", source: "/tmp/map.png", d, newD: d, words: [], transition: null, removed: false });
const newText = (start, end) => ({ i: null, kind: "text", text: "New", start, end, position: "top", removed: false });

test("Titles, pictures, subtitles and effects follow the shots they sit on", () => {
  // "Second" and "Two" sit on the second shot, "The end", "Three" and the door on the last one. Music and logo run through.
  const bed = [0, 7], logo = [0, 7], one = [.2, 1.8], cut = (d) => razor(tripClip(), d, 3.5);
  const edits = {
    "nothing": [() => {}, [[2.2, 4.5], [5.2, 6.8], logo], [one, [2.5, 4], [5.1, 6.9]], [bed, [5.1, 5.6]]],
    "removed": [({ clips }) => { clips[1].removed = true; }, [null, [2.2, 3.8], logo], [one, null, [2.1, 3.9]], [bed, [2.1, 2.6]]],
    "head trimmed": [({ clips }) => { clips[1].in = 4; }, [[2, 3.5], [4.2, 5.8], logo], [one, [2, 3], [4.1, 5.9]], [bed, [4.1, 4.6]]],
    "tail trimmed": [({ clips }) => { clips[1].out = 5; }, [[2.2, 4], [4.2, 5.8], logo], [one, [2.5, 4], [4.1, 5.9]], [bed, [4.1, 4.6]]],
    "last tail trimmed": [({ clips }) => { clips[2].out = 8; }, [[2.2, 4.5], [5.2, 6], logo], [one, [2.5, 4], [5.1, 6]], [bed, [5.1, 5.6]]],
    "made longer": [({ clips }) => { clips[1].in = 2; }, [[3.2, 5.5], [6.2, 7.8], [0, 8]], [one, [3.5, 5], [6.1, 7.9]], [bed, [6.1, 6.6]]],
    "sped up": [({ clips }) => { clips[1].speed = 2; }, [[2.1, 3.25], [3.7, 5.3], logo], [one, [2.25, 3], [3.6, 5.4]], [bed, [3.6, 4.1]]],
    "first shot last": [({ clips }) => { clips.push(clips.shift()); },
      [[.2, 2.5], [3.2, 4.8], logo], [[5.2, 6.8], [.5, 2], [3.1, 4.9]], [bed, [3.1, 3.6]]],
    "split": [cut, [[2.2, 4.5], [5.2, 6.8], logo], [one, [2.5, 4], [5.1, 6.9]], [bed, [5.1, 5.6]]],
    "split, first part removed": [(d) => { cut(d); d.clips[1].removed = true; },
      [[2, 3], [3.7, 5.3], logo], [one, [2, 2.5], [3.6, 5.4]], [bed, [3.6, 4.1]]],
    "split, second part removed": [(d) => { cut(d); d.clips[2].removed = true; },
      [[2.2, 3.5], [3.7, 5.3], logo], [one, [2.5, 3.5], [3.6, 5.4]], [bed, [3.6, 4.1]]],
    "split, parts swapped": [(d) => { cut(d); d.clips.splice(1, 2, d.clips[2], d.clips[1]); }, // most of both is on the first part
      [[3.7, 5], [5.2, 6.8], logo], [one, [4, 5], [5.1, 6.9]], [bed, [5.1, 5.6]]],
    "split, picture between": [(d) => { cut(d); d.clips.splice(2, 0, newShot(2)); }, // the new picture has no title
      [[2.2, 3.5], [7.2, 8.8], [0, 9]], [one, [2.5, 3.5], [7.1, 8.9]], [bed, [7.1, 7.6]]],
    "card in front": [({ clips }) => { clips.unshift({ ...newShot(2), kind: "title", title: ["Trip"] }); },
      [[4.2, 6.5], [7.2, 8.8], [0, 9]], [[2.2, 3.8], [4.5, 6], [7.1, 8.9]], [bed, [7.1, 7.6]]],
  };
  const st = tripClip(), still = tripClip();
  Object.assign(still.clips[1], { kind: "image", in: undefined, out: undefined }); // a photo has no times of its own
  for (const [name, [edit, ...times]] of Object.entries(edits)) for (const movie of name.includes("split") ? [st, still] : [st]) {
    const d = createDraft(movie);
    assert.deepEqual(step(movie, d, edit), times, name);
    assert.deepEqual(step(movie, d), times, `${name}, then another edit`);
    const { overlays, subtitles = movie.subtitles } = buildSaveBody(movie, d);
    assert.deepEqual([overlays, subtitles].map(played), times.slice(0, 2).map((rows) => rows.filter(Boolean)), `${name}, saved`);
    step(movie, d, () => { d.clips = createDraft(movie).clips; });
    assert.equal(isDirty(movie, d), false, `${name}, and back`); // what left with a shot returns with it
  }
});

test("What was placed by hand stays there, and so do music and narration", () => {
  const st = tripClip(), d = createDraft(st);
  st.audio.push({ i: 2, name: "voice.wav", role: "voice", start: 5.1, end: 6, in: 0, gain: 0 });
  d.audio.push({ ...st.audio[2], removed: false });
  const drop = ({ clips }) => { clips[1].removed = true; }, restore = ({ clips }) => { clips[1].removed = false; };
  const place = (track, i, start, end) => step(st, d, () => { Object.assign(d[track][i], { start, end }); });
  place("overlays", 1, 1, 2);
  assert.deepEqual(step(st, d, drop), [[null, [1, 2], [0, 7]], [[.2, 1.8], null, [2.1, 3.9]], [[0, 7], [2.1, 2.6], [5.1, 6]]]);
  place("subtitles", 2, 3, 4.5); // this one had moved along before
  step(st, d, () => { d.overlays[0].removed = false; d.audio[1].removed = true; }); // back without its shot, and a sound taken out
  assert.deepEqual(step(st, d, ({ clips }) => { clips[0].in = .5; }), [[[2.2, 4.5], [1, 2], [0, 7]], [[0, 1.3], null, [3, 4.5]], [[0, 7], null, [5.1, 6]]]);
  assert.deepEqual(step(st, d, restore), [[[2.2, 4.5], [1, 2], [0, 7]], [[0, 1.3], [2, 3.5], [3, 4.5]], [[0, 7], null, [5.1, 6]]]);

  // Narration that starts after the video ends can still be dragged back into it.
  step(st, d, ({ clips }) => { clips[2].removed = true; });
  const late = editTarget(st, d, deriveTimeline(st, d), "audio", 2, "move", 0);
  assert.deepEqual([late.start, late.end, late.total], [5.1, 6, 4.5]);
  assert.deepEqual(dragResult(late, -1 / 24, null, true).patch, { start: 3.6, end: 4.5 });
  step(st, d, ({ clips }) => { clips[2].removed = false; });

  // A hand placement stays even if its shot happens to arrive back at the same time.
  place("overlays", 1, 4.7, 6.3);
  assert.deepEqual(step(st, d, ({ clips }) => { clips[0].in = 0; })[0], [[2.2, 4.5], [4.7, 6.3], [0, 7]]);
  assert.deepEqual(step(st, d, drop)[0], [[2.2, 4.5], [4.7, 6.3], [0, 7]]);
});

test("An item added to the draft follows the shot it was added on", () => {
  const st = tripClip(), d = createDraft(st), added = () => played(d.overlays.slice(3));
  step(st, d, ({ clips }) => { clips[1].in = 4; clips.splice(1, 0, newShot(2)); d.card = ["Thanks"]; }); // 0-2, 2-4 new, 4-6, 6-8, card 8-10
  step(st, d, ({ overlays }) => { overlays.push(newText(2.5, 3.5), newText(4.5, 5.5), newText(8.5, 9.5)); });
  step(st, d, ({ subtitles }) => { subtitles.push({ i: null, text: "New", start: 6.5, end: 7.5 }); });
  assert.deepEqual(added(), [[2.5, 3.5], [4.5, 5.5], [8.5, 9.5]]);
  step(st, d, ({ clips }) => { clips[0].out = 1; });
  assert.deepEqual([added(), played(d.subtitles).at(-1)], [[[1.5, 2.5], [3.5, 4.5], [7.5, 8.5]], [5.5, 6.5]]);
  step(st, d, ({ clips }) => { clips.push(clips.splice(1, 1)[0]); }); // the new shot goes behind the others: 0-1, 1-3, 3-5, 5-7 new, card 7-9
  assert.deepEqual([added(), played(d.subtitles).at(-1)], [[[5.5, 6.5], [1.5, 2.5], [7.5, 8.5]], [3.5, 4.5]]);
  step(st, d, ({ clips }) => { clips[1].in = 3; }); // more of its shot than there was when it was added
  assert.deepEqual(added(), [[6.5, 7.5], [2.5, 3.5], [8.5, 9.5]]);
  step(st, d, ({ clips }) => { clips[1].removed = true; d.card = []; });
  assert.deepEqual(added(), [[3.5, 4.5], null, null]);
  assert.deepEqual(buildSaveBody(st, d).overlays.map((o) => [o.text, o.start, o.end]), [["The end", 1.2, 2.8], [undefined, 0, 7], ["New", 3.5, 4.5]]);
  step(st, d, ({ clips, overlays }) => { clips[1].removed = false; Object.assign(overlays[3], { start: 1, end: 2 }); }); // by hand
  step(st, d, ({ clips }) => { clips[0].out = 2; });
  assert.deepEqual(added(), [[1, 2], [3.5, 4.5], null]);
});

test("Items spanning several shots stay on the output clock, and a one-frame remainder survives", () => {
  const over = (start, end, edit, clip = {}) => {
    const st = tripClip();
    Object.assign(st.clips[2], clip);
    st.overlays = [{ ...st.overlays[0], start, end }];
    return step(st, createDraft(st), edit)[0][0];
  };
  const drop = (i) => ({ clips }) => { clips[i].removed = true; }, last = ({ clips }) => { clips.unshift(clips.pop()); };
  assert.deepEqual(over(3, 6, drop(1)), [3, 6]);
  assert.deepEqual(over(3, 6, drop(2)), [3, 6]); // the video ends at 5, and the title with it
  assert.deepEqual(over(3, 6, last), [3, 6]);
  assert.deepEqual(over(4.8, 6.8, drop(1)), [4.8, 6.8]); // now past the end, still editable
  assert.deepEqual(over(2.25, 4.5, ({ clips }) => { clips[1].in = 5.458; }), [2, 2.042]);
  // A title that starts while the last shot fades in belongs to it.
  const fade = { t: 4, end: 7, d: 3, in: 6, transition: { type: "dissolve", d: 1 } };
  assert.deepEqual(over(4.2, 6.5, drop(1), fade), [1.2, 3.5]);
  assert.equal(over(4.2, 6.5, drop(2), fade), null);
  assert.deepEqual(over(4.2, 4.8, drop(2), fade), [4.2, 4.8]); // wholly in the dissolve
  // A logo runs to the end of the video, wherever that is.
  const st = tripClip(), d = createDraft(st);
  step(st, d, drop(2));
  assert.deepEqual(deriveTimeline(st, d).overlays.map((o) => [o.start, o.end]), [[2.2, 4.5], [0, 5]]);
});

test("A picture or effect plays on at its own speed, and cut at its head it starts later in its file", () => {
  const st = tripClip();
  st.overlays = [{ i: 0, kind: "media", name: "door.mp4", path: "/tmp/door.mp4", box: [0, 0, 1, 1], still: false, in: 2, speed: 2, start: 3, end: 5 }];
  st.audio[1] = { ...st.audio[1], start: 3.5, end: 4.5 };
  const d = createDraft(st), places = () => [d.overlays[0], d.audio[1]].map((x) => [x.start, x.end, x.in]);
  step(st, d, ({ clips }) => { clips[1].in = 5; });
  assert.deepEqual(places(), [[2, 3, 4], [2, 2.5, 1.5]]);
  step(st, d, ({ clips }) => { clips[1].in = 3; clips[1].speed = .5; }); // the shot lasts 6 s now, until 8
  assert.deepEqual(places(), [[4, 6, 2], [5, 6, 1]]);
  step(st, d, ({ clips }) => { delete clips[1].speed; });
  assert.deepEqual(places(), [[3, 5, 2], [3.5, 4.5, 1]]);
});

test("Only effects follow a shot, even when the same file supplies narration or music", () => {
  const st = tripClip(), play = { start: 2.5, end: 4, in: 1 };
  st.overlays = [{ i: 0, kind: "media", name: "talk.mp4", path: "/tmp/talk.mp4", box: [0, 0, 1, 1], still: false, ...play }];
  st.audio = [["talk.mp4", "effect"], ["talk.mp4", "voice"], ["door.wav", "effect"], ["talk.mp4", "music"]]
    .map(([name, role], i) => ({ i, name, source: `/tmp/${name}`, role, gain: 0, ...play }));
  const d = createDraft(st), places = () => [...d.overlays, ...d.audio].map((x) => (x.removed ? null : [x.start, x.end, x.in]));
  const saved = [2.5, 4, 1], picture = [.5, 2, 1], first = ({ clips }) => { clips.push(clips.shift()); };
  step(st, d, first);
  assert.deepEqual(places(), [picture, picture, saved, picture, saved]);
  step(st, d, ({ clips }) => { clips.unshift(clips.pop()); });
  assert.deepEqual(places(), [saved, saved, saved, saved, saved]);
  step(st, d, ({ clips }) => { clips[1].removed = true; });
  assert.deepEqual(places(), [null, null, saved, null, saved]);
});

test("A reversed shot carries a still picture and a line, while a relative end and cross-shot media keep their clocks", () => {
  const st = tripClip();
  st.clips[1].reverse = true;
  st.overlays = [
    { ...st.overlays[2], i: 0, start: 2.2, end: 4.5 },
    { ...st.overlays[1], i: 1, start: 5.5, end: 7, end_offset: 1.5 },
    { ...st.overlays[2], i: 2, still: false, in: 2, start: 4, end: 6 },
  ];
  Object.assign(st.audio[1], { start: 4.5, end: 5.5 });
  const d = createDraft(st);
  step(st, d, ({ clips }) => { clips[1].out = 5; }); // removes the first second of the reversed shot
  assert.deepEqual(played(d.overlays), [[2, 3.5], [5.5, 7], [4, 6]]);
  assert.deepEqual(played(d.subtitles)[1], [2, 3]);
  assert.deepEqual(played(deriveTimeline(st, d).overlays), [[2, 3.5], [4.5, 6], [4, 6]]);
  step(st, d, ({ clips }) => { clips[1].removed = true; });
  assert.deepEqual(played(d.overlays), [null, [5.5, 7], [4, 6]]);
  assert.deepEqual([d.overlays[2].in, played(d.audio)[1], d.audio[1].in], [2, [4.5, 5.5], 1]);
});

test("Every track edits on the output clock, snaps on demand and undoes once", () => {
  const st = sampleClip();
  st.fps = 30;
  st.subtitles = [{ start:1.1, end:2.1, text:"Blue" }];
  st.audio[0].beats = [.2, .8, 1.7, 2.5, 3.5, 4.5];
  st.audio[0].in = .5;
  st.audio[0].speed = 2;
  st.audio[0].source_duration = 12;
  const d = createDraft(st);
  const target = (kind, edge) => editTarget(st, d, deriveTimeline(st,d), kind, 0, edge, 3.1);
  const t = target("subtitles","move");
  assert.deepEqual(dragResult(t,.58,.05).patch, { start:1.7, end:2.7 });
  assert.deepEqual(dragResult(t,.58,null).patch, { start:1.68, end:2.68 });
  assert.deepEqual(dragResult(t,-2,null).patch, { start:0, end:1 });
  assert.deepEqual(dragResult(target("overlays","end"),1.62,.03).patch, { start:.2, end:3.1 });
  const music = target("audio","start");
  const after = structuredClone(d);
  applyDrag(after,music,dragResult(music,.6,.01));
  const hist = pushHistory(createHistory(d),after);
  assert.equal(buildSaveBody(st,hist.present).audio[0].in,1.7);
  assert.equal(buildSaveBody(st,hist.present).audio[0].start,.6);
  assert.equal(deriveTimeline(st,after).audio[0].rough,true);
  assert.equal(isDirty(st,undoHistory(hist).present),false);
  const m = target("clips","move");
  applyDrag(after,m,dragResult(m,2));
  assert.deepEqual(buildSaveBody(st,after).clips.map(c=>c.i),[1,0]);
  assert.equal(dragResult(target("clips","end"),-.3,null,true).patch.last,0);
  assert.equal(dragResult(target("clips","start"),-.3,null,true),null);
  d.audio[0].pin = {source:d.clips[0].source, at:1};
  assert.equal(target("audio","start"),null);
});

test("Split preserves source coverage and only keeps transitions and split sound on the applicable edge", () => {
  const st = sampleClip();
  st.fps = "30000/1001";
  const d = createDraft(st);
  const cut = (s) => splitAt(st,d,deriveTimeline(st,d),s);
  assert.equal(cut(0),null);
  const spoken = cut(.58);
  assert.equal(spoken.parts[0].last,0);
  assert.equal(spoken.parts[1].first,1);
  const c = d.clips[0];
  Object.assign(c, {first:null,last:null,words:[],in:1,out:5,speed:2,reverse:true,source_duration:8,
    j_cut:.3,l_cut:.4});
  const piece = cut(1);
  assert.equal(piece.parts[0].in,2.998);
  assert.equal(piece.parts[1].out,2.998);
  assert.equal(piece.parts[0].l_cut,undefined);
  assert.equal(piece.parts[1].j_cut,undefined);
  assert.equal(piece.parts[0].j_cut,.3);
  assert.equal(piece.parts[1].l_cut,.4);
  assert.deepEqual(piece.parts.map(p=>p.since),[0,1.001]);
  const trim = editTarget(st,d,deriveTimeline(st,d),"clips",0,"start",0);
  assert.equal(dragResult(trim,.4).patch.out,4.2);
  assert.equal(dragResult(trim,-15).patch.out,8);
  assert.ok(dragResult(trim,40).end - dragResult(trim,40).start > .033);
  const head = editTarget(st,d,deriveTimeline(st,d),"clips",0,"end",0);
  assert.equal(dragResult(head,.8).patch.in,0);
  // framx takes no still under .04 seconds, which is two frames here, and no title under half a second.
  Object.assign(c, {kind:"image",title:["Later"],speed:1,reverse:false,d:2,newD:2,j_cut:null,l_cut:null});
  const least = (kind) => {
    c.kind = kind;
    return Math.round(30000/1001*dragResult(editTarget(st,d,deriveTimeline(st,d),"clips",0,"end",0),-9).patch.newD);
  };
  assert.deepEqual([least("image"),least("title")],[2,15]);
  assert.deepEqual([cut(.03),cut(.3)],[null,null]);
  c.kind = "image";
  assert.deepEqual([cut(.03),cut(.07)?.parts.map((p) => p.newD)],[null,[.066733,1.935267]]);
  assert.deepEqual([120,65,42,13,6,1,.02,.005].map(tickSpacing),[.5,1,2,5,10,60,3600,10800]);
});

import {
  activeWord, byWord, cameraBox, captionStyle, clearPlace, clearPlaces, focusPosition, followBox, frameIn, lineCue, partInFrame, partInLayer,
  shapeOf, speechCues, titlePoint, transformLayer, viewPart, viewPoint, wholePicture, zoomedIn,
} from "../src/framx/ui/stage-geometry.js";

test("stage uses visible pixels, saved camera tracks and the same editable coordinates", () => {
  const st = sampleClip(), draft=createDraft(st);
  assert.deepEqual(shapeOf(st,draft),[1080,1920]);
  assert.deepEqual(frameIn(800,320,[1080,1920]),[180,320]);
  assert.deepEqual(titlePoint({position:"bottom-right"},{position:"bottom-right",anchor:[.94,.67]}),
    {xy:[.94,.67],align:1});
  const track = {keys:[[0,.25],[1,.75],[2,.9]],native:.25,window:.5};
  assert.deepEqual(followBox(track,-1),[0,-.5,.5,2]);
  assert.deepEqual(followBox(track,.5),[.25,-.5,.5,2]);
  assert.deepEqual(followBox(track,4),[.5,-.5,.5,2]);
  const row = {picture:[960,540],camera:{from:[.25,.5,1],to:[.75,.5,2],ease:"linear"}};
  const [x,y,w,h] = cameraBox(row,[540,960],1,2);
  assert.ok(Math.abs(x+w/2-.5)<.0001 && Math.abs(y+h/2-.5)<.0001);
  assert.ok(Math.abs(h-.75)<.0001); // each edge moves as in the movie
  assert.deepEqual(cameraBox(row,[540,960],1.9,2,{fps:10}),cameraBox(row,[540,960],0,2,{key:"to"})); // the last frame has landed
  Object.assign(row.camera,{start:1.9,land:3}); // of a shot that is now shorter: framx saves both inside its length
  assert.deepEqual([1.8,1.9].map(t=>cameraBox(row,[540,960],t,2,{fps:10})),["from","to"].map(key=>cameraBox(row,[540,960],0,2,{key})));
  const layer = focus => focusPosition({picture:[1600,900],focus,box:[0,0,1,1]},[900,1600]);
  assert.equal(layer(undefined),"");
  assert.deepEqual([layer([.5,.5]),layer([0,.5]),layer([1,.5])],["50% 50%","0% 50%","100% 50%"]);
  const share = 81/256; // of its width shows, so a point a quarter across is this far along what can move
  assert.ok(Math.abs(parseFloat(layer([.25,.5]))-100*(.25-share/2)/(1-share))<.001);
});

test("a blurred area lies on the same part of the picture in every crop and between bars", () => {
  const near = ({box}, want) => assert.ok(box.every((v,i)=>Math.abs(v-want[i])<.0005), String(box));
  const picture = [1600,900], frame = [900,1600], area = [.4,.5,.1,.2], share = 81/256;
  near(partInFrame(area,[.25,0,share,1],picture,frame,true), [.15/share,.5,.1/share,.2]);
  near(partInFrame(area,[0,0,1,1],picture,frame,false), [.4,.5,.1,.2*81/256]);
  near(partInFrame(area,[0,-.5,.5,2],[800,900],[200,900],true), [.8,.5,.2,.1]); // more than the height of the picture shows
  near(partInFrame(area,[0,0,1,1],picture,frame,true,[0,.1,1,share]), [.4,.1+.5*share,.1,.2*share]); // higher in the frame
  assert.equal(partInFrame([0,0,.01,.01],[0,0,1,1],[960,480],[960,480],true).reach, 10); // never too fine to hide what is there
});

test("layers snap only within tolerance, resize around the opposite corner and clamp at the edges", () => {
  const p = {kind:"picture",box:[.1,.1,.2,.2],margins:[.1,.1,.9,.9]};
  assert.deepEqual(transformLayer(p,.29,.59,[.02,.02]),{box:[.4,.7,.2,.2],mark:[.5,.9]});
  assert.deepEqual(transformLayer(p,.29,.59).box,[.39,.69,.2,.2]);
  assert.deepEqual(transformLayer({...p,corner:"nw"},-.2,-.2).box,[0,0,.3,.3]);
  assert.deepEqual(transformLayer({...p,kind:"title"},2,2).position,[.9,.9]);
  assert.equal(transformLayer({...p,kind:"subtitle"},.4,2).position,.98);
  const crop={...p,box:[.25,0,.5,1],kind:"crop",corner:"se",limit:[.125,.25]};
  assert.deepEqual(transformLayer(crop,-1,-1).point,[.313,.125,4]);
  const disabled = transformLayer({...p,kind:"title",size:.2,corner:"se"},2,2);
  assert.equal(disabled.size,.4);
});

test("a caption line in the draft holds up to five words, also late in a recording", () => {
  const words = "so my main job is to be a crewman".split(" ").map((w, k) => ({ k, w, s: 10 + k * .3, e: 10.28 + k * .3 }));
  const clip = { i: 0, kind: "clip", source: "/tmp/talk.mp4", in: 10, out: 13, words, first: 0, last: 8 };
  const lines = speechCues({ clips: [clip] }, { set: { captions: true }, fixes: {}, clips: [clip] }, { segs: [{ t: 0, d: 3, draftIndex: 0 }] });
  assert.deepEqual(lines.map(([s, , text]) => [s, text]), [[0, "so my main job is"], [1.5, "to be a crewman"]]);
});

test("captions in the draft follow narration that moves, starts later or goes", () => {
  const voice = { i: 0, source: "/tmp/voice.wav", role: "voice", start: 1, end: 4, in: 0, speed: 1 };
  const st = { ...sampleClip(), audio: [voice], cues: [[1.1, 1.9, "One day."], [2.5, 3.4, "It rained."]],
    track_speech: [{ kind: "audio", i: 0, words: [["One", 1.1, 1.4], ["day.", 1.5, 1.9], ["It", 2.5, 2.7], ["rained.", 2.8, 3.4]]
      .map(([w, s, e]) => ({ w, s, e })) }] };
  st.clips.forEach((c) => Object.assign(c, { mute: true, words: [] }));
  const lines = (change) => {
    const d = createDraft(st);
    Object.assign(d.audio[0], change);
    return speechCues(st, d, deriveTimeline(st, d)).map(([s, e, text]) => [+s.toFixed(3), +e.toFixed(3), text]);
  };
  assert.deepEqual(lines({ gain: -3 }), st.cues);
  assert.deepEqual(lines({ start: 1.5, end: 4.5 }), [[1.6, 2.4, "One day."], [3, 3.9, "It rained."]]);
  assert.deepEqual(lines({ start: 2.2, in: 1.2 }), [[2.5, 3.4, "It rained."]]);
  assert.deepEqual(lines({ removed: true }), []);
});

test("Once framx has written the captions of a changed cut, the draft shows its lines until the speech changes again", () => {
  const st = sampleClip(), lines = [[.1, 2.6, "Build\nfast.", [{ w: "Build", s: .15, e: .75 }, { w: "fast.", s: .95, e: 2.6 }]]];
  const cut = (d) => { d.clips[0].removed = true; }, fix = (d) => { d.fixes["/tmp/talk.mp4|1"] = { text: "there." }; };
  const now = (asked, change = asked) => {
    const [was, d] = [asked, change].map((edit) => { const next = createDraft(st); edit(next); return next; });
    return speechCues(st, d, laidOut(st, d, deriveTimeline(st, d), { draft: was, clips: new Map(), overlays: new Map(), cues: lines }));
  };
  assert.deepEqual([now(cut), now(fix)], [lines, lines]);
  assert.equal(now(cut, (d) => { cut(d); d.overlays[0].text = "Hello"; }), lines); // a title is not speech
  assert.deepEqual(now(cut, (d) => { cut(d); d.clips[1].last = 2; }).map(([, , text]) => text), ["Build"]);
  assert.equal(now(cut, () => {}), st.cues); // the saved lines hold again after Undo
});

test("a rough speech group moves with its passage and reads the latest word fixes", () => {
  const st = sampleClip(), d = createDraft(st);
  d.fixes["/tmp/talk.mp4|1"] = {text:"there."};
  const cues = speechCues(st,d,{segs:[{t:7,d:2,draftIndex:0}],cues:[[1,2,"old words"]]});
  assert.equal(cues[0][2],"Hello there.");
  assert.equal(cues[0][0],7.1);
  assert.equal(cues[0][1],8.7);
});

test("a word effect on a written line follows the saved words, then the length of what the user types", () => {
  const st = { subtitles: [{ start: 1, end: 3, text: "Hello there", words: [{ w: "Hello", s: 1, e: 2.5 }, { w: "there", s: 2.5, e: 3 }] }] };
  const line = { i: 0, start: 5, end: 7, text: "Hello there" }; // moved with its shot
  assert.deepEqual(lineCue(st, line), [5, 7, "Hello there", [{ w: "Hello", s: 5, e: 6.5 }, { w: "there", s: 6.5, e: 7 }]]);
  assert.equal(activeWord(lineCue(st, line), 6.6, "word-pop").text, "there");
  const [, , , words] = lineCue(st, { i: 0, start: 0, end: 1.6, text: "他说：“你好” OK" });
  assert.deepEqual(words.map((w) => w.w), ["他", "说：", "“你", "好”", "OK"]);
  assert.deepEqual([words[1].s, words.at(-1).e], [0.253, 1.6]); // 3 of 19 parts, a quote mark counts as one
  const quick = [0, 1, "going to be there", [["going", 0], ["to", .06], ["be", .12], ["there", .4]].map(([w, s]) => ({ w, s, e: s + .06 }))];
  assert.deepEqual([.01, .07, .13, .5].map((t) => activeWord(quick, t, "word-pop").text), ["going to", "going to", "be", "there"]);
  assert.equal(activeWord([0, .45, ...quick.slice(2)], .42, "word-pop").text, "be there"); // the caption ends too soon for “there”
  assert.equal(activeWord(quick, .07, "karaoke-highlight").text, "to");
  const type = [.8, undefined, 1.25].map((size) => captionStyle({ size: "1080x1920", settings: {} },
    { set: { caption_style: { preset: "word-pop", size } } }, [1080, 1920]).size.toFixed(4));
  assert.deepEqual(type, ["0.0704", "0.0880", "0.1100"]); // Small, Medium and Large grow in that order
  const on = (captions, preset) => byWord({ captions, caption_style: { preset } });
  assert.deepEqual([on(false, "word-pop"), on(true, "word-pop"), on(false, "clean"), byWord({ captions: false })], [true, false, false, false]);
});

test("Live captions keep clear of text in the picture only while the movie's own places hold", () => {
  const places = [[2.2, 4.6, .75]], st = { size: "1920x1080", settings: {}, caption_look: { places } };
  const found = (style, frame = [1920, 1080], from = st) => clearPlaces(from, { set: { caption_style: style } }, frame);
  assert.deepEqual([found(null), found({ size: 1.2 }), found({ position: null })], [places, places, places]);
  assert.deepEqual([found({ position: .7 }), found(null, [1080, 1920]), found(null, [1920, 1080], { ...st, caption_look: {} })], [[], [], []]);
  assert.deepEqual([clearPlace(places, 2.2, 3.3), clearPlace(places, 4.2, 6), clearPlace([], 2.2, 3.3)], [.75, undefined, undefined]);
});

test("A waveform moves along with its shot, and sound that the movie does not have yet stays blank", () => {
  const spans = (change, st = sampleClip(), track = "audioSpans") => {
    const d = createDraft(st);
    change(d.clips, d.audio);
    return deriveTimeline(st, d)[track].map(({ saved: x }) => x && [x.from, x.to, x.start, x.end].map((t) => +t.toFixed(2)));
  };
  // from and to in the saved movie, then start and end in the draft
  assert.deepEqual(spans(() => {}), [[0, 2, 0, 2], [2, 5, 2, 5]]);
  assert.deepEqual(spans((clips) => { clips[0].last = 0; }), [[0, .53, 0, .53], [2, 5, .53, 3.53]]); // 16.5 frames, for which framx takes 16
  assert.deepEqual(spans((clips) => { clips[1].first = 3; }), [[0, 2, 0, 2], [2.9, 5, 2, 4.1]]);
  assert.deepEqual(spans((clips) => clips.reverse()), [[2, 5, 0, 3], [0, 2, 3, 5]]);
  assert.deepEqual(spans((clips) => { clips[1].speed = 2; }), [[0, 2, 0, 2], [2, 5, 2, 3.5]]);
  const silent = sampleClip();
  for (const c of silent.clips) Object.assign(c, { words: [], first: null, last: null });
  assert.deepEqual(spans((clips) => { clips[1].in = 4; clips[1].out = 9; }, silent), [[0, 2, 0, 2], [2, 5, 3, 6]]);
  silent.clips[0].l_cut = .5; // this stretch of the movie sounds of the first shot
  assert.deepEqual(spans((clips) => clips.shift(), silent), [[2.5, 5, .5, 3]]);
  silent.clips[1].mute = true;
  assert.deepEqual(spans((clips) => { clips[1].mute = false; }, silent)[1], null);

  const music = (change) => spans((_, audio) => change(audio[0]), sampleClip(), "audio");
  assert.deepEqual(music((a) => Object.assign(a, { start: 1, in: 1 })), [[1, 5, 1, 5]]);
  assert.deepEqual(music((a) => { a.start = 1; }), [[0, 4, 1, 5]]);
});

test("A muted word takes the pause beside it, joins its neighbour and comes back on its own", () => {
  const st = sampleClip(), d = createDraft(st), [c] = d.clips, [hello, world] = c.words.map((w) => wordSpan(c.words, w));
  assert.deepEqual([hello, world], [[1.05, 1.55], [1.55, 2.75]]); // .05 s around a word, half of a shorter pause
  setSilent(c, hello, true);
  assert.deepEqual([1.1, 1.5, 1.7].map((t) => isSilent(c, t)), [true, true, false]);
  assert.deepEqual(buildSaveBody(st, d).clips[0].mute_at, [[1.05, 1.55]]);
  assert.deepEqual(deriveTimeline(st, d).audioSpans.map((x) => x.rough), [true, false]); // its drawn sound is the old one
  setSilent(c, world, true);
  assert.deepEqual(c.mute_at, [[1.05, 2.75]]);

  // Saved like this, one word gets its sound back, then the other.
  const saved = structuredClone(st), after = createDraft((saved.clips[0].mute_at = c.mute_at, saved));
  assert.ok(!("mute_at" in buildSaveBody(saved, after).clips[0]));
  setSilent(after.clips[0], hello, false);
  assert.deepEqual(buildSaveBody(saved, after).clips[0].mute_at, [[1.55, 2.75]]);
  setSilent(after.clips[0], world, false);
  assert.equal(buildSaveBody(saved, after).clips[0].mute_at, null);
  setSilent(c, [1.05, 2.75], false);
  assert.ok(!isDirty(st, d));

  // A part this cut no longer plays stays with the file and is not listed.
  setSilent(d.clips[1], [6, 7.7], true);
  assert.equal(mutedParts(st, d.clips[1]).length, 1);
  d.clips[1].last = 2;
  assert.deepEqual([mutedParts(st, d.clips[1]), d.clips[1].mute_at], [[], [[6, 7.7]]]);
});

test("What a shot hides is hidden wherever the same seconds show, unless something else was chosen there", () => {
  const st = { ...sampleClip(), overlays: [] }, here = [.1, .2, .3, .1, 1.5, 2], whole = [.5, .5, .2, .2, null, null], file = "/tmp/talk.mp4";
  const other = (row) => ({ i: null, source: file, words: [], first: null, last: null, transition: null, removed: false, ...row });
  const teaser = other({ kind: "clip", in: 1.6, out: 2.4 }), later = other({ kind: "clip", in: 3.2, out: 4 }), away = other({ kind: "clip", in: 1.6, out: 2.4, source: "/tmp/b.mp4" });
  const held = other({ kind: "freeze", at: 2.9, d: 1 }), far = other({ kind: "freeze", at: 6, d: 1 }), inset = { i: null, kind: "media", path: file, in: 0, start: 0, end: 2 };
  const d = createDraft(st), areas = (row) => hides(st, d, row).areas;
  d.clips.push(teaser, later, away, held, far);
  d.overlays.push(inset, { i: null, kind: "text", text: "One", start: 0, end: 1 });
  d.clips[0].hide = { faces: false, areas: [here, whole] }; // it plays seconds 1 to 3
  assert.deepEqual([areas(teaser), areas(later), areas(away), areas(held), areas(far), areas(inset), areas(d.overlays[1])],
    [[here, whole], [], [], [whole], [], [here, whole], []]);
  inset.speed = .5; // to second 1
  assert.deepEqual(areas(inset), []);
  assert.ok(buildSaveBody(st, d).clips.slice(1).every((row) => row.hide === undefined)); // framx finds them again
  teaser.hide = { faces: false, areas: [] };
  assert.deepEqual(areas(teaser), []);
  d.clips[0].removed = true;
  assert.deepEqual(areas(held), []);

  // On a picture over the shots an area lies in its box, which may show only a part of the file's picture.
  const near = (found, expected) => found.forEach((v, i) => assert.ok(Math.abs(v - expected[i]) < 1e-9, found + " is not " + expected));
  const box = [.5, .5, .25, .25], frame = [1600, 900], picture = [1920, 1080], area = [.25, .5, .5, .25];
  near(partInLayer(area, { box, fit: "contain" }, picture, frame).box, area);
  near(partInLayer(area, { box, fit: "contain", region: [.5, .5, .5, .5] }, picture, frame).box, [0, 0, .5, .5]);
  assert.equal(partInLayer([0, 0, .2, .2], { box, fit: "contain", region: [.5, .5, .5, .5] }, picture, frame), null);
  near(partInLayer([.25, 0, .5, 1], { box: [0, 0, .28125, 1], fit: "cover" }, picture, frame).box, [0, 0, 1, 1]);
});

test("Only what hides something else is saved, and a new part of a file hides what the others do", () => {
  const st = sampleClip(), area = [.1, .2, .3, .1, 1.5, null];
  st.clips[0].hide = { faces: false, areas: [area] };
  st.overlays.push({ i: 1, kind: "media", path: "/tmp/face.mp4", start: 0, end: 1, box: [0, 0, 1, 1] });
  const d = createDraft(st), sent = () => { const { clips, overlays } = buildSaveBody(st, d); return [...clips, ...overlays].map((x) => x.hide); };
  assert.ok(!isDirty(st, d));
  d.clips[0].hide.areas[0][0] = .2;
  assert.equal(st.clips[0].hide.areas[0][0], .1);
  assert.ok(clipChanged(st, d.clips[0]) && !clipChanged(st, d.clips[1]));
  d.overlays[1].hide = { faces: true, areas: [] };
  assert.deepEqual(sent(), [{ faces: false, areas: [[.2, .2, .3, .1, 1.5, null]] }, undefined, undefined, { faces: true, areas: [] }]);
  assert.ok(deriveTimeline(st, d).segs[0].rough);
  assert.deepEqual(hiddenIn(d, "/tmp/talk.mp4"), { hide: d.clips[0].hide });
  assert.deepEqual(hiddenIn(d, "/tmp/other.mp4"), {});
  // When the whole edit hides faces so does what the user adds, until its own box is unchecked.
  st.hide_faces = true;
  const added = { i: null, kind: "clip", source: "/tmp/new.mp4", in: 0, out: 1 };
  assert.deepEqual([hides(st, d, added).faces, hides(st, d, d.clips[1]).faces], [true, false]);
  d.clips = [d.clips[0], added];
  assert.equal(sent()[1], undefined);
  added.hide = { faces: false, areas: [] };
  assert.deepEqual(sent()[1], { faces: false, areas: [] });
});

test("An area stays inside the picture, and each corner moves on its own", () => {
  assert.deepEqual(pulledArea([.35, .4, .3, .2], .5, -.6), [.7, 0, .3, .2]);
  assert.deepEqual(pulledArea([.35, .4, .3, .2], .1, .1, "nw"), [.45, .5, .2, .1]);
  assert.deepEqual(pulledArea([.35, .4, .3, .2], -.9, .9, "se"), [.35, .4, .02, .6]);
  let box = [.35, .4, .3, .2];
  for (let i = 0; i < 2000; i++) {
    box = pulledArea(box, Math.sin(i * 7.3) / 3, Math.cos(i * 3.1) / 3, ["", "nw", "ne", "sw", "se"][i % 5]);
    assert.ok(box[0] >= 0 && box[1] >= 0 && box[2] >= .0199 && box[3] >= .0199 && box[0] + box[2] < 1.000001 && box[1] + box[3] < 1.000001, String(box));
  }
});

test("Music without an end of its own plays on in a draft that got longer", () => {
  const st = threeShots(undefined, { card: null });
  Object.assign(st.audio[0], { plays_on: true, source_duration: 15 });
  const d = createDraft(st), end = () => deriveTimeline(st, d).audio[0].end;
  assert.equal(end(), 12);
  d.clips[2].out = 25.5;
  assert.equal(end(), 13.5);
  d.clips[2].out = 29;
  assert.equal(end(), 15); // as long as its file
  Object.assign(d.audio[0], { start: 1, in: 1 });
  assert.deepEqual([end(), buildSaveBody(st, d).audio[0].end], [15, undefined]);
  d.audio[0].end = 11; // the user ended it
  assert.deepEqual([end(), buildSaveBody(st, d).audio[0].end], [11, 11]);
});

test("Unsaved changes are stored as differences and come back whole, one Undo from the saved cut", () => {
  const st = { ...sampleClip(), timeline_id: "a1", history: [] };
  const d = createDraft(st);
  const [first] = d.clips;
  d.clips.splice(1, 0, { ...first, first: 1, words: first.words.slice(1) }); // the second half of a split clip
  d.clips[0] = { ...first, last: 0, l_cut: 0.2 };
  delete d.clips[2].transition;
  d.clips.push({ i: null, kind: "image", source: "/tmp/map.png", media_id: "m", d: 2, words: [], removed: false });
  d.audio[0].gain = -6;
  d.overlays[0].removed = true;
  d.set.captions = false;
  followShots(st, d);
  const stored = JSON.parse(JSON.stringify(packDraft(st, d)));
  assert.deepEqual(stored.clips[0], { i: 0, set: { last: 0, l_cut: 0.2 }, was: { last: 1 }, on: [1.1, 1.1] });
  assert.deepEqual(stored.clips[2], { i: 1, set: {}, gone: ["transition"] });
  assert.deepEqual(stored.set, { set: { captions: false }, was: { captions: true } });
  assert.deepEqual(unpackDraft(st, stored), JSON.parse(JSON.stringify(d)));

  // A framx that learned about a new field since then fills it in from the saved cut.
  const newer = structuredClone(st);
  newer.clips[0].grade = "warm";
  assert.equal(unpackDraft(newer, stored).clips[1].grade, "warm");

  const open = openHistory({ ...st, draft: { time: 1, changes: stored } });
  assert.deepEqual(open.present, JSON.parse(JSON.stringify(d)));
  assert.deepEqual(undoHistory(open).present, createDraft(st));
  for (const [changes, lost] of [[packDraft(st, createDraft(st)), []], [{ clips: "damaged" }, [1]]]) {
    const told = [];
    assert.deepEqual(openHistory({ ...st, draft: { time: 1, changes } }, (time) => told.push(time)).past, []);
    assert.deepEqual(told, lost); // the user hears of changes that cannot be opened
  }
});

test("Unsaved cuts and corrections stay on their words when the recording is transcribed again", () => {
  const st = { ...sampleClip(), subtitles: [] }, d = createDraft(st);
  Object.assign(d.clips[0], { last: 0 });
  d.fixes["/tmp/talk.mp4|1"] = { source: "/tmp/talk.mp4", k: 1, on: 1.6, text: "word." };
  const changes = JSON.parse(JSON.stringify(packDraft(st, d)));
  const heard = structuredClone(st); // one more word at the start, and other times
  for (const c of heard.clips) {
    for (const w of c.words) Object.assign(w, { k: w.k + 1, s: w.s + .02 });
    Object.assign(c, { first: c.first + 1, last: c.last + 1 });
  }
  heard.clips[0].words.unshift({ k: 0, w: "So", s: .8, e: 1, cut: [.7, 1] });
  const again = unpackDraft(heard, changes);
  assert.deepEqual([again.clips[0].first, again.clips[0].last, Object.keys(again.fixes)], [1, 1, ["/tmp/talk.mp4|2"]]);
  assert.deepEqual(buildSaveBody(heard, again).fixes, [{ source: "/tmp/talk.mp4", k: 2, on: 1.6, text: "word." }]);
  assert.deepEqual(unpackDraft(st, changes), JSON.parse(JSON.stringify(d))); // the same transcript

  // The agent made a new version with it.
  const { draft, lost } = carried(st, heard, (mine) => Object.assign(mine, { clips: d.clips, fixes: d.fixes }));
  assert.deepEqual([draft.clips[0].first, draft.clips[0].last, Object.keys(draft.fixes), lost], [1, 1, ["/tmp/talk.mp4|2"], []]);
});

// Three takes of 4 s, a title over each, a line of subtitles, music and a card. `cuts` are the ranges that play now.
function threeShots(cuts = [["a", 0, 4], ["b", 10, 14], ["c", 20, 24]], { titles = ["One", "Two", "Three"], card = ["The end"], ...more } = {}) {
  let t = 0;
  const clips = cuts.map(([name, start, stop], i) => {
    const d = stop - start;
    return { i, kind: "clip", source: `/tmp/${name}.mp4`, label: `${name}.mp4`, in: start, out: stop, speed: 1, d, t, end: t += d, words: [],
      first: null, last: null, transition: null };
  });
  const total = t;
  if (card) clips.push({ i: clips.length, kind: "title", title: card, label: card[0], d: 2, t, end: t += 2, words: [], first: null, last: null, transition: null });
  return { duration: t, source_size: "1920x1080", timeline_id: "x", history: [], clips, cues: [], simple: false,
    settings: { size: "1080x1920", fit: "crop", focus: "center", captions: false, length: null, caption_style: { font: "Inter", size: 1 } },
    overlays: titles.map((text, i) => ({ i, kind: "text", text, start: clips[i].t + 1, end: clips[i].t + 2, position: "top" })),
    subtitles: [{ start: 5, end: 6, text: "Down by the river" }],
    audio: [{ i: 0, name: "bed.wav", source: "/tmp/bed.wav", role: "music", start: 0, end: total, in: 0, gain: 0, duck: 0, fade_out: 1 }], ...more };
}

test("A stored draft opens with everything on its shots, and what was added to it goes on following", () => {
  const st = { ...tripClip(), timeline_id: "a1", history: [] }, d = createDraft(st);
  const reopened = () => openHistory({ ...st, draft: { time: 1, changes: JSON.parse(JSON.stringify(packDraft(st, d))) } }).present;
  d.clips[1].removed = true; // an older draft in which the user chose to leave the other tracks at their times
  const legacy = reopened();
  assert.deepEqual(played(legacy.overlays), [[2.2, 4.5], [5.2, 6.8], [0, 7]]);
  assert.deepEqual(step(st, legacy, (n) => { n.note = "Review"; })[0], played(st.overlays));
  followShots(st, d);
  assert.deepEqual(played(reopened().overlays), [null, [2.2, 3.8], [0, 7]]);
  step(st, d, ({ clips }) => { clips.push(newShot(2)); });
  step(st, d, ({ overlays }) => { overlays.push(newText(4.5, 5.5)); });
  step(st, d, ({ overlays }) => { Object.assign(overlays[1], { start: 1, end: 2 }); });
  const again = reopened();
  assert.deepEqual(step(st, again, ({ clips }) => { clips[0].in = 1; })[0], [null, [1, 2], [0, 7], [3.5, 4.5]]);
});

// What the user did to `st` in Studio, put on `now`. `places` says where its items are now, one for one unless given.
function carried(st, now, edit, places = {}, gone = {}) {
  const d = createDraft(st);
  step(st, d, edit);
  const changes = JSON.parse(JSON.stringify(packDraft(st, d))), each = (list) => list.map((_, i) => [i]), none = { video: {}, overlays: {}, audio: {}, subtitles: {} };
  const found = carryDraft(now, { changes, gone: { ...none, ...gone },
    places: { video: each(st.clips), overlays: each(st.overlays), audio: each(st.audio), subtitles: each(st.subtitles), ...places } });
  return { ...found, mine: JSON.parse(JSON.stringify(d)), cuts: found.draft.clips.filter((c) => !c.removed).map((c) => [c.label || c.source, c.in, c.out]) };
}

// One recording in one shot, 10 s to 20 s of its file. Its words come a second apart, and `said` names the shot and the moment.
function talkClip(lines, more = {}) {
  const shot = { i: 0, kind: "clip", t: 0, end: 10, d: 10, in: 10, out: 20, speed: 1, label: "talk.mp4", source: "/tmp/talk.mp4",
    first: null, last: null, words: [], transition: null };
  return { ...sampleClip(), timeline_id: "a1", history: [], fps: 25, duration: 10, cues: [], overlays: [], audio: [], clips: [shot],
    subtitles: lines.map(([start, end, text, words]) => ({ start, end, text,
      words: words.map(([w, at]) => ({ w, s: start, e: end, ...(at == null ? {} : { said: [0, at] }) })) })), ...more };
}
// Take seconds `from` to `to` of the movie out of the shot, as two splits and Delete do.
function takeOut(st, d, from, to) {
  razor(st, d, to);
  razor(st, d, from);
  d.clips[1].removed = true;
}
const texts = (d) => d.subtitles.map((line) => (line.removed ? null : line.text));

test("A written line loses the words that are cut out, and has them back with the shot", () => {
  const ask = [0, 10, "And they may well ask,\nwhy climb the highest mountain?",
    [["And", 10.5], ["they", 11.5], ["may", 12.5], ["well", 13.5], ["ask,", 14.5], ["why", 15.5], ["climb", 16.5], ["the", 17.5], ["highest", 18.5], ["mountain?", 19.5]]];
  const st = talkClip([ask]), d = createDraft(st);
  step(st, d, () => takeOut(st, d, 5, 9.8));
  assert.deepEqual(texts(d), ["And they may well ask,"]);
  assert.deepEqual(buildSaveBody(st, d).subtitles, [{ start: 0, end: 5.2, text: "And they may well ask," }]);
  assert.deepEqual(buildSaveBody(st, d).typed_subtitles, []);
  const reopened = openHistory({ ...st, draft: { time: 1, changes: JSON.parse(JSON.stringify(packDraft(st, d))) } }).present;
  for (const draft of [d, reopened]) {
    assert.deepEqual(texts(draft), ["And they may well ask,"]);
    step(st, draft, ({ clips }) => { clips[1].removed = false; });
    assert.deepEqual([texts(draft), "subtitles" in buildSaveBody(st, draft)], [[ask[2]], false]);
  }
  // From the start or the middle, the rows of the text stay apart.
  const middle = createDraft(st);
  step(st, middle, () => takeOut(st, middle, 1, 3));
  assert.deepEqual(texts(middle), ["And well ask,\nwhy climb the highest mountain?"]);
  // All of it is gone, though a moment of the line's time still plays.
  const all = createDraft(st);
  step(st, all, () => takeOut(st, all, .2, 9.8));
  assert.deepEqual(texts(all), [null]);
  step(st, all, ({ clips }) => { clips[1].removed = false; });
  assert.deepEqual(texts(all), [ask[2]]);
});

test("Only subtitles still following a shot use its saved frame boundaries", () => {
  const st = talkClip([[0, 2, "One", []], [5, 7, "Two", []], [8, 9, "Three", []]]);
  const d = createDraft(st);
  step(st, d, () => takeOut(st, d, 0.1, 4));
  const last = d.subtitles[2];
  last.start += .1;
  assert.deepEqual(buildSaveBody(st, d).followed_subtitles, [0, 1, null]);
});

test("A cut just before the end of a subtitle can take away its final frame", () => {
  const st = talkClip([[1, 4.01, "Last word", []], [6.5, 8, "Next", []]]);
  const d = createDraft(st);
  step(st, d, () => takeOut(st, d, 4, 6));
  // Ten milliseconds is less than half a frame. At 25 fps the line would still cover frame 100.
  assert.equal(d.subtitles[0].end, 4);
  assert.deepEqual(buildSaveBody(st, d).followed_subtitles, [0, 1]);
  d.subtitles[0].end = 4.01;
  step(st, d);
  assert.equal(buildSaveBody(st, d).followed_subtitles[0], null);

  const original = talkClip([[.01, 4.01, "No cut", []]]);
  const clean = createDraft(original);
  step(original, clean);
  assert.equal(isDirty(original, clean), false);
});

test("Only spoken words leave a line, and never what the user typed", () => {
  const cut = (line, more) => {
    const st = talkClip([line], more), d = createDraft(st);
    step(st, d, () => takeOut(st, d, 4, 8));
    return texts(d)[0];
  };
  // The speech says “thirty-five” where the line has digits. The word goes when those on both sides do.
  const years = (at) => [0, 10, "Fly 35 years ago", [["Fly", at], ["35"], ["years", 16.5], ["ago", 19]]];
  assert.equal(cut(years(15)), "ago");
  assert.equal(cut(years(11)), "Fly 35 ago");
  assert.equal(cut([0, 10, "你好，世界！再见。", [["你", 10.5], ["好，", 11.5], ["世", 14.5], ["界！", 15.5], ["再", 18.5], ["见。", 19.5]]]), "你好，再见。");
  // A translation below keeps its words, and so does a line that no shot says.
  assert.equal(cut([0, 10, "Good day friends\nBuenos días amigos", [["Good", 11], ["day", 15], ["friends", 19], ["Buenos"], ["días"], ["amigos"]]]),
    "Good friends\nBuenos días amigos");
  assert.equal(cut([0, 10, "Good day\nBuenos días", [["Good", 15], ["day", 16], ["Buenos"], ["días"]]]), "Buenos días");
  assert.equal(cut([0, 10, "Note: Good day", [["Note:"], ["Good", 15], ["day", 18]]]), "Note: day");
  assert.equal(cut([0, 10, "Filmed in Lisbon", [["Filmed"], ["in"], ["Lisbon"]]]), "Filmed in Lisbon");

  const st = talkClip([[0, 10, "One two three", [["One", 11], ["two", 15], ["three", 19]]]]), d = createDraft(st);
  step(st, d, ({ subtitles }) => { subtitles[0].text = "My own words"; });
  step(st, d, () => takeOut(st, d, 4, 8));
  assert.deepEqual(texts(d), ["My own words"]);
  assert.deepEqual(buildSaveBody(st, d).typed_subtitles, [0]);
  const after = createDraft(st);
  step(st, after, () => takeOut(st, after, 4, 8));
  step(st, after, ({ subtitles }) => { subtitles[0].text = "One and three"; });
  step(st, after, ({ clips }) => { clips[1].removed = false; });
  assert.deepEqual(texts(after), ["One and three"]);
});

test("On the agent's new version, a line loses what the user's cut takes from it there", () => {
  const line = [0, 10, "One two three", [["One", 11], ["two", 15], ["three", 19]]], st = talkClip([line]);
  const now = talkClip([[0, 10, "1, two, three", [["1,", 11], ["two,", 15], ["three", 19]]]]);
  const { draft, lost } = carried(st, now, (d) => takeOut(st, d, 4, 8));
  assert.deepEqual([texts(draft), lost], [["1, three"], []]);
});

test("In another shape framx fills the frame until the user chooses how", () => {
  const wide = threeShots(undefined, { other_fit: "auto",
    settings: { size: "1920x1080", fit: "crop", focus: null, captions: false, length: null, caption_style: null } });
  const d = createDraft(wide), sent = () => buildSaveBody(wide, d).settings;
  setShape(wide, d.set, "1080x1920");
  assert.deepEqual([sent().size, sent().fit, shownFit(wide, d.set), followsCrop(wide, d.set)], ["1080x1920", null, "auto", false]);
  setShape(wide, d.set, "source");
  assert.equal(isDirty(wide, d), false);
  setShape(wide, d.set, "1080x1080");
  d.set.fit = "crop";
  assert.equal(followsCrop(wide, d.set), true); // as it is rendered when nothing says where to look
  d.set.focus = [.5, .5];
  assert.equal(followsCrop(wide, d.set), false);
  setShape(wide, d.set, "1080x1920"); // from one new shape to the next, the choice stays
  assert.equal(sent().fit, "crop");
  assert.equal(shownFit({ ...wide, other_fit: "blur" }, { ...d.set, fit: null }), "blur"); // what the edit asks for everywhere
  // An agent made the square version meanwhile.
  const square = { ...wide, settings: { ...wide.settings, size: "1080x1080" } }, squared = ({ set }) => setShape(wide, set, "1080x1080");
  assert.equal(isDirty(square, carried(wide, square, squared).draft), false);
  const { draft: { overlays: [title] } } = carried(wide, square, (mine) => {
    squared(mine);
    putLayer(wide, mine, 0, { position: [.4, .3] }, { position: "top", size: .07 });
  });
  assert.deepEqual([title.position, title.size, title.layout], [[.4, .3], .07, undefined]);
});

test("A title or picture moved in a new shape keeps its place in the others", () => {
  const st = sampleClip();
  st.overlays.push({ i: 1, kind: "media", name: "logo.png", path: "/tmp/logo.png", start: 0, end: 5, box: [.1, .1, .2, .1], fit: "contain" });
  const d = createDraft(st), places = () => buildSaveBody(st, d).overlays.map((o) => o.layout), shape = (size) => setShape(st, d.set, size);
  putLayer(st, d, 0, { position: [.5, .3] }, d.overlays[0]);
  assert.deepEqual([d.overlays[0].position, places()], [[.5, .3], [undefined, undefined]]);
  d.overlays[0].position = "top";
  shape("1920x1080");
  putLayer(st, d, 0, { position: [.3, .2] }, { position: "top", size: .05 }); // as framx had laid it out
  putLayer(st, d, 1, { box: [.7, .1, .1, .1] }, { box: [.8, .1, .1, .1], region: [0, 0, 1, .5] });
  const wide = [{ position: [.3, .2], size: .05 }, { box: [.7, .1, .1, .1], region: [0, 0, 1, .5] }];
  assert.deepEqual([d.overlays[0].position, places()], ["top", wide]);
  shape("1080x1080");
  assert.deepEqual(places(), [undefined, undefined]);
  shape("1920x1080");
  assert.deepEqual(places(), wide);
  shape("1080x1920");
  assert.equal(isDirty(st, d), false);
});

test("The live timeline shows shots and layers as framx lays them out in a new shape", () => {
  const st = sampleClip(), asked = createDraft(st), views = [{ part: [0, .2, 1, .56] }, { part: [0, .4, 1, .56] }];
  setShape(st, asked.set, "1920x1080");
  const laid = { draft: asked, clips: new Map(asked.clips.map((c, k) => [c, views[k]])), caption_look: { size: 90, bottom: .9 },
    overlays: new Map([[asked.overlays[0], { text: "In\ntro", position: [.2, .1], size: .05 }]]) };
  const now = (change = () => {}, answer = laid) => {
    const d = structuredClone(asked);
    change(d);
    const { segs, overlays: [o] } = laidOut(st, d, deriveTimeline(st, d), answer);
    return [segs.map((seg) => seg.view), o.text, o.position, o.size];
  };
  assert.deepEqual(now(), [views, "In\ntro", [.2, .1], .05]);
  assert.deepEqual(now((d) => { d.clips.reverse()[1].out = 2.4; })[0], [views[1], views[0]]); // each shot keeps its own
  assert.deepEqual(now((d) => { d.set.fit = "pad"; }), [[null, null], "In\ntro", [.2, .1], .05]); // framed anew
  assert.deepEqual(now((d) => { d.overlays[0].text = "Hello"; }).slice(1), ["Hello", [.2, .1], .05]);
  assert.deepEqual(now((d) => putLayer(st, d, 0, { position: [.5, .5] }, { position: [.2, .1], size: .05 })).slice(2), [[.5, .5], .05]);
  for (const other of [now((d) => setShape(st, d.set, "1080x1080")), now(undefined, null)]) {
    assert.deepEqual(other, [[null, null], "Intro", "top", undefined]); // no answer for it yet
  }
  const tl = deriveTimeline(st, createDraft(st));
  assert.equal(laidOut(st, createDraft(st), tl, laid), tl);
});

test("In the saved shape a shot keeps the framing it was rendered with, and framx is asked about the others", () => {
  const st = sampleClip(), saved = { part: [0, .2, 1, .56] }, fresh = { part: [.3, 0, .3, 1] };
  st.clips[0].view = saved;
  const beach = { i: null, kind: "clip", source: "/tmp/beach.mp4", in: 0, out: 2, picture: [1920, 1080], words: [], removed: false };
  const now = (change = () => {}) => {
    const d = createDraft(st);
    change(d);
    const laid = { draft: d, clips: new Map(d.clips.map((c) => [c, fresh])), overlays: new Map() }, tl = deriveTimeline(st, d);
    const shown = laidOut(st, d, tl, laid);
    assert.deepEqual(shown.overlays, tl.overlays); // the layers lie where they were
    return [unframed(st, d), shown.segs[0].view, shown.segs.at(-1).view];
  };
  assert.deepEqual(now().slice(0, 2), [false, saved]);
  assert.deepEqual(now((d) => { d.clips.push(beach); }), [true, saved, fresh]);
  assert.deepEqual(now((d) => { d.clips.push({ ...beach, picture: [540, 960] }); }), [false, saved, null]); // it fills the frame as it is
  assert.deepEqual(now((d) => { d.set.fit = "blur"; }).slice(0, 2), [true, fresh]);
});

test("A J-cut or an L-cut that another change to its cut rules out is neither shown nor saved", () => {
  const st = threeShots(), d = createDraft(st), [a, b, c] = d.clips;
  const now = () => {
    const sent = buildSaveBody(st, d).clips.slice(0, -1).map((row) => [row.j_cut || 0, row.l_cut || 0]); // all but the end card
    assert.deepEqual(deriveTimeline(st, d).audioSpans.map((span) => [span.j_cut, span.l_cut]), sent);
    return sent;
  };
  b.j_cut = .5;
  assert.deepEqual(now(), [[0, 0], [.5, 0], [0, 0]]);
  b.transition = { type: "dissolve", d: .5 };
  assert.deepEqual(now(), [[0, 0], [0, 0], [0, 0]]);
  b.transition = null;
  assert.deepEqual(now(), [[0, 0], [.5, 0], [0, 0]]);
  a.speed = 2;
  assert.deepEqual(now(), [[0, 0], [0, 0], [0, 0]]);
  Object.assign(a, { speed: 1, l_cut: .4 });
  Object.assign(b, { removed: true });
  Object.assign(c, { j_cut: .3, l_cut: .2 });
  assert.deepEqual(now(), [[0, .4], [0, .2]]); // only one of the two on a cut
  d.card = [];
  assert.deepEqual(buildSaveBody(st, d).clips.map((row) => row.l_cut), [.4, undefined]);
});

test("The parts of a shot that zooms go on with it, and a held frame looks as its shot does there", () => {
  const st = threeShots();
  st.clips[0].zoom = [1, 2];
  const d = createDraft(st), cut = (time) => {
    const { index, parts } = splitAt(st, d, deriveTimeline(st, d), time);
    d.clips.splice(index, 1, ...parts);
  };
  cut(5); // a shot that stands still
  assert.equal(unframed(st, d), false);
  cut(1);
  cut(3);
  assert.ok(unframed(st, d));
  assert.deepEqual(buildSaveBody(st, d).clips.map((c) => [c.i, c.in, c.out, c.since]),
    [[0, 0, 1, 0], [0, 1, 3, 1], [0, 3, 4, 3], [1, 10, 11, undefined], [1, 11, 14, undefined], [2, undefined, undefined, undefined], [3, undefined, undefined, undefined]]);
  // Each part shows what framx answers for it, also while one end of it is being trimmed.
  const pan = { from: [.2, .5, 1], to: [.8, .5, 1], start: 0, land: 1, ease: "linear" }, whole = { part: [0, .2, 1, .56] };
  st.clips.forEach((c) => { c.view = whole; });
  const says = [{ part: [0, 0, 1, 1] }, { camera: pan }, { part: [.2, .2, .6, .6] }];
  const laid = { draft: cloneDraft(d), overlays: new Map() };
  laid.clips = new Map(laid.draft.clips.map((c, k) => [c, says[k]]));
  const shown = () => laidOut(st, d, deriveTimeline(st, d), laid).segs.slice(0, 4).map((s) => s.camera || s.view);
  assert.deepEqual(shown(), [says[0], pan, says[2], whole]);
  d.clips[1].in = 1.5;
  d.clips[2].out = 3.5;
  assert.deepEqual(shown(), [says[0], pan, says[2], whole]);
  const still = createDraft(st);
  still.clips.push({ i: null, kind: "freeze", source: "/tmp/b.mp4", at: 11, d: 1, newD: 1, picture: [1080, 1920], words: [], removed: false });
  assert.ok(unframed(st, still));
});

test("A camera move that is not saved yet goes on across a cut", () => {
  const st = threeShots(), d = createDraft(st);
  Object.assign(d.clips[0], { picture: [1920, 1080], camera: { from: [.2, .5, 1], to: [.8, .4, 2], start: .5, land: 3, ease: "ease_in_out" } });
  const shown = () => { // the part of the picture in the frame, 30 times a second
    const { segs } = deriveTimeline(st, d);
    return Array.from({ length: 120 }, (_, k) => {
      const seg = segs.findLast((s) => k / 30 > s.t - 1e-4);
      return cameraBox(d.clips[seg.draftIndex], [360, 640], k / 30 - seg.t, seg.d, { fps: 30 });
    });
  };
  const whole = shown();
  for (const time of [1, 2.5]) {
    const { index, parts } = splitAt(st, d, deriveTimeline(st, d), time);
    d.clips.splice(index, 1, ...parts);
  }
  assert.ok(shown().every((box, k) => box.every((v, i) => Math.abs(v - whole[k][i]) < 1e-6)));
  assert.deepEqual(buildSaveBody(st, d).clips.slice(0, 3).map(({ camera }) => [camera.start, camera.land, camera.part]),
    [[.5, undefined, [0, .189189]], [undefined, undefined, [.202703, .797297]], [undefined, .5, [.810811, 1]]]);
});

test("A transition leaves a frame of both its shots, beside the one before and the one after", () => {
  const st = threeShots(), d = createDraft(st), lasts = (k) => longestTransition(deriveTimeline(st, d), k, 30);
  const [a, b, c] = d.clips;
  Object.assign(b, { in: 10, out: 12 });
  assert.deepEqual([lasts(0), lasts(1), lasts(2)], [0, 1.96, 1.96]); // 59 of 60 frames
  c.transition = { type: "fade", d: .5 };
  assert.deepEqual([lasts(1), lasts(2)], [1.46, 1.96]);
  b.transition = { type: "fade", d: 1 };
  assert.deepEqual([lasts(1), lasts(2)], [1.46, .96]);
  a.out = a.in + 1;
  assert.equal(lasts(1), .96);
  a.removed = true;
  assert.equal(lasts(1), 0);
});

test("The stage zooms the whole frame in on a point and starts a crop by hand from there", () => {
  const push = { part: [.2, 0, .5, 1], place: [0, 0, 1, 1], within: [.1, .2, .5, .5], zoom: [1, 2], about: [0, .5] };
  assert.deepEqual(viewPart(push, 0), [.2, .2, .25, .5]);
  assert.deepEqual([zoomedIn(push.place, push, 0), zoomedIn(push.place, push, 1), zoomedIn(push.place, {}, 1)], [[0, 0, 1, 1], [0, -.5, 2, 2], [0, 0, 1, 1]]);
  assert.deepEqual([viewPoint(push, 0, 0), viewPoint(push, 0, 1)], [[.45, .5, 1], [.325, .5, 2]]);
  assert.deepEqual(viewPoint({ part: [0, 0, 1, 1], place: [0, .3, 1, .4] }, 0, 1), [.5, .5, 1]);
  assert.deepEqual(wholePicture({ region: [.5, 0, .5, 1], picture: [800, 400], box: [0, 0, 1, .5], fit: "cover", focus: [0, .5] }, [1000, 1000]),
    { whole: [-1, -.5, 2, 2], part: [.5, .25, .5, .5] });
});

test("In a new shape the stage draws the part of a picture and the captions that framx answered with", () => {
  const moving = { part: [.2, 0, .3, 1], tracking: { in: 4, keys: [[0, .25], [1, .75]], native: .3, window: .3 } };
  assert.deepEqual([viewPart(moving, 4.5), viewPart({ part: moving.part }, .5)], [[.35, 0, .3, 1], moving.part]);
  assert.deepEqual(wholePicture({ region: [0, 0, .5, 1], picture: [800, 400], box: [.1, .1, .2, .1] }, [1000, 1000]),
    { whole: [.25, 0, 1, 1], part: [0, 0, .5, 1] });
  const st = { size: "1920x1080", settings: { caption_style: { size: .5 } }, caption_look: { size: 43, bottom: .88, left: 192, right: 192 } };
  const look = { size: 90, bottom: .7, left: 108, right: 108, caption_style: { size: 1 } };
  const drawn = (caption_style, laid) => captionStyle(st, { set: { caption_style } }, [1080, 1920], laid);
  const { size, bottom, left } = drawn({ size: 1.2 }, look);
  assert.deepEqual([size.toFixed(3), bottom, left], ["0.100", .7, .1]);
  assert.equal(drawn({ size: 1 }).bottom, .73); // framx's usual place until it answers
  // The rows of its lines hold while the text keeps its room, and the speech comes with its words.
  const rows = (style, laid = { ...look, breaks: { ab: "a\nb" } }) => drawn(style, laid).breaks;
  assert.deepEqual([rows({ size: 1 }), rows({ size: 1, color: "#FFE680" }), rows({ size: 1.2 }), rows({ size: 1 }, null)], [{ ab: "a\nb" }, { ab: "a\nb" }, {}, {}]);
  const cues = [[0, 1, "Low\ntide", [{ w: "Low", s: 0, e: .5 }, { w: "tide", s: .5, e: 1 }]]];
  assert.equal(speechCues({}, { set: { captions: true }, fixes: { "a|0": {} } }, { cues }), cues);
});

test("Unsaved changes go on an agent's newer version, and the user's value wins", () => {
  const st = threeShots();
  const edit = (d) => {
    const [a, b, c] = d.clips;
    a.in = 1;
    d.clips = [a, { ...b, out: 12 }, { i: null, kind: "image", source: "/tmp/map.png", d: 2, words: [], removed: false }, { ...b, in: 12, transition: null }, { ...c, removed: true }];
    d.overlays[0].text = "First";
    d.overlays.push({ i: null, kind: "text", text: "New", start: 8, end: 9, position: "top", removed: false }); // on b, a second after the map
    d.subtitles[0].text = "Up the river";
    d.audio[0].gain = -6;
    d.set.caption_style.size = 1.25;
    d.card = ["Thanks"];
    d.note = "Slower";
  };
  const same = carried(st, st, edit);
  assert.deepEqual([JSON.parse(JSON.stringify(same.draft)), same.lost], [same.mine, []]); // nothing else changed meanwhile

  // The agent shortened the first and the last take, put one before them, took a title out and chose another font.
  const now = threeShots([["z", 0, 3], ["a", 0, 3], ["b", 10, 14], ["c", 20, 22]], { titles: ["Hi", "One", "Two"], card: ["Bye"] });
  now.settings.caption_style = { font: "Lora", size: 1 };
  const { draft, lost, cuts } = carried(st, now, edit, { video: [[1], [2], [3], [4]], overlays: [[1], [2], []] }, { overlays: { 2: '"Three"' } });
  assert.deepEqual(cuts, [["z.mp4", 0, 3], ["a.mp4", 1, 3], ["b.mp4", 10, 12], ["/tmp/map.png", undefined, undefined], ["b.mp4", 12, 14]]);
  assert.deepEqual(draft.overlays.map((o) => [o.text, o.start]), [["Hi", 1], ["First", 3], ["Two", 6], ["New", 10]]);
  assert.deepEqual([draft.subtitles[0].text, draft.audio[0].gain, draft.set.caption_style, draft.card, draft.note],
    ["Up the river", -6, { font: "Lora", size: 1.25 }, ["Thanks"], "Slower"]);
  assert.deepEqual(lost, []); // the user had not touched the title that left
});

test("Changes to what an agent took out are named, and a shot it cut in two takes them on both parts", () => {
  const st = threeShots();
  // b lost its middle, and "Two" went with it
  const now = threeShots([["a", 0, 4], ["b", 10, 11], ["b", 13, 14], ["c", 20, 24]], { titles: ["One", "Three"] });
  const places = { video: [[0], [1, 2], [3], [4]], overlays: [[0], [], [1]] }, gone = { overlays: { 1: '"Two"' } };
  const { draft, lost, cuts } = carried(st, now, (d) => {
    Object.assign(d.clips[1], { story: "Hook", out: 13.5, transition: { type: "dissolve", d: .2 } });
    d.overlays[1].position = "bottom";
    d.overlays[2].removed = true;
  }, places, gone);
  assert.deepEqual(cuts, [["a.mp4", 0, 4], ["b.mp4", 10, 11], ["b.mp4", 13, 13.5], ["c.mp4", 20, 24]]);
  assert.deepEqual(draft.clips.map((c) => [c.story, c.transition?.type]), [[undefined, undefined], ["Hook", "dissolve"], ["Hook", undefined], [undefined, undefined]]);
  assert.deepEqual([lost, draft.overlays.map((o) => o.removed)], [['"Two"'], [false, true]]);

  const pieces = carried(st, now, (d) => { // the user split b in what the agent took out, and kept the end only
    const b = d.clips[1];
    d.clips.splice(1, 1, { ...b, out: 12, removed: true }, { ...b, in: 12 });
  }, places, gone);
  assert.deepEqual([pieces.cuts, pieces.lost], [[["a.mp4", 0, 4], ["b.mp4", 13, 14], ["c.mp4", 20, 24]], []]);
  const middle = carried(st, now, (d) => { Object.assign(d.clips[1], { in: 11.5, out: 12.5, story: "Hook" }); }, places, gone);
  assert.deepEqual([middle.cuts.length, middle.lost], [2, ["b.mp4"]]); // only that was to stay of b
  const longer = carried(st, now, (d) => { Object.assign(d.clips[1], { in: 9, out: 15 }); }, places, gone);
  assert.deepEqual(longer.cuts.slice(1, 3), [["b.mp4", 9, 11], ["b.mp4", 13, 15]]);
});

test("An order the user changed stays, and what the agent added keeps its neighbour", () => {
  const st = threeShots(undefined, { card: null });
  const now = threeShots([["a", 0, 4], ["n", 0, 2], ["b", 10, 14], ["c", 20, 24]], { card: null });
  const order = (edit, was = st, is = now, video = [[0], [2], [3]]) => carried(was, is, edit, { video }).cuts.map(([name]) => name[0]).join("");
  assert.equal(order((d) => d.clips.reverse()), "cban");
  assert.equal(order((d) => { d.clips[0].in = 1; }), "anbc");
  const turned = threeShots([["c", 20, 24], ["b", 10, 14], ["a", 0, 4]], { card: null });
  assert.equal(order((d) => { d.clips[0].in = 1; }, st, turned, [[2], [1], [0]]), "cba"); // the agent's order
});

test("New times stay on their picture when an agent has cut before, inside or under them", () => {
  const st = threeShots(), places = { video: [[0], [1, 2], [3], [4]] };
  const now = threeShots([["a", 0, 3], ["b", 10, 11], ["b", 13, 14], ["c", 20, 24]]);
  const at = (start, end) => {
    const { draft } = carried(st, now, (d) => { Object.assign(d.overlays[1], { start, end }); }, places);
    return [draft.overlays[1].start, draft.overlays[1].end];
  };
  assert.deepEqual(at(4, 5), [3, 4]); // all of b's first second
  assert.deepEqual(at(4.5, 7.5), [3.5, 4.5]); // across the cut
  assert.deepEqual(at(5.5, 6.5), [4, 5]); // its picture is gone, so it keeps its length from the join on
  assert.deepEqual(at(9, 14), [6, 11]); // to the end of the card
  const turned = threeShots([["a", 0, 3], ["b", 13, 14], ["b", 10, 11], ["c", 20, 24]]);
  const moved = carried(st, turned, (d) => { Object.assign(d.overlays[1], { start: 4.5, end: 5 }); }, places).draft.overlays[1];
  assert.deepEqual([moved.start, moved.end], [4.5, 5]); // with the part that shows it
  const words = carried(st, now, (d) => { d.subtitles[0].start = 4.25; }, places).draft.subtitles[0];
  assert.deepEqual([words.start, words.end], [3.25, 6]); // the agent's end
  const none = carried(st, threeShots([["a", 0, 4], ["c", 20, 24]], { titles: ["One", "Three"], card: null }), (d) => {
    d.overlays.push({ i: null, kind: "text", text: "New", start: 13, end: 14, position: "top", removed: false });
  }, { video: [[0], [], [1], []], overlays: [[0], [], [1]] }).draft.overlays.at(-1);
  assert.deepEqual([none.start, none.end], [7, 8]); // no card any more, so the last second
});

test("A shot cut in two keeps its one push-in on the newer version, and a new move ends with its shot", () => {
  const camera = { from: [.5, .5, 1], to: [.5, .5, 2], start: 0, land: 4, ease: "linear" }, st = threeShots();
  st.clips[0].camera = camera;
  const { draft } = carried(st, structuredClone(st), (d) => {
    const { index, parts } = splitAt(st, d, deriveTimeline(st, d), 2.5);
    d.clips.splice(index, 1, ...parts);
  });
  assert.deepEqual(buildSaveBody(st, draft).clips.slice(0, 2).map((c) => [c.since, c.camera]), [[0, undefined], [2.5, undefined]]);
  const short = threeShots([["a", 0, 3], ["b", 10, 14], ["c", 20, 24]]);
  short.clips[0].camera = { ...camera, land: 3 };
  const [first] = carried(st, short, (d) => { d.clips[0].camera = { ...camera, to: [.5, .4, 1.5] }; }).draft.clips;
  assert.deepEqual([first.camera.to, first.camera.land], [[.5, .4, 1.5], null]);
});

test("The end card follows the last shot that is left", () => {
  const st = threeShots(), d = createDraft(st);
  d.clips[2].removed = true;
  const { segs, total } = deriveTimeline(st, d);
  assert.deepEqual([segs.map((s) => s.t), total], [[0, 4, 8], 10]);
});

test("On a newer version items go by its shots, and what the user placed stays on its picture", () => {
  const st = threeShots(), now = threeShots([["a", 0, 3], ["b", 10, 14], ["c", 20, 24]]);
  const { draft, lost } = carried(st, now, (d) => {
    step(st, d, ({ clips }) => { clips[0].in = 2; clips[2].removed = true; }); // a 0-2, b 2-6, card 6-8
    assert.deepEqual(played(d.overlays), [null, [3, 4], null]);
    step(st, d, ({ overlays }) => { overlays.push(newText(4, 5), newText(4, 5)); });
    step(st, d, ({ clips }) => { clips[1].in = 11; }); // all on b came a second earlier
    Object.assign(d.overlays[4], { start: 2, end: 3 }); // one of the new titles by hand
    Object.assign(d.subtitles[0], { start: 4, end: 5 }); // and the line
  }); // here: a 0-1, b 1-4, card 4-6
  assert.deepEqual([lost, played(draft.overlays), played(draft.subtitles)], [[], [null, [1, 2], null, [2, 3], [1, 2]], [[3, 4]]]);
  assert.deepEqual(draft.overlays.map((o) => o.start), [1, 1, 8, 2, 1]); // those that left wait at their own times
  step(now, draft, ({ clips }) => { clips[0].in = 1; });
  assert.deepEqual([played(draft.overlays), played(draft.subtitles)], [[[0, 1], [2, 3], null, [3, 4], [1, 2]], [[3, 4]]]);

  // A title on a new end card stays on the card, also where the agent has made one.
  const plain = threeShots(undefined, { card: null });
  for (const card of [null, ["Bye"]]) {
    const next = carried(plain, threeShots([["a", 0, 3], ["b", 10, 14], ["c", 20, 24]], { card }), (d) => {
      step(plain, d, () => { d.card = ["Thanks"]; });
      d.overlays.push(newText(12.5, 13.5));
    }).draft;
    assert.deepEqual([next.card, played(next.overlays).at(-1)], [["Thanks"], [11.5, 12.5]]);
  }
});

test("Cuts by words meet on whole words, and one this version does not list is named", () => {
  const st = sampleClip(), now = sampleClip();
  const words = ["Hello", "big", "wide", "world"].map((w, k) => ({ k, w, s: 1 + k / 2, e: 1.4 + k / 2 }));
  st.clips[0] = { ...st.clips[0], last: 3, words };
  now.clips[0] = { ...now.clips[0], first: 1, last: 3, words };
  const cut = (edit, is = now) => {
    const { draft, lost } = carried({ ...st, subtitles: [] }, { ...is, subtitles: [] }, (d) => edit(d.clips[0]));
    return [draft.clips[0].first, draft.clips[0].last, lost];
  };
  assert.deepEqual(cut((c) => { c.last = 2; }), [1, 2, []]);
  assert.deepEqual(cut((c) => { c.first = 2; }), [2, 3, []]);
  const short = structuredClone(now);
  short.clips[0].words = words.slice(1);
  assert.deepEqual(cut((c) => { c.last = 9; }, short), [1, 3, ["talk.mp4"]]);
});

test("The keeper offers an earlier version's changes once, and takes them over as one step", async (t) => {
  const st = threeShots(), now = threeShots([["a", 0, 3], ["b", 10, 14], ["c", 20, 24]]), session = { hist: null }, sent = [];
  t.mock.method(globalThis, "fetch", async (path, { body }) => { sent.push(JSON.parse(body)); return { json: async () => ({ ok: true }) }; });
  const opened = (edit, places = {}, is = now) => {
    const d = createDraft(st);
    edit(d);
    const each = (list) => list.map((_, i) => [i]);
    const waiting = { on: "v1", time: 1, changes: JSON.parse(JSON.stringify(packDraft(st, d))), gone: { video: {}, overlays: { 0: '"One"' }, audio: {}, subtitles: {} },
      places: { video: each(st.clips), overlays: each(st.overlays), audio: each(st.audio), subtitles: each(st.subtitles), ...places } };
    const keeper = createKeeper({ server: { clip: { ...is, timeline_id: "a2", waiting }, clipId: "c" }, session }, assert.fail);
    assert.equal(keeper.open(), false); // the agent's version opens as it is
    return keeper;
  };
  const keeper = opened((d) => { d.overlays[0].text = "First"; });
  assert.deepEqual([keeper.offer().on, keeper.offer().fits, keeper.offer().lost], ["v1", true, []]);
  keeper.add();
  await new Promise((done) => setTimeout(done));
  assert.deepEqual([session.hist.present.overlays[0].text, undoHistory(session.hist).present.overlays[0].text], ["First", "One"]);
  assert.deepEqual([sent.map((x) => x.settle || x.start), keeper.offer()], [["a2", true], null]);

  const gone = opened((d) => { d.overlays[0].text = "First"; }, { overlays: [[], [0], [1]] }).offer();
  assert.deepEqual([gone.fits, gone.lost], [false, ['"One"']]);
  assert.equal(opened(() => {}).offer(), null);
  const empty = opened((d) => { d.card = []; d.clips[0].removed = d.clips[1].removed = true; }, // the user kept c, the agent the others
    { video: [[0], [1], [], [2]], overlays: [[0], [1], []] }, threeShots([["a", 0, 3], ["b", 10, 14]], { titles: ["One", "Two"] }));
  assert.deepEqual([empty.offer().fits, empty.offer().lost], [false, []]);
});

test("Smooth motion is offered where slowed footage repeats its pictures, and saved with the clip", () => {
  const st = { ...sampleClip(), fps: 30 };
  st.clips[0].source_fps = 30;
  const d = createDraft(st), clip = d.clips[0];
  assert.equal(canSmooth(st, clip), false);
  clip.speed = 0.5;
  assert.equal(canSmooth(st, clip), true);
  assert.equal(canSmooth(st, { ...clip, source_fps: 60 }), false);
  assert.equal(canSmooth(st, { ...clip, source_fps: null }), false, "framx draws nothing between transparent pictures");
  assert.equal(canSmooth(st, { ...clip, speed: 1, source_fps: 24, smooth: true }), true, "a chat asked for it at normal speed");
  assert.equal(buildSaveBody(st, d).clips[0].smooth, undefined);
  clip.smooth = true;
  assert.equal(clipChanged(st, clip), true);
  assert.equal(buildSaveBody(st, d).clips[0].smooth, true);
  st.clips[0].smooth = true;
  clip.smooth = false;
  assert.equal(buildSaveBody(st, d).clips[0].smooth, false);
});

test("The keeper stores each change once, says so once when framx stops, and tries again", async (t) => {
  const st = { ...sampleClip(), timeline_id: "a1", history: [] };
  const sent = [], failures = [], session = { hist: null };
  let running = true;
  t.mock.method(globalThis, "fetch", async (path, { body, keepalive }) => {
    if (!running) throw new TypeError("Failed to fetch");
    sent.push({ path, keepalive, ...JSON.parse(body) });
    return { json: async () => ({ ok: true }) };
  });
  const keeper = createKeeper({ server: { clip: st, clipId: "c" }, session }, (err) => failures.push(err));
  const change = (gain) => {
    const next = structuredClone(session.hist.present);
    next.audio[0].gain = gain;
    session.hist = pushHistory(session.hist, next);
  };
  assert.equal(keeper.open(), false);
  assert.equal(await keeper.flush(), true);
  assert.equal(sent.length, 0);
  change(-6);
  st.audio[0].duck = 0; // the saved cut decides what counts as changed
  assert.equal(keeper.safe(true), true);
  await keeper.flush();
  assert.equal(sent.length, 1);
  assert.deepEqual([sent[0].path, sent[0].start, sent[0].keepalive], ["/api/clips/c/draft", "a1", true]);
  assert.deepEqual(sent[0].save, JSON.parse(JSON.stringify(buildSaveBody(st, session.hist.present)))); // for an agent
  running = false;
  for (const gain of [-7, -8]) {
    change(gain);
    assert.equal(await keeper.flush(), false);
    assert.equal(keeper.safe(), false);
  }
  assert.equal(failures.length, 1);
  running = true;
  assert.equal(await keeper.flush(), true);
  session.hist = createHistory(createDraft(st));
  await keeper.flush();
  assert.equal(sent.at(-1).changes, null);
});
