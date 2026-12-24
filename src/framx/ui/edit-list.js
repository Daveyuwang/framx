// What an edit changed and what framx can keep from it, in the page's words.
import { tx } from "./i18n.js";
import { clock, facts, h, plural, shape } from "./api.js";
import { EASE_LABELS, TEXT_POSITIONS, cameraHolds, describeCameraMove } from "./draft-model.js";

const TRACKS = { video: tx("compare.shot"), overlays: tx("ui.overlay"), audio: tx("ui.audio"), subtitles: tx("ui.subtitles"),
  caption_words: tx("compare.captionWord"), subtitle_tracks: tx("ui.subtitleTrack") };
const FIELDS = {
  in: tx("clips.in"), out: tx("compare.out"), start: tx("ui.start"), end: tx("ui.end"), duration: tx("timeline.duration"),
  speed: tx("clips.speed"), gain: tx("layers.volume"), mute: tx("compare.muted"), mute_at: tx("compare.mutedParts"), text: tx("clipLibrary.text"),
  w: tx("clipLibrary.text"), position: tx("layers.position"), box: tx("layers.position"), look: tx("compare.look"),
  size: tx("ui.size"), color: tx("layers.colour"), background: tx("ui.background"), bold: tx("layers.bold"),
  highlight: tx("editList.highlight"), font: tx("editList.font"),
  fit: tx("ui.framing"), focus: tx("inspector.cropFocus"), camera: tx("compare.cameraMove"),
  transition: tx("clips.transition"), fade_in: tx("compare.fadeIn"), fade_out: tx("layers.fadeOut"),
  captions: tx("ui.captions"), caption_style: tx("inspector.captionPreset"), loudness: tx("compare.loudness"),
  voice_clean: tx("layers.cleanVoice"), stabilize: tx("clips.stabilize"), smooth: tx("clips.smooth"), hide: tx("blur.title"), from: tx("ui.from"), to: tx("layers.to"),
  zoom: tx("framing.zoom"), land: tx("framing.land"), ease: tx("editList.ease"), j_cut: tx("clips.jCut"), l_cut: tx("clips.lCut"),
  reverse: tx("timeline.reversed"), blend: tx("layers.blend"),
};
const FITS = { crop: tx("inspector.crop"), cover: tx("inspector.crop"), contain: tx("editList.wholePicture"), pad: tx("inspector.bars"), blur: tx("inspector.blur"), auto: tx("ui.auto") };
const SECONDS = new Set(["in", "out", "start", "end", "land", "duration", "fade_in", "fade_out", "j_cut", "l_cut"]);
const SHARES = new Set(["focus", "position", "box", "region", "from", "to"]); // of the picture
const UNITS = { speed: "x", zoom: "x", gain: " dB" };
const named = key => FIELDS[key]?.toLowerCase() || (/^\d+$/.test(key) ? String(+key + 1) : key.replaceAll("_", " "));
const joined = (parts, mark) => parts.flatMap((part, i) => (i ? [mark, part] : [part]));

