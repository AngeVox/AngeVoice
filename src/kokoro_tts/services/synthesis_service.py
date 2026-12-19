"""统一的非流式合成编排服务。"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import ExitStack
from threading import Event
from typing import Any, TYPE_CHECKING

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from ..audio import encode_audio_segment
from ..audio_formats import transcode_wav_bytes
from ..contracts import SynthesisRequest, SynthesisResult
from ..engines.capabilities import capabilities_for
from ..validation import validate_model_speed
from ..workers.ownership import CommandScope, OfflineCommandCancelled, command_scope, current_scope
from ..workers.watchdog import (
    AdmissionTimeout, ProgressWindow, completed_unit, idle_seconds, load_seconds, reporting, request_deadline,
)
from .inference_ownership import DrainingOwners, admit, interrupt, observe
from .request_preparation import PreparedSynthesisRequest, RequestPreparation, adapter_kwargs, materialize_reference

if TYPE_CHECKING:
    from ..service_state import ServiceState

logger = logging.getLogger(__name__)


def _completion_metadata(
    request: SynthesisRequest, elapsed: float, size: int, cache_hit: bool | None,
) -> dict[str, Any]:
    """Allowlist diagnostics without copying prompts or recording data into history."""
    fields: dict[str, Any] = {"elapsed_seconds": round(elapsed, 3), "bytes": size}
    if cache_hit is not None:
        fields["cache_hit"] = cache_hit
    controls = request.engine_params
    if "omni_mode" in controls:
        fields["omni_mode"] = controls["omni_mode"]
        if controls.get("omni_background"):
            fields["background_requested"] = True
            fields["omni_snr_db"] = controls.get("omni_snr_db", 10)
    return fields


class SynthesisService:
    def __init__(self, state: "ServiceState"):
        self.state = state
        self.cfg = state.cfg
        self.draining = DrainingOwners(state.model_manager, getattr(state, "tts_capacity", 1))

    def build_request(
        self,
        *,
        text: str,
        voice: str,
        speed: float,
        response_format: str,
        model_id: str | None = None,
        response_encoding: str = "binary",
        prompt_audio_path: str | None = None,
        prompt_audio_id: str = "",
        prompt_text: str = "",
        engine_params: dict[str, Any] | None = None,
        parameter_source: Any | None = None,
        text_normalization: str | None = None,
        request_id: str = "",
        parent_request_id: str = "",
    ) -> SynthesisRequest:
        preparation = RequestPreparation(self.state, model_id, text_normalization, request_id)
        generation = preparation.generation(parameter_source, engine_params)
        clean_text = preparation.task_text(text, generation)
        clean_speed = validate_model_speed(preparation.model_id, speed)
        fmt = self.state.normalize_response_format(response_format)
        condition = preparation.resolve_condition(
            voice,
            prompt_audio_path=prompt_audio_path,
            prompt_audio_id=prompt_audio_id,
            prompt_text=prompt_text,
        )
        condition = preparation.prepare_condition(condition)
        return PreparedSynthesisRequest(
            text=clean_text,
            model_id=preparation.model_id,
            voice=condition.voice_id,
            speed=clean_speed,
            response_format=fmt,
            response_encoding=response_encoding,
            condition=condition,
            generation=generation,
            request_id=request_id,
            runtime_model_id=preparation.runtime_model_id,
            parent_request_id=parent_request_id,
        )

    def response_result(self, request: SynthesisRequest, *, cancel_check=None, deadline=None) -> SynthesisResult:
        def check():
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("合成请求已过期")
            if cancel_check is not None and cancel_check():
                raise HTTPException(status_code=499, detail="请求已取消")

        check()
        runtime_model_id = getattr(request, "runtime_model_id", "") or request.model_id
        prompt_key = self.state.prompt_audio_cache_id(request.model_id, request.condition.cache_audio_id)
        cache_params = request.engine_params
        cache_transcript = request.condition.prompt_text
        if (
            request.model_id == "ming-omni"
            and request.condition.is_reference_conditioned
            and cache_params.get("omni_mode") in {"speech_sound", "speech_music"}
        ):
            # These scenes use speaker identity only. Do not reuse pre-change audio or
            # give the ignored transcript a different cache entry.
            cache_params = {**cache_params, "_ming_reference_recipe": "speaker_only_v1"}
            cache_transcript = ""
        key = self.state.cache_key(
            runtime_model_id,
            request.text,
            request.voice,
            request.speed,
            request.response_format,
            prompt_key,
            cache_transcript,
            request.condition.revision,
            cache_params,
        )
        cached = self.state.cache_get(key)
        if cached is not None:
            return SynthesisResult(cached[0], cached[1], request.model_id, request.request_id, {"cache_hit": True})

        with self.state.model_manager.borrow(runtime_model_id) as engine, materialize_reference(request) as request:
            check()
            # Loading is complete; rendering now has its own idle clock.
            completed_unit()
            if request.condition.is_reference_conditioned and not capabilities_for(request.model_id, self.cfg).voice_clone_supported:
                raise HTTPException(status_code=400, detail="当前模型不支持参考音频克隆")
            if request.response_format == "pcm":
                kwargs = adapter_kwargs(engine.synthesize_array, request, cancel_check=cancel_check, deadline=deadline)
                wav = engine.synthesize_array(text=request.text, voice=request.voice, speed=request.speed, **kwargs)
                sample_rate = int(getattr(engine, "sample_rate", self.cfg.sample_rate))
                result = (encode_audio_segment(wav, "pcm_s16le", sample_rate), "audio/pcm")
            elif request.response_format in {"mp3", "ogg_opus", "m4a"}:
                kwargs = adapter_kwargs(engine.synthesize, request, cancel_check=cancel_check, deadline=deadline)
                wav_bytes = engine.synthesize(text=request.text, voice=request.voice, speed=request.speed, **kwargs)
                result = transcode_wav_bytes(wav_bytes, self.cfg, request.response_format)
            else:
                kwargs = adapter_kwargs(engine.synthesize, request, cancel_check=cancel_check, deadline=deadline)
                result = (engine.synthesize(text=request.text, voice=request.voice, speed=request.speed, **kwargs), "audio/wav")
        check()
        scope = current_scope()
        if scope is None:
            self.state.cache_set(key, result, text=request.text)
        else:
            scope.pending_cache_key = key
        return SynthesisResult(result[0], result[1], request.model_id, request.request_id, {"cache_hit": False})

    def response_bytes(self, request: SynthesisRequest) -> tuple[bytes, str]:
        scope = current_scope()
        result = self.response_result(
            request, cancel_check=scope.cancelled if scope else None, deadline=scope.deadline if scope else None,
        )
        if scope is not None:
            scope.cache_hit = result.metadata.get("cache_hit")
        return result.as_response_tuple()

    def _is_cancelled(self, request: SynthesisRequest) -> bool:
        parent_id = getattr(request, "parent_request_id", "")
        return self.state.is_cancelled(request.request_id) or bool(parent_id and self.state.is_cancelled(parent_id))

    async def _run_owned(self, request, deadline, resources):
        stopping = Event()
        window = ProgressWindow(idle_seconds(self.cfg), deadline, initial=load_seconds(self.cfg))
        scope = CommandScope(deadline, lambda: stopping.is_set() or self._is_cancelled(request),
                             getattr(request, "worker_receipt", {}), progress=window)
        if request.condition.is_reference_conditioned:
            scope.reference_model = request.model_id
        scope.receipt.clear()
        with command_scope(scope), reporting(scope.checkpoint):
            task = asyncio.create_task(run_in_threadpool(self.response_bytes, request))
        try:
            result = await observe(task, scope)
            scope.check()
            return result, scope.pending_cache_key, scope.cache_hit
        except (asyncio.CancelledError, OfflineCommandCancelled, TimeoutError) as exc:
            stopping.set()
            total_expired = deadline is not None and time.monotonic() >= deadline
            try:
                if isinstance(exc, TimeoutError) and not task.done():
                    await interrupt(scope, task, self.cfg)
            finally:
                self.draining.retain(task, request, resources)
            if total_expired and isinstance(exc, TimeoutError) and not isinstance(exc, AdmissionTimeout):
                raise TimeoutError("合成请求已过期") from exc
            raise

    async def response_threaded(self, request: SynthesisRequest) -> tuple[bytes, str]:
        with ExitStack() as resources:
            resources.enter_context(self.state.reserve_request_id(request.request_id))
            return await self._response_threaded(request, resources)

    def _check_available(self, request):
        if self.draining.blocks(getattr(request, "runtime_model_id", "") or request.model_id):
            raise HTTPException(
                status_code=503, headers={"X-Request-ID": request.request_id},
                detail={"code": "worker_draining", "message": "上次合成仍在收尾，请稍后重试",
                        "request_id": request.request_id},
            )

    async def _acquire_and_render(self, request, deadline, resources):
        self._check_available(request)
        slot = await admit(self.state.tts_semaphore, deadline, resources, lambda: self._is_cancelled(request))
        self._check_available(request)
        if self._is_cancelled(request):
            raise OfflineCommandCancelled()
        self.state.mark_request(request.request_id, "running")
        result = await self._run_owned(request, deadline, resources)
        slot.close()
        return result

    async def _response_threaded(self, request: SynthesisRequest, resources) -> tuple[bytes, str]:
        deadline = request_deadline(self.cfg)
        published = False
        start = time.perf_counter()
        self.state.inc_stat("requests_total")
        self.state.inc_stat("characters_total", len(request.text or ""))
        self.state.mark_request(
            request.request_id,
            "queued",
            voice=request.voice,
            format=request.response_format,
            model=request.model_id,
            chars=len(request.text or ""),
            voice_clone=request.condition.is_reference_conditioned,
            voice_condition=request.condition.as_dict(),
        )
        try:
            try:
                result, cache_key, cache_hit = await self._acquire_and_render(request, deadline, resources)
            except OfflineCommandCancelled as exc:
                raise HTTPException(status_code=499, detail="请求已取消") from exc
            self.state.commit_synthesis(request.request_id, parent_id=getattr(request, "parent_request_id", ""),
                                        deadline=deadline)
            published = True
            if cache_key is not None:
                self.state.cache_set(cache_key, result, text=request.text)
            elapsed = time.perf_counter() - start
            done_extra = _completion_metadata(request, elapsed, len(result[0]), cache_hit)
            if self.cfg.save_outputs:
                try:
                    saved_path = await run_in_threadpool(
                        self.state.save_generated_output,
                        request_id=request.request_id,
                        audio_bytes=result[0],
                        response_format=request.response_format,
                        media_type=result[1],
                        model_id=request.model_id,
                        voice=request.voice,
                    )
                    if saved_path is not None:
                        done_extra["output_path"] = str(saved_path)
                except OSError as exc:
                    self.state.inc_stat("outputs_save_errors_total")
                    done_extra["output_save_failed"] = True
                    logger.warning("合成音频保存失败：%s", type(exc).__name__, extra={"request_id": request.request_id})
            self.state.inc_stat("requests_ok")
            self.state.inc_stat("audio_bytes_total", len(result[0]))
            self.state.inc_stat("synthesis_seconds_total", elapsed)
            self.state.latency_tracker.record(elapsed)
            self.state.finish_request(request.request_id, "done", **done_extra)
            return result
        except asyncio.CancelledError:
            self.state.finish_request(request.request_id, "done" if published else "cancelled")
            raise
        except HTTPException as exc:
            self.state.inc_stat("requests_error")
            status = "cancelled" if exc.status_code == 499 else "error"
            self.state.finish_request(request.request_id, status, error=str(exc.detail), status_code=exc.status_code)
            raise
        except Exception as exc:
            self.state.inc_stat("requests_error")
            status = "timeout" if isinstance(exc, asyncio.TimeoutError) else "error"
            # The worker holds the command lock and owns recovery for its own deadline.
            self.state.finish_request(request.request_id, status, error=type(exc).__name__)
            raise
