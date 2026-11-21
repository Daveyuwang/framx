"use strict";
// The vidx app: one page, hash routes. #/ home, #/new, #/run/<id>, #/clip/<id>, #/remembers, #/settings.

const AGENTS = { claude: "Claude Code", codex: "Codex" };
const SHAPES = [["source", "Same as the source"], ["1920x1080", "Landscape 16:9"], ["1080x1920", "Vertical 9:16"],
                ["1080x1350", "Portrait 4:5"], ["1080x1080", "Square 1:1"]];
const RATIO = { "1920x1080": "16:9", "1080x1920": "9:16", "1080x1350": "4:5", "1080x1080": "1:1" };
const ACTIVE = ["starting", "indexing", "working"];
const ICONS = {
  plus: '<path d="M8 3v10M3 8h10"/>', check: '<path d="M3.5 8.5l3 3 6-7"/>', send: '<path d="M2.5 8h10M9 4l4 4-4 4"/>',
  folder: '<path d="M2 4.5h4l1.5 1.5H14v6.5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z"/>', stop: '<rect x="4.5" y="4.5" width="7" height="7" rx="1"/>',
  up: '<path d="M8 12V4M4.5 7.5 8 4l3.5 3.5"/>', down: '<path d="M8 4v8M4.5 8.5 8 12l3.5-3.5"/>', x: '<path d="M4 4l8 8M12 4l-8 8"/>',
  play: '<path d="M5 3.2v9.6l7.6-4.8z"/>', pause: '<path d="M4.5 3.5h2.5v9H4.5zM9 3.5h2.5v9H9z"/>', file: '<path d="M4 2h5l3 3v9H4z"/><path d="M9 2v3h3"/>',
  add: '<path d="M8 4v8M4 8h8"/>', music: '<path d="M6 12V4l6-1.5V10"/><circle cx="4.5" cy="12" r="1.5"/><circle cx="10.5" cy="10" r="1.5"/>',
  film: '<rect x="2.5" y="3" width="11" height="10" rx="1"/><path d="M5.5 3v10M10.5 3v10M2.5 8h11"/>', redo: '<path d="M12.5 6.5A5 5 0 1 0 13 10"/><path d="M13 3v3.5H9.5"/>',
};

const $ = (id) => document.getElementById(id);
function h(tag, props, ...kids) {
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
// Chinese and Japanese are written without spaces between words
const TIGHT = /[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]/;
const spaced = (a, b) => !(TIGHT.test(a.slice(-1)) || TIGHT.test(b.slice(0, 1)));
function joinWords(parts) {
  return parts.filter(Boolean).reduce((out, p) => out + (out && spaced(out, p) ? " " : "") + p, "");
}
function lead(text, n = 6) {  // the first few words of a text, or its first characters when it has no spaces
  return TIGHT.test(text) ? text.slice(0, n * 2) : text.split(" ").slice(0, n).join(" ");
}
// what a caption block can show: all of it, else its first word, else nothing; never a cut-off word
const ruler = document.createElement("canvas").getContext("2d");
function caption(text, room) {
  ruler.font = '500 10px "Inter", sans-serif';
  if (ruler.measureText(text).width <= room) return text;
  const first = lead(text, 1);
  return ruler.measureText(first).width <= room ? first : "";
}
function icon(name, label) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 16 16");
  s.setAttribute("class", "i");
  if (label) s.setAttribute("aria-label", label); else s.setAttribute("aria-hidden", "true");
  s.innerHTML = ICONS[name];
  return s;
}
async function api(path, body) {
  const r = await fetch(`/api/${path}`, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({ error: r.status === 403 ? "This page has expired: open vidx again with `vidx app`." : `vidx answered ${r.status}` }));
  if (!r.ok || data.error) throw new Error(data.error || `vidx answered ${r.status}`);
  return data;
}
let toastTimer;
function toast(text, error = false) {
  const t = $("toast");
  t.textContent = text;
  t.classList.toggle("error", error);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), error ? 7000 : 3500);
}
const clock = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}`;
const mins = (t) => (t >= 3600 ? `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}` : `${Math.floor(t / 60)}`) + `:${String(Math.floor(t % 60)).padStart(2, "0")}`;
const secs = (t) => `${(+t).toFixed(1)} s`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const shape = (size) => RATIO[size] || size || "source";
const KIND = { clip: "Video", freeze: "Held frame", image: "Picture", title: "Title card", color: "Colour" };
const TRANSITIONS = [["", "Cut"], ["fade", "Fade"], ["fadeblack", "Fade through black"], ["fadewhite", "Fade through white"],
  ["wipeleft", "Wipe"], ["slideleft", "Slide"], ["circleopen", "Circle"]];
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];
// a sound's level over time as a mirrored shape; env holds 20 peaks a second, 0 to 255
function wave(env, from, to) {
  const a = Math.max(0, Math.floor(from * 20)), b = Math.min(env.length, Math.ceil(to * 20)), n = Math.max(2, b - a);
  let top = "", bottom = "";
  for (let i = 0; i < n; i++) {
    const v = Math.max(1, Math.pow((env[a + i] || 0) / 255, 0.6) * 46);
    top += `${i ? "L" : "M"}${i} ${(50 - v).toFixed(1)}`;
    bottom = `L${i} ${(50 + v).toFixed(1)}` + bottom;
  }
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${n - 1} 100`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "wave");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<path d="${top}${bottom}Z"/>`;
  return svg;
}
function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return `Today ${hm}`;
  if (new Date(now - 864e5).toDateString() === d.toDateString()) return `Yesterday ${hm}`;
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}
const go = (hash) => { location.hash = hash; };

// the agents write a little Markdown: paragraphs, lists, **bold** and `code`; build it as elements, never as HTML
function md(text) {
  const out = [];
  let para = [], list = null;
  const flush = () => { if (para.length) out.push(h("p", {}, inline(para.join(" ")))); para = []; };
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*(?:[-*]|(\d+)\.)\s+(.*)$/);
    if (item) {
      flush();
      if (!list || list.ordered !== !!item[1]) { list = { ordered: !!item[1], node: h(item[1] ? "ol" : "ul") }; out.push(list.node); }
      list.node.append(h("li", {}, inline(item[2])));
    } else if (!line.trim()) { flush(); list = null; }
    else { list = null; para.push(line.trim()); }
  }
  flush();
  return out;
}
function inline(t) {
  const out = [], re = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0, m;
  while ((m = re.exec(t))) {
    if (m.index > last) out.push(t.slice(last, m.index));
    out.push(m[1] ? h("strong", {}, m[1]) : m[2] ? h("code", {}, m[2])
      : /^https?:\/\//.test(m[4]) ? h("a", { href: m[4], target: "_blank", rel: "noopener noreferrer" }, m[3]) : m[3]);
    last = m.index + m[0].length;
  }
  if (last < t.length) out.push(t.slice(last));
  return out;
}

// ---------- top bar and routing ----------
function topbar({ nav, crumb, actions = [] }) {
  const links = [["#/", "Home", "home"], ["#/remembers", "What vidx remembers", "remembers"], ["#/settings", "Settings", "settings"]];
  $("top").replaceChildren(
    h("a", { class: "brand", href: "#/", "aria-label": "vidx home" }, "vidx"),
    crumb ? h("div", { class: "crumb" }, crumb) :
      h("nav", { class: "nav", "aria-label": "Main" }, links.map(([href, text, id]) =>
        h("a", { href, "aria-current": nav === id ? "page" : null, "aria-label": id === "remembers" ? text : null }, id === "remembers"
          ? [h("span", { class: "long" }, text), h("span", { class: "short", "aria-hidden": "true" }, "Remembers")] : text))),
    h("div", { class: "actions" }, actions));
}

let cleanup = null;
async function route() {
  if (cleanup) { cleanup(); cleanup = null; }
  closePop();
  const [page = "", id] = location.hash.replace(/^#\/?/, "").split("/");
  const views = { "": home, new: brief, run: (x) => editor("run", x), clip: (x) => editor("clip", x), remembers, settings };
  const view = views[page] || home;
  $("view").replaceChildren();
  try {
    cleanup = (await view(id)) || null;
  } catch (err) {
    $("view").replaceChildren(h("div", { class: "page narrow" }, h("div", { class: "notice error" }, err.message),
      h("p", {}, h("a", { href: "#/" }, "Back to Home"))));
  }
}

// ---------- home ----------
function loading(title, narrow = false) {
  const body = narrow
    ? h("div", { class: "section", "aria-busy": "true" }, [0, 1, 2, 3].map((i) => h("span", { class: `skeleton line${i % 2 ? " short" : ""}` })))
    : h("div", { class: "clips", "aria-busy": "true" }, [0, 1, 2].map(() => h("div", { class: "tile" }, h("div", { class: "thumb skeleton" }),
      h("span", { class: "skeleton line" }), h("span", { class: "skeleton line short" }))));
  $("view").replaceChildren(h("div", { class: `page${narrow ? " narrow" : ""}` }, h("div", { class: "page-head" }, h("h1", {}, title)), body));
}

async function home() {
  topbar({ nav: "home", actions: [h("button", { class: "primary", "aria-label": "New clip", onclick: () => go("#/new") }, icon("plus"), h("span", { class: "label" }, "New clip"))] });
  loading("Clips");
  const d = await api("home");
  const ready = d.agents.filter((a) => a.ready);
  const working = d.runs.filter((r) => ACTIVE.includes(r.status));
  const page = h("div", { class: "page" });
  page.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Clips"),
    h("p", {}, "Say what the video is for, and Claude Code or Codex edits it: by what is said, to music, from one file or several."))));
  if (!ready.length) {
    page.append(h("div", { class: "notice warn" }, h("span", {},
      "No agent is ready. vidx drives Claude Code or Codex on your own subscription: install one and sign in, then check again in ",
      h("a", { href: "#/settings" }, "Settings"), ".")));
  }
  if (working.length) {
    page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Working now")),
      h("div", { class: "panel" }, working.map((r) => h("a", { class: "runline", href: `#/run/${r.id}` },
        h("span", { class: "spin" }), h("span", {}, `${AGENTS[r.agent]} is ${r.status === "indexing" ? "indexing" : "cutting"} `,
          h("b", {}, r.purpose || r.video.split("/").pop())))))));
  }
  if (!d.clips.length && !d.videos.length) {
    page.append(h("section", { class: "panel empty" }, h("h2", {}, "Make your first clip"),
      h("ol", {}, h("li", {}, "Choose a video on this Mac: a talk, a podcast, or footage without a word in it."),
        h("li", {}, "Say what the clip is for and how long it should be. Add music or more footage if you like."),
        h("li", {}, "Watch the agent build the edit, then change any word, clip or level before you render again.")),
      h("button", { class: "primary", onclick: () => go("#/new") }, icon("plus"), "New clip")));
    $("view").replaceChildren(page);
    return;
  }
  if (d.clips.length) {
    page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Recent clips"),
      h("span", { class: "muted" }, plural(d.clips.length, "clip"))),
      h("div", { class: "clips" }, d.clips.map((c) => h("a", { class: "tile", href: `#/clip/${c.id}` },
        h("div", { class: "thumb" }, h("img", { src: `/api/clips/${c.id}/thumb`, alt: "", loading: "lazy" })),
        h("b", {}, c.purpose || c.name),
        h("span", { class: "meta num" }, `${secs(c.duration)}, ${shape(c.size)}, ${when(c.time)}`),
        h("span", { class: "meta" }, `from ${c.source_name}`))))));
  }
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Videos"),
    h("span", { class: "muted" }, "what your clips are cut from")),
    d.videos.length ? h("div", { class: "rows" }, d.videos.map((v) => h("div", { class: "row" },
      h("img", { class: "thumb", src: `/api/videos/${v.id}/thumb`, alt: "", loading: "lazy" }),
      h("div", {}, h("b", {}, v.name), h("span", { class: "meta num" },
        `${mins(v.duration)}, ${v.size}, ${v.indexed ? (v.sentences ? `indexed, ${plural(v.sentences, "sentence")}` : "indexed by its shots") : "not indexed yet"}`)),
      h("button", { onclick: () => go(`#/new/${v.id}`) }, "Make a clip"))))
      : h("p", { class: "muted" }, "Videos you make clips from appear here.")));
  $("view").replaceChildren(page);
}

