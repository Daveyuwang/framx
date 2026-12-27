// Source times stay in seconds until the normal renderer snaps cuts to output frames.
import { tx } from "./i18n.js";
import { $, api, clock, go, h, icon, loading, plural, secs, toast, topbar } from "./api.js";
import { createHistory, pushHistory, redoHistory, stepTime, undoHistory } from "./draft.js";
import { copyForAgent } from "./handoff.js";
import { createPlayhead } from "./playhead.js";
import { pickSpeech } from "./speech.js";

export async function quickCut(id, isCurrent) {
  topbar({ crumb: [h("a", { href: "#/" }, tx("ui.library")), tx("quickCut.quickCut")] });
  loading(tx("ui.quickCut"), true);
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
  const gap = Math.max(0.021, 1 / (fps || 30));
  const rounded = t => Math.round(t * 1000) / 1000;
  const unsaved = () => !done && (saving || !!state().captions || JSON.stringify(state().ranges) !== JSON.stringify(initial.ranges));

  const video = h("video", { src: "/api/" + path + "/file", playsinline: true, preload: "auto", "aria-label": name });
  const player = createPlayhead(video);
  const fallback = h("div", { class: "cut-fallback", hidden: true },
    h("p", {}, tx("quickCut.thisBrowserCanTPlayThe")));
  const seek = h("input", { type: "range", min: 0, max: duration, step: 0.001, value: 0, "aria-label": tx("quickCut.sourcePlayhead"),
    oninput: () => jump(position()), onkeydown: e => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      const next = stepTime(position(), fps || 30, e.key === "ArrowRight" ? 1 : -1, !e.shiftKey);
      jump(Math.min(duration, Math.max(0, next)));
    } });
  const play = h("button", { class: "icon", "aria-label": tx("quickCut.playSource"), title: tx("quickCut.playSourceSpace"), onclick: toggle });
  const time = h("span", { class: "num" });
  const watch = h("button", { onclick: playCut }, icon("play"), tx("quickCut.playCut"));
  const split = h("button", { title: tx("quickCut.splitAtThePlayheadS"), onclick: splitHere }, icon("cut"), tx("quickCut.splitHere"));
  const add = h("button", { class: "quiet", title: tx("quickCut.keepAnotherRangeFromThePlayhead"), onclick: () => {
    const start = position();
    change(s => { s.ranges.push([start, duration]); s.selected = s.ranges.length - 1; });
    marks[1].number.focus();
    marks[1].number.select();
  } }, icon("plus"), tx("quickCut.addRange"));
  const undo = h("button", { class: "quiet icon", "aria-label": tx("ui.undo"), title: tx("quickCut.undoZ"), onclick: () => step(false) }, icon("undo"));
  const redo = h("button", { class: "quiet icon", "aria-label": tx("ui.redo"), title: tx("quickCut.redoZ"), onclick: () => step(true) }, icon("redo"));
  const list = h("ol", { class: "cut-list", "aria-label": tx("quickCut.rangesToKeep") });
  const summary = h("p", { class: "num muted", role: "status" });
  const explanation = h("p", { class: "hint" });
  const captions = h("input", {type:"checkbox", onchange:()=>change(s=>{s.captions = captions.checked;})});
  const captionField = h("label",{class:"inline"},captions,tx("quickCut.addCaptionsAndSrt"));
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
  }},icon("search"),tx("ui.selectByText"));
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
  const create = h("button", { class: "primary", onclick: save }, tx("quickCut.createCut"));
  const error = h("p", { class: "notice error", role: "alert", hidden: true });
  const marks = [tx("ui.start"), tx("ui.end")].map((label, i) => {
    const number = h("input", { type: "number", class: "num", min: 0, max: duration, step: 0.001,
      "aria-label": label + tx("quickCut.inSeconds"), onchange: () => mark(i, number.valueAsNumber),
      onkeydown: e => { if (e.key === "Enter") number.blur(); } });
    const button = h("button", { title: i ? tx("quickCut.setEndAtPlayheadO") : tx("quickCut.setStartAtPlayheadI"),
      onclick: () => mark(i, position()) }, tx("quickCut.set") + label.toLowerCase(), h("kbd", {}, i ? "O" : "I"));
    return { number, button, field: h("div", { class: "cut-point" }, button, number, h("span", { class: "muted" }, tx("ui.secondsUnit"))) };
  });
  const film = trimFilm();
  let animation = 0;
  const work = h("div", { class: "cut-work" },
    h("section", { class: "cut-source", "aria-label": tx("ui.source") },
      h("div", { class: "cut-picture" }, video, fallback),
      h("div", { class: "cut-player" }, play, time, h("span", { class: "num muted" }, "/ " + clock(duration)), split),
      film.element,
      h("div", { class: "cut-marks" }, marks.map(m => m.field)),
      h("p", { class: "hint" }, tx("quickCut.dragTheOrangeHandlesOrEnter"))),
    h("section", { class: "panel cut-order", "aria-label": tx("ui.cut") },
      h("div", { class: "field-row" }, h("h2", {}, tx("quickCut.keepInThisOrder")), watch),
      audio && speech, list, h("div", { class: "field-row" }, summary, add), captionField, error,
      h("div", { class:"cut-deliver" }, create, handoff.control), handoff.fallback, explanation));
  $("view").replaceChildren(h("div", { class: "page cut-page" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, tx("ui.quickCut")), h("p", { class: "num" }, name, " / ", size)),
      h("div", { class: "actions" }, undo, redo)), work));

  function trimFilm() {
    const samples = Math.max(3, Math.min(10, Math.ceil(duration * 3)));
    const thumbs = h("div", { class: "trim-pictures", "aria-hidden": "true" },
      Array.from({ length: samples }, (_, i) => h("img", { alt: "", draggable: false,
        src: `/api/${path}/thumb?t=${(duration * (i + .5) / samples).toFixed(3)}&v=${version}`,
        onerror: e => { e.target.style.visibility = "hidden"; } })));
    const handles = [tx("ui.start").toLowerCase(), tx("ui.end").toLowerCase()].map((word, edge) => {
      let drag = null;
      const control = h("div", { tabindex: 0, class: "trim-handle", role: "slider",
        "aria-label": tx("quickCut.trim") + word, title: tx("quickCut.dragToTrim") + word });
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
        const step = dir => stepTime(active()[edge], fps || 30, dir, !e.shiftKey);
        const next = { ArrowLeft: step(-1), ArrowDown: step(-1), ArrowRight: step(1), ArrowUp: step(1),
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
        handle.setAttribute("aria-valuetext", (i ? b : a) + tx("quickCut.seconds"));
      });
    }
    return { element, show };
  }
  function pause() {
    cancelAnimationFrame(animation);
    preview = false;
    video.pause();
    watch.replaceChildren(icon("play"), tx("quickCut.playCut"));
  }
  function jump(t) {
    pause();
    if (!video.error) player.seek(t);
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
    toast(tx("quickCut.couldNotPlayThisVideoCheck"), true);
  }
  function playCut() {
    if (preview) return pause();
    preview = true;
    watch.replaceChildren(icon("stop"), tx("ui.stop"));
    select(0);
    player.seek(active()[0]);
    video.play().catch(playError);
    function onFrame() {
      if (!preview || !isCurrent()) return;
      tick();
      if (preview) animation = requestAnimationFrame(onFrame);
    }
    animation = requestAnimationFrame(onFrame);
  }
  function tick() {
    if (preview && !video.seeking && (video.ended || player.time() >= active()[1])) {
      if (state().selected + 1 === state().ranges.length) {
        pause();
        player.seek(active()[1]);
      } else {
        select(state().selected + 1);
        player.seek(active()[0]);
        if (video.paused) video.play().catch(playError);
      }
    }
    updateTime(player.time());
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
    const label = video.paused ? tx("quickCut.playSource") : tx("ui.pause");
    if (play.getAttribute("aria-label") !== label || !play.firstChild) {
      play.setAttribute("aria-label", label);
      play.title = label + tx("quickCut.space");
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
      error.textContent = tx("quickCut.keepAtLeast002Seconds");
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
    explanation.textContent = state().transcript ? tx("quickCut.createsAnEditableCopyFromThis")
      : tx("quickCut.createsAnEditableCopyOnThis");
    handoff.sync();
    summary.textContent = plural(ranges.length, tx("quickCut.range")) + ", " + secs(ranges.reduce((t, [a, b]) => t + b - a, 0));
    list.replaceChildren(...ranges.map(([a, b], i) => {
      const control = (key, move, glyph, label, disabled) => h("button", { class: "quiet icon " + key, disabled,
        "aria-label": label, title: label, onclick: () => reorder(i, move) }, icon(glyph));
      return h("li", {}, h("button", { class: "select", onclick: () => { select(i); jump(a); } },
        h("span", { class: "num" }, i + 1),
        h("span", { class: "num" }, clock(a), " – ", clock(b), h("small", {}, secs(b - a)))),
        control("earlier", -1, "up", tx("quickCut.moveRange") + (i + 1) + tx("ui.earlier"), !i),
        control("later", 1, "down", tx("quickCut.moveRange") + (i + 1) + tx("ui.later"), i === ranges.length - 1),
        control("remove", 0, "trash", tx("quickCut.removeRange") + (i + 1), ranges.length < 2));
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
    create.replaceChildren(h("span", { class: "spin" }), tx("ui.rendering"));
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
      create.replaceChildren(tx("quickCut.createCut"));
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
    player.reset();
    picker?.close();
    video.removeAttribute("src");
    video.load();
    removeEventListener("keydown", shortcut);
    removeEventListener("beforeunload", leave);
  };
  cleanup.canLeave = () => !unsaved() || confirm(saving
    ? tx("quickCut.renderingWillContinueLeaveQuickCut") : tx("quickCut.discardTheseRangesAndLeaveQuick"));
  return cleanup;
}
