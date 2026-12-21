// The framx app: one page, hash routes. #/ home, #/new, #/run/<id>, #/clip/<id>, #/remembers, #/settings.
import {
  $, ACTIVE, AGENTS, RATIO, SHAPES,
  api, closePop, go, h, icon, loading, mins, plural, secs, shape, toast, topbar, when,
} from "./api.js";
import { editor } from "./editor.js";
import { clipLibrary } from "./clip-library.js";
import { editSample, firstVisit, pickVideo } from "./start.js";
import { quickCut } from "./quick-cut.js";
import { motionTitle } from "./motion-title.js";
import { briefPrompt, copyForAgent } from "./handoff.js";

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
    if (seq > 1) $("view").querySelector(".mem-content, .settings-content, .brief-main, .page .clips")?.classList.add("panel-enter");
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
    cut: quickCut,
    review: reviewCard,
    run: (x, isCurrent) => editor("run", x, undefined, isCurrent),
    clip: (x, isCurrent) => editor("clip", x, panel, isCurrent),
    remembers,
    settings: (x, isCurrent) => settings(x, isCurrent, panel),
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
        reply({ hostCapabilities: { serverTools: {} }, hostContext: { theme: document.documentElement.dataset.theme } });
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
  const theme = new MutationObserver(() => send({ method: "ui/notifications/host-context-changed",
    params: { theme: document.documentElement.dataset.theme } }));
  theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  addEventListener("message", receive);
  $("view").replaceChildren(h("section", { class: "page review-page" },
    h("h1", {}, "Review"), frame));
  return () => { theme.disconnect(); removeEventListener("message", receive); };
}

// ---------- home ----------
let incomingBrief = null;

async function home(_, isCurrent = () => true) {
  topbar({
    nav: "home",
    actions: [h("button", { class: "primary", "aria-label": "New clip", onclick: () => go("#/new") }, icon("plus"), h("span", { class: "label" }, "New clip"))],
  });
  loading("Clips");
  const d = await api("home?quick=1");
  if (!isCurrent()) return;
  const working = d.runs.filter((r) => ACTIVE.includes(r.status));
  if (!d.clips.length && !d.videos.length && !working.length && !d.runs.some(r => r.status === "waiting")) {
    topbar({ nav: "home" });
    const landing = firstVisit(isCurrent, (source, text) => {
      incomingBrief = { source, text };
      go("#/new/" + source);
    }, incomingBrief?.text || "");
    $("view").replaceChildren(landing);
    return () => landing.querySelector("video")?.pause();
  }
  const page = h("div", { class: "page library-page" });
  page.append(h("div", { class: "page-head" }, h("h1", {}, "Library")));
  if (d.exports?.length) {
    const section = h("section", { class: "section" }, h("h2", {}, "Exporting versions"),
      h("div", { class: "panel" }, d.exports.map(job => h("a", { class: "runline", href: `#/clip/${job.clip}/export` },
        h("span", { class: "spin" }), h("b", {}, job.name)))));
    page.append(section);
    // Leave the links in place when a delivery finishes, including during a search.
    const watch = async () => {
      if (!isCurrent()) return;
      const active = await Promise.all(d.exports.map(j => api(`clips/${j.clip}/versions`).catch(() => null)));
      if (!isCurrent()) return;
      if (active.some(d => d?.job?.status === "working")) { setTimeout(watch, 1500); return; }
      section.querySelector("h2").textContent = "Recent exports";
      section.querySelectorAll(".spin").forEach(s => s.replaceWith(icon("film")));
    };
    setTimeout(watch, 1500);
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
  const library = d.clips.length ? clipLibrary(d.clips) : null;
  if (library) page.append(library.panel);
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, "Source videos"),
    h("span", { class: "muted" }, plural(d.videos.length, "video")),
    pickVideo(isCurrent, v => go("#/new/" + v.id))),
    d.videos.length ? h("div", { class: "rows" }, d.videos.map((v) => h("div", { class: "row" },
      h("img", { class: "thumb", src: `/api/videos/${v.id}/thumb`, alt: "", loading: "lazy" }),
      h("div", {}, h("b", {}, v.name), h("span", { class: "meta num" },
        `${mins(v.duration)}, ${v.size}, ${v.indexed ? (v.sentences ? `indexed, ${plural(v.sentences, "sentence")}` : "indexed by its shots") : "not indexed yet"}`)),
      h("div", { class: "inline" },
        h("button", { class: "quiet", onclick: () => go(`#/cut/${v.id}`) }, icon("cut"), "Quick cut"),
        h("button", { onclick: () => go(`#/new/${v.id}`) }, "Make a clip")))))
      : h("p", { class: "muted" }, "Videos you make clips from appear here.")));
  $("view").replaceChildren(page);
  api("agents").then(({ agents }) => {
    if (!isCurrent() || agents.some(a => a.ready)) return;
    page.append(h("div", { class: "notice" }, h("span", {},
      "Quick cut and saved edits work offline. To run an agent here, ",
      h("a", { href: "#/settings/agents" }, "connect an agent"), ".")));
  }).catch(() => {});
  return library?.stop;
}