// ---------- brief ----------
async function brief(vid) {
  topbar({ crumb: [h("a", { href: "#/" }, "Home"), " / ", h("b", {}, "New clip")] });
  loading("New clip", true);
  const d = await api("home");
  const f = { video: vid || d.videos[0]?.id || null, want: "", purpose: "", length: 45, size: null, talk: true, music: null, more: [],
              agent: (d.agents.find((a) => a.id === d.settings.agent && a.ready) || d.agents.find((a) => a.ready) || {}).id || null };
  const purposes = [...new Set(d.clips.map((c) => c.purpose).filter(Boolean))];
  const videos = h("div", { class: "picker", role: "radiogroup", "aria-label": "Video" });
  const drawVideos = (list) => videos.replaceChildren(...list.map((v) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "video", value: v.id, checked: v.id === f.video, onchange: () => { f.video = v.id; check(); } }),
    h("img", { src: `/api/videos/${v.id}/thumb`, alt: "" }),
    h("span", {}, h("b", {}, v.name), h("span", { class: "meta num" }, `${mins(v.duration)}, ${v.size}${v.indexed ? "" : ", indexes first (about a minute per 8 to 10 minutes)"}`)))),
    ...(list.length ? [] : [h("p", { class: "muted small" }, "No videos yet. Choose a file to start.")]));
  drawVideos(d.videos);
  const choose = h("button", { type: "button", onclick: async () => {
    choose.disabled = true;
    try {
      const r = await api("pick", {});
      if (r.video) { const list = (await api("home")).videos; f.video = r.video.id; drawVideos(list); check(); }
    } catch (err) { toast(err.message, true); }
    choose.disabled = false;
  } }, icon("file"), "Choose a file…");

  // what the edit goes by, and optional music and more footage
  const wantLabel = h("span", { class: "field-label" }), wantBox = h("textarea", { oninput: (e) => { f.want = e.target.value; } });
  const kind = h("div", { class: "seg", role: "group", "aria-label": "Edit by" });
  const kindHint = h("span", { class: "hint" });
  const drawKind = () => {
    kind.replaceChildren(...[[true, "What is said"], [false, "The pictures"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(f.talk === v), onclick: () => { f.talk = v; drawKind(); } }, t)));
    kindHint.textContent = f.talk ? "The agent reads the transcript and cuts between the words."
      : "For footage without talk: the agent looks at the shots, and the video is not transcribed.";
    wantLabel.textContent = f.talk ? "What should the clip say?" : "What should the clip show?";
    wantBox.placeholder = f.talk ? "For example: the strongest case for fewer meetings, and the line about the slowest yes."
      : "For example: the best moments of the trip, cut on the beat, ending on the sunset.";
  };
  drawKind();
  const extras = h("div", { class: "filelist" });
  const fileRow = (file, what, drop) => h("div", { class: "filerow" }, icon(what === "Music" ? "music" : "film"),
    h("span", {}, h("b", {}, file.name), h("span", { class: "meta" }, what)),
    h("button", { type: "button", class: "quiet icon", "aria-label": `Remove ${file.name}`, onclick: drop }, icon("x")));
  const drawExtras = () => extras.replaceChildren(
    ...(f.music ? [fileRow(f.music, "Music", () => { f.music = null; drawExtras(); })] : []),
    ...f.more.map((m, i) => fileRow(m, "Footage", () => { f.more.splice(i, 1); drawExtras(); })));
  const picker = (what, label, take) => {
    const b = h("button", { type: "button", onclick: async () => {
      b.disabled = true;
      try { const r = await api("pick", { kind: what }); if (r.files.length) { take(r.files); drawExtras(); } } catch (err) { toast(err.message, true); }
      b.disabled = false;
    } }, icon(what === "music" ? "music" : "film"), label);
    return b;
  };
  const addMusic = picker("music", "Add music…", (files) => { f.music = files[0]; });
  const addMore = picker("more", "Add footage…", (files) => { f.more.push(...files.filter((x) => !f.more.some((m) => m.path === x.path))); });

  const lengthInput = h("input", { type: "number", min: 5, max: 600, step: 1, value: f.length, id: "len", oninput: (e) => { f.length = e.target.value; f.lengthTouched = true; drawChips(); } });
  const lengthHint = h("span", { class: "hint" });
  const chips = h("div", { class: "chips", role: "group", "aria-label": "Common lengths" });
  const drawChips = () => chips.replaceChildren(...[30, 45, 60, 90].map((n) => h("button", { type: "button", "aria-pressed": String(+f.length === n),
    onclick: () => { f.length = n; f.lengthTouched = true; lengthInput.value = n; drawChips(); } }, `${n} s`)));
  drawChips();
  const shapeHint = h("span", { class: "hint" });
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Shape" });
  const drawSeg = () => seg.replaceChildren(...[[null, "Your default"], ...SHAPES.map(([v, t]) => [v, v === "source" ? "Source" : RATIO[v]])]
    .map(([v, t]) => h("button", { type: "button", "aria-pressed": String(f.size === v), onclick: () => { f.size = v; drawSeg(); } }, t)));
  drawSeg();
  let hintTimer;
  const loadHint = () => {
    clearTimeout(hintTimer);
    hintTimer = setTimeout(async () => {
      const def = await api(`defaults?purpose=${encodeURIComponent(f.purpose)}`).catch(() => ({}));
      const at = def.group && def.group !== "every clip" ? `for ${def.group}` : "for this purpose";
      shapeHint.textContent = def.size ? `Your default ${at}: ${shape(def.size)}, kept from a review.`
        : `No shape kept ${at} yet, so your default is the source's shape.`;
      lengthHint.textContent = def.length ? `You usually keep about ${Math.round(def.length)} s ${at}.` : "";
      if (def.length && !f.lengthTouched) { f.length = Math.round(def.length); lengthInput.value = f.length; drawChips(); }
    }, 250);
  };
  loadHint();
  const agents = h("div", { class: "agents", role: "radiogroup", "aria-label": "Agent" }, d.agents.map((a) => h("label", { class: "agent" },
    h("input", { type: "radio", name: "agent", value: a.id, checked: a.id === f.agent, disabled: !a.ready, onchange: () => { f.agent = a.id; check(); } }),
    h("span", {}, h("b", {}, a.name), h("span", { class: "meta block" }, a.detail)))));
  const start = h("button", { class: "primary", type: "submit" }, "Make the clip");
  const why = h("span", { class: "hint" });
  function check() {
    const missing = !f.video ? "Choose a video." : !f.agent ? "No agent is ready: see Settings." : "";
    start.disabled = !!missing;
    why.textContent = missing;
  }
  check();
  const form = h("form", { class: "brief", onsubmit: async (e) => {
    e.preventDefault();
    start.disabled = true;
    try {
      const r = await api("runs", { video: f.video, want: f.want, purpose: f.purpose, length: f.length, size: f.size, agent: f.agent,
        talk: f.talk, music: f.music?.path || null, more: f.more.map((m) => m.path) });
      go(`#/run/${r.id}`);
    } catch (err) { toast(err.message, true); start.disabled = false; }
  } },
  h("div", { class: "field" }, h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Video"), choose), videos),
  h("div", { class: "field" }, h("span", { class: "field-label" }, "Edit by"), kind, kindHint),
  h("div", { class: "field" }, h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Music and more footage"),
    h("span", { class: "inline" }, addMusic, addMore)), extras,
    h("span", { class: "hint" }, "Optional. The agent measures the music's beat and level, and can cut to it or lay it under the voices.")),
  h("label", { class: "field" }, wantLabel, wantBox),
  h("label", { class: "field" }, h("span", { class: "field-label" }, "Who is it for, and where will it go?"),
    h("input", { type: "text", list: "purposes", placeholder: "LinkedIn reel for managers", autocomplete: "off",
      oninput: (e) => { f.purpose = e.target.value; loadHint(); } }),
    h("datalist", { id: "purposes" }, purposes.map((p) => h("option", { value: p }))),
    h("span", { class: "hint" }, "vidx keeps your preferences by purpose, so similar clips start from what you chose before.")),
  h("div", { class: "field" }, h("label", { class: "field-label", for: "len" }, "Length in seconds"), h("div", { class: "inline" }, lengthInput, chips), lengthHint),
  h("div", { class: "field" }, h("span", { class: "field-label" }, "Shape"), seg, shapeHint),
  h("div", { class: "field" }, h("span", { class: "field-label" }, "Agent"), agents,
    h("span", { class: "hint" }, "It runs on your own subscription and can use only vidx's tools.")),
  h("div", { class: "go" }, start, why));
  $("view").replaceChildren(h("div", { class: "page narrow" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "New clip"),
    h("p", {}, "The agent looks at the material, builds the edit and renders it. You change anything after."))), form));
}

