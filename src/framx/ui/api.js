// Shared UI primitives, formatting, Markdown rendering, icons, and API client.
import { tx, language } from "./i18n.js";
import { lead } from "./draft.js";

export const AGENTS = { claude: "Claude Code", codex: "Codex", dsh: "DeepSeek Harness", opencode: "OpenCode" };
export const SHAPES = [
  ["source", tx("api.sameAsTheSource")],
  ["1920x1080", tx("api.landscape169")],
  ["1080x1920", tx("api.vertical916")],
  ["1080x1350", tx("api.portrait45")],
  ["1080x1080", tx("api.square11")],
];
export const RATIO = { "1920x1080": "16:9", "1080x1920": "9:16", "1080x1350": "4:5", "1080x1080": "1:1" };
export const ACTIVE = ["starting", "indexing", "working"];
export const KIND = { clip: tx("ui.video"), sequence: tx("api.frameSequence"), freeze: tx("api.heldFrame"), image: tx("ui.picture"), title: tx("api.titleCard"), color: tx("api.colour") };
export const TRANSITIONS = [
  ["", tx("ui.cut")],
  ["fade", tx("api.fade")],
  ["fadeblack", tx("api.fadeThroughBlack")],
  ["fadewhite", tx("api.fadeThroughWhite")],
  ["dissolve", tx("api.dissolve")],
  ["wipeleft", tx("api.wipeLeft")],
  ["wiperight", tx("api.wipeRight")],
  ["wipeup", tx("api.wipeUp")],
  ["wipedown", tx("api.wipeDown")],
  ["slideleft", tx("api.slideLeft")],
  ["slideright", tx("api.slideRight")],
  ["slideup", tx("api.slideUp")],
  ["slidedown", tx("api.slideDown")],
  ["smoothleft", tx("api.smoothLeft")],
  ["smoothright", tx("api.smoothRight")],
  ["circleopen", tx("api.circleOpen")],
  ["circleclose", tx("api.circleClose")],
  ["radial", tx("api.radialWipe")],
  ["zoomin", tx("api.zoomIn")],
  ["pixelize", tx("api.pixelize")],
  ["grain", tx("api.filmGrain")],
];
export const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

