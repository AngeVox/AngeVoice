"""Cancellation and replacement through the service boundary; no model weights or GPU."""

import multiprocessing as mp
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.contracts.errors import EngineError
from kokoro_tts.engine_manager import EngineManager
from kokoro_tts.server import create_app
from kokoro_tts.services.state_parts import request_registry
from kokoro_tts.workers import EngineProcessClient, EngineWorkerSpec


def _cfg(tmp_path, **kwargs):
    return TTSConfig(model_dir=tmp_path, startup_preload_enabled=False, cache_enabled=False,
                     model_idle_timeout_seconds=0, update_check_enabled=False, **kwargs)


@pytest.mark.parametrize("visible", [True, False])
def test_full_queue_allows_only_the_authenticated_stop_and_keeps_qps(tmp_path, visible):
    cfg = _cfg(tmp_path, api_key="synthetic-control-key", queue_status_enabled=visible,
               max_queue_length=1, rate_limit_qps=0.01, rate_limit_burst=3)
    app = create_app(cfg)
    state = app.state.angevoice
    entered, release = Event(), Event()

    def render(_request):
        entered.set()
        assert release.wait(10)
        return b"discarded", "audio/wav"

    state.synthesis.response_bytes = render
    headers = {"Authorization": f"Bearer {cfg.api_key}", "X-Client-Request-ID": "active-job"}
    speech = "/v1/audio/speech"
    stop = "/v1/audio/requests/active-job/cancel"
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        result = pool.submit(client.post, speech, json={"input": "测试。"}, headers=headers)
        try:
            assert entered.wait(5)
            assert client.post(speech, json={"input": "另一个请求。"}, headers=headers).json()["error"] == "queue_full"
            assert client.post(stop).status_code == 401
            assert client.post("/v1/audio/requests/abc/cancel", headers=headers).status_code == 400
            assert not state.is_cancelled("active-job")
            assert client.post(stop, headers=headers).json() == {
                "known": True, "ok": True, "request_id": "active-job", "status": "cancelling",
            }
            assert client.post(stop, headers=headers).json()["error"] == "rate_limit_exceeded"
            assert state.request_is_active("active-job") and not state._idle_restart_safe()
        finally:
            release.set()
        assert result.result(5).status_code == 499
        assert not state.has_inflight_requests() and not state.is_cancelled("active-job")


def test_pre_cancel_is_bounded_expires_and_never_blocks_idle(tmp_path, monkeypatch):
    app = create_app(_cfg(tmp_path, rate_limit_qps=0))
    state = app.state.angevoice
    state.synthesis.response_bytes = Mock(return_value=(b"fresh", "audio/wav"))
    now = 10.0
    monkeypatch.setattr(request_registry, "time", SimpleNamespace(time=time.time, monotonic=lambda: now))
    submit = {"json": {"input": "测试。"}, "headers": {"X-Client-Request-ID": "pending-id"}}
    stop = "/v1/audio/requests/pending-id/cancel"
    with TestClient(app) as client:
        assert client.post(stop).json()["known"] is False
        assert not state.request_snapshot() and not state.request_is_active("pending-id")
        assert state._idle_restart_safe()
        assert client.post("/v1/audio/speech", **submit).status_code == 499
        state.synthesis.response_bytes.assert_not_called()
        assert not state.is_cancelled("pending-id")
        for index in range(request_registry._MAX_PRE_CANCELS + 1):
            state.request_cancel(f"pending-{index}")
        assert not state.is_cancelled("pending-0") and state.is_cancelled("pending-1")
        with state.reserve_request_id("pending-1"):
            now += request_registry._PRE_CANCEL_TTL_SECONDS + 1
            assert state.is_cancelled("pending-1") and not state._idle_restart_safe()
            assert state.request_info("pending-2") is None
            state.finish_request("pending-1", "cancelled")
        assert not state.pending_cancellations and state._idle_restart_safe()
        submit["headers"]["X-Client-Request-ID"] = "pending-2"
        assert client.post("/v1/audio/speech", **submit).content == b"fresh"


