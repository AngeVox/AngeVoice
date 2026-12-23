"""AngeVoice 管理后台运行时辅助函数。"""

from __future__ import annotations

from copy import copy
from pathlib import Path
from fastapi import HTTPException

from ..admin_credentials import AdminCredentialStore
from ..resources.cpu_budget import cpu_limit_snapshot
from ..admin_auth import admin_password, admin_username
from ..config_api_key import ApiKeyStoreError, effective_api_key, rotate_api_key as rotate_persisted_api_key
from ..admin_config import (
    ADMIN_CONFIG_FIELDS,
    apply_admin_config_values,
    config_values,
    delete_runtime_config,
    export_env_patch,
    profile_values,
    runtime_config_info,
    runtime_config_path,
    save_runtime_config_values,
    schema_payload,
)
from .admin_models import AdminConfigPatch


def _apply_quality_runtime_guards(cfg) -> list[str]:
    """对实时性/质量/显存参数做联动防呆，避免高风险组合。"""
    adjusted: list[str] = []

    # 防止临界阈值 >= 安全阈值，导致保护逻辑不稳定。
    safe_free = int(getattr(cfg, "moss_vram_safe_free_mb", 1200) or 0)
    critical_free = int(getattr(cfg, "moss_vram_critical_free_mb", 600) or 0)
    if safe_free > 0 and critical_free >= safe_free:
        cfg.moss_vram_critical_free_mb = max(0, safe_free - 100)
        adjusted.append("moss_vram_critical_free_mb")

    # 预缓冲不应小于一个分包，避免首播阶段直接断续。
    chunk = float(getattr(cfg, "moss_stream_chunk_seconds", 0.4) or 0.4)
    prebuffer = float(getattr(cfg, "moss_stream_prebuffer_seconds", 3.0) or 0.0)
    min_prebuffer = max(0.35, chunk)
    if prebuffer < min_prebuffer:
        cfg.moss_stream_prebuffer_seconds = min_prebuffer
        adjusted.append("moss_stream_prebuffer_seconds")

    # 声音克隆文本 token 上限不应超过 MOSS 分句长度的一半附近，避免单段过重导致显存突增。
    segment_length = int(getattr(cfg, "moss_segment_length", 120) or 120)
    token_limit = int(getattr(cfg, "moss_voice_clone_max_text_tokens", 56) or 56)
    soft_cap = max(40, int(segment_length * 0.5))
    if token_limit > soft_cap:
        cfg.moss_voice_clone_max_text_tokens = soft_cap
        adjusted.append("moss_voice_clone_max_text_tokens")

    # 输出增益高于目标峰值的 1.2 倍时，容易触发削波；这里做软约束。
    target_peak = float(getattr(cfg, "moss_output_target_peak", 0.86) or 0.86)
    gain = float(getattr(cfg, "moss_output_gain", 0.94) or 0.94)
    max_gain = min(2.0, max(0.1, target_peak * 1.2))
    if gain > max_gain:
        cfg.moss_output_gain = max_gain
        adjusted.append("moss_output_gain")

    return adjusted


def _validate_startup_preload(candidate, changed: list[str]) -> None:
    """Reject newly selected/activated preload targets before persisting them."""
    if not candidate.startup_preload_enabled or not {"startup_preload_enabled", "startup_preload_model"}.intersection(changed):
        return
    from ..engines.registry import EngineRegistry

    target = str(candidate.startup_preload_model or candidate.default_model)
    enabled = {EngineRegistry.resolve(model).canonical_id for model in candidate.enabled_models}
    registry = EngineRegistry(
        enable_cosyvoice3="cosyvoice3" in enabled,
        enable_ming_omni="ming-omni" in enabled,
        profile=candidate.deployment_profile,
    )
    native = registry.native_asset_status(target)
    if target not in enabled or (native is not None and not native["ready"]):
        raise HTTPException(status_code=422, detail={
            "code": "startup_preload_unavailable",
            "model": target,
            "message": "Choose an enabled preload model with all required assets, or disable startup preload.",
        })


