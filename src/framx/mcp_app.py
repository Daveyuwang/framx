"""Lightweight MCP App card (SEP-1865, io.modelcontextprotocol/ui) for clip review and check summaries.

Designed to stay well inside MCP App sandbox limits (single self-contained HTML under default-src 'none' CSP,
small JPEG poster thumbnail, <100 KB structured payload) while linking out to framx's local 127.0.0.1 timeline
editor for full frame-accurate playback and word-level scrubbing.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps

from . import __version__

APP_URI = "ui://framx/review-card.html"
REVIEW_META = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [{"type": "aux_pane", "title": "framx Review"}],
    },
}
APP_ONLY_META = {"ui": {"visibility": ["app"]}}

REVIEW_CARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>framx Review</title>
<style>
  :root {
    --bg: var(--color-background-primary, #121316);
    --panel: var(--color-background-secondary, #1a1b1f);
    --raised: var(--color-background-tertiary, #22232a);
    --ink: var(--color-text-primary, #e6e6ea);
    --muted: var(--color-text-secondary, #a0a0aa);
    --border: var(--color-border-primary, #2a2b32);
    --accent: #7556f5;
    --ok: var(--color-text-success, #6fd3a8);
    --warn: var(--color-text-warning, #f2b64a);
    --bad: var(--color-text-danger, #ff8178);
    --font: var(--font-sans, -apple-system, BlinkMacSystemFont, "Inter", system-ui, sans-serif);
  }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 14px; background: var(--bg); color: var(--ink); font: 13px/1.45 var(--font); }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 12px; }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .title { font-size: 15px; font-weight: 600; margin: 0; }
  .meta { color: var(--muted); font-size: 12px; }
  .badge { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); }
  .badge.ok { color: var(--ok); border-color: var(--ok); }
  .badge.bad { color: var(--bad); border-color: var(--bad); }
  .badge.warn { color: var(--warn); border-color: var(--warn); }
  .poster { width: 100%; max-height: 220px; object-fit: contain; background: #0c0d0f; border-radius: 8px; border: 1px solid var(--border); }
  .list { display: flex; flex-direction: column; gap: 6px; margin: 0; padding: 0; list-style: none; }
  .item { background: var(--raised); border: 1px solid var(--border); border-radius: 7px; padding: 8px 10px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .btns { display: flex; gap: 8px; flex-wrap: wrap; }
  button, select { background: var(--raised); color: var(--ink); border: 1px solid var(--border); border-radius: 7px; padding: 6px 10px; font: inherit; cursor: pointer; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 500; }
  button.small { padding: 3px 8px; font-size: 11px; }
  textarea { width: 100%; min-height: 54px; background: var(--raised); color: var(--ink); border: 1px solid var(--border); border-radius: 7px; padding: 8px; font: inherit; resize: vertical; }
  .status { font-size: 12px; color: var(--muted); }
  .section-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 600; }
</style>
</head>
<body>
<div id="root" class="card"><div class="meta">Loading framx review card...</div></div>
<script>
(() => {
  let reqId = 1;
  const pending = new Map();
  let hostCaps = {};
  let current = null;

  function send(msg) { window.parent.postMessage(msg, "*"); }
  function rpc(method, params) {
    return new Promise((resolve, reject) => {
      const id = reqId++;
      pending.set(id, { resolve, reject });
      send({ jsonrpc: "2.0", id, method, params });
    });
  }
  function applyVars(vars) {
    if (!vars || typeof vars !== "object") return;
    for (const [k, v] of Object.entries(vars)) {
      if (k.startsWith("--")) document.documentElement.style.setProperty(k, String(v));
    }
  }
  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function setStatus(msg) {
    const el = document.getElementById("status");
    if (el) el.textContent = msg;
  }

  function render(data) {
    current = data;
    const root = document.getElementById("root");
    if (!data || !data.clip) {
      root.innerHTML = `<div class="title">framx Review</div><div class="meta">${esc(data?.message || "No rendered clips yet. Ask the agent to cut a clip first.")}</div>`;
      return;
    }
    const c = data.clip;
    const chk = data.check || null;
    const findings = chk?.findings || [];
    const badge = chk == null ? `<span class="badge warn">UNCHECKED</span>`
      : findings.length === 0 ? `<span class="badge ok">READY</span>`
      : `<span class="badge bad">NOT READY (${findings.length})</span>`;
    const candidates = (data.candidates || []).length > 1
      ? `<select id="pick">${data.candidates.map((x) => `<option value="${esc(x.output)}" ${x.output === c.output ? "selected" : ""}>${esc(x.name)} (${x.duration}s)</option>`).join("")}</select>`
      : "";
    const poster = data.poster ? `<img class="poster" src="${data.poster}" alt="Clip poster">` : "";
    const issuesHtml = findings.length
      ? `<div class="section-label">Check findings</div><ul class="list">${findings.slice(0, 8).map((f) =>
          `<li class="item"><span>${esc(f.title || f.detail || f)}</span></li>`).join("")}</ul>`
      : "";
    const rules = data.rules || [];
    const rulesHtml = rules.length
      ? `<div class="section-label">Active and tentative rules</div><ul class="list">${rules.slice(0, 6).map((r) =>
          `<li class="item"><span><b>[${esc(r.id)}]</b> ${esc(r.text)}${r.active ? "" : " <span class=meta>(tentative)</span>"}</span>` +
          `<span class="btns">${r.active ? "" : `<button class="small" data-confirm="${esc(r.id)}">Keep</button>`}` +
          `<button class="small" data-forget="${esc(r.id)}">Forget</button></span></li>`).join("")}</ul>`
      : "";
    const msgBox = hostCaps.message
      ? `<div class="section-label">Ask agent to revise</div><textarea id="note" placeholder="Trim the intro, make captions larger, change music level..."></textarea>` +
        `<div class="btns"><button id="sendNote" class="primary">Send revision to agent</button></div>`
      : "";
    root.innerHTML = `
      <div class="row">
        <div><h1 class="title">${esc(c.name)}</h1><div class="meta">${esc(c.purpose || "clip")} &middot; ${c.duration}s &middot; ${esc(c.size || "")}</div></div>
        <div class="btns">${candidates}${badge}</div>
      </div>
      ${poster}
      <div class="btns">
        ${data.editor_url ? `<button id="openEditor" class="primary">Open full timeline editor</button>` : ""}
        <button id="doneBtn">Done reviewing</button>
      </div>
      ${data.editor_url ? `<label>Editor URL <input readonly value="${esc(data.editor_url)}" onclick="this.select()"></label>` : ""}
      ${issuesHtml}
      ${rulesHtml}
      ${msgBox}
      <div id="status" class="status"></div>
    `;
    const openBtn = document.getElementById("openEditor");
    if (openBtn && data.editor_url) {
      openBtn.onclick = async () => {
        try {
          await rpc("ui/open-link", { url: data.editor_url });
          setStatus("Opened local timeline editor.");
        } catch (err) { setStatus("Open in browser: " + data.editor_url); }
      };
    }
    const doneBtn = document.getElementById("doneBtn");
    if (doneBtn) {
      doneBtn.onclick = async () => {
        try {
          const r = await rpc("tools/call", { name: "framx_app_action", arguments: { action: "done", video: c.output, eid: data.eid || "" } });
          setStatus(r?.content?.[0]?.text || "Marked review done.");
        } catch (err) { setStatus(err.message || "Could not mark done."); }
      };
    }
    const pick = document.getElementById("pick");
    if (pick) {
      pick.onchange = async () => {
        try {
          const r = await rpc("tools/call", { name: "framx_app_action", arguments: { action: "select", video: pick.value } });
          if (r?.structuredContent) render(r.structuredContent);
        } catch (err) { setStatus(err.message || "Could not load clip."); }
      };
    }
    root.querySelectorAll("[data-confirm]").forEach((b) => {
      b.onclick = async () => {
        try {
          await rpc("tools/call", { name: "framx_app_action", arguments: { action: "confirm", id: b.dataset.confirm } });
          setStatus("Kept " + b.dataset.confirm);
          const r = await rpc("tools/call", { name: "framx_app_action", arguments: { action: "select", video: c.output, eid: data.eid } });
          if (r?.structuredContent) render(r.structuredContent);
        } catch (err) { setStatus(err.message || "Failed."); }
      };
    });
    root.querySelectorAll("[data-forget]").forEach((b) => {
      b.onclick = async () => {
        try {
          await rpc("tools/call", { name: "framx_app_action", arguments: { action: "forget", id: b.dataset.forget } });
          setStatus("Forgot " + b.dataset.forget);
          const r = await rpc("tools/call", { name: "framx_app_action", arguments: { action: "select", video: c.output, eid: data.eid } });
          if (r?.structuredContent) render(r.structuredContent);
        } catch (err) { setStatus(err.message || "Failed."); }
      };
    });
    const sendBtn = document.getElementById("sendNote");
    if (sendBtn) {
      sendBtn.onclick = async () => {
        const text = (document.getElementById("note")?.value || "").trim();
        if (!text) return;
        try {
          await rpc("ui/message", { role: "user", content: [{ type: "text", text: `Revise ${c.output}: ${text}` }] });
          document.getElementById("note").value = "";
          setStatus("Sent to conversation.");
        } catch (err) { setStatus(err.message || "Could not send message."); }
      };
    }
  }

  window.addEventListener("message", (ev) => {
    const m = ev.data;
    if (ev.source !== window.parent || !m || m.jsonrpc !== "2.0") return;
    if (m.id && pending.has(m.id)) {
      const { resolve, reject } = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) reject(new Error(m.error.message || "RPC error"));
      else resolve(m.result);
      return;
    }
    if (m.method === "ui/notifications/tool-result" && m.params?.structuredContent) {
      render(m.params.structuredContent);
    } else if (m.method === "ui/notifications/host-context-changed" && m.params?.styles?.variables) {
      applyVars(m.params.styles.variables);
    }
  });

  rpc("ui/initialize", {
    appInfo: { name: "framx Review", version: "__FRAMX_VERSION__" },
    appCapabilities: {},
    protocolVersion: "2026-01-26",
  }).then((res) => {
    hostCaps = res?.hostCapabilities || {};
    applyVars(res?.hostContext?.styles?.variables);
    send({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} });
    if (current === null) {
      return rpc("tools/call", { name: "framx_app_action", arguments: { action: "select" } }).then(reply => {
        if (current === null && reply?.structuredContent) render(reply.structuredContent);
      });
    }
  }).catch(err => { if (current === null) render({ message: err.message || "Could not load review." }); });
})();
</script>
</body>
</html>
""".replace("__FRAMX_VERSION__", __version__)


