"""Per-submission state shared by admission, cold load and worker dispatch.

Context variables cross the service thread-pool boundary, never the IPC queue. A
caller-chosen request ID is not a worker generation and is never a lock owner.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable


class OfflineCommandCancelled(RuntimeError):
    """The owner cancelled an isolated engine command."""


@dataclass
class CommandScope:
    deadline: float
    cancelled: Callable[[], bool]
    receipt: dict = field(default_factory=dict)
    pending_cache_key: str | None = None
    # Only the requested engine may use this hint, never a rollback target.
    reference_model: str | None = None

    def check(self) -> None:
        if self.cancelled():
            raise OfflineCommandCancelled()
        if self.deadline <= time.monotonic():
            raise TimeoutError("合成请求已过期")


_current: ContextVar[CommandScope | None] = ContextVar("inference_scope", default=None)
current_scope = _current.get


@contextmanager
def command_scope(scope: CommandScope):
    token = _current.set(scope)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def admitted(lock):
    """Wait in bounded increments, so an expired waiter can never dispatch."""
    scope = current_scope()
    if scope is None:
        with lock:
            yield
        return
    scope.check()
    while not lock.acquire(timeout=0.05):
        scope.check()
    try:
        scope.check()
        yield
    finally:
        lock.release()


@dataclass(frozen=True)
class RenderReply:
    value: object
    metadata: dict


class ReportingQueue:
    """Child-side envelope for the rendering session, never a catalog estimate."""

    def __init__(self, queue, engine):
        self.queue = queue
        self.engine = engine

    def put(self, item):
        request_id, kind, value = item
        event = value.get("type") if kind == "event" and isinstance(value, dict) else None
        if kind == "result" or event in {"started", "done"}:
            try:
                data = self.engine.metadata()
                snapshot = {k: data[k] for k in ("actual_provider", "fallback", "device", "device_index") if k in data}
            except Exception:
                snapshot = {}
            value = RenderReply(value, snapshot)
        self.queue.put((request_id, kind, value))