// ---------- brief ----------
// The preview reads the description. It has no access to the run request or submit button.
function shotIdeas(form, isCurrent) {
  let timer, request;
  const content = h("div", { class: "prompt-content reveal" });
  const panel = h("details", { class: "video-prompts", hidden: !!form.video,
    ontoggle: () => panel.open ? update(0) : cancel(),
  }, h("summary", {}, icon("bulb"), h("b", {}, "Video Prompts"),
    h("span", { class: "prompt-summary" }, "Preview only"), icon("chevron")), content);
  const visible = () => isCurrent() && panel.open && !form.video;
  function cancel() {
    clearTimeout(timer);
    request?.abort();
    request = null;
    content.removeAttribute("aria-busy");
    content.replaceChildren();
  }
  function typing(event) {
    if (!visible()) return;
    if (event.isComposing) { cancel(); return; }
    // Collapse a stream of keystrokes into one lookup. A paste or replacement can return sooner.
    const key = event.inputType?.startsWith("delete") ||
      (event.inputType === "insertText" && (event.data?.length ?? 0) <= 1);
    update(key ? 220 : 90);
  }
  function update(delay = 90) {
    if (!visible()) return;
    cancel();
    const { want, length, size, purpose } = form;
    if (want.length > 16000 && Array.from(want).length > 16000) {
      content.append(h("p", { class: "hint" }, "Shot ideas work with up to 16,000 characters. You can still make your clip."));
      return;
    }
    if (!want.trim() || !(+length >= 5 && +length <= 600)) {
      content.append(h("p", { class: "hint" }, !want.trim()
        ? "Describe a subject and what changes to find local shot ideas." : "Choose a length from 5 to 600 seconds."));
      return;
    }
    content.setAttribute("aria-busy", "true");
    content.append(h("p", { class: "hint" }, "Finding local shot ideas…"));
    async function search() {
      if (!visible()) return;
      const current = request = new AbortController();
      function failed() {
        if (current !== request || !visible()) return;
        cancel();
        content.append(h("p", { class: "hint", role: "status" }, "Couldn’t load shot ideas. You can still make your clip."),
          h("button", { type: "button", onclick: () => update(0) }, "Try again"));
      }
      // The script can stall independently of the API request.
      const deadline = setTimeout(failed, 3000);
      try {
        const [{ showIdeas }, result] = await Promise.all([
          import("./video-prompts.js"),
          api("video-prompts", { want, length: +length, size, purpose }, current.signal),
        ]);
        if (current === request && visible()) showIdeas(content, visible, result, want);
      } catch {
        failed();
      } finally {
        clearTimeout(deadline);
        if (current === request) { request = null; content.removeAttribute("aria-busy"); }
      }
    }
    if (delay) timer = setTimeout(search, delay);
    else search();
  }
  return { panel, update, typing, cancel };
}

