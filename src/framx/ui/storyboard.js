// Another view of the current draft. Segment timing and all edits belong to the editor.
import { clock, h, icon, secs } from "./api.js";

function shotName(segment, row) {
  if (segment?.story) return segment.story;
  if (segment?.card) return segment.label;
  return row?.story || segment?.label?.replace(/^\d+ /, "") || row?.label || row?.source?.split("/").pop() || "Clip";
}

// Use a saved frame within the kept material after a trim or split, when possible.
// A separate preview renders all changes, including alternative takes and overlays.
function shotFrame(clip, saved, row) {
  if (!saved) return null;
  let at = saved.t + saved.d / 2;
  if (row?.kind === "clip" && saved.out > saved.in) {
    const start = row.words?.find(w => w.k === row.first)?.s ?? row.in;
    const end = row.words?.find(w => w.k === row.last)?.e ?? row.out;
    const a = Math.max(start, saved.in), b = Math.min(end, saved.out);
    if (!(b > a) || (row.take || "original") !== (saved.take || "original")) return null;
    const mid = (a + b) / 2;
    at = saved.t + saved.d * ((saved.reverse ? saved.out - mid : mid - saved.in) / (saved.out - saved.in));
  }
  return `/api/clips/${clip.id}/thumb?t=${at.toFixed(2)}&v=${clip.version}`;
}