const ICONS = {
  layers: '<path d="M1.5 5 8 1.5 14.5 5 8 8.5Z M1.5 8.5 8 12l6.5-3.5M1.5 12 8 15.5l6.5-3.5"/>',
  guides: '<rect x="1" y="2.5" width="14" height="11" rx="1.5"/><path stroke-dasharray="2 2" d="M4 5.5h8v5H4z"/>',
  crop: '<path d="M4 1v10a1 1 0 0 0 1 1h10M1 4h10a1 1 0 0 1 1 1v10"/>',
  comment: '<path d="M2 4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H7l-4 2v-3a2 2 0 0 1-1-1.7z"/><path d="M6 7h4m-2-2v4"/>',
  copy: '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10 3.5V3A1 1 0 0 0 9 2H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h.5"/>',
  magnet: '<path d="M2 7v2a6 6 0 0 0 12 0V3h-4v6a2 2 0 0 1-4 0V3H2v4h4m4 0h4"/>',
  cut: '<circle cx="4" cy="4" r="2.3"/><circle cx="4" cy="12" r="2.3"/><path d="m6 5.3 8 6.2M6 10.7l8-6.2"/>',
  mark: '<path fill="currentColor" stroke="none" d="M2 1h13l-2.4 3.6H2zM2 6.6h9.2l-2.4 3.6H5.6V15H2z"/>',
  previous: '<path d="M3 3v10m10-10L6 8l7 5z"/>',
  next: '<path d="M13 3v10M3 3l7 5-7 5z"/>',
  expand: '<path d="M2 6V2h4m4 0h4v4m0 4v4h-4m-4 0H2v-4"/>',
  collapse: '<path d="M6 2v4H2m12 0h-4V2m0 12v-4h4M2 10h4v4"/>',
  search: '<circle cx="6.8" cy="6.8" r="4.8"/><path d="M10.3 10.3l4 4"/>',
  plus: '<path d="M8 3v10M3 8h10"/>',
  check: '<path d="M3.5 8.5l3 3 6-7"/>',
  send: '<path d="M2.5 8h10M9 4l4 4-4 4"/>',
  folder: '<path d="M2 4.5h4l1.5 1.5H14v6.5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z"/>',
  stop: '<rect x="4.5" y="4.5" width="7" height="7" rx="1"/>',
  up: '<path d="M8 12V4M4.5 7.5 8 4l3.5 3.5"/>',
  down: '<path d="M8 4v8M4.5 8.5 8 12l3.5-3.5"/>',
  left: '<path d="M12 8H4M7.5 4.5 4 8l3.5 3.5"/>',
  right: '<path d="M4 8h8M8.5 4.5 12 8l-3.5 3.5"/>',
  x: '<path d="M4 4l8 8M12 4l-8 8"/>',
  play: '<path d="M5 3.2v9.6l7.6-4.8z"/>',
  pause: '<path d="M4.5 3.5h2.5v9H4.5zM9 3.5h2.5v9H9z"/>',
  file: '<path d="M4 2h5l3 3v9H4z"/><path d="M9 2v3h3"/>',
  add: '<path d="M8 4v8M4 8h8"/>',
  music: '<path d="M6 12V4l6-1.5V10"/><circle cx="4.5" cy="12" r="1.5"/><circle cx="10.5" cy="10" r="1.5"/>',
  film: '<rect x="2.5" y="3" width="11" height="10" rx="1"/><path d="M5.5 3v10M10.5 3v10M2.5 8h11"/>',
  redo: '<path d="M12.5 6.5A5 5 0 1 0 13 10"/><path d="M13 3v3.5H9.5"/>',
  undo: '<path d="M3.5 6.5A5 5 0 1 1 3 10"/><path d="M3 3v3.5h3.5"/>',
  compare: '<rect x="1.5" y="3" width="13" height="10" rx="1.6"/><path d="M8 1v14M3.6 5H6v6H3.6Z" />',
  history: '<path d="M2 7a6 6 0 1 1 1.2 4.7M2 3.5V7h3.5M8 5v3l2 1.5"/>',
  sourceLink: '<path d="M6 3H3v10h10V9M9 2h5v5M7 9l7-7"/>',
  bulb: '<path d="M6 12h4m-3 2h2M5.5 10C5.5 8.8 3.7 8 3.7 5.9a4.3 4.3 0 0 1 8.6 0c0 2.1-1.8 2.9-1.8 4.1"/>',
  appearance: '<rect x="1.5" y="2.5" width="13" height="9" rx="1.6"/><path d="M5 14h6M8 12v2M8 3v8"/><path fill="currentColor" stroke="none" d="M8 3h6v8H8z"/>',
  agents: '<rect x="2" y="4.5" width="12" height="9" rx="2.5"/><path d="M8 2v2M5.7 8.5v1m4.6-1v1"/>',
  cloud: '<path d="M4.5 12.5a3 3 0 0 1-.4-6 4.3 4.3 0 0 1 8.4.6 2.7 2.7 0 0 1-.3 5.4z"/>',
  storage: '<path d="M1.5 9 3.4 3h9.2l1.9 6"/><rect x="1.5" y="8.6" width="13" height="4.7" rx="1.2"/><path d="M4.5 11h.1M7.2 11h.1"/>',
  effort: '<path d="M2 13v-2m4 2V8m4 5V5m4 8V2"/>',
  refresh: '<path d="M13 3v4H9M3 13V9h4M3 5a5.5 5.5 0 0 1 10 1m0 5a5.5 5.5 0 0 1-10-1"/>',
  more: '<g fill="currentColor" stroke="none"><circle cx="2.5" cy="8" r="1.4"/><circle cx="8" cy="8" r="1.4"/><circle cx="13.5" cy="8" r="1.4"/></g>',
  lock: '<rect x="3" y="7" width="10" height="7" rx="1.5"/><path d="M5 7V5a3 3 0 0 1 6 0v2"/>',
  trash: '<path d="M2 4h12M6 4V2h4v2M4 4l.7 10h6.6L12 4M7 7v4m2-4v4"/>',
  chevron: '<path d="m5.8 3.8 4.2 4.2-4.2 4.2"/>',
  waveform: '<path d="M2 7v2m3-5v8m3-10v12m3-9v6m3-4v2"/>',
  bookmark: '<path d="M4.2 2.5h7.6v11l-3.8-2.5-3.8 2.5z"/>',
};

export const $ = (id) => document.getElementById(id);

export function h(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k === "style") Object.assign(n.style, v);
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (["value", "checked", "disabled", "hidden", "selected"].includes(k)) n[k] = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  n.append(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false));
  return n;
}

// Short facts in a row, set apart by the .facts gap. The plain space keeps them apart when copied or read aloud.
export const facts = (items) => items.filter(Boolean).flatMap((item, i) => [i ? " " : "", h("span", {}, item)]);

const ruler = document.createElement("canvas").getContext("2d");
export function caption(text, room) {
  ruler.font = '500 10px "Inter", sans-serif';
  if (ruler.measureText(text).width <= room) return text;
  const first = lead(text, 1);
  return ruler.measureText(first).width <= room ? first : "";
}

export function icon(name, label) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 16 16");
  s.setAttribute("class", "i");
  if (label) s.setAttribute("aria-label", label);
  else s.setAttribute("aria-hidden", "true");
  s.innerHTML = ICONS[name];
  return s;
}

// A browser only says "Failed to fetch" or "Load failed" when framx does not answer.
export const request = (url, options) => fetch(url, options).catch((err) => {
  throw err instanceof TypeError ? new Error(tx("api.framxStopped")) : err;
});

