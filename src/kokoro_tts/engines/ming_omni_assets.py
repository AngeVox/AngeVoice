"""Explicitly provisioned Ming-Omni assets; no auto-download or fallback."""
from dataclasses import dataclass
import os
from pathlib import Path
from typing import ClassVar

from .bundled_native import BundledNativeRuntime
from .native_weights import HubCheckpoint, HubLocation


def native_stream_enabled(settings: "MingOmniSettings") -> bool:
    return settings.provider == "cuda" and settings.streaming_enabled


@dataclass(frozen=True, slots=True)
class MingOmniSettings:
    provider_env: ClassVar[str] = "MING_OMNI_PROVIDER"
    library_env: ClassVar[str] = "MING_OMNI_LIBRARY"
    weights_env: ClassVar[str] = "MING_OMNI_WEIGHTS"
    spec_env: ClassVar[str] = "MING_OMNI_MODEL_SPEC"
    weights_bundle_required: ClassVar[bool] = True
    weights_format: ClassVar[str] = "orig"
    weights_checkpoint: ClassVar[HubCheckpoint] = HubCheckpoint(
        size=3_270_547_584,
        sha256="2c601a019e77b291c97760563e50f7b96e7eb2b7071e889fff6353c95c90144d",
        locations={
            "huggingface": HubLocation(
                "AngeVox/Ming-Omni-TTS-0.5B-GGUF", "be586c09a7d2612a1242f53304ffd649a3a48014",
                "Ming-Omni-TTS-0.5B-orig.gguf",
            ),
            "modelscope": HubLocation(
                "ange111/Ming-Omni-TTS-0.5B-GGUF", "master", "Ming-Omni-TTS-0.5B-orig.gguf",
            ),
        },
    )

    provider: str
    library: Path | None
    weights: Path | None
    spec: Path | None
    streaming_enabled: bool = False

    @classmethod
    def from_env(cls):
        def path(key):
            value = os.environ.get(key, "").strip()
            return Path(value).expanduser() if value else None
        bundled = BundledNativeRuntime.from_env()
        return cls(os.environ.get(cls.provider_env, bundled.provider).strip().lower(),
                   path(cls.library_env) or bundled.library("ming-omni"),
                   path(cls.weights_env) or bundled.weights("ming-omni/Ming-Omni-TTS-0.5B-orig.gguf"),
                   path(cls.spec_env) or bundled.spec("ming_omni_tts.json"),
                   os.environ.get("MING_OMNI_STREAMING_ENABLED", "").strip().lower() in {"1","true","yes","on"})

    def issue(self):
        if self.provider not in {"cpu", "cuda"}:
            return "invalid_provider"
        for reason, path in (("missing_library", self.library), ("missing_weights", self.weights),
                             ("missing_model_spec", self.spec)):
            try:
                if path is None or not path.is_file():
                    return reason
                size = path.stat().st_size
                if size == 0:
                    return reason
                if reason == "missing_weights" and size != self.weights_checkpoint.size:
                    return "wrong_weight_size"
            except FileNotFoundError:
                return reason
            except OSError:
                return "asset_access_failed"
        return None
