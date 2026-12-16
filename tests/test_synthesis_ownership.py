"""Release checks at the HTTP/WS boundary. Synthetic workers are not model benchmarks."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from threading import Event
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock
import wave

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.engine import TTSEngine
from kokoro_tts.engines.adapters.ming_omni import _Worker
from kokoro_tts.moss_engine import MossNanoEngine
from kokoro_tts.server import create_app
from kokoro_tts.service_state import ServiceState
from kokoro_tts.workers import EngineProcessClient, EngineWorkerSpec


def _cfg(tmp_path, **kwargs):
    return TTSConfig(output_dir=tmp_path / "audio", stream_enabled=True, model_idle_timeout_seconds=0,
                     startup_preload_enabled=False, cache_enabled=True, save_outputs=True,
                     rate_limit_qps=0, **kwargs)


@pytest.mark.parametrize("fault", ["error", "missing", "empty"])
def test_failed_middle_segment_never_publishes_and_retries_full_text(tmp_path, fault):
    cfg = _cfg(tmp_path)
    engine = TTSEngine(cfg)
    engine._loaded = True
    engine._segment_text = lambda *a, **kw: ["第一", "第二", "第三"]
    calls = []

    def render(pipeline, segment, voice, speed):
        calls.append(segment)
        if segment == "第二" and fault:
            if fault == "error":
                raise ValueError("missing second segment")
            return None if fault == "missing" else np.array([], dtype="float32")
        return np.array([0.1, -0.1], dtype="float32")

    engine._synthesize_segment = render
    app = create_app(cfg, engine=engine)
    state = app.state.angevoice
    data = {"text": "第一，第二，第三。"}
    with TestClient(app) as client:
        assert client.post("/api/tts", json=data).status_code == 500
        assert calls == ["第一", "第二"] and not state.cache_size()
        assert not list(tmp_path.rglob("*.wav"))
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json(data)
            assert [ws.receive_json()["type"] for _ in range(3)] == ["started", "audio", "segment_error"]
            assert ws.receive()["type"] == "websocket.close"
        calls.clear()
        fault = None
        result = client.post("/api/tts", json=data)
        assert result.status_code == 200 and calls == ["第一", "第二", "第三"]
        with wave.open(BytesIO(result.content)) as recording:
            assert recording.getnframes() == 3 * (2 + int(0.03 * cfg.sample_rate))
        assert state.cache_size() == 1 and len(list(tmp_path.rglob("*.wav"))) == 1


def test_http_duplicate_timeout_and_cancel_do_not_publish_or_run_late(tmp_path):
    cfg = _cfg(tmp_path)
    engine = TTSEngine(cfg)
    engine._loaded = True
    started, release = Event(), Event()

    def render(**kwargs):
        started.set()
        assert release.wait(4)
        return b"discarded"

    engine.synthesize = Mock(side_effect=render)
    app = create_app(cfg, engine=engine)
    state = app.state.angevoice
    data = {"input": "测试文本"}
    headers = {"X-Client-Request-ID": "ownership-123"}
    url = "/v1/audio/speech"
    with TestClient(app) as client, ThreadPoolExecutor(1) as executor:
        pending = executor.submit(client.post, url, json=data, headers=headers)
        try:
            assert started.wait(2)
            assert client.post(url, json=data, headers=headers).status_code == 409
            cfg.request_timeout_seconds = 0.1
            assert client.post(url, json=data).status_code == 504
            assert client.post("/v1/audio/requests/ownership-123/cancel").json()["status"] == "cancelling"
        finally:
            release.set()
        assert pending.result(3).status_code == 499
        assert engine.synthesize.call_count == 1 and not state.cache_size()
        assert not state.reserved_request_ids and not list(tmp_path.rglob("*.wav"))
        cfg.request_timeout_seconds = 3
        engine.synthesize.side_effect = None
        engine.synthesize.return_value = b"retry"
        assert client.post(url, json=data, headers=headers).content == b"retry"


class _NativeFixture:
    def __init__(self, cfg, provider):
        self.provider = provider

    def load(self):
        pass

    def unload(self):
        pass

    def metadata(self):
        return {"loaded": True, "actual_provider": self.provider, "fallback": self.provider == "cpu"}

    def synthesize_stream_push(self, *, emit, delivery_mode="native", **kwargs):
        if delivery_mode == "native":
            emit({"type": "started", "stream_mode": "native"})
            raise RuntimeError("no PCM")
        self.provider = "cpu"
        emit({"type": "started", "stream_mode": delivery_mode, "fallback_from": "native"})
        emit({"type": "audio", "data": "AQI=", "index": 0})
        emit({"type": "done", "total_audio_chunks": 1})

    def synthesize_array(self, **kwargs):
        return np.array([0.2, -0.2], dtype="float32")


@pytest.mark.integration
def test_native_failure_reports_replacement_and_releases_it_on_idle_and_switch(tmp_path):
    cfg = _cfg(tmp_path, enabled_models=["kokoro", "ming-omni"])
    app = create_app(cfg)
    manager = app.state.angevoice.model_manager
    adapter = manager.get_engine("ming-omni", load=False)
    adapter.settings = SimpleNamespace(provider="cuda", streaming_enabled=True, issue=lambda: None)
    adapter._worker = EngineProcessClient(config=cfg, spec=EngineWorkerSpec("ming-omni", _NativeFixture, "cuda"))
    data = {"model": "ming-omni", "input": "第一句。"}
    with TestClient(app) as client:
        response = client.post("/v1/audio/speech", json=data)
        assert response.status_code == 200
        assert response.headers["x-angevoice-provider-source"] == "worker"
        assert response.headers["x-angevoice-provider"] == "cuda"
        assert "x-angevoice-provider" not in client.post("/v1/audio/speech", json=data).headers
        before = adapter._worker.pid
        with adapter._worker._request_lock:
            cfg.request_timeout_seconds = 0.1
            expired = client.post("/v1/audio/speech", json={**data, "input": "不能执行。"})
            assert expired.status_code == 504 and adapter._worker.pid == before
            cfg.request_timeout_seconds = 10
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({"text": "第二句。", "model": "ming-omni"})
            first = ws.receive_json()
            while first["type"] == "progress":  # Spawn may take longer than one heartbeat.
                assert first["stage"] == "waiting_audio"
                first = ws.receive_json()
            assert first["type"] == "started"
            audio, done = ws.receive_json(), ws.receive_json()
            assert first["stream_mode"] == "segmented" and first["fallback_from"] == "native"
            assert audio["type"] == "audio" and done["type"] == "done"
            assert done["worker_runtime"] == {"provider_source": "worker", "provider": "cpu", "fallback": True}
            assert ws.receive()["type"] == "websocket.close"
        snapshot = adapter.metadata()
        assert snapshot["loaded"] and snapshot["worker_pid"] != before and snapshot["actual_provider"] == "cpu"
        cfg.model_idle_timeout_seconds = 5
        manager._last_used["ming-omni"] = monotonic() - 10
        manager._check_and_unload_idle_models()
        assert not adapter._worker.alive and not adapter.is_loaded
        manager.switch_model("ming-omni", load=True)
        assert adapter._worker.alive
        assert manager.switch_model("kokoro", unload_previous=True, load=False)["unloaded_previous"]
        assert not adapter._worker.alive


def test_moss_metadata_uses_load_snapshot_not_worker_command(tmp_path):
    engine = MossNanoEngine(_cfg(tmp_path), execution_provider="cuda", process_isolation=True)
    engine._process_client = SimpleNamespace(alive=True, pid=23, is_loaded=True,
                                            request=lambda *a, **kw: pytest.fail("metadata queued behind synthesis"))
    engine._loaded = True
    engine._cached_voices = ["snapshot"]
    try:
        result = engine.metadata()
        assert result["voices"] == ["snapshot"] and result["actual_provider"] is None
    finally:
        engine._executor.shutdown(wait=True)

@pytest.mark.parametrize("mode", ["music", "sound"])
def test_ming_descriptions_bypass_speech_rules_and_clone_identity_is_checked(tmp_path, mode):
    cfg = _cfg(tmp_path, enabled_models=["kokoro", "ming-omni"])
    state = ServiceState(cfg)
    adapter = state.model_manager.get_engine("ming-omni", load=False)
    worker = _Worker(adapter.settings, cfg)
    adapter._worker = Mock(is_loaded=True, is_healthy=True, alive=True)
    original = "2026年，重庆银行，120 BPM / 4:4"
    request = state.synthesis.build_request(text=original, voice="", model_id="ming-omni", speed=1,
                                            response_format="wav", engine_params={"omni_mode": mode})
    rendered, _, _ = worker._prepare(request.text, "", 42, mode, None, "")
    assert original in rendered
    recording = tmp_path / "ref.wav"
    recording.write_bytes(b"replacement")
    for fmt in ("pcm", "wav"):
        clone = state.synthesis.build_request(text="你好。", voice="", model_id="ming-omni", speed=1,
                                              response_format=fmt, prompt_audio_path=str(recording),
                                              prompt_text="参考文字。", prompt_audio_id="sha256:" + sha256(b"old").hexdigest())
        with pytest.raises(HTTPException) as error:
            state.synthesis.response_result(clone, deadline=monotonic() + 1)
        assert error.value.status_code == 409
    adapter._worker.request.assert_not_called()


def test_zipvoice_runtime_and_cache_use_same_snapshot(tmp_path):
    cfg = _cfg(tmp_path, enabled_models=["kokoro", "zipvoice"], zipvoice_profiles_dir=tmp_path / "voices")
    state = ServiceState(cfg)
    adapter = state.model_manager.get_engine("zipvoice", load=False)
    adapter._worker = Mock(is_loaded=True, is_healthy=True, last_metadata={})
    adapter._worker.request.side_effect = [b"before", b"after"]
    values = dict(text="你好。", voice="", model_id="zipvoice", speed=1, response_format="wav",
                  prompt_audio_path="reference.wav", prompt_audio_id="id", prompt_text="参考文字。")
    before = state.synthesis.build_request(**values)
    cfg.zipvoice_num_steps = 18
    cfg.zipvoice_remove_long_sil = True
    cfg.zipvoice_guidance_scale = 4.5
    after = state.synthesis.build_request(**values)
    assert [state.synthesis.response_bytes(req)[0] for req in (before, after, after)] == [b"before", b"after", b"after"]
    first, second = [call.args[1] for call in adapter._worker.request.call_args_list]
    assert first["zipvoice_num_steps"] == 8 and second["zipvoice_num_steps"] == 18
    assert not first["zipvoice_remove_long_sil"] and second["zipvoice_remove_long_sil"]
    assert first["zipvoice_generation"]["guidance_scale"] == 3 and second["zipvoice_generation"]["guidance_scale"] == 4.5


@pytest.mark.parametrize(("target", "task"), [(None, "tts"), ("zipvoice", "tts"), ("ming-omni", "clon")])
def test_ming_cold_load_matches_reference_only_for_requested_model(tmp_path, monkeypatch, target, task):
    from kokoro_tts.engines.adapters import ming_omni
    from kokoro_tts.workers.ownership import CommandScope, command_scope

    cfg = _cfg(tmp_path, enabled_models=["kokoro", "ming-omni"])
    adapter = ServiceState(cfg).model_manager.get_engine("ming-omni", load=False)
    settings = Mock(provider="cuda")
    settings.issue.return_value = None
    worker = _Worker(settings, cfg)
    model = Mock()
    monkeypatch.setattr(ming_omni, "verify_weights", Mock())
    monkeypatch.setattr(ming_omni, "AudioCppModel", Mock(return_value=model))
    def dispatch(command, payload, *, timeout):
        assert command == "load"
        if payload.get("reference"):
            worker.load_reference()
        else:
            worker.load()
        return worker.metadata()

    monkeypatch.setattr(adapter._worker, "request", dispatch)
    with command_scope(CommandScope(monotonic() + 20, lambda: False, reference_model=target)):
        adapter.load()
    model.get_session.assert_called_once_with(task=task, provider="cuda", threads=worker.threads)
