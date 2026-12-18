"""Cancellation and cleanup helpers for WebSocket sessions."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import suppress

from ..services.inference_ownership import interrupt
from .state import WsSessionState

logger = logging.getLogger("kokoro_tts.routes.ws")
_PRODUCER_GRACE_SECONDS = 5.0


class CancelLifecycleMixin:
    """Stop/cancel/disconnect cleanup behavior shared by TTS sessions."""

    def _is_stream_cancelled(self) -> bool:
        """统一查询本 session 的线程停止信号和请求取消状态。"""
        return self.cancel_event.is_set() or self.state.is_cancelled(self.request_id)

    async def _drain_queue(self) -> None:
        while True:
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def _notify_cancelled(self) -> None:
        if self.cancel_notified:
            return
        self.cancel_notified = True
        await self._drain_queue()
        await self.queue.put({"type": "cancelled", "request_id": self.request_id})
        await self.queue.put(self.done_marker)

    async def _mark_client_cancelled(self) -> None:
        if self.saw_stream_terminal:
            logger.debug("WebSocket 终止帧后收到断开，按正常收尾处理", extra={"request_id": self.request_id})
            return
        self._transition(WsSessionState.CANCELLING, reason="client")
        if not self.state.is_cancelled(self.request_id):
            self.state.request_cancel(self.request_id)
        self.cancel_event.set()
        self.cancelled_by_client = True
        await self._notify_cancelled()

    def _schedule_cancelled_notice(self) -> None:
        """从事件循环线程通知取消，无需预先创建协程。"""
        asyncio.create_task(self._notify_cancelled())

    async def _wait_for_producer(self) -> None:
        # Keep the slot in the normal queue during a worker's bounded soft
        # cancellation. A local thread has no IPC deadline and stays isolated.
        task = self.producer_task
        await asyncio.wait((task,), timeout=_PRODUCER_GRACE_SECONDS)
        deadline = self._stream_scope.draining_until if self._stream_scope else None
        if not task.done() and deadline is not None and not self._stream_timeout:
            await asyncio.wait((task,), timeout=max(0.0, deadline - time.monotonic()))
        if not task.done():
            raise asyncio.TimeoutError()
        await asyncio.shield(task)

    async def _cancel_background_tasks(self) -> None:
        normal_terminal = self.saw_stream_terminal and not self.cancelled_by_client and not self.state.is_cancelled(self.request_id)
        if not normal_terminal or self.saw_stream_error:
            self.cancel_event.set()
        if self.control_task:
            self.control_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.control_task
        if self.producer_task:
            try:
                if self._stream_timeout and self._stream_scope is not None:
                    await interrupt(self._stream_scope, self.producer_task, self.cfg)
                await self._wait_for_producer()
            except asyncio.TimeoutError:
                self.cancel_event.set()
                logger.warning("WebSocket 音频生产任务仍在收尾，保留占位和参考音频", extra={"request_id": self.request_id})
            except asyncio.CancelledError:
                # Cleanup itself is best-effort. The enclosing session still
                # transfers unfinished work before releasing its reservation.
                self.cancel_event.set()

    def _finish(self, start: float) -> None:
        elapsed = time.perf_counter() - start
        if self.cancelled_by_client or self.state.is_cancelled(self.request_id):
            self._transition(WsSessionState.CANCELLING, reason="finish-cancelled")
            self.state.finish_request(self.request_id, "cancelled", elapsed_seconds=round(elapsed, 3))
        elif self.saw_stream_error:
            self._transition(WsSessionState.ERROR, reason="finish-error")
            if not self.stream_error_counted:
                self.state.inc_stat("requests_error")
            self.state.finish_request(self.request_id, "error", elapsed_seconds=round(elapsed, 3), error="流式引擎返回错误帧")
        else:
            self._transition(WsSessionState.DONE)
            self.state.inc_stat("requests_ok")
            self.state.inc_stat("synthesis_seconds_total", elapsed)
            self.state.finish_request(self.request_id, "done", elapsed_seconds=round(elapsed, 3))