// ---------- editor ----------
async function editor(kind, id) {
  const E = { kind, run: null, convo: [], steps: {}, status: null, progress: null, picks: null, stage: null, target: null,
              clip: null, clipId: kind === "clip" ? id : null, sentences: null, videoId: null, edit: null, dirty: false,
              busy: false, scriptTab: null, sideTab: "assistant", selected: null, check: null, changes: null, es: null,
              query: "", agent: null, plan: null, live: null };
  const el = {
    script: h("section", { class: "script", "aria-label": "Clips" }), stage: h("section", { class: "stage", "aria-label": "Preview" }),
    side: h("section", { class: "side", "aria-label": "Assistant and settings" }), timeline: h("section", { class: "timeline", "aria-label": "Timeline" }),
  };
  const mtabs = h("div", { class: "mtabs" });
  const shell = h("div", { class: "editor" }, el.script, el.stage, el.side, el.timeline, mtabs);
  $("view").replaceChildren(shell);
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const video = h("video", { preload: "metadata", playsinline: true });
  const source = h("video", { preload: "metadata", playsinline: true, muted: true, class: "source" });
  let raf = 0;
  const tick = () => { drawPlayhead(); drawTime(); follow(); raf = video.paused ? 0 : requestAnimationFrame(tick); };
  video.addEventListener("play", () => { if (!raf) raf = requestAnimationFrame(tick); drawTime(); });
  video.addEventListener("pause", tick);
  video.addEventListener("seeked", tick);
  video.addEventListener("loadedmetadata", tick);
  const onKey = (e) => {
    const tag = document.activeElement?.tagName;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) || !E.clip) return;
    if (e.key === " " && tag !== "BUTTON") { e.preventDefault(); video.paused ? video.play() : video.pause(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {  // a second, or a frame with Shift
      if (tag === "BUTTON" && !e.target.closest(".transport, .tracks")) return;
      e.preventDefault();
      video.currentTime = Math.max(0, video.currentTime + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 / 30 : 1));
    }
  };
  addEventListener("keydown", onKey);
  document.fonts.ready.then(() => { if (shell.isConnected) drawTimeline(); });  // caption widths need Inter loaded
  const onLeave = (e) => { if (E.dirty) e.preventDefault(); };
  addEventListener("beforeunload", onLeave);

  // loading
  if (kind === "run") {
    const run = await api(`runs/${id}`);
    E.run = run; E.agent = run.agent; E.videoId = run.video_id;
    for (const ev of run.events) apply(ev, false);
    if (E.clipId) await loadClip(E.clipId, false);
    listen(run.events.length);
  } else {
    await loadClip(id, false);
    const last = E.clip.runs[0];
    if (last) {
      const run = await api(`runs/${last.id}`);
      E.run = run; E.agent = run.agent;
      for (const ev of run.events) if (ev.kind !== "clip") apply(ev, false);
      if (ACTIVE.includes(run.status)) listen(run.events.length);
    }
  }
  if (E.videoId) loadTranscript();
  drawAll();

  function listen(from) {
    if (E.es) E.es.close();
    E.es = new EventSource(`/api/runs/${E.run.id}/events?from=${from - 1}`);
    E.es.onmessage = (m) => { apply(JSON.parse(m.data), true); };
  }

  function apply(ev, live) {
    switch (ev.kind) {
      case "status":
        E.status = ev.status;
        if (E.run) E.run.status = ev.status;
        break;
      case "progress":
        if (!E.progress) E.convo.push({ type: "index" });
        E.progress = ev;
        break;
      case "indexed":
        if (!E.progress) E.convo.push({ type: "index" });
        E.progress = { frac: 1, msg: ev.speech === false ? `${plural(ev.shots, "shot")}, not transcribed` : plural(ev.sentences, "sentence") };
        if (live) loadTranscript();
        break;
      case "user":
        E.convo.push({ type: "user", text: ev.text });
        break;
      case "agent":
        E.model = ev.model;
        break;
      case "say":
        E.convo.push({ type: "say", text: ev.text, error: ev.error });
        break;
      case "step": {
        const known = E.steps[ev.id];
        E.steps[ev.id] = { ...(known || {}), ...ev, began: known ? known.began : ev.t };
        if (!known) {
          const lastItem = E.convo[E.convo.length - 1];
          if (lastItem && lastItem.type === "steps") lastItem.ids.push(ev.id); else E.convo.push({ type: "steps", ids: [ev.id] });
        }
        if (ev.tool === "check_video" && ev.state === "done" && ev.text) E.check = { text: ev.text, by: E.agent };
        break;
      }
      case "cuts": {
        const before = E.picks || [];
        E.picks = ev.cuts; E.stage = ev.stage; E.live = "picks"; if (ev.target) E.target = ev.target;
        if (!live || E.clip || calm.matches) { E.shown = ev.cuts.length; break; }
        let same = 0;  // passages the new plan keeps stay lit; the rest light up one by one
        while (same < before.length && same < ev.cuts.length && Math.abs(before[same][0] - ev.cuts[same][0]) < 0.05
               && Math.abs(before[same][1] - ev.cuts[same][1]) < 0.05) same++;
        E.shown = Math.min(E.shown ?? 0, same);
        clearTimeout(E.revealTimer);
        E.revealTimer = setTimeout(reveal, 60);
        break;
      }
      case "plan":  // a timeline the agent asked render for: its clips grow on the timeline
        E.plan = ev; E.live = "plan";
        break;
      case "clip":
        E.clipId = ev.id;
        if (live) loadClip(ev.id, true);
        break;
      case "done":
        E.convo.push({ type: "done", ok: ev.ok, text: ev.text, secs: ev.secs });
        if (live && E.clipId) loadClip(E.clipId, true);
        if (live && ev.ok) toast(E.clipId ? "The clip is ready." : "The agent finished.");
        break;
    }
    if (live) { drawSide(); drawScript(); drawStage(); drawTimeline(); drawTop(); drawTabs(); }
  }

  // one passage of the newest plan at a time: its sentences light up, the transcript follows it, its clip grows
  // on the timeline and the length counts up
  function reveal() {
    if (!E.picks || E.clip || E.shown >= E.picks.length) return;
    const was = new Set(picked(shownPicks()).keys());
    E.shown += 1;
    const now = picked(shownPicks());
    const fresh = [...now.keys()].filter((i) => !was.has(i));
    E.flash = new Set(fresh);  // drawing the script consumes it
    drawScript(); drawStage(); drawTimeline();
    const first = Math.min(...fresh);
    if (Number.isFinite(first)) el.script.querySelector(`.sentence[data-i="${first}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    E.revealTimer = setTimeout(reveal, 420);
  }
  function shownPicks() { return E.picks ? E.picks.slice(0, E.shown ?? E.picks.length) : null; }

  async function loadClip(cid, draw = true) {
    try {
      const st = await api(`clips/${cid}`);
      E.clip = st; E.clipId = cid; E.videoId = st.source_id;
      resetEdit();
      if (!E.scriptTab || E.scriptTab === "source" && !E.dirty) E.scriptTab = "clip";
      video.src = `/api/clips/${cid}/video?v=${st.version}`;
      if (!E.sentences) loadTranscript();
      if (draw) drawAll();
    } catch (err) { toast(err.message, true); }
  }

  async function loadTranscript() {
    if (!E.videoId) return;
    try {
      const v = await api(`videos/${E.videoId}`);
      if (v.sentences) { E.sentences = v.sentences; E.source = v; drawScript(); drawTimeline(); }
      else if (v.indexed) { E.sentences = []; E.source = v; drawScript(); }
    } catch (err) { /* not in the library: the script tab still works */ }
  }

  function resetEdit() {
    const st = E.clip, last = st.clips[st.clips.length - 1], card = last && last.kind === "title" ? last : null;
    E.edit = { clips: st.clips.filter((c) => c !== card).map((c) => ({ ...c, removed: false })),
               audio: st.audio.map((a) => ({ ...a, removed: false })), overlays: st.overlays.map((o) => ({ ...o, removed: false })),
               card: card ? [...card.title] : [], cardI: card ? card.i : null, fixes: {}, set: { ...st.settings }, note: "" };
    if (st.source_size && (!E.edit.set.size || E.edit.set.size === st.source_size)) E.edit.set.size = "source";
    E.dirty = false;
  }
  function touch() { E.dirty = true; drawTop(); drawTimelineHead(); }

  // which sentences a list of cuts covers, numbered in clip order
  function picked(cuts) {
    const out = new Map();
    if (!cuts || !E.sentences) return out;
    cuts.forEach(([s, e], k) => {
      for (const x of E.sentences) {
        const overlap = Math.min(e, x.e) - Math.max(s, x.s);
        if (overlap > 0.5 * (x.e - x.s) && !out.has(x.i)) out.set(x.i, { k: k + 1, first: !([...out.values()].some((v) => v.k === k + 1)) });
      }
    });
    return out;
  }
  // the parts of the transcript's video that the clip plays
  function clipCuts() {
    return E.clip ? E.clip.clips.filter((c) => c.kind === "clip" && c.source_id === E.videoId && c.speed === 1).map((c) => [c.in, c.out]) : null;
  }
  function said(c) { return c.first !== null && c.first !== undefined; }

  // ----- drawing -----
  function drawAll() { drawTop(); drawScript(); drawStage(); drawSide(); drawTimeline(); drawTabs(); follow(); }
  function drawTabs() {
    const pane = E.pane || (E.clip ? "script" : "side");
    shell.dataset.pane = pane;
    const current = pane === "script" ? "script" : E.sideTab;
    mtabs.replaceChildren(tabs([["script", "Clips"], ["assistant", "Assistant"], ["clip", "Settings"], ["checks", "Checks"]], current, (v) => {
      if (v === "script") E.pane = "script"; else { E.pane = "side"; E.sideTab = v; drawSide(); }
      drawTabs();
    }, "Panels"));
  }

  function title() {
    const purpose = E.clip?.settings.purpose || E.run?.purpose;
    return purpose || E.clip?.name || (E.run ? E.run.video.split("/").pop() : "Clip");
  }
  function drawTop() {
    const working = E.run && ACTIVE.includes(E.run.status);
    const save = h("button", { class: "primary", disabled: !E.dirty || E.busy || !E.clip, onclick: saveEdit },
      E.busy ? h("span", { class: "spin" }) : null, E.busy ? "Rendering…" : "Save and render");
    topbar({ crumb: [h("a", { href: "#/" }, "Home"), " / ", h("b", {}, title()),
      E.clip ? ` from ${E.clip.source_name}` : E.run ? ` from ${E.run.video.split("/").pop()}` : ""],
    actions: [
      E.clip ? h("button", { "aria-label": "Show in Finder", onclick: () => api("reveal", { path: E.clip.output }).catch((err) => toast(err.message, true)) },
        icon("folder"), h("span", { class: "label" }, "Show in Finder")) : null,
      E.clip ? save : null] });
  }

  function tabs(list, current, onPick, label) {
    return h("div", { class: "tabs", role: "tablist", "aria-label": label }, list.map(([v, t]) => h("button", {
      role: "tab", "aria-selected": String(v === current), onclick: () => onPick(v) }, t)));
  }

  function keepScroll(pane, fill) {
    const old = el[pane].querySelector(".pane");
    const top = old ? old.scrollTop : 0;
    fill();
    const now = el[pane].querySelector(".pane");
    if (now) now.scrollTop = top;
  }

  function drawScript() {
    const tab = E.scriptTab || (E.clip ? "clip" : "source");
    E.nowWord = E.nowRow = null;
    keepScroll("script", () => {
      const pane = h("div", { class: "pane" });
      // a video edited by its pictures has no transcript to show
      const spoken = E.sentences ? E.sentences.length > 0 : E.run ? E.run.talk !== false : !!E.videoId;
      const list = [["clip", !E.clip || E.clip.clips.some((c) => c.words.length) ? "Clip script" : "Clips"], ...(spoken ? [["source", "Source transcript"]] : [])];
      el.script.replaceChildren(tabs(list, spoken ? tab : "clip", (v) => { E.scriptTab = v; drawScript(); }, "Clips view"), pane);
      if (tab === "source" && spoken) drawSource(pane); else drawClipScript(pane);
    });
    follow();
  }

  function drawSource(pane) {
    if (!E.sentences) {
      pane.append(h("div", { class: "status-line" }, E.progress && E.progress.frac < 1 ? h("span", { class: "spin" }) : null,
        E.progress && E.progress.frac < 1 ? "The transcript appears when indexing finishes." : "Loading the transcript…"));
      return;
    }
    const cuts = E.clip ? clipCuts() : shownPicks();
    const marks = picked(cuts);
    const q = E.query.trim().toLowerCase();
    const find = h("input", { type: "search", class: "find", placeholder: "Search what is said", value: E.query, "aria-label": "Search the transcript",
      oninput: (e) => { E.query = e.target.value; const pos = e.target.selectionStart; drawScript(); const n = el.script.querySelector(".find"); n.focus(); n.setSelectionRange(pos, pos); } });
    pane.append(find);
    const list = E.sentences.filter((x) => !q || x.text.toLowerCase().includes(q));
    if (!list.length) pane.append(h("p", { class: "muted small" }, "Nothing said matches. Try other words."));
    const rough = !E.clip && E.stage === "rough";
    for (const x of list.slice(0, 600)) {
      const m = marks.get(x.i);
      const row = h("div", { class: `sentence${m ? " in" : ""}${m && rough ? " rough" : ""}${E.flash?.has(x.i) && !calm.matches ? " flash" : ""}`, "data-i": x.i },
        h("span", { class: "t" }, mins(x.s)),
        h("span", {}, x.text),
        m && m.first ? h("span", { class: "k", title: `Passage ${m.k}` }, String(m.k))
          : E.clip && !m ? h("button", { class: "quiet add", title: "Add this sentence to the clip", "aria-label": `Add “${x.text.slice(0, 40)}” to the clip`,
            onclick: () => addSentence(x) }, icon("add")) : h("span"));
      pane.append(row);
    }
    E.flash = null;
  }

  function addSentence(x) {
    E.edit.clips.push({ i: null, kind: "clip", source: E.source.path, first: x.w0, last: x.w1, words: [], text: x.text, in: x.s, out: x.e,
                        d: x.e - x.s, speed: 1, removed: false });
    touch(); E.scriptTab = "clip"; drawScript(); toast("Added to the end of the clip. Save and render to hear it.");
  }

  function drawClipScript(pane) {
    if (!E.clip) {
      if (E.live === "plan" && E.plan) {  // a timeline in the making
        E.plan.clips.forEach((c, k) => pane.append(h("div", { class: `passage${E.plan.stage === "rough" ? " rough" : ""}` },
          h("span", { class: "k" }, String(k + 1)), h("div", {}, h("div", { class: "passage-head num" }, secs(c.d)),
            h("p", { class: "words" }, c.card ? `Title card: ${c.name}` : c.out ? `${c.name}, ${c.in.toFixed(2)} to ${c.out.toFixed(2)} s` : c.name)))));
        return;
      }
      const marks = shownPicks() || [];
      if (!marks.length) {
        pane.append(h("p", { class: "muted small" }, E.run && ACTIVE.includes(E.run.status)
          ? "Clips appear here as the agent picks them." : "No clips yet."));
        return;
      }
      marks.forEach(([s, e], k) => {
        const text = (E.sentences || []).filter((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s)).map((x) => x.text);
        const joined = joinWords(text);
        pane.append(h("div", { class: `passage${E.stage === "rough" ? " rough" : ""}` }, h("span", { class: "k" }, String(k + 1)),
          h("div", {}, h("div", { class: "passage-head num" }, `${mins(s)} in the talk, ${secs(e - s)}`), h("p", { class: "words" }, joined || "…"))));
      });
      return;
    }
    const list = E.edit.clips;
    list.forEach((c, i) => {
      const tools = h("span", { class: "tools" },
        h("button", { class: "quiet", disabled: c.t === undefined, title: "Play from here", onclick: () => { video.currentTime = c.t; video.play(); } }, icon("play"), "Play"),
        h("button", { class: "quiet icon", disabled: i === 0, "aria-label": "Move up", onclick: () => { swap(i, i - 1); } }, icon("up")),
        h("button", { class: "quiet icon", disabled: i === list.length - 1, "aria-label": "Move down", onclick: () => { swap(i, i + 1); } }, icon("down")),
        h("button", { class: "quiet", onclick: () => { c.removed = !c.removed; touch(); drawScript(); } }, c.removed ? "Restore" : "Remove"));
      let body;
      if (!said(c)) body = mediaBody(c);
      else {
        body = h("p", { class: "words" });
        if (!c.words.length) body.textContent = c.text;
        c.words.forEach((w, j) => {
          const inside = w.k >= c.first && w.k <= c.last;
          const fixed = E.edit.fixes[`${c.source}|${w.k}`]?.text;
          const b = h("button", { class: `w${inside ? " in" : ""}${fixed !== undefined || w.fixed ? " fixed" : ""}${w.unsure ? " unsure" : ""}`,
            type: "button", disabled: c.removed, title: w.unsure ? "The transcript was unsure of this word: listen to it" : null,
            "data-s": w.s, "data-e": w.e }, fixed ?? w.w);
          b.onclick = (e) => openPop(e.currentTarget, c, w);
          body.append(b, c.words[j + 1] && spaced(w.w, c.words[j + 1].w) ? " " : "");
        });
      }
      const at = c.t === undefined ? "new" : clock(c.t);
      pane.append(h("div", { class: `passage${c.removed ? " removed" : ""}${E.selected === i ? " selected" : ""}`, "data-k": i, "data-i": c.i ?? "" },
        h("span", { class: "k" }, String(i + 1)),
        h("div", {}, h("div", { class: "passage-head num" }, `${at}, ${secs(cutLength(c))}`, tools), body, clipOptions(c, i))));
    });
    if (E.edit.card.some((x) => x.trim())) {
      pane.append(h("div", { class: "passage" }, h("span", { class: "k card" }, icon("film")),
        h("div", {}, h("div", { class: "passage-head num" }, "End card"), h("p", { class: "words" }, E.edit.card.filter((x) => x.trim()).join(" / ")))));
    }
    pane.append(h("p", { class: "hint", style: { marginTop: "12px" } }, list.some(said)
      ? "Click a word to start or end its clip there, leave it out, or fix its spelling. Grey words sit just outside the cut."
      : "Change a clip's times or order, or take it out. For anything bigger, ask the agent."));
  }
  // a clip that is not speech: what it shows, and the times it plays
  function mediaBody(c) {
    const num = (value, label, set) => h("input", { type: "number", step: 0.1, min: 0, value: +(+value).toFixed(2), "aria-label": label, disabled: c.removed,
      oninput: (e) => { const v = parseFloat(e.target.value); if (Number.isFinite(v)) { set(v); touch(); } } });
    const name = c.kind === "title" ? c.title.join(" / ") : c.label.split(" [")[0];
    const times = c.kind === "clip"
      ? h("div", { class: "times" }, "From", num(c.in, `Start of ${name} in its file, seconds`, (v) => { c.in = v; }),
        "to", num(c.out, `End of ${name} in its file, seconds`, (v) => { c.out = v; }), "s", c.speed !== 1 ? `at ${c.speed}x` : "")
      : h("div", { class: "times" }, "Lasts", num(c.d, `Length of ${name}, seconds`, (v) => { c.d = c.newD = v; }), "s");
    return h("div", { class: "media-row" },
      c.t !== undefined ? h("img", { class: "shot", alt: "", loading: "lazy", src: `/api/clips/${E.clipId}/thumb?t=${(c.t + c.d / 2).toFixed(2)}&v=${E.clip.version}` }) : null,
      h("div", {}, h("b", {}, name), h("span", { class: "kind" }, `${KIND[c.kind]}${c.mute === false ? ", with its sound" : ""}`), times));
  }
  // how a clip comes in (a cut or a transition from the clip before) and how fast it plays
  function clipOptions(c, i) {
    if (c.removed || c.kind === "title") return null;
    const tr = c.transition || null;
    const type = h("select", { "aria-label": `How clip ${i + 1} comes in`, onchange: (e) => {
      c.transition = e.target.value ? { type: e.target.value, d: tr?.d || 0.5 } : null; c.trChanged = true; touch(); drawScript();
    } }, TRANSITIONS.map(([v, label]) => h("option", { value: v, selected: (tr?.type || "") === v }, label)));
    const d = tr ? h("label", { class: "num" }, h("input", { type: "number", min: 0.1, max: 3, step: 0.1, value: tr.d, "aria-label": `Length of the transition into clip ${i + 1}, seconds`,
      oninput: (e) => { const v = parseFloat(e.target.value); if (v > 0) { c.transition = { ...c.transition, d: v }; c.trChanged = true; touch(); } } }), "s") : null;
    const speed = c.kind === "clip" ? h("label", {}, "Speed", h("select", { "aria-label": `Speed of clip ${i + 1}`, onchange: (e) => {
      c.speed = +e.target.value; touch(); drawScript();
    } }, SPEEDS.map((v) => h("option", { value: v, selected: (c.speed || 1) === v }, `${v}x`)))) : null;
    return h("div", { class: "clip-opts" }, i > 0 ? h("label", {}, "In", type, d) : null, speed,
      said(c) && (c.speed || 1) !== 1 ? h("span", { class: "hint" }, "At another speed, this clip is edited by its times once rendered.") : null);
  }
  function swap(i, j) { const c = E.edit.clips; [c[i], c[j]] = [c[j], c[i]]; touch(); drawScript(); }
  function cutLength(c) {
    const w = (k) => c.words.find((x) => x.k === k);
    if (said(c) && w(c.first) && w(c.last)) return w(c.last).e - w(c.first).s + 0.3;
    return c.kind === "clip" ? (c.out - c.in) / (c.speed || 1) : c.d;
  }

  function openPop(anchor, c, w) {
    const pop = $("pop");
    closePop();
    anchor.classList.add("open");
    popClose = () => { pop.hidden = true; anchor.classList.remove("open"); popClose = null; };
    const done = () => { closePop(); touch(); drawScript(); };
    const act = (label, fn) => h("button", { type: "button", onclick: () => { fn(); done(); } }, label);
    const items = [];
    if (w.k <= c.last) items.push(act(w.k === c.first ? "Starts here already" : "Start the passage here", () => { c.first = w.k; }));
    if (w.k >= c.first) items.push(act(w.k === c.last ? "Ends here already" : "End the passage here", () => { c.last = w.k; }));
    if (w.k >= c.first && w.k <= c.last && c.first < c.last) {
      items.push(act("Leave this word out", () => {
        if (w.k === c.first) c.first += 1;
        else if (w.k === c.last) c.last -= 1;
        else { E.edit.clips.splice(E.edit.clips.indexOf(c) + 1, 0, { ...c, first: w.k + 1, t: undefined }); c.last = w.k - 1; }
      }));
    }
    const key = `${c.source}|${w.k}`;
    const input = h("input", { type: "text", value: E.edit.fixes[key]?.text ?? w.w, "aria-label": `Correct the spelling of ${w.w}` });
    const form = h("form", { onsubmit: (e) => {
      e.preventDefault();
      const v = input.value.trim();
      if (v && v !== w.w) E.edit.fixes[key] = { source: c.source, k: w.k, text: v }; else delete E.edit.fixes[key];
      done();
    } }, input, h("button", { type: "submit" }, "Fix"));
    pop.replaceChildren(...items, form);
    pop.hidden = false;
    const r = anchor.getBoundingClientRect(), p = pop.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - p.width - 8))}px`;
    pop.style.top = `${r.bottom + 6 + p.height > innerHeight ? r.top - p.height - 6 : r.bottom + 6}px`;
    pop.querySelector("button")?.focus();
    pop.onkeydown = (e) => { if (e.key === "Escape") { closePop(); anchor.focus(); } };
  }

  function drawStage() {
    if (E.clip) {
      if (!el.stage.contains(video)) {
        const play = h("button", { class: "play", "aria-label": "Play", onclick: () => (video.paused ? video.play() : video.pause()) }, icon("play"));
        el.stage.replaceChildren(h("div", { class: "screen" }, video),
          h("div", { class: "transport" }, h("span", { class: "num", id: "now" }, "0:00.0"), play, h("span", { class: "num", id: "total" }, "")));
        video.onclick = () => (video.paused ? video.play() : video.pause());
      }
      drawTime();
      return;
    }
    const working = E.run && ACTIVE.includes(E.run.status);
    const name = AGENTS[E.agent] || "The agent";
    const box = h("div", { class: "working" });
    if (E.run?.status === "indexing" || (working && E.progress && E.progress.frac < 1)) {
      const p = E.progress || { frac: 0, msg: "starting" };
      box.append(h("h2", {}, "Indexing the video"), h("div", { class: "meter", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100,
        "aria-valuenow": Math.round(p.frac * 100) }, h("i", { style: { width: `${Math.round(p.frac * 100)}%` } })),
      h("p", { class: "num" }, `${Math.round(p.frac * 100)}%, ${p.msg}`),
      h("p", { class: "small" }, E.run?.talk === false ? "Finding the shots takes a few seconds per minute of video."
        : "Transcription runs on this Mac, about a minute per 8 to 10 minutes of video. It happens once per video."));
    } else if (working) {
      const running = Object.values(E.steps).filter((s) => s.state === "running").pop();
      const doing = running ? running.doing || running.label
        : `${name} is ${E.picks || E.plan ? "building the edit" : E.run?.talk === false ? "looking over the footage" : "reading the transcript"}`;
      const lit = shownPicks();
      if (lit?.length && E.videoId && E.live === "picks") {  // show the video where the newest lit passage starts
        const [s] = lit[lit.length - 1];
        if (!source.src) source.src = `/api/videos/${E.videoId}/file`;
        const seek = () => { source.currentTime = s + 0.05; };
        if (source.readyState >= 1) seek(); else source.onloadedmetadata = seek;
        el.stage.replaceChildren(h("div", { class: "screen" }, source,
          h("span", { class: "label num" }, `Source at ${mins(s)}, passage ${lit.length}`),
          h("div", { class: "over" }, h("div", { class: "status-line chip" }, h("span", { class: "spin" }), doing))));
        return;
      }
      box.append(h("span", { class: "spin" }), h("h2", {}, doing),
        h("p", { class: "small" }, E.run?.talk === false || E.live === "plan" ? "Clips appear on the timeline as it builds the edit."
          : "Picked passages light up in the source transcript as it goes."));
    } else if (E.run?.status === "failed" || E.run?.status === "stopped") {
      const last = [...E.convo].reverse().find((x) => x.type === "done");
      box.append(h("h2", {}, E.run.status === "stopped" ? "This run stopped when vidx closed" : "The agent stopped"),
        h("p", {}, last?.text || "No clip was made."), h("button", { onclick: retry }, icon("redo"), "Start again"));
    } else if (E.run?.status === "cancelled") {
      box.append(h("h2", {}, "Cancelled"), h("p", {}, "No clip was made."), h("button", { onclick: retry }, icon("redo"), "Start again"));
    } else {
      box.append(h("span", { class: "spin" }), h("p", {}, "Loading…"));
    }
    el.stage.replaceChildren(h("div", { class: "screen" }, box));
  }
  function drawTime() {
    const now = $("now"), total = $("total");
    if (!now) return;
    now.textContent = clock(video.currentTime || 0);
    total.textContent = clock(video.duration || E.clip?.duration || 0);
    const btn = el.stage.querySelector(".play");
    btn.replaceChildren(icon(video.paused ? "play" : "pause"));
    btn.setAttribute("aria-label", video.paused ? "Play" : "Pause");
    if (E.clip) {
      const t = video.currentTime;
      const now = [...E.clip.clips].reverse().find((c) => t >= c.t && t < c.t + c.d);
      el.timeline.querySelectorAll(".clip.v").forEach((b) => b.classList.toggle("selected", !!now && +b.dataset.k === now.i && !video.paused));
    }
  }

  function drawSide() {
    const tab = E.sideTab;
    keepScroll("side", () => {
      const pane = h("div", { class: "pane" });
      el.side.replaceChildren(tabs([["assistant", "Assistant"], ["clip", "Settings"], ["checks", "Checks"]], tab, (v) => { E.sideTab = v; drawSide(); drawTabs(); }, "Panels"), pane);
      if (tab === "assistant") { drawConvo(pane); el.side.append(askBox()); pane.scrollTop = pane.scrollHeight; }
      else if (tab === "clip") drawSettings(pane);
      else drawChecks(pane);
    });
    if (tab === "assistant") { const p = el.side.querySelector(".pane"); p.scrollTop = p.scrollHeight; }
  }

  function drawConvo(pane) {
    const name = AGENTS[E.agent] || "Agent";
    const box = h("div", { class: "convo" });
    if (!E.run) {
      box.append(h("p", { class: "muted small" }, "Ask Claude Code or Codex to change this clip, for example “end on the applause”, “cut it to the beat” or “make it 30 seconds”."));
    }
    for (const item of E.convo) {
      if (item.type === "index") {
        const p = E.progress;
        box.append(h("div", { class: "msg" }, h("div", { class: "who" }, "vidx"), h("div", { class: "steps" },
          h("div", { class: "step" }, p.frac < 1 ? h("span", { class: "spin" }) : h("span", { class: "mark done" }, icon("check")),
            h("span", {}, h("span", { class: "what" }, p.frac < 1 ? "Indexing the video" : "Indexed the video"),
              h("span", { class: "detail num" }, p.frac < 1 ? `${Math.round(p.frac * 100)}%, ${p.msg}` : p.msg)), h("span")))));
      } else if (item.type === "user") box.append(h("div", { class: "msg me" }, h("div", { class: "who" }, "You"), h("p", {}, item.text)));
      else if (item.type === "say") box.append(h("div", { class: `msg${item.error ? " err" : ""}` }, h("div", { class: "who" }, name), md(item.text)));
      else if (item.type === "steps") {
        box.append(h("div", { class: "msg" }, h("div", { class: "who" }, name), h("div", { class: "steps" }, item.ids.map((sid) => {
          const s = E.steps[sid];
          const mark = s.state === "running" ? h("span", { class: "spin" }) : h("span", { class: `mark ${s.state}` }, s.state === "done" ? icon("check") : null);
          const took = s.t - s.began;
          return h("div", { class: "step" }, mark, h("span", {}, h("span", { class: "what" }, (s.state === "running" && s.doing) || s.label || s.tool),
            s.detail ? h("span", { class: "detail" }, s.detail) : null), h("time", {}, s.state !== "running" && took >= 0.5 ? secs(took) : ""));
        }))));
      } else if (item.type === "done") {
        box.append(h("div", { class: `status-line${item.ok ? "" : ""}` }, item.ok ? h("span", { class: "dot ok" }) : h("span", { class: "dot bad" }),
          item.ok ? `Finished in ${mins(item.secs || 0)}${E.model || E.run?.model ? ` on ${E.model || E.run.model}` : ""}`
            : (item.text === "Cancelled." ? "Cancelled" : `Stopped: ${item.text}`)));
      }
    }
    pane.append(box);
  }

  function askBox() {
    const working = E.run && ACTIVE.includes(E.run.status);
    if (working) {
      const what = E.run.status === "indexing" || E.run.status === "starting" ? "vidx is indexing the video" : `${AGENTS[E.agent]} is working`;
      return h("div", { class: "pane-foot" }, h("div", { class: "ask-row" }, h("span", { class: "status-line" }, h("span", { class: "spin" }),
        what), h("button", { class: "quiet", onclick: cancel }, icon("stop"), "Cancel")));
    }
    if (!E.clip) return h("div");
    const text = h("textarea", { placeholder: "Ask for changes…", "aria-label": "Ask the agent for changes", rows: 2,
      onkeydown: (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); } });
    const agentSel = E.run ? null : h("div", { class: "seg", role: "group", "aria-label": "Agent" }, Object.entries(AGENTS).map(([k, v]) =>
      h("button", { type: "button", "aria-pressed": String((E.agent || "claude") === k), onclick: () => { E.agent = k; drawSide(); } }, v)));
    const btn = h("button", { class: "primary small", onclick: send }, icon("send"), "Send");
    async function send() {
      const t = text.value.trim();
      if (!t) { text.focus(); return; }
      if (E.dirty && !confirm("You have changes you have not rendered. The agent works on the rendered clip; send anyway?")) return;
      btn.disabled = true;
      try {
        const r = await api(`clips/${E.clipId}/ask`, { text: t, agent: E.agent || "claude" });
        if (!E.run || r.id !== E.run.id) { go(`#/run/${r.id}`); return; }
        const run = await api(`runs/${r.id}`);
        E.run = run; E.convo = []; E.steps = {};
        for (const ev of run.events) apply(ev, false);
        listen(run.events.length); drawAll();
      } catch (err) { toast(err.message, true); btn.disabled = false; }
    }
    const st = E.clip.settings, open = () => { E.sideTab = "clip"; E.pane = "side"; drawSide(); drawTabs(); };
    const prop = (label, value) => h("button", { class: "prop", type: "button", onclick: open, title: "Change it in Settings" }, h("span", {}, label), h("b", { class: "num" }, value));
    const music = E.clip.audio.find((a) => a.role === "music");
    return h("div", { class: "pane-foot ask" }, text, h("div", { class: "ask-row" }, agentSel || h("span", { class: "hint" }, `${AGENTS[E.agent]} renders to the same file.`), btn),
      h("div", { class: "grid2" }, prop("Shape", shape(st.size)), prop("Captions", st.captions ? "On" : "Off"),
        prop("Length", secs(E.clip.duration)), music ? prop("Music", music.under !== null ? `${music.under} dB under` : music.name)
          : prop("End card", E.edit.card[0] || "None")));
  }

  function drawSettings(pane) {
    if (!E.clip) { pane.append(h("p", { class: "muted small" }, "Settings appear when the clip is rendered.")); return; }
    const set = E.edit.set, st = E.clip;
    const speech = st.clips.some((c) => c.words.length);
    const pictured = st.clips.find((c) => ["clip", "freeze", "image"].includes(c.kind));
    const shapeSel = h("select", { "aria-label": "Shape", onchange: (e) => { set.size = e.target.value; touch(); drawSide(); } },
      SHAPES.filter(([v]) => (v === "source" ? st.source_size : v !== st.source_size)).map(([v, t]) =>
        h("option", { value: v, selected: v === set.size }, v === "source" ? `${t}, ${st.source_size}` : `${t}, ${v}`)));
    const reshaped = set.size !== "source" && set.size !== st.source_size;
    const fit = h("div", { class: "seg", role: "group", "aria-label": "Fill" }, [["crop", "Crop"], ["pad", "Bars"], ["blur", "Blur"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(set.fit === v), onclick: () => { set.fit = v; touch(); drawSide(); } }, t)));
    const at = pictured ? (pictured.kind === "clip" ? (pictured.in + pictured.out) / 2 : pictured.at || 0) : 0;
    const frame = pictured && h("div", { class: "focus-frame", title: "Click what the crop should keep", onclick: (e) => {
      const r = e.currentTarget.getBoundingClientRect();
      set.focus = [+((e.clientX - r.left) / r.width).toFixed(3), +((e.clientY - r.top) / r.height).toFixed(3)];
      touch(); drawWindow(frame);
    } }, h("img", { alt: "A picture from the source; the outlined part stays in the crop", onload: () => drawWindow(frame),
      src: `/api/clips/${E.clipId}/frame?i=${pictured.i}&t=${at.toFixed(2)}` }), h("div", { class: "window" }));
    while (E.edit.card.length < 3) E.edit.card.push("");
    pane.append(h("div", { class: "form" },
      h("p", { class: "hint" }, st.reviews ? `${plural(st.reviews, "saved review")} so far.` : "Not reviewed yet. Changes here render to the same file."),
      h("h3", {}, "Picture"),
      h("label", { class: "row2" }, h("span", {}, "Shape"), shapeSel),
      reshaped ? h("div", { class: "row2" }, h("span", {}, "Fill"), fit) : null,
      reshaped && set.fit === "crop" ? h("label", { class: "row2" }, h("span", {}, "Follow"), h("span", {}, h("input", { type: "checkbox",
        checked: set.focus === "follow", onchange: (e) => { set.focus = e.target.checked ? "follow" : [0.5, 0.5]; touch(); drawSide(); } }),
        " Move the crop with the people in the picture")) : null,
      reshaped && set.fit === "crop" && frame && set.focus !== "follow" ? h("div", { class: "row2" }, h("span", {}, "Keep in frame"), frame) : null,
      speech ? h("label", { class: "row2" }, h("span", {}, "Captions"), h("span", {}, h("input", { type: "checkbox", checked: !!set.captions,
        onchange: (e) => { set.captions = e.target.checked; touch(); drawSide(); } }), " Burn in captions")) : null,
      speech && set.captions ? h("div", { class: "row2" }, h("span", {}, "Caption look"), h("div", { class: "seg", role: "group", "aria-label": "Caption size" },
        [["small", 0.04], ["medium", null], ["large", 0.065]].map(([t, v]) => h("button", { type: "button",
          "aria-pressed": String((set.caption_style?.size ?? null) === v),
          onclick: () => { set.caption_style = { ...(set.caption_style || {}), size: v }; touch(); drawSide(); } }, t[0].toUpperCase() + t.slice(1))),
        h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!set.caption_style?.background,
          onchange: (e) => { set.caption_style = { ...(set.caption_style || {}), background: e.target.checked ? "#000000AA" : null }; touch(); } }), " On a box"))) : null,
      h("div", { class: "row2" }, h("span", {}, "End card"), h("div", { class: "form", style: { gap: "6px" } }, E.edit.card.map((v, i) =>
        h("input", { type: "text", value: v, "aria-label": `End card line ${i + 1}`, placeholder: i === 0 ? "Title, such as the speaker's name" : "Another line (optional)",
          oninput: (e) => { E.edit.card[i] = e.target.value; touch(); } })))),
      st.simple ? h("label", { class: "row2" }, h("span", {}, "Length"), h("input", { type: "number", min: 1, step: 0.5, value: set.length ?? "",
        placeholder: "Keep the cuts as they are", oninput: (e) => { set.length = e.target.value === "" ? null : Number(e.target.value); touch(); } })) : null,
      soundForm(speech), textForm(),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Note for next time"),
        h("textarea", { placeholder: "What should later edits do differently? For example: keep the laughs.", value: E.edit.note,
          oninput: (e) => { E.edit.note = e.target.value; touch(); } }))));
    if (E.changes) pane.append(drawChanges(E.changes));
  }
  function slider(value, min, max, set, say, label) {
    const out = h("output", { class: "num" }, say(value));
    return h("div", { class: "range" }, h("input", { type: "range", min, max, step: 1, value, "aria-label": label,
      oninput: (e) => { const v = +e.target.value; set(v); out.textContent = say(v); touch(); } }), out);
  }
  // music and other sound: how loud each track is, and how it ends
  function soundForm(speech) {
    const st = E.clip;
    const rows = E.edit.audio.map((a) => {
      const under = a.under !== null && a.under !== undefined;
      return h("div", { class: `sound${a.removed ? " removed" : ""}` },
        h("div", { class: "sound-head" }, icon("music"), h("b", { title: a.name }, a.name),
          h("span", { class: "meta num" }, a.tempo ? `${Math.round(a.tempo)} BPM` : a.role === "music" ? "" : a.role),
          h("button", { class: "quiet small", type: "button", onclick: () => { a.removed = !a.removed; touch(); drawSide(); } }, a.removed ? "Restore" : "Remove")),
        a.removed ? null : [
          under ? slider(a.under, 0, 40, (v) => { a.under = v; }, (v) => `${v} dB under the voices`, `How far ${a.name} sits under the voices`)
            : slider(a.gain, -30, 12, (v) => { a.gain = v; }, (v) => `${v > 0 ? "+" : ""}${v} dB`, `Level of ${a.name}`),
          under ? h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!a.duck,
            onchange: (e) => { a.duck = e.target.checked ? 12 : 0; touch(); } }), " Come up between the voices") : null,
          h("label", { class: "check num" }, "Fade out over", h("input", { type: "number", min: 0, max: 30, step: 0.5, value: a.fade_out, "aria-label": `Fade out of ${a.name}, seconds`,
            oninput: (e) => { a.fade_out = +e.target.value || 0; touch(); } }), "s")]);
    });
    const add = h("button", { type: "button", onclick: async () => {
      add.disabled = true;
      try {
        const r = await api("pick", { kind: "music" });
        for (const f of r.files) E.edit.audio.push({ i: null, name: f.name, source: f.path, role: "music", under: speech ? 18 : null, gain: 0, duck: 0, fade_out: 1.5, removed: false });
        if (r.files.length) touch();
      } catch (err) { toast(err.message, true); }
      drawSide();
    } }, icon("music"), "Add music…");
    const level = st.sound.loudness !== null && st.sound.loudness !== undefined
      ? h("p", { class: "hint num" }, `The whole clip plays at ${st.sound.loudness.toFixed(1)} LUFS, peaks ${st.sound.peak.toFixed(1)} dBFS.`) : null;
    return [h("h3", {}, "Sound"), ...rows, h("div", {}, add), level];
  }
  function textForm() {
    const time = (o, key, label) => h("input", { type: "number", min: 0, step: 0.1, value: +(+o[key]).toFixed(2), "aria-label": label,
      oninput: (e) => { const v = parseFloat(e.target.value); if (Number.isFinite(v) && v >= 0) { o[key] = v; touch(); } } });
    const rows = E.edit.overlays.filter((o) => o.kind === "text").map((o, k) => h("div", { class: `sound${o.removed ? " removed" : ""}` },
      h("div", { class: "sound-head" }, h("span", { class: "meta num" }, o.i === null ? "New text" : `${clock(o.start)} to ${clock(o.end)}`),
        h("button", { class: "quiet small", type: "button", onclick: () => {
          if (o.i === null) E.edit.overlays.splice(E.edit.overlays.indexOf(o), 1); else o.removed = !o.removed;
          touch(); drawSide();
        } }, o.removed ? "Restore" : "Remove")),
      o.removed ? null : h("input", { type: "text", value: o.text, placeholder: "What the text says", "aria-label": `Text on screen ${k + 1}`,
        oninput: (e) => { o.text = e.target.value; touch(); } }),
      o.removed ? null : h("div", { class: "times" }, "From", time(o, "start", `Start of text ${k + 1}, seconds`), "to",
        time(o, "end", `End of text ${k + 1}, seconds`), "s, at the",
        h("select", { "aria-label": `Where text ${k + 1} sits`, onchange: (e) => { o.position = e.target.value; touch(); } },
          [["top", "top"], ["center", "middle"], ["bottom", "bottom"]].map(([v, label]) =>
            h("option", { value: v, selected: (Array.isArray(o.position) ? "" : o.position) === v }, label))))));
    const add = h("button", { type: "button", onclick: () => {
      const t = Math.round((video.currentTime || 0) * 10) / 10;
      E.edit.overlays.push({ i: null, kind: "text", text: "", start: t, end: Math.round(Math.min(E.clip.duration, t + 3) * 10) / 10, position: "top", removed: false });
      touch(); drawSide();
      [...document.querySelectorAll('input[placeholder="What the text says"]')].pop()?.focus();
    } }, icon("plus"), "Add text at the playhead");
    return [h("h3", {}, "Text on screen"), ...rows, h("div", {}, add)];
  }
  function drawWindow(frame) {
    const set = E.edit.set, st = E.clip, win = frame.querySelector(".window");
    if (!win || set.size === "source" || !st.source_size) return;
    const [sw, sh] = st.source_size.split("x").map(Number), [tw, th] = set.size.split("x").map(Number);
    const [fx, fy] = Array.isArray(set.focus) ? set.focus : [0.5, 0.5], a = sw / sh, b = tw / th;  // "follow" has no one window
    let w = 1, hh = 1;
    if (b < a) w = b / a; else hh = a / b;
    const left = Math.min(Math.max(fx - w / 2, 0), 1 - w), top = Math.min(Math.max(fy - hh / 2, 0), 1 - hh);
    Object.assign(win.style, { left: `${left * 100}%`, top: `${top * 100}%`, width: `${w * 100}%`, height: `${hh * 100}%` });
  }

  function drawChanges(r) {
    const c = r.cost, props = r.proposals.filter((p) => p.kind !== "ask"), ask = r.proposals.find((p) => p.kind === "ask");
    const boxes = props.map(() => h("input", { type: "checkbox", checked: true }));
    const keepList = h("div", { class: "keep" }, props.map((p, i) => h("label", {}, boxes[i], h("span", {}, p.label))));
    const keepBtn = h("button", { onclick: async () => {
      try {
        const k = await api("keep", { items: props.filter((_, i) => boxes[i].checked) });
        r.kept = k.kept.length; r.proposals = r.proposals.filter((p) => p.kind === "ask"); drawSide();
        toast(k.kept.length ? `Kept ${plural(k.kept.length, "preference")} for next time.` : "Nothing new to keep.");
      } catch (err) { toast(err.message, true); }
    } }, "Keep selected");
    return h("div", { class: "changes panel card-pad", style: { marginTop: "16px" } }, h("h3", {}, "What changed"),
      r.changes.length ? h("ul", {}, r.changes.map((t) => h("li", {}, t))) : h("p", { class: "muted" }, "Nothing changed."),
      h("p", { class: "muted small num" }, `Edit cost ${c.total}: ${plural(c.words, "word")} of speech, ${plural(c.settings, "setting")}, ${plural(c.spellings, "caption word")}${c.clips ? `, ${plural(c.clips, "clip or text change")}` : ""}.`),
      r.problems.length ? h("ul", { class: "report" }, r.problems.map((t) => h("li", { style: { color: "var(--red)" } }, t))) : null,
      props.length ? [h("h3", {}, "Remember for next time?"), keepList, keepBtn] : null,
      ask ? drawAsk(r, ask) : null,
      r.answered ? h("p", { class: "small" }, `Kept for ${r.answered.group}: ${[r.answered.text && `“${r.answered.text}”`, r.answered.seconds && `about ${r.answered.seconds} s`].filter(Boolean).join(", ")}`) : null,
      r.kept !== undefined || r.answered ? h("p", { class: "small" }, h("a", { href: "#/remembers" }, "See what vidx remembers")) : null);
  }
  function drawAsk(r, q) {
    // vidx cannot tell from a few reviews what the user wants kept, or how long; one answer from them settles it
    let picked = null;
    const ready = () => { send.disabled = !(text?.value.trim() || +secs?.value > 0); };
    const text = q.content ? h("textarea", { rows: 2, placeholder: "For example: keep the main argument in order and end on the conclusion; cut the jokes.",
      "aria-label": q.label, oninput: ready }) : null;
    const secs = q.length ? h("input", { type: "number", min: 1, step: 1, placeholder: q.kept ? String(Math.round(q.kept)) : "", oninput: ready,
      "aria-label": `Length of ${q.group}, seconds` }) : null;
    const send = h("button", { disabled: true, onclick: async () => {
      send.disabled = true;
      const said = { text: text?.value.trim() || "", seconds: +secs?.value > 0 ? +secs.value : null };
      try {
        await api("answer", { ...said, purpose: q.purpose, edit: r.edit, replaces: picked ? [picked] : [] });
        r.answered = { ...said, group: q.group }; r.proposals = r.proposals.filter((p) => p !== q); drawSide();
        toast("Kept. Later clips for this purpose follow it.");
      } catch (err) { toast(err.message, true); send.disabled = false; }
    } }, "Remember this");
    const guesses = q.guesses.length ? h("div", { class: "guesses" }, h("p", { class: "hint" }, "The agent's reading of your changes so far:"),
      q.guesses.map((g) => h("button", { type: "button", class: "quiet small guess", onclick: () => {
        picked = g.id; text.value = g.text; ready(); text.focus();
      } }, g.text))) : null;
    const length = secs ? h("label", { class: "check num" }, q.content ? "Length: about" : "About", secs, "seconds") : null;
    ready();
    return h("div", { class: "ask" }, h("h3", {}, q.label),
      h("p", { class: "hint" }, q.content
        ? "One answer in your words teaches vidx more than many edits. Later clips for this purpose follow it."
        : "vidx learns the length from the clips you keep, and you may keep one that is near enough. Saying it keeps later clips to the length you want."),
      q.kept ? h("p", { class: "hint num" }, `Your kept clips run about ${Math.round(q.kept)} s.`) : null,
      guesses, text, length, h("div", {}, send));
  }
  function drawChecks(pane) {
    if (!E.clip) { pane.append(h("p", { class: "muted small" }, "The checks run on the rendered clip.")); return; }
    const btn = h("button", { onclick: async () => {
      btn.disabled = true; btn.replaceChildren(h("span", { class: "spin" }), "Checking…");
      try { E.check = { text: (await api(`clips/${E.clipId}/check`, {})).report, by: "vidx" }; } catch (err) { toast(err.message, true); }
      drawSide();
    } }, E.check ? "Check again" : "Check the clip");
    pane.append(h("div", { class: "form" }, h("p", { class: "muted small" }, E.clip.cues.length
      ? "Reads the burned-in captions and compares them with what is said, then measures the sound: loudness, peaks, silences and cuts against the beat. About a minute per minute of video."
      : "Measures the sound: loudness, peaks, silences and how the cuts sit on the beat of the music."), btn));
    if (E.check) {
      const lines = E.check.text.split("\n");
      pane.append(h("div", { class: "form", style: { marginTop: "14px" } }, h("h3", {}, E.check.by === "vidx" ? "Latest check" : `Checked by ${AGENTS[E.check.by] || "the agent"}`),
        h("ul", { class: "report" }, lines.map((l) => h("li", {}, l.replace(/^- /, ""))))));
    }
  }

  // ----- timeline -----
  function drawTimeline() {
    const st = E.clip;
    const rows = [], lane = (name, title, slim) => { const l = h("div", { class: "lane" }); rows.push(h("div", { class: `track${slim ? " slim" : ""}`, title }, h("b", {}, name), l)); return l; };
    const V = lane("V1", "Video");
    const segs = [];
    let total = 0, rough = false;
    if (st) {
      for (const c of st.clips) {
        const words = lead(joinWords(c.words.filter((w) => w.k >= c.first && w.k <= c.last).slice(0, 12).map((w) => w.w)));
        segs.push({ k: c.i, t: c.t, d: c.d, card: c.kind === "title", fade: c.transition ? c.transition.d : 0,
                    label: c.kind === "title" ? c.title.join(" / ") : `${c.i + 1} ${words || c.label}` });
      }
      total = st.duration;
    } else if (E.live === "plan" && E.plan) {
      let t = 0;
      E.plan.clips.forEach((c, i) => { segs.push({ k: i, t, d: c.d, card: c.card, label: c.card ? c.name : `${i + 1} ${c.name}` }); t += c.d; });
      total = t; rough = E.plan.stage === "rough";
    } else if (E.picks) {
      let t = 0;
      shownPicks().forEach(([s, e], i) => {
        const first = (E.sentences || []).find((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s));
        segs.push({ k: i, t, d: e - s, label: `${i + 1} ${first ? lead(first.text) : ""}` });
        t += e - s;
      });
      total = t; rough = E.stage === "rough";
    }
    const span = Math.max(total, (st ? st.settings.length : E.run?.length || E.target) || 0, 10) * 1.04;
    E.span = span;
    const pct = (t) => `${(100 * t) / span}%`, box = (t, d) => ({ left: pct(t), width: `calc(${pct(d)} - 2px)` });
    const width = Math.max(el.timeline.clientWidth - 68, innerWidth < 900 ? Math.round(span * 24) : 0);  // phones: 24 px a second
    const pxPerSec = width / span;
    const grown = st ? Infinity : E.tlDrawn ?? 0;  // clips drawn before keep their size; a new one grows in
    const growing = [];
    for (const s of segs) {
      const style = box(s.t, s.d);
      const start = !s.card && s.k >= grown && !calm.matches ? { left: pct(s.t), width: "0px" } : style;
      const v = h("button", { class: `clip v${s.card ? " card" : ""}${rough ? " rough" : ""}`, style: start, "data-k": s.k ?? -1, title: s.label,
        onclick: (e) => { e.stopPropagation(); selectPassage(s); } }, s.label);
      V.append(v);
      if (s.fade) V.append(h("span", { class: "xfade", title: `Fades in over ${secs(s.fade)}`, style: { left: pct(s.t), width: pct(s.fade) } }));
      if (start !== style) growing.push([v, style]);
    }
    E.tlDrawn = st ? 0 : segs.length;
    const over = h("div", { class: "tl-over" });  // beat lines and the playhead, over every track
    if (st) {
      const texts = st.overlays;
      if (texts.length) {
        const T = lane("T1", "Text and pictures over the video", true);
        for (const o of texts) T.append(h("span", { class: "clip t", title: o.text || o.name, style: box(o.start, o.end - o.start) }, o.text || o.name));
      }
      if (st.cues.length) {
        const C = lane("CC", "Captions", true);
        for (const [s, e, text] of st.cues) C.append(h("span", { class: "clip c", title: text, style: box(s, e - s) }, caption(text, (e - s) * pxPerSec - 12)));
      }
      if (st.wave.some((v) => v > 2)) {
        const A = lane("A1", "The clips' own sound");
        A.append(h("span", { class: "clip a", style: box(0, st.duration) }, wave(st.wave, 0, st.duration)));
      }
      let musics = 0, others = 1;
      [...st.audio].sort((a, b) => (a.role === "music") - (b.role === "music")).forEach((a) => {  // voices and effects above the music
        const M = lane(a.role === "music" ? `M${++musics}` : `A${++others}`, `${a.name}${a.under !== null ? `, ${a.under} dB under the voices` : ""}`);
        const at = (t) => `${(100 * (t - a.start)) / (a.end - a.start)}%`;  // the music's parts, lettered: a letter that comes back is the same music
        M.append(h("span", { class: `clip a${a.role === "music" ? " m" : ""}`, style: box(a.start, a.end - a.start) },
          wave(a.wave, a.start, a.end), ...(a.parts.length > 1 ? a.parts.map(([t, p]) => h("span", { class: "part", style: { left: at(t) } }, p)) : []),
          h("span", { class: "name" }, a.name)));
      });
      const music = st.audio.find((a) => a.bars.length);
      if (music) {  // every bar, and every beat when there is room for them
        const gap = music.beats.length > 1 ? music.beats[1] - music.beats[0] : 1, bars = new Set(music.bars);
        for (const b of gap * pxPerSec >= 9 ? music.beats : music.bars) over.append(h("i", { class: `beat${bars.has(b) ? " bar" : ""}`, style: { left: pct(b) } }));
      }
    } else if (E.live === "plan" && E.plan?.audio.length) {
      E.plan.audio.forEach((a, k) => {
        lane(`M${k + 1}`, a.name).append(h("span", { class: `clip a m${rough ? " rough" : ""}`, style: box(a.start, (a.end ?? total) - a.start) }, h("span", { class: "name" }, a.name)));
      });
    } else if (!st && segs.length) {
      const A = lane("A1", "Sound");
      for (const s of segs) A.append(h("span", { class: `clip a${rough ? " rough" : ""}`, style: box(s.t, s.d) }));
    }
    over.append(h("span", { class: "playhead", id: "playhead", hidden: !st }));
    const tracks = h("div", { class: "tracks" }, rows, over);
    const step = span > 120 ? 20 : span > 60 ? 10 : span > 20 ? 5 : 2;
    const ruler = h("div", { class: "ruler" });
    for (let t = 0; t < span; t += step) ruler.append(h("span", { style: { left: pct(t) } }, `${t}s`));
    tracks.onclick = (e) => {
      if (!E.clip) return;
      const r = V.getBoundingClientRect();
      video.currentTime = Math.max(0, Math.min(video.duration || total, ((e.clientX - r.left) / r.width) * span));
    };
    const scroller = h("div", { class: "tl-scroll" }, h("div", { class: "tl-inner", style: { minWidth: `${width + 68}px` } }, ruler, tracks));
    const left = el.timeline.querySelector(".tl-scroll")?.scrollLeft || 0;
    el.timeline.replaceChildren(h("div", { class: "tl-head" }), scroller);
    scroller.scrollLeft = left;
    if (growing.length) {
      void scroller.offsetWidth;  // lay out the zero width first, so the change to full width transitions
      for (const [v, style] of growing) Object.assign(v.style, style);
    }
    drawTimelineHead();
    drawPlayhead();
  }
  function drawTimelineHead() {
    const head = el.timeline.querySelector(".tl-head");
    if (!head) return;
    const target = E.clip ? E.clip.settings.length : E.run?.length || E.target;
    const planned = E.live === "plan" && E.plan ? E.plan.clips.reduce((t, c) => t + c.d, 0) : (shownPicks() || []).reduce((t, [s, e]) => t + e - s, 0);
    const total = E.clip ? E.clip.duration : planned;
    const parts = [h("b", { class: "num" }, secs(total)), target ? h("span", { class: "num" }, `of ${secs(target)}`) : null];
    if (!E.clip && (E.picks || E.plan)) parts.push(h("span", {}, (E.live === "plan" ? E.plan.stage : E.stage) === "rough" ? "rough, not rendered yet" : "planned, not rendered yet"));
    const music = E.clip?.audio.find((a) => a.tempo);
    if (music) parts.push(h("span", { class: "num" }, `${Math.round(music.tempo)} BPM, lines mark the ${E.clip.audio.length && el.timeline.querySelector(".beat:not(.bar)") ? "beats" : "bars"}${music.parts.length > 1 ? ", letters its parts" : ""}`));
    if (E.clip && E.dirty) {
      const length = E.edit.clips.filter((c) => !c.removed).reduce((t, c) => t + cutLength(c), 0);
      parts.push(h("span", { class: "over num" }, `unsaved changes, about ${secs(length)} before the end card`));
    }
    head.replaceChildren(...parts.filter(Boolean));
  }
  function drawPlayhead() {
    const ph = $("playhead");
    if (!ph || !E.clip) return;
    ph.style.left = `${(100 * (video.currentTime || 0)) / E.span}%`;
  }
  function follow() {
    const tab = E.scriptTab || (E.clip ? "clip" : "source");
    let word = null, row = null;
    if (E.clip && !E.dirty && tab === "clip") {
      const t = video.currentTime, c = [...E.clip.clips].reverse().find((x) => t >= x.t && t < x.t + x.d);
      if (c) {
        row = el.script.querySelector(`.passage[data-i="${c.i}"]`);
        const src = c.in + (t - c.t);
        for (const b of row && c.words.length ? row.querySelectorAll(".w.in") : []) { if (+b.dataset.s <= src + 0.04) word = b; else break; }
      }
    }
    if (word !== E.nowWord) { E.nowWord?.classList.remove("now"); word?.classList.add("now"); E.nowWord = word; }
    if (row !== E.nowRow) {
      E.nowRow?.classList.remove("playing"); row?.classList.add("playing"); E.nowRow = row;
      if (row && !video.paused) row.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
    }
  }
  function selectPassage(s) {
    if (E.clip) video.currentTime = s.t;
    if (s.card) return;
    E.selected = E.clip ? E.edit.clips.findIndex((c) => c.i === s.k) : s.k;
    if (E.clip) E.scriptTab = "clip";
    drawScript();
    el.script.querySelector(`[data-k="${E.selected}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // ----- actions -----
  async function saveEdit() {
    E.busy = true; drawTop();
    const set = E.edit.set, was = (i) => E.clip.clips[i];
    const clips = E.edit.clips.filter((c) => !c.removed).map((c) => {
      const o = { ...(c.i === null ? { source: c.source } : { i: c.i }),
        ...(c.trChanged ? { transition: c.transition } : {}),
        ...(c.kind === "clip" && (c.speed || 1) !== ((c.i !== null && was(c.i).speed) || 1) ? { speed: c.speed } : {}) };
      if (said(c)) return { ...o, first: c.first, last: c.last };
      if (c.kind === "clip") return c.i !== null && was(c.i).in === c.in && was(c.i).out === c.out ? o : { ...o, in: c.in, out: c.out };
      return c.newD === undefined ? o : { ...o, duration: c.newD };
    });
    const card = E.edit.card.map((x) => x.trim()).filter(Boolean);
    if (card.length) clips.push(E.edit.cardI === null ? { title: card } : { i: E.edit.cardI, title: card });
    const body = {
      clips, fixes: Object.values(E.edit.fixes), note: E.edit.note,
      audio: E.edit.audio.filter((a) => !a.removed).map((a) => ({ ...(a.i === null ? { source: a.source } : { i: a.i }), fade_out: a.fade_out,
        ...(a.under !== null && a.under !== undefined ? { under: a.under, duck: a.duck } : { gain: a.gain }) })),
      overlays: E.edit.overlays.filter((o) => !o.removed && (o.kind !== "text" || o.text.trim())).map((o) => ({ i: o.i,
        ...(o.kind === "text" ? { text: o.text.trim(), start: o.start, end: o.end, position: o.position } : {}) })),
      settings: { size: set.size, fit: set.fit, focus: set.focus, captions: set.captions, length: set.length ?? null, caption_style: set.caption_style ?? null },
    };
    try {
      const r = await api(`clips/${E.clipId}/save`, body);
      E.clip = r.state; resetEdit(); E.changes = r; E.sideTab = "clip";
      video.src = `/api/clips/${E.clipId}/video?v=${r.state.version}`;
      toast("Rendered. Choose what vidx should remember.");
    } catch (err) { toast(err.message, true); }
    E.busy = false; drawAll();
  }
  async function cancel() {
    try { await api(`runs/${E.run.id}/cancel`, {}); } catch (err) { toast(err.message, true); }
  }
  async function retry() {
    const m = E.run;
    try {
      const r = await api("runs", { video: m.video_id, want: m.want, purpose: m.purpose, length: m.length, size: m.size, agent: m.agent,
        talk: m.talk, music: m.music, more: m.more });
      go(`#/run/${r.id}`);
    } catch (err) { toast(err.message, true); }
  }

  return () => {
    if (E.es) E.es.close();
    removeEventListener("keydown", onKey);
    removeEventListener("beforeunload", onLeave);
    cancelAnimationFrame(raf);
    for (const v of [video, source]) { v.pause(); v.removeAttribute("src"); v.load(); }
  };
}