function shown(value, key) {
  if (key === "loudness") return value ? `${value} LUFS` : tx("editList.asRecorded");
  if (typeof value === "boolean") return value ? tx("ui.on") : tx("ui.off");
  if (value == null || value === "none") return tx("ui.none");
  if (typeof value === "number") {
    return SECONDS.has(key) ? tx("ui.secondsValue", +value.toFixed(3)) : SHARES.has(key) ? `${Math.round(value * 100)}%` : +value.toFixed(key === "zoom" ? 2 : 3) + (UNITS[key] || "");
  }
  // A camera's place is x, y and its zoom.
  if (Array.isArray(value)) return joined(value.map((part, i) => shown(part, value.length === 3 && i === 2 ? "zoom" : key)), ", ");
  if (key === "camera" && value.from) { // else a text about a long value
    const { from, to } = value;
    return [describeCameraMove(value), ", ", shown(cameraHolds(value) ? from.slice(0, 2) : { from, to }, "from")];
  }
  if (typeof value === "object") return joined(Object.entries(value).map(([name, part]) => [`${named(name)} `, shown(part, name)]), "; ");
  if (/^#[\da-f]{6}/i.test(value)) return [h("i", { class: "swatch", style: { background: value } }), value];
  if (key === "focus" && value === "follow") return tx("editList.followTheSubject");
  if (key === "ease") return EASE_LABELS[value] || String(value);
  return key === "fit" && FITS[value] || key === "position" && TEXT_POSITIONS.find(([id]) => id === value)?.[1] || String(value);
}

const stretches = (value) => (!value ? tx("ui.none") : typeof value === "string" ? value
  : `${(Array.isArray(value[0]) ? value : [value]).map((part) => part.join("–")).join(", ")} s`);

// What a shot hides: "faces", areas, or a list of both. Areas are shares of the picture.
function hidden(value, key) {
  if (key === "in" || key === "out") return value == null ? tx("ui.none") : tx("ui.secondsValue", value);
  if (typeof value === "string") return value === "faces" ? tx("blur.faces") : value;
  if (Array.isArray(value) && typeof value[0] === "number") return value.map((v) => `${Math.round(v * 100)}%`).join(", ");
  const rows = [value || []].flat(), areas = rows.filter((x) => x !== "faces").length;
  return [areas < rows.length && tx("blur.faces"), areas && plural(areas, tx("blur.area"))].filter(Boolean).join(", ") || tx("ui.none");
}

// An item by its path in the timeline, such as "shot 2" for /video/1.
export const place = path => { const [, track, index] = path.split("/"); return `${TRACKS[track].toLowerCase()} ${+index + 1}`; };

// A camera move that is cut in two writes out what went without saying: its usual start and ease, and which part of the ease it takes.
const USUAL = { start: 0, ease: "ease_in_out" };
function tells({ path, before, after }) {
  const key = path.match(/\/camera\/(start|ease|part)$/)?.[1];
  return !key || key !== "part" && (before ?? USUAL[key]) !== (after ?? USUAL[key]);
}

function editLine(edit) {
  const parts = edit.path.split("/").slice(1);
  const listed = TRACKS[parts[0]] && parts[1];
  const names = (listed ? parts.slice(2) : parts).map(named);
  // A removed item is numbered as it was in the earlier version.
  const text = edit.action === "removed" && listed && !names.length ? tx("compare.original", place(edit.path))
    : [...(listed ? [place(edit.path)] : []), ...names].join(" ")
      .replace(/ title 1$/, tx("compare.headline")).replace(/ title (\d+)$/, tx("compare.line1"));
  const label = h("span", { class: "muted", title: edit.path }, text[0].toUpperCase() + text.slice(1));
  if (edit.action) {
    const removed = edit.action === "removed";
    const what = edit.action === "moved" ? tx("compare.movedFrom", place(edit.from)) : removed ? tx("ui.removed") : tx("compare.added");
    return h("li", {}, facts([label, edit.item && h(removed ? "s" : "b", {}, edit.item), h("span", { class: "muted" }, what)]));
  }
  const key = parts.at(-1), toggle = key !== "loudness" && [edit.before, edit.after].some(value => typeof value === "boolean");
  const show = parts.includes("mute_at") ? stretches : parts.includes("hide") ? hidden : shown;
  const [before, after] = [edit.before, edit.after].map(value => show(toggle ? !!value : value, key));
  return h("li", {}, facts([label, h("s", {}, before), h("b", {}, after)]));
}

const SAID = {
  drop: op => tx("editList.removedWords", op.text),
  add: op => tx("editList.addedWords", op.text),
  trim: op => tx("editList.cutWords", op.words, op.sentence),
  extend: op => tx("editList.broughtBackWords", op.words, op.sentence),
  reorder: () => tx("editList.reorderedPassages"),
  spell: op => tx("editList.correctedCaptionWord", op.from, op.to),
  in: op => tx("editList.mutedWords", op.what),
  out: op => tx("editList.unmutedWords", op.what),
};
// A conversation from an earlier framx has the finished lines.
const saidLine = op => h("li", {}, typeof op === "string" ? op
  : facts([SAID[op.op](op), op.s != null && h("span", { class: "muted num" }, clock(op.s))]));

// What changed: first in what is said, then on the timeline.
export function editLines({ changes: said = [], edits = [], total_edits = 0 }) {
  return [said.length || edits.length ? h("ul", { class: "edit-lines" }, said.map(saidLine), edits.filter(tells).map(editLine)) : null,
    total_edits > edits.length ? h("p", { class: "hint" }, tx("compare.showingTheFirst") + edits.length + tx("compare.changes")) : null];
}

// The changes on the timeline, closed to their count. More goes in the summary and under the list.
export function editList({ edits, total_edits }, summary = "", ...more) {
  return h("details",{class:"saved-notes"},
    h("summary",{}, total_edits === 1 ? tx("compare.1TimelineChange") : total_edits + tx("compare.timelineChanges"), summary),
    editLines({ edits, total_edits }), more);
}

// Settings framx keeps that no timeline has under that name or in those words.
const fade = value => (value ? tx("ui.secondsValue", value) : tx("ui.none"));
const KEPT = {
  size: [tx("ui.shape"), shape],
  title_style: [tx("editList.titleLook"), shown],
  music: [tx("editList.musicUnderTheVoices"), value => `${value} dB`],
  duck: [tx("editList.musicBetweenTheVoices"), value => (value ? tx("editList.comesUp") : tx("editList.staysDown"))],
  music_fade: [tx("editList.musicFadeOut"), fade],
  fade_in: [tx("compare.fadeIn"), fade],
  fade_out: [tx("layers.fadeOut"), fade],
  reframe: [tx("editList.crops"), value => (value === "follow" ? tx("editList.followTheSubject") : tx("editList.stayStill"))],
  snap: [tx("editList.cutsOnTheMusic"), value => (value === "bars" ? tx("editList.bars") : tx("editList.beats"))],
  card: [tx("ui.endCard"), shown],
  length: [tx("inspector.length"), value => tx("checks.aboutS", Math.round(value))],
};
export const chosen = ({ field, value }) => (KEPT[field]?.[1] || shown)(value, field);
export const preference = item => h("span", { class: "facts" }, facts([KEPT[item.field]?.[0] || FIELDS[item.field], h("b", {}, chosen(item))]));
export const clipsFor = group => (group ? tx("editList.clipsFor", group) : tx("memory.everyClip"));
