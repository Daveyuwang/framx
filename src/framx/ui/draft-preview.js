import { tx } from "./i18n.js";
import { clock, h, request } from "./api.js";
import { previewRangeOffset, previewRangeWindow, previewSeekTime } from "./draft.js";

const MAX_CACHE = 4;

// Disposable draft previews with a bounded LRU cache, range offset support, and in-context take switching.
export function createDraftPreview(shell, onEdit) {
  const titleEl = h("h2", { id: "draft-preview-title" }, tx("draftPreview.draftPreview"));
  const rangeEl = h("p", { class: "draft-preview-range muted small num", hidden: true });
  const status = h("p", { class: "muted", role: "status" });
  const notesEl = h("p", { class: "muted small draft-preview-notes", hidden: true });
  const player = h("video", { controls: true, playsinline: true, preload: "auto", "aria-label": tx("draftPreview.draftVideo") });

  let mode = null;
  let currentEntry = null;
  let pending = null;
  const cache = new Map();

  const fullBtn = h("button", {
    type: "button", class: "quiet small", hidden: true,
    onclick: () => { mode?.onFullPreview?.(); },
  }, tx("draftPreview.previewFullDraft"));
  const edit = h("button", {
    type: "button", disabled: true,
    onclick: () => {
      if (!currentEntry) return;
      player.pause();
      const t = player.currentTime + (currentEntry.offset || 0);
      const { spans, sourceStarts } = currentEntry;
      dialog.close();
      onEdit(t, spans, sourceStarts);
    },
  }, tx("ui.editHere"));
  const close = h("button", { type: "button", onclick: () => dialog.close() }, tx("ui.close"));

  const origBtn = h("button", {
    type: "button", "aria-pressed": "true",
    onclick: () => switchTake("original"),
  }, tx("ui.original"));
  const altBtn = h("button", {
    type: "button", "aria-pressed": "false",
    onclick: () => switchTake("alternative"),
  }, tx("ui.alternative"));
  const useTakeBtn = h("button", {
    type: "button", disabled: true,
    onclick: () => {
      if (!mode?.compare) return;
      const chosen = mode.activeTake;
      const commit = mode.compare.onUseTake;
      player.pause();
      dialog.close();
      commit?.(chosen);
    },
  }, tx("draftPreview.useThisTake"));
  const compareBar = h("div", { class: "draft-preview-compare", hidden: true },
    h("div", { class: "seg", role: "group", "aria-label": tx("draftPreview.take") }, origBtn, altBtn),
    useTakeBtn);

  const dialog = h("dialog", { class: "draft-preview", "aria-labelledby": "draft-preview-title" },
    h("header", {},
      h("div", { class: "draft-preview-head" }, titleEl, rangeEl),
      h("div", { class: "draft-preview-actions" }, fullBtn, edit, close)),
    compareBar,
    status,
    player,
    notesEl);
  shell.append(dialog);

  function stop() {
    pending?.abort();
    pending = null;
    player.pause();
  }

  function evict(cacheKey) {
    const entry = cache.get(cacheKey);
    if (!entry) return;
    cache.delete(cacheKey);
    if (currentEntry === entry) currentEntry = null;
    URL.revokeObjectURL(entry.url);
  }

  function reset() {
    stop();
    mode = null;
    currentEntry = null;
    if (dialog.open) dialog.close();
    player.removeAttribute("src");
    player.load();
    for (const entry of cache.values()) URL.revokeObjectURL(entry.url);
    cache.clear();
  }

  dialog.addEventListener("close", () => { if (!dialog.open) stop(); });

  function updateActions() {
    const ready = !player.hidden && !player.error && !player.seeking && player.readyState >= 2 && !!currentEntry;
    edit.disabled = !ready;
    useTakeBtn.disabled = !ready || !mode?.compare;
  }
  for (const event of ["loadeddata", "seeking", "seeked", "error"]) player.addEventListener(event, updateActions);
  player.addEventListener("error", () => {
    if (dialog.open && player.error) {
      status.hidden = false;
      status.textContent = tx("ui.thisBrowserCouldNotPlayThe");
    }
  });

  function syncCompareUI() {
    const cmp = mode?.compare;
    compareBar.hidden = !cmp;
    if (!cmp) {
      player.setAttribute("aria-label", tx("draftPreview.draftVideo"));
      return;
    }
    const isAlt = mode.activeTake === "alternative";
    origBtn.setAttribute("aria-pressed", String(!isAlt));
    altBtn.setAttribute("aria-pressed", String(isAlt));
    player.setAttribute("aria-label", isAlt ? tx("draftPreview.alternativeTakePreview") : tx("draftPreview.originalTakePreview"));
  }

  function syncMeta(entry) {
    const win = entry ? previewRangeWindow(entry.previewFrames, entry.fps) : null;
    rangeEl.textContent = win ? tx("draftPreview.previewingTo", clock(win[0]), clock(win[1])) : "";
    rangeEl.hidden = !win;
    const notes = entry?.notes?.length ? entry.notes.join("; ") : "";
    notesEl.textContent = notes;
    notesEl.hidden = !notes;
  }

  async function load(id, body, { clipIndex = 0, fraction = 0, seekTo = null, play = true } = {}) {
    const key = JSON.stringify(body);
    const cacheKey = `${id}|${key}`;
    stop();
    const controller = new AbortController();
    pending = controller;
    edit.disabled = true;
    useTakeBtn.disabled = true;
    if (!dialog.open) dialog.showModal();
    try {
      let entry = cache.get(cacheKey);
      if (entry && player.error && currentEntry === entry) {
        evict(cacheKey);
        entry = null;
      }
      if (entry) {
        cache.delete(cacheKey);
        cache.set(cacheKey, entry);
      } else {
        player.hidden = true;
        notesEl.hidden = true;
        status.hidden = false;
        status.textContent = tx("draftPreview.renderingPreview");
        const response = await request(`/api/clips/${id}/preview`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: key,
          signal: controller.signal,
        });
        if (!response.ok) {
          const raw = await response.text();
          let msg = raw || response.statusText || tx("draftPreview.couldNotRenderThePreview");
          try { msg = JSON.parse(raw).error || msg; } catch {}
          throw new Error(msg);
        }
        const data = await response.formData();
        if (controller.signal.aborted || !dialog.open) return;
        const spans = JSON.parse(data.get("spans"));
        const sourceStarts = JSON.parse(data.get("sourceStarts"));
        const rawFrames = data.get("preview_frames");
        const rawFps = data.get("fps");
        const rawNotes = data.get("notes");
        const previewFrames = rawFrames ? JSON.parse(rawFrames) : null;
        const fps = rawFps ? JSON.parse(rawFps) : null;
        const notes = rawNotes ? JSON.parse(rawNotes) : [];
        const offset = previewRangeOffset(previewFrames, fps);
        const url = URL.createObjectURL(data.get("video"));
        entry = { id, key, cacheKey, url, spans, sourceStarts, previewFrames, fps, offset, notes };
        cache.set(cacheKey, entry);
        while (cache.size > MAX_CACHE) {
          const oldestKey = cache.keys().next().value;
          const oldest = cache.get(oldestKey);
          cache.delete(oldestKey);
          if (oldest && oldest !== entry) URL.revokeObjectURL(oldest.url);
        }
      }
      currentEntry = entry;
      syncMeta(entry);
      if (player.src !== entry.url || player.error) {
        player.src = entry.url;
      }
      if (player.readyState < 1) {
        await new Promise((resolve, reject) => {
          const clean = () => {
            player.removeEventListener("loadedmetadata", done);
            player.removeEventListener("error", fail);
            controller.signal.removeEventListener("abort", abort);
          };
          const done = () => { clean(); resolve(); };
          const fail = () => {
            clean();
            evict(cacheKey);
            reject(new Error(tx("ui.thisBrowserCouldNotPlayThe")));
          };
          const abort = () => { clean(); reject(Object.assign(new Error("aborted"), { name: "AbortError" })); };
          player.addEventListener("loadedmetadata", done, { once: true });
          player.addEventListener("error", fail, { once: true });
          controller.signal.addEventListener("abort", abort, { once: true });
        });
        if (controller.signal.aborted || !dialog.open) return;
      }
      const targetTime = seekTo !== null && Number.isFinite(seekTo)
        ? Math.max(0, Math.min(seekTo, Math.max(0, (player.duration || Infinity) - 0.05)))
        : previewSeekTime(entry.spans, clipIndex, fraction, entry.offset);
      player.currentTime = targetTime;
      player.hidden = false;
      status.hidden = true;
      updateActions();
      if (play) await player.play();
    } catch (err) {
      if (controller.signal.aborted || !dialog.open || err.name === "AbortError" || err.name === "NotAllowedError") return;
      status.hidden = false;
      status.textContent = err.message;
    }
  }

  function switchTake(nextTake) {
    if (!mode?.compare || mode.activeTake === nextTake) return;
    const keepTime = !player.hidden && !player.error && Number.isFinite(player.currentTime) ? player.currentTime : null;
    const shouldPlay = player.hidden ? true : !player.paused;
    mode.activeTake = nextTake;
    syncCompareUI();
    const nextBody = mode.compare.buildBodyForTake(nextTake);
    load(mode.id, nextBody, { seekTo: keepTime, clipIndex: null, fraction: 0, play: shouldPlay });
  }

  async function open(id, body, clipIndex = 0, fraction = 0, play = true, opts = {}) {
    mode = {
      id,
      onFullPreview: opts.onFullPreview || null,
      compare: opts.compare || null,
      activeTake: opts.compare?.activeTake || "original",
    };
    titleEl.textContent = opts.title || tx("draftPreview.draftPreview");
    fullBtn.hidden = !mode.onFullPreview;
    rangeEl.hidden = true;
    notesEl.hidden = true;
    syncCompareUI();
    await load(id, body, { clipIndex, fraction, play });
  }

  return { open, reset, dialog };
}
