"""Background Tasks for long-running MCP tool calls.

A tool that would take a long time (building a full study report, indexing
many notes) returns a *task handle* straight away instead of blocking the
agent. The client then polls with ``tasks/get`` (or the ``get_task`` tool for
clients without the Tasks extension) and can stop the job with
``tasks/cancel`` / ``cancel_task``.

Task statuses follow the MCP task lifecycle: ``working`` -> ``completed`` |
``failed`` | ``cancelled``.

mcp 2.3.0 does not ship the Tasks extension (SEP-2663) yet, so this is a small,
in-memory, single-process implementation built on the SDK's Extension API.
Swap it for the SDK's own implementation when a release includes one.
"""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from mcp import types
from mcp.server.extension import Extension, MethodBinding
from mcp.shared.exceptions import MCPError
from pydantic import ConfigDict

TASKS_EXTENSION_ID = "io.modelcontextprotocol/tasks"
TERMINAL = {"completed", "failed", "cancelled"}


class TaskCancelled(Exception):
    """Raised inside a job when the user cancelled the task."""


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


@dataclass
class TaskRecord:
    task_id: str
    kind: str
    status: str = "working"
    status_message: str = "queued"
    progress: float = 0.0
    total: float | None = None
    result: Any = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    ttl_ms: int = 3_600_000
    poll_interval_ms: int = 500
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_wire(self, include_result: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "taskId": self.task_id,
            "kind": self.kind,
            "status": self.status,
            "statusMessage": self.status_message,
            "progress": self.progress,
            "total": self.total,
            "createdAt": _iso(self.created_at),
            "lastUpdatedAt": _iso(self.updated_at),
            "ttl": self.ttl_ms,
            "pollInterval": self.poll_interval_ms,
        }
        if self.error:
            data["error"] = self.error
        if include_result and self.status == "completed":
            data["result"] = self.result
        return data


class TaskReporter:
    """Handed to a job so it can report progress and notice cancellation."""

    def __init__(self, manager: "TaskManager", record: TaskRecord) -> None:
        self._m, self._r = manager, record

    def progress(self, done: float, total: float | None = None, message: str | None = None) -> None:
        if self._r.cancel_event.is_set():
            raise TaskCancelled()
        with self._m._lock:
            self._r.progress, self._r.total = done, total if total is not None else self._r.total
            if message:
                self._r.status_message = message
            self._r.updated_at = time.time()

    @property
    def cancelled(self) -> bool:
        return self._r.cancel_event.is_set()

    def sleep(self, seconds: float) -> None:
        """Sleep but wake up early (and stop) if the task is cancelled."""
        if seconds > 0 and self._r.cancel_event.wait(seconds):
            raise TaskCancelled()
        if self._r.cancel_event.is_set():
            raise TaskCancelled()


class TaskManager:
    def __init__(self, max_workers: int = 4, max_tasks: int = 200) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="mcp-task")
        self._tasks: dict[str, TaskRecord] = {}
        self._lock = threading.RLock()
        self.max_tasks = max_tasks

    def submit(self, kind: str, job: Callable[[TaskReporter], Any]) -> TaskRecord:
        with self._lock:
            self._expire()
            if sum(1 for t in self._tasks.values() if t.status == "working") >= self.max_tasks:
                raise RuntimeError("too many running tasks, try again later")
            record = TaskRecord(task_id=uuid.uuid4().hex[:12], kind=kind)
            self._tasks[record.task_id] = record
        self._pool.submit(self._run, record, job)
        return record

    def _run(self, record: TaskRecord, job: Callable[[TaskReporter], Any]) -> None:
        with self._lock:
            record.status_message, record.updated_at = "running", time.time()
        try:
            result = job(TaskReporter(self, record))
        except TaskCancelled:
            self._finish(record, "cancelled", "cancelled by user")
        except Exception as exc:  # noqa: BLE001 - surface any job failure to the client
            record.error = f"{type(exc).__name__}: {exc}"
            self._finish(record, "failed", "job failed")
        else:
            if record.cancel_event.is_set():
                self._finish(record, "cancelled", "cancelled by user")
            else:
                record.result = result
                self._finish(record, "completed", "done")

    def _finish(self, record: TaskRecord, status: str, message: str) -> None:
        with self._lock:
            if record.status in TERMINAL:
                return
            record.status, record.status_message, record.updated_at = status, message, time.time()

    def get(self, task_id: str) -> TaskRecord:
        with self._lock:
            try:
                return self._tasks[task_id]
            except KeyError:
                raise KeyError(f"unknown task: {task_id}") from None

    def list(self) -> list[TaskRecord]:
        with self._lock:
            return sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)

    def cancel(self, task_id: str) -> TaskRecord:
        record = self.get(task_id)
        with self._lock:
            if record.status not in TERMINAL:
                record.cancel_event.set()
                record.status, record.status_message, record.updated_at = "cancelled", "cancelled by user", time.time()
        return record

    def wait(self, task_id: str, timeout: float = 10.0) -> TaskRecord:
        """Block until the task is terminal (used by tests and the demo)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            record = self.get(task_id)
            if record.status in TERMINAL:
                return record
            time.sleep(0.01)
        raise TimeoutError(task_id)

    def _expire(self) -> None:
        now = time.time()
        for tid, t in list(self._tasks.items()):
            if t.status in TERMINAL and (now - t.updated_at) * 1000 > t.ttl_ms:
                del self._tasks[tid]

    def shutdown(self) -> None:
        for t in self.list():
            t.cancel_event.set()
        self._pool.shutdown(wait=False, cancel_futures=True)


class TaskParams(types.RequestParams):
    taskId: str


class TaskResult(types.Result):
    model_config = ConfigDict(extra="allow")


class TasksExtension(Extension):
    """Advertise ``io.modelcontextprotocol/tasks`` and serve tasks/get + tasks/cancel."""

    identifier = TASKS_EXTENSION_ID

    def __init__(self, manager: TaskManager) -> None:
        self.manager = manager

    def methods(self) -> list[MethodBinding]:
        async def get(ctx: Any, params: TaskParams) -> TaskResult:
            try:
                return TaskResult(task=self.manager.get(params.taskId).to_wire())
            except KeyError as exc:
                raise MCPError(code=types.INVALID_PARAMS, message=str(exc.args[0])) from None

        async def cancel(ctx: Any, params: TaskParams) -> TaskResult:
            try:
                return TaskResult(task=self.manager.cancel(params.taskId).to_wire())
            except KeyError as exc:
                raise MCPError(code=types.INVALID_PARAMS, message=str(exc.args[0])) from None

        return [
            MethodBinding(method="tasks/get", params_type=TaskParams, handler=get),
            MethodBinding(method="tasks/cancel", params_type=TaskParams, handler=cancel),
        ]
