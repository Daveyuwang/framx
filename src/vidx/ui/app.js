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
  add: '<path d="M8 4v8M4 8h8"/>', redo: '<path d="M12.5 6.5A5 5 0 1 0 13 10"/><path d="M13 3v3.5H9.5"/>',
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
// what a caption block can show: all of it, else its first word, else nothing; never a cut-off word
const ruler = document.createElement("canvas").getContext("2d");
function caption(text, room) {
  ruler.font = '500 10px "Inter", sans-serif';
  if (ruler.measureText(text).width <= room) return text;
  const first = text.split(" ")[0];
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
  const out = [], re = /\*\*([^*]+)\*\*|`([^`]+)`/g;
  let last = 0, m;
  while ((m = re.exec(t))) {
    if (m.index > last) out.push(t.slice(last, m.index));
    out.push(m[1] ? h("strong", {}, m[1]) : h("code", {}, m[2]));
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
    h("p", {}, "Turn a long recording into a short clip: say what it is for, and Claude Code or Codex cuts it by what is said."))));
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
      h("ol", {}, h("li", {}, "Choose a talk, podcast or webinar recording on this Mac."),
        h("li", {}, "Say what the clip is for and how long it should be."),
        h("li", {}, "Watch the agent pick passages, then change any word before you render again.")),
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
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Recordings"),
    h("span", { class: "muted" }, "the long videos clips are cut from")),
    d.videos.length ? h("div", { class: "rows" }, d.videos.map((v) => h("div", { class: "row" },
      h("img", { class: "thumb", src: `/api/videos/${v.id}/thumb`, alt: "", loading: "lazy" }),
      h("div", {}, h("b", {}, v.name), h("span", { class: "meta num" },
        `${mins(v.duration)}, ${v.size}, ${v.indexed ? `indexed, ${plural(v.sentences, "sentence")}` : "not indexed yet"}`)),
      h("button", { onclick: () => go(`#/new/${v.id}`) }, "Make a clip"))))
      : h("p", { class: "muted" }, "Recordings you make clips from appear here.")));
  $("view").replaceChildren(page);
}

// ---------- brief ----------
async function brief(vid) {
  topbar({ crumb: [h("a", { href: "#/" }, "Home"), " / ", h("b", {}, "New clip")] });
  loading("New clip", true);
  const d = await api("home");
  const f = { video: vid || d.videos[0]?.id || null, want: "", purpose: "", length: 45, size: null,
              agent: (d.agents.find((a) => a.id === d.settings.agent && a.ready) || d.agents.find((a) => a.ready) || {}).id || null };
  const purposes = [...new Set(d.clips.map((c) => c.purpose).filter(Boolean))];
  const videos = h("div", { class: "picker", role: "radiogroup", "aria-label": "Recording" });
  const drawVideos = (list) => videos.replaceChildren(...list.map((v) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "video", value: v.id, checked: v.id === f.video, onchange: () => { f.video = v.id; check(); } }),
    h("img", { src: `/api/videos/${v.id}/thumb`, alt: "" }),
    h("span", {}, h("b", {}, v.name), h("span", { class: "meta num" }, `${mins(v.duration)}, ${v.size}${v.indexed ? "" : ", indexes first (about a minute per 8 to 10 minutes)"}`)))),
    ...(list.length ? [] : [h("p", { class: "muted small" }, "No recordings yet. Choose a file to start.")]));
  drawVideos(d.videos);
  const choose = h("button", { type: "button", onclick: async () => {
    choose.disabled = true;
    try {
      const r = await api("pick", {});
      if (r.video) { const list = (await api("home")).videos; f.video = r.video.id; drawVideos(list); check(); }
    } catch (err) { toast(err.message, true); }
    choose.disabled = false;
  } }, icon("file"), "Choose a file…");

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
    const missing = !f.video ? "Choose a recording." : !f.agent ? "No agent is ready: see Settings." : "";
    start.disabled = !!missing;
    why.textContent = missing;
  }
  check();
  const form = h("form", { class: "brief", onsubmit: async (e) => {
    e.preventDefault();
    start.disabled = true;
    try {
      const r = await api("runs", { video: f.video, want: f.want, purpose: f.purpose, length: f.length, size: f.size, agent: f.agent });
      go(`#/run/${r.id}`);
    } catch (err) { toast(err.message, true); start.disabled = false; }
  } },
  h("div", { class: "field" }, h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Recording"), choose), videos),
  h("label", { class: "field" }, h("span", { class: "field-label" }, "What should the clip say?"),
    h("textarea", { placeholder: "For example: the strongest case for fewer meetings, and the line about the slowest yes.",
      oninput: (e) => { f.want = e.target.value; } })),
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
    h("p", {}, "The agent reads the transcript, picks passages, cuts them in the pauses and renders the clip."))), form));
}

