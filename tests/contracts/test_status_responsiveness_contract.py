"""加载期间的真实 HTTP/WS 响应合同；替身不代表模型推理。"""

from __future__ import annotations

import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from websockets.sync.client import connect

from kokoro_tts.config import TTSConfig
from kokoro_tts.server import create_app


pytestmark = [pytest.mark.contract, pytest.mark.integration]
API_KEY = "status-responsiveness-test-key"


class _BlockingLoadEngine:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.is_loaded = False
        self.is_healthy = True
        self.default_voice = "zm_010"
        self.config = SimpleNamespace(sample_rate=24000, max_text_length=10000)

    def load(self):
        self.started.set()
        assert self.release.wait(10), "测试必须释放加载屏障"
        self.is_loaded = True

    def unload(self, **kwargs):
        self.is_loaded = False

    def get_voices(self):
        return [self.default_voice]

    def metadata(self):
        return {"id": "kokoro", "loaded": self.is_loaded, "sample_rate": 24000}


@pytest.fixture
def loading_server(tmp_path, monkeypatch):
    engine = _BlockingLoadEngine()
    cfg = TTSConfig(
        api_key=API_KEY, enabled_models=["kokoro"], admin_enabled=True,
        admin_credentials_file=tmp_path / "admin.json", rate_limit_qps=0,
        model_idle_timeout_seconds=0,
    )
    app = create_app(cfg, engine=engine)
    engine.app_state = app.state.angevoice
    entered = threading.Event()
    manager = app.state.angevoice.model_manager

    def observed(method):
        def call(*args, **kwargs):
            if engine.started.is_set():
                entered.set()
            return method(*args, **kwargs)
        return call

    for name in ("current_snapshot", "list_models", "catalog_snapshot", "get_engine", "drop_model"):
        monkeypatch.setattr(manager, name, observed(getattr(manager, name)))

    async def completed_audio(request):
        # 只隔离出响应元数据读取，不把替身输出当作合成证据。
        return b"test-audio", "audio/wav"

    monkeypatch.setattr(app.state.angevoice.synthesis, "response_threaded", completed_audio)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    address = f"127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        yield address, engine, entered
    finally:
        engine.release.set()
        server.should_exit = True
        thread.join(10)
        sock.close()
        assert not thread.is_alive(), "测试服务必须退出"


@pytest.mark.parametrize("method,path,payload", [
    ("GET", "/v1/models", None),
    ("GET", "/v1/models/current", None),
    ("GET", "/v1/audio/voices", None),
    ("GET", "/v1/tts/capabilities", None),
    ("GET", "/admin/api/status", None),
    ("GET", "/", None),
    ("GET", "/api-docs", None),
    ("GET", "/v1/diagnostics/resources", None),
    ("POST", "/v1/audio/speech", {"input": "测试", "model": "kokoro", "response_encoding": "base64"}),
    ("POST", "/api/tts", {"text": "测试", "model": "kokoro", "response_encoding": "base64"}),
    ("GET", "/api/tts?text=test&model=kokoro&response_encoding=base64", None),
])
def test_loading_status_request_does_not_block_http_or_websocket(
    loading_server, method, path, payload,
):
    address, engine, entered = loading_server
    base = "http://" + address
    headers = {"Authorization": "Bearer " + API_KEY}

    def request(method, path, **kwargs):
        with httpx.Client(base_url=base, trust_env=False, timeout=8) as client:
            return client.request(method, path, **kwargs)

    with ThreadPoolExecutor(max_workers=2) as pool:
        loading = pool.submit(request, "POST", "/v1/models/kokoro/load", headers=headers)
        try:
            assert engine.started.wait(3)
            # Admin 使用既有测试 bootstrap 凭据；API key 不用于 Admin 认证。
            auth = httpx.BasicAuth("admin", "admin123") if path.startswith("/admin/") else None
            pending = pool.submit(request, method, path, headers={} if auth else headers, auth=auth, json=payload)
            assert entered.wait(3), "请求必须实际进入持锁状态查询"
            with httpx.Client(base_url=base, trust_env=False, timeout=.8) as client:
                response = client.post("/v1/auth/session", headers=headers)
            assert response.status_code == 200
            with connect("ws://" + address + "/ws/v1/tts", open_timeout=.8, proxy=None) as ws:
                ws.send(json.dumps({"text": "test", "token": "invalid-test-token"}))
                assert json.loads(ws.recv(timeout=.8))["type"] == "error"
            assert not pending.done(), "状态请求仍等待加载，但不能冻结事件循环"
        finally:
            engine.release.set()
        assert loading.result().status_code == 200
        assert pending.result().status_code == 200


