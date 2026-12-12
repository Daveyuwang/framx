// The framx app: one page, hash routes. #/ home, #/new, #/run/<id>, #/clip/<id>, #/remembers, #/settings.
import {
  $, ACTIVE, AGENTS, RATIO, SHAPES,
  api, closePop, go, h, icon, loading, mins, plural, secs, shape, toast, topbar, when,
} from "./api.js";
import { editor } from "./editor.js";

let cleanup = null;
let routeSeq = 0;
async function runView(view, arg) {
  const seq = ++routeSeq;
  if (cleanup) { cleanup(); cleanup = null; }
  closePop();
  $("view").replaceChildren();
  const isCurrent = () => seq === routeSeq;
  try {
    const done = (await view(arg, isCurrent)) || null;
    if (!isCurrent()) {
      if (done) done();
      return;
    }
    cleanup = done;
  } catch (err) {
    if (!isCurrent()) return;
    $("view").replaceChildren(h("div", { class: "page narrow" },
      h("div", { class: "notice error" }, err.message),
      h("p", {}, h("a", { href: "#/" }, "Back to Home"))));
  }
}

// A view with unsaved work gives its cleanup a canLeave() that asks the user. Once they agree, the next
// route goes ahead without asking again. Each entry the app shows carries its place in history (state.i), so
// staying after Back, Forward or a typed address returns to the view's own entry and keeps history as it was.
let shown = null;
let shownAt = 0;
let restoring = false;
let leaveAgreed = false;
function mayLeave() {
  if (!leaveAgreed && cleanup?.canLeave && !cleanup.canLeave()) return false;
  leaveAgreed = true;
  return true;
}

// Ask before a link changes the address, so staying leaves history as it was.
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#"]');
  if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  if (a.getAttribute("href") !== location.hash && !mayLeave()) e.preventDefault();
});

