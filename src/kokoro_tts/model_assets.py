"""AngeVoice 部署使用的统一模型资产检查和修复编排。"""

from __future__ import annotations

import logging
from pathlib import Path
from threading import Lock
from typing import Any

from .engines.native_weights import checkpoint_download_links, prepare_weights
from .kokoro_assets import has_valid_kokoro_local_assets
from .model_sources import (
    ensure_kokoro_model_dir,
    ensure_moss_audio_tokenizer_dir,
    ensure_moss_model_dir,
    has_valid_moss_audio_tokenizer_assets,
    has_valid_moss_model_assets,
)
from .zipvoice.assets import ZipVoiceAssetManager

logger = logging.getLogger(__name__)


def _weight_target_missing(path: Path | None) -> bool:
    if path is not None:
        try:
            path.lstat()
        except FileNotFoundError:
            return True
        except OSError:
            pass
    return False


class ModelAssetService:
    """面向本地持久化资产和修复操作的模型无关视图。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self._download_lock = Lock()
        self._downloads: dict[str, str] = {}
        cuda_manifest = Path(__file__).with_name("zipvoice") / "assets_manifest_cuda.json"
        requested = str(getattr(cfg, "zipvoice_execution_provider", "cpu") or "cpu").strip().lower()
        self.zipvoice = ZipVoiceAssetManager(cfg, manifest_path=cuda_manifest if requested == "cuda" else None)

    def status(self, *, full_verify_zipvoice: bool = False, registry=None) -> dict[str, Any]:
        kokoro_dir = Path(self.cfg.model_dir).expanduser()
        moss_dir = Path(getattr(self.cfg, "moss_model_dir", None) or "/app/models/MOSS-TTS-Nano-100M-ONNX").expanduser()
        tokenizer_dir = Path(getattr(self.cfg, "moss_audio_tokenizer_model_dir", None) or "/app/models/MOSS-Audio-Tokenizer-Nano-ONNX").expanduser()
        models: dict[str, Any] = {
            "kokoro": {
                "engine": "kokoro",
                "path": str(kokoro_dir),
                "ready": has_valid_kokoro_local_assets(kokoro_dir, log=logger),
                "voice_count": len(self.cfg.get_voices()),
                "repair_supported": True,
            },
            "moss": {
                "engine": "moss",
                "path": str(moss_dir),
                "tokenizer_path": str(tokenizer_dir),
                "tts_assets_ready": has_valid_moss_model_assets(moss_dir, log=logger),
                "tokenizer_assets_ready": has_valid_moss_audio_tokenizer_assets(tokenizer_dir, log=logger),
                "repair_supported": True,
            },
            "zipvoice": self.zipvoice.status(full_verify=full_verify_zipvoice),
        }
        models["moss"]["ready"] = bool(models["moss"]["tts_assets_ready"] and models["moss"]["tokenizer_assets_ready"])
        enabled = {str(item) for item in getattr(self.cfg, "enabled_models", [])}
        required = {
            "kokoro" if "kokoro" in enabled else None,
            "moss" if any(item.startswith("moss") for item in enabled) else None,
            "zipvoice" if "zipvoice" in enabled else None,
        } - {None}
        if registry is not None:
            for model_id in sorted(enabled):
                native = registry.native_asset_status(model_id)
                if native is not None:
                    models[model_id] = native
                    required.add(model_id)
        return {
            "storage": {
                "models_root": str(Path(getattr(self.cfg, "zipvoice_model_root", "/app/models/zipvoice")).expanduser().parent),
                "prompts_root": str(Path(getattr(self.cfg, "zipvoice_profiles_dir", "/app/prompts/zipvoice")).expanduser().parent),
            },
            "enabled_required": sorted(required),
            "ready": all(bool(models[item].get("ready")) for item in required),
            "models": models,
        }

    def download_status(self) -> dict[str, str]:
        with self._download_lock:
            return self._downloads.copy()

    def queue_download(self, model_id, models, registry, schedule) -> bool:
        """Only install an absent, configured checkpoint for an enabled model."""
        guide = self.setup_guides(models, registry).get(model_id, {})
        if not guide.get("can_download"):
            return False
        settings = registry.native_settings_for(model_id)
        with self._download_lock:
            if self._downloads.get(model_id) == "running":
                return True
            self._downloads[model_id] = "running"
        schedule(self._download, model_id, settings)
        return True

    def _download(self, model_id, settings):
        try:
            prepare_weights(settings.weights_checkpoint, settings.weights, config=self.cfg)
        except Exception:
            logger.exception("Could not install model weights for %s", model_id)
            result = "failed"
        else:
            result = "complete"
        with self._download_lock:
            self._downloads[model_id] = result

    def setup_guides(self, models, registry) -> dict[str, dict[str, Any]]:
        guides = {}
        for model in models:
            reason = model.get("availability_reason")
            if model.get("available") is not False or not reason:
                continue
            model_id = model["id"]
            settings = registry.native_settings_for(model_id)
            if settings is None:
                continue
            guide: dict[str, Any] = {
                "provider_env": settings.provider_env,
                "library_env": settings.library_env,
                "weights_env": settings.weights_env,
            }
            if getattr(settings, "spec_env", None):
                guide["spec_env"] = settings.spec_env
            checkpoint = getattr(settings, "weights_checkpoint", None)
            if checkpoint and reason == "missing_weights" and _weight_target_missing(settings.weights):
                if self.cfg.model_source == "offline":
                    guide["offline"] = True
                else:
                    guide["can_download"] = True
                    guide["prepare_command"] = f"angevoice prepare-weights {model_id}"
            guides[model_id] = guide
        return guides

    @staticmethod
    def weight_distribution(models, registry) -> dict[str, dict[str, Any]]:
        """Admin-only download options remain discoverable even on installed models."""
        distribution = {}
        for model in models:
            model_id = model["id"]
            settings = registry.native_settings_for(model_id)
            checkpoint = getattr(settings, "weights_checkpoint", None)
            if checkpoint:
                distribution[model_id] = {
                    "weight_sources": checkpoint_download_links(checkpoint),
                    "weight_sha256": checkpoint.sha256,
                    "weight_format": settings.weights_format,
                    "weights_manual_only": getattr(settings, "weights_bundle_required", False),
                }
        return distribution

    @staticmethod
    def repair_target(model_id: str) -> str:
        model_id = str(model_id or "").strip().lower()
        if model_id in {"moss-nano-cpu", "moss-nano-cuda"}:
            return "moss"
        if model_id not in {"kokoro", "moss", "zipvoice"}:
            raise ValueError(f"不支持的模型资产修复目标: {model_id}")
        return model_id

    def repair(self, model_id: str) -> dict[str, Any]:
        model_id = self.repair_target(model_id)
        if model_id == "kokoro":
            path = ensure_kokoro_model_dir(self.cfg, logger=logger)
            return {"ok": bool(path and has_valid_kokoro_local_assets(Path(path), log=logger)), "model": model_id, "path": str(path or self.cfg.model_dir)}
        if model_id == "moss":
            model_path = ensure_moss_model_dir(self.cfg, logger=logger)
            tokenizer_path = ensure_moss_audio_tokenizer_dir(self.cfg, logger=logger)
            ok = has_valid_moss_model_assets(Path(model_path), log=logger) and has_valid_moss_audio_tokenizer_assets(Path(tokenizer_path), log=logger)
            return {"ok": bool(ok), "model": model_id, "path": str(model_path), "tokenizer_path": str(tokenizer_path)}
        result = self.zipvoice.ensure()
        return {"ok": bool(result.get("ready")), "model": model_id, "assets": result}
