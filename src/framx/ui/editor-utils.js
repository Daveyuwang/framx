export const REV_BY = { agent: "Agent", user: "Your save", revert: "Revert" };
export const SIDE_TABS = [
  ["assistant", "Assistant", "tab-assistant"],
  ["clip", "Inspector", "tab-settings"],
];
// Where a picture goes over the video: [x, y, width, height] as shares of the frame; it fits inside, centred.
export const OPEN_KEY = "framx.inspector";
export const OPEN_FIRST = ["format", "captions"];
export const OPEN_FIRST_VISUAL = ["clip-item"];
export const PLACES = [
  ["top-right", "Top right", [0.64, 0.04, 0.32, 0.16]],
  ["top-left", "Top left", [0.04, 0.04, 0.32, 0.16]],
  ["middle", "Middle", [0.1, 0.25, 0.8, 0.5]],
  ["full", "Whole frame", [0, 0, 1, 1]],
];
export const HOLD = 2; // seconds a held frame lasts unless the user changes it
export const SOFT_ENLARGEMENT = 1.5;
export const FAST_MOVE = 0.12;
export const round2 = (v) => Math.round(v * 100) / 100;
export const round3 = (v) => Math.round(v * 1000) / 1000;
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
export const isPictureClip = (c) => Boolean(c && !c.removed && ["clip", "sequence", "freeze", "image"].includes(c.kind) && !c.split);
export const formatGain = (g) => `${g > 0 ? "+" : ""}${Math.round(g * 10) / 10} dB`;
export const formatLook = (look) => Object.entries(look).map(([k, v]) => `${k} ${v}`).join(", ");
export function sentenceCase(text) {
  const s = String(text || "").trim().replace(/\s*->\s*/g, " to ");
  if (!s) return "";
  const cap = s[0].toUpperCase() + s.slice(1);
  return /[.!?]$/.test(cap) ? cap : `${cap}.`;
}
export function parseSize(str) {
  const m = typeof str === "string" && str.match(/^(\d+)x(\d+)$/);
  return m ? [Number(m[1]), Number(m[2])] : null;
}
