"""统一的模型无关流式合成服务。"""

from __future__ import annotations

import logging
from typing import Any, Callable, Iterator, TYPE_CHECKING

from fastapi import HTTPException

from ..contracts import CancellationContext, StreamingRequest, StreamingResult
from ..engines.capabilities import capabilities_for
from ..validation import validate_model_speed
from ..workers.ownership import current_scope
from .request_preparation import PreparedStreamingRequest, RequestPreparation, adapter_kwargs, materialize_reference

if TYPE_CHECKING:
    from ..service_state import ServiceState

logger = logging.getLogger(__name__)


def _close_stream_iterator(iterator, *, request_id: str, model_id: str) -> None:
    close_iterator = getattr(iterator, "close", None)
    if not callable(close_iterator):
        return
    try:
        close_iterator()
    except Exception:
        logger.warning(
            "关闭流式引擎迭代器失败",
            exc_info=True,
            extra={"request_id": request_id, "model_id": model_id},
        )


class StreamingService:
    def __init__(self, state: "ServiceState"):
        self.state = state
        self.cfg = state.cfg

    def ensure_streaming_available(self, model_id: str) -> None:
        if capabilities_for(model_id, self.cfg).stream_mode == "non_streaming":
            raise HTTPException(status_code=400, detail="当前模型仅支持整段合成，请使用 /api/tts")

    def build_request(
        self,
        *,
        text: str,
        model_id: str | None,
        voice: str,
        speed: float,
        audio_format: str,
        binary: bool,
        prompt_audio_path: str | None = None,
        prompt_audio_id: str = "",
        prompt_text: str = "",
        engine_params: dict[str, Any] | None = None,
        parameter_source: Any | None = None,
        text_normalization: str | None = None,
        request_id: str = "",
    ) -> StreamingRequest:
        preparation = RequestPreparation(self.state, model_id, text_normalization, request_id)
        self.ensure_streaming_available(preparation.model_id)
        condition = preparation.resolve_condition(
            voice,
            prompt_audio_path=prompt_audio_path,
            prompt_audio_id=prompt_audio_id,
            prompt_text=prompt_text,
        )
        generation = preparation.generation(parameter_source, engine_params)
        clean_text = preparation.task_text(text, generation, streaming=True)
        condition = preparation.prepare_condition(condition)
        return PreparedStreamingRequest(
            text=clean_text,
            model_id=preparation.model_id,
            voice=condition.voice_id,
            speed=validate_model_speed(preparation.model_id, speed),
            audio_format=str(audio_format or self.cfg.stream_format),
            binary=bool(binary),
            condition=condition,
            generation=generation,
            request_id=request_id,
            runtime_model_id=preparation.runtime_model_id,
        )

    def iter_frames(self, request: StreamingRequest, *, cancel_check: Callable[[], bool] | None = None) -> Iterator[dict[str, Any]]:
        cancellation = CancellationContext(request.request_id, cancel_check)
        runtime_model_id = getattr(request, "runtime_model_id", "") or request.model_id
        with self.state.model_manager.borrow(runtime_model_id) as engine, materialize_reference(request) as request:
            kwargs = adapter_kwargs(
                engine.synthesize_stream, request, cancel_check=cancellation.cancelled if cancel_check is not None else None
            )
            saw_terminal_frame = False
            engine_iterator = iter(
                engine.synthesize_stream(request.text, request.voice, request.speed, request.audio_format, **kwargs)
            )
            try:
                for chunk in engine_iterator:
                    if cancellation.cancelled():
                        # 取消后关闭底层生成器，由进程隔离 worker 设置软取消标志；
                        # 新请求不需要等待旧长文本完整跑完。
                        break
                    if isinstance(chunk, dict):
                        event_type = str(chunk.get("type") or "")
                        if event_type in {"done", "cancelled", "error", "segment_error"}:
                            saw_terminal_frame = True
                        scope = current_scope()
                        if event_type == "done" and scope is not None and scope.receipt:
                            chunk = {**chunk, "worker_runtime": dict(scope.receipt)}
                        yield StreamingResult.from_frame(
                            chunk,
                            model_id=request.model_id,
                            request_id=request.request_id,
                        ).as_frame()
                    else:
                        yield chunk
            finally:
                _close_stream_iterator(
                    engine_iterator,
                    request_id=request.request_id,
                    model_id=request.model_id,
                )
            if not saw_terminal_frame and cancellation.cancelled():
                logger.info("流式合成在取消状态下结束，补发取消终止帧", extra={"request_id": request.request_id})
                yield StreamingResult.from_frame(
                    {"type": "cancelled"},
                    model_id=request.model_id,
                    request_id=request.request_id,
                ).as_frame()
            elif not saw_terminal_frame:
                yield StreamingResult.from_frame(
                    {
                        "type": "segment_error",
                        "message": "流式合成提前结束，未收到完成帧；本次部分音频已丢弃",
                    },
                    model_id=request.model_id,
                    request_id=request.request_id,
                ).as_frame()
