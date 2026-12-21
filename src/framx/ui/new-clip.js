import {
  $, ACTIVE, AGENTS, api, go, h, icon, loading, mins, plural, RATIO, secs, shape, SHAPES, toast, topbar,
} from "./api.js";
import { clipLibrary } from "./clip-library.js";
import { briefPrompt, copyForAgent } from "./handoff.js";
import { motionTitle } from "./motion-title.js";
import { agentMark, modelSummary } from "./settings.js";
import { editSample, examples, firstVisit, pickVideo } from "./start.js";

// ---------- home ----------
// An unsent description survives a visit to settings. Keep it in this tab only.
let incomingBrief = null;

export async function home(_, isCurrent = () => true) {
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
    return compose("description", isCurrent, d, api("agents").catch(() => null), true);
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

export async function brief(vid, isCurrent = () => true) {
  topbar({ crumb: [h("a", { href: "#/" }, "Home"), " / ", h("b", {}, "New clip")] });
  loading("New clip", true);
  // A slow agent login check must not block footage, Quick cut or the clipboard.
  const availability = api("agents").catch(() => null);
  const d = await api("home?quick=1");
  if (!isCurrent()) return;
  return compose(vid, isCurrent, d, availability, false);
}

function compose(vid, isCurrent, d, availability, landing) {
  const f = {
    video: vid === "description" ? null : vid || d.videos[0]?.id || null,
    want: incomingBrief?.source === vid ? incomingBrief?.text || "" : "",
    purpose: "", length: 45, size: null, talk: true, music: null, more: [], count: 1,
    agent: null,
  };
  const source = () => d.videos.find(v => v.id === f.video);
  const sourceSeconds = () => source()?.duration;
  const trackBrief = () => { incomingBrief = { source: f.video || "description", text: f.want }; };
  const defaultTalk = () => source()?.audio !== false && source()?.sentences !== 0;
  f.talk = defaultTalk();
  let rememberedShape = null;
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
  if (!landing) drawVideos(d.videos);
  const chosen = h("div", { class: "chosen-file", hidden: !f.video });
  function showSource() {
    const v = source();
    chosen.hidden = !v;
    if (!v) { chosen.replaceChildren(); return; }
    chosen.replaceChildren(
      h("img", { src: `/api/videos/${v.id}/thumb`, alt: "" }),
      h("span", {}, h("b", {}, v.name), h("span", { class: "meta num" }, `${mins(v.duration)} · ${v.size}`)),
      h("button", { type: "button", class: "icon quiet", "aria-label": `Remove ${v.name}`, onclick: () => {
        selectSource(null);
        wantBox.focus();
      } }, icon("x")));
  }
  showSource();
  const choose = pickVideo(isCurrent, video => {
    d.videos = [video, ...d.videos.filter(v => v.id !== video.id)];
    selectSource(video.id);
    if (!landing) drawVideos(d.videos);
    wantBox.focus();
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
    trackBrief();
    preview.typing(e);
    check();
  };
  const wantBox = h("textarea", { value: f.want, rows: 3, oninput: describe, oncompositionend: describe,
    "aria-label": landing ? "Video brief" : null });
  const suggestions = landing ? examples(wantBox) : null;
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
    if (suggestions) suggestions.hidden = !!f.video;
    proposalOption.hidden = !!f.video;
    wantBox.required = !f.video;
    if (!f.video) {
      wantLabel.textContent = "Describe the clip";
      wantBox.placeholder = landing ? "Open on a close-up of the dial. Pull back to reveal the whole speaker…"
        : "A rainy Paris street folds open like a book. Hold on the glass garden inside.";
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
    rememberedShape = null;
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
      rememberedShape = def.size;
      const at = def.group && def.group !== "every clip" ? `for ${def.group}` : "for this purpose";
      shapeHint.textContent = !f.video && (!def.size || def.size === "source") ? "New scenes default to 16:9." : def.size ? `Your default ${at}: ${shape(def.size)}, kept from a review.`
        : "Uses the source aspect ratio.";
      lengthHint.textContent = def.length ? `You usually keep about ${Math.round(def.length)} s ${at}.` : "";
      if (def.length && !f.lengthTouched && f.video) {
        f.length = defaultSeconds(def.length);
        lengthInput.value = f.length;
        drawChips();
      }
      check();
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
  const runSummary = h("span", { class: "run-summary" });
  const reviewNotice = h("span", { class: "hint review-notice", hidden: true });
  const startingPoint = h("section", { class: "brief-sources", hidden: !d.videos.length },
    h("h2", {}, "Starting point"), videos);
  let sending = false;
  drawCount();
  function selectSource(video) {
    f.video = video;
    f.talk = defaultTalk();
    trackBrief();
    showSource();
    startingPoint.hidden = !d.videos.length;
    for (const radio of videos.querySelectorAll("input")) radio.checked = radio.value === (video || "");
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
    start.hidden = !f.agent;
    start.disabled = sending || !!missing || !f.agent;
    if (sending) start.replaceChildren(h("span", { class: "spin" }), "Starting…");
    handoff.control.disabled = sending || !!missing;
    handoff.sync();
    why.textContent = (f.want || f.video || f.lengthTouched ? missing : "") || (f.video && +f.length > sourceSeconds() && !f.more.length
      ? `The source is ${secs(sourceSeconds())}. A longer cut may need extra material.`
      : "");
    const plan = !f.video && propose.checked;
    const prefsLink = h("a", { href: "#/settings/agents" }, "connect an agent");
    accessNote.replaceChildren(...(connecting ? ["Checking connected agents…"]
      : !f.agent ? ["Use your chat, or ", prefsLink, " to run it here."]
      : plan ? ["This turn uses your subscription to plan. You can reply before the agent starts making the clip."]
      : d.settings.access === "own"
        ? ["Uses your subscription and your agent’s ", h("a", { href: "#/settings" }, "own permissions"), "."]
        : ["Uses your subscription with ", h("a", { href: "#/settings" }, "full access"),
          " to files, shell, web and MCP without asking."]));
    const ratio = RATIO[f.size || rememberedShape] || (f.video ? "Source" : "16:9");
    const review = plan ? "Plan first" : firstReview.checked ? "Review on" : "Review off";
    runSummary.textContent = [f.length && f.length + " s", plural(f.count, "clip"), ratio,
      reviewer?.name || (connecting ? "Checking…" : "Clipboard"), review,
      f.video ? (f.talk ? "Speech" : "Pictures") : null].filter(Boolean).join(" · ");
    reviewNotice.hidden = !firstReview.checked;
    reviewNotice.textContent = firstReview.checked ? reviewHint.textContent : "";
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
          access: d.settings.access,
          talk: !!f.video && f.talk, propose: !f.video && propose.checked, music: f.music?.path || null, more: f.more.map((m) => m.path), count: f.count,
        });
        if (isCurrent()) { incomingBrief = null; go(`#/run/${r.id}`); }
      } catch (err) {
        if (isCurrent()) { toast(err.message, true); sending = false; check(); }
      }
    },
  },
  h("div", { class: "brief-main" },
    h("div", { class: "brief-message" }, chosen,
      h("label", { class: "field" }, wantLabel, wantBox),
      h("div", { class: "extras" }, choose, local, title)),
    extras, suggestions,
    h("details", { class: "brief-options" },
      h("summary", {}, h("span", { class: "field-label" }, "Edit options"), runSummary, icon("chevron")),
      h("div", { class: "brief-output" },
        editBy,
        h("div", { class: "inline" }, addMusic, addMore),
        proposalOption,
        h("label", { class: "field" }, h("span", { class: "field-label" }, "Who is it for, and where will it go?"),
        h("input", {
          type: "text", list: "purposes", placeholder: "LinkedIn reel for managers", autocomplete: "off",
          oninput: (e) => { f.purpose = e.target.value; loadHint(); check(); preview.typing(e); },
          oncompositionend: (e) => { f.purpose = e.target.value; preview.typing(e); },
        }),
        h("datalist", { id: "purposes" }, purposes.map((p) => h("option", { value: p })))),
        h("div", { class: "field" }, h("label", { class: "field-label", for: "len" }, "Target length in seconds"),
          h("div", { class: "inline preset-times" }, lengthInput, chips), lengthHint),
        h("div", { class: "field-row" }, h("span", { class: "field-label" }, "How many clips"), count),
        h("div", { class: "field" }, h("span", { class: "field-label" }, "Shape"), seg, shapeHint),
        h("div", { class: "field agent-choice" },
          h("div", { class: "field-row" }, h("span", { class: "field-label" }, "Agent"), selectedModel),
          agents),
        reviewOption)), memoryHint,
    h("div", { class: "go" }, accessNote, reviewNotice, why,
      h("div", { class: "run-actions" }, handoff.control, start), handoff.fallback),
    preview.panel),
  landing ? null : startingPoint);
  wantBox.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing && !start.disabled) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
  const root = landing ? firstVisit(isCurrent, form) : h("div", { class: "page creation" },
    h("div", { class: "page-head" }, h("h1", {}, "New clip"), editSample(isCurrent)), form);
  $("view").replaceChildren(root);
  return () => {
    root.querySelector("video")?.pause();
    clearTimeout(hintTimer);
    preview.cancel();
  };
}