// ---------- editor ----------
async function editor(kind, id) {
  const E = { kind, run: null, convo: [], steps: {}, status: null, progress: null, picks: null, stage: null, target: null,
              clip: null, clipId: kind === "clip" ? id : null, sentences: null, videoId: null, edit: null, dirty: false,
              busy: false, scriptTab: null, sideTab: "assistant", selected: null, check: null, changes: null, es: null,
              query: "", agent: null };
  const el = {
    script: h("section", { class: "script", "aria-label": "Script" }), stage: h("section", { class: "stage", "aria-label": "Preview" }),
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
        E.progress = { frac: 1, msg: `${plural(ev.sentences, "sentence")}` };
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
        E.picks = ev.cuts; E.stage = ev.stage; if (ev.target) E.target = ev.target;
        if (!live || E.clip || calm.matches) { E.shown = ev.cuts.length; break; }
        let same = 0;  // passages the new plan keeps stay lit; the rest light up one by one
        while (same < before.length && same < ev.cuts.length && Math.abs(before[same][0] - ev.cuts[same][0]) < 0.05
               && Math.abs(before[same][1] - ev.cuts[same][1]) < 0.05) same++;
        E.shown = Math.min(E.shown ?? 0, same);
        clearTimeout(E.revealTimer);
        E.revealTimer = setTimeout(reveal, 60);
        break;
      }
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
    } catch (err) { /* not in the library: the script tab still works */ }
  }

  function resetEdit() {
    const st = E.clip;
    E.edit = { cuts: st.cuts.map((c) => ({ ...c, removed: false })), fixes: {},
               set: { ...st.settings, end_card: [...(st.settings.end_card || [])] }, note: "" };
    if (!E.edit.set.size || E.edit.set.size === st.source_size) E.edit.set.size = "source";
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
  function clipCuts() { return E.clip ? E.clip.cuts.map((c) => [c.s, c.e]) : null; }

  // ----- drawing -----
  function drawAll() { drawTop(); drawScript(); drawStage(); drawSide(); drawTimeline(); drawTabs(); follow(); }
  function drawTabs() {
    const pane = E.pane || (E.clip ? "script" : "side");
    shell.dataset.pane = pane;
    const current = pane === "script" ? "script" : E.sideTab;
    mtabs.replaceChildren(tabs([["script", "Script"], ["assistant", "Assistant"], ["clip", "Clip"], ["checks", "Checks"]], current, (v) => {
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
      el.script.replaceChildren(tabs([["clip", "Clip script"], ["source", "Source transcript"]], tab,
        (v) => { E.scriptTab = v; drawScript(); }, "Script view"), pane);
      if (tab === "source") drawSource(pane); else drawClipScript(pane);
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
    E.edit.cuts.push({ s: x.s, e: x.e, first: x.w0, last: x.w1, words: [], text: x.text, removed: false });
    touch(); E.scriptTab = "clip"; drawScript(); toast("Added to the end of the clip. Save and render to hear it.");
  }

  function drawClipScript(pane) {
    if (!E.clip) {
      const marks = shownPicks() || [];
      if (!marks.length) {
        pane.append(h("p", { class: "muted small" }, E.run && ACTIVE.includes(E.run.status)
          ? "Passages appear here as the agent picks them." : "No passages yet."));
        return;
      }
      marks.forEach(([s, e], k) => {
        const text = (E.sentences || []).filter((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s)).map((x) => x.text).join(" ");
        pane.append(h("div", { class: `passage${E.stage === "rough" ? " rough" : ""}` }, h("span", { class: "k" }, String(k + 1)),
          h("div", {}, h("div", { class: "passage-head num" }, `${mins(s)} in the talk, ${secs(e - s)}`), h("p", { class: "words" }, text || "…"))));
      });
      return;
    }
    E.edit.cuts.forEach((c, i) => {
      const len = cutLength(c);
      const tools = h("span", { class: "tools" },
        h("button", { class: "quiet", disabled: c.t === undefined, title: "Play from here", onclick: () => { video.currentTime = c.t; video.play(); } }, icon("play"), "Play"),
        h("button", { class: "quiet icon", disabled: i === 0, "aria-label": "Move up", onclick: () => { swap(i, i - 1); } }, icon("up")),
        h("button", { class: "quiet icon", disabled: i === E.edit.cuts.length - 1, "aria-label": "Move down", onclick: () => { swap(i, i + 1); } }, icon("down")),
        h("button", { class: "quiet", onclick: () => { c.removed = !c.removed; touch(); drawScript(); } }, c.removed ? "Restore" : "Remove"));
      const words = h("p", { class: "words" });
      if (c.first === null || !c.words.length) words.textContent = c.text || `No speech, ${c.s.toFixed(2)} to ${c.e.toFixed(2)} s in the source`;
      else {
        for (const w of c.words) {
          const inside = w.k >= c.first && w.k <= c.last;
          const fixed = E.edit.fixes[w.k];
          const b = h("button", { class: `w${inside ? " in" : ""}${fixed !== undefined || w.fixed ? " fixed" : ""}${w.unsure ? " unsure" : ""}`,
            type: "button", disabled: c.removed, title: w.unsure ? "The transcript was unsure of this word: listen to it" : null,
            "data-s": w.s, "data-e": w.e }, fixed ?? w.w);
          b.onclick = (e) => openPop(e.currentTarget, c, w);
          words.append(b, " ");
        }
      }
      const when = c.t === undefined ? "new" : clock(c.t);
      pane.append(h("div", { class: `passage${c.removed ? " removed" : ""}${E.selected === i ? " selected" : ""}`, "data-k": i },
        h("span", { class: "k" }, String(i + 1)),
        h("div", {}, h("div", { class: "passage-head num" }, `${when}, ${secs(len)}`, tools), words)));
    });
    pane.append(h("p", { class: "hint", style: { marginTop: "12px" } },
      "Click a word to start or end its passage there, leave it out, or fix its spelling. Grey words sit just outside the cut."));
  }
  function swap(i, j) { const c = E.edit.cuts; [c[i], c[j]] = [c[j], c[i]]; touch(); drawScript(); }
  function cutLength(c) {
    if (c.first === null || !c.words.length) return c.e - c.s;
    const w = (k) => c.words.find((x) => x.k === k);
    return w(c.first) && w(c.last) ? w(c.last).e - w(c.first).s + 0.3 : c.e - c.s;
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
        else { E.edit.cuts.splice(E.edit.cuts.indexOf(c) + 1, 0, { ...c, first: w.k + 1, t: undefined }); c.last = w.k - 1; }
      }));
    }
    const input = h("input", { type: "text", value: E.edit.fixes[w.k] ?? w.w, "aria-label": `Correct the spelling of ${w.w}` });
    const form = h("form", { onsubmit: (e) => {
      e.preventDefault();
      const v = input.value.trim();
      if (v && v !== w.w) E.edit.fixes[w.k] = v; else delete E.edit.fixes[w.k];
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
      box.append(h("h2", {}, "Indexing the recording"), h("div", { class: "meter", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100,
        "aria-valuenow": Math.round(p.frac * 100) }, h("i", { style: { width: `${Math.round(p.frac * 100)}%` } })),
      h("p", { class: "num" }, `${Math.round(p.frac * 100)}%, ${p.msg}`),
      h("p", { class: "small" }, "Transcription runs on this Mac, about a minute per 8 to 10 minutes of video. It happens once per recording."));
    } else if (working) {
      const running = Object.values(E.steps).filter((s) => s.state === "running").pop();
      const doing = running ? running.doing || running.label : `${name} is ${E.picks ? "choosing passages" : "reading the transcript"}`;
      const lit = shownPicks();
      if (lit?.length && E.videoId) {  // show the recording where the newest lit passage starts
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
        h("p", { class: "small" }, "Picked passages light up in the source transcript as it goes."));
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
      const k = E.clip.cuts.findIndex((c, i) => t >= c.t && (i === E.clip.cuts.length - 1 || t < E.clip.cuts[i + 1].t));
      el.timeline.querySelectorAll(".clip.v").forEach((b) => b.classList.toggle("selected", +b.dataset.k === k && !video.paused));
    }
  }

  function drawSide() {
    const tab = E.sideTab;
    keepScroll("side", () => {
      const pane = h("div", { class: "pane" });
      el.side.replaceChildren(tabs([["assistant", "Assistant"], ["clip", "Clip"], ["checks", "Checks"]], tab, (v) => { E.sideTab = v; drawSide(); drawTabs(); }, "Panels"), pane);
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
      box.append(h("p", { class: "muted small" }, "Ask Claude Code or Codex to change this clip, for example “end on the applause” or “make it 30 seconds”."));
    }
    for (const item of E.convo) {
      if (item.type === "index") {
        const p = E.progress;
        box.append(h("div", { class: "msg" }, h("div", { class: "who" }, "vidx"), h("div", { class: "steps" },
          h("div", { class: "step" }, p.frac < 1 ? h("span", { class: "spin" }) : h("span", { class: "mark done" }, icon("check")),
            h("span", {}, h("span", { class: "what" }, p.frac < 1 ? "Indexing the recording" : "Indexed the recording"),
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
      const what = E.run.status === "indexing" || E.run.status === "starting" ? "vidx is indexing the recording" : `${AGENTS[E.agent]} is working`;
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
    const prop = (label, value) => h("button", { class: "prop", type: "button", onclick: open, title: "Change it in the Clip tab" }, h("span", {}, label), h("b", { class: "num" }, value));
    return h("div", { class: "pane-foot ask" }, text, h("div", { class: "ask-row" }, agentSel || h("span", { class: "hint" }, `${AGENTS[E.agent]} renders to the same file.`), btn),
      h("div", { class: "grid2" }, prop("Shape", shape(st.size)), prop("Captions", st.captions ? "On" : "Off"),
        prop("Length", secs(E.clip.duration)), prop("End card", st.end_card?.length ? st.end_card[0] : "None")));
  }

  function drawSettings(pane) {
    if (!E.clip) { pane.append(h("p", { class: "muted small" }, "Settings appear when the clip is rendered.")); return; }
    const set = E.edit.set, st = E.clip;
    const shapeSel = h("select", { "aria-label": "Shape", onchange: (e) => { set.size = e.target.value; touch(); drawSide(); } },
      SHAPES.filter(([v]) => v === "source" || v !== st.source_size).map(([v, t]) =>
        h("option", { value: v, selected: v === set.size }, v === "source" ? `${t}, ${st.source_size}` : `${t}, ${v}`)));
    const reshaped = set.size !== "source";
    const fit = h("div", { class: "seg", role: "group", "aria-label": "Fill" }, [["crop", "Crop"], ["pad", "Bars"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(set.fit === v), onclick: () => { set.fit = v; touch(); drawSide(); } }, t)));
    const frame = h("div", { class: "focus-frame", title: "Click what the crop should keep", onclick: (e) => {
      const r = e.currentTarget.getBoundingClientRect();
      set.focus = [+((e.clientX - r.left) / r.width).toFixed(3), +((e.clientY - r.top) / r.height).toFixed(3)];
      touch(); drawWindow(frame);
    } }, h("img", { alt: "A picture from the source; the outlined part stays in the crop", onload: () => drawWindow(frame),
      src: `/api/clips/${E.clipId}/frame?t=${((st.cuts[0].s + st.cuts[0].e) / 2).toFixed(2)}` }), h("div", { class: "window" }));
    while (set.end_card.length < 3) set.end_card.push("");
    pane.append(h("div", { class: "form" },
      h("p", { class: "hint" }, st.reviews ? `${plural(st.reviews, "saved review")} so far.` : "Not reviewed yet. Changes here render to the same file."),
      h("label", { class: "row2" }, h("span", {}, "Shape"), shapeSel),
      reshaped ? h("div", { class: "row2" }, h("span", {}, "Fill"), fit) : null,
      reshaped && set.fit === "crop" ? h("div", { class: "row2" }, h("span", {}, "Keep in frame"), frame) : null,
      h("label", { class: "row2" }, h("span", {}, "Captions"), h("span", {}, h("input", { type: "checkbox", checked: !!set.captions,
        onchange: (e) => { set.captions = e.target.checked; touch(); } }), " Burn in captions")),
      h("div", { class: "row2" }, h("span", {}, "End card"), h("div", { class: "form", style: { gap: "6px" } }, set.end_card.map((v, i) =>
        h("input", { type: "text", value: v, "aria-label": `End card line ${i + 1}`, placeholder: i === 0 ? "Title, such as the speaker's name" : "Another line (optional)",
          oninput: (e) => { set.end_card[i] = e.target.value; touch(); } })))),
      h("label", { class: "row2" }, h("span", {}, "Length"), h("input", { type: "number", min: 1, step: 0.5, value: set.length ?? "",
        placeholder: "Keep the cuts as they are", oninput: (e) => { set.length = e.target.value === "" ? null : Number(e.target.value); touch(); } })),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Note for next time"),
        h("textarea", { placeholder: "What should later edits do differently? For example: keep the laughs.", value: E.edit.note,
          oninput: (e) => { E.edit.note = e.target.value; touch(); } }))));
    if (E.changes) pane.append(drawChanges(E.changes));
  }
  function drawWindow(frame) {
    const set = E.edit.set, st = E.clip, win = frame.querySelector(".window");
    if (!win || set.size === "source") return;
    const [sw, sh] = st.source_size.split("x").map(Number), [tw, th] = set.size.split("x").map(Number);
    const [fx, fy] = set.focus || [0.5, 0.5], a = sw / sh, b = tw / th;
    let w = 1, hh = 1;
    if (b < a) w = b / a; else hh = a / b;
    const left = Math.min(Math.max(fx - w / 2, 0), 1 - w), top = Math.min(Math.max(fy - hh / 2, 0), 1 - hh);
    Object.assign(win.style, { left: `${left * 100}%`, top: `${top * 100}%`, width: `${w * 100}%`, height: `${hh * 100}%` });
  }

  function drawChanges(r) {
    const c = r.cost;
    const boxes = r.proposals.map(() => h("input", { type: "checkbox", checked: true }));
    const keepList = h("div", { class: "keep" }, r.proposals.map((p, i) => h("label", {}, boxes[i], h("span", {}, p.label))));
    const keepBtn = h("button", { onclick: async () => {
      try {
        const k = await api("keep", { items: r.proposals.filter((_, i) => boxes[i].checked) });
        r.kept = k.kept.length; r.proposals = []; drawSide();
        toast(k.kept.length ? `Kept ${plural(k.kept.length, "preference")} for next time.` : "Nothing new to keep.");
      } catch (err) { toast(err.message, true); }
    } }, "Keep selected");
    return h("div", { class: "changes panel card-pad", style: { marginTop: "16px" } }, h("h3", {}, "What changed"),
      r.changes.length ? h("ul", {}, r.changes.map((t) => h("li", {}, t))) : h("p", { class: "muted" }, "Nothing changed."),
      h("p", { class: "muted small num" }, `Edit cost ${c.total}: ${plural(c.words, "word")} of speech, ${plural(c.settings, "setting")}, ${plural(c.spellings, "caption word")}.`),
      r.problems.length ? h("ul", { class: "report" }, r.problems.map((t) => h("li", { style: { color: "var(--red)" } }, t))) : null,
      r.proposals.length ? [h("h3", {}, "Remember for next time?"), keepList, keepBtn] : null,
      r.kept !== undefined ? h("p", { class: "small" }, h("a", { href: "#/remembers" }, "See what vidx remembers")) : null);
  }

  function drawChecks(pane) {
    if (!E.clip) { pane.append(h("p", { class: "muted small" }, "The caption check runs on the rendered clip.")); return; }
    const btn = h("button", { onclick: async () => {
      btn.disabled = true; btn.replaceChildren(h("span", { class: "spin" }), "Checking…");
      try { E.check = { text: (await api(`clips/${E.clipId}/check`, {})).report, by: "vidx" }; } catch (err) { toast(err.message, true); }
      drawSide();
    } }, E.check ? "Check again" : "Check captions");
    pane.append(h("div", { class: "form" }, h("p", { class: "muted small" },
      "Reads the burned-in captions with OCR and compares them with what is said. Takes about a minute per minute of video."), btn));
    if (E.check) {
      const lines = E.check.text.split("\n");
      pane.append(h("div", { class: "form", style: { marginTop: "14px" } }, h("h3", {}, E.check.by === "vidx" ? "Latest check" : `Checked by ${AGENTS[E.check.by] || "the agent"}`),
        h("ul", { class: "report" }, lines.map((l) => h("li", {}, l.replace(/^- /, ""))))));
    }
  }

  // ----- timeline -----
  function drawTimeline() {
    const lanes = { v: h("div", { class: "lane" }), a: h("div", { class: "lane" }), c: h("div", { class: "lane" }) };
    const tracks = h("div", { class: "tracks" }, [["V1", "v"], ["A1", "a"], ["CC", "c"]].map(([n, k]) => h("div", { class: "track" }, h("b", {}, n), lanes[k])));
    const segs = [];
    let total = 0, rough = false;
    if (E.clip) {
      E.clip.cuts.forEach((c, i) => segs.push({ k: i, t: c.t, d: c.e - c.s, label: `${i + 1} ${(c.words.filter((w) => w.k >= c.first && w.k <= c.last).slice(0, 6).map((w) => w.w).join(" ")) || ""}` }));
      if (E.clip.card) segs.push({ card: true, t: E.clip.card[0], d: E.clip.card[1] - E.clip.card[0], label: "End card" });
      total = E.clip.duration;
    } else if (E.picks) {
      let t = 0;
      shownPicks().forEach(([s, e], i) => {
        const first = (E.sentences || []).find((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s));
        segs.push({ k: i, t, d: e - s, label: `${i + 1} ${first ? first.text.split(" ").slice(0, 6).join(" ") : ""}` });
        t += e - s;
      });
      total = t; rough = E.stage === "rough";
    }
    const span = Math.max(total, (E.clip ? E.clip.settings.length : E.run?.length || E.target) || 0, 10) * 1.04;
    E.span = span;
    const pct = (t) => `${(100 * t) / span}%`;
    const grown = E.clip ? Infinity : E.tlDrawn ?? 0;  // clips drawn before keep their size; a new one grows in
    const growing = [];
    for (const s of segs) {
      const style = { left: pct(s.t), width: `calc(${pct(s.d)} - 2px)` };
      const start = !s.card && s.k >= grown && !calm.matches ? { left: pct(s.t), width: "0px" } : style;
      const v = h("button", { class: `clip v${s.card ? " card" : ""}${rough ? " rough" : ""}`, style: start, "data-k": s.k ?? -1, title: s.label,
        onclick: (e) => { e.stopPropagation(); selectPassage(s); } }, s.label);
      lanes.v.append(v);
      const a = s.card ? null : h("span", { class: `clip a${rough ? " rough" : ""}`, style: start });
      if (a) lanes.a.append(a);
      if (start !== style) growing.push([v, a, style]);
    }
    E.tlDrawn = E.clip ? 0 : segs.length;
    const width = Math.max(el.timeline.clientWidth - 68, innerWidth < 900 ? Math.round(span * 24) : 0);  // phones: 24 px a second
    const pxPerSec = width / span;
    for (const [s, e, text] of E.clip?.cues || []) {
      lanes.c.append(h("span", { class: "clip c", title: text, style: { left: pct(s), width: `calc(${pct(e - s)} - 2px)` } },
        caption(text, (e - s) * pxPerSec - 12)));
    }
    const step = span > 120 ? 20 : span > 60 ? 10 : span > 20 ? 5 : 2;
    const ruler = h("div", { class: "ruler" });
    for (let t = 0; t < span; t += step) ruler.append(h("span", { style: { left: pct(t) } }, `${t}s`));
    tracks.onclick = (e) => {
      if (!E.clip) return;
      const r = lanes.v.getBoundingClientRect();
      video.currentTime = Math.max(0, Math.min(video.duration || total, ((e.clientX - r.left) / r.width) * span));
    };
    lanes.v.append(h("span", { class: "playhead", id: "playhead", hidden: !E.clip }));
    const scroller = h("div", { class: "tl-scroll" }, h("div", { class: "tl-inner", style: { minWidth: `${width + 68}px` } }, ruler, tracks));
    const left = el.timeline.querySelector(".tl-scroll")?.scrollLeft || 0;
    el.timeline.replaceChildren(h("div", { class: "tl-head" }), scroller);
    scroller.scrollLeft = left;
    if (growing.length) {
      void scroller.offsetWidth;  // lay out the zero width first, so the change to full width transitions
      for (const [v, a, style] of growing) { Object.assign(v.style, style); if (a) Object.assign(a.style, style); }
    }
    drawTimelineHead();
    drawPlayhead();
  }
  function drawTimelineHead() {
    const head = el.timeline.querySelector(".tl-head");
    if (!head) return;
    const target = E.clip ? E.clip.settings.length : E.run?.length || E.target;
    const total = E.clip ? E.clip.duration : (shownPicks() || []).reduce((t, [s, e]) => t + e - s, 0);
    const parts = [h("b", { class: "num" }, secs(total)), target ? h("span", { class: "num" }, `of ${secs(target)}`) : null];
    if (!E.clip && E.picks) parts.push(h("span", {}, E.stage === "rough" ? "rough picks" : "planned, not rendered yet"));
    if (E.clip && E.dirty) {
      const speech = E.edit.cuts.filter((c) => !c.removed).reduce((t, c) => t + cutLength(c), 0);
      parts.push(h("span", { class: "over num" }, `unsaved changes, about ${secs(speech)} of speech`));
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
      const t = video.currentTime, cuts = E.clip.cuts;
      const i = cuts.findIndex((c, j) => t >= c.t && (j === cuts.length - 1 || t < cuts[j + 1].t));
      if (i >= 0 && t < cuts[i].t + (cuts[i].e - cuts[i].s)) {
        const src = cuts[i].s + (t - cuts[i].t);
        row = el.script.querySelector(`.passage[data-k="${i}"]`);
        for (const b of row ? row.querySelectorAll(".w.in") : []) { if (+b.dataset.s <= src + 0.04) word = b; else break; }
      }
    }
    if (word !== E.nowWord) { E.nowWord?.classList.remove("now"); word?.classList.add("now"); E.nowWord = word; }
    if (row !== E.nowRow) {
      E.nowRow?.classList.remove("playing"); row?.classList.add("playing"); E.nowRow = row;
      if (row && !video.paused) row.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
    }
  }
  function selectPassage(s) {
    if (s.card) { if (E.clip) video.currentTime = s.t; return; }
    E.selected = s.k;
    if (E.clip) { video.currentTime = s.t; E.scriptTab = "clip"; }
    drawScript();
    el.script.querySelector(`[data-k="${s.k}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // ----- actions -----
  async function saveEdit() {
    E.busy = true; drawTop();
    const set = E.edit.set;
    const body = {
      cuts: E.edit.cuts.filter((c) => !c.removed).map((c) => (c.first === null ? { s: c.s, e: c.e } : { first: c.first, last: c.last })),
      fixes: E.edit.fixes, note: E.edit.note,
      settings: { size: set.size, fit: set.fit, focus: set.focus, captions: set.captions,
                  end_card: set.end_card.map((x) => x.trim()).filter(Boolean), length: set.length ?? null },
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
      const r = await api("runs", { video: m.video_id, want: m.want, purpose: m.purpose, length: m.length, size: m.size, agent: m.agent });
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
  h("p", { class: "hint" }, "Runs use your own subscription through the agent's command line tool, with only vidx's tools allowed."))));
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
