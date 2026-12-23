"""架构契约、服务、策略与路由边界测试。"""

from __future__ import annotations

import base64
import ast
import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.contracts import VoiceConditionKind
from kokoro_tts.engine_manager import EngineManager
from kokoro_tts.engines.parameters import EngineParameter, EngineParameterSchema
from kokoro_tts.server import create_app
from kokoro_tts.service_state import ServiceState


def _cfg(tmp_path: Path) -> TTSConfig:
    return TTSConfig(
        enabled_models=["kokoro", "moss-nano-cpu", "zipvoice"],
        default_model="kokoro",
        moss_cuda_enabled=False,
        zipvoice_profiles_dir=tmp_path / "prompts" / "zipvoice",
        zipvoice_model_root=tmp_path / "models" / "zipvoice",
        zipvoice_distill_dir=tmp_path / "models" / "zipvoice" / "zipvoice_distill",
        zipvoice_vocos_dir=tmp_path / "models" / "zipvoice" / "vocos-mel-24khz",
        model_idle_timeout_seconds=0,
    )




def test_native_catalog_does_not_inherit_another_models_preset(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.enabled_models = [*cfg.enabled_models, "cosyvoice3", "ming-omni"]
    cfg.default_model = "ming-omni"
    cfg.default_voice = "configured_kokoro"
    cfg.moss_default_voice = "Xiaoyu"
    app = create_app(config=cfg)
    with TestClient(app) as client:
        response = client.get("/v1/tts/capabilities")
        assert response.status_code == 200, response.text
        data = response.json()
        by_id = {item["id"]: item for item in data["models"]}
        assert data["defaults"]["model"] == "ming-omni"
        assert data["defaults"]["voice"] == ""
        assert by_id["kokoro"]["default_voice"] == "configured_kokoro"
        assert by_id["moss"]["default_voice"] == "Xiaoyu"
        for model in ("zipvoice", "cosyvoice3", "ming-omni"):
            assert by_id[model]["default_voice"] == ""
        assert "voice_design" in by_id["ming-omni"]["modes"]
        assert by_id["ming-omni"]["supports_style_prompt"] is False
        voice_response = client.get("/v1/audio/voices", params={"model": "ming-omni"})
        assert voice_response.status_code == 200, voice_response.text
        assert voice_response.json()["default_voice"] == ""
def test_voice_profile_service_is_single_owner_for_profile_adapter(tmp_path):
    manager = EngineManager(_cfg(tmp_path))
    state = ServiceState(_cfg(tmp_path), model_manager=manager)
    try:
        engine = manager.get_engine("zipvoice", load=False)
        assert engine.profiles is state.voice_profiles.store_for("zipvoice")
        state.voice_profiles.save("zipvoice", voice_id="voice_a", prompt_text="参考文本", audio_bytes=b"RIFF-a")
        request = state.synthesis.build_request(
            text="正文", voice="voice_a", speed=1.0, response_format="wav", model_id="zipvoice"
        )
        assert request.condition.kind is VoiceConditionKind.SAVED_PROFILE
        assert request.condition.prompt_text == "参考文本"
        assert request.condition.reference_snapshot == b"RIFF-a"
        assert Path(request.condition.prompt_audio_path).read_bytes() == request.condition.reference_snapshot
    finally:
        manager.stop_idle_timer()


@pytest.mark.parametrize("model_id", ["moss", "moss-nano-cpu", "zipvoice"])
def test_reference_transcript_is_consumed_only_by_models_that_use_it(tmp_path, model_id):
    app = create_app(config=_cfg(tmp_path))
    state = app.state.angevoice
    common = {
        "text": "合成正文。",
        "model_id": model_id,
        "voice": "",
        "speed": 1.0,
        "prompt_audio_path": str(tmp_path / "reference.wav"),
        "prompt_audio_id": "fixture-audio",
        "prompt_text": "录音原文。",
    }
    with TestClient(app):
        requests = (
            state.synthesis.build_request(**common, response_format="wav"),
            state.streaming.build_request(**common, audio_format="pcm_s16le", binary=False),
        )
        for request in requests:
            assert request.condition.kind is VoiceConditionKind.UPLOADED_REFERENCE
            assert request.condition.prompt_audio_path == common["prompt_audio_path"]
            assert request.condition.prompt_text == ("录音原文。" if model_id == "zipvoice" else "")


@pytest.mark.parametrize(
    ("method", "path", "fields", "container", "expected_model", "expected_voice"),
    [
        ("POST", "/api/tts", {"model": "moss"}, "json", "moss", "Xiaoyu"),
        ("POST", "/api/tts", {"model": "moss", "voice": "", "speaker": "Junhao"}, "json", "moss", "Junhao"),
        ("POST", "/api/tts", {"model": "moss"}, "form", "moss", "Xiaoyu"),
        ("POST", "/api/tts", {"model": "moss", "speaker": "Junhao"}, "form", "moss", "Junhao"),
        ("POST", "/v1/audio/speech", {"model": "moss-nano-cpu"}, "json", "moss", "Xiaoyu"),
        ("POST", "/v1/audio/speech", {}, "json", "kokoro", "configured_kokoro"),
        ("GET", "/api/tts", {"model": "moss", "voice": " "}, "params", "moss", "Xiaoyu"),
        ("GET", "/api/tts", {}, "params", "moss", "Xiaoyu"),
    ],
)
def test_http_default_voice_tracks_selected_model(tmp_path, monkeypatch, method, path, fields, container,
                                                  expected_model, expected_voice):
    cfg = _cfg(tmp_path)
    cfg.default_model = "moss"
    cfg.moss_default_voice = "Xiaoyu"
    cfg.default_voice = "configured_kokoro"
    app = create_app(config=cfg)
    state = app.state.angevoice

    async def respond(request):
        assert request.model_id == expected_model
        assert request.voice == request.condition.voice_id == expected_voice
        return b"fixture audio", "audio/wav"

    monkeypatch.setattr(state.synthesis, "response_threaded", respond)
    payload = {"text": "试读。", "response_encoding": "base64", **fields}
    with TestClient(app) as client:
        args = {container: payload} if container != "form" else {"files": {key: (None, value) for key, value in payload.items()}}
        response = client.request(method, path, **args)
    assert response.status_code == 200, response.text
    assert response.json()["voice"] == expected_voice


def test_batch_uses_each_items_model_for_omitted_voice(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg.batch_enabled = True
    cfg.moss_default_voice = "Xiaoyu"
    app = create_app(config=cfg)
    state = app.state.angevoice

    async def respond(request):
        return request.voice.encode(), "audio/wav"

    monkeypatch.setattr(state.synthesis, "response_threaded", respond)
    with TestClient(app) as client:
        response = client.post("/v1/audio/batch", json={"items": [
            {"text": "试读。", "model": "kokoro"},
            {"text": "试读。", "model": "moss"},
            {"text": "试读。", "model": "moss", "voice": "Junhao"},
            {"text": "试读。", "model": "zipvoice"},
        ]})
    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert [item["status"] for item in manifest] == ["ok", "ok", "ok", "error"]
        assert [archive.read(item["filename"]) for item in manifest[:3]] == [b"zm_010", b"Xiaoyu", b"Junhao"]
        assert "参考音频" in manifest[3]["error"]


@pytest.mark.parametrize("batch_model", [None, "current", "default"])
def test_batch_default_model_is_fixed_before_any_item_changes_current_model(tmp_path, monkeypatch, batch_model):
    cfg = _cfg(tmp_path)
    cfg.batch_enabled = True
    cfg.batch_concurrency = 1
    app = create_app(config=cfg)
    state = app.state.angevoice

    async def respond(request):
        state.model_manager.switch_model(request.model_id, load=False)
        return request.model_id.encode(), "audio/wav"

    monkeypatch.setattr(state.synthesis, "response_threaded", respond)
    with TestClient(app) as client:
        response = client.post("/v1/audio/batch", json={"model": batch_model, "items": [
            {"text": "试读第一条。", "model": "moss"},
            {"text": "试读第二条。"},
            {"text": "试读第三条。", "model": "current"},
            {"text": "试读第四条。", "model": "unknown"},
        ]})
    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert [item["status"] for item in manifest] == ["ok", "ok", "ok", "error"]
        assert [archive.read(item["filename"]) for item in manifest[:3]] == [b"moss", b"kokoro", b"kokoro"]


def test_batch_waits_for_the_previous_model_but_allows_same_model_concurrency(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg.batch_enabled = True
    cfg.batch_concurrency = 3
    cfg.max_concurrent_requests = 3
    app = create_app(config=cfg)
    state = app.state.angevoice
    active = []
    overlap = []

    async def respond(request):
        if active and request.runtime_model_id != active[0]:
            raise HTTPException(409, "The other model is busy")
        active.append(request.runtime_model_id)
        overlap.append(len(active))
        try:
            await asyncio.sleep(0)
            return request.model_id.encode(), "audio/wav"
        finally:
            active.remove(request.runtime_model_id)

    monkeypatch.setattr(state.synthesis, "response_threaded", respond)
    with TestClient(app) as client:
        response = client.post("/v1/audio/batch", json={"items": [
            {"text": "试读第一条。", "model": "moss"},
            {"text": "试读第二条。", "model": "moss"},
            {"text": "试读第三条。", "model": "kokoro"},
            {"text": "试读第四条。", "model": "moss-nano-cpu"},
        ]})
    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert [item["status"] for item in manifest] == ["ok", "ok", "ok", "ok"]
        assert [archive.read(item["filename"]) for item in manifest] == [b"moss", b"moss", b"kokoro", b"moss"]
    assert max(overlap) == 2


@pytest.mark.parametrize("scope", ["batch", "batch-hidden", "item"])
def test_batch_cancellation_keeps_completed_audio_and_respects_scope(tmp_path, monkeypatch, scope):
    cfg = _cfg(tmp_path)
    cfg.batch_enabled = True
    cfg.batch_concurrency = 3
    cfg.max_concurrent_requests = 1
    cfg.queue_status_enabled = scope != "batch-hidden"
    app = create_app(config=cfg)
    state = app.state.angevoice
    active = threading.Event()
    release = threading.Event()
    inference = []
    client_id = "batch-cancel-regression"

    def respond(request):
        inference.append(request.request_id)
        if request.request_id.endswith("-002"):
            active.set()
            assert release.wait(timeout=10)
        return request.request_id.encode(), "audio/wav"

    monkeypatch.setattr(state.synthesis, "response_bytes", respond)
    stop_path = "/v1/audio/requests/{}/cancel"
    items = [{"text": f"第{index}条。"} for index in range(1, 5)]
    items[-1]["model"] = "moss"
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, "/v1/audio/batch", json={"items": items}, headers={"X-Client-Request-ID": client_id})
        try:
            assert active.wait(timeout=10)
            duplicate = client.post("/v1/audio/batch", json={"items": items[:1]}, headers={"X-Client-Request-ID": client_id})
            assert duplicate.status_code == 409, duplicate.text
            target = f"{client_id}-002" if scope == "item" else client_id
            cancelled = client.post(stop_path.format(target))
            assert cancelled.json()["status"] == "cancelling"
        finally:
            release.set()
        response = pending.result(timeout=10)
        assert response.status_code == 200, response.text
        expected = ["ok", "cancelled", "ok", "ok"] if scope == "item" else ["ok", "cancelled", "cancelled", "cancelled"]
        with ZipFile(BytesIO(response.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert [item["status"] for item in manifest] == expected
            assert archive.namelist() == [item["filename"] for item in manifest if item["status"] == "ok"] + ["manifest.json"]
        assert response.headers["x-request-id"] == client_id
        assert inference == [f"{client_id}-{index:03d}" for index in range(1, 5 if scope == "item" else 3)]
        assert not state.is_cancelled(target)
        if cfg.queue_status_enabled:
            assert state.request_info(client_id)["status"] == ("done" if scope == "item" else "cancelled")
            assert client.post(stop_path.format(target)).json()["status"] == "cancelled"


@pytest.mark.parametrize("transport", ["json", "multipart", "query", "openai", "batch", "ws"])
def test_synthesis_transports_reject_disabled_legacy_moss_provider(tmp_path, monkeypatch, transport):
    app = create_app(config=_cfg(tmp_path))
    state = app.state.angevoice
    get_engine = MagicMock(side_effect=HTTPException(409, "unexpected engine acquisition"))
    payload = {"text": "试读。", "model": "moss-nano-cuda"}

    with TestClient(app) as client:
        monkeypatch.setattr(state.model_manager, "get_engine", get_engine)
        if transport == "ws":
            with client.websocket_connect("/ws/v1/tts") as socket:
                socket.send_json(payload)
                frame = socket.receive_json()
            assert frame["type"] == "error"
            assert frame["message"] == "MOSS CUDA provider is disabled"
        elif transport == "batch":
            response = client.post("/v1/audio/batch", json={"items": [payload]})
            assert response.status_code == 200
            with ZipFile(BytesIO(response.content)) as archive:
                item = json.loads(archive.read("manifest.json"))[0]
            assert item["error"] == "MOSS CUDA provider is disabled"
        else:
            if transport == "query":
                response = client.get("/api/tts", params=payload)
            elif transport == "multipart":
                response = client.post("/api/tts", files={key: (None, value) for key, value in payload.items()})
            else:
                path = "/v1/audio/speech" if transport == "openai" else "/api/tts"
                response = client.post(path, json=payload)
            assert response.status_code == 404, response.text
            assert response.json()["detail"] == "MOSS CUDA provider is disabled"
        get_engine.assert_not_called()


def test_moss_provider_alias_controls_inference_and_cache(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg.enabled_models = ["moss-nano-cpu", "moss-nano-cuda"]
    cfg.default_model = "moss-nano-cuda"
    cfg.moss_cuda_enabled = True
    cfg.moss_execution_provider = "cuda"
    cfg.cache_enabled = True
    manager = EngineManager(cfg)
    state = ServiceState(cfg, model_manager=manager)
    providers = []

    def create_engine(model_id, *, provider_hint):
        assert model_id == "moss"
        providers.append(provider_hint)
        engine = MagicMock(is_loaded=True, is_healthy=True, requested_provider=provider_hint)
        engine.synthesize.return_value = provider_hint.encode()
        engine.metadata.return_value = {"actual_provider": provider_hint}
        return engine

    monkeypatch.setattr(manager, "_create_engine", create_engine)
    common = dict(text="同一段文本。", voice="Junhao", speed=1, response_format="wav")
    try:
        for model, audio, cache_hit in [
            ("moss-nano-cpu", b"cpu", False),
            ("moss", b"cuda", False),
            ("moss-nano-cpu", b"cpu", True),
            ("moss-nano-cuda", b"cuda", False),
        ]:
            request = state.synthesis.build_request(**common, model_id=model)
            result = state.synthesis.response_result(request)
            assert result.model_id == "moss"
            assert result.audio_bytes == audio
            assert result.metadata["cache_hit"] is cache_hit
        assert providers == ["cpu", "cuda"]
    finally:
        manager.close_all()


def test_dynamic_parameter_schema_accepts_generic_and_legacy_controls(tmp_path):
    manager = EngineManager(_cfg(tmp_path))
    state = ServiceState(_cfg(tmp_path), model_manager=manager)
    try:
        parsed = state.parameter_schema.parse(
            "zipvoice",
            {"zipvoice_num_steps": "12", "zipvoice_remove_long_sil": "true"},
            supplied={"unknown": "ignored"},
        )
        assert parsed == {"zipvoice_num_steps": 12, "zipvoice_remove_long_sil": True}
        override = state.parameter_schema.parse(
            "zipvoice", {"zipvoice_num_steps": "8"}, supplied={"zipvoice_num_steps": 12}
        )
        assert override["zipvoice_num_steps"] == 12
        zipvoice = next(item for item in manager.list_models() if item["id"] == "zipvoice")
        assert {item["key"] for item in zipvoice["parameter_schema"]} == {"zipvoice_num_steps", "zipvoice_remove_long_sil"}
        assert zipvoice["provider_policy"]["cpu_release_default"] is True
    finally:
        manager.stop_idle_timer()


@pytest.mark.parametrize("channel", ["source", "supplied"])
@pytest.mark.parametrize("key,detail", [
    ("zipvoice_num_steps", "必须为整数"),
    ("zipvoice_remove_long_sil", "必须为布尔值"),
])
@pytest.mark.parametrize("value", [[], {"credential": "synthetic-marker"}, float("inf"), float("-inf")])
def test_parameter_invalid_values_are_client_errors(channel, key, detail, value):
    with pytest.raises(HTTPException) as error:
        EngineParameterSchema().parse("zipvoice", **{channel: {key: value}})
    assert error.value.status_code == 400
    assert error.value.detail == f"{key} {detail}"
    assert "synthetic-marker" not in error.value.detail


@pytest.mark.parametrize("value", [[], {}, None, "", "ignored"])
def test_parameter_unknown_fields_are_ignored(value):
    schema = EngineParameterSchema()
    assert schema.parse("zipvoice", supplied={"unknown": value}) == {}
    assert schema.parse("unknown-engine", supplied={"unknown": value}) == {}


@pytest.mark.parametrize("value,expected", [(None, 8), ("", 8), (12, 12), ("12", 12), (12.9, 12), (True, 1)])
def test_parameter_precedence_and_integer_compatibility(value, expected):
    schema = EngineParameterSchema()
    assert schema.parse("zipvoice", {"zipvoice_num_steps": "8"}, supplied={"zipvoice_num_steps": value}) == {"zipvoice_num_steps": expected}
    assert schema.parse("zipvoice") == {}  # Request values do not become schema defaults or state.


@pytest.mark.parametrize("value,expected", [(False, False), (" YES ", True), ("off", False), (0, False), (1, True)])
def test_parameter_boolean_compatibility(value, expected):
    assert EngineParameterSchema().parse("zipvoice", supplied={"zipvoice_remove_long_sil": value}) == {"zipvoice_remove_long_sil": expected}


@pytest.mark.parametrize("minimum,maximum,value,detail", [
    (1, 32, 0, "必须在 1 到 32 之间"),
    (1, 32, 33, "必须在 1 到 32 之间"),
    (1, None, 0, "必须大于或等于 1"),
    (None, 32, 33, "必须小于或等于 32"),
])
def test_parameter_range_errors_preserve_bounds(minimum, maximum, value, detail):
    schema = EngineParameterSchema()
    schema._schemas["future"] = (EngineParameter("steps", "integer", "", "", minimum=minimum, maximum=maximum),)
    with pytest.raises(HTTPException) as error:
        schema.parse("future", supplied={"steps": value})
    assert error.value.status_code == 400
    assert error.value.detail == f"steps {detail}"


@pytest.mark.parametrize("streaming", [False, True])
def test_services_reject_invalid_parameters_before_engine_load(tmp_path, monkeypatch, streaming):
    manager = EngineManager(_cfg(tmp_path))
    state = ServiceState(_cfg(tmp_path), model_manager=manager)
    state.voice_profiles.save("zipvoice", voice_id="voice_param", prompt_text="参考", audio_bytes=b"RIFF-test")
    load = MagicMock(side_effect=AssertionError("invalid request must not load model"))
    monkeypatch.setattr(manager, "get_engine", load)
    try:
        service = state.streaming if streaming else state.synthesis
        format_args = {"audio_format": "pcm_s16le", "binary": False} if streaming else {"response_format": "wav"}
        with pytest.raises(HTTPException) as error:
            service.build_request(text="正文", model_id="zipvoice", voice="voice_param", speed=1.0,
                                  engine_params={"zipvoice_num_steps": []}, **format_args)
        assert error.value.status_code == 400
        assert error.value.detail == "zipvoice_num_steps 必须为整数"
        load.assert_not_called()
    finally:
        manager.stop_idle_timer()


@pytest.mark.parametrize("transport", ["http", "ws"])
def test_parameter_validation_reaches_public_error_response(tmp_path, transport):
    initial = MagicMock(is_loaded=True, is_healthy=True)
    initial.get_voices.return_value = ["zm_010"]
    initial.default_voice = "zm_010"
    initial.metadata.return_value = {"id": "kokoro", "loaded": True}
    app = create_app(config=_cfg(tmp_path), engine=initial)
    state = app.state.angevoice
    state.voice_profiles.save("zipvoice", voice_id="voice_param", prompt_text="参考", audio_bytes=b"RIFF-test")
    payload = {"text": "正文", "model": "zipvoice", "voice": "voice_param", "engine_params": {"zipvoice_num_steps": []}}
    try:
        with TestClient(app) as client:
            if transport == "http":
                response = client.post("/api/tts", json=payload)
                assert response.status_code == 400
                assert response.json()["detail"] == "zipvoice_num_steps 必须为整数"
            else:
                with client.websocket_connect("/ws/v1/tts") as websocket:
                    websocket.send_json(payload)
                    frame = websocket.receive_json()
                assert frame["type"] == "error"
                assert frame["message"] == "zipvoice_num_steps 必须为整数"
    finally:
        state.model_manager.stop_idle_timer()


def test_request_scoped_text_normalization_override_does_not_mutate_config(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.angevoice_tn_engine = "wetext"
    manager = EngineManager(cfg)
    state = ServiceState(cfg, model_manager=manager)
    try:
        request = state.synthesis.build_request(
            text="今天 12 点",
            voice="zm_010",
            speed=1.0,
            response_format="wav",
            model_id="kokoro",
            text_normalization="legacy",
        )
        assert request.text == "今天 十二 点"
        assert cfg.angevoice_tn_engine == "wetext"
    finally:
        manager.stop_idle_timer()


def test_streaming_service_passes_resolved_profile_and_schema_controls_to_adapter(tmp_path):
    manager = EngineManager(_cfg(tmp_path))
    state = ServiceState(_cfg(tmp_path), model_manager=manager)
    state.voice_profiles.save("zipvoice", voice_id="voice_ws", prompt_text="对应参考文本", audio_bytes=b"RIFF-ws")

    class FakeStreamAdapter:
        is_loaded = True
        is_healthy = True

        def __init__(self):
            self.received = None

        def synthesize_stream(self, text, voice="", speed=1.0, fmt="pcm_s16le", *, prompt_audio_path=None, prompt_text="", cancel_check=None, zipvoice_num_steps=None):
            self.received = (prompt_audio_path, prompt_text, zipvoice_num_steps, bool(cancel_check))
            self.recording = Path(prompt_audio_path).read_bytes()
            yield {"type": "audio", "data": base64.b64encode(b"\x00\x00").decode("ascii")}
            yield {"type": "done", "total_audio_chunks": 1}

    fake = FakeStreamAdapter()
    manager._engines["zipvoice"] = fake
    try:
        request = state.streaming.build_request(
            text="流式正文。", model_id="zipvoice", voice="voice_ws", speed=1.0,
            audio_format="pcm_s16le", binary=False, engine_params={"zipvoice_num_steps": 12}, request_id="req1",
        )
        frames = list(state.streaming.iter_frames(request, cancel_check=lambda: False))
        assert fake.recording == b"RIFF-ws"
        assert not Path(fake.received[0]).exists()
        assert fake.received[1:] == ("对应参考文本", 12, True)
        assert frames[0]["model"] == "zipvoice"
        assert frames[0]["request_id"] == "req1"
    finally:
        manager.stop_idle_timer()


def test_runtime_resource_contract_includes_active_request_status(tmp_path):
    manager = EngineManager(_cfg(tmp_path))
    state = ServiceState(_cfg(tmp_path), model_manager=manager)
    try:
        state.mark_request("busy", "running", model="kokoro")
        resources = state.resource_snapshot()
        assert resources["active_requests"] == 1
        assert {"rss_bytes", "cache_items", "models", "current_model", "sampled_at"}.issubset(resources)
    finally:
        manager.stop_idle_timer()


def test_parameter_schema_endpoint_exposes_engine_driven_controls(tmp_path):
    initial = MagicMock()
    initial.is_loaded = True
    initial.is_healthy = True
    initial.get_voices.return_value = ["zm_010"]
    initial.default_voice = "zm_010"
    initial.metadata.return_value = {"id": "kokoro", "loaded": True, "voice_clone_supported": False}
    app = create_app(config=_cfg(tmp_path), engine=initial)
    with TestClient(app) as client:
        response = client.get("/v1/engines/parameter-schema")
    assert response.status_code == 200
    assert response.json()["schemas"]["zipvoice"][0]["key"] == "zipvoice_num_steps"
    app.state.angevoice.model_manager.stop_idle_timer()


def test_routes_depend_on_services_not_zipvoice_private_or_signature_branches():
    root = Path(__file__).resolve().parents[1] / "src" / "kokoro_tts"
    ws_route_source = (root / "routes" / "ws.py").read_text(encoding="utf-8")
    audio_source = (root / "routes" / "audio.py").read_text(encoding="utf-8")
    assert "_zipvoice_prompt_context" not in ws_route_source
    assert "inspect.signature" not in ws_route_source
    assert "_zipvoice_generation_params" not in audio_source
    assert "state.synthesis" in audio_source

    from kokoro_tts.routes.ws import TtsWebSocketSession, WsSessionState, create_ws_router
    from kokoro_tts.ws.streaming import StreamingLoopMixin

    router = create_ws_router(MagicMock())
    assert [(getattr(route, "path", None), getattr(route, "name", None)) for route in router.routes] == [
        ("/ws/v1/tts", "ws_tts")
    ]
    assert TtsWebSocketSession.__name__ == "TtsWebSocketSession"
    assert WsSessionState.CREATED.value == "created"
    assert StreamingLoopMixin in TtsWebSocketSession.__mro__
    assert callable(getattr(StreamingLoopMixin, "_producer"))
    assert callable(getattr(StreamingLoopMixin, "_send_loop"))

    ws_package = root / "ws"
    for module_path in ws_package.glob("*.py"):
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        imported_modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported_modules.append("." * node.level + (node.module or ""))
        assert not any("routes.ws" in module or "routes.status" in module for module in imported_modules)
        assert not any(module.startswith("..routes") or module.startswith(".routes") for module in imported_modules)

    service_state_source = (root / "service_state.py").read_text(encoding="utf-8")
    assert "kokoro_tts.ws" not in service_state_source
    assert "from .ws" not in service_state_source


def test_audio_route_depends_on_synthesis_service_not_zipvoice_private_helpers():
    root = Path(__file__).resolve().parents[1] / "src" / "kokoro_tts" / "routes"
    audio_source = (root / "audio.py").read_text(encoding="utf-8")
    assert "_zipvoice_generation_params" not in audio_source
    assert "state.synthesis" in audio_source


def test_frontend_renders_engine_parameter_schema_without_hardcoded_fields():
    root = Path(__file__).resolve().parents[1] / "src" / "kokoro_tts"
    js = (root / "static" / "app.js").read_text(encoding="utf-8")
    capabilities = (root / "static" / "studio" / "model-capabilities.js").read_text(encoding="utf-8")
    html = (root / "templates" / "index.html").read_text(encoding="utf-8")
    parameters = (root / "static" / "studio" / "engine-parameters.js").read_text(encoding="utf-8")
    assert "from './studio/engine-parameters.js'" in js
    assert "modelParameterSchema(model)" in parameters
    assert "spec.advanced && !spec.required" in parameters
    assert "Array.isArray(model?.parameter_schema)" in capabilities
    assert "model.parameter_schema" in capabilities
    assert "engineParameters.collect()" in js
    assert "engine-parameter-fields" in html


@pytest.mark.parametrize("model", ["moss", "zipvoice"])
@pytest.mark.parametrize("requested,allowed", [("cuda", True), ("cuda", False), ("cpu", True)])
def test_catalog_fallback_matches_config(tmp_path, model, requested, allowed):
    cfg = _cfg(tmp_path)
    setattr(cfg, f"{model}_execution_provider", requested)
    setattr(cfg, f"{model}_cuda_enabled", True)
    setattr(cfg, f"{model}_auto_fallback_cpu", allowed)
    manager = EngineManager(cfg)
    try:
        item = next(item for item in manager.list_models() if item["id"] == model)
        assert item["provider_policy"]["requested_provider"] == requested
        assert item["provider_policy"]["fallback_allowed"] is (allowed and requested == "cuda")
    finally:
        manager.stop_idle_timer()


def test_moss_rejects_silent_ort_cpu_session_when_fallback_disabled(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from kokoro_tts.moss_engine import MossNanoEngine

    cfg = _cfg(tmp_path)
    cfg.moss_auto_fallback_cpu = False
    engine = MossNanoEngine(cfg, "cuda", process_isolation=False)
    cpu = SimpleNamespace(get_providers=lambda: ["CPUExecutionProvider"])
    monkeypatch.setattr(engine, "_ensure_import_path", lambda: None)
    monkeypatch.setattr(engine, "_create_runtime", lambda provider: SimpleNamespace(sessions={"tts": cpu}))
    with pytest.raises(RuntimeError, match="CPU fallback is disabled"):
        engine.load()
    assert not engine.is_loaded