export function createStoryboard({ onSelect, onPlay, onMove, onToggle, onAsk }) {
  const strip = h("div", { class: "story-strip", role: "list", "aria-label": "Shots in the edit" });
  const status = h("span", { class: "sr-only", role: "status" });
  const root = h("div", { class: "storyboard", hidden: true }, strip, status);
  let cards = [], selected, playing;
  let dragged = null, target = null;
  function resetDrag() {
    dragged?.classList.remove("dragging");
    target?.classList.remove("drop-before", "drop-after");
    dragged = target = null;
  }
  function sync(index, current) {
    const next = cards[index] ?? null;
    if (selected !== next) {
      selected?.querySelector(".shot-select").setAttribute("aria-pressed", "false");
      selected = next;
      selected?.querySelector(".shot-select").setAttribute("aria-pressed", "true");
    }
    if (playing !== current) {
      cards[playing]?.classList.remove("playing");
      playing = current;
      const card = cards[current];
      card?.classList.add("playing");
      if (card && !dragged && !strip.contains(document.activeElement)) reveal(card);
    }
  }
  function reveal(card) {
    const left = card.offsetLeft, right = left + card.offsetWidth;
    if (left < strip.scrollLeft + 8) strip.scrollLeft = left - 16;
    else if (right > strip.scrollLeft + strip.clientWidth - 8) strip.scrollLeft = right - strip.clientWidth + 16;
  }
  function focus(index) {
    const card = cards[index];
    if (!card) return;
    card.querySelector(".shot-select").focus({ preventScroll: true });
    reveal(card);
  }
  function draw(clip, draft, timeline, index) {
    const byRow = new Map(timeline.segs.map(s => [s.draftIndex, s]));
    const left = strip.scrollLeft;
    const last = draft.clips.length - 1;
    const active = draft.clips.filter(c => !c.removed).length;
    resetDrag();
    selected = playing = null;
    cards = [];
    function makeCard(row, i) {
      const seg = byRow.get(i);
      const end = i === -1, removed = !!row?.removed;
      const title = shotName(seg, row);
      const label = end ? "End card" : `Shot ${i + 1}`;
      const src = shotFrame(clip, clip.clips[seg?.k ?? row?.i], row);
      const description = [label, title, removed ? "Removed" : `${clock(seg.t)}, ${secs(seg.d)}`,
        seg?.shotStatus === "needs_refresh" && "Needs refresh", seg?.take === "alternative" && "Alternative take",
        timeline.dirty && src && "Saved frame"].filter(Boolean).join(", ");
      const badge = removed ? "Removed" : seg.shotStatus === "needs_refresh" ? "Needs refresh"
        : seg.shotStatus === "preview" ? "Preview" : seg.take === "alternative" ? "Alternative" : "";
      const select = () => onSelect(i, seg);
      const movable = !end && !removed && last > 0;
      const move = (j) => {
        if (!movable || j < 0 || j > last || j === i) return;
        onMove(i, j);
        focus(j);
        status.textContent = `${title} moved to position ${j + 1}.`;
      };
      const image = h("img", { alt: "", loading: "lazy", draggable: "false", src,
        onerror: (e) => { e.target.hidden = true; } });
      const selectButton = h("button", {
        class: "shot-select", "aria-label": description, "aria-pressed": "false", title: description,
        draggable: String(movable), onclick: () => { select(); if (!end) focus(i); },
        onkeydown: (e) => {
          if (!["ArrowLeft", "ArrowRight"].includes(e.key) || e.metaKey || e.ctrlKey || e.shiftKey) return;
          e.preventDefault();
          const j = (end ? last + 1 : i) + (e.key === "ArrowLeft" ? -1 : 1);
          if (e.altKey) move(j);
          else if (j >= 0 && j <= last) { onSelect(j, byRow.get(j)); focus(j); }
          else if (j === last + 1 && byRow.has(-1)) focus(-1);
        },
        ondragstart: (e) => {
          if (!movable) { e.preventDefault(); return; }
          dragged = card;
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", label);
          card.classList.add("dragging");
        },
        ondragend: resetDrag,
      }, h("span", { class: "shot-frame" },
        h("span", { class: "shot-placeholder" }, seg?.card ? title : "Preview changes"),
        src ? image : null,
        h("span", { class: "shot-index num" }, end ? "End" : String(i + 1).padStart(2, "0")),
        badge ? h("span", { class: "shot-badge" }, badge) : null),
      h("span", { class: "shot-caption" }, h("span", {}, title), seg && h("span", { class: "num" }, secs(seg.d))));
      const action = (name, symbol, fn, disabled = false, text = null, key = null) => h("button", {
        class: "quiet small", "aria-label": name, title: key ? `${name} (${key})` : name,
        "aria-keyshortcuts": key, onclick: fn, disabled,
      }, symbol && icon(symbol), text);
      const toggle = () => { onToggle(i); focus(i); status.textContent = `${label} ${removed ? "restored" : "removed"}.`; };
      const card = h("div", {
        class: "shot-tile" + (removed ? " removed" : ""), "data-index": i, role: "listitem",
        ondragover: (e) => {
          if (!dragged || end) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "move";
          target?.classList.remove("drop-before", "drop-after");
          target = card;
          if (target !== dragged) card.classList.add(+dragged.dataset.index < i ? "drop-after" : "drop-before");
        },
        ondrop: (e) => {
          if (!dragged || end) return;
          e.preventDefault();
          const from = +dragged.dataset.index;
          resetDrag();
          if (i === from) return;
          onMove(from, i);
          focus(i);
          status.textContent = `Shot ${from + 1} moved to position ${i + 1}.`;
        },
      }, selectButton,
      !end && h("div", { class: "shot-tools" }, removed ? action(`Restore shot ${i + 1}`, "undo", toggle, false, "Restore") : [
        action(`Play from shot ${i + 1}`, "play", () => onPlay(i)),
        action(`Move shot ${i + 1} earlier`, "left", () => move(i - 1), i === 0, null, "Alt+ArrowLeft"),
        action(`Move shot ${i + 1} later`, "right", () => move(i + 1), i === last, null, "Alt+ArrowRight"),
        action(`Remove shot ${i + 1}`, "trash", toggle, active < 2),
        action(`Ask about shot ${i + 1}`, null, () => onAsk(i), false, "Ask"),
      ]));
      cards[i] = card;
      return card;
    }
    strip.replaceChildren(...draft.clips.map(makeCard), ...(byRow.has(-1) ? [makeCard(null, -1)] : []));
    strip.scrollLeft = left;
    sync(index, null);
    if (selected) reveal(selected);
  }
  return { root, draw, sync, focus };
}