async function brief(vid, isCurrent = () => true) {
  topbar({ crumb: [h("a", { href: "#/" }, "Home"), " / ", h("b", {}, "New clip")] });
  loading("New clip", true);
  // A slow agent login check must not block footage, Quick cut or the clipboard.
  const availability = api("agents").catch(() => null);
  const d = await api("home?quick=1");
  if (!isCurrent()) return;
  const f = {
    video: vid === "description" ? null : vid || d.videos[0]?.id || null,
    want: incomingBrief?.source === vid ? incomingBrief?.text || "" : "",
    purpose: "", length: 45, size: null, talk: true, music: null, more: [], count: 1,
    agent: null,
  };
  const fromStart = !!incomingBrief && incomingBrief.source === vid;
  if (!fromStart) incomingBrief = null;
  const sourceSeconds = () => d.videos.find(v => v.id === f.video)?.duration;
  const defaultSeconds = (suggested = 45) => !f.video ? 12 :
    Math.max(5, Math.min(600, Math.round(suggested), Math.floor(sourceSeconds() || 600)));
  f.length = defaultSeconds();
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
  const choose = pickVideo(isCurrent, video => {
    d.videos = [video, ...d.videos.filter(v => v.id !== video.id)];
    selectSource(video.id);
    drawVideos(d.videos);
  });
  const title = h("button", { type: "button", class: "quiet", hidden: !!f.video,
    title: "Create an animated title on this Mac", onclick: () => motionTitle({ size: f.size, isCurrent }) },
    icon("film"), "Motion title");
  const local = h("button", { type: "button", class: "quiet", hidden: !f.video,
    title: "Trim and rearrange ranges without an agent", onclick: () => go("#/cut/" + f.video) },
    icon("cut"), "Quick cut");

  const preview = shotIdeas(f, isCurrent);
  const wantLabel = h("span", { class: "field-label" });
  const describe = (e) => {
    f.want = e.target.value;
    if (fromStart && incomingBrief) incomingBrief.text = f.want;
    preview.typing(e);
    check();
  };
  const wantBox = h("textarea", { value: f.want, oninput: describe, oncompositionend: describe });
  function pressed(button) {
    for (const b of button.parentElement.children) b.setAttribute("aria-pressed", String(button === b));
  }
  const kind = h("div", { class: "seg", role: "group", "aria-label": "Edit by" });
  const kindHint = h("span", { class: "hint" });
  const editBy = h("div", { class: "field edit-kind" }, h("span", { class: "field-label" }, "Edit by"), kind, kindHint);
  const propose = h("input", { type: "checkbox", onchange: () => check() });
  const proposalOption = h("label", { class: "inline" }, propose, "Show me a plan before making anything");
  const drawKind = () => {
    editBy.hidden = !f.video;
    proposalOption.hidden = !!f.video;
    wantBox.required = !f.video;
    if (!f.video) {
      wantLabel.textContent = "Describe the clip";
      wantBox.placeholder = "A rainy Paris street folds open like a book. Hold on the glass garden inside.";
      return;
    }
    kind.replaceChildren(...[[true, "What is said"], [false, "The pictures"]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(f.talk === v), onclick: e => { f.talk = v; drawKind(); kind.querySelector('[aria-pressed="true"]').focus({ preventScroll: true }); check(); } }, t)));
    kindHint.textContent = f.talk ? "Find passages in the transcript and cut between words."
      : "Choose shots from the footage. Skip transcription.";
    wantLabel.textContent = f.talk ? "What should the clip say?" : "What should the clip show?";
    wantBox.placeholder = f.talk ? "Keep the problem, the rule that fixed it and what changed. Add captions."
      : "Cut the best moments of the trip to the beat. End on the sunset.";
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
    type: "number", min: 5, max: 600, step: 1, value: f.length, required: true, id: "len",
    oninput: (e) => { f.length = e.target.value; f.lengthTouched = true; drawChips(); check(); preview.update(220); },
  });
  const lengthHint = h("span", { class: "hint" });
  const chips = h("div", { class: "chips", role: "group", "aria-label": "Common lengths" });
  const drawChips = () => chips.replaceChildren(...(f.video ? [30, 45, 60, 90] : [6, 12, 15, 30]).map((n) => h("button", {
    type: "button", "aria-pressed": String(+f.length === n),
    onclick: e => { f.length = n; f.lengthTouched = true; lengthInput.value = n; pressed(e.currentTarget); check(); preview.update(0); },
  }, `${n} s`)));
  drawChips();
  const shapeHint = h("span", { class: "hint" });
  const seg = h("div", { class: "seg shape-choice", role: "group", "aria-label": "Shape" });
  const drawSeg = () => seg.replaceChildren(...[[null, "Default"], ...SHAPES.filter(([v]) => f.video || v !== "source").map(([v]) => [v, v === "source" ? "Source" : RATIO[v]])]
    .map(([v, t]) => h("button", { type: "button", "aria-pressed": String(f.size === v), onclick: e => {
      f.size = v;
      pressed(e.currentTarget);
      check();
      preview.update(0);
    } }, v && RATIO[v] ? h("span", { class: "ratio-glyph", "aria-hidden": "true", "data-ratio": t }) : null, t)));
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
      lengthInput.value = f.length = defaultSeconds();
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
        f.length = defaultSeconds(def.length);
        lengthInput.value = f.length;
        drawChips();
        check();
      }
    }, 250);
  };
  loadHint();
  let connecting = true;
  const selectedModel = h("span", { class: "brief-model", "aria-live": "polite" });
  const agents = h("div", { class: "agents", role: "radiogroup", "aria-label": "Agent", hidden: true });
  const accessNote = h("span", { class: "hint" });
  function describeAgent() {
    const model = d.models?.[f.agent];
    selectedModel.replaceChildren(...(model ? modelSummary(model) : []));
  }
  describeAgent();
  const reviewHint = h("span", { id: "first-review-hint", class: "hint" });
  const firstReview = h("input", { type: "checkbox", "aria-describedby": reviewHint.id, onchange: () => check() });
  const reviewOption = h("div", { class: "field first-review", hidden: true },
    h("label", { class: "inline" }, firstReview, "Review the first cut against my brief"), reviewHint);
  const start = h("button", { class: f.agent ? "primary" : "", type: "submit" }, "Make the clip");
  const handoff = copyForAgent(() => briefPrompt(f, d.videos.find(v => v.id === f.video), !f.video && propose.checked), d.library);
  if (!f.agent) handoff.control.className = "primary";
  const count = h("div", { class: "seg", role: "group", "aria-label": "How many clips" });
  const drawCount = () => {
    count.replaceChildren(...[1, 2, 3, 4, 5].map((n) => h("button", {
      type: "button", "aria-pressed": String(f.count === n), onclick: e => { f.count = n; pressed(e.currentTarget); check(); },
    }, String(n))));
    check();
  };
  const why = h("span", { class: "hint", id: "brief-hint", "aria-live": "polite" });
  start.setAttribute("aria-describedby", why.id);
  const runSummary = h("span", { class: "hint run-summary" });
  let sending = false;
  drawCount();
  function selectSource(video) {
    f.video = video;
    local.hidden = !video;
    title.hidden = !!video;
    if (!video && f.size === "source") f.size = null;
    if (!f.lengthTouched) lengthInput.value = f.length = defaultSeconds();
    drawKind();
    drawSeg();
    drawChips();
    preview.panel.hidden = !!video;
    if (video) { preview.panel.open = false; preview.cancel(); }
    loadHint();
    check();
  }
  function check() {
    const missing = !f.video && !f.want.trim() ? "Describe the clip or choose a video."
      : !lengthInput.validity.valid ? "Choose a whole number from 5 to 600 seconds."
      : f.video && !d.videos.some(v => v.id === f.video) ? "Choose an available video." : "";
    const reviewer = d.agents?.find(a => a.id === f.agent);
    const reason = !["claude", "codex"].includes(f.agent) ? "Choose Claude Code or Codex for a visual review."
      : f.count !== 1 ? "Available for a single clip."
      : f.video && f.talk ? "Select “The pictures” to review a visual cut."
      : !f.video && propose.checked ? "Available when you make the clip directly."
      : f.length > 20 ? "Available for clips up to 20 seconds."
      : !f.want.trim() && f.video ? "Describe what the clip should show."
      : Array.from(f.want.trim()).length > 800 ? "Use a brief of up to 800 characters." : "";
    if (reason || firstReview.dataset.agent !== f.agent) firstReview.checked = false;
    firstReview.dataset.agent = f.agent || "";
    firstReview.disabled = !!reason || sending;
    reviewHint.textContent = reason || (firstReview.checked
      ? "If a change looks promising, " + reviewer.name + " gets the brief and sample frames in one call. You decide what to keep."
      : "Compare a suggested change against your brief. Optional.");
    start.textContent = !f.video && propose.checked ? "Ask for a plan" : f.count > 1 ? `Make ${f.count} clips` : "Make the clip";
    start.disabled = sending || !!missing || !f.agent;
    if (sending) start.replaceChildren(h("span", { class: "spin" }), "Starting…");
    handoff.control.disabled = sending || !!missing;
    handoff.sync();
    why.textContent = missing || (f.video && +f.length > sourceSeconds() && !f.more.length
      ? `The source is ${secs(sourceSeconds())}. A longer cut may need extra material.`
      : !f.agent && !connecting ? "Paste your brief into a chat with framx." : "");
    const plan = !f.video && propose.checked;
    const prefsLink = h("a", { href: "#/settings/agents" }, "connect an agent");
    accessNote.replaceChildren(...(connecting ? ["Checking connected agents…"]
      : !f.agent ? ["Use your chat, or ", prefsLink, " to run it here."]
      : plan ? ["This turn uses your subscription to plan. You can reply before the agent starts making the clip."]
      : d.settings.access === "own"
        ? ["Uses your subscription and your agent’s ", h("a", { href: "#/settings" }, "own permissions"), "."]
        : ["Uses your subscription with ", h("a", { href: "#/settings" }, "full access"),
          " to files, shell, web and MCP without asking."]));
    runSummary.replaceChildren(h("span", {}, [reviewer?.name, f.length && f.length + " s", RATIO[f.size] ||
      (f.size === "source" ? "Source" : null)].filter(Boolean).join(", ")),
      reviewer ? h("a", { href: "#/settings" }, plan ? "Plan only" :
        d.settings.access === "own" ? "Agent permissions" : "Full access") : h("span", {}, "Local copy"));
  }
  availability.then(data => {
    if (!isCurrent()) return;
    connecting = false;
    Object.assign(d, data);
    const connected = (d.agents || []).filter(a => a.ready);
    f.agent = (connected.find(a => a.id === d.settings.agent) || connected[0])?.id || null;
    agents.hidden = reviewOption.hidden = !f.agent;
    agents.replaceChildren(...connected.map(a => h("label", { class: "agent" },
      h("input", { type: "radio", name: "agent", value: a.id, checked: a.id === f.agent, onchange: () => {
        f.agent = a.id;
        describeAgent();
        check();
      } }), agentMark(a.id), h("span", {}, a.name))));
    start.classList.toggle("primary", !!f.agent);
    handoff.control.classList.toggle("primary", !f.agent);
    describeAgent();
    check();
  });

  const form = h("form", {
    class: "brief",
    onsubmit: async (e) => {
      e.preventDefault();
      check();
      if (start.disabled) return;
      sending = true;
      check();
      try {
        const r = await api("runs", {
          ...(firstReview.checked ? { review_first_cut: true } : {}),
          video: f.video, want: f.want, purpose: f.purpose, length: f.length, size: f.size, agent: f.agent,
          talk: !!f.video && f.talk, propose: !f.video && propose.checked, music: f.music?.path || null, more: f.more.map((m) => m.path), count: f.count,
        });
        if (isCurrent()) { incomingBrief = null; go(`#/run/${r.id}`); }
      } catch (err) {
        if (isCurrent()) { toast(err.message, true); sending = false; check(); }
      }
    },
  },
  h("section", { class: "brief-main" },
  h("div", { class: "field" }, h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Starting point"),
    h("span", { class: "inline" }, local, title, choose)), videos),
  editBy,
  h("div", { class: "brief-message" },
    h("label", { class: "field" }, wantLabel, wantBox),
    h("div", { class: "extras" }, addMusic, addMore), extras),
  preview.panel, proposalOption,
  h("label", { class: "field" }, h("span", { class: "field-label" }, "Who is it for, and where will it go?"),
    h("input", {
      type: "text", list: "purposes", placeholder: "LinkedIn reel for managers", autocomplete: "off",
      oninput: (e) => { f.purpose = e.target.value; loadHint(); check(); preview.typing(e); },
      oncompositionend: (e) => { f.purpose = e.target.value; preview.typing(e); },
    }),
    h("datalist", { id: "purposes" }, purposes.map((p) => h("option", { value: p })))), memoryHint),
  h("section", { class: "brief-output", "aria-label": "Output" },
    h("div", { class: "field" }, h("label", { class: "field-label", for: "len" }, "Target length in seconds"),
      h("div", { class: "inline preset-times" }, lengthInput, chips), lengthHint),
    h("div", { class: "field-row" }, h("span", { class: "field-label" }, "How many clips"), count),
    h("div", { class: "field" }, h("span", { class: "field-label" }, "Shape"), seg, shapeHint),
    h("div", { class: "field agent-choice" },
      h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Agent"), selectedModel),
      agents, accessNote),
    reviewOption,
    h("div", { class: "go" }, runSummary,
      h("div", { class: "run-actions" }, handoff.control, start),
      why, handoff.fallback)));
  wantBox.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing && !start.disabled) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
  $("view").replaceChildren(h("div", { class: "page creation" }, h("div", { class: "page-head" }, h("h1", {}, "New clip"), editSample(isCurrent)), form));
  return () => { clearTimeout(hintTimer); preview.cancel(); };
}

