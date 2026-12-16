"""Keep CosyVoice opt-in and preserve existing voice profile storage."""

from base64 import b64encode
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from wave import open as open_wav

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from kokoro_tts import prompt_audio
from kokoro_tts.config import TTSConfig
from kokoro_tts.engines.adapters.cosyvoice3 import _CosyVoice3Worker
from kokoro_tts.engines.cosyvoice3_assets import CosyVoice3Settings
from kokoro_tts.engines.registry import EngineRegistry
from kokoro_tts.routes.status_parts.models import model_capabilities
from kokoro_tts.server import create_app
from kokoro_tts.services.voice_profile_service import VoiceProfileService


def test_cosyvoice3_catalog_is_opt_in_and_advertises_segmented_stream(monkeypatch, tmp_path):
    monkeypatch.setenv("COSYVOICE3_EXECUTION_PROVIDER", "cuda")
    monkeypatch.setenv("COSYVOICE3_WEIGHTS_PATH", str(tmp_path / "cosyvoice.gguf"))
    cfg = SimpleNamespace(enabled_models=["kokoro"], default_model="kokoro", device="cpu")
    assert [item.id for item in EngineRegistry().list_specs(cfg)] == ["kokoro"]
    cfg.enabled_models.append("cosyvoice3")
    registry = EngineRegistry(enable_cosyvoice3=True)
    spec = registry.list_specs(cfg)[1]
    assert spec.provider == "cuda"
    assert spec.process_isolated
    assert registry.cosyvoice3_settings.weights == tmp_path / "cosyvoice.gguf"
    capabilities = registry.capabilities_for(spec, cfg)
    assert capabilities.supports_saved_voice_profiles
    assert capabilities.stream_mode == "segmented"
    cfg.stream_enabled = cfg.stream_binary_enabled = True
    public = model_capabilities({"id": spec.id, "default_voice": "", **capabilities.as_dict()}, cfg)
    assert public["default_voice"] == ""
    assert public["supports_stream"]
    assert public["supports_binary_stream"]


def test_cosyvoice3_profiles_keep_reference_and_transcript_paired(tmp_path):
    cfg = SimpleNamespace(enabled_models=["zipvoice", "cosyvoice3"], zipvoice_profiles_dir=tmp_path / "zipvoice")
    service = VoiceProfileService(cfg, CosyVoice3Settings(profiles_dir=tmp_path / "cosyvoice3"))
    first = service.save("cosyvoice3", voice_id="sample", prompt_text="第一段。", audio_bytes=b"first")
    initial = service.resolve_condition("cosyvoice3", "sample")
    with pytest.raises(FileExistsError):
        service.save("cosyvoice3", voice_id="sample", prompt_text="第二段。", audio_bytes=b"second")
    assert Path(initial.prompt_audio_path).read_bytes() == b"first"
    updated = service.save(
        "cosyvoice3", voice_id="sample", prompt_text="第二段。", audio_bytes=b"second",
        replace_version=first["edit_version"],
    )
    condition = service.resolve_condition("cosyvoice3", "sample")

    assert initial.revision == first["revision"] != updated["revision"] == condition.revision
    assert condition.prompt_text == "第二段。"
    assert Path(condition.prompt_audio_path).read_bytes() == b"second"
    assert not Path(initial.prompt_audio_path).exists()
    assert service.verify("cosyvoice3", "sample")["ready"]
    assert service.list("zipvoice") == []
    with pytest.raises(HTTPException, match="临时克隆"):
        service.resolve_condition("cosyvoice3", prompt_audio_path="reference.wav")


@pytest.mark.parametrize(
    ("channels", "samples", "expected"),
    [
        (3, 8000, "单声道或双声道"),
        (1, 8000 * 16, "最长支持 15 秒"),
    ],
)
def test_cosyvoice3_rejects_invalid_reference_before_synthesis_on_every_entry(
    monkeypatch, tmp_path, channels, samples, expected,
):
    profile_dir = tmp_path / "cosyvoice3"
    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("COSYVOICE3_PROFILES_DIR", str(profile_dir))
    monkeypatch.setattr(prompt_audio, "prompt_audio_temp_dir", lambda: upload_dir)
    app = create_app(config=TTSConfig(
        enabled_models=["kokoro", "cosyvoice3"], default_model="kokoro", stream_enabled=True,
        model_idle_timeout_seconds=0, output_dir=tmp_path / "outputs",
    ))
    state = app.state.angevoice
    http_build = Mock(wraps=state.synthesis.build_request)
    ws_build = Mock(wraps=state.streaming.build_request)
    monkeypatch.setattr(state.synthesis, "build_request", http_build)
    monkeypatch.setattr(state.streaming, "build_request", ws_build)

    buffer = BytesIO()
    with open_wav(buffer, "wb") as handle:
        handle.setparams((channels, 2, 8000, 0, "NONE", "not compressed"))
        handle.writeframes(bytes(samples * channels * 2))
    recording = buffer.getvalue()
    form = {"text": "开始合成。", "model": "cosyvoice3", "prompt_text": "参考文字。", "voice_id": "example"}
    with TestClient(app) as client:
        results = [
            client.post(path, data=form, files={"prompt_audio": ("sample.wav", recording, "audio/wav")})
            for path in ("/api/tts", "/v1/reference-audio/cosyvoice3/preview", "/v1/voice-profiles/cosyvoice3")
        ]
        for result in results:
            assert result.status_code == 400
        detail = results[0].json()["detail"]
        assert expected in detail
        assert all(result.json()["detail"] == detail for result in results)

        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({**form, "prompt_audio_data": b64encode(recording).decode("ascii")})
            frame = ws.receive_json()
            assert frame["type"] == "error"
            assert frame["message"] == detail
            assert ws.receive()["type"] == "websocket.close"

    http_build.assert_not_called()
    ws_build.assert_not_called()
    assert not list(upload_dir.iterdir())
    assert state.voice_profiles.list("cosyvoice3") == []


