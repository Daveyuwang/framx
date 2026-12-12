// Multi-track timeline renderer: draws either live agent picks/plans or the derived draft state.
import { caption, h, secs } from "./api.js";
import { deriveTimeline, lead } from "./draft.js";

function wave(env, from, to) {
  const a = Math.max(0, Math.floor(from * 20));
  const b = Math.min(env.length, Math.ceil(to * 20));
  const n = Math.max(2, b - a);
  let top = "";
  let bottom = "";
  for (let i = 0; i < n; i++) {
    const v = Math.max(1, Math.pow((env[a + i] || 0) / 255, 0.6) * 46);
    top += `${i ? "L" : "M"}${i} ${(50 - v).toFixed(1)}`;
    bottom = `L${i} ${(50 + v).toFixed(1)}` + bottom;
  }
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${n - 1} 100`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "wave");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<path d="${top}${bottom}Z"/>`;
  return svg;
}

export function renderTimeline({ container, clip, draft, live, plan, picks, shownPicks, stage, target, sentences, calm,
  tlDrawn, onSelect, onSeek }) {
  const rows = [];
  const lane = (name, title, slim) => {
    const l = h("div", { class: "lane" });
    rows.push(h("div", { class: `track${slim ? " slim" : ""}`, title }, h("b", {}, name), l));
    return l;
  };
  const V = lane("V1", "Video");
  let segs = [];
  let total = 0;
  let allRough = false;
  let derived = null;

  if (clip && draft) {
    derived = deriveTimeline(clip, draft);
    segs = derived.segs;
    total = derived.total;
  } else if (live === "plan" && plan) {
    let t = 0;
    plan.clips.forEach((c, i) => {
      segs.push({ k: i, draftIndex: i, t, d: c.d, card: c.card, rough: plan.stage === "rough", label: c.card ? c.name : `${i + 1} ${c.name}` });
      t += c.d;
    });
    total = t;
    allRough = plan.stage === "rough";
  } else if (picks) {
    let t = 0;
    shownPicks.forEach(([s, e], i) => {
      const first = (sentences || []).find((x) => Math.min(e, x.e) - Math.max(s, x.s) > 0.5 * (x.e - x.s));
      segs.push({ k: i, draftIndex: i, t, d: e - s, rough: stage === "rough", label: `${i + 1} ${first ? lead(first.text) : ""}` });
      t += e - s;
    });
    total = t;
    allRough = stage === "rough";
  }

  const span = Math.max(total, (clip ? clip.settings.length : target) || 0, 10) * 1.04;
  const pct = (t) => `${(100 * t) / span}%`;
  const box = (t, d) => ({ left: pct(t), width: `calc(${pct(Math.max(0.05, d))} - 2px)` });
  const width = Math.max(container.clientWidth - 68, innerWidth < 900 ? Math.round(span * 24) : 0);
  const pxPerSec = width / span;
  const grown = clip ? Infinity : (tlDrawn ?? 0);
  const growing = [];

  for (const s of segs) {
    const style = box(s.t, s.d);
    const start = !s.card && (s.k ?? 0) >= grown && !calm ? { left: pct(s.t), width: "0px" } : style;
    const v = h("button", {
      class: `clip v${s.card ? " card" : ""}${s.rough || allRough ? " rough" : ""}`,
      style: start,
      "data-k": s.k ?? -1,
      title: s.label,
      onclick: (e) => { e.stopPropagation(); onSelect(s); },
    }, h("span", { class: "clip-text" }, s.label.replace(/ \[.*?\]$/, "")));
    // Reuse the clip-list thumbnail. Only show it while its saved source range still matches.
    const original = clip?.clips[s.k];
    const row = draft?.clips[s.draftIndex];
    if (original && row && !s.card && original.t != null && s.d * pxPerSec > 100 &&
        original.in === row.in && original.out === row.out && !row.removed && !s.rough) {
      v.prepend(h("img", { alt: "", loading: "lazy", draggable: false,
        src: `/api/clips/${clip.id}/thumb?t=${(original.t + original.d / 2).toFixed(2)}&v=${clip.version}` }));
    }
    V.append(v);
    if (s.fade) V.append(h("span", { class: "xfade", title: `Fades in over ${secs(s.fade)}`, style: { left: pct(s.t), width: pct(s.fade) } }));
    if (start !== style) growing.push([v, style]);
  }

  const over = h("div", { class: "tl-over" });
  if (clip && derived) {
    if (derived.overlays.length) {
      const T = lane("T1", "Text and pictures over the video", true);
      for (const o of derived.overlays) {
        T.append(h("span", {
          class: `clip t${o.rough ? " rough" : ""}`,
          title: o.text || o.name,
          style: box(o.start, Math.max(0.1, o.end - o.start)),
        }, o.text || o.name));
      }
    }
    if (derived.cues.length) {
      const C = lane("CC", "Captions", true);
      for (const [s, e, text] of derived.cues) {
        C.append(h("span", { class: "clip c", title: text, style: box(s, e - s) }, caption(text, (e - s) * pxPerSec - 12)));
      }
    }
    if (clip.wave.some((v) => v > 2)) {
      const A = lane("A1", "The clips' own sound");
      if (derived.timingIntact) {
        A.append(h("span", { class: "clip a", style: box(0, clip.duration) }, wave(clip.wave, 0, clip.duration)));
      } else {
        for (const s of segs.filter((x) => !x.card)) {
          A.append(h("span", { class: `clip a${s.rough ? " rough" : ""}`, style: box(s.t, s.d) }));
        }
      }
    }
    let musics = 0;
    let others = 1;
    [...derived.audio].sort((a, b) => (a.role === "music") - (b.role === "music")).forEach((a) => {
      const M = lane(a.role === "music" ? `M${++musics}` : `A${++others}`,
        `${a.name}${a.under !== null && a.under !== undefined ? `, ${a.under} dB under the voices` : ""}`);
      const dur = Math.max(0.1, a.end - a.start);
      const at = (t) => `${(100 * (t - a.start)) / dur}%`;
      M.append(h("span", { class: `clip a${a.role === "music" ? " m" : ""}${a.rough ? " rough" : ""}`, style: box(a.start, dur) },
        !a.rough && a.wave ? wave(a.wave, a.start, a.end) : null,
        ...(!a.rough && a.parts?.length > 1 ? a.parts.map(([t, p]) => h("span", { class: "part", style: { left: at(t) } }, p)) : []),
        h("span", { class: "name" }, a.name)));
    });
    const music = derived.audio.find((a) => !a.rough && a.bars?.length);
    if (music) {
      const gap = music.beats.length > 1 ? music.beats[1] - music.beats[0] : 1;
      const bars = new Set(music.bars);
      for (const b of gap * pxPerSec >= 9 ? music.beats : music.bars) {
        over.append(h("i", { class: `beat${bars.has(b) ? " bar" : ""}`, style: { left: pct(b) } }));
      }
    }
  } else if (live === "plan" && plan?.audio.length) {
    plan.audio.forEach((a, k) => {
      lane(`M${k + 1}`, a.name).append(h("span", { class: `clip a m${allRough ? " rough" : ""}`, style: box(a.start, (a.end ?? total) - a.start) },
        h("span", { class: "name" }, a.name)));
    });
  } else if (!clip && segs.length) {
    const A = lane("A1", "Sound");
    for (const s of segs) A.append(h("span", { class: `clip a${allRough ? " rough" : ""}`, style: box(s.t, s.d) }));
  }

  over.append(h("span", { class: "playhead", id: "playhead", hidden: !clip }));
  const tracks = h("div", { class: "tracks" }, rows, over);
  const step = span > 120 ? 20 : span > 60 ? 10 : span > 20 ? 5 : 2;
  const rulerEl = h("div", { class: "ruler" });
  for (let t = 0; t < span; t += step) rulerEl.append(h("span", { style: { left: pct(t) } }, `${t}s`));
  if (clip) {
    const cursor = h("span", { class: "seek-marker", hidden: true, "aria-hidden": "true" });
    rulerEl.append(cursor);
    const position = e => {
      const r = V.getBoundingClientRect();
      const t = Math.max(0, Math.min(total, ((e.clientX - r.left) / r.width) * span));
      cursor.style.left = pct(t);
      cursor.textContent = secs(t);
      cursor.hidden = false;
      return t;
    };
    rulerEl.onpointerleave = () => { cursor.hidden = true; };
    rulerEl.onpointerdown = e => {
      if (!e.isPrimary || e.button !== 0) return;
      rulerEl.setPointerCapture(e.pointerId);
      const t = position(e);
      if (!derived?.dirty) onSeek(t);
    };
    rulerEl.onpointermove = e => {
      const t = position(e);
      if (!derived?.dirty && rulerEl.hasPointerCapture(e.pointerId)) onSeek(t);
    };
    rulerEl.onpointerup = e => {
      if (derived?.dirty && rulerEl.hasPointerCapture(e.pointerId)) onSeek(position(e));
      cursor.hidden = true;
    };
    rulerEl.onpointercancel = () => { cursor.hidden = true; };
  }
  tracks.onclick = (e) => {
    if (!clip) return;
    const r = V.getBoundingClientRect();
    onSeek(Math.max(0, Math.min(total, ((e.clientX - r.left) / r.width) * span)));
  };

  const scroller = h("div", { class: "tl-scroll" }, h("div", { class: "tl-inner", style: { minWidth: `${width + 68}px` } }, rulerEl, tracks));
  const prevLeft = container.querySelector(".tl-scroll")?.scrollLeft || 0;
  container.replaceChildren(scroller);
  scroller.scrollLeft = prevLeft;
  if (growing.length) {
    void scroller.offsetWidth;
    for (const [v, style] of growing) Object.assign(v.style, style);
  }
  return { span, tlDrawn: clip ? 0 : segs.length, derived };
}