async function route() {
  if (restoring) {  // the step back to the view's own entry after the user chose to stay
    restoring = false;
    if (location.href === shown) return;
  }
  // Back, Forward or a typed address have already moved: staying goes back to the view's entry.
  if (shown !== null && location.href !== shown && !mayLeave()) {
    // A new entry sits right after the view's own; give it that place now, so a later jump onto it is counted right.
    if (!Number.isInteger(history.state?.i)) history.replaceState({ ...history.state, i: shownAt + 1 }, "");
    restoring = true;
    history.go(shownAt - history.state.i || -1);
    return;
  }
  leaveAgreed = false;
  if (!Number.isInteger(history.state?.i)) history.replaceState({ ...history.state, i: shown === null ? 0 : shownAt + 1 }, "");
  shownAt = history.state.i;
  shown = location.href;
  const [page = "", id, panel] = location.hash.replace(/^#\/?/, "").split("/");
  const views = {
    "": home,
    new: brief,
    review: reviewCard,
    run: (x, isCurrent) => editor("run", x, undefined, isCurrent),
    clip: (x, isCurrent) => editor("clip", x, panel, isCurrent),
    remembers,
    settings,
  };
  const view = views[page] || home;
  await runView(view, id);
}

// Run the same self-contained card as chat, restricted to this one local clip.
async function reviewCard(id, isCurrent) {
  topbar({ crumb: [h("a", { href: "#/" }, "Library"), " / ", h("b", {}, "Review")] });
  const frame = h("iframe", { class: "review-frame", title: "Clip review", src: "/review-card.html" });
  let theme = "dark";
  const send = msg => frame.contentWindow?.postMessage({ jsonrpc: "2.0", ...msg }, location.origin);
  const modes = h("div", { class: "seg", role: "group", "aria-label": "Card theme" });
  for (const mode of ["dark", "light"]) {
    const button = h("button", { "aria-pressed": String(mode === theme), onclick: () => {
      theme = mode;
      for (const el of modes.children) el.setAttribute("aria-pressed", String(el === button));
      send({ method: "ui/notifications/host-context-changed", params: { theme } });
    } }, mode === "dark" ? "Dark" : "Light");
    modes.append(button);
  }
  const url = new URL(`/#/clip/${id}`, location.origin).href;
  const payload = async scrub => ({ ...await api(`clips/${id}/card?scrub=${Number(scrub)}`), editor_url: url });
  async function receive(event) {
    const m = event.data;
    if (!isCurrent() || event.source !== frame.contentWindow || event.origin !== location.origin || m?.jsonrpc !== "2.0") return;
    const reply = result => send({ id: m.id, result });
    try {
      if (m.method === "ui/initialize") {
        reply({ hostCapabilities: { serverTools: {} }, hostContext: { theme } });
        send({ method: "ui/notifications/tool-result", params: { structuredContent: await payload(false) } });
      } else if (m.method === "ui/notifications/size-changed") {
        frame.style.height = Math.ceil(m.params.height) + "px";
      } else if (m.method === "tools/call" && m.params.name === "framx_app_action") {
        const args = m.params.arguments;
        if (args.action === "open") {
          window.__framxStart = args.at ?? null;
          reply({ structuredContent: { opened: true } });
          go(`#/clip/${id}`);
        } else if (args.action === "done") {
          // Library reviews have no waiting chat session.
          reply({ structuredContent: { notified: 0 } });
          go("#/");
        } else if (args.action === "select") {
          reply({ structuredContent: await payload(!!args.scrub) });
        } else if (["confirm", "forget"].includes(args.action)) {
          await api(args.action, { id: args.id });
          reply({});
        }
      }
    } catch (err) {
      if (isCurrent()) {
        reply({ isError: true, content: [{ text: err.message }] });
        toast(err.message, true);
      }
    }
  }
  addEventListener("message", receive);
  $("view").replaceChildren(h("section", { class: "page review-page" },
    h("div", { class: "section-head" }, h("h1", {}, "Review"), modes), frame));
  return () => removeEventListener("message", receive);
}

// ---------- home ----------
let clipFilter = "all";

function clipLibrary(clips) {
  const state = (c) => c.issues == null ? "unchecked" : c.issues ? "issues" : "passed";
  const labels = { all: "All clips", issues: "Needs review", unchecked: "Unchecked", passed: "Checks passed" };
  const filters = h("select", { class: "clip-filter", "aria-label": "Filter clips by check result",
    onchange: (e) => { clipFilter = e.target.value; limit = 30; draw(); } },
    Object.entries(labels).map(([key, label]) => h("option", { value: key, selected: key === clipFilter }, label)));
  const search = h("input", { type: "search", placeholder: "Search clips", "aria-label": "Search clips",
    oninput: () => { limit = 30; draw(); } });
  const grid = h("div", { class: "clips" });
  const count = h("span", { class: "muted", role: "status" });
  const more = h("button", { class: "quiet", onclick: () => { limit += 30; draw(); } }, "Show more clips");
  let limit = 30;
  function draw() {
    const query = search.value.trim().toLowerCase();
    const matches = clips.filter(c => (clipFilter === "all" || state(c) === clipFilter) &&
      [c.name, c.purpose, c.source_name].some(s => s?.toLowerCase().includes(query)));
    count.textContent = plural(matches.length, "clip");
    more.hidden = limit >= matches.length;
    grid.replaceChildren(...matches.slice(0, limit).map((c) => {
      const status = state(c);
      return h("article", { class: "library-item" },
        h("a", { class: "tile", href: `#/clip/${c.id}${clipFilter === "all" ? "" : "/checks"}` },
        h("div", { class: "thumb" }, h("img", { src: `/api/clips/${c.id}/thumb?v=${c.time}`, alt: "", loading: "lazy" }),
          h("span", { class: "duration num" }, mins(Math.ceil(c.duration)))),
        h("b", { title: c.name }, c.name.replace(/\.[^.]+$/, "")),
        h("span", { class: "meta num" }, [shape(c.size), when(c.time)].join("   ·   ")),
        h("span", { class: "status-line" }, h("span", { class: `dot ${status === "issues" ? "warn" : status === "passed" ? "ok" : ""}` }),
          c.issues ? `${plural(c.issues, "issue")} to review` : labels[status])),
        h("a", { class: "quick-review", href: `#/review/${c.id}`, "aria-label": `Review card for ${c.name}` }, icon("film"), "Review"));
    }));
    if (!matches.length) grid.append(h("p", { class: "muted" }, query ? "No clips match your search." : {
      issues: "No checks have flagged an issue.", unchecked: "Every clip has been checked.", passed: "No clips have passed yet.",
    }[clipFilter]));
  }
  draw();
  return h("section", { class: "section library" }, h("div", { class: "section-head" }, h("h2", {}, "Recent clips"), count,
    h("label", { class: "library-search" }, icon("search"), search), filters),
    grid, h("div", {}, more));
}

async function home(_, isCurrent = () => true) {
  topbar({
    nav: "home",
    actions: [h("button", { class: "primary", "aria-label": "New clip", onclick: () => go("#/new") }, icon("plus"), h("span", { class: "label" }, "New clip"))],
  });
  loading("Clips");
  const d = await api("home");
  if (!isCurrent()) return;
  const ready = d.agents.filter((a) => a.ready);
  const working = d.runs.filter((r) => ACTIVE.includes(r.status));
  const page = h("div", { class: "page" });
  page.append(h("div", { class: "page-head" }, h("h1", {}, "Library")));
  if (!ready.length) {
    page.append(h("div", { class: "notice warn" }, h("span", {},
      "Bench and review mode: you can review clips, edit timelines, run checks and manage memory here, or drive framx from an external MCP harness (such as Antigravity) after running ",
      h("code", {}, "framx init"),
      ". To start runs from this page, install and sign in to Claude Code, Codex, DeepSeek Harness or OpenCode, then check again in ",
      h("a", { href: "#/settings" }, "Settings"), ".")));
  }
  if (working.length) {
    page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Working now")),
      h("div", { class: "panel" }, working.map((r) => h("a", { class: "runline", href: `#/run/${r.id}` },
        h("span", { class: "spin" }), h("span", {}, `${AGENTS[r.agent]} is ${r.status === "indexing" ? "indexing" : "cutting"} `,
          h("b", {}, r.purpose || r.video?.split("/").pop() || "a new scene")))))));
  }
  const waiting = d.runs.filter((r) => r.status === "waiting");
  if (waiting.length) {
    page.append(h("section", { class: "section" }, h("h2", {}, "Waiting for your reply"),
      h("div", { class: "panel" }, waiting.map((r) => h("a", { class: "runline", href: `#/run/${r.id}` },
        h("b", {}, r.purpose || r.output.split("/").pop()), h("span", {}, AGENTS[r.agent]))))));
  }
  if (!d.clips.length && !d.videos.length) {
    $("top").querySelector(".primary").classList.remove("primary");
    page.append(h("section", { class: "panel empty" }, h("h2", {}, "Make your first clip"),
      h("ol", {},
        h("li", {}, "Start with a description or choose a video on this Mac."),
        h("li", {}, "Say what the clip is for and how long it should be. Add music or more footage if you like."),
        h("li", {}, "Watch the agent build the edit, then change any word, clip or level before you render again.")),
      h("button", { class: "primary", onclick: () => go("#/new") }, icon("plus"), "New clip")));
    $("view").replaceChildren(page);
    return;
  }
  if (d.clips.length) page.append(clipLibrary(d.clips));
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Source videos"),
    h("span", { class: "muted" }, plural(d.videos.length, "video"))),
    d.videos.length ? h("div", { class: "rows" }, d.videos.map((v) => h("div", { class: "row" },
      h("img", { class: "thumb", src: `/api/videos/${v.id}/thumb`, alt: "", loading: "lazy" }),
      h("div", {}, h("b", {}, v.name), h("span", { class: "meta num" },
        `${mins(v.duration)}, ${v.size}, ${v.indexed ? (v.sentences ? `indexed, ${plural(v.sentences, "sentence")}` : "indexed by its shots") : "not indexed yet"}`)),
      h("button", { onclick: () => go(`#/new/${v.id}`) }, "Make a clip"))))
      : h("p", { class: "muted" }, "Videos you make clips from appear here.")));
  $("view").replaceChildren(page);
}

