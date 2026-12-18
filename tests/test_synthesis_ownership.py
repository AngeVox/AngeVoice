"""Release checks at the HTTP/WS boundary. Synthetic workers are not model benchmarks."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
import time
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
            assert expired.json()["detail"]["code"] == "queue_timeout"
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


def _recording():
    stream = BytesIO()
    with wave.open(stream, "wb") as writer:
        writer.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        writer.writeframes(np.full(6000, 1000, dtype="<i2").tobytes())
    return stream.getvalue()


class _ProgressFixture(_NativeFixture):
    def metadata(self):
        return {"loaded": True, "actual_provider": "cpu", "fallback": False}

    def synthesize(self, *, text, **kwargs):
        import os

        from kokoro_tts.workers.watchdog import completed_unit

        if "崩溃" in text:
            os._exit(91)  # spawned fixture process only
        if "进展" in text:
            for _ in range(7):
                time.sleep(0.10)
                completed_unit()
        if "阻塞" in text:
            time.sleep(5)
        return _recording()

    def synthesize_stream_push(self, *, emit, text, **kwargs):
        emit({"type": "started", "segments": 1})
        if "错误" in text:
            emit({"type": "error", "message": "失败"})
            emit({"type": "done"})
            return
        if "前阻塞" not in text:
            emit({"type": "audio", "data": "AQI=", "index": 0})
            emit({"type": "done", "total_audio_chunks": 1})
        if "阻塞" in text:  # includes hanging after an uncommitted terminal frame
            time.sleep(5)


@pytest.fixture
def progress_app(tmp_path, monkeypatch):
    from kokoro_tts.engines.adapters import kokoro

    # Exercise the real factory path even on replacement after a crash.
    monkeypatch.setattr(kokoro, "_create_kokoro_worker_engine", _ProgressFixture)
    cfg = _cfg(tmp_path, kokoro_process_isolation_enabled=True, max_concurrent_requests=1)
    cfg.synthesis_idle_timeout_seconds = 0.45
    app = create_app(cfg)
    state = app.state.angevoice
    engine = state.model_manager.get_engine("kokoro", load=False)
    with TestClient(app) as client:
        yield client, state, engine._worker


@pytest.mark.parametrize("cancel", [True, False])
def test_ws_queue_notice_and_rest_cancellation(progress_app, monkeypatch, cancel):
    from kokoro_tts.ws.session import TtsWebSocketSession

    client, state, worker = progress_app
    monkeypatch.setattr(TtsWebSocketSession, "_notice_interval", 0.25)
    monkeypatch.setattr("kokoro_tts.ws.session.ADMISSION_SECONDS", 1.5)
    client.portal.call(state.tts_semaphore.acquire)
    try:
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({"text": "排队时取消。"})
            notice = ws.receive_json()
            assert (notice["type"], notice["stage"]) == ("progress", "queued")
            request_id = notice["request_id"]
            if cancel:
                response = client.post(f"/v1/audio/requests/{request_id}/cancel")
                assert response.json()["status"] == "cancelling"
            for _ in range(12):
                frame = ws.receive_json()
                if frame["type"] != "progress":
                    break
            assert frame["request_id"] == request_id
            if cancel:
                assert frame["type"] == "cancelled"
            else:
                assert frame["type"] == "error" and frame["code"] == "queue_timeout"
            assert ws.receive()["type"] == "websocket.close"
        assert not worker.alive and not state.reserved_request_ids
        assert state.tts_semaphore.locked()
    finally:
        client.portal.call(state.tts_semaphore.release)


def test_default_queue_cancel_releases_only_its_waiter(progress_app):
    client, state, worker = progress_app
    client.portal.call(state.tts_semaphore.acquire)
    try:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(client.post, "/v1/audio/speech", json={"input": "排队时取消。"},
                                 headers={"X-Client-Request-ID": "queued-stop"})
            until = monotonic() + 2
            while not state.reserved_request_ids and monotonic() < until:
                time.sleep(0.01)
            assert client.post("/v1/audio/requests/queued-stop/cancel").status_code == 200
            assert future.result(2).status_code == 499
            assert not worker.alive and not state.reserved_request_ids
            assert state.tts_semaphore.locked()
    finally:
        client.portal.call(state.tts_semaphore.release)


@pytest.mark.integration
def test_http_progress_hard_limit_queue_stall_crash_and_recovery(progress_app, tmp_path):
    client, state, worker = progress_app

    def post(text):
        return client.post("/v1/audio/speech", json={"input": text})

    assert state.cfg.request_timeout_seconds == 0
    response = post("持续进展。")
    assert response.status_code == 200 and response.headers["x-angevoice-provider-source"] == "worker"
    with wave.open(BytesIO(response.content)) as recording:
        assert recording.getnframes() == 6000
    assert state.cache_size() == 1 and len(list(tmp_path.rglob("*.wav"))) == 1
    first = worker.pid
    client.portal.call(state.tts_semaphore.acquire)
    state.cfg.request_timeout_seconds = 0.2
    try:
        queued = post("排队。")
        assert queued.status_code == 504 and queued.json()["detail"]["code"] == "queue_timeout"
        assert first == worker.pid
    finally:
        client.portal.call(state.tts_semaphore.release)
    failures = (("仍有进展。", 504, "synthesis_timeout"), ("前阻塞。", 504, "worker_timeout"),
                ("有进展后阻塞。", 504, "worker_timeout"), ("进程崩溃。", 500, "worker_process_failed"))
    for i, (text, status, code) in enumerate(failures, 1):
        before = worker._process
        response = post(text)
        assert response.status_code == status and response.json()["detail"]["code"] == code, response.text
        assert "Traceback" not in response.text and "91" not in response.json()["detail"]["message"]
        assert not before.is_alive() and not state.reserved_request_ids and not state.tts_semaphore.locked()
        assert state.cache_size() == i and len(list(tmp_path.rglob("*.wav"))) == i
        state.cfg.request_timeout_seconds = 0
        assert post(f"恢复第{i}次。").content == _recording()
        worker = state.model_manager.get_engine("kokoro", load=False)._worker
        assert worker.pid and worker.pid != before.pid


@pytest.mark.integration
def test_ws_stall_before_audio_and_after_uncommitted_done(progress_app, monkeypatch):
    from kokoro_tts.ws.session import TtsWebSocketSession

    client, state, worker = progress_app
    monkeypatch.setattr(TtsWebSocketSession, "_first_audio_budget", lambda self: 0.45)
    monkeypatch.setattr(TtsWebSocketSession, "_stream_idle_timeout", lambda self: 0.45)
    for text, expected in (("前阻塞。", ["started", "error"]), ("后阻塞。", ["started", "audio", "error"])):
        assert client.post("/api/tts", json={"text": "预热" + text[0]}).status_code == 200
        before = worker._process
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({"text": text})
            frames = [ws.receive_json() for _ in expected]
            assert [frame["type"] for frame in frames] == expected
            assert frames[-1]["code"] == "worker_timeout" and frames[-1]["request_id"]
            assert ws.receive()["type"] == "websocket.close"
        assert not before.is_alive() and not state.reserved_request_ids and not state.tts_semaphore.locked()


@pytest.mark.integration
def test_late_timeout_cannot_retire_next_command_or_another_generation(progress_app, monkeypatch):
    from kokoro_tts.workers.ownership import current_scope

    client, state, worker = progress_app
    wait_for, callbacks = worker._wait_for, []

    def race(request_id, **kwargs):
        if "progress" in kwargs:
            active = worker.pid
            for previous in callbacks:
                previous()  # A delayed timeout from the same PID, then from its predecessor.
            assert worker.pid == active and worker.alive
            callbacks.append(current_scope().retire_active)
        return wait_for(request_id, **kwargs)

    monkeypatch.setattr(worker, "_wait_for", race)
    other = EngineProcessClient(config=state.cfg, spec=EngineWorkerSpec("other", _ProgressFixture))
    try:
        other.load(timeout=10)
        independent = other.pid
        for text, expected in (("测试。", 200), ("前阻塞。", 504), ("恢复后。", 200)):
            response = client.post("/api/tts", json={"text": text})
            assert response.status_code == expected, response.text
            assert other.pid == independent
        assert len(callbacks) == 3
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({"text": "终止错误。"})
            assert [ws.receive_json()["type"] for _ in range(2)] == ["started", "error"]
            assert ws.receive()["type"] == "websocket.close"
    finally:
        other.close(kill=True)


def test_nonisolated_quarantine_covers_canonical_and_provider_aliases(tmp_path):
    cfg = _cfg(tmp_path, enabled_models=["kokoro", "moss-nano-cpu"], max_concurrent_requests=2,
               model_unload_on_switch=False, moss_process_isolation_enabled=False)
    cfg.synthesis_idle_timeout_seconds = 0.3
    app = create_app(cfg)
    state = app.state.angevoice
    engine = state.model_manager.get_engine("moss-nano-cpu", load=False)
    engine._engine._loaded = True
    release = Event()

    def render(**kwargs):
        assert release.wait(5)
        return _recording()

    engine._engine.synthesize = Mock(side_effect=render)
    with TestClient(app) as client:
        try:
            for model, status in (("moss-nano-cpu", 504), ("moss", 503), ("moss-cpu", 503)):
                response = client.post("/v1/audio/speech", json={"input": "测试。", "model": model})
                assert response.status_code == status, response.text
            with client.websocket_connect("/ws/v1/tts") as ws:
                ws.send_json({"model": "moss-tts-nano-cpu", "text": "别名。"})
                assert ws.receive_json()["code"] == "worker_draining"
            assert not state.synthesis.draining.blocks("kokoro")
            assert engine._engine.synthesize.call_count == 1 and not state.tts_semaphore.locked()
        finally:
            release.set()


def test_nonisolated_upload_is_quarantined_until_actual_thread_exit(tmp_path):
    cfg = _cfg(tmp_path, enabled_models=["zipvoice", "kokoro"], default_model="zipvoice",
               max_concurrent_requests=1, zipvoice_process_isolation_enabled=False, request_timeout_seconds=2)
    cfg.synthesis_idle_timeout_seconds = 0.3
    app = create_app(cfg)
    state = app.state.angevoice
    engine = state.model_manager.get_engine("zipvoice", load=False)
    files, release = [], Event()

    def render(**kwargs):
        files.append(Path(kwargs["prompt_audio_path"]))
        assert release.wait(5)
        return _recording()

    engine.runtime = SimpleNamespace(loaded=True, sample_rate=24000, last_metrics={}, synthesize=render)
    with TestClient(app) as client:
        def post():
            return client.post("/api/tts", data={"model": "zipvoice", "text": "你好。", "prompt_text": "参考。"},
                               files={"reference_audio": ("sample.wav", _recording(), "audio/wav")})
        try:
            response = post()
            assert response.status_code == 504 and response.json()["detail"]["code"] == "worker_timeout", response.text
            assert state.tts_semaphore.locked() and state.reserved_request_ids
            rejected = post()
            assert rejected.status_code == 503 and rejected.json()["detail"]["code"] == "worker_draining"
            assert rejected.headers["x-request-id"] == rejected.json()["detail"]["request_id"]
            # A different model cannot use the only slot while the upload is still in use.
            other = client.post("/v1/audio/speech", json={"model": "kokoro", "input": "你好。", "voice": "zm_010"})
            assert other.status_code == 503 and other.json()["detail"]["code"] == "worker_draining"
            with client.websocket_connect("/ws/v1/tts") as ws:
                ws.send_json({"model": "kokoro", "text": "你好。"})
                assert ws.receive_json()["code"] == "worker_draining"
            assert len(files) == 1 and files[0].exists()
        finally:
            release.set()
        until = monotonic() + 2
        while state.reserved_request_ids and monotonic() < until:
            time.sleep(0.01)
        assert not state.reserved_request_ids and not state.tts_semaphore.locked()
        assert not files[0].exists() and not state.cache_size() and not list(tmp_path.rglob("*.wav"))
        assert post().status_code == 200 and len(files) == 2


def test_saved_legacy_limit_and_explicit_zero_survive_reload(tmp_path):
    from kokoro_tts.admin_config_schema import load_runtime_config, save_runtime_config_values

    path = tmp_path / "runtime-config.json"
    cfg = _cfg(tmp_path, runtime_config_file=path)
    for limit in (300, 0):
        save_runtime_config_values(cfg, {"request_timeout_seconds": limit, "cache_max_items": 8})
        cfg = _cfg(tmp_path, runtime_config_file=path, request_timeout_seconds=90)
        load_runtime_config(cfg)
        assert cfg.request_timeout_seconds == limit
        assert cfg.cache_max_items == 8 and cfg.synthesis_idle_timeout_seconds == 600


@pytest.mark.parametrize(("value", "expected"), [(None, 0), ("0", 0), ("90", 90)])
def test_total_deadline_is_opt_in_without_disabling_idle(monkeypatch, value, expected):
    from kokoro_tts.config_env import apply_env

    monkeypatch.delenv("KOKORO_REQUEST_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("ANGEVOICE_SYNTHESIS_IDLE_TIMEOUT_SECONDS", raising=False)
    if value is not None:
        monkeypatch.setenv("KOKORO_REQUEST_TIMEOUT_SECONDS", value)
    cfg = TTSConfig()
    apply_env(cfg)
    assert cfg.request_timeout_seconds == expected and cfg.synthesis_idle_timeout_seconds == 600
