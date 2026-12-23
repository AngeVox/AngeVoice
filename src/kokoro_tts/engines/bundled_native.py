"""Shared bundled-native paths; explicit environment overrides remain authoritative."""
from dataclasses import dataclass
from os import environ
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BundledNativeRuntime:
    root: Path | None
    models: Path
    provider: str

    @classmethod
    def from_env(cls):
        root = environ.get("ANGEVOICE_NATIVE_ROOT", "").strip()
        return cls(Path(root).expanduser() if root else None,
                   Path(environ.get("ANGEVOICE_MODELS_ROOT") or "/app/models").expanduser(),
                   environ.get("ANGEVOICE_NATIVE_PROVIDER", "cpu").strip().lower() if root else "cpu")

    def library(self, family: str) -> Path | None:
        if self.root and self.provider == "cpu":
            from .cpu_library import cpu_library

            return cpu_library(self.root, family)
        return self.root / family / "libaudiocpp.so" if self.root else None

    def weights(self, relative: str) -> Path | None:
        return self.models / relative if self.root else None

    def spec(self, filename: str) -> Path | None:
        return self.root / "model_specs" / filename if self.root else None