// ---------- brief ----------
async function brief(vid, isCurrent = () => true) {
  topbar({ crumb: [h("a", { href: "#/" }, "Home"), " / ", h("b", {}, "New clip")] });
  loading("New clip", true);
  const d = await api("home");
  if (!isCurrent()) return;
  const f = {
    video: vid || d.videos[0]?.id || null, want: "", purpose: "", length: 45, size: null, talk: true, music: null, more: [], count: 1,
    agent: (d.agents.find((a) => a.id === d.settings.agent && a.ready) || d.agents.find((a) => a.ready) || {}).id || null,
  };
  if (!f.video) f.length = 12;
  const purposes = [...new Set(d.clips.map((c) => c.purpose).filter(Boolean))];
  const videos = h("div", { class: "picker", role: "radiogroup", "aria-label": "Starting point" });
  const drawVideos = (list) => videos.replaceChildren(
    h("label", { class: "choice description" },
      h("input", { type: "radio", name: "video", value: "", checked: !f.video, onchange: () => selectSource(null) }),
      h("span", {}, h("b", {}, "Start from a description"), h("span", { class: "meta" }, "Your agent makes the material it needs."))),
    ...list.map((v) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "video", value: v.id, checked: v.id === f.video, onchange: () => selectSource(v.id) }),
    h("img", { src: `/api/videos/${v.id}/thumb`, alt: "" }),
    h("span", {}, h("b", {}, v.name), h("span", { class: "meta num" }, `${mins(v.duration)}, ${v.size}${v.indexed ? "" : ", indexes first (about a minute per 8 to 10 minutes)"}`)))));
  drawVideos(d.videos);
  const choose = h("button", {
    type: "button",
    onclick: async () => {
      choose.disabled = true;
      try {
        const r = await api("pick", {});
        if (r.video) { const list = (await api("home")).videos; selectSource(r.video.id); drawVideos(list); }
      } catch (err) { toast(err.message, true); }
      choose.disabled = false;
    },
  }, icon("file"), "Choose a file…");

  const wantLabel = h("span", { class: "field-label" });
  const wantBox = h("textarea", { oninput: (e) => { f.want = e.target.value; check(); } });
  const kind = h("div", { class: "seg", role: "group", "aria-label": "Edit by" });
  const kindHint = h("span", { class: "hint" });
  const editBy = h("div", { class: "field" }, h("span", { class: "field-label" }, "Edit by"), kind, kindHint);
  const propose = h("input", { type: "checkbox", onchange: () => check() });
  const proposalOption = h("label", { class: "inline" }, propose, "Show me a plan before making anything");
  const drawKind = () => {
    editBy.hidden = !f.video;
    proposalOption.hidden = !!f.video;
    wantBox.required = !f.video;
    if (!f.video) {
      wantLabel.textContent = "Describe the clip";
      wantBox.placeholder = "A rainy Paris street opens like a book to reveal a glass garden. Use Blender if available.";
      return;
    }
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
    const b = h("button", {
      type: "button",
      onclick: async () => {
        b.disabled = true;
        try { const r = await api("pick", { kind: what }); if (r.files.length) { take(r.files); drawExtras(); } }
        catch (err) { toast(err.message, true); }
        b.disabled = false;
      },
    }, icon(what === "music" ? "music" : "film"), label);
    return b;
  };
  const addMusic = picker("music", "Add music…", (files) => { f.music = files[0]; });
  const addMore = picker("more", "Add footage…", (files) => { f.more.push(...files.filter((x) => !f.more.some((m) => m.path === x.path))); });

  const lengthInput = h("input", {
    type: "number", min: 5, max: 600, step: 1, value: f.length, id: "len",
    oninput: (e) => { f.length = e.target.value; f.lengthTouched = true; drawChips(); },
  });
  const lengthHint = h("span", { class: "hint" });
  const chips = h("div", { class: "chips", role: "group", "aria-label": "Common lengths" });
  const drawChips = () => chips.replaceChildren(...(f.video ? [30, 45, 60, 90] : [6, 12, 15, 30]).map((n) => h("button", {
    type: "button", "aria-pressed": String(+f.length === n),
    onclick: () => { f.length = n; f.lengthTouched = true; lengthInput.value = n; drawChips(); },
  }, `${n} s`)));
  drawChips();
  const shapeHint = h("span", { class: "hint" });
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Shape" });
  const drawSeg = () => seg.replaceChildren(...[[null, "Your default"], ...SHAPES.filter(([v]) => f.video || v !== "source").map(([v]) => [v, v === "source" ? "Source" : RATIO[v]])]
    .map(([v, t]) => h("button", { type: "button", "aria-pressed": String(f.size === v), onclick: () => { f.size = v; drawSeg(); } }, t)));
  drawSeg();
  let hintTimer;
  let hintSeq = 0;
  const loadHint = () => {
    clearTimeout(hintTimer);
    const seq = ++hintSeq;
    hintTimer = setTimeout(async () => {
      const def = await api(`defaults?purpose=${encodeURIComponent(f.purpose)}`).catch(() => ({}));
      if (!isCurrent() || seq !== hintSeq) return;
      const at = def.group && def.group !== "every clip" ? `for ${def.group}` : "for this purpose";
      shapeHint.textContent = !f.video && (!def.size || def.size === "source") ? "New scenes default to 16:9." : def.size ? `Your default ${at}: ${shape(def.size)}, kept from a review.`
        : "Uses the source aspect ratio.";
      lengthHint.textContent = def.length ? `You usually keep about ${Math.round(def.length)} s ${at}.` : "";
      if (def.length && !f.lengthTouched && f.video) {
        f.length = Math.max(5, Math.min(600, Math.round(def.length)));
        lengthInput.value = f.length;
        drawChips();
      }
    }, 250);
  };
  loadHint();
  const agents = h("div", { class: "agents", role: "radiogroup", "aria-label": "Agent" }, d.agents.map((a) => h("label", { class: "agent" },
    h("input", { type: "radio", name: "agent", value: a.id, checked: a.id === f.agent, disabled: !a.ready, onchange: () => { f.agent = a.id; check(); } }),
    h("span", {}, h("b", {}, a.name), h("span", { class: "meta block" }, a.detail)))));
  const start = h("button", { class: "primary", type: "submit" }, "Make the clip");
  const count = h("div", { class: "seg", role: "group", "aria-label": "How many clips" });
  const drawCount = () => {
    count.replaceChildren(...[1, 2, 3, 4, 5].map((n) => h("button", {
      type: "button", "aria-pressed": String(f.count === n), onclick: () => { f.count = n; drawCount(); },
    }, String(n))));
    check();
  };
  const why = h("span", { class: "hint" });
  let sending = false;
  drawCount();
  function selectSource(video) {
    f.video = video;
    if (!video && f.size === "source") f.size = null;
    if (!f.lengthTouched) lengthInput.value = f.length = video ? 45 : 12;
    drawKind();
    drawSeg();
    drawChips();
    loadHint();
    check();
  }
  function check() {
    const missing = !f.video && !f.want.trim() ? "Describe the clip or choose a video." : !f.agent ? "No agent is ready. See Settings." : "";
    start.textContent = !f.video && propose.checked ? "Ask for a plan" : f.count > 1 ? `Make ${f.count} clips` : "Make the clip";
    start.disabled = sending || !!missing;
    why.textContent = missing;
  }
  const accessNote = d.settings.access === "own"
    ? ["Runs on your subscription under your agent's own permission settings. Change this in ", h("a", { href: "#/settings" }, "Settings"), "."]
    : ["Runs on your subscription with every tool your agent has (web, shell, files and MCP) without asking. Change this in ", h("a", { href: "#/settings" }, "Settings"), "."];

  const form = h("form", {
    class: "brief",
    onsubmit: async (e) => {
      e.preventDefault();
      if (start.disabled) return;
      sending = true;
      check();
      try {
        const r = await api("runs", {
          video: f.video, want: f.want, purpose: f.purpose, length: f.length, size: f.size, agent: f.agent,
          talk: !!f.video && f.talk, propose: !f.video && propose.checked, music: f.music?.path || null, more: f.more.map((m) => m.path), count: f.count,
        });
        if (isCurrent()) go(`#/run/${r.id}`);
      } catch (err) {
        if (isCurrent()) { toast(err.message, true); sending = false; check(); }
      }
    },
  },
  h("section", { class: "brief-main" },
  h("div", { class: "field" }, h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Starting point"), choose), videos),
  editBy,
  h("label", { class: "field" }, wantLabel, wantBox), proposalOption,
  h("div", { class: "field" }, h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Music and more footage"),
    h("span", { class: "inline" }, addMusic, addMore)), extras,
    h("span", { class: "hint" }, "Optional. Cut to the beat or keep the music under the dialogue.")),
  h("label", { class: "field" }, h("span", { class: "field-label" }, "Who is it for, and where will it go?"),
    h("input", {
      type: "text", list: "purposes", placeholder: "LinkedIn reel for managers", autocomplete: "off",
      oninput: (e) => { f.purpose = e.target.value; loadHint(); },
    }),
    h("datalist", { id: "purposes" }, purposes.map((p) => h("option", { value: p }))),
    h("span", { class: "hint" }, "Preferences are grouped by audience and purpose."))),
  h("section", { class: "brief-output", "aria-label": "Output" },
  h("div", { class: "field" }, h("label", { class: "field-label", for: "len" }, "Length in seconds"), h("div", { class: "inline" }, lengthInput, chips), lengthHint),
  h("div", { class: "field" }, h("span", { class: "field-label" }, "How many clips"), count,
    h("span", { class: "hint" }, "Each extra take adds render time.")),
  h("div", { class: "field" }, h("span", { class: "field-label" }, "Shape"), seg, shapeHint),
  h("div", { class: "field" }, h("span", { class: "field-label" }, "Agent"), agents, h("span", { class: "hint" }, ...accessNote)),
  h("div", { class: "go" }, start, why)));
  $("view").replaceChildren(h("div", { class: "page creation" }, h("div", { class: "page-head" }, h("h1", {}, "New clip")), form));
  return () => clearTimeout(hintTimer);
}

