"""Separate request-wide limits from evidence of forward progress.

Only the rendering path can advance a command. A timer tick, queue poll, log
message or a client notification is never evidence that a model is working.
"""

from __future__ import annotations

import math
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Callable

ADMISSION_SECONDS = 300.0
FIRST_AUDIO_SECONDS = 300.0
DEFAULT_IDLE_SECONDS = 600.0


class HandshakeTimeout(TimeoutError):
    code = "handshake_timeout"


class AdmissionTimeout(TimeoutError):
    code = "queue_timeout"


class StallTimeout(TimeoutError):
    code = "worker_timeout"


def _positive(value, fallback):
    seconds = float(value or 0)
    return seconds if math.isfinite(seconds) and seconds > 0 else fallback


def idle_seconds(cfg):
    return _positive(getattr(cfg, "synthesis_idle_timeout_seconds", None), DEFAULT_IDLE_SECONDS)


def load_seconds(cfg):
    return _positive(getattr(cfg, "model_switch_timeout_seconds", None), 300.0)


def request_deadline(cfg):
    seconds = _positive(getattr(cfg, "request_timeout_seconds", None), 0)
    return time.monotonic() + seconds if seconds else None


def bounded(seconds: float, deadline: float | None) -> float:
    """Absolute end of a finite stage, never later than the optional total."""
    end = time.monotonic() + seconds
    return min(end, deadline) if deadline is not None else end


class ProgressWindow:
    """One writer (the owning request thread), one optional async observer."""

    def __init__(self, seconds: float, deadline: float | None, *, initial: float | None = None):
        self.seconds = seconds
        self.deadline = deadline
        self.expires = bounded(initial or seconds, deadline)

    def remaining(self) -> float:
        return self.expires - time.monotonic()

    def check(self):
        if self.remaining() <= 0:
            if self.deadline is not None and self.expires == self.deadline:
                raise TimeoutError("合成请求已过期")
            raise StallTimeout("合成阶段长时间没有进展")

    def exclude_wait(self, seconds):
        # Queueing is not progress. Preserve the unused portion of this
        # stage's budget, without moving an explicit total deadline.
        end = self.expires + seconds
        self.expires = min(end, self.deadline) if self.deadline is not None else end

    def advance(self, completed_at: float | None = None):
        self.check()
        end = (time.monotonic() if completed_at is None else completed_at) + self.seconds
        self.expires = min(end, self.deadline) if self.deadline is not None else end


_sink: ContextVar[Callable[[], None] | None] = ContextVar("render_progress", default=None)


@contextmanager
def reporting(callback):
    token = _sink.set(callback)
    try:
        yield
    finally:
        _sink.reset(token)


def completed_unit():
    """Called only after a nonempty segment, inference batch or PCM chunk."""
    report = _sink.get()
    if report is not None:
        report()


def local_wait_seconds(cfg):
    # A supervised native call stays owned until it exits. Its observer can
    # retire a process or quarantine a thread; Future.cancel cannot stop it.
    if _sink.get() is not None:
        return None
    return _positive(getattr(cfg, "request_timeout_seconds", None), idle_seconds(cfg))


@dataclass(frozen=True)
class Progress:
    sequence: int
    completed_at: float


def child_reporter(queue, request_id, cancelled):
    sequence = 0

    def report():
        nonlocal sequence
        if cancelled():
            raise InterruptedError("合成请求已取消")
        sequence += 1
        queue.put((request_id, "progress", Progress(sequence, time.monotonic())))

    return report


class CommandProgress:
    """Accept only ordered, on-time evidence from the matching command."""

    def __init__(self, seconds, deadline):
        self.started = time.monotonic()
        self.window = ProgressWindow(seconds, deadline)
        self.sequence = 0
        self.last = self.started

    def receive(self, item):
        if not isinstance(item, Progress) or item.sequence != self.sequence + 1:
            return
        if not self.last < item.completed_at <= time.monotonic():
            return
        self.window.advance(item.completed_at)
        self.sequence = item.sequence
        self.last = item.completed_at
        completed_unit()
