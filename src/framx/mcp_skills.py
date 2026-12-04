"""Skills over MCP (SEP-2640, io.modelcontextprotocol/skills) backed by framx's canonical skill package.

Serves SKILL.md and its references/*.md both as standard MCP resources under the skill://framx/ URI scheme
(readable on demand by DeepSeek Harness dsh-mcp-resources, Antigravity and any MCP client) and through the
SEP-2640 skills/list and skills/get extension methods with SHA-256 digests and byte sizes.
"""
from __future__ import annotations

import hashlib
from typing import Any

from mcp.server.context import ServerRequestContext
from mcp.server.extension import Extension, MethodBinding, ResourceBinding
from mcp.server.mcpserver.resources import TextResource
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, RequestParams

from . import skill

EXTENSION_ID = "io.modelcontextprotocol/skills"
SKILL_URI = "skill://framx/SKILL.md"
TTL_MS = 300_000


class SkillsListParams(RequestParams):
    cursor: str | None = None


class SkillsGetParams(RequestParams):
    uri: str


def _manifest() -> tuple[dict[str, Any], list[ResourceBinding]]:
    """Build the SEP-2640 skill manifest and matching TextResource bindings from the canonical skill bundle."""
    files = skill.bundle("generic", plugin=True)
    front = skill.frontmatter(files["SKILL.md"])
    resources_meta = []
    bindings = []
    for rel, content in files.items():
        uri = f"skill://framx/{rel}"
        raw = content.encode("utf-8")
        digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"
        resources_meta.append({"uri": uri, "digest": digest, "size": len(raw)})
        title = "framx editing skill" if rel == "SKILL.md" else f"framx reference: {rel.removeprefix('references/').removesuffix('.md')}"
        desc = front.get("description", "") if rel == "SKILL.md" else f"Detailed framx guide ({rel})."
        bindings.append(ResourceBinding(TextResource(
            uri=uri,
            name=f"framx/{rel}",
            title=title,
            description=desc,
            mime_type="text/markdown",
            text=content,
        )))
    entry = {
        "uri": SKILL_URI,
        "frontmatter": front,
        "resources": resources_meta,
    }
    return entry, bindings


class FramxSkillsExtension(Extension):
    """SEP-2640 Skills over MCP extension for framx."""

    identifier = EXTENSION_ID

    def __init__(self) -> None:
        self._entry, self._resources = _manifest()

    def settings(self) -> dict[str, Any]:
        return {"directoryRead": False}

    def resources(self) -> tuple[ResourceBinding, ...]:
        return tuple(self._resources)

    def methods(self) -> tuple[MethodBinding, ...]:
        return (
            MethodBinding(method="skills/list", params_type=SkillsListParams, handler=self._list),
            MethodBinding(method="skills/get", params_type=SkillsGetParams, handler=self._get),
        )

    async def _list(self, _ctx: ServerRequestContext[Any, Any], _params: SkillsListParams) -> dict[str, Any]:
        return {
            "resultType": "complete",
            "skills": [self._entry],
            "ttlMs": TTL_MS,
            "cacheScope": "public",
        }

    async def _get(self, _ctx: ServerRequestContext[Any, Any], params: SkillsGetParams) -> dict[str, Any]:
        if params.uri not in (SKILL_URI, "skill://framx", "skill://framx/"):
            raise MCPError(code=INVALID_PARAMS, message=f"unknown skill URI: {params.uri}")
        return {
            "resultType": "complete",
            "skill": self._entry,
            "ttlMs": TTL_MS,
            "cacheScope": "public",
        }