@pytest.mark.parametrize("path,admin_auth", [
    ("/v1/models/kokoro/load", False),
    ("/admin/api/models/kokoro/load", True),
])
def test_load_metadata_can_wait_and_fall_back_without_blocking_http(loading_server, monkeypatch, path, admin_auth):
    address, engine, _ = loading_server
    metadata_started = threading.Event()
    metadata_release = threading.Event()

    def metadata():
        metadata_started.set()
        assert metadata_release.wait(5)
        return None

    monkeypatch.setattr(engine, "metadata", metadata)
    headers = {"Authorization": "Bearer " + API_KEY}
    engine.release.set()
    with httpx.Client(base_url="http://" + address, trust_env=False, timeout=8) as client:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(client.post, path, headers={} if admin_auth else headers,
                                  auth=("admin", "admin123") if admin_auth else None)
            try:
                assert metadata_started.wait(3)
                response = client.post("/v1/auth/session", headers=headers, timeout=.8)
                assert response.status_code == 200
                assert not pending.done()
            finally:
                metadata_release.set()
            response = pending.result()
    assert response.status_code == 200
    if admin_auth:
        assert response.json()["model"] is None
    else:
        assert response.json()["model"]["id"] == "kokoro"
        assert response.json()["model"]["loaded"] is True


def test_authenticated_websocket_waits_for_load_without_blocking_http(loading_server):
    address, engine, entered = loading_server
    headers = {"Authorization": "Bearer " + API_KEY}
    with httpx.Client(base_url="http://" + address, trust_env=False, timeout=8) as client:
        with ThreadPoolExecutor(max_workers=1) as pool:
            loading = pool.submit(client.post, "/v1/models/kokoro/load", headers=headers)
            try:
                assert engine.started.wait(3)
                with connect("ws://" + address + "/ws/v1/tts", open_timeout=1, proxy=None) as ws:
                    # 合法鉴权后进入管理器；空文本在释放屏障后按既有协议报错。
                    ws.send(json.dumps({"text": "", "model": "kokoro", "token": API_KEY}))
                    assert entered.wait(3)
                    response = client.post("/v1/auth/session", headers=headers, timeout=.8)
                    assert response.status_code == 200
                    assert not loading.done()
                    engine.release.set()
                    assert json.loads(ws.recv(timeout=3))["type"] == "error"
            finally:
                engine.release.set()
            assert loading.result().status_code == 200


@pytest.mark.parametrize("method,path,action,payload", [
    ("PATCH", "/admin/api/config", "apply_config_patch", {}),
    ("POST", "/admin/api/config/profile", "apply_config_profile", {"profile": "test"}),
])
def test_admin_config_rebuild_wait_does_not_block_http(
    loading_server, monkeypatch, method, path, action, payload,
):
    import kokoro_tts.routes.admin as admin

    monkeypatch.setattr(admin, action, lambda *args: (["kokoro_process_isolation_enabled"], [], True))
    address, engine, entered = loading_server
    headers = {"Authorization": "Bearer " + API_KEY}
    with httpx.Client(base_url="http://" + address, trust_env=False, timeout=8) as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            loading = pool.submit(client.post, "/v1/models/kokoro/load", headers=headers)
            try:
                assert engine.started.wait(3)
                pending = pool.submit(client.request, method, path, json=payload, auth=("admin", "admin123"))
                assert entered.wait(3)
                assert client.post("/v1/auth/session", headers=headers, timeout=.8).status_code == 200
                assert not pending.done()
            finally:
                engine.release.set()
            assert loading.result().status_code == 200
            result = pending.result()
            assert result.status_code == 200
            assert result.json()["rebuilt_models"] == ["kokoro"]


def test_repair_resource_snapshot_wait_does_not_block_http(loading_server, monkeypatch):
    from kokoro_tts.model_assets import ModelAssetService

    address, engine, _ = loading_server
    entered = threading.Event()
    release = threading.Event()

    def snapshot():
        entered.set()
        assert release.wait(5)
        return {"marker": "observed"}

    monkeypatch.setattr(ModelAssetService, "repair", lambda *args: {"ok": True})
    monkeypatch.setattr(engine.app_state, "resource_snapshot", snapshot)
    with httpx.Client(base_url="http://" + address, trust_env=False, timeout=8) as client:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(client.post, "/admin/api/assets/kokoro/repair", auth=("admin", "admin123"))
            try:
                assert entered.wait(3)
                response = client.post("/v1/auth/session", headers={"Authorization": "Bearer " + API_KEY}, timeout=.8)
                assert response.status_code == 200
            finally:
                release.set()
            response = pending.result()
    assert response.status_code == 200
    assert response.json()["resource_status"] == {"marker": "observed"}


def test_unload_restart_check_wait_does_not_block_http(loading_server, monkeypatch):
    address, engine, entered = loading_server
    state = engine.app_state
    state.cfg.restart_after_idle_unload_enabled = True
    # 模拟卸载刚完成，另一请求已开始加载；真正的安全检查仍读取Manager。
    monkeypatch.setattr(state.model_manager, "unload_model", lambda *args: True)
    headers = {"Authorization": "Bearer " + API_KEY}
    with httpx.Client(base_url="http://" + address, trust_env=False, timeout=8) as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            loading = pool.submit(client.post, "/v1/models/kokoro/load", headers=headers)
            try:
                assert engine.started.wait(3)
                pending = pool.submit(client.post, "/v1/models/kokoro/unload", headers=headers)
                assert entered.wait(3)
                assert client.post("/v1/auth/session", headers=headers, timeout=.8).status_code == 200
                assert not pending.done()
            finally:
                engine.release.set()
            assert loading.result().status_code == 200
            response = pending.result()
    assert response.status_code == 200
    assert response.json()["restart"]["scheduled"] is False