def _apply_persisted_admin_config_values(
    cfg, values: dict
) -> tuple[list[str], list[str], bool]:
    """Persist canonical candidate values before changing the live config."""
    candidate = copy(cfg)
    try:
        changed, restart_required, rebuild_moss = apply_admin_config_values(candidate, values)
    except (TypeError, ValueError, OverflowError) as exc:
        # Reject invalid input before either persistence or live-state mutation.
        raise HTTPException(status_code=422, detail={
            "code": "invalid_config_value", "message": str(exc),
        }) from exc
    _validate_startup_preload(candidate, changed)
    adjusted = _apply_quality_runtime_guards(candidate)
    for key in adjusted:
        if key not in changed:
            changed.append(key)
        field_def = ADMIN_CONFIG_FIELDS.get(key)
        if field_def and getattr(field_def, "rebuild_moss", False):
            rebuild_moss = True

    if changed:
        canonical_values = {
            name: getattr(candidate, name)
            for name in changed
        }
        save_runtime_config_values(cfg, canonical_values)
        apply_admin_config_values(cfg, canonical_values)

    return changed, restart_required, rebuild_moss


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 12:
        return value[:2] + "***"
    return value[:6] + "..." + value[-4:]


def security_snapshot(cfg, *, reveal: bool = False) -> dict:
    key_unavailable = False
    try:
        key = effective_api_key(cfg)
    except ApiKeyStoreError:
        key = ""
        key_unavailable = True
    key_file = Path(getattr(cfg, "api_key_file", "") or "")
    credentials = AdminCredentialStore(cfg).status()
    bootstrap_default = (credentials["state"] == "missing" and admin_username() == "admin" and admin_password() == "admin123")
    return {
        "api_key_enabled": bool(key) or key_unavailable,
        "api_key_unavailable": key_unavailable,
        "api_key_preview": mask_secret(key),
        "api_key": key if reveal else "",
        "api_key_auto_generated": bool(getattr(cfg, "api_key_auto_generated", False)),
        "api_key_file": str(key_file) if str(key_file) else "",
        "api_key_file_exists": bool(key and getattr(cfg, "_api_key_file_required", False)),
        "admin_credentials": credentials,
        "admin_auth_source": {
            "configured": "persisted_hash",
            "unavailable": "unavailable",
            "missing": "default_first_entry" if bootstrap_default else "bootstrap_environment",
        }[credentials["state"]],
        "admin_default_credentials_active": bootstrap_default,
        "admin_security_warning": "当前仍在使用首次默认管理员账号密码 admin / admin123。请先在本页修改并重新登录；在完成修改前不要暴露到公网或不可信网络。" if bootstrap_default else "",
    }