@pytest.mark.parametrize("stop_after_first", [False, True])
def test_cosyvoice3_yields_first_sentence_and_reuses_one_decoded_reference(monkeypatch, stop_after_first):
    worker = _CosyVoice3Worker(SimpleNamespace(), CosyVoice3Settings())
    reference_pcm = object()
    decodes = []
    renders = []
    cancelled = False

    def decode(reference):
        decodes.append(reference)
        return reference_pcm

    def render(text, *, speed, prompt_text, reference_pcm, seed):
        assert seed == 0
        renders.append((text, speed, prompt_text, reference_pcm))
        return np.full(40, 0.1, dtype=np.float32)

    monkeypatch.setattr(worker, "_decode_reference", decode)
    monkeypatch.setattr(worker, "_render", render)
    stream = worker.synthesize_stream(
        text="窗外下着小雨。我们明天再出发。", speed=1.1, reference=b"sample",
        prompt_text="对应原文。", fmt="pcm_s16le", seed=0, cancel_check=lambda: cancelled,
    )

    assert next(stream)["segments"] == 2
    assert not renders
    first = next(stream)
    assert first["type"] == "audio" and first["segment_index"] == 0
    assert first["format"] == "pcm_s16le"
    assert renders == [("窗外下着小雨。", 1.1, "对应原文。", reference_pcm)]
    cancelled = stop_after_first
    if stop_after_first:
        assert list(stream) == [{"type": "cancelled"}]
        assert len(renders) == 1
    else:
        second, done = list(stream)
        assert second["type"] == "audio" and second["segment_index"] == 1
        assert done["type"] == "done" and done["total_audio_chunks"] == 2
        assert renders[-1] == ("我们明天再出发。", 1.1, "对应原文。", reference_pcm)
    assert decodes == [b"sample"]


def test_shared_profile_preserves_source_and_checks_target_limit(tmp_path):
    cfg = TTSConfig(enabled_models=["zipvoice", "cosyvoice3", "ming-omni", "moss"],
                    zipvoice_profiles_dir=tmp_path / "zipvoice", ming_omni_prompt_audio_max_seconds=1.0)
    service = VoiceProfileService(cfg, CosyVoice3Settings(profiles_dir=tmp_path / "cosyvoice3"))
    buffer = BytesIO()
    with open_wav(buffer, "wb") as handle:
        handle.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        handle.writeframes(bytes(2 * 32000))
    service.save("cosyvoice3", voice_id="sample", prompt_text="录音原文。", audio_bytes=buffer.getvalue())
    ref = "profile:cosyvoice3:sample"
    clone = service.resolve_condition("zipvoice", ref)
    assert clone.prompt_text == "录音原文。" and clone.engine_id == "zipvoice"
    assert Path(clone.prompt_audio_path).read_bytes() == buffer.getvalue()
    assert service.list("zipvoice") == []
    assert service.resolve_condition("moss", ref).prompt_text == ""
    with pytest.raises(HTTPException, match="最长支持 1 秒"):
        service.resolve_condition("ming-omni", ref)
    with pytest.raises(HTTPException):
        service.resolve_condition("kokoro", ref)
    with pytest.raises(HTTPException):
        service.resolve_condition("zipvoice", ref, prompt_audio_path="other.wav")
    cfg.enabled_models.remove("cosyvoice3")
    with pytest.raises(HTTPException):
        service.resolve_condition("zipvoice", ref)


def test_preload_choices_use_enabled_public_ids_and_optional_groups():
    from kokoro_tts.admin_config import schema_payload

    cfg = TTSConfig(enabled_models=["kokoro", "moss-nano-cuda", "zipvoice", "ming-omni"])
    schema = schema_payload(cfg)
    fields = {field["key"]: field for field in schema["fields"]}
    assert [item["value"] for item in fields["startup_preload_model"]["choices"]] == [
        "kokoro", "moss", "zipvoice", "ming-omni",
    ]
    assert "cosyvoice3_prompt_audio_max_seconds" not in fields
    assert fields["ming_omni_prompt_audio_max_seconds"]["max"] == 8


@pytest.mark.parametrize(("model", "key", "setting", "factory"), [
    ("cosyvoice3", "cosyvoice3_seed", "cosyvoice3_seed", 1986),
    ("ming-omni", "omni_seed", "ming_omni_seed", 42),
])
def test_native_seed_follows_live_default_preserves_explicit_zero_and_rejects_fractions(
    model, key, setting, factory,
):
    from kokoro_tts.admin_config import apply_admin_config_values
    cfg = TTSConfig()
    schema = EngineRegistry(parameter_config=cfg).parameter_schema
    assert schema.parse(model)[key] == factory
    apply_admin_config_values(cfg, {setting: 73})
    assert next(item["default"] for item in schema.schema_for(model) if item["key"] == key) == 73
    assert schema.parse(model)[key] == 73
    assert schema.parse(model, {key: "27"}, supplied={key: 0})[key] == 0
    for invalid in (True, 1.5, -1, 2147483648):
        with pytest.raises(ValueError):
            apply_admin_config_values(cfg, {setting: invalid})
        with pytest.raises(HTTPException):
            schema.parse(model, supplied={key: invalid})
    assert schema.parse(model)[key] == 73
