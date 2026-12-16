"""Local assets for the verified CosyVoice 3 checkpoint."""

from dataclasses import dataclass
from os import environ
from pathlib import Path
from typing import ClassVar

from ..contracts.errors import EngineError
from .audiocpp_assets import asset_issue, verify_weights
from .bundled_native import BundledNativeRuntime
from .native_weights import HubCheckpoint, HubLocation

REFERENCE_MAX_SECONDS = 15
WEIGHTS_BYTES = 2_257_658_336
WEIGHTS_SHA256 = "d13bd731ead92d6d514d5749d9b59ea1b3ae735569fa46978250caaf5c983133"
WEIGHTS_CHECKPOINT = HubCheckpoint(
    size=WEIGHTS_BYTES,
    sha256=WEIGHTS_SHA256,
    locations={
        "huggingface": HubLocation("audio-cpp/audio.cpp-gguf", "e6b3a235765c7ded60d53f3bd40429cec9157c31", "CosyVoice3-GGUF/cosyvoice3-q8_0.gguf"),
        "modelscope": HubLocation("audio-cpp/audio.cpp-gguf", "master", "CosyVoice3-GGUF/cosyvoice3-q8_0.gguf"),
    },
)


@dataclass(frozen=True)
class CosyVoice3Settings:
    provider_env: ClassVar[str] = "COSYVOICE3_EXECUTION_PROVIDER"
    library_env: ClassVar[str] = "COSYVOICE3_LIBRARY_PATH"
    weights_env: ClassVar[str] = "COSYVOICE3_WEIGHTS_PATH"
    weights_checkpoint: ClassVar[HubCheckpoint] = WEIGHTS_CHECKPOINT
    weights_format: ClassVar[str] = "Q8_0"

    provider: str = "cpu"
    library: Path | None = None
    weights: Path | None = None
    profiles_dir: Path = Path("/app/prompts/cosyvoice3")

    profile: str = "source"

    @classmethod
    def from_env(cls, *, profile: str = "source"):
        bundled = BundledNativeRuntime.from_env()
        provider = environ.get(cls.provider_env, bundled.provider).strip().lower()
        library = environ.get(cls.library_env) or environ.get("AUDIOCPP_LIBRARY_PATH")
        weights = environ.get(cls.weights_env)
        return cls(
            provider=provider,
            profile=profile.strip().lower(),
            library=Path(library).expanduser() if library else bundled.library("cosyvoice3"),
            weights=Path(weights).expanduser() if weights else bundled.weights("audio.cpp/cosyvoice3-q8_0.gguf"),
            profiles_dir=Path(environ.get("COSYVOICE3_PROFILES_DIR") or "/app/prompts/cosyvoice3").expanduser(),
        )


def readiness_issue(settings: CosyVoice3Settings) -> str | None:
    return asset_issue(
        provider=settings.provider, profile=settings.profile,
        library=settings.library, weights=settings.weights, expected_bytes=WEIGHTS_BYTES,
    )


def available(settings: CosyVoice3Settings) -> bool:
    return readiness_issue(settings) is None


def verified_paths(settings: CosyVoice3Settings) -> tuple[Path, Path]:
    library, weights = settings.library, settings.weights
    issue = readiness_issue(settings)
    if issue or library is None or weights is None:
        raise EngineError(code="engine_load_failed", message=f"CosyVoice 3 assets unavailable ({issue})")
    verify_weights(weights, WEIGHTS_SHA256, model="CosyVoice 3")
    return library, weights
