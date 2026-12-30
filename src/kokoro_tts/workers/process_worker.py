"""可杀死的模型运行时 worker 进程。

API 进程负责路由、持久化配置档案元数据和配置。重量级推理运行时在
生成的子进程中构建，空闲/模型释放时操作系统可可靠回收 CPU RSS 和 GPU 内存。
"""

from __future__ import annotations

from contextlib import contextmanager, suppress
import inspect
import multiprocessing as mp
import queue
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Iterator

from ..contracts.errors import (
    ENGINE_ERROR_CODES,
    WORKER_FAILURE_ENVELOPE_VERSION,
    EngineError,
    OfflineAssetError,
    WorkerFailureEnvelope,
)
from ..synthesis_log import WorkerProgress
from .phase_timings import phase_span
from .spec import EngineWorkerSpec, create_worker_engine
from .watchdog import FIRST_AUDIO_SECONDS, CommandProgress, child_reporter, idle_seconds, reporting
from ..resources.cpu_budget import configure_child_pools
from .ownership import (
    CommandScope, OfflineCommandCancelled, RenderReply, ReportingQueue, admitted, command_scope, current_scope,
)


@dataclass(frozen=True)
class WorkerResult:
    request_id: str
    kind: str
    payload: object


class EngineProcessTimeoutError(TimeoutError):
    """模型 worker 在请求截止时间前停止产生结果。"""

    code = "worker_timeout"


def _protocol_error(engine_id: str, detail: str) -> EngineError:
    return EngineError(
        code="worker_protocol_failed",
        message=f"{engine_id} worker 协议错误：{detail}",
    )


def _worker_result_from_raw(raw: object, *, engine_id: str) -> WorkerResult:
    try:
        result = raw if isinstance(raw, WorkerResult) else WorkerResult(*raw)
    except (TypeError, ValueError) as exc:
        raise _protocol_error(engine_id, "响应格式非法") from exc
    if not isinstance(result.request_id, str) or not isinstance(result.kind, str):
        raise _protocol_error(engine_id, "响应标识或类型非法")
    return result


def _engine_error_from_payload(
    payload: object,
    *,
    engine_id: str,
    legacy_code: str,
) -> EngineError:
    if isinstance(payload, WorkerFailureEnvelope):
        if payload.version != WORKER_FAILURE_ENVELOPE_VERSION:
            return _protocol_error(engine_id, f"未知错误协议版本：{payload.version}")
        if payload.code not in ENGINE_ERROR_CODES:
            return _protocol_error(engine_id, f"未知错误码：{payload.code}")
        if not isinstance(payload.message, str):
            return _protocol_error(engine_id, "错误消息类型非法")
        return EngineError(code=payload.code, message=payload.message)
    if isinstance(payload, str):
        return EngineError(code=legacy_code, message=payload)
    return _protocol_error(engine_id, f"错误载荷类型非法：{type(payload).__name__}")


def _child_failure(code: str, exc: BaseException) -> WorkerFailureEnvelope:
    return WorkerFailureEnvelope(
        version=WORKER_FAILURE_ENVELOPE_VERSION,
        code=exc.code if isinstance(exc, OfflineAssetError) else code,
        message=f"{type(exc).__name__}: {exc}",
    )


def _initial_worker_failure_code(engine: object | None) -> str:
    """Classify lazy construction separately from commands on an owned engine."""

    if engine is None:
        return "engine_load_failed"
    return "engine_runtime_failed"


