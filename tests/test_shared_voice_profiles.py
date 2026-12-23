"""Shared voice library: one reference, model-specific preparation, legacy isolation."""

from io import BytesIO
from pathlib import Path
import wave

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.contracts import VoiceConditionKind
from kokoro_tts.server import create_app


def wav(seconds=2):
    out = BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0\0" * (16000 * seconds))
    return out.getvalue()


@pytest.mark.parametrize(("model", "limit"), [("cosyvoice3", 15), ("ming-omni", 8), ("zipvoice", 15)])
def test_reference_limit_matches_catalog_and_validation(tmp_path, model, limit):
    from kokoro_tts.engines.capabilities import capabilities_for
    from kokoro_tts.services.voice_profile_service import VoiceProfileService

    cfg = TTSConfig(zipvoice_profiles_dir=tmp_path / "zipvoice")
    profiles = VoiceProfileService(cfg)
    key = model.replace("-", "_") + "_prompt_audio_max_seconds"
    if model != "zipvoice":
        setattr(cfg, key, 60)
    assert profiles.reference_max_seconds(model) == capabilities_for(model, cfg).reference_max_seconds == limit
    setattr(cfg, key, 2)
    assert capabilities_for(model, cfg).reference_max_seconds == 2
    with pytest.raises(HTTPException):
        profiles.validate_reference(model, BytesIO(wav(3)))


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("COSYVOICE3_PROFILES_DIR", str(tmp_path / "cosyvoice3"))
    cfg = TTSConfig(
        enabled_models=["kokoro", "moss-nano-cpu", "zipvoice-distill", "cosyvoice3", "ming-omni"],
        zipvoice_profiles_dir=tmp_path / "zipvoice",
        model_idle_timeout_seconds=0,
        api_key="qa-shared-library-only",
        api_key_file=tmp_path / "api-key",
        credentials_dir=tmp_path / "credentials",
        admin_credentials_file=tmp_path / "credentials" / "admin-credentials.json",
        model_dir=tmp_path / "models",
        runtime_config_file=tmp_path / "config.json",
    )
    app = create_app(config=cfg)
    with TestClient(app) as client:
        yield client, {"Authorization": "Bearer " + cfg.api_key}, app.state.angevoice


def test_one_saved_reference_serves_all_clone_transports(workbench):
    client, auth, state = workbench
    form = {"voice_id": "example", "name": "Shared test", "prompt_text": "参考文本。"}
    files = {"reference_audio": ("ref.wav", wav(), "audio/wav")}
    url = "/v1/voice-profiles/shared"
    assert client.post(url, data=form, files=files).status_code == 401
    saved = client.post(url, data=form, files=files, headers=auth)
    assert saved.status_code == 200, saved.text
    assert saved.json()["profile"]["duration_seconds"] == 2
    assert client.post(url, data=form, files=files, headers=auth).status_code == 409
    blocked = {**form, "replace_version": saved.json()["profile"]["edit_version"]}
    assert client.post(url, data=blocked, files=files, headers=auth).status_code == 400
    listed = client.get("/v1/voice-profiles?engine=shared", headers=auth).json()["profiles"]
    assert [x["voice_id"] for x in listed] == ["example"]
    assert client.get("/v1/voice-profiles?engine=zipvoice", headers=auth).json()["profiles"] == []
    assert client.get(url + "/example/reference.wav", headers=auth).status_code == 200
    assert client.patch(url + "/example", json={"name": "Renamed"}, headers=auth).status_code == 200

    seen_paths = set()
    for model in ("moss", "zipvoice", "cosyvoice3", "ming-omni"):
        args = dict(text="用这段参考朗读。", model_id=model, voice="profile:shared:example", speed=1.0)
        hp = state.synthesis.build_request(response_format="wav", **args).condition
        ws = state.streaming.build_request(audio_format="pcm_s16le", binary=False, **args).condition
        assert hp == ws
        assert hp.kind == VoiceConditionKind.SAVED_PROFILE
        assert hp.prompt_text == ("" if model == "moss" else form["prompt_text"])
        assert hp.prompt_audio_id.startswith("profile:shared:example:")
        seen_paths.add(hp.prompt_audio_path)
    assert len(seen_paths) == 1
    assert Path(seen_paths.pop()).parent.parent.name == "zipvoice.shared"
    assert state.voice_profiles.resolve_condition("moss", "MOSS-built-in").kind == VoiceConditionKind.PRESET
    with pytest.raises(HTTPException):
        state.voice_profiles.resolve_condition("kokoro", "profile:shared:example")
    with pytest.raises(HTTPException):
        state.voice_profiles.resolve_condition("ming-omni", "profile:shared:example", prompt_text="duplicate")
    assert client.delete(url + "/example", headers=auth).json()["deleted"]
    assert client.get("/v1/voice-profiles?engine=shared", headers=auth).json()["profiles"] == []


