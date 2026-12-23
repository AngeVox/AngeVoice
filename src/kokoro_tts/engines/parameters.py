"""动态引擎参数模式和向后兼容的值解析。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from fastapi import HTTPException

from .ming_asset_prompts import ASSET_KEYS, MUSIC_DURATION, MUSIC_FIELDS, SOUND_ENGLISH, asset_controls
from ..native_seed import COSYVOICE3_SEED, MING_OMNI_SEED, SEED_MAX


@dataclass(frozen=True)
class EngineParameter:
    key: str
    value_type: str
    label: str
    description: str
    default: Any = None
    minimum: int | float | None = None
    maximum: int | float | None = None
    advanced: bool = True
    required: bool = False
    strict_integer: bool = False
    choices: tuple[str, ...] = ()
    min_length: int | None = None
    max_length: int | None = None
    default_config_key: str = ""

    def as_dict(self) -> dict[str, Any]:
        payload = {
            "key": self.key,
            "type": self.value_type,
            "label": self.label,
            "description": self.description,
            "default": self.default,
            "advanced": self.advanced,
        }
        if self.required:
            payload["required"] = True
        if self.minimum is not None:
            payload["minimum"] = self.minimum
        if self.maximum is not None:
            payload["maximum"] = self.maximum
        if self.choices:
            payload["choices"] = list(self.choices)
        if self.min_length is not None:
            payload["min_length"] = self.min_length
        if self.max_length is not None:
            payload["max_length"] = self.max_length
        return payload


class EngineParameterSchema:
    """公共每引擎生成控件的单一注册表。

    路由提交通用映射，不再使用特定模型的辅助函数验证参数。
    旧版字段名保留为公共键以保持向后兼容。
    """

    def __init__(self, config=None):
        self._config = config
        self._schemas: dict[str, tuple[EngineParameter, ...]] = {
            "ming-omni": (
                EngineParameter("omni_mode", "enum", "生成类型", "语音、独立音乐/音效，或原生背景混合。",
                                default="speech", choices=("speech", "music", "sound", "speech_sound", "speech_music"), advanced=False),
                EngineParameter("omni_background", "string", "背景描述", "仅原生混合模式使用。",
                                max_length=160, advanced=False),
                EngineParameter("omni_snr_db", "integer", "人声／背景强弱", "越小通常背景越靠前，非精确混音音量。",
                                default=10, minimum=-10, maximum=30, strict_integer=True),
                EngineParameter("omni_style", "string", "音色描述", "不上传参考音频时，描述语音音色。",
                                max_length=240, advanced=False),
                EngineParameter(SOUND_ENGLISH, "string", "英文音效描述", "仅独立音效可用，填写后代替原描述；不会自动翻译。",
                                max_length=240, advanced=False),
                *(EngineParameter(key, "string", label, "仅用于独立音乐，可用中文填写。",
                                  max_length=120, advanced=False) for key, _, label in MUSIC_FIELDS),
                EngineParameter(MUSIC_DURATION, "integer", "最长时长（秒）", "独立音乐最长生成到此时长，可能提前结束。",
                                minimum=1, maximum=30, strict_integer=True, advanced=False),
                EngineParameter("omni_seed", "integer", "随机种子", "固定随机种子方便对比生成效果。",
                                default=MING_OMNI_SEED, minimum=0, maximum=SEED_MAX, strict_integer=True,
                                default_config_key="ming_omni_seed"),
            ),
            "cosyvoice3": (
                EngineParameter("cosyvoice3_seed", "integer", "随机种子", "固定随机种子方便对比生成效果。",
                                default=COSYVOICE3_SEED, minimum=0, maximum=SEED_MAX, strict_integer=True,
                                default_config_key="cosyvoice3_seed"),
            ),
            "zipvoice": (
                EngineParameter(
                    "zipvoice_num_steps", "integer", "采样步数",
                    "ZipVoice 推理采样步数。", default=8, minimum=1, maximum=32,
                    default_config_key="zipvoice_num_steps" if config is not None else "",
                ),
                EngineParameter(
                    "zipvoice_remove_long_sil", "boolean", "移除长静音",
                    "可选移除生成音频中的长内部静音。", default=False,
                    default_config_key="zipvoice_remove_long_sil" if config is not None else "",
                ),
            ),
        }

    def _default(self, spec: EngineParameter) -> Any:
        return getattr(self._config, spec.default_config_key, spec.default) if spec.default_config_key else spec.default

    def schema_for(self, model_id: str) -> list[dict[str, Any]]:
        specs = self._schemas.get(str(model_id or ""), ())
        return [{**spec.as_dict(), "default": self._default(spec)} for spec in specs]

    def schema_catalog(self) -> dict[str, list[dict[str, Any]]]:
        return {model_id: self.schema_for(model_id) for model_id in self._schemas}

    @staticmethod
    def _lookup(source: Mapping[str, Any] | Any, key: str) -> Any:
        if hasattr(source, "get"):
            return source.get(key)
        return None

    @staticmethod
    def _parse_bool(value: Any, key: str) -> bool | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return value
        normalized = str(value).strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        raise HTTPException(status_code=400, detail=f"{key} 必须为布尔值")

    @staticmethod
    def _parse_integer(value: Any, spec: EngineParameter) -> int:
        try:
            if spec.strict_integer and (isinstance(value, bool) or (isinstance(value, float) and not value.is_integer())):
                raise ValueError("non-integer value")
            parsed = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=f"{spec.key} 必须为整数") from exc
        below = spec.minimum is not None and parsed < spec.minimum
        above = spec.maximum is not None and parsed > spec.maximum
        if below or above:
            if spec.minimum is not None and spec.maximum is not None:
                detail = f"{spec.key} 必须在 {spec.minimum:g} 到 {spec.maximum:g} 之间"
            elif spec.minimum is not None:
                detail = f"{spec.key} 必须大于或等于 {spec.minimum:g}"
            else:
                detail = f"{spec.key} 必须小于或等于 {spec.maximum:g}"
            raise HTTPException(status_code=400, detail=detail)
        return parsed

    @staticmethod
    def _parse_string(value: Any, spec: EngineParameter) -> str:
        if not isinstance(value, str):
            raise HTTPException(status_code=400, detail=f"{spec.key} 必须为文本")
        parsed = value.strip()
        if spec.min_length is not None and len(parsed) < spec.min_length:
            raise HTTPException(status_code=400, detail=f"{spec.key} 长度不能少于 {spec.min_length}")
        if spec.max_length is not None and len(parsed) > spec.max_length:
            raise HTTPException(status_code=400, detail=f"{spec.key} 长度不能超过 {spec.max_length}")
        return parsed

    @staticmethod
    def _parse_enum(value: Any, spec: EngineParameter) -> str:
        if not isinstance(value, str):
            raise HTTPException(status_code=400, detail=f"{spec.key} 必须为文本选项")
        parsed = value.strip()
        if parsed not in spec.choices:
            choices = ", ".join(spec.choices)
            raise HTTPException(status_code=400, detail=f"{spec.key} 必须是以下选项之一：{choices}")
        return parsed

    def _collect_values(self, available, source, supplied) -> dict[str, Any]:
        """非空通用参数覆盖旧字段；未知字段不参与类型校验。"""
        raw: dict[str, Any] = {}
        for values in (source, supplied):
            if values is None:
                continue
            for key in available:
                value = self._lookup(values, key)
                if value is not None and value != "":
                    raw[key] = value
        return raw

    def parse(self, model_id: str, source: Mapping[str, Any] | Any | None = None, *, supplied: Mapping[str, Any] | None = None) -> dict[str, Any]:
        specs = self._schemas.get(str(model_id or ""), ())
        available = {item.key: item for item in specs}
        raw = self._collect_values(available, source, supplied)
        for spec in specs:
            # Snapshot runtime defaults before cache lookup and dispatch to a resident worker.
            if spec.default_config_key and spec.key not in raw:
                raw[spec.key] = self._default(spec)
            if spec.required and not str(raw.get(spec.key) or "").strip():
                raise HTTPException(status_code=400, detail=f"{spec.key} 为必填参数")
        parsed: dict[str, Any] = {}
        for key, value in raw.items():
            spec = available[key]
            if spec.value_type == "boolean":
                parsed_value = self._parse_bool(value, key)
                if parsed_value is not None:
                    parsed[key] = parsed_value
            elif spec.value_type == "integer":
                parsed[key] = self._parse_integer(value, spec)
            elif spec.value_type == "string":
                parsed[key] = self._parse_string(value, spec)
            elif spec.value_type == "enum":
                parsed[key] = self._parse_enum(value, spec)
        return self._model_values(model_id, parsed)

    @staticmethod
    def _model_values(model_id, parsed):
        if model_id == "ming-omni":
            try:
                asset_controls(parsed.get("omni_mode", "speech"), parsed)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            parsed = {k: v for k, v in parsed.items() if k not in ASSET_KEYS or v != ""}
        return parsed
