"""AngeVoice 管理后台路由。"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

from ..admin_credentials import AdminCredentialStore, AdminCredentialStoreError
from ..admin_auth import (
    candidate_encodings as _candidate_encodings,
    make_verify_admin,
    parse_basic_header as _parse_basic_header,
    safe_compare as _safe_compare,
)
from ..config_api_key import ApiKeyStoreError
from ..contracts.errors import EngineError, OfflineAssetError
from ..service_state import ServiceState
from ..validation import offline_asset_detail
from ..model_assets import ModelAssetService
from ..diagnostics import build_diagnostics_bundle
from ..update_checker import UpdateChecker
from ..admin_config import ADMIN_CONFIG_FIELDS, export_env_patch, schema_payload
from .admin_models import (
    AdminApiKeyAction,
    AdminAssetRepairAction,
    AdminCredentialUpdate,
    AdminConfigPatch,
    AdminModelAction,
    AdminProfileAction,
    AdminSingleModelAction,
    AdminSwitchModelAction,
)
from .admin_runtime import (
    admin_config_payload,
    apply_config_patch,
    apply_config_profile,
    clear_runtime_config_file,
    config_snapshot,
    rotate_api_key,
    security_snapshot,
)


logger = logging.getLogger(__name__)

_CREDENTIALS_INVALID = {
    "code": "invalid_admin_credentials",
    "message": "管理员用户名或密码不符合要求，请检查输入。",
}


class _CredentialUpdateRoute(APIRoute):
    """Request validation must never echo the credential body or error context."""

    def get_route_handler(self):
        route_handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await route_handler(request)
            except RequestValidationError:
                raise HTTPException(status_code=422, detail=_CREDENTIALS_INVALID) from None

        return handle


def create_admin_router(state: ServiceState) -> APIRouter:
    router = APIRouter()
    cfg = state.cfg
    verify_admin = make_verify_admin(cfg)
    model_assets = ModelAssetService(cfg)
    update_checker = UpdateChecker(cfg)
    config_write_lock = asyncio.Lock()
    # The live cfg is mutable. Compare restart-only settings with this
    # worker's startup values, not the last PATCH or browser session.
    startup = {
        key: getattr(cfg, key, field.default)
        for key, field in ADMIN_CONFIG_FIELDS.items() if field.restart
    }

    def _apply_config_change(apply_values, values) -> dict:
        """在同一工作线程完成配置写入和必要重建；调用方串行提交。"""
        changed, restart_required, rebuild_moss = apply_values(cfg, values)
        if {"model_idle_timeout_seconds", "model_idle_check_interval"}.intersection(changed):
            state.model_manager.refresh_idle_timer()
        rebuilt: list[str] = []
        if rebuild_moss:
            rebuild_targets = set()
            if any(key.startswith("moss_") for key in changed):
                rebuild_targets.add("moss")
            if "kokoro_process_isolation_enabled" in changed:
                rebuild_targets.add("kokoro")
            if "zipvoice_process_isolation_enabled" in changed:
                rebuild_targets.add("zipvoice")
            for model_id in sorted(rebuild_targets):
                if state.model_manager.drop_model(model_id, force=False, raise_if_busy=False):
                    rebuilt.append(model_id)
            if rebuilt:
                state.cache_clear()
        return {
            "ok": True,
            "changed": changed,
            "restart_required": restart_required,
            "model_rebuild_required": rebuild_moss,
            "rebuilt_models": rebuilt,
            "config": config_snapshot(cfg),
            "env_patch": export_env_patch(admin_config_payload(cfg)["values"], only=changed),
        }

    @router.get("/admin", response_class=HTMLResponse)
    async def admin_panel(request: Request, _=Depends(verify_admin)):
        templates = getattr(state, "templates", None)
        if templates is not None:
            return templates.TemplateResponse(request, "admin.html", {})
        return HTMLResponse("<h1>AngeVoice 管理后台</h1><p>模板支持不可用。</p>")

    @router.get("/admin/api/status")
    def admin_status(_=Depends(verify_admin)):
        models = state.model_manager.list_models()
        return {
            "current_model": state.model_manager.current_model_id,
            "models": models,
            "asset_downloads": model_assets.download_status(),
            "asset_setup": model_assets.setup_guides(models, state.model_manager.registry),
            "asset_distribution": model_assets.weight_distribution(models, state.model_manager.registry),
            "cache_items": state.cache_size(),
            "cache_bytes": state.cache_bytes(),
            "active_requests": state.request_snapshot(limit=50),
            "stats": state.snapshot_stats(),
            "resources": state.resource_snapshot(),
            "idle_restart": state.idle_restart_snapshot(),
            "security": security_snapshot(cfg),
            "config": config_snapshot(cfg),
            "update": update_checker.snapshot(),
        }

    @router.get("/admin/api/security")
    async def admin_security(reveal: bool = False, _=Depends(verify_admin)):
        return security_snapshot(cfg, reveal=reveal)

    @router.get("/admin/api/update")
    async def admin_update_snapshot(_=Depends(verify_admin)):
        return update_checker.snapshot()

    @router.post("/admin/api/update/check")
    async def admin_check_update(force: bool = False, _=Depends(verify_admin)):
        return await run_in_threadpool(update_checker.check, force=force)

    @router.post("/admin/api/security/key")
    async def admin_rotate_key(req: AdminApiKeyAction, _=Depends(verify_admin)):
        if req.rotate:
            try:
                await run_in_threadpool(rotate_api_key, cfg)
            except (ApiKeyStoreError, OSError):
                logger.warning("Unable to persist rotated API key")
                raise HTTPException(status_code=503, detail={
                    "code": "api_key_unavailable", "message": "API credentials are temporarily unavailable.",
                }) from None
        return security_snapshot(cfg, reveal=True)

    async def admin_update_credentials(req: AdminCredentialUpdate, _=Depends(verify_admin)):
        try:
            status = await run_in_threadpool(AdminCredentialStore(cfg).set_credentials, req.username, req.password)
        except ValueError:
            raise HTTPException(status_code=400, detail=_CREDENTIALS_INVALID) from None
        except (AdminCredentialStoreError, OSError):
            logger.warning("Unable to save administrator credentials")
            raise HTTPException(status_code=503, detail={
                "code": "admin_credentials_unavailable", "message": "暂时无法保存管理凭据，请检查存储后重试。",
            }) from None
        return {
            "ok": True,
            "admin_credentials": status,
            "auth_source": "persisted_hash",
            "message": "管理员凭据已安全保存，请使用新账号密码重新登录。",
        }

    router.add_api_route(
        "/admin/api/security/credentials", admin_update_credentials, methods=["PUT"],
        route_class_override=_CredentialUpdateRoute,
    )

    @router.get("/admin/api/config")
    def admin_get_config(_=Depends(verify_admin)):
        payload = admin_config_payload(cfg)
        payload["pending_restart_fields"] = [
            key for key, value in startup.items() if payload["values"][key] != value
        ]
        payload["config"]["cpu_limit"]["active_concurrency"] = startup["max_concurrent_requests"]
        return payload

    @router.get("/admin/api/config/schema")
    async def admin_get_config_schema(_=Depends(verify_admin)):
        return schema_payload(cfg)

    @router.get("/admin/api/config/env")
    def admin_get_config_env(_=Depends(verify_admin)):
        values = admin_config_payload(cfg)["values"]
        return {"env": export_env_patch(values), "config": config_snapshot(cfg)}

    @router.delete("/admin/api/config/runtime")
    async def admin_clear_runtime_config(_=Depends(verify_admin)):
        async with config_write_lock:
            removed = await run_in_threadpool(clear_runtime_config_file, cfg)
            return {"ok": True, "removed": removed, "config": await run_in_threadpool(config_snapshot, cfg)}

    @router.patch("/admin/api/config")
    async def admin_patch_config(req: AdminConfigPatch, _=Depends(verify_admin)):
        async with config_write_lock:
            return await run_in_threadpool(_apply_config_change, apply_config_patch, req)

    @router.post("/admin/api/config/profile")
    async def admin_apply_profile(req: AdminProfileAction, _=Depends(verify_admin)):
        async with config_write_lock:
            result = await run_in_threadpool(_apply_config_change, apply_config_profile, req.profile)
            return {"profile": req.profile, **result}

    @router.delete("/admin/api/cache")
    async def admin_clear_cache(_=Depends(verify_admin)):
        result = await run_in_threadpool(state.release_resources, clear_cache=True, unload_models=False)
        result["cleared"] = result["cleared_cache_items"]
        return result

    async def _run_model_action(action, *args, **kwargs):
        try:
            return await run_in_threadpool(action, *args, **kwargs)
        except (EngineError, OfflineAssetError) as exc:
            detail = offline_asset_detail(exc)
            if not detail:
                raise
            raise HTTPException(status_code=503, detail=detail) from exc

    @router.post("/admin/api/models/switch")
    async def admin_switch_model(req: AdminSwitchModelAction, _=Depends(verify_admin)):
        result = await _run_model_action(
            state.model_manager.switch_model,
            req.model,
            unload_previous=req.unload_previous,
            load=req.load,
        )
        state.cache_clear()
        return result

    @router.post("/admin/api/models/unload")
    async def admin_unload_models(req: AdminModelAction, _=Depends(verify_admin)):
        unloaded = await run_in_threadpool(
            state.model_manager.unload_inactive,
            force=req.force,
            include_current=req.include_current,
        )
        if unloaded:
            state.cache_clear()
        return {"ok": True, "unloaded": unloaded, "force": req.force}

    @router.post("/admin/api/models/{model_id}/load")
    async def admin_load_model(model_id: str, _=Depends(verify_admin)):
        engine = await _run_model_action(state.model_manager.get_engine, model_id, load=True)
        metadata = await run_in_threadpool(engine.metadata) if hasattr(engine, "metadata") and callable(engine.metadata) else {}
        return {"ok": True, "model": metadata}

    @router.post("/admin/api/models/{model_id}/unload")
    async def admin_unload_model(model_id: str, req: AdminSingleModelAction | None = None, _=Depends(verify_admin)):
        force = bool(req.force) if req is not None else False
        removed = await run_in_threadpool(state.model_manager.unload_model, model_id, force=force, raise_if_busy=False)
        if removed:
            state.cache_clear()
        return {"ok": True, "model": state.model_manager.normalize_model_id(model_id), "unloaded": removed, "force": force}

    @router.get("/admin/api/assets")
    async def admin_asset_status(full_verify_zipvoice: bool = False, _=Depends(verify_admin)):
        return await run_in_threadpool(
            model_assets.status,
            full_verify_zipvoice=full_verify_zipvoice,
            registry=state.model_manager.registry,
        )

    @router.get("/admin/api/diagnostics/bundle")
    async def admin_diagnostics_bundle(_=Depends(verify_admin)):
        payload = await run_in_threadpool(build_diagnostics_bundle, state)
        return Response(
            content=payload,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="angevoice-diagnostics.zip"'},
        )

    @router.get("/admin/api/assets/downloads")
    def download_status(_=Depends(verify_admin)):
        return model_assets.download_status()

    @router.post("/admin/api/assets/{model_id}/download", status_code=202)
    def download_weights(model_id: str, tasks: BackgroundTasks, _=Depends(verify_admin)):
        manager = state.model_manager
        if not model_assets.queue_download(model_id, manager.list_models(), manager.registry, tasks.add_task):
            raise HTTPException(status_code=409, detail={"code": "weight_download_unavailable"})
        return {"model": model_id, "status": "running"}

    async def _repair_assets(model_id: str, *, force: bool = False) -> dict:
        try:
            target_id = model_assets.repair_target(model_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="不支持的模型资产修复目标") from exc
        await run_in_threadpool(state.model_manager.unload_model, target_id, force=force, raise_if_busy=True)
        state.cache_clear()
        try:
            return await run_in_threadpool(model_assets.repair, target_id)
        except Exception as exc:
            detail = offline_asset_detail(exc)
            if detail:
                raise HTTPException(status_code=503, detail=detail) from exc
            logger.exception("Model asset repair failed: %s", target_id)
            raise HTTPException(status_code=500, detail={
                "code": "model_asset_repair_failed", "message": "模型文件修复失败，请检查管理端日志。",
            }) from exc

    @router.post("/admin/api/assets/{model_id}/repair")
    async def admin_repair_assets(model_id: str, req: AdminAssetRepairAction | None = None, _=Depends(verify_admin)):
        repaired = await _repair_assets(model_id, force=bool(req and req.force_unload))
        repaired["resource_status"] = await run_in_threadpool(state.resource_snapshot)
        return repaired

    @router.get("/v1/zipvoice/assets", deprecated=True)
    async def zipvoice_asset_status(_=Depends(verify_admin)):
        return await run_in_threadpool(model_assets.zipvoice.status)

    @router.post("/v1/zipvoice/assets/ensure", deprecated=True)
    async def ensure_zipvoice_assets(_=Depends(verify_admin)):
        # Keep the legacy success shape; authority, busy handling and repair
        # now follow the canonical admin action.
        return (await _repair_assets("zipvoice"))["assets"]

    return router