export async function api(path, body, signal) {
  const r = await request(`/api/${path}`, body === undefined ? {} : {
    method: "POST", signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({
    error: r.status === 403
      ? tx("api.thisPageHasExpiredOpenFramx")
      : tx("api.framxAnswered", r.status),
  }));
  if (!r.ok || data.error) throw new Error(data.error || tx("api.framxAnswered", r.status));
  return data;
}

let toastTimer;
export function toast(text, error = false) {
  const t = $("toast");
  t.textContent = text;
  t.classList.toggle("error", error);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), error ? 7000 : 3500);
}

export const mins = (t) =>
  (t >= 3600 ? `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}` : `${Math.floor(t / 60)}`)
  + `:${String(Math.floor(t % 60)).padStart(2, "0")}`;
const fine = (digits) => (t) => {
  const n = Math.round(t * 10 ** digits);
  return `${mins(n / 10 ** digits)}.${String(n % 10 ** digits).padStart(digits, "0")}`;
};
export const clock = fine(1);
export const stamp = fine(3);
export const secs = (t) => tx("ui.secondsValue", (+t).toFixed(1));
export function languageName(tag) {
  if (tag === "und") return tx("ui.subtitles");
  try { return new Intl.DisplayNames([document.documentElement.lang], { type: "language" }).of(tag); } catch { return tag; }
}
export const plural = (n, word) => `${n} ${word}${n === 1 || language === "zh" ? "" : "s"}`;
export const shape = (size) => RATIO[size] || size || "source";

// Dates go with the page's language, in the user's own variety of it.
const locale = () => navigator.languages.find(x => x.startsWith(language)) || language;
export function when(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const hm = d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return tx("api.today", hm);
  if (new Date(now - 864e5).toDateString() === d.toDateString()) return tx("api.yesterday", hm);
  return d.toLocaleDateString(locale(), { month: "short", day: "numeric" });
}

export const go = (hash) => { location.hash = hash; };

export function topbar({ nav, crumb, actions = [] }) {
  const links = [
    ["#/", tx("ui.home"), "home"],
    ["#/remembers", tx("ui.memory"), "remembers"],
    ["#/settings", tx("ui.settings"), "settings"],
  ];
  $("top").replaceChildren(
    h("a", { class: "brand", href: "#/", "aria-label": tx("api.framxHome") }, icon("mark"), "framx"),
    crumb ? h("div", { class: "crumb" }, crumb) : h("nav", { class: "nav", "aria-label": tx("api.main") }, links.map(([href, text, id]) =>
      h("a", { href, "aria-current": nav === id ? "page" : null }, text))),
    h("div", { class: "actions" }, actions),
  );
}

export function loading(title, narrow = false) {
  const body = narrow
    ? h("div", { class: "section", "aria-busy": "true" }, [0, 1, 2, 3].map((i) => h("span", { class: `skeleton line${i % 2 ? " short" : ""}` })))
    : h("div", { class: "clips", "aria-busy": "true" }, [0, 1, 2].map(() => h("div", { class: "tile" }, h("div", { class: "thumb skeleton" }),
      h("span", { class: "skeleton line" }), h("span", { class: "skeleton line short" }))));
  $("view").replaceChildren(h("div", { class: `page${narrow ? " narrow" : ""}` }, h("div", { class: "page-head" }, h("h1", {}, title)), body));
}

export function md(text) {
  const out = [];
  let para = [];
  let list = null;
  const flush = () => { if (para.length) out.push(h("p", {}, inline(para.join(" ")))); para = []; };
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*(?:[-*]|(\d+)\.)\s+(.*)$/);
    if (item) {
      flush();
      if (!list || list.ordered !== !!item[1]) { list = { ordered: !!item[1], node: h(item[1] ? "ol" : "ul") }; out.push(list.node); }
      list.node.append(h("li", {}, inline(item[2])));
    } else if (!line.trim()) {
      flush();
      list = null;
    } else {
      list = null;
      para.push(line.trim());
    }
  }
  flush();
  return out;
}

function inline(t) {
  const out = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0;
  let m;
  while ((m = re.exec(t))) {
    if (m.index > last) out.push(t.slice(last, m.index));
    out.push(m[1] ? h("strong", {}, m[1]) : m[2] ? h("code", {}, m[2])
      : /^https?:\/\//.test(m[4]) ? h("a", { href: m[4], target: "_blank", rel: "noopener noreferrer" }, m[3]) : m[3]);
    last = m.index + m[0].length;
  }
  if (last < t.length) out.push(t.slice(last));
  return out;
}

// Floating word popover lifecycle.
let popClose = null;
export function setPopClose(fn) { popClose = fn; }
export function closePop() { if (popClose) popClose(); }
document.addEventListener("pointerdown", (e) => { if (popClose && !$("pop").contains(e.target)) closePop(); });
