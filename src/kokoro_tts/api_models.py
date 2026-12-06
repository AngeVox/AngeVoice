"""Pydantic request/response models for AngeVoice HTTP APIs."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TTSRequest(BaseModel):
    """OpenAI-compatible speech request.

    ``input`` is the OpenAI-compatible field name. ``text`` remains accepted as
    an alias for older local clients.
    """

    model: str = Field(default="kokoro", description="Product model id, for example kokoro or moss; legacy MOSS IDs remain accepted")
    input: str = Field(..., min_length=1, description="Text to synthesize", alias="text")
    voice: str = Field(default="", description="Voice name. Omit to use the selected model's configured preset, if available.")
    speed: float = Field(default=1.0, ge=0.5, le=2.0, description="Speed")
    response_format: str = Field(default="wav", description="wav, pcm, or FFmpeg formats mp3/ogg_opus/telegram_voice/m4a when enabled")
    response_encoding: str = Field(
        default="binary",
        description="binary for audio bytes, or base64/json for a JSON payload containing a data URL",
    )
    emotion: str | None = Field(
        default=None,
        description="Reserved for future/provider-specific emotion control. Unsupported engines ignore it.",
    )
    emotion_strength: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Reserved normalized emotion strength for future/provider-specific engines.",
    )
    style_prompt: str | None = Field(
        default=None,
        description="Reserved style instruction for engines that support style/emotion prompts.",
    )
    zipvoice_num_steps: int | None = Field(default=None, ge=1, le=32, description="ZipVoice sampling steps; default is 8")
    zipvoice_remove_long_sil: bool | None = Field(default=None, description="ZipVoice optional removal of long inner silences")
    engine_params: dict[str, Any] | None = Field(
        default=None,
        description="Model-specific generation controls keyed by the model parameter schema; legacy top-level ZipVoice fields remain accepted.",
    )
    text_normalization: str | None = Field(
        default=None,
        description="Request-scoped text normalization: wetext, legacy, off, or default. Omit to use server config.",
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")
