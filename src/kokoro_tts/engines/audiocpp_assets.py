"""Preflight and load-time integrity checks for local audio.cpp assets."""

from __future__ import annotations

import stat
from hashlib import file_digest
from pathlib import Path

from ..contracts.errors import EngineError


def asset_issue(
    *, provider: str, profile: str, library: Path | None, weights: Path | None, expected_bytes: int,
) -> str | None:
    """Inspect deployment settings and file metadata without loading native code."""
    if provider not in {"cpu", "cuda"}:
        return "invalid_provider"
    if provider == "cuda" and profile == "cpu":
        return "cpu_only_profile"
    try:
        if library is None or not library.is_file():
            return "missing_library"
        if weights is None:
            return "missing_weights"
        info = weights.stat()
        if not stat.S_ISREG(info.st_mode):
            return "missing_weights"
        if info.st_size != expected_bytes:
            return "wrong_weight_size"
    except FileNotFoundError:
        return "missing_weights"
    except OSError:
        return "asset_access_failed"
    return None


def verify_weights(weights: Path, expected_sha256: str, *, model: str) -> None:
    try:
        with weights.open("rb") as handle:
            actual = file_digest(handle, "sha256").hexdigest()
    except OSError as exc:
        raise EngineError(code="engine_load_failed", message=f"{model} checkpoint cannot be read") from exc
    if actual != expected_sha256:
        raise EngineError(code="engine_load_failed", message=f"{model} checkpoint SHA-256 does not match")
