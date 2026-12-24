"""Capability-gated human-in-the-loop interaction helpers (MCP Form and URL Elicitation).

Every interactive prompt is strictly gated on live client capabilities and disabled whenever
FRAMX_NONINTERACTIVE is set (which runs.py and eval/agent_bench.py set automatically for headless runs).
"""
from __future__ import annotations

import os
from typing import Annotated, Any

from mcp.server.mcpserver.resolve import Elicit, Resolve
from mcp.server.mcpserver import Context
from mcp.shared.exceptions import MCPError, NoBackChannelError
from pydantic import BaseModel, Field

from . import briefing, memory


class ConfirmRuleReplace(BaseModel):
    replace_rule: bool = Field(default=True, description="Replace the existing user-confirmed rule")
    rule_text: str = Field(default="", description="Rule wording to keep (leave blank to keep the proposed text)")


class PlatformTasteAnswer(BaseModel):
    keep_and_cut: str = Field(default="", description="One short sentence on what clips for this platform should keep and cut")
    target_seconds: float | None = Field(default=None, description="Typical clip length in seconds for this platform")


def noninteractive() -> bool:
    return os.environ.get("FRAMX_NONINTERACTIVE", "").strip().lower() not in ("", "0", "false", "no")


def can_elicit_form(ctx: Context | None) -> bool:
    if ctx is None or noninteractive():
        return False
    caps = ctx.client_capabilities
    if caps is None or caps.elicitation is None:
        return False
    # Per MCP spec (and mcp.server.mcpserver.resolve), bare `elicitation: {}` implies form support; url-only does not.
    return caps.elicitation.form is not None or caps.elicitation.url is None


def can_elicit_url(ctx: Context | None) -> bool:
    if ctx is None or noninteractive():
        return False
    caps = ctx.client_capabilities
    return bool(caps and caps.elicitation and caps.elicitation.url is not None)


def supports_mcp_apps(ctx: Context | None) -> bool:
    if ctx is None or noninteractive():
        return False
    caps = ctx.client_capabilities
    return bool(caps and caps.extensions and "io.modelcontextprotocol/ui" in caps.extensions)


FeedbackBatch = Annotated[tuple[str, dict | None, list[str]], Resolve(briefing.pending_feedback)]


def ask_feedback(ctx: Context, batch: FeedbackBatch):
    _, pending, _ = batch
    if not pending or not can_elicit_form(ctx):
        return None
    q = pending["ask"]
    parts = [f'Review {pending["review"]}: {q["label"]}']
    if q.get("guesses"):
        parts.append("Suggested from your edits: " + "; ".join(g["text"] for g in q["guesses"]))
    if q.get("kept"):
        parts.append(f'Clips you kept so far run about {q["kept"]:g} s.')
    return Elicit(" ".join(parts), PlatformTasteAnswer)


def ask_replacement(ctx: Context, rule, replaces, confirmed, reference):
    if not (rule.strip() and replaces and not confirmed and not reference and can_elicit_form(ctx)):
        return None
    protected = [r for r in memory.profile()["rules"] if r["id"] in replaces and memory.stated(r)]
    if protected:
        existing = "; ".join(f'[{r["id"]}] {r["text"]}' for r in protected)
        return Elicit(f'Replace user-confirmed rule ({existing}) with: "{rule.strip()}"?', ConfirmRuleReplace)
    return None


async def elicit_url_safe(
    ctx: Context | None,
    message: str,
    url: str,
    elicitation_id: str,
) -> Any | None:
    """Attempt MCP URL Elicitation; return None if unsupported or the connection has no back-channel."""
    if not can_elicit_url(ctx) or ctx is None:
        return None
    try:
        return await ctx.elicit_url(message, url, elicitation_id)
    except (NoBackChannelError, MCPError, RuntimeError, ValueError):
        return None


async def notify_url_complete(ctx: Context | None, elicitation_id: str) -> None:
    """Send notifications/elicitation/complete when a URL-mode review finishes, ignoring disconnect errors."""
    if ctx is None:
        return
    try:
        await ctx.session.send_elicit_complete(elicitation_id, related_request_id=ctx.request_id)
    except Exception:  # noqa: BLE001
        pass
