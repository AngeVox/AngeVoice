"""Redacted runtime diagnostics export for AngeVoice support."""

from __future__ import annotations

import io
import json
import platform
import sys
import time
import zipfile
from typing import Any

from .model_assets import ModelAssetService
from .admin_credentials import AdminCredentialStore
from .config_api_key import api_key_required


def _dump(payload: Any) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n").encode("utf-8")


def _select(source: dict, *fields: str) -> dict:
    return {field: source[field] for field in fields if field in source}


def build_diagnostics_bundle(state) -> bytes:
    """Build a support ZIP from approved fields, not raw runtime snapshots."""
    cfg = state.cfg
    generated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    runtime = state.resource_snapshot()
    resources = _select(
        runtime, "rss_bytes", "cache_items", "cache_bytes",
        "cache_hits", "cache_misses", "cache_skips", "current_model", "active_requests", "sampled_at",
    )
    models = [
        _select(model, "id", "loaded", "healthy", "available", "availability_reason",
                "sample_rate", "requested_provider", "actual_provider", "fallback")
        for model in runtime.get("models", ())
    ]
    raw_assets = ModelAssetService(cfg).status(registry=state.model_manager.registry)
    assets = _select(raw_assets, "ready", "enabled_required")
    assets["models"] = {
        model: _select(status, "ready", "voice_count", "library_ready", "weights_ready",
                       "tts_assets_ready", "tokenizer_assets_ready", "repair_supported")
        for model, status in raw_assets.get("models", {}).items()
    }
    profiles = {
        engine: {"count": len(state.voice_profiles.list(engine))}
        for engine in state.voice_profiles.supported_engines()
    }
    config = {
        "enabled_models": list(cfg.enabled_models),
        "default_model": cfg.default_model,
        "request_timeout_seconds": cfg.request_timeout_seconds,
        "synthesis_idle_timeout_seconds": cfg.synthesis_idle_timeout_seconds,
        "max_concurrent_requests": cfg.max_concurrent_requests,
        "model_idle_timeout_seconds": cfg.model_idle_timeout_seconds,
        "stream_enabled": cfg.stream_enabled,
    }
    security = {
        "api_key_enabled": api_key_required(cfg),
        "admin_credentials_state": AdminCredentialStore(cfg).status()["state"],
    }
    manifest = {
        "bundle_type": "angevoice_runtime_diagnostics",
        "deployment_profile": str(getattr(cfg, "deployment_profile", "source") or "source"),
        "generated_at": generated_at,
        "redaction": "Only selected settings and status; no credentials, private paths, or voice profile content.",
        "python": sys.version,
        "platform": platform.platform(),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", _dump(manifest))
        archive.writestr("runtime/resources.json", _dump(resources))
        archive.writestr("runtime/models.json", _dump(models))
        archive.writestr("runtime/config-redacted.json", _dump(config))
        archive.writestr("security/security-redacted.json", _dump(security))
        archive.writestr("assets/assets-status.json", _dump(assets))
        archive.writestr("profiles/voice-profiles.json", _dump(profiles))
    return buffer.getvalue()
