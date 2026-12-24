// What a clip hides under a blur: its faces, and areas of the recording's own picture.
import { tx } from "./i18n.js";
import { h, icon, plural } from "./api.js";
import {
  clipSourceRange, deriveTimeline, fieldHistory, hasSourceRange, hides, LEAST_AREA, pulledArea,
} from "./draft.js";
import { clamp, hasPicture, parseSize, round2, round3 } from "./editor-utils.js";

const NEW_AREA = [.35, .4, .3, .2, null, null];

export function createBlur(context, studio) {
  const { draft, draftField, drawDraft, el, mutate, numberValue, server, session, ui } = context;
  let selected = 0, look = () => {}, timer = 0;

  function summary(row) {
    const { faces, areas } = hides(server.clip, draft(), row);
    return [faces && tx("blur.faces"), areas.length && plural(areas.length, tx("blur.area"))].filter(Boolean).join(", ") || tx("ui.none");
  }

  // The moment of the file on screen, or the middle of the clip when another one is.
  function moment(c, idx) {
    if (!hasSourceRange(c)) return c.at || 0;
    const { t, r, saved } = studio.layers.atPlayhead(), { live } = studio.stage;
    const [from, to] = live || !saved || r !== idx ? clipSourceRange(server.clip, c) : [saved.in, saved.out];
    if (r !== idx || !saved) return (from + to) / 2;
    const past = (t - saved.t) * ((live ? c : saved).speed || 1);
    return clamp(c.reverse ? to - past : from + past, from, to);
  }

  // The picture in the open section follows the playhead once it rests.
  function follow() {
    clearTimeout(timer);
    if (studio.stage.paused()) timer = setTimeout(() => look(), 120);
  }

  function form({ c, idx }) {
    const st = server.clip, { faces, areas } = hides(st, draft(), c);
    const focus = (what) => el.side.querySelector(`[data-sec="blur"] ${what}`)?.focus({ preventScroll: true });
    const change = (fn, next) => {
      mutate((n) => {
        const row = n.clips[idx];
        row.hide = structuredClone(hides(st, n, row));
        fn(row.hide, n);
      }, { redrawScript: studio.shell.hasScriptPane(), redrawSide: true });
      focus(next);
    };
    look = () => {};

    // framx finds no faces in frame sequences.
    const looked = (d) => [...d.clips.filter((x) => hasPicture(x) && x.kind !== "sequence"),
      ...d.overlays.filter((x) => x.kind === "media" && !x.removed && !x.sequence)];
    const people = c.kind === "sequence" ? null : [h("div", { class: "blur-faces" },
      h("label", { class: "opt" }, h("input", {
        type: "checkbox", checked: faces, onchange: (e) => change((hide) => { hide.faces = e.target.checked; }, ".blur-faces input"),
      }), tx("blur.blurFaces")),
      looked(draft()).some((x) => hides(st, draft(), x).faces !== faces) ? h("button", {
        type: "button", class: "quiet small", disabled: !!ui.busy,
        onclick: () => change((_, n) => {
          for (const x of looked(n)) x.hide = { ...structuredClone(hides(st, n, x)), faces };
        }, ".blur-faces input"),
      }, tx("blur.applyToAll")) : null),
    faces ? h("p", { class: "hint" }, st.clips[c.i]?.hide?.faces ? tx("blur.watchForMissed") : tx("blur.foundWhenRendered")) : null];

    const add = h("button", {
      type: "button", class: "small", disabled: !!ui.busy,
      onclick: () => {
        selected = areas.length;
        let area = [...NEW_AREA]; // beside one that still lies where it was added
        while (areas.some(([x, y]) => Math.hypot(x - area[0], y - area[1]) < .03) && area[1] < .75) area = pulledArea(area, .05, .05);
        change((hide) => { hide.areas.push(area); }, ".cam-box.active");
      },
    }, icon("plus"), tx("blur.addArea"));
    if (!areas.length) return [people, h("div", { class: "button-row" }, add)];

    selected = clamp(selected, 0, areas.length - 1);
    const name = tx("blur.areaNumber", selected + 1);
    const area = () => hides(st, draft(), draft().clips[idx]).areas[selected];
    const remove = () => change((hide) => { hide.areas.splice(selected, 1); }, areas.length > 1 ? ".cam-box.active" : ".button-row button");

    const size = Array.isArray(c.picture) && c.picture[0] ? c.picture : parseSize(st.source_size) || [16, 9];
    const frame = h("div", { class: "camera-frame", style: { aspectRatio: `${size[0]} / ${size[1]}` } });
    const saved = c.i !== null && c.i !== undefined;
    let shown = null;
    if (saved) {
      look = () => {
        const row = draft()?.clips[idx], at = row && round2(moment(row, idx));
        if (!row || at === shown || shown !== null && !frame.isConnected) return;
        shown = at;
        const next = studio.framing.clipFrameImage(c, at, "blur"), now = frame.querySelector("img");
        if (now) next.decode().then(() => { if (shown === at) frame.querySelector("img").replaceWith(next); }, () => {});
        else frame.prepend(next);
      };
      look();
    }

    const boxes = areas.map((_, k) => {
      const active = k === selected;
      const box = h("div", {
        class: `cam-box area ${active ? "active pan-xy" : "inactive"}`, tabindex: 0, role: active ? "group" : "button",
        "aria-label": tx("blur.selectArea", k + 1),
      }, areas.length > 1 ? h("span", { class: "cam-tag num" }, k + 1) : "");
      if (active) {
        box.append(...["nw", "ne", "sw", "se"].map((corner) => h("div", { class: `cam-handle ${corner}`, "data-corner": corner, "aria-hidden": "true" })));
        return box;
      }
      const pick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        selected = k;
        studio.assistant.drawSide();
        focus(".cam-box.active");
      };
      box.addEventListener("click", pick);
      box.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") pick(e); });
      return box;
    });
    const active = boxes[selected];
    frame.append(...boxes);

    // One stretch of dragging or of arrow keys is one step to undo.
    const place = (n, value) => {
      const row = n.clips[idx];
      row.hide = structuredClone(hides(st, n, row));
      row.hide.areas[selected].splice(0, 4, ...value.split(",").map(Number));
    };
    const step = (edit, next) => {
      const hist = edit.update(session.hist, next.join(","));
      if (hist === session.hist) return;
      session.hist = hist;
      drawDraft();
      refresh();
    };
    const box = () => area().slice(0, 4);
    const keys = fieldHistory(box().join(","), place);
    active.addEventListener("focus", () => { if (area()) keys.sync(box().join(",")); });
    active.addEventListener("blur", () => keys.finish());
    active.addEventListener("keydown", (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || ui.busy) return;
      const by = e.shiftKey ? .005 : .02;
      const move = { ArrowLeft: [-by, 0], ArrowRight: [by, 0], ArrowUp: [0, -by], ArrowDown: [0, by] }[e.key];
      const grow = { "+": by, "=": by, "-": -by, _: -by }[e.key];
      const gone = e.key === "Delete" || e.key === "Backspace";
      if (!move && !grow && !gone) return;
      e.preventDefault();
      e.stopPropagation();
      if (gone) remove();
      else step(keys, move ? pulledArea(box(), ...move) : pulledArea(pulledArea(box(), -grow, -grow, "nw"), grow, grow, "se"));
    });
    active.addEventListener("pointerdown", (e) => {
      const bounds = frame.getBoundingClientRect();
      if (!e.isPrimary || e.button !== 0 || ui.busy || !bounds.width) return;
      e.preventDefault();
      e.stopPropagation();
      active.focus({ preventScroll: true });
      active.setPointerCapture(e.pointerId);
      const start = box(), corner = e.target.closest(".cam-handle")?.dataset.corner, drag = fieldHistory(start.join(","), place);
      const events = new AbortController(), { signal } = events;
      active.addEventListener("pointermove", (to) => step(drag, pulledArea(start,
        (to.clientX - e.clientX) / bounds.width, (to.clientY - e.clientY) / bounds.height, corner)), { signal });
      for (const end of ["pointerup", "pointercancel"]) active.addEventListener(end, () => { drag.finish(); events.abort(); }, { signal });
    });

    const setting = (i, value) => (n, v) => {
      const row = n.clips[idx];
      row.hide = structuredClone(hides(st, n, row));
      row.hide.areas[selected][i] = value(v);
    };
    const field = (label, says, value, apply, parse, props) => {
      const edit = draftField(value(), apply, parse, () => refresh());
      const input = h("input", { type: "number", "aria-label": says, ...props, ...edit });
      return { label: h("label", {}, label, input), sync() {
        if (document.activeElement === input) return;
        input.value = String(value() ?? "");
        edit.sync(value());
      } };
    };
    // How far each side can go: the area stays inside the picture.
    const least = LEAST_AREA * 100, other = (i) => 100 - area()[(i + 2) % 4] * 100;
    const sides = ["X", "Y", tx("ui.width"), tx("ui.height")].map((side, i) => field(side, `${name}, ${side}${tx("ui.percent")}`,
      () => Math.round(area()[i] * 100), setting(i, (v) => v / 100), (text) => {
        const v = numberValue(text);
        return v !== undefined && v >= (i < 2 ? 0 : least) && v <= other(i) + 1e-6 ? v : undefined;
      }, { min: i < 2 ? 0 : least, max: 100, step: 1 }));

    // The area's seconds are those of the file. The fields show when it is there in the movie.
    const clip = () => {
      const row = draft().clips[idx], [from, to] = clipSourceRange(st, row), speed = row.speed || 1;
      const { t, d } = (ui.timeline || deriveTimeline(st, draft())).segs.find((s) => s.draftIndex === idx) || { t: 0, d: (to - from) / speed };
      return { t, end: t + d, reverse: !!row.reverse,
        movie: (v) => t + (row.reverse ? to - v : v - from) / speed,
        file: (v) => (row.reverse ? to - (v - t) * speed : from + (v - t) * speed) };
    };
    const times = hasSourceRange(c) ? [false, true].map((last) => {
      const now = clip(), side = last !== now.reverse ? 5 : 4;
      const whole = (v, { t, end }) => (last ? v >= end - .005 : v <= t + .005); // this side of the area is the clip's own
      const value = () => {
        const at = area()[side], v = at === null ? null : clip().movie(at);
        return v === null || whole(v, clip()) ? null : round2(v);
      };
      return field(last ? tx("subtitles.endS") : tx("subtitles.startS"), last ? tx("layers.endOfSeconds", name) : tx("layers.startOfSeconds", name),
        value, setting(side, (v) => (v === null || whole(v, clip()) ? null : round3(clip().file(v)))), (text) => {
          if (text === "") return null;
          const v = Number(text), { t, end, movie } = clip(), beyond = area()[side === 4 ? 5 : 4];
          const far = beyond === null ? (last ? t : end) : movie(beyond);
          return v >= t - .005 && v <= end + .005 && (last ? v > far : v < far) ? v : undefined;
        }, { min: 0, step: .1, placeholder: round2(last ? now.end : now.t) });
    }) : [];

    function refresh() {
      hides(st, draft(), draft().clips[idx]).areas.forEach((row, k) => ["left", "top", "width", "height"].forEach((side, i) => {
        if (boxes[k]) boxes[k].style[side] = `${row[i] * 100}%`;
      }));
      active.setAttribute("aria-label", tx("blur.areaAcrossDown", selected + 1, ...area().slice(0, 4).map((v) => Math.round(v * 100))));
      for (const x of [...sides, ...times]) x.sync();
      studio.inspector.drawSectionValues();
    }
    refresh();

    return [people, frame, saved ? null : h("p", { class: "hint" }, tx("framing.saveOnceToLoadThisClip")),
      h("div", { class: "cam-nums four num" }, sides.map((x) => x.label)),
      times.length ? h("div", { class: "cam-timing num" }, times.map((x) => x.label)) : null,
      h("p", { class: "hint" }, tx("blur.staysOnTheRecording")),
      h("div", { class: "button-row" }, add, h("button", { type: "button", class: "quiet small", disabled: !!ui.busy, onclick: remove }, tx("blur.removeArea")))];
  }

  return { follow, form, summary };
}
