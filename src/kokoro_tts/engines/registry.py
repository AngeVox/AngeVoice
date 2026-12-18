"""Product-level engine registry and backwards-compatible model resolution."""

from __future__ import annotations

import logging
from typing import Iterable

from fastapi import HTTPException

from ..config import TTSConfig
from ..config_ids import MOSS_CPU_MODEL_IDS, MOSS_CUDA_MODEL_IDS, MOSS_GENERIC_MODEL_IDS
from .base import EngineCapabilities, EngineSpec, ModelResolution
from .capabilities import capabilities_for
from .cosyvoice3_assets import CosyVoice3Settings, readiness_issue as cosyvoice3_readiness_issue
from .ming_omni_assets import MingOmniSettings
from .parameters import EngineParameterSchema
from .provider_policy import ProviderPolicy

logger = logging.getLogger(__name__)

_KOKORO_ALIASES = {"kokoro", "kokoro-zh", "kokoro-v1.1", "kokoro-v1_1-zh", "tts-1", "tts-1-hd"}


class EngineRegistry:
    """Resolve public model IDs independently from implementation providers."""

    public_model_ids = ("kokoro", "moss", "zipvoice", "cosyvoice3")

    def __init__(
        self, *, enable_cosyvoice3: bool = False, enable_ming_omni: bool = False, profile: str = "source",
        parameter_config: TTSConfig | None = None,
    ):
        self.cosyvoice3_settings = (
            CosyVoice3Settings.from_env(profile=profile)
            if enable_cosyvoice3 else CosyVoice3Settings(profile=profile)
        )
        self.ming_omni_settings = MingOmniSettings.from_env() if enable_ming_omni else None
        if enable_ming_omni:
            self.public_model_ids += ("ming-omni",)
        self.parameter_schema = EngineParameterSchema(parameter_config)
        self.provider_policy = ProviderPolicy(self.resolve)

    @staticmethod
    def resolve(model_id: str | None, *, default_id: str = "kokoro") -> ModelResolution:
        raw = str(model_id or default_id or "kokoro").strip().lower()
        if raw in {"", "default", "current"}:
            raw = str(default_id or "kokoro").strip().lower()
        if raw in _KOKORO_ALIASES:
            return ModelResolution(raw, "kokoro", None, raw != "kokoro")
        if raw in MOSS_GENERIC_MODEL_IDS:
            return ModelResolution(raw, "moss", None, raw != "moss")
        if raw in MOSS_CPU_MODEL_IDS:
            return ModelResolution(raw, "moss", "cpu", True)
        if raw in MOSS_CUDA_MODEL_IDS:
            return ModelResolution(raw, "moss", "cuda", True)
        if raw in {"zipvoice", "zipvoice-distill", "zipvoice_distill"}:
            return ModelResolution(raw, "zipvoice", None, raw != "zipvoice")
        return ModelResolution(raw, raw, None, False)

    def _configured_moss_provider(self, cfg: TTSConfig, enabled_models: Iterable[str]) -> str:
        return self.provider_policy.requested_provider("moss", cfg, enabled_models)

    def parameter_schema_for(self, model_id: str) -> list[dict]:
        return self.parameter_schema.schema_for(model_id)

    def native_settings_for(self, model_id: str) -> CosyVoice3Settings | MingOmniSettings | None:
        if model_id == "ming-omni":
            return self.ming_omni_settings
        if model_id == "cosyvoice3":
            return self.cosyvoice3_settings
        return None

    def native_asset_status(self, model_id: str) -> dict | None:
        settings = self.native_settings_for(model_id)
        if settings is None:
            return None
        issue = settings.issue() if isinstance(settings, MingOmniSettings) else cosyvoice3_readiness_issue(settings)
        return {
            "engine": model_id,
            "provider": settings.provider,
            "ready": issue is None,
            "reason": issue,
            "repair_supported": False,
        }

    def list_specs(self, cfg: TTSConfig) -> list[EngineSpec]:
        specs: list[EngineSpec] = []
        seen: set[str] = set()
        moss_provider = self._configured_moss_provider(cfg, cfg.enabled_models)
        zipvoice_provider = self.provider_policy.requested_provider("zipvoice", cfg, cfg.enabled_models)
        for configured_id in cfg.enabled_models:
            resolved = self.resolve(configured_id, default_id=cfg.default_model)
            model_id = resolved.canonical_id
            if model_id in seen:
                continue
            if model_id == "kokoro":
                specs.append(EngineSpec("kokoro", "Kokoro v1.1 Chinese", "kokoro", cfg.device))
                seen.add(model_id)
                continue
            if model_id == "moss":
                if resolved.provider_hint == "cuda" and not bool(getattr(cfg, "moss_cuda_enabled", True)):
                    logger.info("Ignoring disabled MOSS CUDA compatibility alias: %s", configured_id)
                    continue
                specs.append(EngineSpec("moss", "MOSS-TTS-Nano", "moss-tts-nano-onnx", moss_provider, experimental=False))
                seen.add(model_id)
                continue
            if model_id == "zipvoice":
                backend = "zipvoice-distill-pytorch-cuda" if zipvoice_provider == "cuda" else "zipvoice-distill-onnx-int8"
                specs.append(EngineSpec("zipvoice", "ZipVoice", backend, zipvoice_provider, experimental=False))
                seen.add(model_id)
                continue
            if model_id == "cosyvoice3":
                provider = self.cosyvoice3_settings.provider
                specs.append(EngineSpec(
                    model_id, "CosyVoice 3", "audio.cpp", provider,
                    experimental=True, process_isolated=True,
                ))
                seen.add(model_id)
                continue
            if model_id == "ming-omni" and self.ming_omni_settings is not None:
                specs.append(EngineSpec(model_id, "Ming-Omni-TTS 0.5B", "audio.cpp", self.ming_omni_settings.provider, experimental=True, process_isolated=True))
                seen.add(model_id)
                continue
            logger.warning("忽略未知 AngeVoice 模型 ID：%s", configured_id)
        if not specs:
            specs.append(EngineSpec("kokoro", "Kokoro v1.1 Chinese", "kokoro", cfg.device))
        return specs

    def create_engine(self, model_id: str, cfg: TTSConfig, *, provider_hint: str | None = None, voice_profile_store=None):
        if model_id == "kokoro":
            from .adapters.kokoro import KokoroAdapter

            return KokoroAdapter(cfg)
        if model_id == "moss":
            from .adapters.moss import MossAdapter

            provider = provider_hint or self._configured_moss_provider(cfg, cfg.enabled_models)
            if provider == "cuda" and not bool(getattr(cfg, "moss_cuda_enabled", True)):
                raise HTTPException(status_code=404, detail="MOSS CUDA provider is disabled")
            return MossAdapter(cfg, requested_provider=provider)
        if model_id == "zipvoice":
            # 运行时导入故意延迟：注册表元数据必须保持轻量，
            # 直接导入 zipvoice.engine 不能通过 engines -> registry -> adapters -> zipvoice.engine 递归。
            from ..zipvoice.engine import ZipVoiceEngine

            provider = provider_hint or self.provider_policy.requested_provider("zipvoice", cfg, cfg.enabled_models)
            return ZipVoiceEngine(cfg, profile_store=voice_profile_store, requested_provider=provider)
        if model_id == "cosyvoice3":
            from .adapters.cosyvoice3 import CosyVoice3Adapter

            return CosyVoice3Adapter(cfg, self.cosyvoice3_settings)
        if model_id == "ming-omni" and self.ming_omni_settings is not None:
            from .adapters.ming_omni import MingOmniAdapter

            return MingOmniAdapter(cfg, self.ming_omni_settings)
        raise HTTPException(status_code=404, detail=f"Unknown model: {model_id}")

    def capabilities_for(
        self,
        spec: EngineSpec | str,
        cfg: TTSConfig,
        *,
        provider: str | None = None,
    ) -> EngineCapabilities:
        """保留原查询入口；声明由独立能力模块统一提供。"""
        return capabilities_for(spec, cfg, provider=provider, ming_settings=self.ming_omni_settings)
