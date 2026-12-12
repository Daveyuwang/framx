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
  const send = msg => frame.contentWindow?.postMessage({ jsonrpc: "2.0", ...msg }, location.origin);
  const url = new URL(`/#/clip/${id}`, location.origin).href;
  const payload = async scrub => ({ ...await api(`clips/${id}/card?scrub=${Number(scrub)}`), editor_url: url, localClip: id });
  async function receive(event) {
    const m = event.data;
    if (!isCurrent() || event.source !== frame.contentWindow || event.origin !== location.origin || m?.jsonrpc !== "2.0") return;
    const reply = result => send({ id: m.id, result });
    try {
      if (m.method === "ui/initialize") {
        reply({ hostCapabilities: { serverTools: {} }, hostContext: { theme: "dark" } });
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
    h("h1", {}, "Review"), frame));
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
  const memoryHint = h("details", { class: "brief-memory", hidden: true });
  let hintTimer;
  let hintSeq = 0;
  const loadHint = () => {
    clearTimeout(hintTimer);
    const seq = ++hintSeq;
    memoryHint.hidden = true;
    lengthHint.textContent = shapeHint.textContent = "";
    if (!f.lengthTouched && f.video) {
      lengthInput.value = f.length = 45;
      drawChips();
    }
    hintTimer = setTimeout(async () => {
      const def = await api(`defaults?purpose=${encodeURIComponent(f.purpose)}`).catch(() => ({}));
      if (!isCurrent() || seq !== hintSeq) return;
      if (def.rules?.length) {
        memoryHint.replaceChildren(h("summary", {}, plural(def.rules.length, "saved rule") + " in the agent brief"),
          h("ul", {}, def.rules.map(text => h("li", {}, text))));
        memoryHint.hidden = false;
      }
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
    h("span", { class: "hint" }, "Preferences are grouped by audience and purpose.")), memoryHint),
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

// ---------- memory ----------
async function remembers(view, isCurrent = () => true) {
  topbar({ nav: "remembers" });
  loading("Memory", true);
  const d = await api("remembers");
  if (!isCurrent()) return;
  const p = d.profile;
  const rules = p.rules.filter(r => r.active || r.paused);
  const tentative = p.rules.filter(r => !r.active && !r.paused);
  const sections = [
    ["saved", "Saved", "bookmark", rules.length + d.defaults.length + p.glossary.length],
    ["suggestions", "Suggestions", "bulb", d.suggestions.length + tentative.length],
    ["references", "References", "film", d.examples.length],
    ["activity", "Activity", "history", d.edits.length],
  ];
  const section = sections.find(s => s[0] === view) || sections[0];
  const nav = h("nav", { class: "mem-nav", "aria-label": "Memory sections" },
    sections.map(([id, title, glyph, count]) => h("a", {
      href: id === "saved" ? "#/remembers" : "#/remembers/" + id,
      "aria-current": section[0] === id ? "page" : null,
    }, icon(glyph), title, h("span", { class: "num" }, String(count)))));
  const main = h("div", { class: "mem-content" });
  const page = h("div", { class: "page memory" },
    h("div", { class: "page-head" }, h("h1", {}, "Memory"),
      h("p", {}, "See what your agent has learned and choose what to keep.")),
    h("div", { class: "mem-layout" },
      h("aside", {}, nav, h("details", { class: "mem-info" }, h("summary", {}, "How memory works"),
        h("p", {}, "Preferences and review history are stored on this Mac. Relevant preferences can be shared with your editing agent."),
        h("p", {}, "Your agent can save a pattern from your reviews. It applies after two different source videos support it, or when you choose Keep. Your brief comes first. Suggested settings need approval."),
        h("p", {}, "Pausing a rule leaves it here for later. Forgetting a preference removes it from future edits. Review history is kept separately."))),
      main),
    h("datalist", { id: "remember-purposes" }, d.purposes.map(value => h("option", { value }))));
  const rows = [];
  let busy = false;
  const paths = ids => [...new Set(ids || [])].map(id => d.evidence?.[id]).filter(Boolean);
  const link = x => x.clip_id ? h("a", { href: "#/clip/" + x.clip_id }, x.name) : x.name;
  function proof(ids) {
    const list = paths(ids);
    if (!list.length) return null;
    return h("details", { class: "mem-proof" }, h("summary", {}, plural(list.length, "review")),
      list.map(x => h("div", {}, link(x), h("span", { class: "num" }, x.time))));
  }
  async function save(button, path, body, message, focusKey) {
    if (busy || !isCurrent()) return;
    busy = button.disabled = true;
    try {
      await api(path, body);
      if (!isCurrent()) return;
      const y = window.scrollY, here = location.hash;
      const query = main.querySelector("input[type=search]")?.value;
      const group = main.querySelector(".mem-filter select")?.value;
      toast(message);
      await route();
      if (location.hash !== here) return;
      const search = document.querySelector(".mem-filter input");
      const scope = document.querySelector(".mem-filter select");
      if (search && (query || group)) {
        search.value = query || "";
        if (scope && [...scope.options].some(o => o.value === group)) scope.value = group;
        search.oninput();
      }
      const item = [...document.querySelectorAll(".mem-row:not([hidden])")].find(el => el.dataset.key === focusKey);
      (item || document.querySelector(".mem-content h2"))?.focus({ preventScroll: true });
      window.scrollTo(0, y);
    } catch (err) {
      if (isCurrent()) toast(err.message, true);
    } finally {
      busy = button.disabled = false;
    }
  }
  const action = (label, path, body, message, key) => h("button", { type: "button", class: "quiet",
    onclick: e => save(e.currentTarget, path, body, message, key) }, label);
  const ruleAction = (rule, label, op, message) => action(label, "rules/" + rule.id,
    { action: op, version: rule.version }, message, rule.id);
  function forget(x) {
    const button = h("button", { type: "button", class: "quiet", onclick: () => {
      const group = button.parentElement;
      const cancel = h("button", { class: "quiet", onclick: () => { group.replaceChildren(...old); button.focus(); } }, "Cancel");
      const old = [...group.childNodes];
      const remove = x.version ? ruleAction(x, "Forget now", "forget", "Rule removed.")
        : action("Forget now", "forget", x.ids ? { ids: x.ids } : { id: x.id }, "Removed from memory.");
      remove.className = "remove-memory";
      group.replaceChildren(cancel, remove);
      cancel.focus();
    } }, "Forget");
    return button;
  }
  function row({ key, title, info, group, reviews, actions, image, paused }) {
    const item = h("article", { class: "mem-row", "data-key": key, tabindex: -1 },
      image, h("div", { class: "mem-summary" }, h("div", { class: "mem-title" }, title),
        h("div", { class: "mem-meta" }, paused ? h("span", { class: "paused" }, "Paused") : null,
          group ? h("span", { class: "scope" }, group === "every clip" ? "Every clip" : group) : null, info, proof(reviews))),
      actions?.length ? h("div", { class: "mem-actions" }, actions) : null);
    rows.push({ item, group, text: item.querySelector(".mem-summary").textContent.toLowerCase() });
    return item;
  }
  function list(title, items, { closed = false } = {}) {
    if (!items.length) return;
    const header = h(closed ? "summary" : "h3", {}, title, h("span", { class: "num" }, String(items.length)));
    main.append(h(closed ? "details" : "section", { class: "mem-group" }, header, h("div", { class: "mem-list" }, items)));
  }
  function empty(title, body) {
    main.append(h("div", { class: "mem-empty" }, icon(section[2]), h("h3", {}, title), h("p", {}, body)));
  }
  const head = h("div", { class: "mem-head" }, h("h2", { tabindex: -1 }, {
    saved: "Preferences", suggestions: "Suggestions", references: "Reference cuts", activity: "Review activity",
  }[section[0]]));
  main.append(head);

  function ruleForm(rule, trigger, starters = false) {
    const purpose = h("input", { type: "text", list: "remember-purposes", maxlength: 200,
      placeholder: "Every clip", value: rule?.purpose || "" });
    const text = h("textarea", { rows: 3, required: true, maxlength: 500,
      placeholder: "Describe a choice you want framx to repeat.", value: rule?.text || "" });
    const submit = h("button", { type: "submit", class: "primary", disabled: true }, rule ? "Save changes" : "Save rule");
    const close = () => {
      if (busy) return;
      form.remove();
      main.querySelectorAll("[inert]").forEach(el => el.inert = false);
      const intro = main.querySelector(".mem-empty");
      if (intro) intro.hidden = false;
      trigger.hidden = false;
      trigger.focus();
    };
    const validate = () => {
      submit.disabled = !text.value.trim() || busy;
      form.dataset.dirty = String(text.value !== (rule?.text || "") || purpose.value !== (rule?.purpose || ""));
    };
    const form = h("form", { class: "mem-form", oninput: validate,
      onkeydown: e => {
        if (e.key === "Escape") { e.preventDefault(); close(); }
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !submit.disabled) form.requestSubmit();
      },
      onsubmit: e => {
        e.preventDefault();
        if (!text.value.trim()) return;
        save(submit, rule ? "rules/" + rule.id : "rules", { text: text.value.trim(), purpose: purpose.value.trim(),
          action: "edit", version: rule?.version }, rule?.paused ? "Changes saved. Rule still paused." : "Rule saved.", rule?.id);
      } },
      h("h3", {}, rule ? "Edit rule" : "New rule"),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Rule"), text),
      starters ? h("div", { class: "mem-starters" }, [
        ["Opening", "Start on the strongest line and cut the greeting."],
        ["Audio", "Keep dialogue clear and lower music under speech."],
        ["Ending", "End on the last shot without a title card."],
      ].map(([label, example]) => h("button", { type: "button", onclick: () => {
        text.value = [text.value.trim(), example].filter(Boolean).join(" ").slice(0, 500);
        validate(); text.focus();
      } }, icon("plus"), label))) : null,
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Purpose (optional)"), purpose,
        h("span", { class: "hint" }, "Name a platform or audience to limit where the rule applies.")),
      h("div", { class: "mem-actions" }, h("button", { type: "button", class: "quiet", onclick: close }, "Cancel"), submit));
    trigger.hidden = true;
    // Keep a second action from redrawing the list while a rule is being edited.
    main.querySelectorAll(".mem-head, .mem-filter, .mem-row > .mem-actions").forEach(el => el.inert = true);
    validate();
    return form;
  }

  function renderRule(r) {
    const edit = h("button", { class: "quiet", onclick: () => {
      const item = edit.closest(".mem-row");
      item.append(ruleForm(r, edit));
      item.querySelector("textarea").focus();
    } }, "Edit");
    const active = r.active || r.paused;
    const control = !active ? ruleAction(r, "Keep", "confirm", "Rule confirmed.")
      : r.paused ? ruleAction(r, "Resume", "resume", "Rule resumed.") : ruleAction(r, "Pause", "pause", "Rule paused.");
    return row({ key: r.id, title: r.text, group: r.group, paused: r.paused, reviews: r.support,
      info: r.stated ? (r.from === "note" ? "Added by you" : "Confirmed") :
        r.active ? "Learned by your agent" : r.paused ? null : "Not applied yet",
      actions: [control, edit, forget(r)] });
  }

  if (section[0] === "saved") {
    const create = h("button", { class: "primary", onclick: () => {
      const intro = main.querySelector(".mem-empty");
      if (intro) intro.hidden = true;
      const form = ruleForm(null, create, !section[3]);
      head.after(form);
      form.querySelector("textarea").focus();
    } }, icon("plus"), "Add rule");
    head.append(create);
    if (!section[3]) {
      empty("Your agent can learn as you edit", "Review clips as usual. When you make the same choice across two source videos, your agent can save it as a rule. You can also add a rule anytime.");
      if (sections[1][3]) main.lastElementChild.append(h("a", { href: "#/remembers/suggestions" },
        "View " + plural(sections[1][3], "suggestion")));
    }
    list("Rules", rules.slice().reverse().map(renderRule));
    list("Settings", d.defaults.map(x => row({ key: x.id, title: x.text, group: x.group,
      reviews: p.defaults.filter(v => x.ids.includes(v.id)).flatMap(v => v.support || [v.edit]),
      info: x.field === "length" ? x.sub.split(", ").slice(1).join(", ") : null, actions: [forget(x)] })));
    list("Spellings", p.glossary.map(x => row({ key: x.id, title: x.term, info: x.was ? "Corrected from " + x.was : "All captions",
      group: "every clip", reviews: [x.edit], actions: [forget(x)] })));
  } else if (section[0] === "suggestions") {
    const suggestion = s => {
      const decide = (label, op, message) => action(label, "suggestions/decide",
        { key: s.key, version: s.version, action: op }, message, s.key);
      return row({ key: s.key, title: s.label, group: s.group, info: s.evidence, reviews: s.reviews,
        actions: s.dismissed ? [decide("Restore", "restore", "Suggestion restored.")] : [
          s.kind !== "notice" ? decide("Keep", "keep", "Saved to preferences.") : null,
          decide("Dismiss", "dismiss", "Suggestion dismissed.")] });
    };
    main.append(h("p", { class: "muted" }, "Your agent can learn rules from two different videos. Choose Keep to apply a rule sooner or save a suggested setting."));
    list("From your edits", d.suggestions.map(suggestion));
    list("Proposed rules", tentative.map(renderRule));
    if (!section[3]) empty("You’re caught up", "Repeated changes to different source videos will appear here for review.");
    list("Dismissed", (d.dismissed || []).map(suggestion), { closed: true });
  } else if (section[0] === "references") {
    referenceForm();
    list("Saved examples", d.examples.slice().reverse().map(x => {
      const cut = x.example_kind === "cut";
      const title = cut ? link({ ...x, name: x.name || x.output?.split("/").pop() || "Clip" }) : x.instruction || "Revision";
      const detail = cut ? x.note || x.digest?.opening || x.digest?.summary : (x.highlights || []).slice(0, 2).join(" · ");
      const info = cut ? [x.duration && secs(x.duration), x.size && shape(x.size), x.imported && "Imported"].filter(Boolean).join(" · ")
        : x.seconds?.before != null ? secs(x.seconds.before) + " → " + secs(x.seconds.after) : "Revision example";
      return row({ key: x.id, title: [title, detail ? h("p", {}, detail) : null], group: x.group, info,
        image: x.clip_id ? h("img", { src: "/api/clips/" + x.clip_id + "/thumb", alt: "", loading: "lazy" }) : null,
        actions: [forget(x)] });
    }));
    if (!d.examples.length) empty("Give your agent an example", "Import a finished video or choose Use as reference in the editor. Add a note about its pacing, framing or sound.");
  } else {
    if (d.edits.length) main.append(costChart(d.edits.slice(-40), d.proposals));
    else empty("No manual reviews yet", "After you edit and save a clip, you’ll see what changed here.");
    list("Recurring checks", d.lessons.map(x => row({ title: x.label,
      info: "Unresolved in " + x.left + " of " + plural(x.found, "video") + (x.pattern ? " · Shown to the agent" : "") })));
    list("Accepted findings", d.accepted.map(x => row({ key: x.id, title: x.clip_id ? h("a", { href: "#/clip/" + x.clip_id }, x.text) : x.text,
      info: x.scope === "purpose" ? "Applies to similar clips" : "Only for this render", actions: [forget(x)] })));
    list("Recent reviews", d.edits.slice(-40).reverse().map(x => row({ key: x.id, title: link(x),
      info: [x.time, x.purpose, "Edit cost " + x.cost.total].filter(Boolean).join(" · ") })));
  }

  if (rows.length) {
    const search = h("input", { type: "search", placeholder: "Search " + section[1].toLowerCase(), "aria-label": "Search memory" });
    const groups = [...new Set(rows.map(x => x.group).filter(Boolean))].sort();
    const scope = h("select", { "aria-label": "Filter by purpose" }, h("option", { value: "" }, "All purposes"),
      groups.map(g => h("option", { value: g }, g === "every clip" ? "Every clip" : g)));
    const none = h("p", { class: "muted", hidden: true, role: "status" }, "No matching items.");
    const filter = () => {
      let matched = 0;
      for (const r of rows) {
        r.item.hidden = !!((scope.value && r.group !== scope.value) || !r.text.includes(search.value.trim().toLowerCase()));
        if (!r.item.hidden) matched++;
      }
      for (const group of main.querySelectorAll(".mem-group")) {
        group.hidden = !group.querySelector(".mem-row:not([hidden])");
        if (!group.hidden && search.value && group.tagName === "DETAILS") group.open = true;
      }
      none.hidden = !!matched;
    };
    search.oninput = scope.onchange = filter;
    head.after(h("div", { class: "mem-filter" }, h("label", {}, icon("search"), search), groups.length ? scope : null), none);
  }
  $("view").replaceChildren(page);
  const dirty = () => !!main.querySelector(".mem-form[data-dirty=true]");
  const onLeave = e => { if (dirty()) e.preventDefault(); };
  addEventListener("beforeunload", onLeave);
  const cleanupMemory = () => removeEventListener("beforeunload", onLeave);
  cleanupMemory.canLeave = () => !dirty() || confirm("Discard the unsaved rule?");
  return cleanupMemory;

  function referenceForm() {
    let importOpen = false;
    let importPath = "";
    const importForm = h("form", { class: "mem-form", hidden: true });
    const importBtn = h("button", {
      type: "button", class: "primary",
      onclick: () => { importOpen = !importOpen; importForm.hidden = !importOpen;
        importBtn.classList.toggle("primary", !importOpen);
        importBtn.textContent = importOpen ? "Cancel" : "Add reference clip…";
        if (importOpen) pickRef.focus(); },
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
    head.append(importBtn);
    main.append(importForm);
  }
}

function costChart(rows, propStats) {
  if (!rows.length) return h("p", { class: "muted small" }, "No reviews yet. Change a clip and save it, and the cost of each review shows here.");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Edit cost of ${rows.length} reviews, latest ${rows[rows.length - 1].cost.total}`);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text !== undefined) n.textContent = text;
    svg.append(n);
  };
  // Plot in CSS pixels so labels stay readable on phones and bars span the panel.
  new ResizeObserver(([entry]) => {
    const W = Math.round(entry.contentRect.width);
    if (!W) return;
    svg.replaceChildren();
    svg.setAttribute("viewBox", `0 0 ${W} 180`);
    const H = 180, L = 36, B = 24;
    const max = Math.max(...rows.map((r) => r.cost.total), 1);
    const slot = (W - L - 8) / rows.length;
    const gap = slot > 6 ? 4 : slot > 2 ? 1 : 0;
    const bw = Math.min(28, Math.max(1, slot - gap));
    add("line", { x1: L, x2: W, y1: H - B, y2: H - B, class: "axis" });
    for (const v of new Set([0, Math.round(max / 2), max])) {
      add("text", { x: L - 6, y: H - B - (v / max) * (H - B - 12) + 4, "text-anchor": "end" }, String(v));
    }
    rows.forEach((r, i) => {
      const x = L + (i + 0.5) * slot - bw / 2;
      const bh = Math.max(2, (r.cost.total / max) * (H - B - 12));
      add("rect", { x, y: H - B - bh, width: bw, height: bh, rx: 3, class: `bar${i === rows.length - 1 ? " last" : ""}` });
      if (i % Math.max(1, Math.ceil(32 / slot)) === 0) {
        add("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle" }, String(i + 1));
      }
    });
  }).observe(svg);
  const last = rows[rows.length - 1];
  const avg = (xs) => Math.round(xs.reduce((a, b) => a + b.cost.total, 0) / xs.length);
  const trend = rows.length >= 6 ? ` First 3 averaged ${avg(rows.slice(0, 3))}, latest 3 averaged ${avg(rows.slice(-3))}.` : "";
  const props = propStats?.total ? ` You accepted ${propStats.accepted} of ${propStats.total} proposals.` : "";
  return h("div", { class: "chart panel card-pad" }, svg, h("p", { class: "small muted num" },
    `Latest edit cost ${last.cost.total} (${plural(last.cost.words || 0, "word")} of speech, ${plural(last.cost.settings || 0, "setting")}, ${plural(last.cost.spellings || 0, "caption word")}) on ${last.name}.${trend}${props} `,
    "Edit cost counts changes to speech, captions, settings and timeline items."));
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