def review_card_payload(video: str | None, editor_url: str | None = None, eid: str | None = None) -> dict[str, Any]:
    """Build compact structuredContent for ui://framx/review-card.html (always well under 1 MiB)."""
    from . import app as app_mod
    from . import checks, feedback, review

    all_clips = app_mod.clips(with_checks=True)
    if video:
        resolved = str(Path(video).expanduser().resolve())
        clip_row = next((c for c in all_clips if str(Path(c["output"]).resolve()) == resolved), None)
    else:
        clip_row = all_clips[0] if all_clips else None
    if clip_row is None:
        return {"clip": None, "candidates": [], "message": "No rendered framx clip found yet."}
    out_path = Path(clip_row["output"])
    poster = None
    try:
        t = min(1.5, max(0.0, float(clip_row["duration"]) / 2))
        jpg = app_mod.thumb(str(out_path), t)
        if len(jpg) <= 250_000:
            poster = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
    except Exception:  # noqa: BLE001
        poster = None
    chk = None
    try:
        rec_path = review.record_path(out_path)
        chk = checks.latest(rec_path, str(out_path.stat().st_mtime_ns))
    except OSError:
        chk = None
    sources = feedback.edit_sources()
    active_rules, tentative_rules = feedback.rules_for(clip_row.get("purpose"), sources)
    rules = [{"id": r["id"], "text": r["text"], "active": True} for r in active_rules[:4]] + \
            [{"id": r["id"], "text": r["text"], "active": False} for r in tentative_rules[:2]]
    candidates = [{"output": c["output"], "name": c["name"], "duration": c["duration"]} for c in all_clips[:8]]
    return {
        "clip": {
            "output": clip_row["output"],
            "name": clip_row["name"],
            "purpose": clip_row.get("purpose"),
            "duration": clip_row["duration"],
            "size": clip_row.get("size"),
        },
        "poster": poster,
        "editor_url": editor_url,
        "eid": eid,
        "check": {"ready": len(chk["findings"]) == 0, "findings": chk["findings"][:10]} if chk else None,
        "rules": rules,
        "candidates": candidates,
    }


def make_apps_extension() -> Apps:
    """Create the SEP-1865 MCP Apps extension carrying ui://framx/review-card.html."""
    apps = Apps()
    apps.add_html_resource(
        APP_URI,
        REVIEW_CARD_HTML,
        name="framx Review Card",
        title="framx Review",
        description="Compact review summary, check results, candidate switcher and preference toggles for framx.",
        prefers_border=False,
    )
    return apps
