import { api, h } from "./api.js";

// A modal keeps the draft and its undo stack in place until the viewer chooses a cut.
export function createProposal(shell, onAccept, onDiscard) {
  const title = h("h2", { id: "proposal-title" }, "Proposed edit");
  const status = h("p", { role: "status" });
  const player = h("video", { controls: true, hidden: true, playsinline: true, "aria-label": "Proposed video" });
  const close = h("button", { onclick: dismiss }, "Cancel");
  const use = h("button", { class: "primary", hidden: true, onclick: accept }, "Use this cut");
  const dialog = h("dialog", { class: "draft-preview", "aria-labelledby": title.id },
    h("header", {}, title, close, use), status, player);
  shell.append(dialog);
  let active = null;
  let destroyed = false;
  function release(id) {
    return fetch(`/api/proposals/${id}/discard`, { method: "POST", keepalive: true })
      .then((r) => r.json())
      .then((r) => { if (r.ask && shell.isConnected && !destroyed) onDiscard(r.ask); })
      .catch(() => {});
  }
  function dismiss() {
    if (active?.accepting) return;
    if (active?.id && !active.accepted) release(active.id);
    active?.events?.close();
    active = null;
    player.pause();
    player.removeAttribute("src");
    player.load();
    if (dialog.open) dialog.close();
  }
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); dismiss(); });
  async function accept() {
    const job = active;
    if (!job || job.accepting) return;
    job.accepting = true;
    use.disabled = close.disabled = true;
    try {
      const result = await api(`proposals/${job.id}/accept`, {});
      job.accepted = true;
      job.accepting = false;
      dismiss();
      // After the dialog closes, so the editor can move focus to what changed.
      if (shell.isConnected && !destroyed) onAccept(result);
    } catch (err) {
      job.accepting = false;
      if (destroyed) { dismiss(); return; }
      status.textContent = err.message;
      use.disabled = close.disabled = false;
    }
  }
  function finish(job, message) {
    job.events.close();
    close.textContent = "Keep my draft";
    status.textContent = message.text;
    if (message.ok && job.at !== undefined) {
      player.addEventListener("loadedmetadata", () => {
        if (active !== job) return;
        player.currentTime = job.at;
        player.play().catch(() => {});
      }, { once: true });
      player.src = `/api/proposals/${job.id}/video`;
      player.hidden = false;
    }
  }
  player.addEventListener("loadeddata", () => {
    if (active && !player.hidden) use.hidden = false;
  });
  player.addEventListener("error", () => {
    if (active && !player.hidden) {
      use.hidden = true;
      status.textContent = "This browser could not play the proposed edit.";
    }
  });
  async function open(clipId, request) {
    if (active) return;
    const job = {};
    active = job;
    player.hidden = use.hidden = true;
    use.disabled = close.disabled = false;
    close.textContent = "Cancel";
    status.textContent = "Reading your draft…";
    dialog.showModal();
    try {
      const r = await api(`clips/${clipId}/ask`, request);
      if (active !== job) { release(r.id); return; }
      job.id = r.id;
      job.events = new EventSource(`/api/runs/${r.id}/events`);
      job.events.onmessage = (e) => {
        if (active !== job) return;
        const ev = JSON.parse(e.data);
        if (ev.kind === "status") status.textContent = "Revising your draft…";
        if (ev.kind === "step" && ev.state === "running") status.textContent = ev.doing || ev.label;
        if (ev.kind === "proposal") job.at = ev.at;
        if (ev.kind === "done") finish(job, ev);
      };
      job.events.onerror = async () => {
        // EventSource reconnects on a dropped connection. A restarted app has lost this temporary run.
        try { await api(`runs/${r.id}`); }
        catch (err) {
          if (active === job && navigator.onLine) finish(job, { text: err.message });
        }
      };
    } catch (err) {
      if (active === job) { status.textContent = err.message; close.textContent = "Keep my draft"; }
    }
  }
  function cleanup() {
    destroyed = true;
    removeEventListener("pagehide", dismiss);
    dismiss();
  }
  addEventListener("pagehide", dismiss);
  return { open, dialog, cleanup, accepting: () => !!active?.accepting };
}
