// What a check found, in the page's words: a title, and what it means with what to do about it. The title and detail a
// finding carries are written for the agent.
import { tx } from "./i18n.js";
import { languageName } from "./api.js";

const SIDES = { left: tx("problem.cutLeft"), right: tx("problem.cutRight"), top: tx("problem.cutTop"),
  bottom: tx("problem.cutBottom"), edges: tx("problem.cutEdges") };
const HALVES = { top: x => tx("problem.topHalf", x), bottom: x => tx("problem.bottomHalf", x),
  left: x => tx("problem.leftHalf", x), right: x => tx("problem.rightHalf", x) };
const COVERS = { waveform: tx("problem.waveformCovers"), text: tx("problem.textCovers"), picture: tx("problem.coversText") };
const JOINS = { start: tx("problem.startsOffBar"), end: tx("problem.endsOffBar") };
const UNREAD = { line: [tx("problem.unreadLine"), tx("problem.unreadLineHelp")],
  words: [tx("problem.unreadWords"), tx("problem.unreadWordsHelp")] };
const seconds = value => Math.abs(value).toFixed(1);

// By kind: its name, what to do, and the title of one whose facts are known. A report from an earlier framx has no facts.
const PROBLEMS = {
  clipped_sound: { name: tx("problem.distorted"), help: tx("problem.distortedHelp") },
  dead_air: { name: tx("problem.silence"), help: tx("problem.silenceHelp"), title: ({ long }) => tx("problem.secondsOfSilence", long) },
  clipped_word: { name: tx("problem.cutSpeech"), help: ({ loud }) => (loud ? tx("problem.cutLoudHelp") : tx("problem.cutSpeechHelp")),
    title: ({ word, loud }) => (word ? tx("problem.cutWord", word) : loud && tx("problem.cutLoud")) },
  caption_unread: { name: tx("problem.unreadCaptions"), help: ({ unread }) => UNREAD[unread]?.[1] || tx("problem.unreadCaptionsHelp"),
    title: ({ unread }) => UNREAD[unread]?.[0] },
  caption_words: { name: tx("problem.wrongWords"),
    help: ({ said, line }) => (line ? tx("problem.notSaidHelp") : said ? tx("problem.heard", said) : tx("problem.wrongWordsHelp")),
    title: ({ shown, line }) => (line ? tx("problem.notSaid", line) : shown && tx("problem.correctCaption", shown)) },
  caption_listen: { name: tx("problem.listen"), help: ({ said }) => (said ? tx("problem.mayBe", said) : tx("problem.listenHelp")),
    title: ({ shown }) => shown && tx("problem.listenTo", shown) },
  caption_carryover: { name: tx("problem.stays"), help: tx("problem.staysHelp") },
  caption_timing: { name: tx("problem.timing"),
    help: ({ late }) => (!late ? tx("problem.timingHelp") : late > 0 ? tx("problem.startsLate", seconds(late)) : tx("problem.startsEarly", seconds(late))),
    title: ({ lag, late }) => (late ? tx("problem.start")
      : lag && (lag > 0 ? tx("problem.behind", seconds(lag)) : tx("problem.ahead", seconds(lag)))) },
  subject_cut: { name: tx("problem.subject"), help: tx("problem.subjectHelp"),
    title: ({ side, half }) => (half ? HALVES[half](SIDES[side]) : SIDES[side]) },
  face_shows: { name: tx("problem.face"), help: tx("problem.faceHelp") },
  still_picture: { name: tx("problem.still"), help: ({ long }) => tx("problem.stillHelp", long) },
  frames_missing: { name: tx("problem.frames"), help: tx("problem.framesHelp") },
  transparency_lost: { name: tx("problem.opaque"), help: tx("problem.opaqueHelp") },
  changed_after: { name: tx("problem.outside"), help: tx("problem.outsideHelp") },
  cue_lost: { name: tx("problem.cue"), help: tx("problem.cueHelp") },
  flash: { name: tx("problem.flash"), help: tx("problem.flashHelp") },
  caption_under_buttons: { name: tx("problem.buttons"), help: tx("problem.buttonsHelp") },
  covers_captions: { name: tx("problem.covered"), help: ({ by }) => (by === "picture" ? tx("problem.coversTextHelp") : tx("problem.coveredHelp")),
    title: ({ by }) => COVERS[by] },
  missing_subtitle: { name: tx("problem.language"), help: tx("problem.languageHelp"),
    title: ({ language }) => language && tx("problem.inLanguage", languageName(language)) },
  music_off_bar: { name: tx("problem.offBar"), help: tx("problem.offBarHelp"), title: ({ edge }) => JOINS[edge] },
  music_mid_phrase: { name: tx("problem.sung"), help: tx("problem.sungHelp") },
  shot_preview: { name: tx("problem.shotPreview"), help: tx("problem.shotPreviewHelp") },
  shot_stale: { name: tx("problem.shotStale"), help: tx("problem.shotStaleHelp") },
  shot_source_changed: { name: tx("problem.shotSource"), help: tx("problem.shotSourceHelp") },
  shot_timing: { name: tx("problem.shotTiming"), help: tx("problem.shotTimingHelp") },
  repeated_words: { name: tx("problem.repeats"), title: ({ clips }) => tx("problem.repeatsIn", ...clips) },
};

export const problemName = kind => PROBLEMS[kind]?.name || tx("problem.other");
export function problem({ kind, title, at, end, facts }) {
  const words = PROBLEMS[kind];
  if (!words) return { title };
  const known = { ...facts, long: end == null ? null : seconds(end - at) };
  const say = part => (typeof part === "function" ? part(known) : part);
  return { title: say(words.title) || words.name, help: say(words.help) };
}
