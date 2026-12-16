"""Provider policy separated from product model identity."""

from __future__ import annotations

from typing import Iterable, Any

from .base import ProviderStatus


class ProviderPolicy:
    """Select implementation providers without creating new public models."""

    def __init__(self, resolver):
        self._resolver = resolver

    def requested_provider(self, model_id: str, cfg, enabled_models: Iterable[str], *, provider_hint: str | None = None) -> str:
        if model_id == "zipvoice":
            requested = str(getattr(cfg, "zipvoice_execution_provider", "cpu") or "cpu").strip().lower()
            if requested == "cuda" and bool(getattr(cfg, "zipvoice_cuda_enabled", False)):
                return "cuda"
            return "cpu"
        if model_id != "moss":
            return str(getattr(cfg, "device", "cpu") or "cpu")
        return self._requested_moss_provider(cfg, enabled_models, provider_hint=provider_hint)

    def _requested_moss_provider(self, cfg, enabled_models: Iterable[str], *, provider_hint: str | None) -> str:
        # 显式请求提示保留给 Registry 校验禁用策略，不静默降级为 CPU。
        if provider_hint:
            return "cuda" if str(provider_hint).lower() == "cuda" else "cpu"
        entries = (self._resolver(item, default_id="kokoro") for item in enabled_models)
        alias_hints = {item.provider_hint for item in entries if item.canonical_id == "moss"}
        configured = str(getattr(cfg, "moss_execution_provider", "cpu") or "cpu").strip().lower()
        cuda_enabled = bool(getattr(cfg, "moss_cuda_enabled", True))
        if configured == "cuda" and cuda_enabled:
            return "cuda"
        if "cuda" in alias_hints and "cpu" not in alias_hints and cuda_enabled:
            return "cuda"
        return "cpu"

    def status_from_snapshot(self, requested: str, runtime: dict[str, Any] | None, *, loaded: bool) -> ProviderStatus:
        runtime = runtime or {}
        actual = runtime.get("actual_provider") or None
        fallback = bool(runtime.get("fallback", False))
        reason = str(runtime.get("fallback_reason") or "")
        if fallback and not reason:
            reason = f"{requested} unavailable; using {actual}"
        return ProviderStatus(requested, str(actual) if actual is not None else None, fallback, reason)

    def as_dict(self, model_id: str, requested: str, cfg) -> dict[str, Any]:
        return {
            "model": model_id,
            "public_model_stable": True,
            "requested_provider": requested,
            "fallback_allowed": requested == "cuda" and (
                (model_id == "moss" and cfg.moss_auto_fallback_cpu)
                or (model_id == "zipvoice" and cfg.zipvoice_auto_fallback_cpu)
            ),
            "cpu_release_default": model_id in {"moss", "zipvoice"},
        }
