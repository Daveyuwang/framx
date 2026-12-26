// One local composer for a first title or any title on the editing timeline.
import { tx } from "./i18n.js";
import { RATIO, SHAPES, api, go, h, icon, request } from "./api.js";

export function motionTitle({ clip, size, onSave, hasMix, previewMix, isCurrent = () => true } = {}) {
  const fresh = !onSave;
  const card = clip?.motion;
  const fields = [
    [tx("motionTitle.headline"), tx("motionTitle.soundInOrbit")],
    [tx("motionTitle.supportingText"), tx("motionTitle.aShortLineUnderTheHeadline")],
    [tx("motionTitle.label"), tx("motionTitle.optionalSeriesOrChapterName")],
  ].map(([name, placeholder], i) => h(i === 1 ? "textarea" : "input", {
    "aria-label": name, placeholder, required: !i,
    value: [clip?.title[0] || tx("motionTitle.soundInOrbit"), clip?.title.slice(1).join("\n") || "", card?.label || ""][i],
    ...(i === 1 ? { rows: 2 } : { type: "text", maxlength: i ? 64 : 240 }),
  }));
  const [headline, detail, label] = fields;
  const palettes = [
    ["orbit", tx("motionTitle.orbit"), "#ff602d", "#111214"],
    ["wave", tx("motionTitle.wave"), "#1854ff", "#f5f2eb"],
    ["stack", tx("motionTitle.stack"), "#d8fa40", "#112c26"],
    ["marquee", tx("motionTitle.marquee"), "#ffc665", "#101932"],
    ["ripple", tx("motionTitle.ripple"), "#bcefe7", "#062928"],
    ["bars", tx("motionTitle.bars"), "#bff65a", "#121823"],
  ];
  let style = card?.style || "orbit", custom = !!card;
  const colour = (name, value) => h("input", { type: "color", "aria-label": name, value,
    oninput: () => { custom = true; } });
  const accent = colour(tx("motionTitle.accentColour"), card?.accent || palettes[0][2]);
  const background = colour(tx("motionTitle.backgroundColour"), clip?.background || palettes[0][3]);
  const length = h("input", { type: "number", min: 0.5, max: 60, step: "any", value: clip?.d || 3,
    "aria-label": tx("motionTitle.titleDurationInSeconds"), required: true });
  const shape = h("select", { "aria-label": tx("motionTitle.titleShape") }, SHAPES.slice(1).map(([key, name]) =>
    h("option", { value: key, selected: key === size }, name)));
  const group = h("div", { class: "seg", role: "group", "aria-label": tx("motionTitle.motionStyle") }, palettes.map(([id, name, a, b]) =>
    h("button", { type: "button", "aria-pressed": String(style === id), onclick: e => {
      style = id;
      for (const btn of group.children) btn.setAttribute("aria-pressed", String(btn === e.currentTarget));
      if (!custom) { accent.value = a; background.value = b; }
      schedule(0);
    } }, name)));
  let sound = null, picking = false;
  const follow = h("input", { type: "checkbox", checked: card?.sync === "mix" });
  const followRow = h("label", { class: "motion-follow" }, follow, tx("motionTitle.moveWithTheSoundtrack"));
  const addSound = h("button", { type: "button", class: "small", onclick: pickAudio }, icon("music"), tx("motionTitle.addAudio"));
  const fileName = h("strong");
  const fileLength = h("span", { class: "hint" });
  const remove = h("button", { type: "button", class: "icon quiet", "aria-label": tx("motionTitle.removeAudio"), onclick: () => {
    sound = null;
    follow.checked = false;
    showSound();
    schedule(0);
    addSound.focus();
  } }, icon("x"));
  const fileRow = h("div", { class: "motion-audio" }, icon("music"), h("div", {}, fileName, fileLength), remove);
  const soundtrack = h("fieldset", { class: "motion-sound", "aria-label": tx("motionTitle.soundtrack") }, addSound, fileRow, followRow);
  function showSound() {
    const reactive = style === "wave" || style === "bars";
    soundtrack.hidden = !fresh && (!reactive || !hasMix);
    addSound.hidden = !fresh || !!sound;
    fileRow.hidden = !sound;
    followRow.hidden = !reactive || (fresh ? !sound : !hasMix);
    if (sound) {
      fileName.textContent = fileName.title = sound.name;
      fileLength.textContent = Math.min(length.valueAsNumber || 0, sound.duration).toFixed(2)
        + tx("ui.of") + sound.duration.toFixed(2) + tx("ui.secondsSuffix");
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
      if (!chosen.sound || !(chosen.duration >= .5)) throw Error(tx("motionTitle.chooseAtLeastHalfASecond"));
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
  const frame = h("video", { playsinline: true, muted: true, "aria-label": tx("motionTitle.motionTitlePreview") });
  frame.muted = true;
  const play = h("button", { type: "button", class: "quiet small", disabled: true, onclick: () => {
    if (frame.paused) {
      frame.currentTime = 0;
      frame.muted = !sound && !data().motion.sync;
      frame.play().catch(() => { hint.textContent = tx("ui.thisBrowserCouldNotPlayThe"); });
    } else frame.pause();
  } });
  const sync = () => play.replaceChildren(icon(frame.paused ? "play" : "pause"), frame.paused ? sound || data().motion.sync ? tx("motionTitle.playWithSound") : tx("motionTitle.playPreview") : tx("motionTitle.pausePreview"));
  sync();
  frame.onplay = frame.onpause = sync;
  const hint = h("span", { class: "hint", role: "status" });
  const warning = h("p", { class: "notice error", role: "alert", hidden: true });
  const cancel = h("button", { type: "button", class: "quiet", onclick: () => dlg.close() }, tx("ui.cancel"));
  const submitText = fresh ? tx("motionTitle.createClip") : clip ? tx("motionTitle.applyChanges") : tx("motionTitle.addTitle");
  const save = h("button", { type: "submit", class: "primary", disabled: true }, submitText);
  const field = (text, el) => h("label", { class: "field" }, h("span", { class: "field-label" }, text), el);
  const inputs = h("fieldset", { class: "motion-fields" }, group, field(tx("motionTitle.headline"), headline),
    field(tx("motionTitle.supportingText"), detail), field(tx("motionTitle.label"), label),
    h("div", { class: "motion-row" }, field(tx("motionTitle.accent"), accent), field(tx("ui.background"), background), field(tx("ui.durationS"), length)),
    fresh ? field(tx("ui.shape"), shape) : null, warning);
  const form = h("form", { oninput: e => { if (!e.isComposing) schedule(); }, oncompositionend: () => schedule(),
    onsubmit: async e => {
      e.preventDefault();
      if (!valid || working || picking || !isCurrent()) return;
      const spec = data();
      try {
        working = true;
        save.disabled = cancel.disabled = inputs.disabled = soundtrack.disabled = play.disabled = true;
        frame.pause();
        save.textContent = fresh ? tx("ui.rendering") : tx("motionTitle.applying");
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
    h("h2", { id: "motion-heading" }, clip ? tx("ui.editMotionTitle") : tx("ui.motionTitle")),
    h("div", { class: "motion-work" },
      h("div", { class: "motion-monitor" }, h("div", { class: "motion-picture" }, frame),
        h("div", { class: "field-row" }, play, hint), soundtrack), inputs),
    h("div", { class: "motion-actions" }, h("span", { class: "hint" }, fresh ? tx("motionTitle.renderedOnThisMac") : tx("motionTitle.previewTheFullCutBeforeSaving")),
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
      hint.textContent = tx("motionTitle.audioIsShorterThanThisTitle");
      warn(tx("motionTitle.useUpTo") + sound.duration.toFixed(2) + tx("motionTitle.sOrChooseALongerSoundtrack"));
      return;
    }
    if (!spec.title[0] || !length.validity.valid) {
      hint.textContent = spec.title[0] ? tx("motionTitle.use05To60Seconds") : tx("motionTitle.enterAHeadline");
      return;
    }
    hint.textContent = tx("motionTitle.preparingPreview");
    timer = setTimeout(async () => {
      try {
        controller = new AbortController();
        let blob;
        if (!fresh && spec.motion.sync) {
          blob = await previewMix(spec, controller.signal);
        } else {
          const response = await request("/api/motion-title/preview", {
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
          hint.textContent = spec.duration > 3 ? tx("motionTitle.first3Seconds") : RATIO[spec.size] || spec.size;
        };
        frame.onerror = () => { hint.textContent = tx("motionTitle.thisBrowserCouldNotLoadThe"); };
        frame.src = url;
        if (old) URL.revokeObjectURL(old);
        valid = true;
        save.disabled = picking;
      } catch (err) {
        if (token !== epoch) return;
        hint.textContent = tx("motionTitle.previewUnavailable");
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
