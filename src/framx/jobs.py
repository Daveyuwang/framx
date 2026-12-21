"""In-process async job manager for long-running framx operations (index_video, render, check_video, generate, review).

Tracks task state (`working`, `input_required`, `completed`, `failed`, `cancelled`), progress updates, cooperative
cancellation (`threading.Event`), mid-flight input handoff (`tasks/update`), and lightweight metadata snapshots
under FRAMX_CACHE/tasks with TTL expiry.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from .edit import cache_dir

TaskStatus = Literal["working", "input_required", "completed", "failed", "cancelled"]
TERMINAL: frozenset[str] = frozenset({"completed", "failed", "cancelled"})
DEFAULT_TTL_MS = 3_600_000
DEFAULT_POLL_MS = 2_000

CURRENT_JOB: contextvars.ContextVar[Job | None] = contextvars.ContextVar("framx_current_job", default=None)


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class Job:
    id: str
    tool: str
    status: TaskStatus = "working"
    message: str = "starting"
    progress: float = 0.0
    created_at: str = field(default_factory=_iso_now)
    updated_at: str = field(default_factory=_iso_now)
    created_ts: float = field(default_factory=time.time)
    ttl_ms: int = DEFAULT_TTL_MS
    poll_interval_ms: int = DEFAULT_POLL_MS
    result: Any = None
    error: dict[str, Any] | None = None
    input_requests: dict[str, Any] | None = None
    input_responses: dict[str, Any] | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    done_event: asyncio.Event | None = None
    input_event: asyncio.Event | None = None
    bg_task: asyncio.Task[Any] | None = None

    def expired(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return self.status in TERMINAL and (now - self.created_ts) * 1000 > self.ttl_ms

    def to_task_dict(self, *, modern=False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "taskId": self.id,
            "status": self.status,
            "statusMessage": self.message,
            "createdAt": self.created_at,
            "lastUpdatedAt": self.updated_at,
            ("ttlMs" if modern else "ttl"): self.ttl_ms,
            ("pollIntervalMs" if modern else "pollInterval"): self.poll_interval_ms,
        }
        if modern and self.status == "input_required" and self.input_requests:
            out["inputRequests"] = self.input_requests
        return out


class JobManager:
    """Thread-safe registry of active and recently completed MCP background jobs."""

    def __init__(self, persist: bool = True) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._persist = persist

    def _dir(self) -> Path:
        return cache_dir() / "tasks"

    def _snapshot(self, job: Job) -> None:
        if not self._persist:
            return
        try:
            d = self._dir()
            d.mkdir(parents=True, exist_ok=True)
            path = d / f"{job.id}.json"
            tmp = path.with_suffix(".tmp")
            meta = {**job.to_task_dict(), "tool": job.tool, "progress": job.progress, "error": job.error}
            tmp.write_text(json.dumps(meta))
            tmp.replace(path)
        except OSError:
            pass

    def _prune(self) -> None:
        now = time.time()
        dead = [jid for jid, j in self._jobs.items() if j.expired(now)]
        for jid in dead:
            self._jobs.pop(jid, None)
            if self._persist:
                try:
                    (self._dir() / f"{jid}.json").unlink(missing_ok=True)
                except OSError:
                    pass

    def create(self, tool: str, ttl_ms: int | None = None, message: str = "starting") -> Job:
        with self._lock:
            self._prune()
            jid = f"framx-{secrets.token_urlsafe(9)}"
            job = Job(
                id=jid,
                tool=tool,
                message=message,
                ttl_ms=int(ttl_ms) if ttl_ms and ttl_ms > 0 else DEFAULT_TTL_MS,
                done_event=asyncio.Event(),
                input_event=asyncio.Event(),
            )
            self._jobs[jid] = job
            self._snapshot(job)
            return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            self._prune()
            return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            self._prune()
            return list(self._jobs.values())

    def update_progress(self, job: Job, frac: float, message: str) -> None:
        with self._lock:
            if job.status in TERMINAL:
                return
            job.progress = round(max(0.0, min(100.0, 100.0 * frac)), 1)
            job.message = message or job.message
            job.updated_at = _iso_now()
            self._snapshot(job)

    def require_input(self, job: Job, message: str, input_requests: dict[str, Any] | None = None) -> None:
        with self._lock:
            if job.status in TERMINAL:
                return
            job.status = "input_required"
            job.message = message
            job.input_requests = input_requests
            job.input_responses = None
            if job.input_event is not None:
                job.input_event.clear()
            job.updated_at = _iso_now()
            self._snapshot(job)

    def supply_input(self, job_id: str, responses: dict[str, Any]) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise LookupError(f"unknown task {job_id!r}")
            pending = job.input_requests or {}
            matched = {k: v for k, v in responses.items() if k in pending}
            if job.status != "input_required" or not matched:
                return job
            for answer in matched.values():
                if not isinstance(answer, dict) or answer.get("action") not in ("accept", "decline", "cancel"):
                    raise ValueError("a review response needs an elicitation action")
            job.input_responses = matched
            job.input_requests = None
            job.status = "working"
            job.message = "resuming after user input"
            job.updated_at = _iso_now()
            if job.input_event is not None:
                job.input_event.set()
            self._snapshot(job)
            return job

    def complete(self, job: Job, result: Any) -> None:
        with self._lock:
            if job.status in TERMINAL:
                return
            job.status = "completed"
            job.progress = 100.0
            job.message = "completed"
            job.result = result
            job.updated_at = _iso_now()
            if job.done_event is not None:
                job.done_event.set()
            self._snapshot(job)

    def fail(self, job: Job, error: dict[str, Any], result=None) -> None:
        with self._lock:
            if job.status in TERMINAL:
                return
            job.status = "failed"
            job.error = error
            job.result = result
            job.message = error["message"][:300]
            job.updated_at = _iso_now()
            if job.done_event is not None:
                job.done_event.set()
            self._snapshot(job)

    def cancelled(self, job: Job) -> None:
        with self._lock:
            if job.status in TERMINAL:
                return
            job.status = "cancelled"
            job.message = "cancelled by client"
            job.updated_at = _iso_now()
            if job.done_event is not None:
                job.done_event.set()
            self._snapshot(job)

    def cancel(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise LookupError(f"unknown task {job_id!r}")
            if job.status in TERMINAL:
                return job
            job.cancel_event.set()
        if job.tool in ("index_video", "check_video", "prepare_edit", "edit_video", "deliver_versions"):
            # Cancelling the asyncio task would detach the AnyIO worker thread.
            # The worker signals the terminal state after unwinding its locks.
            return job
        self.cancelled(job)
        if job.bg_task is not None and not job.bg_task.done():
            job.bg_task.cancel()
        return job


def current_cancel() -> threading.Event | None:
    """Cooperative cancellation event for the active background MCP task, if any."""
    job = CURRENT_JOB.get()
    return job.cancel_event if job is not None else None
