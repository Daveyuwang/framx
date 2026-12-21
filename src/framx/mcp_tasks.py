"""Capability-negotiated, task-optional MCP Tasks extension (io.modelcontextprotocol/tasks).

Never marks any tool as task-required (clients like DeepSeek Harness reject task-required tools at call time).
When a client opts into Tasks — either via the 2026-07-28 `io.modelcontextprotocol/tasks` extension capability
or via a 2025-11-25 `task` metadata field on `tools/call` — long-running framx tools (`prepare_edit`, `edit_video`, `deliver_versions`, `index_video`, `render`,
`check_video`, `diff_video`, `generate`, `review`) immediately return a task handle and execute in the background with
cooperative cancellation. Clients that do not opt in run synchronously without any change in behaviour.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.server.extension import Extension, MethodBinding
from mcp.shared.exceptions import MCPError
from mcp_types import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    CallToolRequestParams,
    RequestParams,
)

from . import __version__
from .jobs import CURRENT_JOB, TERMINAL, JobManager

EXTENSION_ID = "io.modelcontextprotocol/tasks"
TASK_TOOLS: frozenset[str] = frozenset({"prepare_edit", "edit_video", "deliver_versions", "index_video", "render", "check_video",
                                       "diff_video", "generate", "review"})


class TaskIdParams(RequestParams):
    taskId: str


class TaskUpdateParams(RequestParams):
    taskId: str
    inputResponses: dict[str, Any]


class TaskListParams(RequestParams):
    cursor: str | None = None


LEGACY = frozenset({"2025-11-25"})
MODERN = frozenset({"2026-07-28"})


def disabled_tools() -> set[str]:
    hidden = {name.strip() for name in os.getenv("FRAMX_DISABLED_TOOLS", "").split(",") if name.strip()}
    if "render" in hidden:
        hidden.update(("edit_video", "deliver_versions"))
    return hidden


class FramxTasksExtension(Extension):
    """Dual-era task-optional MCP Tasks extension backed by JobManager."""

    identifier = EXTENSION_ID

    def __init__(self, jobs: JobManager) -> None:
        self.jobs = jobs

    def methods(self) -> tuple[MethodBinding, ...]:
        return (
            MethodBinding("tasks/get", TaskIdParams, self._get, LEGACY | MODERN),
            MethodBinding("tasks/update", TaskUpdateParams, self._update, MODERN),
            MethodBinding("tasks/cancel", TaskIdParams, self._cancel, LEGACY | MODERN),
            MethodBinding("tasks/result", TaskIdParams, self._result, LEGACY),
            MethodBinding("tasks/list", TaskListParams, self._list, LEGACY),
        )

    async def middleware(self, ctx: ServerRequestContext, call_next: CallNext) -> HandlerResult:
        # The SDK serializes a legacy tools/call as CallToolResult. Wrap the serialized
        # operation here so task creation can instead return its own 2025 result shape.
        if ctx.method != "tools/call":
            result = await call_next(ctx)
            if ctx.method == "initialize" and result["protocolVersion"] in LEGACY:
                result["capabilities"]["tasks"] = {"list": {}, "cancel": {}, "requests": {"tools": {"call": {}}}}
            elif ctx.method == "tools/list" and ctx.protocol_version in LEGACY:
                for tool in result["tools"]:
                    if tool["name"] in TASK_TOOLS:
                        tool["execution"] = {"taskSupport": "optional"}
            return result

        raw = ctx.params or {}
        name = raw.get("name")
        if not isinstance(name, str):
            return await call_next(ctx)
        if name in disabled_tools():
            raise MCPError(code=INVALID_PARAMS, message=f"Tool disabled for this run: {name}")
        if name not in TASK_TOOLS or (name == "generate" and not os.getenv("FRAMX_GEN_API_KEY", "").strip()):
            if ctx.protocol_version in LEGACY and raw.get("task") is not None:
                raise MCPError(code=-32601, message=f"{name} does not support tasks")
            return await call_next(ctx)
        params = CallToolRequestParams.model_validate(raw)
        modern = ctx.protocol_version in MODERN
        if modern:
            caps = (raw.get("_meta") or {}).get("io.modelcontextprotocol/clientCapabilities") or {}
            if EXTENSION_ID not in (caps.get("extensions") or {}):
                return await call_next(ctx)
        elif ctx.protocol_version not in LEGACY or raw.get("task") is None:
            return await call_next(ctx)

        job = self.jobs.create(name, ttl_ms=params.task.ttl if params.task else None, message=f"running {name}")
        # Run the ordinary operation under the SDK's validation and versioned serialization.
        operation = replace(ctx, params={k: v for k, v in raw.items() if k != "task"})

        async def run():
            token = CURRENT_JOB.set(job)
            try:
                result = await call_next(operation)
                if job.cancel_event.is_set() and result.get("isError"):
                    self.jobs.cancelled(job)
                elif not modern and result.get("isError"):
                    self.jobs.fail(job, {"code": INTERNAL_ERROR, "message": result["content"][0]["text"]}, result)
                else:
                    self.jobs.complete(job, result)
            except asyncio.CancelledError:
                job.cancel_event.set()
                self.jobs.cancelled(job)
            except MCPError as exc:
                self.jobs.fail(job, exc.error.model_dump(by_alias=True, exclude_none=True))
            except Exception as exc:
                self.jobs.fail(job, {"code": INTERNAL_ERROR, "message": str(exc)})
            finally:
                CURRENT_JOB.reset(token)

        job.bg_task = asyncio.create_task(run(), name=job.id)
        task = job.to_task_dict(modern=modern)
        if modern:
            return {"resultType": "task", **task,
                    "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "framx", "version": __version__}}}
        return {"task": task}

    async def _get(self, ctx: ServerRequestContext[Any, Any], params: TaskIdParams) -> dict[str, Any]:
        job = self.jobs.get(params.taskId)
        if job is None:
            raise MCPError(code=INVALID_PARAMS, message=f"unknown taskId: {params.taskId}")
        payload = job.to_task_dict(modern=ctx.protocol_version in MODERN)
        if ctx.protocol_version in MODERN:
            if job.status == "completed" and job.result is not None:
                payload["result"] = job.result
            elif job.status == "failed" and job.error is not None:
                payload["error"] = job.error
        return payload

    async def _update(self, _ctx: ServerRequestContext[Any, Any], params: TaskUpdateParams) -> dict[str, Any]:
        try:
            self.jobs.supply_input(params.taskId, params.inputResponses)
        except (LookupError, ValueError) as e:
            raise MCPError(code=INVALID_PARAMS, message=str(e)) from None
        return {}

    async def _cancel(self, _ctx: ServerRequestContext[Any, Any], params: TaskIdParams) -> dict[str, Any]:
        if _ctx.protocol_version in LEGACY:
            existing = self.jobs.get(params.taskId)
            if existing and existing.status in TERMINAL:
                raise MCPError(code=INVALID_PARAMS, message=f"task already {existing.status}")
        try:
            job = self.jobs.cancel(params.taskId)
        except LookupError as e:
            raise MCPError(code=INVALID_PARAMS, message=str(e)) from None
        if _ctx.protocol_version in MODERN:
            return {}
        if job.done_event is not None:
            await job.done_event.wait()
        return job.to_task_dict()

    async def _result(self, _ctx: ServerRequestContext[Any, Any], params: TaskIdParams) -> Any:
        job = self.jobs.get(params.taskId)
        if job is None:
            raise MCPError(code=INVALID_PARAMS, message=f"unknown taskId: {params.taskId}")
        if job.done_event is not None:
            await job.done_event.wait()
        meta = {"io.modelcontextprotocol/related-task": {"taskId": job.id}}
        if job.status == "cancelled":
            return {"content": [{"type": "text", "text": "task cancelled"}], "isError": True, "_meta": meta}
        if job.result is not None:
            return {**job.result, "_meta": {**(job.result.get("_meta") or {}), **meta}}
        error = job.error or {"code": INTERNAL_ERROR, "message": "task failed"}
        raise MCPError(**error)

    async def _list(self, _ctx: ServerRequestContext[Any, Any], _params: TaskListParams) -> dict[str, Any]:
        if _params.cursor is not None:
            raise MCPError(code=INVALID_PARAMS, message="unknown task cursor")
        return {"tasks": [j.to_task_dict() for j in self.jobs.list()]}
