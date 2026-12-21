// Source times stay in seconds until the normal renderer snaps cuts to output frames.
import { $, api, clock, go, h, icon, loading, plural, secs, toast, topbar } from "./api.js";
import { createHistory, pushHistory, redoHistory, undoHistory } from "./draft.js";
import { copyForAgent } from "./handoff.js";
import { pickSpeech } from "./speech.js";

export async function quickCut(id, isCurrent) {
  topbar({ crumb: [h("a", { href: "#/" }, "Library"), " / Quick cut"] });
  loading("Quick cut", true);
  const path = "videos/" + id;
  const { name, duration, size, version, fps, audio, source, library } = await api(path + "/info");
  let picker;
  if (!isCurrent()) return;
  const initial = { ranges: [[0, duration]], selected: 0 };
  let history = createHistory(initial);
  let preview = false, saving = false, done = false;
  const state = () => history.present;
  const active = () => state().ranges[state().selected];
  const position = () => Math.min(duration, +seek.value);
  const frame = 1 / (fps || 30);
  const gap = Math.max(0.021, frame);
  const rounded = t => Math.round(t * 1000) / 1000;
  const unsaved = () => !done && (saving || !!state().captions || JSON.stringify(state().ranges) !== JSON.stringify(initial.ranges));

  const video = h("video", { src: "/api/" + path + "/file", playsinline: true, preload: "auto", "aria-label": name });
  const fallback = h("div", { class: "cut-fallback", hidden: true },
    h("p", {}, "This browser can’t play the source. You can still cut by time."));
  const seek = h("input", { type: "range", min: 0, max: duration, step: 0.001, value: 0, "aria-label": "Source playhead",
    oninput: () => jump(position()), onkeydown: e => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      jump(Math.min(duration, Math.max(0, position() + (e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? 1 : frame))));
    } });
  const play = h("button", { class: "icon", "aria-label": "Play source", title: "Play source (Space)", onclick: toggle });
  const time = h("span", { class: "num" });
  const watch = h("button", { onclick: playCut }, icon("play"), "Play cut");
  const split = h("button", { title: "Split at the playhead (S)", onclick: splitHere }, icon("cut"), "Split here");
  const add = h("button", { class: "quiet", title: "Keep another range from the playhead to the end", onclick: () => {
    const start = position();
    change(s => { s.ranges.push([start, duration]); s.selected = s.ranges.length - 1; });
    marks[1].number.focus();
    marks[1].number.select();
  } }, icon("plus"), "Add range");
  const undo = h("button", { class: "quiet icon", "aria-label": "Undo", title: "Undo (⌘Z)", onclick: () => step(false) }, icon("undo"));
  const redo = h("button", { class: "quiet icon", "aria-label": "Redo", title: "Redo (⇧⌘Z)", onclick: () => step(true) }, icon("redo"));
  const list = h("ol", { class: "cut-list", "aria-label": "Ranges to keep" });
  const summary = h("p", { class: "num muted", role: "status" });
  const explanation = h("p", { class: "hint" });
  const captions = h("input", {type:"checkbox", onchange:()=>change(s=>{s.captions = captions.checked;})});
  const captionField = h("label",{class:"inline"},captions,"Add captions and SRT");
  const speech = h("button", {type:"button", class:"quiet", onclick:()=>{
    pause();
    picker = pickSpeech({path, version, previous:state().selection, omit:state().omit, append:unsaved() && !state().selection,
      onApply:(ranges,selection,append,remove)=>{
        change(s=>{
          s.selected = append ? s.ranges.length : 0;
          s.ranges = append ? [...s.ranges, ...ranges] : ranges;
          s.selection = append ? null : selection;
          s.transcript = selection.transcript;
          s.omit = remove;
          s.captions = s.captions ?? !remove;
        });
        jump(active()[0]);
      }});
  }},icon("search"),"Select by text");
  const handoff = copyForAgent(()=>{
    const s = state();
    const remove = s.selection && s.omit;
    const pick = s.selection ? {[remove ? "remove" : "selection"]:s.selection} : {cuts:s.ranges};
    const edit = {video:source,version,...pick,captions:!!s.captions};
    return (remove ? "Cut out only these lines and keep the rest of the recording. "
      : "Make an editable cut from these source selections in order. ") + "Keep the original pace. " +
      "Use edit_video with a new output and these arguments. Check the file, report findings and give me the link. " +
      "Leave the editor closed.\n" + JSON.stringify(edit);
  }, library);
  handoff.control.classList.add("quiet");
  const create = h("button", { class: "primary", onclick: save }, "Create cut");
  const error = h("p", { class: "notice error", role: "alert", hidden: true });
  const marks = ["Start", "End"].map((label, i) => {
    const number = h("input", { type: "number", class: "num", min: 0, max: duration, step: 0.001,
      "aria-label": label + " in seconds", onchange: () => mark(i, number.valueAsNumber),
      onkeydown: e => { if (e.key === "Enter") number.blur(); } });
    const button = h("button", { title: i ? "Set end at playhead (O)" : "Set start at playhead (I)",
      onclick: () => mark(i, position()) }, "Set " + label.toLowerCase(), h("kbd", {}, i ? "O" : "I"));
    return { number, button, field: h("div", { class: "cut-point" }, button, number, h("span", { class: "muted" }, "s")) };
  });
  const film = trimFilm();
  let animation = 0;
  const work = h("div", { class: "cut-work" },
    h("section", { class: "cut-source", "aria-label": "Source" },
      h("div", { class: "cut-picture" }, video, fallback),
      h("div", { class: "cut-player" }, play, time, h("span", { class: "num muted" }, "/ " + clock(duration)), split),
      film.element,
      h("div", { class: "cut-marks" }, marks.map(m => m.field)),
      h("p", { class: "hint" }, "Drag the orange handles or enter times in seconds. Arrow keys step through frames.")),
    h("section", { class: "panel cut-order", "aria-label": "Cut" },
      h("div", { class: "field-row" }, h("h2", {}, "Keep in this order"), watch),
      audio && speech, list, h("div", { class: "field-row" }, summary, add), captionField, error,
      h("div", { class:"cut-deliver" }, create, handoff.control), handoff.fallback, explanation));
  $("view").replaceChildren(h("div", { class: "page cut-page" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Quick cut"), h("p", { class: "num" }, name, " / ", size)),
      h("div", { class: "actions" }, undo, redo)), work));

  function trimFilm() {
    const samples = Math.max(3, Math.min(10, Math.ceil(duration * 3)));
    const thumbs = h("div", { class: "trim-pictures", "aria-hidden": "true" },
      Array.from({ length: samples }, (_, i) => h("img", { alt: "", draggable: false,
        src: `/api/${path}/thumb?t=${(duration * (i + .5) / samples).toFixed(3)}&v=${version}`,
        onerror: e => { e.target.style.visibility = "hidden"; } })));
    const handles = ["start", "end"].map((word, edge) => {
      let drag = null;
      const control = h("div", { tabindex: 0, class: "trim-handle", role: "slider",
        "aria-label": "Trim " + word, title: "Drag to trim " + word });
      const bounded = value => rounded(edge ? Math.min(duration, Math.max(active()[0] + gap, value))
        : Math.max(0, Math.min(active()[1] - gap, value)));
      control.addEventListener("pointerdown", e => {
        if (drag || e.button || !e.isPrimary) return;
        pause();
        drag = { x: e.clientX, value: active()[edge], id: e.pointerId, range: [...active()] };
        control.setPointerCapture(e.pointerId);
      });
      control.addEventListener("pointermove", e => {
        if (!drag || e.pointerId !== drag.id) return;
        const next = bounded(drag.value + (e.clientX - drag.x) * duration / element.clientWidth);
        drag.range[edge] = next;
        show(drag.range);
        marks[edge].number.value = next;
        jump(next);
      });
      control.addEventListener("pointerup", e => {
        if (!drag || e.pointerId !== drag.id) return;
        const value = drag.range[edge];
        drag = null;
        mark(edge, value);
      });
      control.addEventListener("lostpointercapture", () => {
        if (!drag) return;
        const original = drag.value;
        drag = null;
        select(state().selected);
        jump(original);
      });
      control.addEventListener("keydown", e => {
        const delta = e.shiftKey ? 1 : frame;
        const t = active()[edge];
        const next = { ArrowLeft: t-delta, ArrowDown: t-delta, ArrowRight: t+delta, ArrowUp: t+delta,
          Home: 0, End: duration }[e.key];
        if (typeof next !== "number") return;
        e.preventDefault();
        mark(edge, bounded(next));
      });
      return control;
    });
    const element = h("div", { class: "trim-film" }, thumbs, h("div", { class: "trim-selection" }), seek, handles);
    function show([a, b]) {
      element.style.setProperty("--in", a / duration * 100 + "%");
      element.style.setProperty("--out", b / duration * 100 + "%");
      handles.forEach((handle, i) => {
        handle.setAttribute("aria-valuemin", i ? rounded(a + gap) : 0);
        handle.setAttribute("aria-valuemax", i ? duration : rounded(b - gap));
        handle.setAttribute("aria-valuenow", i ? b : a);
        handle.setAttribute("aria-valuetext", (i ? b : a) + " seconds");
      });
    }
    return { element, show };
  }
  function pause() {
    cancelAnimationFrame(animation);
    preview = false;
    video.pause();
    watch.replaceChildren(icon("play"), "Play cut");
  }
  function jump(t) {
    pause();
    if (!video.error) video.currentTime = t;
    updateTime(t);
  }
  function toggle() {
    if (!video.paused) return pause();
    if (video.ended) jump(0);
    video.play().catch(playError);
  }
  function playError(err) {
    if (err.name === "AbortError" || !isCurrent()) return;
    pause();
    toast("Could not play this video. Check the source file.", true);
  }
  function playCut() {
    if (preview) return pause();
    preview = true;
    watch.replaceChildren(icon("stop"), "Stop");
    select(0);
    video.currentTime = active()[0];
    video.play().catch(playError);
    function onFrame() {
      if (!preview || !isCurrent()) return;
      tick();
      if (preview) animation = requestAnimationFrame(onFrame);
    }
    animation = requestAnimationFrame(onFrame);
  }
  function tick() {
    if (preview && !video.seeking && (video.ended || video.currentTime >= active()[1])) {
      if (state().selected + 1 === state().ranges.length) {
        pause();
        video.currentTime = active()[1];
      } else {
        select(state().selected + 1);
        video.currentTime = active()[0];
        if (video.paused) video.play().catch(playError);
      }
    }
    updateTime(video.currentTime);
  }
  function updateTime(t) {
    seek.value = t;
    time.textContent = clock(t);
    seek.setAttribute("aria-valuetext", clock(t));
    const [a, b] = active();
    marks[0].button.disabled = b - position() < 0.02;
    marks[1].button.disabled = position() - a < 0.02;
    split.disabled = marks.some(mark => mark.button.disabled);
    add.disabled = duration - position() < 0.02;
    const label = video.paused ? "Play source" : "Pause";
    if (play.getAttribute("aria-label") !== label || !play.firstChild) {
      play.setAttribute("aria-label", label);
      play.title = label + " (Space)";
      play.replaceChildren(icon(video.paused ? "play" : "pause"));
    }
  }

  function change(apply) {
    pause();
    history = pushHistory(history, state());
    const s = state(), selection = s.selection, before = selection && JSON.stringify(s.ranges);
    apply(s);
    if (selection && s.selection === selection && JSON.stringify(s.ranges) !== before) s.selection = null;
    draw();
  }
  function step(forward) {
    pause();
    history = (forward ? redoHistory : undoHistory)(history);
    draw();
    jump(active()[0]);
    const action = forward ? redo : undo;
    if (action.disabled) (forward ? undo : redo).focus();
  }
  function mark(edge, t) {
    if (!Number.isFinite(t) || t < 0 || t > duration || (edge ? t - active()[0] : active()[1] - t) < 0.02) {
      marks[edge].number.value = active()[edge];
      error.textContent = "Keep at least 0.02 seconds within the source.";
      error.hidden = false;
      return;
    }
    if (t !== active()[edge]) change(() => { active()[edge] = t; });
    jump(t);
  }
  function splitHere() {
    if (split.disabled) return;
    const at = position(), [a, b] = active();
    change(s => { s.ranges.splice(s.selected, 1, [a, at], [at, b]); s.selected++; });
    focusRow();
  }
  function focusRow(key = "select") {
    const row = list.children[state().selected];
    const target = row.querySelector("." + key + ":enabled") || row.querySelector(".select");
    target.focus();
  }
  function reorder(i, delta) {
    change(s => {
      const [item] = s.ranges.splice(i, 1);
      if (delta) s.ranges.splice(i + delta, 0, item);
      s.selected = Math.min(i + delta, s.ranges.length - 1);
    });
    jump(active()[0]);
    focusRow(delta < 0 ? "earlier" : delta > 0 ? "later" : "select");
  }
  function select(i) {
    state().selected = i;
    const [a, b] = active();
    marks[0].number.value = a;
    marks[1].number.value = b;
    [...list.children].forEach((el, k) => el.querySelector(".select").setAttribute("aria-pressed", String(k === i)));
    film.show([a, b]);
    updateTime(position());
  }
  function draw() {
    const { ranges, selected } = state();
    error.hidden = true;
    undo.disabled = !history.past.length;
    redo.disabled = !history.future.length;
    captionField.hidden = !state().transcript;
    captions.checked = !!state().captions;
    explanation.textContent = state().transcript ? "Creates an editable copy from this transcript on your Mac."
      : "Creates an editable copy on this Mac. Cutting by time skips transcription.";
    handoff.sync();
    summary.textContent = plural(ranges.length, "range") + ", " + secs(ranges.reduce((t, [a, b]) => t + b - a, 0));
    list.replaceChildren(...ranges.map(([a, b], i) => {
      const control = (key, move, glyph, label, disabled) => h("button", { class: "quiet icon " + key, disabled,
        "aria-label": label, title: label, onclick: () => reorder(i, move) }, icon(glyph));
      return h("li", {}, h("button", { class: "select", onclick: () => { select(i); jump(a); } },
        h("span", { class: "num" }, i + 1),
        h("span", { class: "num" }, clock(a), " – ", clock(b), h("small", {}, secs(b - a)))),
        control("earlier", -1, "up", "Move range " + (i + 1) + " earlier", !i),
        control("later", 1, "down", "Move range " + (i + 1) + " later", i === ranges.length - 1),
        control("remove", 0, "trash", "Remove range " + (i + 1), ranges.length < 2));
    }));
    select(selected);
  }
  async function save() {
    if (saving) return;
    pause();
    saving = true;
    work.inert = true;
    undo.disabled = redo.disabled = true;
    error.hidden = true;
    create.replaceChildren(h("span", { class: "spin" }), "Rendering…");
    try {
      const {ranges, captions, transcript} = state();
      const cut = await api(path + "/cut", {ranges, version, captions, transcript});
      done = true;
      if (isCurrent()) go("#/clip/" + cut.id);
    } catch (err) {
      if (!isCurrent()) return;
      saving = false;
      work.inert = false;
      draw();
      error.textContent = err.message;
      error.hidden = false;
      create.replaceChildren("Create cut");
      create.focus();
    }
  }
  function shortcut(e) {
    if (saving || e.defaultPrevented || e.isComposing || e.target.matches("input[type=number]")) return;
    const key = e.key.toLowerCase();
    if (e.ctrlKey || e.metaKey) {
      if (key !== "z") return;
      step(e.shiftKey);
    } else if (e.altKey) return;
    else if (key === " " && !e.target.matches("button")) toggle();
    else if (key === "s") splitHere();
    else if (key === "i" || key === "o") marks[Number(key === "o")].button.click();
    else return;
    e.preventDefault();
  }
  video.onplay = video.onpause = video.ontimeupdate = video.onended = tick;
  video.onerror = () => {
    pause();
    video.hidden = true;
    fallback.hidden = false;
    watch.disabled = play.disabled = true;
  };
  function leave(e) { if (unsaved()) { e.preventDefault(); e.returnValue = ""; } }
  addEventListener("keydown", shortcut);
  addEventListener("beforeunload", leave);
  draw();
  const cleanup = () => {
    pause();
    picker?.close();
    video.removeAttribute("src");
    video.load();
    removeEventListener("keydown", shortcut);
    removeEventListener("beforeunload", leave);
  };
  cleanup.canLeave = () => !unsaved() || confirm(saving
    ? "Rendering will continue. Leave Quick cut?" : "Discard these ranges and leave Quick cut?");
  return cleanup;
}
