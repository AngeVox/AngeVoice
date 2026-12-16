"""统一管理已保存音色档案和音色条件解析。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

from fastapi import HTTPException

from ..contracts import VoiceCondition, VoiceConditionKind
from ..engines.capabilities import capabilities_for
from ..engines.cosyvoice3_assets import REFERENCE_MAX_SECONDS
from ..engines.registry import EngineRegistry
from ..prompt_audio import validate_clone_reference, validate_reference_audio_duration
from ..reference_profiles import ReferenceAudioChanged, ReferenceVoiceProfileStore
from ..validation import prepare_text_for_synthesis
from ..zipvoice.profiles import ZipVoiceProfileStore


SHARED_LIBRARY = "shared"
SHARED_RECORDING_MAX_SECONDS = 30.0


class VoiceProfileService:
    """集中管理各产品模型暴露的持久化参考音色。

    ZipVoice 是第一个支持保存音色的适配器。这里把映射放在服务层，
    方便后续模型注册自己的存储实现，而不需要在路由里增加分支。
    """

    def __init__(self, cfg, cosyvoice3_settings=None):
        self.cfg = cfg
        self._stores: dict[str, Any] = {}
        self._requires_reference: set[str] = set()
        self._recommended_prompts: dict[str, tuple[str, ...]] = {}
        legacy = ZipVoiceProfileStore(cfg)
        self.register_store("zipvoice", legacy, requires_reference=True)
        # A sibling of the legacy store, inside the existing persistent prompts mount.
        shared_root = legacy.root.with_name(f"{legacy.root.name}.shared")
        self._shared = ReferenceVoiceProfileStore(shared_root, engine=SHARED_LIBRARY, label="共用音色库")
        if cosyvoice3_settings is not None and "cosyvoice3" in getattr(cfg, "enabled_models", ()):
            store = ReferenceVoiceProfileStore(cosyvoice3_settings.profiles_dir, engine="cosyvoice3", label="CosyVoice 3")
            self.register_store("cosyvoice3", store, requires_reference=True)

    def register_store(self, engine_id: str, store: Any, *, requires_reference: bool = False) -> None:
        """注册支持保存音色的适配器。"""
        engine = str(engine_id or "").strip().lower()
        if not engine:
            raise ValueError("engine_id 不能为空")
        self._stores[engine] = store
        if requires_reference:
            self._requires_reference.add(engine)
        else:
            self._requires_reference.discard(engine)

    def register_recommended_prompts(self, engine_id: str, prompts: list[str] | tuple[str, ...]) -> None:
        """注册可选的 UI 录音提示文本。"""
        engine = str(engine_id or "").strip().lower()
        if not self.supports_profiles(engine):
            raise ValueError(f"模型不支持保存音色：{engine_id}")
        self._recommended_prompts[engine] = tuple(str(item).strip() for item in prompts if str(item).strip())

    def recommended_prompts(self, engine_id: str) -> list[str]:
        engine = str(engine_id or "").strip().lower()
        self.store_for(engine)
        return list(self._recommended_prompts.get(engine, ()))

    def supported_engines(self) -> tuple[str, ...]:
        return tuple(self._stores)

    def supports_profiles(self, engine_id: str) -> bool:
        engine = str(engine_id or "").strip().lower()
        return engine == SHARED_LIBRARY or engine in self._stores

    def store_for(self, engine_id: str):
        engine = str(engine_id or "").strip().lower()
        if engine == SHARED_LIBRARY:
            return self._shared
        store = self._stores.get(engine)
        if store is None:
            raise ValueError(f"模型不支持保存音色：{engine_id}")
        return store

    def list(self, engine_id: str) -> list[dict[str, Any]]:
        return self.store_for(engine_id).list()

    def load(self, engine_id: str, voice_id: str) -> dict[str, Any] | None:
        return self.store_for(engine_id).load(voice_id)

    def load_snapshot(self, engine_id: str, voice_id: str) -> tuple[dict[str, Any], bytes] | None:
        # PCM16 normalization can double the uploaded size (for example, PCM8).
        return self.store_for(engine_id).load_snapshot(voice_id, max_bytes=2 * self.upload_limit_bytes(engine_id) + 4096)

    def save(self, engine_id: str, *, replace_version: str | None = None, **kwargs) -> dict[str, Any]:
        engine = str(engine_id or "").strip().lower()
        if engine == SHARED_LIBRARY:
            if replace_version is not None:
                raise ValueError("共用音色库不支持替换录音")
            return self._shared.save(**kwargs, create_only=True)
        if replace_version is not None:
            kwargs.update(create_only=False, replace_version=replace_version)
        if engine == "zipvoice" and "prompt_text" in kwargs:
            kwargs["prompt_text"] = prepare_text_for_synthesis(
                kwargs.get("prompt_text"), self.cfg, model_id=engine, field_name="prompt_text"
            )
        return self.store_for(engine).save(**kwargs)

    def delete(self, engine_id: str, voice_id: str) -> bool:
        return self.store_for(engine_id).delete(voice_id)

    def update_metadata(self, engine_id: str, voice_id: str, **kwargs) -> dict[str, Any]:
        return self.store_for(engine_id).update_metadata(voice_id, **kwargs)

    def verify(self, engine_id: str, voice_id: str | None = None) -> dict[str, Any]:
        return self.store_for(engine_id).verify(voice_id)

    def upload_limit_bytes(self, engine_id: str) -> int:
        name = f"{str(engine_id or '').strip().lower()}_prompt_upload_max_bytes"
        return int(getattr(self.cfg, name, getattr(self.cfg, "voice_upload_max_bytes", 10 * 1024 * 1024)))

    def reference_max_seconds(self, engine_id: str) -> float:
        if engine_id == SHARED_LIBRARY:
            return SHARED_RECORDING_MAX_SECONDS
        key = engine_id.strip().lower().replace("-", "_")
        name = f"{key}_prompt_audio_max_seconds"
        default = REFERENCE_MAX_SECONDS if engine_id == "cosyvoice3" else 8.0
        return float(getattr(self.cfg, name, default))

    def validate_reference(self, engine_id: str, source: str | Path | BinaryIO) -> float:
        """Apply the model's recording requirements before synthesis or storage."""
        validator = (validate_clone_reference if engine_id in {"cosyvoice3", "ming-omni", SHARED_LIBRARY}
                     else validate_reference_audio_duration)
        limit = self.reference_max_seconds(engine_id)
        # MOSS uses zero to disable duration limiting. Still inspect the recording.
        if engine_id == "moss" and limit == 0:
            limit = float("inf")
        return validator(source, max_seconds=limit)

    def _profile_source(self, target: str, value: str) -> tuple[str, str]:
        _, source, voice_id = value.split(":", 2) if value.count(":") == 2 else ("", "", "")
        enabled = {EngineRegistry.resolve(item).canonical_id for item in getattr(self.cfg, "enabled_models", ())}
        target_supports_clone = target in self._stores or capabilities_for(target, self.cfg).voice_clone_supported
        source_available = source == SHARED_LIBRARY or (source in enabled and source in self._stores)
        if not (voice_id and target_supports_clone and source_available):
            raise HTTPException(status_code=400, detail="请选择已启用模型的音色")
        return source, voice_id

    def _saved_condition(self, engine_id: str, source: str, voice_id: str, *, shared: bool) -> VoiceCondition:
        try:
            snapshot = self.load_snapshot(source, voice_id)
        except ReferenceAudioChanged as exc:
            raise HTTPException(status_code=409, detail="保存音色的录音与档案不一致，请重新选择或保存") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if snapshot is None:
            raise HTTPException(status_code=400, detail="所选保存音色不存在，请重新选择或改用临时参考音频")
        profile, content = snapshot
        identity = voice_id
        if shared:
            identity = f"{source}:{voice_id}"
            self.validate_reference(engine_id, BytesIO(content))
        return VoiceCondition(
            kind=VoiceConditionKind.SAVED_PROFILE,
            engine_id=engine_id,
            voice_id="" if shared else voice_id,
            prompt_audio_path=str(profile["reference_audio_path"]),
            prompt_audio_id=f"profile:{identity}:{profile.get('reference_audio_sha256', '')}",
            prompt_text="" if engine_id == "moss" else str(profile.get("prompt_text", "")),
            revision=str(profile.get("revision", "")),
            reference_snapshot=content,
        )

    def resolve_condition(
        self,
        engine_id: str,
        voice_id: str = "",
        *,
        prompt_audio_path: str | None = None,
        prompt_audio_id: str = "",
        prompt_text: str = "",
    ) -> VoiceCondition:
        engine_id = str(engine_id or "").strip().lower()
        voice_id = str(voice_id or "").strip()
        # MOSS conditions on the recording alone. Shared clients may send a
        # transcript, but it is neither a runtime argument nor a cache input.
        prompt_text = "" if engine_id == "moss" else str(prompt_text or "").strip()

        if voice_id.startswith("profile:"):
            if prompt_audio_path or prompt_text:
                raise HTTPException(status_code=400, detail="已保存音色和临时参考录音不能同时使用")
            source, local_id = self._profile_source(engine_id, voice_id)
            return self._saved_condition(engine_id, source, local_id, shared=True)
        if self.supports_profiles(engine_id) and voice_id:
            return self._saved_condition(engine_id, engine_id, voice_id, shared=False)

        if prompt_audio_path:
            if engine_id in self._requires_reference and not prompt_text:
                raise HTTPException(status_code=400, detail="当前模型的临时克隆需要填写参考文本")
            return VoiceCondition(
                kind=VoiceConditionKind.UPLOADED_REFERENCE,
                engine_id=engine_id,
                voice_id=voice_id,
                prompt_audio_path=prompt_audio_path,
                prompt_audio_id=str(prompt_audio_id or ""),
                prompt_text=prompt_text,
            )

        if engine_id in self._requires_reference:
            raise HTTPException(status_code=400, detail="当前模型需要上传参考音频并填写参考文本，或选择已保存音色")
        return VoiceCondition(kind=VoiceConditionKind.PRESET, engine_id=engine_id, voice_id=voice_id)
