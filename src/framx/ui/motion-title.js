// One local composer for a first title or any title on the editing timeline.
import { RATIO, SHAPES, api, go, h, icon } from "./api.js";

export function motionTitle({ clip, size, onSave, hasMix, previewMix, isCurrent = () => true } = {}) {
  const fresh = !onSave;
  const card = clip?.motion;
  const fields = [
    ["Headline", "Sound in orbit"],
    ["Supporting text", "A short line under the headline"],
    ["Label", "Optional series or chapter name"],
  ].map(([name, placeholder], i) => h(i === 1 ? "textarea" : "input", {
    "aria-label": name, placeholder, required: !i,
    value: [clip?.title[0] || "Sound in orbit", clip?.title.slice(1).join("\n") || "", card?.label || ""][i],
    ...(i === 1 ? { rows: 2 } : { type: "text", maxlength: i ? 64 : 240 }),
  }));
  const [headline, detail, label] = fields;
  const palettes = [["Orbit", "#ff602d", "#111214"], ["Wave", "#1854ff", "#f5f2eb"], ["Stack", "#d8fa40", "#112c26"],
    ["Marquee", "#ffc665", "#101932"], ["Ripple", "#bcefe7", "#062928"]];
  let style = card?.style || "orbit", custom = !!card;
  const colour = (name, value) => h("input", { type: "color", "aria-label": name, value,
    oninput: () => { custom = true; } });
  const accent = colour("Accent colour", card?.accent || palettes[0][1]);
  const background = colour("Background colour", clip?.background || palettes[0][2]);
  const length = h("input", { type: "number", min: 0.5, max: 60, step: "any", value: clip?.d || 3,
    "aria-label": "Title duration in seconds", required: true });
  const shape = h("select", { "aria-label": "Title shape" }, SHAPES.slice(1).map(([key, name]) =>
    h("option", { value: key, selected: key === size }, name)));
  const group = h("div", { class: "seg", role: "group", "aria-label": "Motion style" }, palettes.map(([name, a, b]) =>
    h("button", { type: "button", "aria-pressed": String(style === name.toLowerCase()), onclick: e => {
      style = name.toLowerCase();
      for (const btn of group.children) btn.setAttribute("aria-pressed", String(btn === e.currentTarget));
      if (!custom) { accent.value = a; background.value = b; }
      schedule(0);
    } }, name)));
  let sound = null, picking = false;
  const follow = h("input", { type: "checkbox", checked: card?.sync === "mix" });
  const followRow = h("label", { class: "motion-follow" }, follow, "Move with the soundtrack");
  const addSound = h("button", { type: "button", class: "small", onclick: pickAudio }, icon("music"), "Add audio…");
  const fileName = h("strong");
  const fileLength = h("span", { class: "hint" });
  const remove = h("button", { type: "button", class: "icon quiet", "aria-label": "Remove audio", onclick: () => {
    sound = null;
    follow.checked = false;
    showSound();
    schedule(0);
    addSound.focus();
  } }, icon("x"));
  const fileRow = h("div", { class: "motion-audio" }, icon("music"), h("div", {}, fileName, fileLength), remove);
  const soundtrack = h("fieldset", { class: "motion-sound", "aria-label": "Soundtrack" }, addSound, fileRow, followRow);
  function showSound() {
    soundtrack.hidden = !fresh && (style !== "wave" || !hasMix);
    addSound.hidden = !fresh || !!sound;
    fileRow.hidden = !sound;
    followRow.hidden = style !== "wave" || (fresh ? !sound : !hasMix);
    if (sound) {
      fileName.textContent = fileName.title = sound.name;
      fileLength.textContent = Math.min(length.valueAsNumber || 0, sound.duration).toFixed(2)
        + " of " + sound.duration.toFixed(2) + " s";
    }
  }
  async function pickAudio() {
    if (picking || working) return;
    picking = true;
    save.disabled = addSound.disabled = true;
    frame.pause();
    try {
      const { files } = await api("pick", { kind: "music", forTitle: true });
      if (!files.length || !dlg.open || !isCurrent()) return;
      const chosen = files[0];
      if (!chosen.sound || !(chosen.duration >= .5)) throw Error("Choose at least half a second of sound.");
      sound = chosen;
      // A short jingle uses its full duration. A longer selection starts at zero.
      length.value = String(Math.min(60, Math.round(sound.duration * 30) / 30));
      follow.checked = true;
      schedule(0);
      remove.focus({ preventScroll: true });
      if (matchMedia("(max-width: 760px)").matches) dlg.scrollTop = 0;
    } catch (err) {
      warn(err.message);
    } finally {
      picking = addSound.disabled = false;
      save.disabled = !valid || working;
    }
  }
  const data = () => ({
    title: [headline.value.trim(), ...detail.value.split("\n").map(s => s.trim()).filter(Boolean)],
    motion: { style, label: label.value.trim(), accent: accent.value,
      ...(!followRow.hidden && follow.checked ? { sync: "mix" } : {}) }, background: background.value,
    ...(sound ? { sound: sound.sound } : {}),
    duration: length.valueAsNumber, size: fresh ? shape.value : size,
  });

  let url, timer, epoch = 0, controller, working = false, valid = false;
  const frame = h("video", { playsinline: true, muted: true, "aria-label": "Motion title preview" });
  frame.muted = true;
  const play = h("button", { type: "button", class: "quiet small", disabled: true, onclick: () => {
    if (frame.paused) {
      frame.currentTime = 0;
      frame.muted = !sound && !data().motion.sync;
      frame.play().catch(() => { hint.textContent = "This browser could not play the preview."; });
    } else frame.pause();
  } });
  const sync = () => play.replaceChildren(icon(frame.paused ? "play" : "pause"), frame.paused ? sound || data().motion.sync ? "Play with sound" : "Play preview" : "Pause preview");
  sync();
  frame.onplay = frame.onpause = sync;
  const hint = h("span", { class: "hint", role: "status" });
  const warning = h("p", { class: "notice error", role: "alert", hidden: true });
  const cancel = h("button", { type: "button", class: "quiet", onclick: () => dlg.close() }, "Cancel");
  const submitText = fresh ? "Create clip" : clip ? "Apply changes" : "Add title";
  const save = h("button", { type: "submit", class: "primary", disabled: true }, submitText);
  const field = (text, el) => h("label", { class: "field" }, h("span", { class: "field-label" }, text), el);
  const inputs = h("fieldset", { class: "motion-fields" }, group, field("Headline", headline),
    field("Supporting text", detail), field("Label", label),
    h("div", { class: "motion-row" }, field("Accent", accent), field("Background", background), field("Duration (s)", length)),
    fresh ? field("Shape", shape) : null, warning);
  const form = h("form", { oninput: e => { if (!e.isComposing) schedule(); }, oncompositionend: () => schedule(),
    onsubmit: async e => {
      e.preventDefault();
      if (!valid || working || picking || !isCurrent()) return;
      const spec = data();
      try {
        working = true;
        save.disabled = cancel.disabled = inputs.disabled = soundtrack.disabled = play.disabled = true;
        frame.pause();
        save.textContent = fresh ? "Rendering…" : "Applying…";
        if (fresh) {
          const { id } = await api("motion-title", spec);
          if (isCurrent()) go("#/clip/" + id);
        } else onSave(spec);
        dlg.close();
      } catch (ex) {
        working = false;
        save.disabled = cancel.disabled = inputs.disabled = soundtrack.disabled = play.disabled = false;
        save.textContent = submitText;
        warn(ex.message);
      }
    } },
    h("h2", { id: "motion-heading" }, clip ? "Edit motion title" : "Motion title"),
    h("div", { class: "motion-work" },
      h("div", { class: "motion-monitor" }, h("div", { class: "motion-picture" }, frame),
        h("div", { class: "field-row" }, play, hint), soundtrack), inputs),
    h("div", { class: "motion-actions" }, h("span", { class: "hint" }, fresh ? "Rendered on this Mac." : "Preview the full cut before saving."),
      cancel, save));
  const dlg = h("dialog", { class: "motion-title", "aria-labelledby": "motion-heading",
    oncancel: e => { if (working) e.preventDefault(); },
    onkeydown: e => e.stopPropagation(),
    onclose: () => {
      ++epoch;
      clearTimeout(timer);
      controller?.abort();
      frame.pause();
      if (url) URL.revokeObjectURL(url);
      removeEventListener("hashchange", close);
      dlg.remove();
    },
  }, form);
  function close() { dlg.close(); }
  function warn(message) {
    warning.hidden = !message;
    warning.textContent = message;
  }
  function schedule(ms = 200) {
    const token = ++epoch;
    clearTimeout(timer);
    controller?.abort();
    frame.pause();
    frame.style.opacity = ".5";
    valid = false;
    play.disabled = save.disabled = true;
    warn("");
    showSound();
    sync();
    const spec = data();
    if (sound && spec.duration > sound.duration + 1/30) {
      hint.textContent = "Audio is shorter than this title.";
      warn("Use up to " + sound.duration.toFixed(2) + " s or choose a longer soundtrack.");
      return;
    }
    if (!spec.title[0] || !length.validity.valid) {
      hint.textContent = spec.title[0] ? "Use 0.5 to 60 seconds." : "Enter a headline.";
      return;
    }
    hint.textContent = "Preparing preview…";
    timer = setTimeout(async () => {
      try {
        controller = new AbortController();
        let blob;
        if (!fresh && spec.motion.sync) {
          blob = await previewMix(spec, controller.signal);
        } else {
          const response = await fetch("/api/motion-title/preview", {
            method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(spec), signal: controller.signal,
          });
          if (!response.ok) throw Error((await response.json()).error);
          blob = await response.blob();
        }
        if (token !== epoch) return;
        const old = url;
        url = URL.createObjectURL(blob);
        frame.onloadedmetadata = () => { frame.currentTime = Math.min(frame.duration * .78, 1.1); };
        frame.onseeked = () => {
          if (token !== epoch) return;
          frame.onseeked = null;
          frame.style.opacity = "1";
          play.disabled = false;
          hint.textContent = spec.duration > 3 ? "First 3 seconds" : RATIO[spec.size] || spec.size;
        };
        frame.onerror = () => { hint.textContent = "This browser could not load the preview."; };
        frame.src = url;
        if (old) URL.revokeObjectURL(old);
        valid = true;
        save.disabled = picking;
      } catch (err) {
        if (token !== epoch) return;
        hint.textContent = "Preview unavailable";
        warn(err.message);
      }
    }, ms);
  }
  document.body.append(dlg);
  addEventListener("hashchange", close);
  dlg.showModal();
  headline.select();
  schedule(0);
}
