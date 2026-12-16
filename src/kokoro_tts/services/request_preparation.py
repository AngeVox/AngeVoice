"""Shared synthesis preparation and adapter arguments for HTTP and streaming."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Callable

from fastapi import HTTPException

from ..contracts import GenerationParameters, StreamingRequest, SynthesisRequest, VoiceCondition
from ..text.frontend import cfg_with_tn_engine
from ..validation import prepare_text_for_synthesis, validate_text_input

if TYPE_CHECKING:
    from ..service_state import ServiceState


@dataclass(frozen=True)
class PreparedSynthesisRequest(SynthesisRequest):
    runtime_model_id: str = ""
    parent_request_id: str = ""
    worker_receipt: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class PreparedStreamingRequest(StreamingRequest):
    runtime_model_id: str = ""


class RequestPreparation:
    """Keep model resolution and request-scoped text policy together."""

    def __init__(self, state: ServiceState, model_id: str | None, text_normalization: str | None, request_id: str):
        self.state = state
        resolution = state.model_manager.resolve_enabled_model(model_id)
        self.model_id = resolution.canonical_id
        self.runtime_model_id = resolution.runtime_id
        self.request_id = request_id
        try:
            self.text_config = cfg_with_tn_engine(state.cfg, text_normalization)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def text(self, value: str, *, field_name: str = "text") -> str:
        return prepare_text_for_synthesis(
            value, self.text_config, model_id=self.model_id, field_name=field_name, request_id=self.request_id
        )

    def task_text(self, value: str, generation: GenerationParameters, *, streaming: bool = False) -> str:
        mode = generation.values.get("omni_mode", "speech")
        if streaming and mode != "speech":
            raise HTTPException(status_code=400, detail="音乐、音效及场景混合仅支持整段合成")
        if mode not in {"music", "sound"}:
            return self.text(value)
        # These are scene descriptions, not speech: keep punctuation, numbers and notation verbatim.
        limit = min(240, int(getattr(self.text_config, "max_text_length", 10000)))
        prompt = validate_text_input(value, max_length=limit)
        if any(ch in prompt for ch in ("<", ">", chr(0))):
            raise HTTPException(status_code=400, detail="描述不能包含模型控制字符")
        return prompt

    def resolve_condition(
        self, voice: str, *, prompt_audio_path: str | None, prompt_audio_id: str, prompt_text: str
    ) -> VoiceCondition:
        requested_voice = str(voice or "").strip()
        if not requested_voice:
            requested_voice = self.state.model_manager.default_voice_for(self.model_id)
        return self.state.voice_profiles.resolve_condition(
            self.model_id, requested_voice, prompt_audio_path=prompt_audio_path,
            prompt_audio_id=prompt_audio_id, prompt_text=prompt_text,
        )

    def prepare_condition(self, condition: VoiceCondition) -> VoiceCondition:
        if self.model_id == "zipvoice" and condition.prompt_text:
            return replace(condition, prompt_text=self.text(condition.prompt_text, field_name="prompt_text"))
        return condition

    def generation(self, parameter_source: Any, engine_params: dict[str, Any] | None) -> GenerationParameters:
        params = self.state.parameter_schema.parse(self.model_id, parameter_source, supplied=engine_params)
        if self.model_id == "zipvoice":
            # Keep admin-only settings out of the public parameter schema. The same snapshot
            # must form the cache identity and reach the already-running inference process.
            from ..zipvoice.runtime_common import generation_defaults

            params["zipvoice_generation"] = generation_defaults(self.state.cfg)
        return GenerationParameters(params)


def adapter_kwargs(
    method: Callable, request: SynthesisRequest | StreamingRequest, *,
    cancel_check: Callable[[], bool] | None = None, deadline: float | None = None,
) -> dict[str, Any]:
    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        return {}
    candidates = request.generation.as_dict()
    candidates["text_prepared"] = True
    if request.condition.prompt_audio_path:
        candidates["prompt_audio_path"] = request.condition.prompt_audio_path
    if request.condition.prompt_text:
        candidates["prompt_text"] = request.condition.prompt_text
        if request.model_id == "zipvoice":
            candidates["prompt_text_prepared"] = True
    if cancel_check is not None:
        candidates["cancel_check"] = cancel_check
    if "prompt_audio_id" in parameters:
        candidates["prompt_audio_id"] = request.condition.prompt_audio_id
    if deadline is not None and "deadline" in parameters:
        candidates["deadline"] = deadline
    accepts_any = any(item.kind == inspect.Parameter.VAR_KEYWORD for item in parameters.values())
    return {key: value for key, value in candidates.items() if accepts_any or key in parameters}
