import { tx } from "./i18n.js";
import {
  $, ACTIVE, AGENTS, api, facts, go, h, icon, loading, mins, plural, RATIO, secs, shape, SHAPES, toast, topbar,
} from "./api.js";
import { restoreBackup } from "./project-backup.js";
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
    actions: [h("button", { class: "primary", "aria-label": tx("newClip.newClip"), onclick: () => go("#/new") }, icon("plus"), h("span", { class: "label" }, tx("newClip.newClip")))],
  });
  loading(tx("ui.clips"));
  const d = await api("home?quick=1");
  if (!isCurrent()) return;
  const working = d.runs.filter((r) => ACTIVE.includes(r.status));
  if (!d.clips.length && !d.videos.length && !working.length && !d.runs.some(r => r.status === "waiting")) {
    topbar({ nav: "home" });
    return compose("description", isCurrent, d, api("agents").catch(() => null), true);
  }
  const page = h("div", { class: "page library-page" });
  page.append(h("div", { class: "page-head" }, h("h1", {}, tx("ui.library")), restoreBackup()));
  if (d.exports?.length) {
    const section = h("section", { class: "section" }, h("h2", {}, tx("newClip.exportingVersions")),
      h("div", { class: "panel" }, d.exports.map(job => h("a", { class: "runline", href: `#/clip/${job.clip}/export` },
        h("span", { class: "spin" }), h("b", {}, job.name)))));
    page.append(section);
    // Leave the links in place when a delivery finishes, including during a search.
    const watch = async () => {
      if (!isCurrent()) return;
      const active = await Promise.all(d.exports.map(j => api(`clips/${j.clip}/versions`).catch(() => null)));
      if (!isCurrent()) return;
      if (active.some(d => d?.job?.status === "working")) { setTimeout(watch, 1500); return; }
      section.querySelector("h2").textContent = tx("newClip.recentExports");
      section.querySelectorAll(".spin").forEach(s => s.replaceWith(icon("film")));
    };
    setTimeout(watch, 1500);
  }
  if (working.length) {
    page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, tx("newClip.workingNow"))),
      h("div", { class: "panel" }, working.map((r) => h("a", { class: "runline", href: `#/run/${r.id}` },
        h("span", { class: "spin" }), h("span", {}, tx("newClip.is", AGENTS[r.agent], r.status === "indexing" ? tx("newClip.indexing") : tx("newClip.cutting")),
          h("b", {}, r.purpose || r.video?.split("/").pop() || tx("newClip.aNewScene"))))))));
  }
  const waiting = d.runs.filter((r) => r.status === "waiting");
  if (waiting.length) {
    page.append(h("section", { class: "section" }, h("h2", {}, tx("ui.waitingForYourReply")),
      h("div", { class: "panel" }, waiting.map((r) => h("a", { class: "runline", href: `#/run/${r.id}` },
        h("b", {}, r.purpose || r.output.split("/").pop()), h("span", {}, AGENTS[r.agent]))))));
  }
  const library = d.clips.length ? clipLibrary(d.clips) : null;
  if (library) page.append(library.panel);
  page.append(h("section", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, tx("newClip.sourceVideos")),
    h("span", { class: "muted" }, plural(d.videos.length, tx("ui.videoCount"))),
    pickVideo(isCurrent, v => go("#/new/" + v.id))),
    d.videos.length ? h("div", { class: "rows" }, d.videos.map((v) => h("div", { class: "row" },
      h("img", { class: "thumb", src: `/api/videos/${v.id}/thumb`, alt: "", loading: "lazy" }),
      h("div", {}, h("b", {}, v.name), h("span", { class: "meta num" },
        `${mins(v.duration)}, ${v.size}, ${v.indexed ? (v.sentences ? tx("newClip.indexed", plural(v.sentences, tx("ui.sentence"))) : tx("newClip.indexedByItsShots")) : tx("newClip.notIndexedYet")}`)),
      h("div", { class: "inline" },
        h("button", { class: "quiet", onclick: () => go(`#/cut/${v.id}`) }, icon("cut"), tx("ui.quickCut")),
        h("button", { onclick: () => go(`#/new/${v.id}`) }, tx("newClip.makeAClip"))))))
      : h("p", { class: "muted" }, tx("newClip.videosYouMakeClipsFromAppear"))));
  $("view").replaceChildren(page);
  api("agents").then(({ agents }) => {
    if (!isCurrent() || agents.some(a => a.ready)) return;
    page.append(h("div", { class: "notice" }, h("span", {},
      tx("newClip.quickCutAndSavedEditsWork"),
      h("a", { href: "#/settings/agents" }, tx("ui.connectAnAgent")), ".")));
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
  }, h("summary", {}, icon("bulb"), h("b", {}, tx("newClip.videoPrompts")),
    h("span", { class: "prompt-summary" }, tx("newClip.previewOnly")), icon("chevron")), content);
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
      content.append(h("p", { class: "hint" }, tx("newClip.shotIdeasWorkWithUpTo")));
      return;
    }
    if (!want.trim() || !(+length >= 5 && +length <= 600)) {
      content.append(h("p", { class: "hint" }, !want.trim()
        ? tx("newClip.describeASubjectAndWhatChanges") : tx("newClip.chooseALengthFrom5To")));
      return;
    }
    content.setAttribute("aria-busy", "true");
    content.append(h("p", { class: "hint" }, tx("newClip.findingLocalShotIdeas")));
    async function search() {
      if (!visible()) return;
      const current = request = new AbortController();
      function failed() {
        if (current !== request || !visible()) return;
        cancel();
        content.append(h("p", { class: "hint", role: "status" }, tx("newClip.couldnTLoadShotIdeasYou")),
          h("button", { type: "button", onclick: () => update(0) }, tx("newClip.tryAgain")));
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
  topbar({ crumb: [h("a", { href: "#/" }, tx("ui.home")), " / ", h("b", {}, tx("newClip.newClip"))] });
  loading(tx("newClip.newClip"), true);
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
  const videos = h("div", { class: "picker", role: "radiogroup", "aria-label": tx("newClip.startingPoint") });
  const drawVideos = (list) => videos.replaceChildren(
    h("label", { class: "choice description" },
      h("input", { type: "radio", name: "video", value: "", checked: !f.video, onchange: () => selectSource(null) }),
      h("span", {}, h("b", {}, tx("newClip.startFromADescription")), h("span", { class: "meta" }, tx("newClip.yourAgentMakesTheMaterialIt")))),
    ...list.map((v) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "video", value: v.id, checked: v.id === f.video, onchange: () => selectSource(v.id) }),
    h("img", { src: `/api/videos/${v.id}/thumb`, alt: "" }),
    h("span", {}, h("b", {}, v.name), h("span", { class: "meta num" }, `${mins(v.duration)}, ${v.size}${v.indexed ? "" : tx("newClip.indexesFirstAboutAMinutePer")}`)))));
  if (!landing) drawVideos(d.videos);
  const chosen = h("div", { class: "chosen-file", hidden: !f.video });
  function showSource() {
    const v = source();
    chosen.hidden = !v;
    if (!v) { chosen.replaceChildren(); return; }
    chosen.replaceChildren(
      h("img", { src: `/api/videos/${v.id}/thumb`, alt: "" }),
      h("span", {}, h("b", {}, v.name), h("span", { class: "meta num" }, `${mins(v.duration)}, ${v.size}`)),
      h("button", { type: "button", class: "icon quiet", "aria-label": tx("ui.removeItem", v.name), onclick: () => {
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
    title: tx("newClip.createAnAnimatedTitleOnThis"), onclick: () => motionTitle({ size: f.size, isCurrent }) },
    icon("film"), tx("ui.motionTitle"));
  const local = h("button", { type: "button", class: "quiet", hidden: !f.video,
    title: tx("newClip.trimAndRearrangeRangesWithoutAn"), onclick: () => go("#/cut/" + f.video) },
    icon("cut"), tx("ui.quickCut"));

  const preview = shotIdeas(f, isCurrent);
  const wantLabel = h("span", { class: "field-label" });
  const describe = (e) => {
    f.want = e.target.value;
    trackBrief();
    preview.typing(e);
    check();
  };
  const wantBox = h("textarea", { value: f.want, rows: 3, oninput: describe, oncompositionend: describe,
    "aria-label": landing ? tx("newClip.videoBrief") : null });
  const suggestions = landing ? examples(wantBox) : null;
  function pressed(button) {
    for (const b of button.parentElement.children) b.setAttribute("aria-pressed", String(button === b));
  }
  const kind = h("div", { class: "seg", role: "group", "aria-label": tx("newClip.editBy") });
  const kindHint = h("span", { class: "hint" });
  const editBy = h("div", { class: "field edit-kind" }, h("span", { class: "field-label" }, tx("newClip.editBy")), kind, kindHint);
  const propose = h("input", { type: "checkbox", onchange: () => check() });
  const proposalOption = h("label", { class: "inline" }, propose, tx("newClip.showMeAPlanBeforeMaking"));
  const drawKind = () => {
    editBy.hidden = !f.video;
    if (suggestions) suggestions.hidden = !!f.video;
    proposalOption.hidden = !!f.video;
    wantBox.required = !f.video;
    if (!f.video) {
      wantLabel.textContent = tx("newClip.describeTheClip");
      wantBox.placeholder = landing ? tx("newClip.openOnACloseUpOf")
        : tx("newClip.aRainyParisStreetFoldsOpen");
      return;
    }
    kind.replaceChildren(...[[true, tx("newClip.whatIsSaid")], [false, tx("newClip.thePictures")]].map(([v, t]) =>
      h("button", { type: "button", "aria-pressed": String(f.talk === v), onclick: e => { f.talk = v; drawKind(); kind.querySelector('[aria-pressed="true"]').focus({ preventScroll: true }); check(); } }, t)));
    kindHint.textContent = f.talk ? tx("newClip.findPassagesInTheTranscriptAnd")
      : tx("newClip.chooseShotsFromTheFootageSkip");
    wantLabel.textContent = f.talk ? tx("newClip.whatShouldTheClipSay") : tx("newClip.whatShouldTheClipShow");
    wantBox.placeholder = f.talk ? tx("newClip.keepTheProblemTheRuleThat")
      : tx("newClip.cutTheBestMomentsOfThe");
  };
  drawKind();
  const extras = h("div", { class: "filelist" });
  const fileRow = (file, what, drop) => h("div", { class: "filerow" }, icon(file === f.music ? "music" : "film"),
    h("span", {}, h("b", {}, file.name), h("span", { class: "meta" }, what)),
    h("button", { type: "button", class: "quiet icon", "aria-label": tx("ui.removeItem", file.name), onclick: drop }, icon("x")));
  const drawExtras = () => extras.replaceChildren(
    ...(f.music ? [fileRow(f.music, tx("newClip.music"), () => { f.music = null; drawExtras(); })] : []),
    ...f.more.map((m, i) => fileRow(m, tx("newClip.footage"), () => { f.more.splice(i, 1); drawExtras(); })));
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
  const addMusic = picker("music", tx("ui.addMusic"), (files) => { f.music = files[0]; });
  const addMore = picker("more", tx("newClip.addFootage"), (files) => { f.more.push(...files.filter((x) => !f.more.some((m) => m.path === x.path))); });

  const lengthInput = h("input", {
    type: "number", min: 5, max: 600, step: 1, value: f.length, required: true, id: "len",
    oninput: (e) => { f.length = e.target.value; f.lengthTouched = true; drawChips(); check(); preview.update(220); },
  });
  const lengthHint = h("span", { class: "hint" });
  const chips = h("div", { class: "chips", role: "group", "aria-label": tx("newClip.commonLengths") });
  const drawChips = () => chips.replaceChildren(...(f.video ? [30, 45, 60, 90] : [6, 12, 15, 30]).map((n) => h("button", {
    type: "button", "aria-pressed": String(+f.length === n),
    onclick: e => { f.length = n; f.lengthTouched = true; lengthInput.value = n; pressed(e.currentTarget); check(); preview.update(0); },
  }, tx("ui.secondsValue", n))));
  drawChips();
  const shapeHint = h("span", { class: "hint" });
  const seg = h("div", { class: "seg shape-choice", role: "group", "aria-label": tx("ui.shape") });
  const drawSeg = () => seg.replaceChildren(...[[null, tx("ui.default")], ...SHAPES.filter(([v]) => f.video || v !== "source").map(([v]) => [v, v === "source" ? tx("ui.source") : RATIO[v]])]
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
        memoryHint.replaceChildren(h("summary", {}, plural(def.rules.length, tx("newClip.savedRule")) + tx("newClip.inTheAgentBrief")),
          h("ul", {}, def.rules.map(text => h("li", {}, text))));
        memoryHint.hidden = false;
      }
      rememberedShape = def.size;
      const at = def.group ? tx("newClip.for", def.group) : tx("newClip.forThisPurpose");
      shapeHint.textContent = !f.video && (!def.size || def.size === "source") ? tx("newClip.newScenesDefaultTo169") : def.size ? tx("newClip.yourDefaultKeptFromAReview", at, shape(def.size))
        : tx("newClip.usesTheSourceAspectRatio");
      lengthHint.textContent = def.length ? tx("newClip.youUsuallyKeepAboutS", Math.round(def.length), at) : "";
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
  const agents = h("div", { class: "agents", role: "radiogroup", "aria-label": tx("ui.agent"), hidden: true });
  const accessNote = h("span", { class: "hint" });
  function describeAgent() {
    const model = d.models?.[f.agent];
    selectedModel.replaceChildren(...(model ? modelSummary(model) : []));
  }
  describeAgent();
  const reviewHint = h("span", { id: "first-review-hint", class: "hint" });
  const firstReview = h("input", { type: "checkbox", "aria-describedby": reviewHint.id, onchange: () => check() });
  const reviewOption = h("div", { class: "field first-review", hidden: true },
    h("label", { class: "inline" }, firstReview, tx("newClip.reviewTheFirstCutAgainstMy")), reviewHint);
  const start = h("button", { class: f.agent ? "primary" : "", type: "submit" }, tx("newClip.makeTheClip"));
  const handoff = copyForAgent(() => briefPrompt(f, d.videos.find(v => v.id === f.video), !f.video && propose.checked), d.library);
  if (!f.agent) handoff.control.className = "primary";
  const count = h("div", { class: "seg", role: "group", "aria-label": tx("newClip.howManyClips") });
  const drawCount = () => {
    count.replaceChildren(...[1, 2, 3, 4, 5].map((n) => h("button", {
      type: "button", "aria-pressed": String(f.count === n), onclick: e => { f.count = n; pressed(e.currentTarget); check(); },
    }, String(n))));
    check();
  };
  const why = h("span", { class: "hint", id: "brief-hint", "aria-live": "polite" });
  start.setAttribute("aria-describedby", why.id);
  const runSummary = h("span", { class: "run-summary facts" });
  const reviewNotice = h("span", { class: "hint review-notice", hidden: true });
  const startingPoint = h("section", { class: "brief-sources", hidden: !d.videos.length },
    h("h2", {}, tx("newClip.startingPoint")), videos);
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
    const missing = !f.video && !f.want.trim() ? tx("newClip.describeTheClipOrChooseA")
      : !lengthInput.validity.valid ? tx("newClip.chooseAWholeNumberFrom5")
      : f.video && !d.videos.some(v => v.id === f.video) ? tx("newClip.chooseAnAvailableVideo") : "";
    const reviewer = d.agents?.find(a => a.id === f.agent);
    const reason = !["claude", "codex"].includes(f.agent) ? tx("newClip.chooseClaudeCodeOrCodexFor")
      : f.count !== 1 ? tx("newClip.availableForASingleClip")
      : f.video && f.talk ? tx("newClip.selectThePicturesToReviewA")
      : !f.video && propose.checked ? tx("newClip.availableWhenYouMakeTheClip")
      : f.length > 20 ? tx("newClip.availableForClipsUpTo20")
      : !f.want.trim() && f.video ? tx("newClip.describeWhatTheClipShouldShow")
      : Array.from(f.want.trim()).length > 800 ? tx("newClip.useABriefOfUpTo") : "";
    if (reason || firstReview.dataset.agent !== f.agent) firstReview.checked = false;
    firstReview.dataset.agent = f.agent || "";
    firstReview.disabled = !!reason || sending;
    reviewHint.textContent = reason || (firstReview.checked
      ? tx("newClip.ifAChangeLooksPromising") + reviewer.name + tx("newClip.getsTheBriefAndSampleFrames")
      : tx("newClip.compareASuggestedChangeAgainstYour"));
    start.textContent = !f.video && propose.checked ? tx("newClip.askForAPlan") : f.count > 1 ? tx("newClip.makeClips", f.count) : tx("newClip.makeTheClip");
    start.hidden = !f.agent;
    start.disabled = sending || !!missing || !f.agent;
    if (sending) start.replaceChildren(h("span", { class: "spin" }), tx("ui.starting"));
    handoff.control.disabled = sending || !!missing;
    handoff.sync();
    why.textContent = (f.want || f.video || f.lengthTouched ? missing : "") || (f.video && +f.length > sourceSeconds() && !f.more.length
      ? tx("newClip.theSourceIsALongerCut", secs(sourceSeconds()))
      : "");
    const plan = !f.video && propose.checked;
    const prefsLink = h("a", { href: "#/settings/agents" }, tx("ui.connectAnAgent"));
    accessNote.replaceChildren(...(connecting ? [tx("ui.checkingConnectedAgents")]
      : !f.agent ? [tx("newClip.useYourChatOr"), prefsLink, tx("newClip.toRunItHere")]
      : plan ? [tx("newClip.thisTurnUsesYourSubscriptionTo")]
      : d.settings.access === "own"
        ? [tx("newClip.usesYourSubscriptionAndYourAgent"), h("a", { href: "#/settings" }, tx("newClip.ownPermissions")), "."]
        : [tx("newClip.usesYourSubscriptionWith"), h("a", { href: "#/settings" }, tx("newClip.fullAccess")),
          tx("newClip.toFilesShellWebAndMcp")]));
    const ratio = RATIO[f.size || rememberedShape] || (f.video ? tx("ui.source") : "16:9");
    const review = plan ? tx("newClip.planFirst") : firstReview.checked ? tx("newClip.reviewOn") : tx("newClip.reviewOff");
    runSummary.replaceChildren(...facts([f.length && f.length + tx("ui.secondsSuffix"), plural(f.count, tx("ui.clipCount")), ratio,
      reviewer?.name || (connecting ? tx("ui.checking") : tx("newClip.clipboard")), review,
      f.video && (f.talk ? tx("ui.speech") : tx("newClip.pictures"))]));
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
      h("summary", {}, h("span", { class: "field-label" }, tx("newClip.editOptions")), runSummary, icon("chevron")),
      h("div", { class: "brief-output" },
        editBy,
        h("div", { class: "inline" }, addMusic, addMore),
        proposalOption,
        h("label", { class: "field" }, h("span", { class: "field-label" }, tx("newClip.whoIsItForAndWhere")),
        h("input", {
          type: "text", list: "purposes", placeholder: tx("ui.linkedinReelForManagers"), autocomplete: "off",
          oninput: (e) => { f.purpose = e.target.value; loadHint(); check(); preview.typing(e); },
          oncompositionend: (e) => { f.purpose = e.target.value; preview.typing(e); },
        }),
        h("datalist", { id: "purposes" }, purposes.map((p) => h("option", { value: p })))),
        h("div", { class: "field" }, h("label", { class: "field-label", for: "len" }, tx("newClip.targetLengthInSeconds")),
          h("div", { class: "inline preset-times" }, lengthInput, chips), lengthHint),
        h("div", { class: "field-row" }, h("span", { class: "field-label" }, tx("newClip.howManyClips")), count),
        h("div", { class: "field" }, h("span", { class: "field-label" }, tx("ui.shape")), seg, shapeHint),
        h("div", { class: "field agent-choice" },
          h("div", { class: "field-row" }, h("span", { class: "field-label" }, tx("ui.agent")), selectedModel),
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
    h("div", { class: "page-head" }, h("h1", {}, tx("newClip.newClip")), editSample(isCurrent)), form);
  $("view").replaceChildren(root);
  return () => {
    root.querySelector("video")?.pause();
    clearTimeout(hintTimer);
    preview.cancel();
  };
}