class EngineProcessClient:
    """为推理运行时懒启动的单次执行子进程。"""

    def __init__(self, *, config, spec: EngineWorkerSpec, logger=None):
        if not isinstance(spec, EngineWorkerSpec):
            raise TypeError("EngineProcessClient requires an EngineWorkerSpec")
        self.config = config
        self.spec = spec
        self.engine_id = spec.engine_id
        self.requested_provider = spec.requested_provider
        self.logger = logger
        self._ctx = mp.get_context("spawn")
        self._command_queue = None
        self._result_queue = None
        self._process: mp.Process | None = None
        self._lifecycle_lock = threading.RLock()
        # 已加载的运行时是有意设计为单次执行的。序列化所有队列
        # 消费者可防止同时的 HTTP/WebSocket 调用者互相抢消息
        # 导致伪超时。
        self._request_lock = threading.RLock()
        self._loaded = False
        self._last_metadata: dict = {}
        self._unhealthy = False
        self._last_exit_reason = ""
        # 共享内存中的取消代次：主进程写入要取消的流式请求代次，
        # 子进程只取消匹配代次，避免旧请求的延迟取消误伤新请求。
        self._cancel_flag = None
        self._stream_generation = 0

    @property
    def alive(self) -> bool:
        process = self._process
        return bool(process is not None and process.is_alive())

    @property
    def pid(self) -> int | None:
        return self._process.pid if self.alive and self._process is not None else None

    @property
    def is_loaded(self) -> bool:
        return bool(self.alive and self._loaded)

    @property
    def last_metadata(self) -> dict:
        return dict(self._last_metadata)

    @property
    def is_healthy(self) -> bool:
        """空闲 worker 是健康的；崩溃的已加载 worker 不健康。"""

        process = self._process
        if self._unhealthy:
            return False
        if self._loaded and process is not None and not process.is_alive():
            return False
        return True

    @property
    def last_exit_reason(self) -> str:
        return self._last_exit_reason

    def soft_cancel(self) -> None:
        """通知当前流式请求在安全检查点停止，不杀进程。"""
        self._soft_cancel_worker(int(getattr(self, "_stream_generation", 0) or 0))

    def _soft_cancel_worker(self, generation: int | None = None) -> None:
        """通知子进程停止指定代次的流式合成。"""
        token = int(generation or 0)
        flag = self._cancel_flag
        if token <= 0 or flag is None:
            return
        try:
            lock = flag.get_lock()
            # A terminated child can leave its process-shared lock acquired.
            # A racing cancellation must also let go of that generation.
            if lock.acquire(timeout=0.05):
                try:
                    flag.get_obj().value = token
                finally:
                    lock.release()
        except Exception:
            if self.logger:
                self.logger.debug("设置 cancel_flag 失败", exc_info=True)

    def start(self) -> None:
        with self._lifecycle_lock:
            if self.alive:
                if self._unhealthy:
                    raise EngineError(code="worker_process_failed", message="Worker shutdown is incomplete")
                return
            # 被杀死的 worker 可能残留未消费的命令/结果。新队列
            # 让下次唤醒成为一次干净的运行时代次。
            self._command_queue = self._ctx.Queue()
            self._result_queue = self._ctx.Queue()
            self._loaded = False
            self._last_metadata = {}
            # A new process owns a new cancellation flag and semaphore,
            # just as it owns a fresh command and result queue.
            self._cancel_flag = self._ctx.Value("i", 0)
            self._process = self._ctx.Process(
                target=_worker_main,
                args=(self.config, self.spec,
                      self._command_queue, self._result_queue, self._cancel_flag),
                name=f"angevoice-{self.engine_id}-worker",
                daemon=True,
            )
            with phase_span(self.engine_id, "parent_spawn"):
                self._process.start()
            # Spawn has transferred its descriptors. Only the child produces
            # results: keeping the parent's writer open suppresses EOF when the
            # child exits partway through a frame, even with Queue.get(timeout).
            self._result_queue._writer.close()

    def close(self, *, kill: bool = False) -> None:
        # 强制释放/取消必须能够杀死卡住的推理，即使请求线程持有 _request_lock。
        # 优雅的空闲释放被序列化，以避免意外中断已接受的请求。
        if kill:
            with self._lifecycle_lock:
                self._close_locked(kill=True)
            return
        with self._request_lock, self._lifecycle_lock:
            self._close_locked(kill=False)

    def _close_locked(self, *, kill: bool) -> None:
        process = self._process
        self._last_metadata = {}
        if process is None:
            self._cancel_flag = None
            self._loaded = False
            self._discard_queues()
            return
        # CUDA 上下文（context）销毁可能需要额外时间；kill 模式给更长的宽限期。
        base_grace = float(getattr(self.config, "engine_process_kill_grace_seconds", 2.0) or 2.0)
        grace = max(base_grace, 5.0) if kill else base_grace
        shutdown_request_id = None
        forced = False
        if process.is_alive() and not kill:
            try:
                if self._command_queue is not None:
                    shutdown_request_id = uuid.uuid4().hex
                    self._command_queue.put_nowait((shutdown_request_id, "shutdown", {}))
            except Exception:
                shutdown_request_id = None
            process.join(timeout=grace)
        if process.is_alive():
            forced = True
            process.terminate()
            process.join(timeout=grace)
        if process.is_alive():
            forced = True
            process.kill()
            process.join(timeout=min(1.0, grace))
        if process.is_alive():
            # A signal is not an exit acknowledgement. Keep the process and
            # its queues owned for another close, never dispatch into it.
            self._unhealthy = True
            self._loaded = False
            self._last_exit_reason = "Worker shutdown is incomplete"
            raise EngineError(code="worker_process_failed", message=self._last_exit_reason)
        self._last_exit_reason = self._shutdown_exit_reason(
            process, shutdown_request_id=shutdown_request_id, forced=forced
        )
        self._process = None
        # A spawning child can still be opening the semaphore. Keep it alive
        # until the join, then discard the flag without touching its lock.
        self._cancel_flag = None
        self._loaded = False
        self._unhealthy = False
        self._discard_queues()

    def _shutdown_exit_reason(self, process, *, shutdown_request_id: str | None, forced: bool) -> str:
        """只保留可公开诊断的状态；子进程异常正文可能包含凭据。"""
        if forced:
            code = "worker_process_failed"
        elif shutdown_request_id is not None:
            code = self._shutdown_reply_code(shutdown_request_id)
        elif self._last_exit_reason:
            return self._last_exit_reason
        else:
            code = "" if process.exitcode in (0, None) else "worker_process_failed"
        if not code and process.exitcode in (0, None):
            return ""
        return f"worker 关闭失败（{code or 'worker_process_failed'}，退出码：{process.exitcode}）"

    def _shutdown_reply_code(self, request_id: str) -> str:
        """进程已退出后读取其回执；其他请求的残留消息不决定关闭结果。"""
        if self._result_queue is None:
            return "worker_protocol_failed"
        # Normally closed at spawn; idempotent for any partially started generation.
        with suppress(Exception):
            self._result_queue._writer.close()
        while True:
            try:
                raw = self._result_queue.get_nowait()
            except Exception:
                return "worker_protocol_failed"
            try:
                reply = _worker_result_from_raw(raw, engine_id=self.engine_id)
            except EngineError:
                continue
            if reply.request_id != request_id:
                continue
            if reply.kind == "error":
                return _engine_error_from_payload(
                    reply.payload, engine_id=self.engine_id, legacy_code="engine_runtime_failed"
                ).code
            if reply.kind == "result" and reply.payload == {"ok": True}:
                return ""
            return "worker_protocol_failed"

    def load(self, *, timeout: float) -> dict:
        scope = current_scope()
        reference = scope is not None and scope.reference_model == self.engine_id
        with phase_span(self.engine_id, "parent_load"):
            value = self.request("load", {"reference": True} if reference else {}, timeout=timeout)
        return dict(value) if isinstance(value, dict) else {}

    def _render_reply(self, result: WorkerResult) -> WorkerResult:
        """Only consume a matching reply, while its generation still owns the lock."""
        reply = result.payload
        if not isinstance(reply, RenderReply):
            return result
        metadata = reply.metadata
        self._last_metadata = {**self._last_metadata, **metadata,
                               "actual_provider": metadata.get("actual_provider"), "loaded": True}
        self._loaded = True
        self._unhealthy = False
        self._last_exit_reason = ""
        scope = current_scope()
        if scope is not None:
            scope.receipt.update(provider=metadata.get("actual_provider") or None,
                                 fallback=metadata.get("fallback"), provider_source="worker")
        return WorkerResult(result.request_id, result.kind, reply.value)

    def request(
        self, command: str, payload: dict | None = None, *, timeout: float,
        cancel_check: Callable[[], bool] | None = None,
    ) -> object:
        render = command in {"synthesize", "synthesize_array"}
        scope = current_scope()
        deadline = time.monotonic() + timeout if timeout or not render else None
        if scope is not None:
            if scope.deadline is not None:
                deadline = min(deadline, scope.deadline) if deadline is not None else scope.deadline
            # An accepted load may finish and stay hot when only its initiating
            # request was cancelled. Never dispatch synthesis after that cancellation.
            if command != "load":
                cancel_check = cancel_check or scope.cancelled
        with admitted(self._request_lock):
            if cancel_check is not None and cancel_check():
                raise OfflineCommandCancelled()
            if deadline is not None and time.monotonic() >= deadline:
                raise EngineProcessTimeoutError(f"{self.engine_id} worker 请求超时")
            return self._dispatch(command, payload or {}, deadline, cancel_check, render)

    def _dispatch(self, command, payload, deadline, cancel_check, render):
        options = {}
        if render and current_scope() is not None:
            self._stream_generation = getattr(self, "_stream_generation", 0) + 1
            payload = {**payload, "_cancel_generation": self._stream_generation}
        if render and hasattr(self, "config"):
            options["progress"] = CommandProgress(idle_seconds(self.config), deadline)
        if cancel_check is not None:
            options["cancel_check"] = cancel_check
        request_id = self._send(command, payload)
        timeout = deadline - time.monotonic() if deadline is not None else idle_seconds(self.config)
        with self._owned_process():
            result = self._wait_for(request_id, timeout=timeout, **options)
        return self._accept_response(command, result)

    @contextmanager
    def _owned_process(self):
        """A queued caller or a late timeout must never retire another command."""
        scope = current_scope()
        owner = getattr(self, "_process", None)
        if scope is None or owner is None:
            yield
            return

        def retire():
            with self._lifecycle_lock:
                if scope.retire_active is retire and self._process is owner:
                    self._close_locked(kill=True)

        scope.retire_active = retire
        try:
            yield
        finally:
            with self._lifecycle_lock:
                scope.retire_active = None

    def _accept_response(self, command: str, result: WorkerResult) -> object:
        if result.kind == "error":
            legacy_code = "engine_load_failed" if command == "load" else "engine_runtime_failed"
            raise _engine_error_from_payload(
                result.payload,
                engine_id=self.engine_id,
                legacy_code=legacy_code,
            )
        if result.kind != "result":
            raise _protocol_error(self.engine_id, f"未知消息类型：{result.kind}")
        if command in {"load", "metadata"} and isinstance(result.payload, dict):
            self._last_metadata = dict(result.payload)
            self._loaded = bool(self._last_metadata.get("loaded", command == "load"))
            if self._loaded:
                self._unhealthy = False
                self._last_exit_reason = ""
        return self._render_reply(result).payload

    def stream(
        self,
        payload: dict,
        *,
        timeout: float,
        cancel_check: Callable[[], bool] | None = None,
        terminate_on_cancel: bool = False,
    ) -> Iterator[dict]:
        with admitted(self._request_lock):
            if current_scope() is not None and self._stream_cancelled(cancel_check):
                return
            self._stream_generation = int(getattr(self, "_stream_generation", 0) or 0) + 1
            stream_generation = int(self._stream_generation)
            stream_payload = dict(payload or {})
            stream_payload["_cancel_generation"] = stream_generation
            if not terminate_on_cancel:
                request_id = self._send("synthesize_stream", stream_payload)
                with self._owned_process():
                    yield from self._receive_stream(request_id, stream_generation, timeout, cancel_check, False)
                return

            yield from self._exclusive_stream(stream_payload, stream_generation, timeout, cancel_check)

    def _exclusive_stream(self, payload, generation, timeout, cancel_check):
        """Hold the request lock until the native command ends or its worker exits."""
        with self._lifecycle_lock:
            request_id = self._send("synthesize_stream", payload)
            owner = self._process
        audio_seen = finished = cancelled = False
        try:
            with self._owned_process():
                for event in self._receive_stream(request_id, generation, timeout, cancel_check, True):
                    if event.get("type") == "cancelled":
                        cancelled = True
                        break
                    if event.get("type") == "audio":
                        audio_seen = True
                    yield event
                finished = True
        except GeneratorExit:
            # A consumer can stop between frames, before the next cancel poll.
            cancelled = self._stream_cancelled(cancel_check)
            raise
        finally:
            if cancelled:
                retire = not self._drain_cancelled_stream(request_id, generation, owner, timeout)
            else:
                # Failed attempts can fall back only after retiring their process.
                retire = not finished or not audio_seen
            if retire:
                with self._lifecycle_lock:
                    if self._process is owner and self._stream_generation == generation:
                        self._close_locked(kill=True)
        if cancelled:
            yield {"type": "cancelled"}

    @staticmethod
    def _stream_drain_deadline(budget):
        deadline = time.monotonic() + budget
        scope = current_scope()
        if scope is not None:
            scope.draining_until = deadline
        return deadline

    def _drain_cancelled_stream(self, request_id, generation, owner, timeout) -> bool:
        """Only IPC completion (not a final audio frame) releases this generation."""
        _, budget = self._stream_timeouts(timeout)
        deadline = self._stream_drain_deadline(budget)
        try:
            with self._lifecycle_lock:
                if self._process is not owner or self._stream_generation != generation:
                    return True
                self._soft_cancel_worker(generation)
                # Keep forced shutdown possible during the wait and never
                # consume a replacement's queue or publish cancelled metadata.
                replies = self._require_result_queue()
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    raw = replies.get(timeout=min(0.2, remaining))
                except queue.Empty:
                    continue
                result = _worker_result_from_raw(raw, engine_id=self.engine_id)
                if result.request_id == request_id and result.kind != "event":
                    return result.kind == "done"
        except Exception:
            if self.logger:
                self.logger.warning("%s cancelled stream drain failed", self.engine_id, exc_info=True)
        return False

    def _stream_cancelled(self, cancel_check):
        try:
            return cancel_check is not None and cancel_check()
        except Exception:
            if self.logger:
                self.logger.debug("%s worker cancel_check 失败", self.engine_id, exc_info=True)
            return False

    def _poll_stream(self, request_id, remaining):
        self._raise_if_worker_exited()
        try:
            raw = self._get_result(timeout=min(0.2, remaining))
        except queue.Empty:
            return None
        result = _worker_result_from_raw(raw, engine_id=self.engine_id)
        if result.request_id == request_id:
            return self._render_reply(result)
        if self.logger:
            self.logger.debug("%s worker: 丢弃过期流式消息 %s", self.engine_id, result.request_id)
        return None

    def _check_stream_end(self, result):
        if result.kind == "done":
            return
        if result.kind == "error":
            raise _engine_error_from_payload(
                result.payload, engine_id=self.engine_id, legacy_code="engine_runtime_failed",
            )
        raise _protocol_error(self.engine_id, f"未知流式消息类型：{result.kind}")

    def _stream_timeouts(self, timeout):
        configured_idle = float(getattr(self.config, "engine_process_stream_idle_timeout_seconds", 120.0) or 120.0)
        idle_timeout = max(5.0, configured_idle)
        drain_timeout = max(0.1, float(getattr(self.config, "engine_process_stream_drain_seconds", 30.0) or 30.0))
        return idle_timeout, drain_timeout

    @staticmethod
    def _first_frame_deadline(idle_timeout, timeout):
        return time.monotonic() + max(idle_timeout, float(timeout) or FIRST_AUDIO_SECONDS)

    def _receive_stream(self, request_id, stream_generation, timeout, cancel_check, terminate_on_cancel):
        report = WorkerProgress(self.engine_id, streaming=True)
        idle_timeout, drain_timeout = self._stream_timeouts(timeout)
        queue_done_grace = min(5.0, max(0.5, drain_timeout))
        queue_done_hard_limit = idle_timeout
        deadline = self._first_frame_deadline(idle_timeout, timeout)
        drain_deadline: float | None = None
        completed = False
        try:
            while True:
                if self._stream_cancelled(cancel_check):
                    if terminate_on_cancel:
                        yield {"type": "cancelled"}
                        return
                    self._soft_cancel_worker(stream_generation)
                    if drain_deadline is None:
                        drain_deadline = self._stream_drain_deadline(drain_timeout)
                remaining = deadline - time.monotonic()
                if drain_deadline is not None:
                    # Draining a cancelled request must not unload the model.
                    remaining = min(remaining, drain_deadline - time.monotonic())
                if remaining <= 0:
                    if drain_deadline is not None:
                        return
                    self._stream_timeout(terminate_on_cancel)
                result = self._poll_stream(request_id, remaining)
                audio = self._observe_frame(report, result, drain_deadline)
                if result is None:
                    continue
                if result.kind == "event":
                    if audio:
                        deadline = time.monotonic() + idle_timeout
                    if drain_deadline is None:
                        yield result.payload
                    continue
                completed = True
                self._check_stream_end(result)
                if drain_deadline is None:
                    yield from self._drain_stream_tail(
                        request_id, queue_done_grace=queue_done_grace, queue_done_hard_limit=queue_done_hard_limit,
                    )
                return
        finally:
            if not completed and not terminate_on_cancel:
                self._finish_abandoned_stream(request_id, stream_generation, drain_deadline, timeout)

    def _observe_frame(self, report, result, drain_deadline):
        audio = result is not None and result.kind == "event" and self._audio_progress(result.payload)
        if drain_deadline is None:
            report.poll(audio=audio)
        return audio

    def _stream_timeout(self, exclusive):
        if not exclusive:
            self.close(kill=True)
        raise EngineProcessTimeoutError(f"{self.engine_id} worker 流式输出空闲超时")

    def _finish_abandoned_stream(self, request_id, generation, drain_deadline, timeout):
        self._soft_cancel_worker(generation)
        owner = getattr(self, "_process", None)
        if current_scope() is None or owner is None:
            return
        if drain_deadline is None and self._drain_cancelled_stream(request_id, generation, owner, timeout):
            return
        with self._lifecycle_lock:
            if self._process is owner and self._stream_generation == generation:
                self._close_locked(kill=True)

    @staticmethod
    def _audio_progress(frame):
        return isinstance(frame, dict) and frame.get("type") == "audio" and bool(frame.get("data"))

    def _drain_stream_tail(
        self,
        request_id: str,
        *,
        queue_done_grace: float,
        queue_done_hard_limit: float,
    ) -> Iterator[dict]:
        tail_deadline = time.monotonic() + queue_done_grace
        tail_hard_deadline = time.monotonic() + queue_done_hard_limit
        while time.monotonic() < tail_deadline and time.monotonic() < tail_hard_deadline:
            tail_remaining = tail_deadline - time.monotonic()
            try:
                raw = self._get_result(timeout=min(0.05, max(0.001, tail_remaining)))
            except queue.Empty:
                break
            tail = _worker_result_from_raw(raw, engine_id=self.engine_id)
            if tail.request_id != request_id:
                if self.logger:
                    self.logger.debug(
                        "%s worker: 丢弃过期尾帧消息 %s",
                        self.engine_id, tail.request_id,
                    )
                continue
            if tail.kind == "event":
                yield self._render_reply(tail).payload
                if isinstance(tail.payload, dict) and str(tail.payload.get("type") or "") in {
                    "done",
                    "cancelled",
                    "error",
                    "segment_error",
                }:
                    return
                tail_deadline = min(time.monotonic() + queue_done_grace, tail_hard_deadline)
                continue
            if tail.kind == "error":
                raise _engine_error_from_payload(
                    tail.payload,
                    engine_id=self.engine_id,
                    legacy_code="engine_runtime_failed",
                )
            if tail.kind == "done":
                continue
            raise _protocol_error(self.engine_id, f"未知流式尾帧类型：{tail.kind}")

    def _send(self, command: str, payload: dict) -> str:
        self.start()
        request_id = uuid.uuid4().hex
        if self._command_queue is None:
            raise RuntimeError(f"{self.engine_id} worker 命令队列不可用")
        if command.startswith("synthesize") and getattr(self, "_process", None) is not None:
            scope = current_scope()
            payload = {**payload, "_report_runtime": True}
            if scope is not None:
                scope.check()
                payload["_dispatch_deadline"] = scope.deadline
        self._command_queue.put((request_id, command, payload))
        return request_id

    def _wait_for(
        self, request_id: str, *, timeout: float, cancel_check: Callable[[], bool] | None = None,
        progress: CommandProgress | None = None,
    ) -> WorkerResult:
        deadline = progress.window.expires if progress else time.monotonic() + float(timeout)
        report = WorkerProgress(self.engine_id, streaming=False) if progress else None
        cancelled = False
        while True:
            # Non-interruptible calls must drain under the original lock. Only a hard
            # deadline retires the process; ordinary cancellation just drops the result.
            if not cancelled:
                if report:
                    report.poll(sequence=progress.sequence)
                cancelled, deadline = self._offline_cancel(cancel_check, deadline)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close(kill=True)
                if cancelled:
                    raise OfflineCommandCancelled()
                raise EngineProcessTimeoutError(f"{self.engine_id} worker 请求超时")
            self._raise_if_worker_exited()
            try:
                raw = self._get_result(timeout=min(0.2, remaining))
            except queue.Empty:
                continue
            result = _worker_result_from_raw(raw, engine_id=self.engine_id)
            if result.request_id != request_id:
                continue
            if result.kind == "progress" and progress is not None:
                if not cancelled:
                    deadline = self._accept_progress(progress, result.payload)
                continue
            if cancelled:
                raise OfflineCommandCancelled()
            if time.monotonic() >= deadline:
                raise EngineProcessTimeoutError(f"{self.engine_id} worker 请求超时")
            return result

    def _offline_cancel(self, cancel_check, deadline):
        if cancel_check is None or not cancel_check():
            return False, deadline
        if current_scope() is not None:
            self._soft_cancel_worker(self._stream_generation)
            deadline = min(deadline, time.monotonic() + self._stream_timeouts(0)[1])
        return True, deadline

    def _accept_progress(self, progress, payload):
        try:
            progress.receive(payload)
        except TimeoutError as exc:
            self.close(kill=True)
            raise EngineProcessTimeoutError(f"{self.engine_id} worker 请求超时") from exc
        return progress.window.expires

    def _raise_if_worker_exited(self) -> None:
        if self._process is not None and not self._process.is_alive():
            code = self._process.exitcode
            was_loaded = self._loaded
            self._loaded = False
            if was_loaded:
                self._unhealthy = True
                self._last_exit_reason = f"worker 异常退出，退出码：{code}"
            raise EngineError(
                code="worker_process_failed",
                message=f"{self.engine_id} worker 异常退出，退出码：{code}",
            )

    def _get_result(self, *, timeout: float):
        result_queue = self._require_result_queue()
        try:
            return result_queue.get(timeout=timeout)
        except (EOFError, OSError):
            reason = "worker 回传结果时通道关闭"
            with self._lifecycle_lock:
                # A concurrent forced release may already have retired this
                # generation. Never close its replacement.
                if self._result_queue is result_queue:
                    was_loaded = self._loaded
                    self._close_locked(kill=True)
                    self._unhealthy = was_loaded
                    self._last_exit_reason = reason
            raise EngineError(code="worker_process_failed", message=f"{self.engine_id} {reason}") from None

    def _require_result_queue(self):
        if self._result_queue is None:
            raise RuntimeError(f"{self.engine_id} worker 结果队列不可用")
        return self._result_queue

    def _discard_queues(self) -> None:
        # worker 已退出，残余消息没有消费者；中断写入可能留下不完整帧。
        # get_nowait 仍可能等待整帧，join_thread 也可能等待无消费者的刷新。
        for managed_queue in (self._command_queue, self._result_queue):
            if managed_queue is None:
                continue
            with suppress(Exception):
                managed_queue.cancel_join_thread()
            with suppress(Exception):
                managed_queue.close()

        self._command_queue = None
        self._result_queue = None