def config_snapshot(cfg) -> dict:
    data = {
        "enabled_models": cfg.enabled_models,
        "default_model": cfg.default_model,
        "max_concurrent_requests": cfg.max_concurrent_requests,
        "request_timeout_seconds": cfg.request_timeout_seconds,
        "synthesis_idle_timeout_seconds": cfg.synthesis_idle_timeout_seconds,
        "idle_timeout_seconds": cfg.model_idle_timeout_seconds,
        "idle_check_interval": cfg.model_idle_check_interval,
        "idle_unload_current": getattr(cfg, "model_idle_unload_current", True),
        "restart_after_idle_unload_enabled": getattr(cfg, "restart_after_idle_unload_enabled", False),
        "restart_after_idle_unload_delay_seconds": getattr(cfg, "restart_after_idle_unload_delay_seconds", 3.0),
        "restart_after_idle_unload_cooldown_seconds": getattr(cfg, "restart_after_idle_unload_cooldown_seconds", 1800.0),
        "restart_after_idle_unload_exit_code": getattr(cfg, "restart_after_idle_unload_exit_code", 75),
        "moss_execution_provider": cfg.moss_execution_provider,
        "moss_stream_chunk_seconds": cfg.moss_stream_chunk_seconds,
        "moss_segment_length": cfg.moss_segment_length,
        "moss_voice_clone_max_text_tokens": cfg.moss_voice_clone_max_text_tokens,
        "moss_max_new_frames": cfg.moss_max_new_frames,
        "moss_stream_prebuffer_seconds": getattr(cfg, "moss_stream_prebuffer_seconds", 3.0),
        "moss_max_silence_ms": getattr(cfg, "moss_max_silence_ms", 480),
        "moss_crossfade_ms": getattr(cfg, "moss_crossfade_ms", 12),
        "moss_segment_pause_ms": getattr(cfg, "moss_segment_pause_ms", 80),
        "moss_runtime_pause_max_ms": getattr(cfg, "moss_runtime_pause_max_ms", 350),
        "moss_output_target_peak": getattr(cfg, "moss_output_target_peak", 0.86),
        "moss_output_gain": getattr(cfg, "moss_output_gain", 0.94),
        "moss_audio_polish_enabled": getattr(cfg, "moss_audio_polish_enabled", True),
        "moss_trim_silence_enabled": getattr(cfg, "moss_trim_silence_enabled", True),
        "moss_realtime_streaming_decode": cfg.moss_realtime_streaming_decode,
        "moss_process_isolation_enabled": cfg.moss_process_isolation_enabled,
        "moss_quality_gate_enabled": cfg.moss_quality_gate_enabled,
        "moss_vram_guard_enabled": getattr(cfg, "moss_vram_guard_enabled", True),
        "moss_vram_safe_free_mb": getattr(cfg, "moss_vram_safe_free_mb", 1200),
        "moss_vram_critical_free_mb": getattr(cfg, "moss_vram_critical_free_mb", 600),
        "moss_vram_snapshot_ttl_seconds": getattr(cfg, "moss_vram_snapshot_ttl_seconds", 10.0),
        "moss_low_vram_segment_length": getattr(cfg, "moss_low_vram_segment_length", 96),
        "cache_max_bytes": getattr(cfg, "cache_max_bytes", 0),
        "cache_skip_text_over_chars": getattr(cfg, "cache_skip_text_over_chars", 0),
        "cache_skip_audio_over_bytes": getattr(cfg, "cache_skip_audio_over_bytes", 0),
        "text_single_newline_policy": getattr(cfg, "text_single_newline_policy", "auto"),
        "moss_apply_angevoice_rules": getattr(cfg, "moss_apply_angevoice_rules", "auto"),
        "rate_limit_qps": cfg.rate_limit_qps,
        "rate_limit_burst": cfg.rate_limit_burst,
        "max_queue_length": cfg.max_queue_length,
        "trust_proxy_headers": getattr(cfg, "trust_proxy_headers", False),
        "public_status_endpoints": getattr(cfg, "public_status_endpoints", True),
        "model_source": getattr(cfg, "model_source", "auto"),
        "model_source_effective": getattr(cfg, "model_source_effective", "auto"),
        "model_source_hf_reachable": getattr(cfg, "model_source_hf_reachable", None),
        "model_source_modelscope_reachable": getattr(cfg, "model_source_modelscope_reachable", None),
    }
    data.update(config_values(cfg))
    data["cpu_limit"] = cpu_limit_snapshot(cfg)
    data["runtime_config_file"] = str(runtime_config_path(cfg))
    data["runtime_config"] = runtime_config_info(cfg)
    return data


def apply_config_patch(cfg, patch: AdminConfigPatch) -> tuple[list[str], list[str], bool]:
    values = patch.model_dump(exclude_none=True)
    return _apply_persisted_admin_config_values(cfg, values)


def apply_config_profile(cfg, profile: str) -> tuple[list[str], list[str], bool]:
    try:
        values = profile_values(profile)
    except KeyError as exc:
        raise HTTPException(status_code=422, detail={
            "code": "invalid_config_profile", "message": "Unknown configuration profile",
        }) from exc
    return _apply_persisted_admin_config_values(cfg, values)


def admin_config_payload(cfg) -> dict:
    values = config_values(cfg)
    info = runtime_config_info(cfg)
    return {
        "config": config_snapshot(cfg),
        "values": values,
        "schema": schema_payload(cfg),
        "runtime_config_file": str(runtime_config_path(cfg)),
        "runtime_config": info,
        "env_patch": export_env_patch(values),
    }


def rotate_api_key(cfg) -> str:
    """轮换到持久凭证文件，绝不把密钥写入 os.environ。"""
    return rotate_persisted_api_key(cfg)


def clear_runtime_config_file(cfg) -> bool:
    return delete_runtime_config(cfg)
