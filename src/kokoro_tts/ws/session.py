"""WebSocket TTS session orchestration."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from contextlib import ExitStack, suppress
from typing import Any

from fastapi import HTTPException, WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState
from starlette.concurrency import run_in_threadpool

from ..contracts import StreamingRequest
from ..engines.capabilities import capabilities_for
from ..workers.ownership import CommandScope, command_scope
from ..workers.watchdog import ADMISSION_SECONDS, AdmissionTimeout, HandshakeTimeout
from ..prompt_audio import (
    decode_prompt_audio_base64,
    delete_prompt_audio_path,
    save_prompt_audio_bytes,
)
from ..security import _extract_bearer_token, verify_ws_key
from ..service_state import ServiceState
from ..validation import timeout_detail, websocket_error_frame_from_http
from .cancel import CancelLifecycleMixin
from .errors import WebSocketPayloadInvalid, WebSocketPayloadTooLarge
from .messages import MessageParsingMixin
from .state import WsSessionState
from .streaming import StreamingLoopMixin

logger = logging.getLogger("kokoro_tts.routes.ws")


class TtsWebSocketSession(MessageParsingMixin, StreamingLoopMixin, CancelLifecycleMixin):
    """Single WebSocket TTS request session."""

    def __init__(self, *, websocket: WebSocket, state: ServiceState):
        self.websocket = websocket
        self.state = state
        self.cfg = state.cfg
        self.request_id = state.new_request_id()
        self.prompt_audio_path: str | None = None
        self.prompt_audio_id = ""
        self.producer_task: asyncio.Task | None = None
        self.control_task: asyncio.Task | None = None
        self.cancel_event = threading.Event()
        self.cancelled_by_client = False
        self.cancel_notified = False
        self.saw_stream_error = False
        self.saw_stream_terminal = False
        self.stream_error_counted = False
        self.done_marker = object()
        self.queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=4)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.phase = WsSessionState.CREATED
        self._stream_scope = None
        self._resources = None
        self._stream_timeout = False

    def _transition(self, phase: WsSessionState, **extra) -> None:
        self.phase = phase
        logger.debug("WS state -> %s", phase.value, extra={"request_id": self.request_id, "phase": phase.value, **extra})

    async def run(self) -> None:
        # 新客户端可以在握手期间通过 Authorization
        # 或 ?token= 进行身份验证，允许在接受前拒绝无效连接。
        # 首条消息 token 仍为现有 Studio 客户端支持。
        preauth_token = str(self.websocket.query_params.get("token", "") or "")
        auth_header = self.websocket.headers.get("authorization", "")
        bearer_token = _extract_bearer_token(auth_header)
        has_preauth = bool(preauth_token or bearer_token)

        # 查询字符串 token 被视为显式握手身份验证，
        # 无效时继续在 websocket 接受前硬失败。
        if preauth_token and not await verify_ws_key(self.cfg, self.websocket, token=preauth_token):
            with suppress(Exception):
                await self.websocket.close(code=1008, reason="authentication failed")
            return

        # Bearer 预认证保持机会主义，以便旧版首条消息 token
        # 认证在代理或过时 SDK 在重连或密钥轮换期间附加
        # 过期 Authorization 头时仍能正常工作。
        await self.websocket.accept()
        self._transition(WsSessionState.ACCEPTED)
        try:
            msg = await self._handshake()
            if has_preauth and not msg.get("token"):
                msg["token"] = preauth_token
            params = await self._parse_and_validate_first_message(msg)
            if params is None:
                return
            await self._stream_registered(params)
        except WebSocketPayloadTooLarge:
            self._transition(WsSessionState.ERROR, reason="message-too-large")
            self.state.inc_stat("requests_error")
            self.state.finish_request(self.request_id, "error", error="WebSocket 请求过大")
            with suppress(Exception):
                await self.websocket.send_json({"type": "error", "message": "WebSocket 请求内容过大", "request_id": self.request_id})
                await self.websocket.close(code=1009, reason="message too large")
        except WebSocketPayloadInvalid:
            self._transition(WsSessionState.ERROR, reason="invalid-json")
            self.state.inc_stat("requests_error")
            self.state.finish_request(self.request_id, "error", error="WebSocket JSON 无效")
            with suppress(Exception):
                await self.websocket.send_json({"type": "error", "message": "WebSocket 请求格式无效", "request_id": self.request_id})
                await self.websocket.close(code=1003, reason="invalid JSON")
        except asyncio.TimeoutError as exc:
            self._transition(WsSessionState.ERROR, reason="timeout")
            self.state.inc_stat("requests_error")
            self.state.finish_request(self.request_id, "timeout")
            with suppress(Exception):
                await self.websocket.send_json({"type": "error", **timeout_detail(exc, self.request_id)})
        except WebSocketDisconnect as exc:
            self._transition(WsSessionState.CANCELLING, reason="disconnect-before-payload")
            self.state.request_cancel(self.request_id)
            self.state.finish_request(self.request_id, "cancelled")
            logger.info("WebSocket 客户端在提交首个请求前断开连接", extra={"request_id": self.request_id, "code": exc.code})
        except Exception:
            self._transition(WsSessionState.ERROR, reason="exception")
            self.state.inc_stat("requests_error")
            self.state.finish_request(self.request_id, "error")
            logger.exception("WebSocket 流式合成失败", extra={"request_id": self.request_id})
            with suppress(Exception):
                await self.websocket.send_json({"type": "error", "message": "流式合成失败", "request_id": self.request_id})
        finally:
            if self.prompt_audio_path:
                delete_prompt_audio_path(self.prompt_audio_path)
            with suppress(Exception):
                await self.websocket.close()

    async def _handshake(self):
        timeout = min(15.0, max(1.0, float(self.cfg.request_timeout_seconds or 300.0)))
        try:
            return await asyncio.wait_for(self._receive_json_limited(), timeout=timeout)
        except TimeoutError as exc:
            raise HandshakeTimeout() from exc

    async def _stream_registered(self, params: StreamingRequest) -> None:
        with ExitStack() as resources:
            self._resources = resources
            resources.enter_context(self.state.reserve_request_id(self.request_id))
            try:
                if not await self._draining(getattr(params, "runtime_model_id", "") or params.model_id):
                    await self._stream(params)
            except asyncio.CancelledError:
                self.state.finish_request(self.request_id, "cancelled")
                raise
            finally:
                if self.producer_task is not None and not self.producer_task.done():
                    if self.prompt_audio_path:
                        resources.callback(delete_prompt_audio_path, self.prompt_audio_path)
                        self.prompt_audio_path = None
                    self.state.synthesis.draining.retain(self.producer_task, params, resources)

    async def _draining(self, runtime_id) -> bool:
        if not self.state.synthesis.draining.blocks(runtime_id):
            return False
        await self.websocket.send_json({"type": "error", "code": "worker_draining",
                                        "message": "上次合成仍在收尾，请稍后重试", "request_id": self.request_id})
        return True

    async def _parse_and_validate_first_message(self, msg: dict) -> StreamingRequest | None:
        token = msg.get("token", "")
        try:
            if not await verify_ws_key(self.cfg, self.websocket, token=token, report_origin_error=True):
                raise HTTPException(status_code=401, detail={
                    "code": "invalid_api_key", "message": "认证失败，请检查 API Key",
                })
        except HTTPException as exc:
            await self.websocket.send_json(websocket_error_frame_from_http(exc, request_id=self.request_id))
            return None
        self._transition(WsSessionState.AUTHENTICATED)
        if not self.cfg.stream_enabled:
            await self.websocket.send_json({"type": "error", "message": "流式合成未启用", "request_id": self.request_id})
            return None

        try:
            selection = self.state.model_manager.resolve_enabled_model(msg.get("model"))
            model = selection.canonical_id
            self.state.streaming.ensure_streaming_available(model)
            if await self._draining(selection.runtime_id):
                return None
            with command_scope(CommandScope(None, self.cancel_event.is_set)):
                target_engine = await run_in_threadpool(self.state.model_manager.get_engine, model, load=False)
            if not await self._prepare_reference_audio(msg, model=model, target_engine=target_engine):
                return None
            return await run_in_threadpool(
                self._build_streaming_request, msg, model=selection.runtime_id, target_engine=target_engine,
            )
        except HTTPException as exc:
            await self.websocket.send_json(websocket_error_frame_from_http(exc, request_id=self.request_id))
            return None
        except OSError:
            logger.exception("WebSocket 参考音频或请求资源处理失败", extra={"request_id": self.request_id})
            await self.websocket.send_json({"type": "error", "message": "参考音频处理失败", "request_id": self.request_id})
            return None

    async def _prepare_reference_audio(self, msg: dict, *, model: str, target_engine) -> bool:
        """Prepare the session-owned temporary file before request validation.

        Assign the path before duration validation so run() cleans it on failure.
        """
        prompt_payload = msg.get("prompt_audio") if isinstance(msg.get("prompt_audio"), dict) else {}
        prompt_audio_data = (
            (prompt_payload or {}).get("data")
            or msg.get("prompt_audio_data")
            or msg.get("reference_audio_data")
        )
        if prompt_audio_data:
            if not capabilities_for(model, self.cfg).voice_clone_supported:
                await self.websocket.send_json({"type": "error", "message": "当前模型不支持参考音频克隆", "request_id": self.request_id})
                return False
            max_prompt_bytes = self.state.voice_profiles.upload_limit_bytes(model)
            self.prompt_audio_path, self.prompt_audio_id = save_prompt_audio_bytes(
                content=decode_prompt_audio_base64(str(prompt_audio_data), max_bytes=max_prompt_bytes),
                filename=str((prompt_payload or {}).get("filename") or msg.get("prompt_audio_filename") or "prompt.wav"),
                request_id=self.request_id,
                max_bytes=max_prompt_bytes,
            )
            if self.prompt_audio_path and self.state.voice_profiles.supports_profiles(model):
                await run_in_threadpool(self.state.voice_profiles.validate_reference, model, self.prompt_audio_path)

        return True

    def _build_streaming_request(self, msg: dict, *, model: str, target_engine) -> StreamingRequest:
        """Project WS aliases into the existing service request boundary."""
        voice = str(msg.get("voice") or "").strip()
        if not voice and not (self.prompt_audio_path and self.state.voice_profiles.supports_profiles(model)):
            # Legacy adapters can provide their own default. The request service
            # supplies the canonical model's configured default in other cases.
            voice = getattr(target_engine, "default_voice", "")
        fmt = msg.get("format", self.cfg.stream_format)
        binary = bool(msg.get("binary", False)) and self.cfg.stream_binary_enabled

        supplied = msg.get("engine_params") if isinstance(msg.get("engine_params"), dict) else {}
        text_normalization = msg.get("text_normalization")
        if text_normalization in {None, ""}:
            text_normalization = msg.get("tn_engine")
        return self.state.streaming.build_request(
            text=msg.get("text", ""), model_id=model, voice=voice,
            speed=msg.get("speed", self.cfg.default_speed), audio_format=fmt, binary=binary,
            prompt_audio_path=self.prompt_audio_path, prompt_audio_id=self.prompt_audio_id,
            prompt_text=str(msg.get("prompt_text") or "").strip(),
            engine_params=supplied, parameter_source=msg, text_normalization=text_normalization,
            request_id=self.request_id,
        )

    async def _stream(self, request: StreamingRequest) -> None:
        self.loop = asyncio.get_running_loop()
        self.state.inc_stat("requests_total")
        self.state.inc_stat("characters_total", len(request.text or ""))
        start = time.perf_counter()
        self._transition(WsSessionState.QUEUED, model=request.model_id)
        self.state.mark_request(
            self.request_id,
            "queued",
            voice=request.voice,
            format=request.audio_format,
            model=request.model_id,
            chars=len(request.text or ""),
            websocket=True,
            voice_clone=request.condition.is_reference_conditioned,
            prompt_audio_id=request.condition.prompt_audio_id,
            profile_revision=request.condition.revision,
            voice_condition=request.condition.as_dict(),
        )

        if self.state.is_cancelled(self.request_id):
            self._finish(start)
            return

        # Positive overrides retain the existing queue + first-audio budget.
        # With no override, admission and generation have separate limits.
        budget = self._first_audio_budget()
        deadline = time.monotonic() + budget
        queued_until = min(deadline, time.monotonic() + ADMISSION_SECONDS)
        self._first_audio_deadline = deadline
        semaphore = self.state.tts_semaphore
        slot_task = asyncio.create_task(semaphore.acquire())
        self.control_task = asyncio.create_task(self._control_listener())
        try:
            await self._wait_for_admission(slot_task, queued_until)
            if self.cancelled_by_client:
                slot_task.cancel()
                if self.cancel_notified and self.websocket.client_state != WebSocketState.DISCONNECTED:
                    await self._send_loop(binary=request.binary)
            else:
                if not self.state.is_cancelled(self.request_id):
                    if not self.cfg.request_timeout_seconds:
                        self._first_audio_deadline = time.monotonic() + budget
                    await self._run_producer(request)
        finally:
            slot_task.cancel()
            try:
                await self._cancel_background_tasks()
            finally:
                with suppress(asyncio.CancelledError):
                    if await slot_task:
                        self._release_slot(semaphore)

        self._finish(start)

    async def _wait_for_admission(self, slot_task, deadline):
        start = time.monotonic()
        next_notice = start + self._notice_interval
        while not self.cancelled_by_client:
            # A REST cancellation changes the registry without waking the socket.
            if self.state.is_cancelled(self.request_id):
                await self._mark_client_cancelled()
                return
            now = time.monotonic()
            if now >= deadline:
                raise AdmissionTimeout()
            if slot_task.done():
                await slot_task
                return
            if now >= next_notice:
                if not await self._send_waiting_notice(elapsed=now - start, stage="queued"):
                    return
                next_notice = time.monotonic() + self._notice_interval
                continue
            waiting = [slot_task]
            if not self.control_task.done():
                waiting.append(self.control_task)
            await asyncio.wait(waiting, timeout=min(0.2, deadline - now, next_notice - now),
                               return_when=asyncio.FIRST_COMPLETED)

    async def _run_producer(self, request):
        self._transition(WsSessionState.RUNNING, model=request.model_id)
        self.state.mark_request(self.request_id, "running")
        self._stream_scope = CommandScope(self._first_audio_deadline, self._is_stream_cancelled)
        if request.condition.is_reference_conditioned:
            self._stream_scope.reference_model = request.model_id
        with command_scope(self._stream_scope):
            self.producer_task = asyncio.create_task(asyncio.to_thread(self._producer, request))
        await self._send_loop(binary=request.binary)

    def _release_slot(self, semaphore):
        if self._resources is not None and self.producer_task is not None and not self.producer_task.done():
            self._resources.callback(semaphore.release)
        else:
            semaphore.release()
