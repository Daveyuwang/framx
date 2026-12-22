import { tx } from "./i18n.js";
export const REV_BY = { agent: tx("ui.agent"), user: tx("utils.yourSave"), revert: tx("ui.revert") };
export const SIDE_TABS = [
  ["assistant", tx("ui.assistant"), "tab-assistant"],
  ["clip", tx("ui.inspector"), "tab-settings"],
];
// Where a picture goes over the video: [x, y, width, height] as shares of the frame; it fits inside, centred.
export const OPEN_KEY = "framx.inspector";
export const OPEN_FIRST = ["format", "captions"];
export const OPEN_FIRST_VISUAL = ["clip-item"];
export const PLACES = [
  ["top-right", tx("ui.topRight"), [0.64, 0.04, 0.32, 0.16]],
  ["top-left", tx("ui.topLeft"), [0.04, 0.04, 0.32, 0.16]],
  ["middle", tx("ui.middle"), [0.1, 0.25, 0.8, 0.5]],
  ["full", tx("utils.wholeFrame"), [0, 0, 1, 1]],
];
export const HOLD = 2; // seconds a held frame lasts unless the user changes it
export const SOFT_ENLARGEMENT = 1.5;
export const FAST_MOVE = 0.12;
export const round2 = (v) => Math.round(v * 100) / 100;
export const round3 = (v) => Math.round(v * 1000) / 1000;
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
export const hasPicture = (c) => Boolean(c && !c.removed && ["clip", "sequence", "freeze", "image"].includes(c.kind));
export const isPictureClip = (c) => hasPicture(c) && !c.split;
export const formatGain = (g) => `${g > 0 ? "+" : ""}${Math.round(g * 10) / 10} dB`;
export const formatLook = (look) => Object.entries(look).map(([k, v]) =>
  k === "lut" ? `LUT ${String(v).split(/[\\/]/).pop()}` : `${k} ${v}`).join(", ");
export function sentenceCase(text) {
  const s = String(text || "").trim().replace(/\s*->\s*/g, tx("ui.to"));
  if (!s) return "";
  const cap = s[0].toUpperCase() + s.slice(1);
  return /[.!?]$/.test(cap) ? cap : `${cap}.`;
}
export function parseSize(str) {
  const m = typeof str === "string" && str.match(/^(\d+)x(\d+)$/);
  return m ? [Number(m[1]), Number(m[2])] : null;
}
