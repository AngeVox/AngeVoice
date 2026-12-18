"""Streaming producer and sender helpers for WebSocket TTS."""

from __future__ import annotations

import asyncio
import base64
import binascii
import concurrent.futures
import logging
import time
from contextlib import suppress

from fastapi import HTTPException
from starlette.websockets import WebSocketDisconnect

from ..validation import model_load_failure_detail, timeout_detail, websocket_error_frame_from_http
from ..workers.watchdog import FIRST_AUDIO_SECONDS, AdmissionTimeout, StallTimeout
from .errors import WebSocketPayloadInvalid, WebSocketPayloadTooLarge
from .state import WsSessionState

logger = logging.getLogger("kokoro_tts.routes.ws")


def _after_cleanup(frames, cancelled):
    """Do not publish success before the producer and its IPC transport finish."""
    done = None
    for frame in frames:
        if cancelled():
            continue
        kind = frame.get("type") if isinstance(frame, dict) else None
        if kind == "audio" and not frame.get("data"):
            yield {"type": "error", "message": "流式音频帧无效"}
            return
        if kind in {"cancelled", "error", "segment_error"}:
            yield frame
            return
        if kind == "done":
            done = frame
        else:
            yield frame
    if done is not None:
        yield done


class StreamingLoopMixin:
    """Producer thread, control listener and outbound send loop."""

    _first_audio_deadline: float | None = None

    async def _control_listener(self) -> None:
        while not self.cancel_event.is_set():
            try:
                control_msg = await self._receive_json_limited()
            except WebSocketDisconnect:
                await self._mark_client_cancelled()
                break
            except (WebSocketPayloadTooLarge, WebSocketPayloadInvalid):
                logger.warning("WebSocket 控制消息无效或过大", extra={"request_id": self.request_id})
                await self._mark_client_cancelled()
                break
            except Exception:
                logger.debug("WebSocket 控制消息监听异常", exc_info=True, extra={"request_id": self.request_id})
                break
            msg_type = str(control_msg.get("type", "")).lower()
            if msg_type in {"cancel", "stop"}:
                await self._mark_client_cancelled()
                break

    def _thread_put(self, item) -> bool:
        """放入生产者帧，不让停滞的消费者永久占用 worker。"""
        assert self.loop is not None
        request_timeout = float(getattr(self.cfg, "request_timeout_seconds", 300) or 300)
        stream_timeout = float(getattr(self.cfg, "websocket_stream_idle_timeout_seconds", request_timeout) or request_timeout)
        process_stream_timeout = float(
            getattr(self.cfg, "engine_process_stream_idle_timeout_seconds", stream_timeout) or stream_timeout
        )
        queue_wait_limit = min(max(60.0, request_timeout, stream_timeout, process_stream_timeout, 1800.0), 3600.0)
        deadline = time.monotonic() + queue_wait_limit
        if self._is_stream_cancelled():
            return False
        pending_put = self.queue.put(item)
        try:
            fut = asyncio.run_coroutine_threadsafe(pending_put, self.loop)
        except RuntimeError:
            pending_put.close()
            return False
        try:
            # 入队与 Future 完成通知之间存在时差。每帧只提交一次，
            # 短等待超时后继续等待同一 Future，避免重发已入队的音频。
            while not self._is_stream_cancelled():
                if time.monotonic() >= deadline:
                    logger.warning("WebSocket 发送队列持续阻塞，终止生产任务", extra={"request_id": self.request_id})
                    return False
                if self.loop.is_closed():
                    return False
                try:
                    fut.result(timeout=min(0.5, max(0.01, deadline - time.monotonic())))
                    return True
                except concurrent.futures.TimeoutError:
                    continue
                except concurrent.futures.CancelledError:
                    return False
                except Exception as exc:
                    logger.warning("WebSocket 发送队列写入失败（%s）", type(exc).__name__, extra={"request_id": self.request_id})
                    return False
            return False
        finally:
            fut.cancel()

    def _producer(self, request: StreamingRequest) -> None:
        produced_terminal = False
        produced_count = 0
        last_chunk_type = ""
        frames = None
        try:
            cancel_check = self._is_stream_cancelled
            frames = self.state.streaming.iter_frames(request, cancel_check=cancel_check)
            for chunk in _after_cleanup(frames, cancel_check):
                if isinstance(chunk, dict):
                    last_chunk_type = str(chunk.get("type") or "")
                    if last_chunk_type in {"done", "cancelled", "error", "segment_error"}:
                        produced_terminal = True
                produced_count += 1
                if cancel_check():
                    # 用户停止后继续消费底层迭代器，让隔离 worker 在软取消后
                    # 收到 done 并释放请求锁；取消后的旧音频不再推给前端。
                    continue
                if not self._thread_put(chunk):
                    if cancel_check():
                        continue
                    logger.warning(
                        "WebSocket 发送队列写入失败，生产任务提前结束（frames=%d, last=%s）",
                        produced_count,
                        last_chunk_type,
                        extra={"request_id": self.request_id},
                    )
                    break
        except TimeoutError as exc:
            produced_terminal = True
            if not self.cancel_event.is_set():
                with suppress(Exception):
                    self._thread_put({"type": "error", **timeout_detail(exc, self.request_id)})
        except HTTPException as exc:
            logger.warning("WebSocket 音频生产任务返回参数错误", extra={"request_id": self.request_id})
            if not self.cancel_event.is_set():
                with suppress(Exception):
                    self._thread_put(websocket_error_frame_from_http(exc, request_id=self.request_id))
        except Exception as exc:
            logger.exception("WebSocket 音频生产任务失败", extra={"request_id": self.request_id})
            if not self.cancel_event.is_set():
                with suppress(Exception):
                    detail = model_load_failure_detail(exc) or {"message": "流式合成失败"}
                    self._thread_put({"type": "error", **detail, "request_id": self.request_id})
        finally:
            self._close_producer_frames(frames)
            self._finish_producer(produced_terminal, produced_count, last_chunk_type)

    def _close_producer_frames(self, frames) -> None:
        """Release the owned service iterator even when queue delivery stops early."""
        close = getattr(frames, "close", None)
        if not callable(close):
            return
        try:
            close()
        except Exception:
            logger.warning("关闭 WebSocket 生产迭代器失败", exc_info=True, extra={"request_id": self.request_id})

    def _finish_producer(self, produced_terminal: bool, produced_count: int, last_chunk_type: str) -> None:
        """Notify the consumer only after the producer has released its iterator."""
        if not produced_terminal and not self.cancel_event.is_set() and not self.state.is_cancelled(self.request_id):
            logger.warning(
                "WebSocket 生产任务结束但未收到终止帧（frames=%d, last=%s）",
                produced_count,
                last_chunk_type,
                extra={"request_id": self.request_id},
            )
        if self.loop is not None:
            if self.cancel_event.is_set() or self.state.is_cancelled(self.request_id):
                # 仅在回调被实际接受后才在循环回调内创建协程。
                # 这避免了在生产者关闭和 call_soon_threadsafe() 之间
                # 事件循环关闭时泄漏未等待的协程。
                if not self.loop.is_closed():
                    with suppress(RuntimeError):
                        self.loop.call_soon_threadsafe(self._schedule_cancelled_notice)
            else:
                with suppress(Exception):
                    self._thread_put(self.done_marker)

    def _record_stream_error(self, message: str) -> None:
        """记录每个请求的一个终止流错误，即使多个帧格式错误。"""
        self._transition(WsSessionState.ERROR, reason="stream-error-frame")
        self.saw_stream_error = True
        self.saw_stream_terminal = True
        if not self.stream_error_counted:
            self.state.inc_stat("requests_error")
            self.stream_error_counted = True
        self.state.mark_request(self.request_id, "error", error=message)

    def _stream_idle_timeout(self) -> float:
        """返回等待下一帧流式事件的空闲超时。"""
        stream_timeout = float(getattr(self.cfg, "websocket_stream_idle_timeout_seconds", 120.0) or 120.0)
        return max(5.0, stream_timeout)

    _notice_interval = 2.0

    async def _send_waiting_notice(self, *, elapsed: float, stage: str = "waiting_audio") -> bool:
        """模型暂时没有输出时发送轻量进度帧，避免连接被误判空闲。"""
        try:
            await asyncio.wait_for(self.websocket.send_json({
                "type": "progress",
                "stage": stage,
                "message": "正在排队，请稍候" if stage == "queued" else "模型正在生成音频，请稍候",
                "elapsed_seconds": round(float(elapsed), 1),
                "request_id": self.request_id,
            }), timeout=5.0)
            return True
        except Exception:
            self._transition(WsSessionState.CANCELLING, reason="send-progress-failed")
            self.state.request_cancel(self.request_id)
            self.cancel_event.set()
            self.cancelled_by_client = True
            logger.info("WebSocket 客户端在等待音频时断开连接", extra={"request_id": self.request_id})
            return False

    def _first_audio_budget(self) -> float:
        return max(self._stream_idle_timeout(), float(self.cfg.request_timeout_seconds or FIRST_AUDIO_SECONDS))

    async def _next_frame(self, deadline: float):
        # A cancelled session already has a terminal notice queued; don't
        # replace it with a timeout if cancellation raced the admission limit.
        remaining = deadline - time.monotonic()
        poll = 1.0 if self.cancelled_by_client else min(1.0, remaining)
        chunk = await asyncio.wait_for(self.queue.get(), timeout=poll)
        kind = chunk.get("type") if isinstance(chunk, dict) else None
        if kind in {"started", "progress", "audio", "done"} and time.monotonic() >= deadline:
            raise asyncio.TimeoutError
        return kind, chunk

    def _expiry_detail(self):
        scope = getattr(self, "_stream_scope", None)
        exc = AdmissionTimeout() if scope and scope.waiting_until is not None else StallTimeout()
        return timeout_detail(exc, self.request_id)

    async def _send_loop(self, *, binary: bool) -> None:
        idle_timeout = self._stream_idle_timeout()
        wait_timeout = self._first_audio_budget()
        deadline = self._first_audio_deadline or time.monotonic() + wait_timeout
        last_notice = 0.0
        while True:
            try:
                kind, chunk = await self._next_frame(deadline)
            except asyncio.TimeoutError:
                now = time.monotonic()
                if now >= deadline:
                    self._stream_timeout = True
                    self.cancel_event.set()
                    detail = self._expiry_detail()
                    self._record_stream_error(detail["message"])
                    with suppress(Exception):
                        await asyncio.wait_for(self.websocket.send_json({"type": "error", **detail}), timeout=5.0)
                    break
                if now - last_notice >= self._notice_interval:
                    last_notice = now
                    if not await self._send_waiting_notice(elapsed=now - (deadline - wait_timeout)):
                        break
                continue
            # Segmented engines announce metadata before rendering their
            # first PCM. Only audio starts (or refreshes) the idle window.
            if kind == "audio":
                wait_timeout = idle_timeout
                deadline = time.monotonic() + idle_timeout
            if chunk is self.done_marker:
                if (
                    not self.saw_stream_terminal
                    and not self.cancel_event.is_set()
                    and not self.state.is_cancelled(self.request_id)
                ):
                    message = "流式合成提前结束，未收到完成帧"
                    self._record_stream_error(message)
                    with suppress(Exception):
                        await self.websocket.send_json({"type": "error", "message": message, "request_id": self.request_id})
                break
            self._observe_stream_frame(chunk)
            try:
                if not await asyncio.wait_for(self._send_stream_frame(chunk, binary=binary), timeout=idle_timeout):
                    break
            except Exception:
                self._transition(WsSessionState.CANCELLING, reason="send-failed")
                self.state.request_cancel(self.request_id)
                self.cancel_event.set()
                self.cancelled_by_client = True
                logger.info("WebSocket 客户端在音频发送过程中断开连接", extra={"request_id": self.request_id})
                break
            if kind == "cancelled":
                break

    def _observe_stream_frame(self, chunk) -> None:
        """Keep terminal/error accounting independent of wire encoding."""
        if isinstance(chunk, dict):
            chunk.setdefault("request_id", self.request_id)
            chunk_type = str(chunk.get("type") or "")
            if chunk_type == "done":
                self.saw_stream_terminal = True
            elif chunk_type == "cancelled":
                self.saw_stream_terminal = True
            elif chunk_type in {"error", "segment_error"}:
                self._record_stream_error("流式引擎返回错误帧")

    async def _send_stream_frame(self, chunk, *, binary: bool) -> bool:
        """Send one frame in wire order; let the loop own disconnect handling."""
        if binary and isinstance(chunk, dict) and chunk.get("type") == "audio":
            payload = chunk.get("data")
            if not isinstance(payload, str) or not payload:
                logger.error("WebSocket 音频帧缺少 data 字段", extra={"request_id": self.request_id})
                self._record_stream_error("音频帧缺少 data")
                await self.websocket.send_json({
                    "type": "error",
                    "message": "流式音频帧无效",
                    "request_id": self.request_id,
                })
                return False
            try:
                audio_payload = base64.b64decode(payload, validate=True)
            except (binascii.Error, ValueError):
                logger.error("WebSocket 音频帧 base64 无效", extra={"request_id": self.request_id})
                self._record_stream_error("音频帧编码无效")
                await self.websocket.send_json({
                    "type": "error",
                    "message": "流式音频帧无效",
                    "request_id": self.request_id,
                })
                return False
            await self.websocket.send_json({k: v for k, v in chunk.items() if k != "data"})
            await self.websocket.send_bytes(audio_payload)
        else:
            await self.websocket.send_json(chunk)
        return True