@pytest.mark.parametrize("engine", ["zipvoice", "cosyvoice3"])
def test_model_voice_create_and_explicit_recording_replacement(workbench, engine):
    client, auth, state = workbench
    url = f"/v1/voice-profiles/{engine}"
    save_url = "/v1/zipvoice/profiles" if engine == "zipvoice" else url
    form = {"voice_id": "demo", "name": "Original", "prompt_text": "参考原文。"}

    def upload(path, fields, seconds=3):
        files = {"reference_audio": ("ref.wav", wav(seconds), "audio/wav")}
        return client.post(path, data=fields, files=files, headers=auth)

    original = upload(url, form, 2).json()["profile"]
    audio = Path(state.voice_profiles.load(engine, "demo")["reference_audio_path"])
    before = audio.read_bytes()
    other = {**form, "name": "Other", "prompt_text": "换一段。"}
    assert upload(url, other).status_code == 409
    assert upload(save_url, other).status_code == 409
    assert client.get(f"/v1/voice-profiles?engine={engine}", headers=auth).json()["profiles"] == [original]
    assert audio.read_bytes() == before

    metadata = {"name": "Renamed", "tags": ["a"], "description": "keep"}
    edited = client.patch(url + "/demo", json=metadata, headers=auth).json()["profile"]
    stale = {**other, "replace_version": original["edit_version"]}
    assert upload(save_url, stale).status_code == 409
    assert audio.read_bytes() == before
    replace = {**other, "replace_version": edited["edit_version"]}
    saved = upload(save_url, replace).json()["profile"]
    assert all(saved[k] == v for k, v in metadata.items())
    assert saved["prompt_text"] == other["prompt_text"]
    assert saved["reference_audio_sha256"] != original["reference_audio_sha256"]
    assert upload(save_url, replace, 2).status_code == 409
    assert state.voice_profiles.verify(engine, "demo")["ready"]
    assert client.delete(url + "/demo", headers=auth).json()["deleted"]
    assert upload(url, {**form, "replace_version": saved["edit_version"]}).status_code == 409
    assert not audio.parent.exists()


def test_storage_validation_is_separate_from_engine_limits(workbench):
    client, auth, state = workbench
    url = "/v1/voice-profiles/shared"
    files = {"reference_audio": ("ref.wav", wav(9), "audio/wav")}
    assert client.post(url, data={"voice_id":"long"}, files=files, headers=auth).status_code == 400
    saved = client.post(url, data={"voice_id":"long", "prompt_text":"参考。"}, files=files, headers=auth)
    assert saved.status_code == 200, saved.text
    assert state.voice_profiles.resolve_condition("cosyvoice3", "profile:shared:long").kind == VoiceConditionKind.SAVED_PROFILE
    with pytest.raises(HTTPException) as error:
        state.voice_profiles.resolve_condition("ming-omni", "profile:shared:long")
    assert error.value.status_code == 400
    assert "8 秒" in error.value.detail

    def capability():
        response = client.get("/v1/tts/capabilities?include_voices=false", headers=auth)
        return next(m for m in response.json()["models"] if m["id"] == "moss")

    assert capability()["reference_max_seconds"] == 8
    with pytest.raises(HTTPException, match="8 秒"):
        state.voice_profiles.resolve_condition("moss", "profile:shared:long")
    state.cfg.moss_prompt_audio_max_seconds = 0
    assert not capability()["reference_max_seconds"]
    assert state.voice_profiles.resolve_condition("moss", "profile:shared:long").prompt_text == ""
    with pytest.raises(HTTPException):
        state.voice_profiles.validate_reference("moss", BytesIO(b"not audio"))


