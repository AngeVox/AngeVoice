"""Finite admission and ownership of work outliving an HTTP/WS waiter."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import ExitStack, suppress

from ..workers.ownership import OfflineCommandCancelled
from ..workers.watchdog import ADMISSION_SECONDS, AdmissionTimeout, bounded

logger = logging.getLogger(__name__)


async def admit(semaphore, deadline, resources, cancelled):
    end = bounded(ADMISSION_SECONDS, deadline)
    waiter = asyncio.create_task(semaphore.acquire())
    slot = resources.enter_context(ExitStack())
    try:
        while not waiter.done():
            if cancelled():
                raise OfflineCommandCancelled()
            if time.monotonic() >= end:
                raise AdmissionTimeout("等待合成队列超时")
            await asyncio.wait((waiter,), timeout=min(0.2, end - time.monotonic()))
    finally:
        waiter.cancel()
        with suppress(asyncio.CancelledError):
            if await waiter:
                slot.callback(semaphore.release)
    if time.monotonic() >= end:
        raise AdmissionTimeout("等待合成队列超时")
    return slot


async def observe(task, scope):
    # asyncio.wait does not cancel the underlying thread-pool task. A cold
    # load can transition to a shorter rendering window while we're waiting.
    while not task.done():
        if scope.retire_active is None and scope.cancelled():
            raise OfflineCommandCancelled()
        queued_until = scope.waiting_until
        if queued_until is None:
            scope.progress.check()
            remaining = scope.progress.remaining()
        else:
            remaining = queued_until - time.monotonic()
            if remaining <= 0:
                scope.check_admission(queued_until)
        await asyncio.wait((task,), timeout=min(0.2, remaining))
    result = task.result()
    scope.progress.check()
    return result


def _consume_outcome(task):
    with suppress(asyncio.CancelledError, Exception):
        task.result()


async def interrupt(scope, owner, cfg):
    """Only close the matching process generation; never cancel a native thread."""
    retire = scope.retire_active
    if retire is None:
        return
    # Covers a blocked IPC read as well as the usual polling timeout. Keep
    # the request thread as the sole owner of resource release.
    cleanup = asyncio.create_task(asyncio.to_thread(retire))
    cleanup.add_done_callback(_consume_outcome)
    grace = max(5.0, float(getattr(cfg, "engine_process_kill_grace_seconds", 2.0))) + 2.0
    await asyncio.wait((cleanup, owner), timeout=grace)


class DrainingOwners:
    """A timed-out unkillable thread keeps its exact reservation until exit."""

    def __init__(self, manager, capacity):
        self._capacity = capacity
        self._manager = manager
        self._owners = {}

    def retain(self, task, request, resources):
        if task.done():
            _consume_outcome(task)
            return
        lease = resources.pop_all()
        self._owners[task] = (request, lease)
        logger.warning("合成已停止响应，保留资源至执行线程退出", extra={"request_id": request.request_id})

        def release(finished):
            _consume_outcome(finished)
            self._owners.pop(finished)
            lease.close()

        task.add_done_callback(release)

    def defer_upload(self, path, delete):
        for request, lease in self._owners.values():
            if request.condition.prompt_audio_path == path:
                lease.callback(delete, path)
                return True
        return False

    def blocks(self, runtime_id):
        # Only retained owners count here. Ordinary busy slots must still queue.
        return len(self._owners) >= self._capacity or runtime_id in self

    def __contains__(self, runtime_id):
        # The engine manager owns one adapter per canonical ID, including
        # legacy provider aliases (e.g. moss-cpu and moss-nano-cpu).
        if not self._owners:
            return False
        key = self._manager.normalize_model_id(runtime_id)
        return any(self._manager.normalize_model_id(getattr(request, "runtime_model_id", "") or request.model_id)
                   == key for request, _ in self._owners.values())
