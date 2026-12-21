// Edit one supplied line at a time, even on long bilingual cuts. Navigation is by
// output time. Editing the text preserves its original index for agent requests.
import { h, icon } from "./api.js";

export function subtitleEditor({ lines, selected, draftField, current, onSelect, onRemove, onPlay }) {
  if (!lines.length) return null;
  const sorted = current().subtitles;
  const index = lines[selected] ? selected : sorted[0].index;
  const line = lines[index];
  const place = h("span", { class: "num", "aria-live": "polite" });
  const step = (dir, label) => h("button", {
    type: "button", class: "icon quiet", "aria-label": label, title: label,
    onclick: () => {
      const rows = current().subtitles;
      const row = rows[rows.findIndex(x => x.index === index) + dir];
      if (row) onSelect(row.index);
    },
  }, icon(dir === 1 ? "next" : "previous"));
  const prev = step(-1, "Previous subtitle"), next = step(1, "Next subtitle");
  const hint = h("p", { class: "hint", role: "alert" });
  const update = () => {
    const { subtitles, total } = current();
    const pos = subtitles.findIndex(x => x.index === index);
    place.textContent = `Line ${pos + 1} of ${subtitles.length}`;
    prev.disabled = pos === 0;
    next.disabled = pos === subtitles.length - 1;
    const active = subtitles[pos];
    const problem = active.problem;
    hint.textContent = problem || (subtitles.some(x => x.index !== index && x.start < active.end && x.end > active.start)
      ? "Two subtitles overlap here." : "");
    hint.hidden = !hint.textContent;
    text.setAttribute("aria-invalid", String(!active.text.trim()));
    start.setAttribute("aria-invalid", String(active.start >= total));
    end.setAttribute("aria-invalid", String(active.end <= active.start));
  };
  const field = (key, parse) => draftField(line[key], (n, v) => { n.subtitles[index][key] = v; }, parse, update);
  const time = (key, label) => h("input", {
    type: "number", min: 0, step: .001, "aria-label": `Subtitle ${label}, seconds`,
    ...field(key, t => t && Number.isFinite(+t) && +t >= 0 ? Math.round(+t * 1000) / 1000 : undefined),
  });
  const text = h("textarea", {
    "aria-label": "Subtitle text", placeholder: "Write a subtitle", rows: 3,
    ...field("text", String),
  });
  const start = time("start", "start"), end = time("end", "end");
  update();
  return h("div", { class: "subtitle-editor" },
    h("div", { class: "subtitle-nav" }, place, prev,
      h("button", { type: "button", class: "quiet icon", title: "Preview subtitle", "aria-label": "Preview subtitle",
        onclick: () => onPlay(index) }, icon("play")), next,
      h("button", { type: "button", class: "quiet icon", title: "Remove subtitle", "aria-label": "Remove subtitle",
        onclick: () => onRemove(index) }, icon("trash"))),
    text,
    h("div", { class: "clip-fields" }, h("label", {}, "Start (s)", start), h("label", {}, "End (s)", end)),
    hint);
}