let popClose = null;
function closePop() { if (popClose) popClose(); }
document.addEventListener("pointerdown", (e) => { if (popClose && !$("pop").contains(e.target)) closePop(); });

// ---------- what vidx remembers ----------
async function remembers() {
  topbar({ nav: "remembers" });
  loading("What vidx remembers", true);
  const d = await api("remembers");
  const p = d.profile;
  const page = h("div", { class: "page narrow" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "What vidx remembers"),
    h("p", {}, "What you kept after reviews and the rules you and the agent agreed on, by platform. It stays on this Mac. Forget anything, and later edits stop using it."))));
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Edit cost per review"),
    h("span", { class: "muted" }, "how much you changed by hand; it should fall as vidx learns")), costChart(d.edits)));
  const act = (label, path, ids, done) => h("button", { class: "quiet small", onclick: async () => {
    try { for (const id of ids) await api(path, { id }); toast(done); route(); } catch (err) { toast(err.message, true); }
  } }, label);
  const row = (k, text, sub, ...buttons) => h("div", { class: "item" }, h("span", { class: "k" }, k), h("span", {}, text, sub ? h("span", { class: "for" }, sub) : null),
    h("span", { class: "row-actions" }, buttons));
  const section = (title, count, rows, empty) => h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, title),
    h("span", { class: "muted" }, String(count))), rows.length ? h("div", { class: "items panel", style: { padding: "0 16px" } }, rows) : h("p", { class: "muted small" }, empty));
  // typed defaults: one line per setting and platform; the length is the median of the clips kept
  const groups = new Map();
  for (const x of p.defaults) groups.set(`${x.group}|${x.field}`, [...(groups.get(`${x.group}|${x.field}`) || []), x]);
  const defaults = [...groups.values()].map((xs) => {
    const x = xs[xs.length - 1], at = x.group === "every clip" ? "for every clip" : `for ${x.group}`;
    if (x.field === "length") {
      const v = xs.map((y) => y.value).sort((a, b) => a - b), mid = v[Math.floor(v.length / 2)];
      return row(x.id, `Length about ${Math.round(mid)} s`, xs.length === 1 ? `${at}, from the one clip you kept` : `${at}, the middle of the ${xs.length} clips you kept`,
        act("Forget", "forget", xs.map((y) => y.id), `Forgot the length ${at}.`));
    }
    const text = x.field === "captions" ? `Captions ${x.value ? "on" : "off"}` : x.field === "fit" ? `Fill the shape by ${x.value === "pad" ? "adding bars" : "cropping"}`
      : x.field === "size" ? `Shape ${shape(x.value)}${RATIO[x.value] ? `, ${x.value}` : ""}` : x.field === "card" ? (x.value ? "Close on an end card" : "No end card") : `${x.field} ${x.value}`;
    return row(x.id, text, at, act("Forget", "forget", [x.id], `Forgot ${x.id}.`));
  });
  const at = (r) => (r.group === "every clip" ? "for every clip" : `for ${r.group}`);
  const rules = p.rules.filter((r) => r.active), tentative = p.rules.filter((r) => !r.active);
  page.append(section("Settings by platform", defaults.length, defaults,
    "None yet. When you change a clip's shape, fill, captions, end card or length in a review, vidx offers to keep it for that platform."));
  page.append(section("Rules", rules.length, rules.map((r) => row(r.id, r.text,
    `${at(r)}, ${r.confirmed || !r.support ? "you confirmed it" : `seen in ${plural(r.videos, "video")}`}`, act("Forget", "forget", [r.id], `Forgot ${r.id}.`))),
    "None yet. Rules come from your notes, from what you confirm with the agent, and from changes you make in two different videos."));
  if (tentative.length) {
    page.append(section("Tentative", tentative.length, tentative.map((r) => row(r.id, r.text, `${at(r)}, seen in one video so far: not used until another review shows it, or you keep it`,
      act("Keep", "confirm", [r.id], `Kept ${r.id}: it applies from now on.`), act("Forget", "forget", [r.id], `Forgot ${r.id}.`))), ""));
  }
  page.append(section("Spellings", p.glossary.length, p.glossary.map((g) => row(g.id, `Spell “${g.term}”`, "in every video", act("Forget", "forget", [g.id], `Forgot ${g.id}.`))),
    "None yet. Fix a caption word in a review and vidx offers to keep the spelling."));
  $("view").replaceChildren(page);
}
function costChart(rows) {
  if (!rows.length) return h("p", { class: "muted small" }, "No reviews yet. Change a clip and save it, and the cost of each review shows here.");
  const W = 640, H = 180, L = 36, B = 24, max = Math.max(...rows.map((r) => r.cost.total), 1);
  const bw = Math.min(28, (W - L - 8) / rows.length - 4);
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Edit cost of ${rows.length} reviews, latest ${rows[rows.length - 1].cost.total}`);
  const add = (tag, attrs, text) => { const n = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (text !== undefined) n.textContent = text; svg.append(n); };
  add("line", { x1: L, x2: W, y1: H - B, y2: H - B, class: "axis" });
  for (const v of [0, Math.round(max / 2), max]) add("text", { x: L - 6, y: H - B - (v / max) * (H - B - 12) + 4, "text-anchor": "end" }, String(v));
  rows.forEach((r, i) => {
    const x = L + 6 + i * (bw + 4), bh = Math.max(2, (r.cost.total / max) * (H - B - 12));
    add("rect", { x, y: H - B - bh, width: bw, height: bh, rx: 3, class: `bar${i === rows.length - 1 ? " last" : ""}` });
    if (rows.length <= 16 || i % Math.ceil(rows.length / 16) === 0) add("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle" }, String(i + 1));
  });
  const last = rows[rows.length - 1];
  return h("div", { class: "chart panel card-pad" }, svg, h("p", { class: "small muted num" },
    `Latest: ${last.cost.total} (${plural(last.cost.words, "word")} of speech, ${plural(last.cost.settings, "setting")}, ${plural(last.cost.spellings, "caption word")}) on ${last.name}. `,
    "The cost counts words of speech you added or removed, settings you changed and caption words you fixed."));
}

// ---------- settings ----------
async function settings(fresh) {
  topbar({ nav: "settings" });
  loading("Settings", true);
  const d = await api(`about${fresh ? "?fresh=1" : ""}`);
  const reveal = (path) => h("button", { class: "quiet small", onclick: () => api("reveal", { path }).catch((err) => toast(err.message, true)) }, icon("folder"), "Show");
  const page = h("div", { class: "page narrow" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Settings"),
    h("p", {}, `vidx ${d.version}. Everything runs on this Mac except the agent itself and the optional cloud listener.`))));
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Agents"),
    h("button", { class: "quiet small", onclick: () => { $("view").replaceChildren(); settings(true); } }, "Check again")),
  h("div", { class: "panel card-pad" }, h("div", { class: "items" }, d.agents.map((a) => h("div", { class: "status-row" },
    h("span", { class: `dot ${a.ready ? "ok" : a.path ? "warn" : "bad"}` }),
    h("span", {}, h("b", {}, a.name), h("span", { class: "meta block" }, a.detail),
      d.models?.[a.id] ? h("span", { class: "meta block" }, `Runs on ${d.models[a.id].model || "its default model"} (${d.models[a.id].from})`) : null,
      a.path ? h("span", { class: "meta block" }, `${a.version || ""} at ${a.path}`) : null)))),
  h("div", { class: "setrow" }, h("span", { class: "field-label" }, "Start new clips with"),
    h("div", { class: "seg", role: "group", "aria-label": "Default agent" }, d.agents.map((a) => h("button", { type: "button",
      "aria-pressed": String(d.settings.agent === a.id), onclick: async () => { await api("settings", { agent: a.id }); toast(`New clips start with ${a.name}.`); route(); } }, a.name)))),
  h("p", { class: "hint" }, "Runs use your own subscription through the agent's command line tool, with its own tools, skills and MCP servers as well as vidx's."),
  h("div", { class: "setrow" }, h("span", { class: "field-label" }, "What the agent may do"),
    h("div", { class: "seg", role: "group", "aria-label": "What the agent may do" }, [["full", "Everything"], ["own", "What my agent settings allow"]].map(([v, label]) =>
      h("button", { type: "button", "aria-pressed": String(d.settings.access === v), onclick: async () => {
        await api("settings", { access: v }); toast(v === "full" ? "Runs may use every tool the agent has." : "Runs follow your agent's own permission settings."); route();
      } }, label)))),
  h("p", { class: "hint" }, d.settings.access === "own"
    ? "Runs may use only what your Claude Code or Codex settings allow without asking; nobody is there to approve the rest, so it is refused."
    : "Runs may use every tool the agent has without asking: searching and downloading material, running commands and generators, writing files. Nobody approves each step, so give the agent briefs you would trust it with."))));
  const c = d.cloud;
  page.append(h("section", { class: "section" }, h("h2", {}, "Cloud listener"), h("div", { class: "panel card-pad" },
    h("div", { class: "status-line" }, h("span", { class: `dot ${c.configured ? "ok" : ""}` }), c.configured ? `On: ${c.model} at ${c.host}` : "Off"),
    h("p", { class: "small" }, c.configured
      ? "When the two transcriptions vidx makes on this Mac disagree, it sends just those short stretches of audio, a second either side, to this listener. Indexing reports how many seconds went."
      : c.error ? c.error : "Everything stays on this Mac. To let a cloud model settle words the two local transcriptions disagree on, start vidx with VIDX_CLOUD_BASE_URL, VIDX_CLOUD_API_KEY and VIDX_CLOUD_MODEL set."))));
  page.append(h("section", { class: "section" }, h("h2", {}, "Where things are"), h("div", { class: "panel card-pad kv" },
    h("span", {}, "New clips"), h("code", {}, d.settings.clips), reveal(d.settings.clips),
    h("span", {}, "Preferences and reviews"), h("code", {}, d.data), reveal(d.data),
    h("span", {}, "Transcripts and renders"), h("code", {}, d.cache), h("span"))));
  $("view").replaceChildren(page);
}

// the key reached us in the address; the server set a cookie, so drop it from the address bar
if (new URLSearchParams(location.search).has("k")) history.replaceState(null, "", location.pathname + location.hash);
addEventListener("hashchange", route);
route();
