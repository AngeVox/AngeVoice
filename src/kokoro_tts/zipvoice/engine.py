"""ZipVoice adapter with optional killable worker isolation and safe CPU fallback."""

from __future__ import annotations

import logging
import threading
from io import BytesIO
from typing import Any, Callable

from ..engines.base import EngineCapabilities, ProviderStatus
from ..engines.capabilities import capabilities_for
from ..engines.segmented_stream import iter_segmented_clone
from ..validation import prepare_text_for_synthesis, websocket_error_frame_from_http
from fastapi import HTTPException
from ..workers import EngineProcessClient, EngineWorkerSpec
from ..workers.ownership import OfflineCommandCancelled
from ..contracts.errors import OfflineAssetError
from .assets import ZipVoiceAssetManager
from .profiles import ZipVoiceProfileStore

logger = logging.getLogger(__name__)


def _create_zipvoice_worker_engine(config: object, requested_provider: str | None) -> "ZipVoiceEngine":
    """Build the concrete ZipVoice runtime inside an isolated worker."""

    return ZipVoiceEngine(
        config,
        requested_provider=requested_provider,
        process_isolation=False,
    )


class ZipVoiceEngine:
    public_id = "zipvoice"

    def __init__(self, cfg, *, profile_store=None, requested_provider: str | None = None, process_isolation: bool | None = None):
        self.cfg = cfg
        self.requested_provider = str(requested_provider or getattr(cfg, "zipvoice_execution_provider", "cpu") or "cpu").strip().lower()
        configured = bool(getattr(cfg, "zipvoice_process_isolation_enabled", False))
        self._process_isolated = configured if process_isolation is None else bool(process_isolation)
        self.profiles = profile_store or ZipVoiceProfileStore(cfg)
        self.assets = ZipVoiceAssetManager(cfg)
        self._worker = (
            EngineProcessClient(
                config=cfg,
                spec=EngineWorkerSpec(
                    engine_id="zipvoice",
                    factory=_create_zipvoice_worker_engine,
                    requested_provider=self.requested_provider,
                ),
                logger=logger,
            )
            if self._process_isolated
            else None
        )
        self._cpu_runtime = None
        self._cuda_runtime = None
        self.runtime = None
        if not self._process_isolated:
            self._init_local_runtime()
        self._unhealthy = False
        self._actual_provider: str | None = None
        self._fallback = False
        self._fallback_reason = ""
        self._state_lock = threading.RLock()

    def _init_local_runtime(self) -> None:
        from .runtime_cpu_onnx import ZipVoiceOnnxCpuRuntime
        self._cpu_runtime = ZipVoiceOnnxCpuRuntime(self.cfg)
        if self.requested_provider == "cuda":
            from .runtime_cuda_torch import ZipVoiceTorchCudaRuntime
            self._cuda_runtime = ZipVoiceTorchCudaRuntime(self.cfg)
        self.runtime = self._cuda_runtime or self._cpu_runtime
        self.assets = self.runtime.assets

    @property
    def public_name(self) -> str:
        return "ZipVoice"

    @property
    def backend(self) -> str:
        return "zipvoice-distill-pytorch-cuda" if self.requested_provider == "cuda" else "zipvoice-distill-onnx-int8"

    @property
    def is_loaded(self) -> bool:
        if self._worker is not None:
            return self._worker.is_loaded
        return bool(self.runtime and self.runtime.loaded)

    @property
    def owns_process(self) -> bool:
        return bool(self._worker is not None and self._worker.alive)

    @property
    def is_healthy(self) -> bool:
        if self._worker is not None:
            return bool(self._worker.is_healthy and not self._unhealthy)
        return not self._unhealthy

    @property
    def sample_rate(self) -> int:
        if self.runtime is not None:
            return int(self.runtime.sample_rate or 24000)
        return 24000

    @property
    def channels(self) -> int:
        return 1

    @property
    def default_voice(self) -> str:
        profiles = self.get_voices()
        return profiles[0] if profiles else ""

    def get_voices(self) -> list[str]:
        return [item["voice_id"] for item in self.profiles.list()]

    def load(self):
        with self._state_lock:
            if self._worker is not None:
                try:
                    metadata = self._worker.load(timeout=float(getattr(self.cfg, "model_switch_timeout_seconds", 300.0)))
                    self._actual_provider = str(metadata.get("actual_provider") or "") or None
                    self._fallback = bool(metadata.get("fallback", False))
                    self._fallback_reason = str(metadata.get("fallback_reason") or "")
                    self._unhealthy = False
                except Exception:
                    self._unhealthy = True
                    self._worker.close(kill=True)
                    raise
                return self
            try:
                if self.requested_provider == "cuda" and self._cuda_runtime is not None:
                    try:
                        self._cuda_runtime.load()
                        self.runtime = self._cuda_runtime
                        self.assets = self.runtime.assets
                        self._actual_provider = "cuda_pytorch"
                        self._fallback = False
                        self._fallback_reason = ""
                    except Exception as exc:
                        if not bool(getattr(self.cfg, "zipvoice_auto_fallback_cpu", True)):
                            raise
                        # Do not retry shared offline failures. A CUDA-only gap can still use CPU.
                        if isinstance(exc, OfflineAssetError) and self._cpu_runtime.assets.status().get("reason") == exc.code:
                            raise
                        try:
                            self._cuda_runtime.unload()
                        except Exception:
                            logger.debug("Failed to release partial ZipVoice CUDA runtime before fallback", exc_info=True)
                        logger.warning("ZipVoice CUDA unavailable; falling back to ONNX INT8 CPU: %s", exc)
                        self._cpu_runtime.load()
                        self.runtime = self._cpu_runtime
                        self.assets = self.runtime.assets
                        self._actual_provider = "cpu_onnx_int8"
                        self._fallback = True
                        self._fallback_reason = f"CUDA runtime unavailable: {exc}"
                else:
                    self._cpu_runtime.load()
                    self.runtime = self._cpu_runtime
                    self.assets = self.runtime.assets
                    self._actual_provider = "cpu_onnx_int8"
                    self._fallback = False
                    self._fallback_reason = ""
                self._unhealthy = False
            except Exception:
                self._unhealthy = True
                raise
            return self

    def unload(self, *args, **kwargs) -> None:
        with self._state_lock:
            if self._worker is not None:
                self._worker.close(kill=bool(kwargs.get("force", False)))
                return
            if self._cuda_runtime is not None:
                self._cuda_runtime.unload()
            if self._cpu_runtime is not None:
                self._cpu_runtime.unload()

    def soft_cancel(self) -> None:
        with self._state_lock:
            if self._worker is not None:
                self._worker.soft_cancel()

    def capabilities(self) -> EngineCapabilities:
        return capabilities_for(
            self.public_id,
            self.cfg,
            provider=self.requested_provider,
        )

    def metadata(self) -> dict[str, Any]:
        with self._state_lock:
            assets = self.assets.status()
            worker_meta = self._worker.last_metadata if self._worker is not None else {}
            result = {
                "id": self.public_id, "name": self.public_name, "backend": self.backend,
                "loaded": self.is_loaded, "healthy": self.is_healthy, "wakeable": True,
                "default_voice": self.default_voice, "voices": self.get_voices(),
                "saved_voice_profiles": len(self.get_voices()), "assets_ready": assets["ready"],
                "assets_status_file": assets["status_file"],
                "process_isolated": self._process_isolated,
                "process_alive": bool(self._worker and self._worker.alive),
                "worker_pid": self._worker.pid if self._worker else None,
                "worker_healthy": self._worker.is_healthy if self._worker else None,
                "worker_last_exit_reason": self._worker.last_exit_reason if self._worker else "",
                "release_guarantee": "worker_exit" if self._process_isolated else "in_process_best_effort",
            }
            result.update(self.capabilities().as_dict())
            actual = worker_meta.get("actual_provider") if self._worker is not None else self._actual_provider
            fallback = bool(worker_meta.get("fallback", self._fallback))
            reason = str(worker_meta.get("fallback_reason") or self._fallback_reason or "")
            result.update(ProviderStatus(self.requested_provider, actual, fallback, reason).as_dict())
            if self.runtime is not None:
                result.update(self.runtime.last_metrics)
            return result

    def _timeout(self) -> float:
        return float(getattr(self.cfg, "request_timeout_seconds", 300.0))

    def synthesize(self, text: str, voice: str = "", speed: float = 1.0, *, prompt_audio_path: str | None = None, prompt_text: str = "", zipvoice_num_steps: int | None = None, zipvoice_remove_long_sil: bool | None = None, zipvoice_generation=None, text_prepared: bool = False, prompt_text_prepared: bool = False) -> bytes:
        if not text_prepared:
            text = prepare_text_for_synthesis(text, self.cfg, model_id=self.public_id, field_name="text")
            text_prepared = True
        if not prompt_audio_path or not str(prompt_text or "").strip():
            raise HTTPException(status_code=400, detail="ZipVoice 生成需要参考音频与参考文本，或选择已保存音色")
        if not prompt_text_prepared:
            prompt_text = prepare_text_for_synthesis(prompt_text, self.cfg, model_id=self.public_id, field_name="prompt_text")
            prompt_text_prepared = True
        kwargs = {
            "text": text, "voice": voice, "speed": speed,
            "prompt_audio_path": prompt_audio_path, "prompt_text": prompt_text,
            "zipvoice_num_steps": zipvoice_num_steps, "zipvoice_remove_long_sil": zipvoice_remove_long_sil,
            "text_prepared": text_prepared, "prompt_text_prepared": prompt_text_prepared,
            "zipvoice_generation": zipvoice_generation,
        }
        with self._state_lock:
            if not self.is_loaded:
                self.load()
            if self._worker is not None:
                worker = self._worker
                timeout = self._timeout()
                runtime = None
            else:
                worker = None
                timeout = self._timeout()
                runtime = self.runtime
        if worker is not None:
            return worker.request("synthesize", kwargs, timeout=timeout)
        runtime_kwargs = {
            "text": text, "prompt_audio_path": str(prompt_audio_path or ""), "prompt_text": prompt_text,
            "speed": speed, "num_steps": zipvoice_num_steps, "remove_long_sil": zipvoice_remove_long_sil,
        }
        if zipvoice_generation is not None:
            runtime_kwargs["generation"] = zipvoice_generation
        return self._render_with_fallback(runtime, runtime_kwargs)

    def _render_with_fallback(self, runtime, runtime_kwargs: dict) -> bytes:
        try:
            return runtime.synthesize(**runtime_kwargs)
        except OfflineCommandCancelled:
            raise
        except RuntimeError as exc:
            if not (self.requested_provider == "cuda" and runtime is self._cuda_runtime and bool(getattr(self.cfg, "zipvoice_auto_fallback_cpu", True))):
                raise
            logger.warning("ZipVoice CUDA synthesis failed; retrying with ONNX INT8 CPU: %s", exc)
            with self._state_lock:
                try:
                    self._cuda_runtime.unload()
                except Exception:
                    logger.debug("Failed to release ZipVoice CUDA runtime before inference fallback", exc_info=True)
                self._cpu_runtime.load()
                self.runtime = self._cpu_runtime
                self.assets = self.runtime.assets
                self._actual_provider = "cpu_onnx_int8"
                self._fallback = True
                self._fallback_reason = f"CUDA synthesis failed: {exc}"
                fallback_runtime = self.runtime
            return fallback_runtime.synthesize(**runtime_kwargs)

    def synthesize_array(self, text: str, voice: str = "", speed: float = 1.0, *, cancel_check=None, **kwargs):
        if self._worker is not None:
            if not self.is_loaded:
                self.load()
            payload = {"text": text, "voice": voice, "speed": speed, **kwargs}
            return self._worker.request("synthesize_array", payload, timeout=self._timeout())
        import soundfile as sf
        data, _sample_rate = sf.read(BytesIO(self.synthesize(text, voice, speed, **kwargs)), dtype="float32", always_2d=False)
        return data

    def synthesize_stream(
        self, text: str, voice: str = "", speed: float = 1.0, fmt: str = "pcm_s16le", *,
        prompt_audio_path: str | None = None, prompt_text: str = "", cancel_check: Callable[[], bool] | None = None,
        zipvoice_num_steps: int | None = None, zipvoice_remove_long_sil: bool | None = None, zipvoice_generation=None,
        text_prepared: bool = False, prompt_text_prepared: bool = False,
    ):
        try:
            if not text_prepared:
                text = prepare_text_for_synthesis(text, self.cfg, model_id=self.public_id, field_name="text")
                text_prepared = True
        except HTTPException as exc:
            yield websocket_error_frame_from_http(exc)
            return
        if not prompt_audio_path or not str(prompt_text or "").strip():
            yield {"type": "error", "message": "ZipVoice 流式生成需要参考音频与参考文本，或选择已保存音色"}
            return
        try:
            if not prompt_text_prepared:
                prompt_text = prepare_text_for_synthesis(prompt_text, self.cfg, model_id=self.public_id, field_name="prompt_text")
                prompt_text_prepared = True
        except HTTPException as exc:
            yield websocket_error_frame_from_http(exc)
            return
        if self._worker is not None:
            with self._state_lock:
                if not self.is_loaded:
                    self.load()
                worker = self._worker
                timeout = self._timeout()
            yield from worker.stream({
                "text": text, "voice": voice, "speed": speed, "fmt": fmt,
                "prompt_audio_path": prompt_audio_path, "prompt_text": prompt_text,
                "zipvoice_num_steps": zipvoice_num_steps, "zipvoice_remove_long_sil": zipvoice_remove_long_sil,
                "text_prepared": text_prepared, "prompt_text_prepared": prompt_text_prepared,
                "zipvoice_generation": zipvoice_generation,
            }, timeout=timeout, cancel_check=cancel_check)
            return
        def render(segment):
            import soundfile as sf

            wav_bytes = self.synthesize(
                segment, voice, speed,
                prompt_audio_path=prompt_audio_path,
                prompt_text=prompt_text,
                zipvoice_num_steps=zipvoice_num_steps,
                zipvoice_remove_long_sil=zipvoice_remove_long_sil,
                zipvoice_generation=zipvoice_generation,
                text_prepared=True,
                prompt_text_prepared=True,
            )
            return sf.read(BytesIO(wav_bytes), dtype="float32", always_2d=False)

        yield from iter_segmented_clone(
            text, fmt, config=self.cfg, model_id=self.public_id, sample_rate=self.sample_rate,
            render=render, cancel_check=cancel_check, preserve_pinyin=True,
        )