// What the bar above the tracks says beside the transport: the target, how far a live edit has come, and the music's grid.
export function renderTimelineHead({ head, container, clip, live, plan, shownPicks, stage, target }) {
  const parts = [];
  if (clip) {
    parts.push(h("b", { class: "num" }, `${clip.clips.length} ${clip.clips.length === 1 ? "clip" : "clips"}`));
    if (target) parts.push(h("span", { class: "num" }, `Target ${secs(target)}`));
  } else {
    const planned = live === "plan" && plan
      ? plan.clips.reduce((t, c) => t + c.d, 0)
      : (shownPicks || []).reduce((t, [s, e]) => t + e - s, 0);
    parts.push(h("b", { class: "num" }, secs(planned)), target ? h("span", { class: "num" }, `of ${secs(target)}`) : null);
    if (shownPicks?.length || plan) {
      parts.push(h("span", {}, (live === "plan" ? plan.stage : stage) === "rough" ? "rough, not rendered yet" : "planned, not rendered yet"));
    }
  }
  const music = clip?.audio.find((a) => a.tempo);
  if (music) {
    parts.push(h("span", { class: "num" }, `${Math.round(music.tempo)} BPM, lines mark the ${container.querySelector(".beat:not(.bar)") ? "beats" : "bars"}${music.parts.length > 1 ? ", letters its parts" : ""}`));
  }
  head.replaceChildren(...parts.filter(Boolean));
}