// ---------- what framx remembers ----------
async function remembers(_, isCurrent = () => true) {
  topbar({ nav: "remembers" });
  loading("What framx remembers", true);
  const d = await api("remembers");
  if (!isCurrent()) return;
  const p = d.profile;
  const purposes = d.purposes || [];
  const page = h("div", { class: "page narrow" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "What framx remembers"),
    h("p", {}, "What you kept after reviews, reference cuts, revision examples and rules, by platform. It stays on this Mac. Forget anything, and later edits stop using it."))));
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Edit cost per review"),
    h("span", { class: "muted" }, "how much you changed by hand; it should fall as framx learns")), costChart(d.edits, d.proposals)));
  const act = (label, path, ids, done) => h("button", {
    class: "quiet small",
    onclick: async () => {
      try { for (const id of ids) await api(path, { id }); toast(done); if (isCurrent()) route(); }
      catch (err) { toast(err.message, true); }
    },
  }, label);
  const row = (k, text, sub, ...buttons) => h("div", { class: "item" }, h("span", { class: "k" }, k),
    h("span", {}, text, sub ? h("span", { class: "for" }, sub) : null), h("span", { class: "row-actions" }, buttons));
  const section = (title, count, rows, empty, extraHead = null, beforeList = null) => h("section", { class: "section" },
    h("div", { class: "section-head" }, h("h2", {}, title), h("span", { class: "muted" }, String(count)), extraHead),
    beforeList,
    rows.length ? h("div", { class: "items panel", style: { padding: "0 16px" } }, rows) : h("p", { class: "muted small" }, empty));

  const purposeList = h("datalist", { id: "remember-purposes" }, purposes.map((x) => h("option", { value: x })));
  page.append(purposeList);

  // Reference cuts & revision examples
  const examples = d.examples || [];
  let importOpen = false;
  let importPath = "";
  const importForm = h("form", { class: "panel card-pad inline-form", hidden: true });
  const importBtn = h("button", {
    type: "button", class: "quiet small",
    onclick: () => { importOpen = !importOpen; importForm.hidden = !importOpen; },
  }, icon("plus"), "Add reference clip…");
  const fileLabel = h("span", { class: "small muted" }, "No file chosen yet.");
  const pickRef = h("button", {
    type: "button", class: "small",
    onclick: async () => {
      pickRef.disabled = true;
      try {
        const r = await api("pick", { kind: "reference" });
        const picked = r.files?.[0];
        if (picked) { importPath = picked.path; fileLabel.textContent = picked.name; saveRef.disabled = false; }
      } catch (err) { toast(err.message, true); }
      pickRef.disabled = false;
    },
  }, icon("file"), "Choose a video…");
  const refPurpose = h("input", { type: "text", list: "remember-purposes", placeholder: "LinkedIn reel for managers", "aria-label": "Purpose" });
  const refNote = h("input", { type: "text", placeholder: "Why this clip works (optional)", "aria-label": "Why this clip works" });
  const saveRef = h("button", { type: "submit", class: "primary small", disabled: true }, "Save reference");
  importForm.append(
    h("div", { class: "field-row" }, pickRef, fileLabel),
    h("div", { class: "two" },
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Purpose"), refPurpose),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Note"), refNote)),
    h("div", { class: "inline" }, saveRef, h("span", { class: "hint" }, "Indexes the clip locally on this Mac to learn its hook, pacing and structure.")));
  importForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!importPath) return;
    saveRef.disabled = true;
    saveRef.textContent = "Indexing…";
    try {
      await api("examples", { path: importPath, purpose: refPurpose.value.trim(), note: refNote.value.trim() });
      toast("Saved reference clip.");
      if (isCurrent()) route();
    } catch (err) {
      toast(err.message, true);
      if (isCurrent()) {
        saveRef.disabled = false;
        saveRef.textContent = "Save reference";
      }
    }
  });
  const at = (r) => (r.group === "every clip" ? "for every clip" : `for ${r.group}`);
  const exampleRows = examples.map((x) => {
    if (x.example_kind === "cut") {
      const name = x.name || (x.output ? x.output.split("/").pop() : "Clip");
      const meta = [x.duration ? secs(x.duration) : null, x.size ? shape(x.size) : null, x.imported ? "imported" : null].filter(Boolean).join(", ");
      const head = x.clip_id
        ? [h("a", { href: `#/clip/${x.clip_id}` }, name), meta ? ` (${meta})` : ""]
        : [`${name}${meta ? ` (${meta})` : ""}`];
      const dig = x.digest || {};
      const quote = dig.mode === "speech" ? (dig.opening ? `“${dig.opening}”` : "") : (dig.summary || "");
      const body = h("span", {}, ...head,
        quote ? h("span", { class: "example-quote" }, quote) : null,
        x.note ? h("span", { class: "example-quote" }, `Note: ${x.note}`) : null);
      return row(x.id, body, `Reference cut, ${at(x)}`, act("Forget", "forget", [x.id], `Forgot ${x.id}.`));
    }
    const title = x.instruction ? `Revision: “${x.instruction}”` : "Revision example";
    const span = x.seconds?.before != null && x.seconds?.after != null ? `${secs(x.seconds.before)} -> ${secs(x.seconds.after)}` : "";
    const detail = (x.highlights || []).slice(0, 2).join("; ");
    const body = h("span", {}, title,
      detail ? h("span", { class: "example-quote" }, detail) : null);
    return row(x.id, body, [span, at(x)].filter(Boolean).join(", "), act("Forget", "forget", [x.id], `Forgot ${x.id}.`));
  });
  page.append(section("Reference cuts and examples", exampleRows.length, exampleRows,
    "None yet. Mark a clip as a reference in the editor, keep a revision after saving, or import a finished clip you like.",
    importBtn, importForm));

  const defaults = (d.defaults || []).map((x) => row(x.id, x.text, x.sub,
    act("Forget", "forget", x.ids, x.field === "length" ? `Forgot the length ${x.sub.split(",")[0]}.` : `Forgot ${x.id}.`)));
  const rules = p.rules.filter((r) => r.active);
  const tentative = p.rules.filter((r) => !r.active);
  page.append(section("Settings by platform", defaults.length, defaults,
    "None yet. When you change a clip's shape, fill, captions, end card, beat snapping or length in a review, framx offers to keep it for that platform."));

  // Rules with inline add form
  let ruleOpen = false;
  const ruleForm = h("form", { class: "panel card-pad inline-form", hidden: true });
  const addRuleBtn = h("button", {
    type: "button", class: "quiet small",
    onclick: () => { ruleOpen = !ruleOpen; ruleForm.hidden = !ruleOpen; if (ruleOpen) ruleText.focus(); },
  }, icon("plus"), "Add rule");
  const rulePurpose = h("input", { type: "text", list: "remember-purposes", placeholder: "LinkedIn reel (blank for every clip)", "aria-label": "Purpose" });
  const ruleText = h("input", { type: "text", placeholder: "Open on the main story and cut greetings.", "aria-label": "Rule" });
  const saveRule = h("button", { type: "submit", class: "primary small" }, "Remember");
  ruleForm.append(
    h("div", { class: "two" },
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Purpose"), rulePurpose),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Rule"), ruleText)),
    h("div", {}, saveRule));
  ruleForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!ruleText.value.trim()) return;
    saveRule.disabled = true;
    try {
      await api("rules", { text: ruleText.value.trim(), purpose: rulePurpose.value.trim() });
      toast("Rule saved.");
      if (isCurrent()) route();
    } catch (err) {
      toast(err.message, true);
      if (isCurrent()) saveRule.disabled = false;
    }
  });
  page.append(section("Rules", rules.length, rules.map((r) => row(r.id, r.text,
    `${at(r)}, ${r.confirmed || !r.support ? "you confirmed it" : `seen in ${plural(r.videos, "video")}`}`,
    act("Forget", "forget", [r.id], `Forgot ${r.id}.`))),
    "None yet. Rules come from your notes, from what you confirm with the agent, and from changes you make in two different videos.",
    addRuleBtn, ruleForm));

  // Suggestions, tentative rules, and recurring check lessons
  const suggestions = d.suggestions || [];
  const lessons = d.lessons || [];
  const suggestionRows = [
    ...suggestions.map((s) => {
      const keepSug = s.kind === "notice" ? null : h("button", {
        class: "quiet small",
        onclick: async () => {
          try {
            if (s.kind === "length") await api("answer", { purpose: s.purpose, seconds: s.seconds });
            else await api("keep", { items: [s.item] });
            toast("Kept for future clips.");
            if (isCurrent()) route();
          } catch (err) { toast(err.message, true); }
        },
      }, "Keep");
      const dismissSug = h("button", {
        class: "quiet small",
        onclick: async () => {
          try { await api("suggestions/dismiss", { key: s.key }); toast("Dismissed."); if (isCurrent()) route(); }
          catch (err) { toast(err.message, true); }
        },
      }, "Dismiss");
      return row("pat", s.label, s.evidence, keepSug, dismissSug);
    }),
    ...tentative.map((r) => row(r.id, r.text,
      `${at(r)}, seen in one video so far: not used until another review shows it, or you keep it`,
      act("Keep", "confirm", [r.id], `Kept ${r.id}: it applies from now on.`),
      act("Forget", "forget", [r.id], `Forgot ${r.id}.`))),
    ...lessons.map((l) => row("chk", `Check pattern: ${l.label}`,
      `left unfixed in ${l.left} of ${plural(l.found, "video")}${l.pattern ? ", agent warned before planning" : ""}`)),
  ];
  if (suggestionRows.length) {
    page.append(section("Suggestions and checks", suggestionRows.length, suggestionRows, ""));
  }
  const accepted = (d.accepted || []).map((x) => row(x.id, x.clip_id ? h("a", { href: `#/clip/${x.clip_id}` }, x.text) : x.text,
    x.scope === "purpose" ? "the check lists it as accepted in later clips like this" : "for that render only",
    act("Forget", "forget", [x.id], `Forgot ${x.id}. The check lists the problem again.`)));
  if (accepted.length) page.append(section("Problems you accepted", accepted.length, accepted, ""));
  page.append(section("Spellings", p.glossary.length, p.glossary.map((g) => row(g.id, `Spell “${g.term}”`, "in every video",
    act("Forget", "forget", [g.id], `Forgot ${g.id}.`))),
    "None yet. Fix a caption word in a review and framx offers to keep the spelling."));
  $("view").replaceChildren(page);
}