// ---------- memory ----------
async function remembers(view, isCurrent = () => true) {
  topbar({ nav: "remembers" });
  loading("Memory", true);
  const dirty = () => !!$("view").querySelector(".mem-form[data-dirty=true]");
  const onLeave = e => { if (dirty()) e.preventDefault(); };
  // Keep the current list on screen until its replacement is ready.
  async function refresh() {
    const data = await api("remembers");
    if (isCurrent()) memoryContent(data, view, isCurrent, refresh);
  }
  await refresh();
  if (!isCurrent()) return;
  addEventListener("beforeunload", onLeave);
  const cleanupMemory = () => removeEventListener("beforeunload", onLeave);
  cleanupMemory.canLeave = () => !dirty() || confirm("Discard the unsaved rule?");
  return cleanupMemory;
}

function memoryContent(d, view, isCurrent, refresh) {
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
  const nav = h("nav", { class: "pref-nav", "aria-label": "Memory sections" },
    sections.map(([id, title, glyph, count]) => h("a", {
      href: id === "saved" ? "#/remembers" : "#/remembers/" + id,
      "aria-current": section[0] === id ? "page" : null,
    }, icon(glyph), title, h("span", { class: "num" }, String(count)))));
  const main = h("div", { class: "mem-content" });
  const page = h("div", { class: "page preferences memory" },
    h("div", { class: "page-head" }, h("h1", {}, "Memory"),
      h("p", {}, "Review what your agent has learned and choose what to keep.")),
    h("div", { class: "pref-layout" },
      h("aside", {}, nav, h("details", { class: "mem-info" }, h("summary", {}, "How memory works", icon("chevron")),
        h("p", {}, "Preferences and review history are stored on this Mac. Relevant preferences can be shared with your editing agent."),
        h("p", {}, "Rules apply after two source videos support them or you choose Keep. Your brief comes first. Suggested settings need approval."),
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
    return h("details", { class: "mem-proof" }, h("summary", {}, plural(list.length, "review"), icon("chevron")),
      list.map(x => h("div", {}, h("span", {}, link(x)), h("time", { class: "num" }, x.time))));
  }
  async function save(button, path, body, message, focusKey) {
    if (busy || !isCurrent()) return;
    busy = button.disabled = true;
    try {
      await api(path, body);
      if (!isCurrent()) return;
      const y = window.scrollY;
      const query = main.querySelector("input[type=search]")?.value;
      const group = main.querySelector(".mem-filter select")?.value;
      toast(message);
      await refresh();
      if (!isCurrent()) return;
      const search = document.querySelector(".mem-filter input");
      const scope = document.querySelector(".mem-filter select");
      if (search && (query || group)) {
        search.value = query || "";
        if (scope && [...scope.options].some(o => o.value === group)) scope.value = group;
        search.oninput();
      }
      const item = focusKey && [...document.querySelectorAll(".mem-row:not([hidden])")].find(el => el.dataset.key === focusKey);
      (item || document.querySelector(".mem-content h2"))?.focus({ preventScroll: true });
      window.scrollTo(0, y);
    } catch (err) {
      if (isCurrent()) toast(err.message, true);
    } finally {
      busy = button.disabled = false;
    }
  }
  const action = (label, path, body, message, key, glyph) => h("button", { type: "button", class: "quiet",
    onclick: e => save(e.currentTarget, path, body, message, key) }, glyph ? icon(glyph) : null, label);
  const ruleAction = (rule, label, op, message) => action(label, "rules/" + rule.id,
    { action: op, version: rule.version }, message, rule.id, {pause:"pause",resume:"play",confirm:"check"}[op]);
  let cancelForget;
  function forget(x) {
    const button = h("button", { type: "button", class: "quiet", onclick: () => {
      cancelForget?.();
      const group = button.parentElement;
      const old = [...group.childNodes];
      cancelForget = () => {
        group.replaceChildren(...old);
        group.onkeydown = null;
        cancelForget = null;
      };
      const cancel = h("button", { class: "quiet", onclick: () => { cancelForget(); button.focus(); } }, "Cancel");
      group.onkeydown = e => { if (e.key === "Escape") cancel.click(); };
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
    const header = h(closed ? "summary" : "h3", {}, title, h("span", { class: "num" }, String(items.length)),
      closed ? icon("chevron") : null);
    main.append(h(closed ? "details" : "section", { class: "mem-group" }, header, h("div", { class: "mem-list" }, items)));
  }
  function empty(title, body) {
    main.append(h("div", { class: "mem-empty" },
      h("div", { class: "memory-art", "aria-hidden": "true" }, landscape(false), landscape(true),
        h("span", { class: "art-badge" }, icon(section[2]))),
      h("h3", {}, title), h("p", {}, body)));
  }
  const head = h("div", { class: "mem-head" }, h("h2", { tabindex: -1 }, {
    saved: "Saved preferences", suggestions: "Suggestions", references: "Reference cuts", activity: "Review activity",
  }[section[0]]));
  main.append(head);

  function ruleForm(rule, trigger, starters = false) {
    cancelForget?.();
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
        if (e.isComposing || e.keyCode === 229) return;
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
      empty("Your agent can learn as you edit", "Repeat a choice in two different videos and your agent can save it as a rule. You can also add a rule yourself.");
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
      const detail = cut ? x.note || x.digest?.opening || x.digest?.summary : (x.highlights || []).slice(0, 2).join(", ");
      const info = cut ? [x.duration && secs(x.duration), x.size && shape(x.size), x.imported && "Imported"].filter(Boolean).map(value => h("span", {}, value))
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
      info: "Unresolved in " + x.left + " of " + plural(x.found, "video") + (x.pattern ? ". Shown to the agent" : "") })));
    list("Accepted findings", d.accepted.map(x => row({ key: x.id, title: x.clip_id ? h("a", { href: "#/clip/" + x.clip_id }, x.text) : x.text,
      info: x.scope === "purpose" ? "Applies to similar clips" : "Only for this render", actions: [forget(x)] })));
    list("Recent reviews", d.edits.slice(-40).reverse().map(x => row({ key: x.id, title: link(x),
      info: [x.time, x.purpose, "Edit cost " + x.cost.total].filter(Boolean).map(value => h("span", {}, value)) })));
  }

  if (rows.length) {
    const search = h("input", { type: "search", placeholder: "Search " + (section[0] === "saved" ? "preferences" : section[1].toLowerCase()), "aria-label": "Search memory" });
    const groups = [...new Set(rows.map(x => x.group).filter(Boolean))].sort();
    const scope = h("select", { "aria-label": "Filter by purpose" }, h("option", { value: "" }, "All purposes"),
      groups.map(g => h("option", { value: g }, g === "every clip" ? "Every clip" : g)));
    const none = h("div", { class: "mem-no-results", hidden: true }, h("p", { role: "status" }, "No matching items."),
      h("button", { class: "quiet", onclick: () => {
        search.value = scope.value = "";
        filter();
        search.focus();
      } }, "Clear filters"));
    const filter = () => {
      cancelForget?.();
      let matched = 0;
      for (const r of rows) {
        r.item.hidden = !!((scope.value && r.group !== scope.value) || !r.text.includes(search.value.trim().toLowerCase()));
        if (!r.item.hidden) matched++;
      }
      for (const group of main.querySelectorAll(".mem-group")) {
        const count = group.querySelectorAll(".mem-row:not([hidden])").length;
        group.hidden = count === 0;
        group.querySelector(":scope > :is(h3,summary) .num").textContent = String(count);
        if (!group.hidden && search.value && group.tagName === "DETAILS") group.open = true;
      }
      none.hidden = !!matched;
    };
    search.oninput = scope.onchange = filter;
    head.after(h("div", { class: "mem-filter" }, h("label", {}, icon("search"), search), groups.length ? scope : null), none);
  }
  $("view").replaceChildren(page);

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
        if (isCurrent()) await refresh();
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
  const trend = rows.length >= 6 ? ` The first three averaged ${avg(rows.slice(0, 3))} changes, the latest three ${avg(rows.slice(-3))}.` : "";
  const props = propStats?.total ? ` You accepted ${propStats.accepted} of ${propStats.total} proposals.` : "";
  const edits = [["words", "Speech"], ["settings", "Settings"], ["spellings", "Captions"], ["clips", "Timeline"]];
  return h("section", { class: "chart panel card-pad" },
    h("h3", {}, "Changes per review"), svg,
    h("p", { class: "latest-edit" }, h("b", { class: "num" }, "Latest edit cost " + last.cost.total), last.name),
    h("dl", { class: "edit-counts" }, edits.map(([key, label]) =>
      h("div", {}, h("dt", {}, label), h("dd", { class: "num" }, String(last.cost[key] || 0))))),
    h("p", { class: "muted num" }, "Edit cost counts changes to speech, settings, captions and timeline items.", trend, props));
}

// ---------- settings ----------
// The app's port changes between launches. Keep the choice in app.json and resolve System per display.
const appearanceBus = window.BroadcastChannel && new BroadcastChannel("framx-appearance");
let modeRevision = 0;
let savingMode = false;

function displayMode(mode) {
  document.documentElement.dataset.appearance = mode;
  resolveAppearance();
  const input = document.querySelector('.theme-options input[value="' + mode + '"]');
  if (input) input.checked = true;
}

async function refreshMode() {
  if (savingMode) return;
  const request = ++modeRevision;
  try {
    const { appearance } = await api("settings");
    if (request === modeRevision && appearance && appearance !== document.documentElement.dataset.appearance)
      displayMode(appearance);
  } catch { /* Keep the last working theme if the local server is unavailable. */ }
}
addEventListener("focus", refreshMode);
if (appearanceBus) appearanceBus.onmessage = refreshMode;

async function chooseMode(event) {
  preferenceRevision++;
  const group = event.target.closest("fieldset");
  const previous = document.documentElement.dataset.appearance;
  displayMode(event.target.value);
  if (savingMode) return;
  modeRevision++;
  savingMode = true;
  group.setAttribute("aria-busy", "true");
  let saved = previous;
  try {
    // Keep the preview instant and serialize writes. Skip intermediate keyboard choices.
    while (saved !== document.documentElement.dataset.appearance) {
      const next = document.documentElement.dataset.appearance;
      try {
        await api("settings", { appearance: next });
        saved = next;
      } catch (err) {
        if (next !== document.documentElement.dataset.appearance) continue;
        displayMode(saved);
        toast("Could not save the appearance. " + err.message, true);
        break;
      }
    }
  } finally {
    preferenceRevision++;
    savingMode = false;
    group.removeAttribute("aria-busy");
    appearanceBus?.postMessage("changed");
  }
}

// The same small landscape appears on the editor display and the memory filmstrip.
function landscape(night) {
  const scene = h("span", { class: "landscape " + (night ? "night" : "day"), "aria-hidden": "true" });
  scene.innerHTML = `<svg viewBox="0 0 150 73" preserveAspectRatio="xMidYMid slice">
    <circle cx="98" cy="28" r="12" class="sun"/>
    <path class="far" d="M0 46 21 30 35 39 63 19 87 41 109 36 130 20 150 43V73H0Z"/>
    <path class="near" d="m0 22 18 10 25 5 31 14 22-3 21-9 12-1 21-13v48H0Z"/>
    <path class="lake" d="M0 51H150V73H0Z"/>
    <path class="glint" d="M86 53h23l-15 2 12 2-30 2 17-3zM83 63l18-2-5 2z"/>
    <path class="ridge" d="M0 43l14 5 21 2 15 5-20 1 38 7L19 73H0Zm150 0-8 5-20 6 6 1 22-3ZM87 73l29-9 10-5 24-2v16Z"/>
    <path class="birds" d="M36 18q3-1 5 2 1-4 5-4m-19-4q2 0 3 1 1-3 4-3" fill="none" stroke-width="1.4" stroke-linecap="round"/>
  </svg>`;
  return scene;
}

function appearanceOptions() {
  function preview(mode) {
    return h("span", { class: "mini-editor " + mode },
      h("span", { class: "mini-tools" }), landscape(mode === "dark"), h("span", { class: "mini-timeline" }));
  }
  return h("fieldset", { class: "theme-options", "aria-label": "Appearance", onchange: chooseMode },
    [["system", "System"], ["light", "Light"], ["dark", "Dark"]].map(([value, label]) =>
      h("label", { class: "theme-choice" },
        h("input", { type: "radio", name: "appearance", value, checked: document.documentElement.dataset.appearance === value }),
        h("span", { class: "theme-preview", "aria-hidden": "true" },
          preview(value === "dark" ? "dark" : "light"), value === "system" ? preview("dark") : null),
        h("span", { class: "theme-caption" }, label, icon("check")))));
}

let preferenceRevision = 0;

function settingSelect(key, label, options, initial, explain) {
  let current = initial;
  const hint = explain && h("p", { id: "hint-" + key }, explain(current));
  const select = h("select", { id: "setting-" + key, "aria-describedby": hint?.id,
    onchange: async () => {
      const value = select.value;
      const focused = document.activeElement === select;
      preferenceRevision++;
      select.disabled = true;
      try {
        const saved = await api("settings", { [key]: value });
        current = saved[key];
        if (hint) hint.textContent = explain(current);
        toast(label + " saved.");
      } catch (err) { toast(err.message, true); }
      finally {
        preferenceRevision++;
        select.value = current;
        select.disabled = false;
        if (focused && document.activeElement === document.body) select.focus({preventScroll:true});
      }
    } }, options.map(([value, name]) => h("option", { value, selected: current === value }, name)));
  select.sync = value => {
    if (select.disabled || current === value) return;
    select.value = current = value;
    if (hint) hint.textContent = explain(value);
  };
  return h("div", { class: "setting-row" }, h("div", {}, h("label", { for: "setting-" + key }, label), hint),
    select);
}

function modelName(value) {
  if (!value) return "Default model";
  const claude = value.match(/^claude-(opus|sonnet|haiku)-(\d+)-(\d+)$/);
  if (claude) return claude[1][0].toUpperCase() + claude[1].slice(1) + " " + claude[2] + "." + claude[3];
  const gpt = value.match(/^gpt-([\d.]+)-(astra|sol|terra|luna)$/);
  if (gpt) return "GPT-" + gpt[1] + " " + gpt[2][0].toUpperCase() + gpt[2].slice(1);
  return value;
}

function modelSummary(config) {
  const level = config.effort === "auto" ? "Auto" : config.effort;
  return [h("span", { class: "model-name", title: config.model }, modelName(config.model)),
    h("span", { class: "effort", title: "Reasoning effort" },
      icon("effort", "Reasoning effort"), level)];
}

function agentMark(id) {
  const mark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  mark.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(mark.namespaceURI, "use");
  use.setAttribute("href", "/agents.svg#" + id);
  mark.append(use);
  return h("span", { class: "agent-mark" }, mark);
}

// Keep controls and unfinished IDs in place while login probes or other settings change.
function agentRow(agent, initial) {
  const id = agent.id;
  const summary = h("span", { class: "model-summary" });
  const badge = h("span", { class: "state-tag" });
  const warning = h("p", { class: "agent-warning", hidden: true });
  const details = h("dl", {});
  const connection = h("details", { class: "connection" },
    h("summary", {}, icon("chevron"), "Connection details"), h("div", { class: "reveal" }, details));
  const saved = h("span", { class: "saved-state", role: "status" });
  const source = h("p", { id: "model-help-" + id });
  const model = h("select", { id: "model-" + id, "aria-describedby": source.id, onchange() {
    if (model.value === "+add") {
      model.value = selected;
      form.hidden = false;
      input.focus();
    } else save({ model: model.value }, model);
  } });
  const effort = h("select", { id: "effort-" + id, onchange: () => save({ effort: effort.value }, effort) });
  const error = h("p", { id: "model-error-" + id, role: "alert" });
  const input = h("input", { type: "text", required: true, maxlength: 160, autocomplete: "off", spellcheck: "false",
    "aria-describedby": error.id, placeholder: id === "opencode" ? "provider/model" : "Exact model ID",
    oninput() { error.textContent = ""; },
    onkeydown(event) { if (!event.isComposing && event.key === "Escape") cancel(); } });
  function cancel() {
    input.value = "";
    error.textContent = "";
    form.hidden = true;
    model.focus();
  }
  const form = h("form", { hidden: true, class: "add-model", onsubmit(event) {
    event.preventDefault();
    const value = input.value.trim();
    if (!value || value === "auto") {
      error.textContent = "Enter a model ID.";
      input.focus();
      return;
    }
    save({ model: value }, input);
  } }, h("label", { class: "field" }, "Custom model ID", input),
    h("button", { type: "submit" }, "Add and use"),
    h("button", { type: "button", class: "quiet", onclick: cancel }, "Cancel"), error);
  const remove = h("button", { class: "quiet", onclick: () => save({ remove: selected }, remove) }, "Remove model");
  const row = h("details", { class: "setup-row agent-config", id: "agent-" + id },
    h("summary", {}, agentMark(id), h("span", { class: "agent-name" }, agent.name), summary, badge, icon("chevron")),
    h("div", { class: "reveal" }, h("div", { class: "setup-info" },
      warning,
      h("div", { class: "model-fields" }, h("label", { class: "field" }, "Model", model),
        h("label", { class: "field" }, "Reasoning effort", effort)),
      form, h("div", { class: "model-help" }, source, remove),
      h("div", { class: "agent-more" }, connection, saved))));
  let current, selected, savedTimer;
  function display(config) {
    current = config;
    selected = config.from === "framx" ? config.model : "auto";
    const option = (id, name) => h("option", { value: id, title: name && name !== id ? id : null }, name || id);
    const group = (title, ids) => h("optgroup", { label: title }, ids.map(id => option(id, modelName(id))));
    const custom = config.custom.filter(x => !config.presets.includes(x));
    if (selected !== "auto" && !custom.includes(selected) && !config.presets.includes(selected)) custom.push(selected);
    summary.replaceChildren(...modelSummary(config));
    model.replaceChildren(option("auto", "Auto"), group("Presets", config.presets),
      ...(custom.length ? [group("Custom", custom)] : []), option("+add", "Add model…"));
    model.value = selected;
    model.title = config.model || "Auto";
    const levels = Object.hasOwn(config.by_model, config.model) ? config.by_model[config.model] : config.levels;
    effort.replaceChildren(option("auto", "Auto"), ...levels.map(x => option(x)));
    effort.value = config.effort;
    effort.disabled = id === "opencode" && selected === "auto";
    const customID = config.custom.includes(selected);
    source.textContent = effort.disabled ? "Select a provider/model to set its variant." :
      id === "opencode" ? "Use a variant your provider supports." :
      selected === "auto" && config.auto ? "Using " + modelName(config.auto) + " from " + config.from + "." :
      customID ? "Availability is checked at launch." : "";
    source.hidden = !source.textContent;
    remove.hidden = !customID;
    showConnection();
  }
  function showConnection() {
    const line = (label, value, code) => value ? h("div", {}, h("dt", {}, label),
      h("dd", {}, code ? h("code", {}, value) : value)) : null;
    const info = [line("Account", agent.ready && agent.detail?.replace(/^signed in (with a |using |with )/, "")),
      line("Model ID", current.model, true), line("Version", agent.version), line("Executable", agent.path, true)].filter(Boolean);
    details.replaceChildren(...info);
    connection.hidden = !info.length;
  }
  async function save(patch, trigger) {
    if (row.hasAttribute("aria-busy")) return;
    preferenceRevision++;
    clearTimeout(savedTimer);
    saved.replaceChildren();
    row.setAttribute("aria-busy", "true");
    const controls = row.querySelectorAll("input,select,button");
    controls.forEach(n => n.disabled = true);
    try {
      const result = await api("settings?models=1", { agents: { [id]: patch } });
      current = result.models[id];
      if (trigger === input || trigger === model) {
        form.hidden = true;
        error.textContent = "";
        if (trigger === input) input.value = "";
      }
      saved.replaceChildren(icon("check"), "Saved");
      savedTimer = setTimeout(() => saved.replaceChildren(), 1600);
    } catch (err) {
      if (trigger === input) error.textContent = err.message;
      else toast(err.message, true);
    }
    finally {
      preferenceRevision++;
      row.removeAttribute("aria-busy");
      controls.forEach(n => n.disabled = false);
      display(current);
      if (document.activeElement === document.body && row.open)
        (trigger === effort ? effort : trigger === input && !form.hidden ? input : model).focus({ preventScroll: true });
    }
  }
  row.sync = (config, status) => {
    if (status) {
      agent = status;
      badge.className = "state-tag" + (agent.ready ? " ready" : agent.path ? " warn" : "");
      badge.replaceChildren(...(agent.ready ? [icon("check"), "Ready"] :
        [agent.checking ? "Checking…" : agent.path ? "Check setup" : "Not installed"]));
      warning.hidden = agent.ready || !agent.detail;
      warning.textContent = warning.hidden ? "" : agent.detail;
      if (current) showConnection();
    }
    if (config && !row.hasAttribute("aria-busy") && JSON.stringify(config) !== JSON.stringify(current)) display(config);
  };
  row.sync(initial, agent);
  return row;
}

function serviceRow(glyph, label, config, summary, detail, setup) {
  return h("details", { class: "setup-row" },
    h("summary", {}, icon(glyph), h("div", {}, label, h("p", {}, summary)),
      h("span", { class: "state-tag" + (config.configured ? " ready" : config.error ? " warn" : "") },
        config.configured ? "On" : config.error ? "Check setup" : "Off"), icon("chevron")),
    h("div", { class: "reveal" }, h("div", { class: "setup-info" }, config.configured ? detail :
      h("p", {}, config.error || "To enable, set these variables and restart framx.", h("code", {}, setup)))));
}

async function settings(target, isCurrent, agentId) {
  topbar({ nav: "settings" });
  const page = h("div", { class: "page preferences settings-page" });
  const main = h("div", { class: "settings-content" });
  const nav = h("nav", { class: "pref-nav", "aria-label": "Settings sections" });
  const sidebar = h("aside", {}, nav);
  const sections = [];
  let destination;
  function section(glyph, label, ...content) {
    const heading = h("h2", { tabindex: -1 }, label);
    const block = h("section", { class: "settings-section" }, heading, ...content);
    const jump = h("button", { class: "quiet", onclick: () => {
      heading.focus({ preventScroll: true });
      block.scrollIntoView({ block: "start" });
      destination = { block, y: scrollY };
      markCurrent();
    } }, icon(glyph), label);
    nav.append(jump);
    main.append(block);
    sections.push({ block, jump, glyph });
  }
  page.append(h("div", { class: "page-head" }, h("h1", {}, "Settings")),
    h("div", { class: "pref-layout" }, sidebar, main));
  section("appearance", "Appearance", h("p", { class: "section-note" }, "System follows your Mac."),
    appearanceOptions());
  const pending = h("p", { class: "inline muted", role: "status" }, h("span", { class: "spin" }), "Checking agents…");
  main.append(pending);
  $("view").replaceChildren(page);
  const d = await api("about?quick=1");
  if (!isCurrent()) return;
  pending.remove();
  sidebar.append(h("p", { class: "app-version num" }, icon("mark"), "framx " + d.version));
  const rows = d.agents.map(a => agentRow(a, d.models[a.id]));
  const agents = h("div", { class: "setup-list" }, rows);
  let revision = 0;
  function sync(result, rev) {
    if (!isCurrent()) return;
    // Login probes can finish after a faster preference patch. Keep only their status in that case.
    const current = rev === preferenceRevision;
    rows.forEach((row, i) => row.sync(current && result.models[d.agents[i].id], result.agents?.[i]));
    if (!current) return;
    for (const key of ["access", "agent"]) $("setting-" + key).sync(result.settings[key]);
    const folder = main.querySelector(".folders code");
    if (folder.textContent !== result.settings.clips) folder.textContent = result.settings.clips;
    if (!savingMode && result.settings.appearance !== document.documentElement.dataset.appearance) displayMode(result.settings.appearance);
  }
  const refresh = h("button", { class: "quiet", onclick: async () => {
    refresh.disabled = true;
    refresh.replaceChildren(h("span", { class: "spin" }), "Checking…");
    try {
      const request = ++revision, rev = preferenceRevision;
      const result = await api("about?fresh=1");
      if (isCurrent() && request === revision) {
        sync(result, rev);
        toast("Agent status updated.");
      }
    } catch (err) { toast(err.message, true); }
    finally {
      refresh.replaceChildren(icon("refresh"), "Check again");
      refresh.disabled = false;
    }
  } }, icon("refresh"), "Check again");
  section("agents", "Agents", h("p", { class: "section-note" }, "Model and effort changes apply to new runs."),
    h("div", { class: "setup-list" },
    settingSelect("agent", "Default agent", Object.entries(AGENTS), d.settings.agent),
    settingSelect("access", "Tool access", [["own", "Agent permissions"], ["full", "Full access"]], d.settings.access,
      access => access === "own" ? "Actions that need approval are blocked." :
        "Allows commands, downloads, file changes and generation without approval.")),
    h("div", { class: "setup-head" }, h("h3", {}, "Agent status"), refresh),
    agents);
  const c = d.cloud, g = d.generator || {}, lim = g.limits || {};
  section("cloud", "Cloud services", h("div", { class: "setup-list" },
    serviceRow("waveform", "Cloud listener", c,
      c.configured ? c.model + " on " + c.host : "Optional second check for unclear speech.",
      "When local transcripts disagree, framx sends those audio segments with one extra second on each side. Indexing reports how much audio was sent.",
      "FRAMX_CLOUD_BASE_URL, FRAMX_CLOUD_API_KEY, FRAMX_CLOUD_MODEL"),
    serviceRow("film", "Generator", g,
      g.configured ? g.image_model + " and " + g.video_model + " on " + g.host : "Create images and short video shots.",
      `Each material folder allows ${lim.images} images and ${lim.video_seconds} seconds of video. Daily limits are ${lim.daily_images} images and ${lim.daily_video_seconds} seconds of video. Drafts count toward these limits. Your account balance may limit usage further.`,
      "FRAMX_GEN_API_KEY (required), FRAMX_GEN_LIMIT (optional)")));
  section("storage", "Storage",
    h("div", { class: "setup-list folders" }, [["New clips", d.settings.clips], ["Preferences and reviews", d.data],
      ["Transcripts and renders", d.cache]].map(([label, path], i) =>
      h("div", { class: "setting-row" }, h("b", {}, label), h("code", {}, path),
        i < 2 ? h("button", { class: "quiet", "aria-label": "Show " + label.toLowerCase() + " in Finder",
          onclick: e => api("reveal", { path: e.currentTarget.parentElement.querySelector("code").textContent }).catch(err => toast(err.message, true)) }, icon("folder"), "Show") : null))));
  function markCurrent() {
    const top = $("top").getBoundingClientRect().bottom + 32;
    const index = sections.findLastIndex(({ block }) => block.getBoundingClientRect().top <= top);
    const bottom = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    // Both final sections can share the same scroll offset on a tall display.
    if (destination?.y !== scrollY) destination = null;
    const active = destination ? sections.findIndex(s => s.block === destination.block)
      : bottom && scrollY > 0 ? sections.length - 1 : Math.max(0, index);
    sections.forEach(({ jump }, i) => {
      if (i === active) jump.setAttribute("aria-current", "location");
      else jump.removeAttribute("aria-current");
    });
  }
  const agentTarget = target === "agents" && agentId && $("agent-" + agentId);
  if (agentTarget) agentTarget.open = true;
  sections.find(s => s.glyph === target)?.jump.click();
  if (agentTarget) {
    const bounds = agentTarget.getBoundingClientRect();
    if (bounds.bottom > innerHeight - 16) agentTarget.scrollIntoView({ block: "center" });
  }
  markCurrent();
  // A CLI or MCP patch can arrive from another process. Never reload a draft or poll agent logins.
  api("about").then(result => {
    if (isCurrent() && !revision) rows.forEach((row, i) => row.sync(null, result.agents[i]));
  }).catch(err => { if (isCurrent()) toast(err.message, true); });
  let checking = false, synced = preferenceRevision;
  const timer = setInterval(async () => {
    if (checking || document.hidden || refresh.disabled) return;
    checking = true;
    const request = revision, rev = preferenceRevision;
    try {
      const prefs = await api("settings");
      if (!isCurrent() || (synced === rev && JSON.stringify(prefs) === JSON.stringify(d.settings))) return;
      const result = await api("settings?models=1");
      if (request === revision && rev === preferenceRevision && !page.querySelector('[aria-busy],select:disabled:not([id^="effort-"])')) {
        sync(result, rev);
        synced = rev;
        d.settings = result.settings;
      }
    } catch { /* Keep the last saved state while the local server is offline. */ }
    finally { checking = false; }
  }, 2500);
  addEventListener("scroll", markCurrent, { passive: true });
  addEventListener("resize", markCurrent);
  return () => {
    clearInterval(timer);
    removeEventListener("scroll", markCurrent);
    removeEventListener("resize", markCurrent);
  };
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
