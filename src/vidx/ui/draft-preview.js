import { h } from "./api.js";

// One disposable movie per editor. The saved player stays available for checks on the last render.
export function createDraftPreview(shell, onEdit) {
  const status = h("p", { class: "muted", role: "status" });
  const player = h("video", { controls: true, playsinline: true, preload: "auto", "aria-label": "Draft video" });
  const close = h("button", { onclick: () => dialog.close() }, "Close");
  const edit = h("button", { disabled: true, onclick: () => {
    player.pause();
    dialog.close();
    onEdit(player.currentTime, cached.spans, cached.sourceStarts);
  } }, "Edit here");
  const dialog = h("dialog", { class: "draft-preview", "aria-labelledby": "draft-preview-title" },
    h("header", {}, h("h2", { id: "draft-preview-title" }, "Draft preview"), edit, close), status, player);
  shell.append(dialog);
  let cached = null, pending = null;

  function stop() {
    pending?.abort();
    pending = null;
    player.pause();
  }
  function reset() {
    stop();
    if (dialog.open) dialog.close();
    player.removeAttribute("src");
    player.load();
    if (cached) URL.revokeObjectURL(cached.url);
    cached = null;
  }
  dialog.addEventListener("close", () => { if (!dialog.open) stop(); });
  function updateEdit() {
    edit.disabled = player.hidden || !!player.error || player.seeking || player.readyState < 2;
  }
  for (const event of ["loadeddata", "seeking", "seeked", "error"]) player.addEventListener(event, updateEdit);
  player.addEventListener("error", () => {
    if (dialog.open && player.error) {
      status.hidden = false;
      status.textContent = "This browser could not play the preview.";
    }
  });

  async function open(id, body, clipIndex = 0, fraction = 0, play = true) {
    const key = JSON.stringify(body);
    stop();
    const controller = new AbortController();
    pending = controller;
    edit.disabled = true;
    if (!dialog.open) dialog.showModal();
    try {
      if (!cached || cached.key !== key || cached.id !== id || player.error) {
        player.hidden = true;
        status.hidden = false;
        status.textContent = "Rendering preview…";
        const response = await fetch(`/api/clips/${id}/preview`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: key, signal: controller.signal,
        });
        if (!response.ok) {
          const raw = await response.text();
          let msg = raw || response.statusText || "Could not render the preview.";
          try { msg = JSON.parse(raw).error || msg; } catch {}
          throw new Error(msg);
        }
        const data = await response.formData();
        if (controller.signal.aborted || !dialog.open) return;
        const spans = JSON.parse(data.get("spans"));
        const sourceStarts = JSON.parse(data.get("sourceStarts"));
        const url = URL.createObjectURL(data.get("video"));
        player.src = url;
        if (cached) URL.revokeObjectURL(cached.url);
        cached = { id, key, url, spans, sourceStarts };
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
            if (cached) { URL.revokeObjectURL(cached.url); cached = null; }
            reject(new Error("This browser could not play the preview."));
          };
          const abort = () => { clean(); reject(Object.assign(new Error("aborted"), { name: "AbortError" })); };
          player.addEventListener("loadedmetadata", done, { once: true });
          player.addEventListener("error", fail, { once: true });
          controller.signal.addEventListener("abort", abort, { once: true });
        });
        if (controller.signal.aborted || !dialog.open) return;
      }
      const span = cached.spans[clipIndex] || cached.spans[0];
      if (span) player.currentTime = span[0] + fraction * (span[1] - span[0]);
      player.hidden = false;
      status.hidden = true;
      updateEdit();
      if (play) await player.play();
    } catch (err) {
      if (controller.signal.aborted || !dialog.open || err.name === "AbortError" || err.name === "NotAllowedError") return;
      status.hidden = false;
      status.textContent = err.message;
    }
  }
  return { open, reset, dialog };
}