function costChart(rows, propStats) {
  if (!rows.length) return h("p", { class: "muted small" }, "No reviews yet. Change a clip and save it, and the cost of each review shows here.");
  const W = 640, H = 180, L = 36, B = 24;
  const max = Math.max(...rows.map((r) => r.cost.total), 1);
  const slot = (W - L - 8) / rows.length;
  const gap = slot > 6 ? 4 : slot > 2 ? 1 : 0;
  const bw = Math.min(28, Math.max(1, slot - gap));
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Edit cost of ${rows.length} reviews, latest ${rows[rows.length - 1].cost.total}`);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text !== undefined) n.textContent = text;
    svg.append(n);
  };
  add("line", { x1: L, x2: W, y1: H - B, y2: H - B, class: "axis" });
  for (const v of [0, Math.round(max / 2), max]) {
    add("text", { x: L - 6, y: H - B - (v / max) * (H - B - 12) + 4, "text-anchor": "end" }, String(v));
  }
  rows.forEach((r, i) => {
    const x = L + 6 + i * (bw + gap);
    const bh = Math.max(2, (r.cost.total / max) * (H - B - 12));
    add("rect", { x, y: H - B - bh, width: bw, height: bh, rx: 3, class: `bar${i === rows.length - 1 ? " last" : ""}` });
    if (rows.length <= 16 || i % Math.ceil(rows.length / 16) === 0) {
      add("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle" }, String(i + 1));
    }
  });
  const last = rows[rows.length - 1];
  const avg = (xs) => Math.round(xs.reduce((a, b) => a + b.cost.total, 0) / xs.length);
  const trend = rows.length >= 6 ? ` First 3 averaged ${avg(rows.slice(0, 3))}, latest 3 averaged ${avg(rows.slice(-3))}.` : "";
  const props = propStats?.total ? ` Proposed edits accepted: ${propStats.accepted} of ${propStats.total}.` : "";
  return h("div", { class: "chart panel card-pad" }, svg, h("p", { class: "small muted num" },
    `Latest: ${last.cost.total} (${plural(last.cost.words, "word")} of speech, ${plural(last.cost.settings, "setting")}, ${plural(last.cost.spellings, "caption word")}) on ${last.name}.${trend}${props} `,
    "The cost counts words of speech you added or removed, settings you changed and caption words you fixed."));
}

// ---------- settings ----------
async function settings(fresh, isCurrent = () => true) {
  topbar({ nav: "settings" });
  loading("Settings", true);
  const d = await api(`about${fresh ? "?fresh=1" : ""}`);
  if (!isCurrent()) return;
  const reveal = (path) => h("button", { class: "quiet small", onclick: () => api("reveal", { path }).catch((err) => toast(err.message, true)) }, icon("folder"), "Show");
  const page = h("div", { class: "page narrow" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Settings"),
    h("p", {}, `framx ${d.version}. Everything runs on this Mac except the agent itself, the optional cloud listener and the optional generator.`))));
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Agents"),
    h("button", { class: "quiet small", onclick: () => runView(settings, true) }, "Check again")),
  h("div", { class: "panel card-pad" }, h("div", { class: "items" }, d.agents.map((a) => h("div", { class: "status-row" },
    h("span", { class: `dot ${a.ready ? "ok" : a.path ? "warn" : "bad"}` }),
    h("span", {}, h("b", {}, a.name), h("span", { class: "meta block" }, a.detail),
      d.models?.[a.id] ? h("span", { class: "meta block" }, `Runs on ${d.models[a.id].model || "its default model"} (${d.models[a.id].from})`) : null,
      a.path ? h("span", { class: "meta block" }, `${a.version || ""} at ${a.path}`) : null)))),
  h("div", { class: "setrow" }, h("span", { class: "field-label" }, "Start new clips with"),
    h("div", { class: "seg", role: "group", "aria-label": "Default agent" }, d.agents.map((a) => h("button", {
      type: "button", "aria-pressed": String(d.settings.agent === a.id),
      onclick: async () => {
        try { await api("settings", { agent: a.id }); toast(`New clips start with ${a.name}.`); if (isCurrent()) route(); }
        catch (err) { toast(err.message, true); }
      },
    }, a.name)))),
  h("p", { class: "hint" }, "Runs use your own subscription through the agent's command line tool, with its own tools, skills and MCP servers as well as framx's."),
  h("div", { class: "setrow" }, h("span", { class: "field-label" }, "What the agent may do"),
    h("div", { class: "seg", role: "group", "aria-label": "What the agent may do" }, [["full", "Everything"], ["own", "What my agent settings allow"]].map(([v, label]) =>
      h("button", {
        type: "button", "aria-pressed": String(d.settings.access === v),
        onclick: async () => {
          try {
            await api("settings", { access: v });
            toast(v === "full" ? "Runs may use every tool the agent has." : "Runs follow your agent's own permission settings.");
            if (isCurrent()) route();
          } catch (err) { toast(err.message, true); }
        },
      }, label)))),
  h("p", { class: "hint" }, d.settings.access === "own"
    ? "Runs may use only what your agent's own settings allow without asking; nobody is there to approve the rest, so it is refused."
    : "Runs may use every tool the agent has without asking: searching and downloading material, running commands and generators, writing files. Nobody approves each step, so give the agent briefs you would trust it with."))));
  const c = d.cloud;
  page.append(h("section", { class: "section" }, h("h2", {}, "Cloud listener"), h("div", { class: "panel card-pad" },
    h("div", { class: "status-line" }, h("span", { class: `dot ${c.configured ? "ok" : ""}` }), c.configured ? `On: ${c.model} at ${c.host}` : "Off"),
    h("p", { class: "small" }, c.configured
      ? "When the two transcriptions framx makes on this Mac disagree, it sends just those short stretches of audio, a second either side, to this listener. Indexing reports how many seconds went."
      : c.error ? c.error : "Everything stays on this Mac. To let a cloud model settle words the two local transcriptions disagree on, start framx with FRAMX_CLOUD_BASE_URL, FRAMX_CLOUD_API_KEY and FRAMX_CLOUD_MODEL set."))));
  const g = d.generator || {};
  const lim = g.limits || {};
  page.append(h("section", { class: "section" }, h("h2", {}, "Generator"), h("div", { class: "panel card-pad" },
    h("div", { class: "status-line" }, h("span", { class: `dot ${g.configured ? "ok" : ""}` }), g.configured ? `On: ${g.image_model} and ${g.video_model} at ${g.host}` : "Off"),
    h("p", { class: "small" }, g.configured
      ? `Agents can make pictures and short video shots for an edit, saved with a record of how each was made. Limits: ${lim.images} pictures and ${lim.video_seconds} s of video per clip's material folder, ${lim.daily_images} pictures and ${lim.daily_video_seconds} s a day. Drafts count too. The account's balance is the real limit.`
      : g.error ? g.error : "Off. To let agents make pictures and video shots for an edit, start framx with FRAMX_GEN_API_KEY set (see the README); FRAMX_GEN_LIMIT caps how many."))));
  page.append(h("section", { class: "section" }, h("h2", {}, "Where things are"), h("div", { class: "panel card-pad kv" },
    h("span", {}, "New clips"), h("code", {}, d.settings.clips), reveal(d.settings.clips),
    h("span", {}, "Preferences and reviews"), h("code", {}, d.data), reveal(d.data),
    h("span", {}, "Transcripts and renders"), h("code", {}, d.cache), h("span"))));
  $("view").replaceChildren(page);
}

// The key reached us in the address; the server set a cookie, so drop it from the address bar.
const _params = new URLSearchParams(location.search);
window.__framxEid = _params.get("eid") || "";
window.__framxLaunch = _params.get("launch");
window.__framxStart = _params.get("start");
if (_params.has("k")) {
  _params.delete("k");
  _params.delete("launch");
  _params.delete("start");
  const query = _params.toString();
  history.replaceState(null, "", location.pathname + (query ? "?" + query : "") + location.hash);
}
addEventListener("hashchange", route);
route();