@pytest.mark.parametrize("failure", ["provider", "unhealthy", "still_owned"])
def test_replacement_waits_for_previous_runtime_release(tmp_path, failure):
    manager = EngineManager(_cfg(tmp_path, enabled_models=["kokoro", "moss"]))
    old = Mock(requested_provider="cpu", is_healthy=failure != "unhealthy",
               is_loaded=True, owns_process=failure == "still_owned")
    if not old.owns_process:
        old.unload.side_effect = RuntimeError("private release error")
    manager._engines["moss"] = old
    fresh = Mock(requested_provider="cuda", is_loaded=False, is_healthy=True)
    manager._create_engine = Mock(return_value=fresh)
    target = "moss-nano-cpu" if failure == "unhealthy" else "moss-nano-cuda"
    for load in (False, True):
        with pytest.raises(HTTPException) as blocked:
            manager.get_engine(target, load=load)
        assert blocked.value.status_code == 503 and "private" not in blocked.value.detail
        assert manager._engines["moss"] is old and "moss" in manager._pending_rebuild
        manager._create_engine.assert_not_called()
    old.owns_process = old.is_loaded = False
    old.unload.side_effect = None
    assert manager.get_engine(target) is fresh
    assert not manager._pending_rebuild
    fresh.load.assert_called_once()


class _PausedNativeWorker:
    def __init__(self, config, _provider):
        self.config = config

    def load(self):
        self.identity = uuid4().hex

    def metadata(self):
        return {"loaded": True, "identity": self.identity, "actual_provider": "cuda"}

    def unload(self):
        pass

    def synthesize_stream_push(self, *, emit, cancel_check, **kwargs):
        emit({"type": "started", "stream_mode": "native"})
        emit({"type": "audio", "data": "AQI=", "index": 0})
        deadline = time.monotonic() + 10
        while not cancel_check():
            if time.monotonic() > deadline:
                raise TimeoutError("cancel signal missing")
            time.sleep(0.01)
        self.config.stopping.set()
        if self.config.stuck:
            time.sleep(10)
        else:
            assert self.config.release.wait(10)


def test_unsuccessful_worker_kill_keeps_ownership_and_rejects_reuse(tmp_path):
    worker = EngineProcessClient(config=_cfg(tmp_path), spec=EngineWorkerSpec("ming-omni", _PausedNativeWorker))
    process = worker._process = Mock()
    process.is_alive.return_value = True
    worker._loaded = True
    with pytest.raises(EngineError):
        worker.close(kill=True)
    assert worker._process is process and worker.alive and not worker.is_healthy
    with pytest.raises(EngineError):
        worker.start()
    process.is_alive.return_value = False
    process.exitcode = -9
    worker.close(kill=True)
    assert worker._process is None


@pytest.mark.integration
@pytest.mark.parametrize("stuck", [False, True])
def test_ming_cancel_notice_does_not_release_a_busy_native_worker(tmp_path, stuck):
    app = create_app(_cfg(tmp_path, enabled_models=["kokoro", "ming-omni"], stream_enabled=True))
    state = app.state.angevoice
    manager = state.model_manager
    adapter = manager.get_engine("ming-omni", load=False)
    adapter.settings = SimpleNamespace(provider="cuda", streaming_enabled=True, issue=lambda: None)
    ctx = mp.get_context("spawn")
    cfg = SimpleNamespace(stopping=ctx.Event(), release=ctx.Event(), stuck=stuck,
                          engine_process_stream_drain_seconds=0.8 if stuck else 5)
    worker = adapter._worker = EngineProcessClient(
        config=cfg, spec=EngineWorkerSpec("ming-omni", _PausedNativeWorker, "cuda"),
    )
    with TestClient(app) as client:
        before = worker.load(timeout=15)
        pid = worker.pid
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({"text": "测试。", "model": "ming-omni"})
            assert ws.receive_json()["type"] == "started"
            assert ws.receive_json()["type"] == "audio"
            ws.send_json({"type": "cancel"})
            assert ws.receive_json()["type"] == "cancelled"
            try:
                assert cfg.stopping.wait(3)
                assert manager._active_count("ming-omni") == 1 and state.has_inflight_requests()
                assert not manager.unload_model("ming-omni", raise_if_busy=False)
            finally:
                if not stuck:
                    cfg.release.set()
            assert ws.receive()["type"] == "websocket.close"
        assert not state.has_inflight_requests()
        if stuck:
            assert not worker.alive
            assert worker.load(timeout=15)["identity"] != before["identity"]
        else:
            assert worker.pid == pid and worker.is_loaded
            assert worker.request("metadata", timeout=5) == before