def _stream_accepts_cancel_check(method) -> bool:
    """判断子进程内真实引擎是否接受取消检查回调。"""
    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        return False
    if "cancel_check" in parameters:
        return True
    return any(item.kind == inspect.Parameter.VAR_KEYWORD for item in parameters.values())


@contextmanager
def _owned_child_stream(iterator):
    """子进程拥有流迭代器；清理完成后才允许发送传输结束消息。"""
    try:
        yield iterator
    finally:
        has_primary_error = sys.exc_info()[0] is not None
        close = getattr(iterator, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                # 保留生成/发送的原始异常；单独的清理失败交由 worker 错误通道报告。
                if not has_primary_error:
                    raise


def _run_child_stream_phase(current, payload, request_id, result_queue, cancel_flag) -> None:
    payload.pop("cancel_check", None)
    cancel_generation = int(payload.pop("_cancel_generation", 0) or 0)

    def worker_cancelled() -> bool:
        try:
            return bool(cancel_generation and int(cancel_flag.value) == cancel_generation)
        except Exception:
            return False

    def send_event(frame):
        if not worker_cancelled():
            result_queue.put((request_id, "event", frame))

    push = getattr(current, "synthesize_stream_push", None)
    try:
        with command_scope(CommandScope(None, worker_cancelled)):
            if callable(push):
                push(emit=send_event, cancel_check=worker_cancelled, **payload)
            else:
                _forward_child_stream(current, payload, request_id, result_queue, worker_cancelled)
        result_queue.put((request_id, "done", None))
    finally:
        if worker_cancelled():
            cancel_flag.value = 0


def _forward_child_stream(current, payload, request_id, result_queue, worker_cancelled):
    if _stream_accepts_cancel_check(current.synthesize_stream):
        payload["cancel_check"] = worker_cancelled
    saw_terminal_event = False
    audio_chunks = 0
    total_segments = None
    cancelled_by_generation = False
    with _owned_child_stream(current.synthesize_stream(**payload)) as iterator:
        for item in iterator:
            # 在每个 yield 的帧之间检查当前请求自己的取消代次。
            # 旧 WebSocket 的迟到取消不会命中新请求，避免正常长文本被误截断。
            if worker_cancelled():
                cancelled_by_generation = True
                break
            if isinstance(item, dict):
                item_type = str(item.get("type") or "")
                if item_type == "started":
                    total_segments = item.get("segments")
                audio_chunks += int(item_type == "audio")
                saw_terminal_event |= item_type in {"done", "cancelled", "error", "segment_error"}
            result_queue.put((request_id, "event", item))
    if not saw_terminal_event and not cancelled_by_generation and not worker_cancelled():
        result_queue.put((
            request_id,
            "event",
            {"type": "segment_error", "message": "流式合成提前结束，未收到语义终止帧"},
        ))
        done_payload = {"type": "done", "total_audio_chunks": audio_chunks}
        if total_segments is not None:
            done_payload["total_segments"] = total_segments
        result_queue.put((request_id, "event", done_payload))


def _admit_child_command(command, payload, cancel_flag) -> None:
    """Discard expired or cancelled work that waited behind a previous command."""
    deadline = payload.pop("_dispatch_deadline", None)
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("合成请求已过期")
    if command in {"synthesize", "synthesize_array"}:
        generation = payload.pop("_cancel_generation", None)
        if generation and generation == cancel_flag.value:
            raise OfflineCommandCancelled()


def _render_offline(engine, command, payload, request_id, queue, cancel_flag):
    generation = payload.get("_cancel_generation")

    def cancelled():
        return bool(generation and generation == cancel_flag.value)

    _admit_child_command(command, payload, cancel_flag)
    report = child_reporter(queue, request_id, cancelled)
    with reporting(report):
        value = getattr(engine, command)(**payload)
    queue.put((request_id, "result", value))


def _worker_main(config, spec: EngineWorkerSpec,
                 command_queue, result_queue, cancel_flag) -> None:
    engine_id = spec.engine_id
    with phase_span(engine_id, "child_pools"):
        configure_child_pools(config)
    engine = None

    def ensure_engine(*, reference: bool):
        nonlocal engine
        if engine is None:
            with phase_span(engine_id, "child_factory"):
                candidate = create_worker_engine(config, spec)
            try:
                # A reference-aware engine can avoid opening a throwaway preset session.
                load = getattr(candidate, "load_reference", candidate.load) if reference else candidate.load
                with phase_span(engine_id, "child_load"):
                    load()
            except BaseException:
                try:
                    candidate.unload()
                except BaseException:
                    pass
                raise
            engine = candidate
        return engine

    while True:
        request_id, command, payload = command_queue.get()
        # 取消信号按流式请求代次匹配。这里不清零共享值，
        # 避免旧请求还在执行时丢失取消；新请求使用新代次，
        # 不会被旧取消信号误伤。
        if command == "shutdown":
            try:
                if engine is not None:
                    engine.unload()
            except BaseException as exc:
                # 卸载失败不能确认成功；保留原异常，让进程退出状态仍反映失败。
                try:
                    result_queue.put((request_id, "error", _child_failure("engine_runtime_failed", exc)))
                except Exception:
                    # 结果队列失效时仍保留原始卸载异常。
                    pass
                raise
            result_queue.put((request_id, "result", {"ok": True}))
            return
        if command not in ("load", "metadata", "synthesize", "synthesize_array", "synthesize_stream", "get_voices"):
            result_queue.put((
                request_id,
                "error",
                WorkerFailureEnvelope(
                    version=WORKER_FAILURE_ENVELOPE_VERSION,
                    code="worker_protocol_failed",
                    message=f"未知 {engine_id} worker 命令：{command}",
                ),
            ))
            continue
        failure_code = _initial_worker_failure_code(engine)
        try:
            current = ensure_engine(reference=command == "load" and payload.get("reference") is True)
            failure_code = "engine_runtime_failed"
            queue_for_command = ReportingQueue(result_queue, current) if payload.pop("_report_runtime", False) else result_queue
            if command in {"synthesize", "synthesize_array"}:
                with phase_span(engine_id, "child_render"):
                    _render_offline(current, command, payload, request_id, queue_for_command, cancel_flag)
                continue
            _admit_child_command(command, payload, cancel_flag)
            if command in {"load", "metadata"}:
                result_queue.put((request_id, "result", current.metadata()))
            elif command == "synthesize_stream":
                _run_child_stream_phase(current, payload, request_id, queue_for_command, cancel_flag)
            elif command == "get_voices":
                result_queue.put((request_id, "result", current.get_voices()))

        except BaseException as exc:  # noqa: BLE001
            result_queue.put((request_id, "error", _child_failure(failure_code, exc)))
