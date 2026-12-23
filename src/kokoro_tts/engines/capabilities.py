"""产品引擎的静态能力声明，不导入注册表或具体推理实现。"""

from __future__ import annotations

from ..config import TTSConfig
from ..reference_limits import reference_limit
from .base import EngineCapabilities, EngineSpec
from .ming_omni_assets import MingOmniSettings, native_stream_enabled


def capabilities_for(
    spec: EngineSpec | str,
    cfg: TTSConfig,
    *,
    provider: str | None = None,
    ming_settings: MingOmniSettings | None = None,
) -> EngineCapabilities:
    # 不能仅为渲染目录就实例化运行时。MOSS 在构造时创建 worker/executor 状态，
    # 每次 /health 或 /v1/models 请求都会泄漏。
    model_id = spec.id if isinstance(spec, EngineSpec) else str(spec or "")
    backend = spec.backend if isinstance(spec, EngineSpec) else ""
    requested_provider = spec.provider if isinstance(spec, EngineSpec) else str(provider or "")
    if model_id == "kokoro":
        return EngineCapabilities(
            modes=("preset_voice",),
            voice_clone_supported=False,
            speed_supported=True,
            text_rules_enabled=True,
            stream_mode="segmented",
            sample_rate=int(getattr(cfg, "sample_rate", 24000)),
            channels=1,
        )
    if model_id == "moss" or backend == "moss-tts-nano-onnx":
        text_rules_mode = str(getattr(cfg, "moss_apply_angevoice_rules", "auto")).strip().lower()
        return EngineCapabilities(
            modes=("preset_voice", "voice_clone"),
            voice_clone_supported=True,
            speed_supported=False,
            text_rules_enabled=text_rules_mode != "false",
            requires_prompt_audio=False,
            requires_prompt_text=False,
            reference_max_seconds=reference_limit(cfg, "moss"),
            stream_mode="native",
            provider_fallback=True,
            sample_rate=48000,
            channels=2,
        )
    if model_id == "ming-omni":
        native_output = native_stream_enabled(ming_settings or MingOmniSettings.from_env())
        return EngineCapabilities(
            modes=("voice_design", "voice_clone", "music_generation", "sound_generation", "background_mix"),
            voice_clone_supported=True,
            speed_supported=False,
            reference_max_seconds=reference_limit(cfg, model_id),
            stream_mode="native" if native_output else "segmented",
            sample_rate=44100,
            channels=1,
        )
    if model_id == "cosyvoice3":
        return EngineCapabilities(
            modes=("voice_clone", "saved_voice_profile"),
            voice_clone_supported=True,
            speed_supported=True,
            requires_prompt_audio=True,
            requires_prompt_text=True,
            supports_saved_voice_profiles=True,
            reference_max_seconds=reference_limit(cfg, model_id),
            stream_mode="segmented",
            sample_rate=24000,
            channels=1,
        )
    if model_id == "zipvoice" or backend in {"zipvoice-distill-onnx-int8", "zipvoice-distill-pytorch-cuda"}:
        return EngineCapabilities(
            modes=("voice_clone", "saved_voice_profile"),
            voice_clone_supported=True,
            speed_supported=True,
            text_rules_enabled=True,
            requires_prompt_audio=True,
            requires_prompt_text=True,
            supports_saved_voice_profiles=True,
            reference_max_seconds=reference_limit(cfg, "zipvoice"),
            stream_mode="segmented",
            provider_fallback=requested_provider == "cuda",
            sample_rate=24000,
            channels=1,
        )
    return EngineCapabilities(modes=("preset_voice",), voice_clone_supported=False, speed_supported=False)