def test_disabled_stream_cannot_advertise_binary_audio(workbench):
    client, auth, state = workbench
    state.cfg.stream_enabled = False
    state.cfg.stream_binary_enabled = True
    response = client.get("/v1/tts/capabilities?include_voices=false", headers=auth)
    models = response.json()["models"]
    assert models and all(not m["supports_stream"] and not m["supports_binary_stream"] for m in models)


def test_shared_ming_scene_reaches_worker_and_partitions_cache(workbench, monkeypatch):
    import json
    from contextlib import nullcontext
    from unittest.mock import Mock

    import numpy as np
    from kokoro_tts.engines.adapters.ming_omni import _Worker

    client, auth, state = workbench
    saved = client.post("/v1/voice-profiles/shared", headers=auth,
                        data={"voice_id": "scene", "name": "QA", "prompt_text": "参考文本。"},
                        files={"reference_audio": ("ref.wav", wav(), "audio/wav")})
    assert saved.status_code == 200
    adapter = state.model_manager.get_engine("ming-omni", load=False)
    monkeypatch.setattr(state.model_manager, "borrow", lambda _: nullcontext(adapter))
    worker = _Worker(adapter.settings, adapter.cfg)
    captions = []

    def render(operation, payload, **kwargs):
        assert operation == "synthesize_array"
        assert payload["mode"] == "speech_sound"
        _, opts, pcm = worker._prepare(**payload)
        assert pcm is not None
        captions.append(json.loads(opts["omni_caption_json"])["audio_sequence"][0]["BGM"])
        return np.zeros(44100, dtype=np.float32)

    monkeypatch.setattr(adapter, "_worker", Mock(request=render))
    for background, snr, hit in [("酒吧嘈杂声。", 0, False), ("酒吧嘈杂声。", 0, True),
                                 ("雨声", 0, False), ("雨声", -10, False)]:
        data = dict(model="ming-omni", voice="profile:shared:scene", text="你好。", speed="1",
                    response_format="wav", omni_mode="speech_sound", omni_seed="42",
                    omni_background=background, omni_snr_db=str(snr))
        response = client.post("/api/tts", headers=auth, files={k: (None, v) for k, v in data.items()})
        assert response.status_code == 200, response.text[:250]
        row = state.request_info(response.headers["x-request-id"])
        assert row["cache_hit"] is hit and row["background_requested"] is True
        assert row["omni_mode"] == "speech_sound" and row["omni_snr_db"] == snr
        assert background not in str(row)
    assert [(c["ENV"], c["SNR"]) for c in captions] == [("酒吧嘈杂声。", 0), ("雨声", 0), ("雨声", -10)]


def test_clone_worker_reads_only_the_validated_snapshot(tmp_path):
    import hashlib
    from kokoro_tts.prompt_audio import read_clone_reference

    path = tmp_path / "reference.wav"
    data = wav(8)
    path.write_bytes(data)
    identity = "profile:shared:qa:" + hashlib.sha256(data).hexdigest()

    def read(limit=len(data)):
        return read_clone_reference(path, identity, max_bytes=limit, max_seconds=8)

    assert read() == data
    with pytest.raises(HTTPException) as oversized:
        read(len(data) - 1)
    assert oversized.value.status_code == 413
    path.write_bytes(wav(2))
    with pytest.raises(HTTPException) as changed:
        read()
    assert changed.value.status_code == 409
    path.unlink()
    with pytest.raises(HTTPException) as removed:
        read()
    assert removed.value.status_code == 409
