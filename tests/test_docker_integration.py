"""Docker 内集成测试 — 验证 HTTP + WebSocket 端点（mock 模型）"""

import json
import struct
import base64
from unittest.mock import MagicMock, patch, PropertyMock

import numpy as np
import pytest
from httpx import AsyncClient, ASGITransport


def _route_paths(app):
    """Return registered route paths without assuming every route object exposes .path.

    FastAPI/Starlette may include router or mount sentinel objects whose public
    attributes vary between versions.  _IncludedRouter objects (Starlette ≥0.46)
    wrap an ``original_router`` whose inner routes *do* expose .path, so we
    recurse into those as well.
    """
    paths = []
    for route in app.routes:
        p = getattr(route, "path", None)
        if isinstance(p, str):
            paths.append(p)
        # _IncludedRouter wraps an APIRouter — recurse into it
        inner = getattr(route, "original_router", None)
        if inner is not None:
            for ir in getattr(inner, "routes", []):
                p = getattr(ir, "path", None)
                if isinstance(p, str):
                    paths.append(p)
    return paths


def _websocket_routes(app, path: str):
    from fastapi.routing import APIWebSocketRoute

    matches = []
    for route in app.routes:
        if getattr(route, "path", None) == path and isinstance(route, APIWebSocketRoute):
            matches.append(route)
        inner = getattr(route, "original_router", None)
        if inner is not None:
            for ir in getattr(inner, "routes", []):
                if getattr(ir, "path", None) == path and isinstance(ir, APIWebSocketRoute):
                    matches.append(ir)
    return matches


@pytest.fixture
def mock_engine():
    """创建完全 mock 的 TTSEngine"""
    engine = MagicMock()
    engine._loaded = True
    engine._device = "cpu"
    engine.is_loaded = True
    engine.config = MagicMock()
    engine.config.sample_rate = 24000
    engine.config.max_text_length = 10000
    engine.config.get_voices.return_value = ["zm_010", "zf_001"]
    # 合成函数默认抛出 ValueError，用于空文本测试。
    engine.synthesize.side_effect = ValueError("文本不能为空")
    return engine


@pytest.fixture
def app_with_mock(mock_engine):
    """创建带 mock engine 的 FastAPI app"""
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.server import create_app

    config = TTSConfig()
    return create_app(config=config, engine=mock_engine)


class TestHTTPEndpoints:
    """HTTP 端点测试"""

    @pytest.mark.asyncio
    async def test_health(self, app_with_mock):
        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/health")
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "ok"
            assert "device" in data

    @pytest.mark.asyncio
    async def test_voices(self, app_with_mock):
        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/v1/audio/voices")
            assert resp.status_code == 200
            assert "voices" in resp.json()

    @pytest.mark.asyncio
    async def test_model_and_voice_lists_can_require_api_key(self, mock_engine):
        from kokoro_tts.config import TTSConfig
        from kokoro_tts.server import create_app

        config = TTSConfig(api_key="secret-token", public_status_endpoints=False)
        app = create_app(config=config, engine=mock_engine)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/v1/models")).status_code == 401
            assert (await client.get("/v1/audio/voices")).status_code == 401
            headers = {"Authorization": "Bearer secret-token"}
            assert (await client.get("/v1/models", headers=headers)).status_code == 200
            assert (await client.get("/v1/audio/voices", headers=headers)).status_code == 200


    @pytest.mark.asyncio
    async def test_capabilities_and_voice_details(self, app_with_mock):
        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            voices_resp = await client.get("/v1/audio/voices")
            assert voices_resp.status_code == 200
            voices_data = voices_resp.json()
            assert "voice_details" in voices_data
            assert voices_data["capabilities"]["supports_speed"] is True

            caps_resp = await client.get("/v1/tts/capabilities")
            assert caps_resp.status_code == 200
            caps_data = caps_resp.json()
            assert caps_data["service"] == "AngeVoice"
            assert "models" in caps_data

    @pytest.mark.asyncio
    async def test_openai_tts_base64_response(self, app_with_mock, mock_engine):
        mock_engine.synthesize.side_effect = None
        mock_engine.synthesize.return_value = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 100

        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/v1/audio/speech", json={
                "text": "你好世界",
                "voice": "zm_010",
                "speed": 1.0,
                "response_encoding": "base64",
            })
            assert resp.status_code == 200
            data = resp.json()
            assert data["encoding"] == "base64"
            assert data["audio_base64"].startswith("data:audio/wav;base64,")
            # 确认 data_url 已移除（M4 修复）
            assert "data_url" not in data


    @pytest.mark.asyncio
    async def test_invalid_response_encoding_returns_400(self, app_with_mock, mock_engine):
        """无效的 response_encoding 应返回 400"""
        mock_engine.synthesize.side_effect = None
        mock_engine.synthesize.return_value = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 100

        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/v1/audio/speech", json={
                "text": "测试",
                "voice": "zm_010",
                "response_encoding": "xml",
            })
            assert resp.status_code == 400

    @pytest.mark.asyncio
    async def test_voices_detail_false(self, app_with_mock):
        """detail=false 时不应返回 voice_details"""
        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/v1/audio/voices?detail=false")
            assert resp.status_code == 200
            data = resp.json()
            assert "voice_details" not in data

    @pytest.mark.asyncio
    async def test_base64_response_has_request_id_header(self, app_with_mock, mock_engine):
        """base64 JSON 响应应包含 X-Request-ID header"""
        mock_engine.synthesize.side_effect = None
        mock_engine.synthesize.return_value = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 100

        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/v1/audio/speech", json={
                "text": "测试",
                "voice": "zm_010",
                "response_encoding": "base64",
            })
            assert resp.status_code == 200
            assert "X-Request-ID" in resp.headers
            data = resp.json()
            assert data["request_id"] == resp.headers["X-Request-ID"]

    @pytest.mark.asyncio
    async def test_openai_tts_success(self, app_with_mock, mock_engine):
        mock_engine.synthesize.side_effect = None
        mock_engine.synthesize.return_value = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 100

        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/v1/audio/speech", json={
                "text": "你好世界",
                "voice": "zm_010",
                "speed": 1.0,
            })
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "audio/wav"

    @pytest.mark.asyncio
    async def test_openai_tts_empty_text(self, app_with_mock):
        """空文本应返回 4xx（Pydantic min_length 校验返回 422）"""
        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/v1/audio/speech", json={
                "text": "",
                "voice": "zm_010",
            })
            assert resp.status_code in (400, 422)

    @pytest.mark.asyncio
    async def test_api_tts_post(self, app_with_mock, mock_engine):
        mock_engine.synthesize.side_effect = None
        mock_engine.synthesize.return_value = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 100

        transport = ASGITransport(app=app_with_mock)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/tts", json={
                "text": "测试接口",
                "voice": "zm_010",
                "speed": 1.0,
            })
            assert resp.status_code == 200

    def test_routes_intact(self, app_with_mock):
        """验证所有原有路由未被破坏"""
        routes = _route_paths(app_with_mock)
        assert "/v1/audio/speech" in routes
        assert "/api/tts" in routes
        assert "/health" in routes
        assert "/v1/audio/voices" in routes
        assert "/" in routes
        assert "/ws/v1/tts" in routes


class TestWebSocketStructure:
    """WebSocket 端点结构验证"""

    def test_ws_route_exists(self, app_with_mock):
        routes = _route_paths(app_with_mock)
        assert "/ws/v1/tts" in routes

    def test_ws_handler_is_websocket(self, app_with_mock):
        """验证 WebSocket handler 注册正确"""
        ws_routes = _websocket_routes(app_with_mock, '/ws/v1/tts')
        assert len(ws_routes) == 1
        route = ws_routes[0]
        # WebSocket 路由应支持 websocket 方法。
        assert hasattr(route, 'endpoint')

    def test_ws_error_frame_counts_as_error(self, app_with_mock, mock_engine):
        """WebSocket 返回 error 帧时，不应被统计成 requests_ok。"""
        from fastapi.testclient import TestClient

        mock_engine.synthesize_stream.return_value = iter([
            {"type": "error", "message": "不支持的流式格式：mp3"},
        ])

        with TestClient(app_with_mock) as client:
            with client.websocket_connect("/ws/v1/tts") as ws:
                ws.send_json({"text": "你好", "voice": "zm_010", "format": "mp3"})
                msg = ws.receive_json()
                assert msg["type"] == "error"
                assert msg["request_id"]

            stats = client.get("/stats").json()
            assert stats["requests_error"] == 1
            assert stats["requests_ok"] == 0


class TestStreamEncoding:
    """流式编码测试"""

    def test_pcm_s16le_encoding(self):
        """PCM s16le: float32 -> int16 -> bytes"""
        audio = np.array([0.0, 0.5, -0.5, 1.0, -1.0], dtype=np.float32)
        audio_int16 = (audio * 32767).astype(np.int16)
        result = audio_int16.tobytes()

        assert isinstance(result, bytes)
        assert len(result) == 10  # 5 samples * 2 bytes
        samples = struct.unpack("<5h", result)
        assert samples[0] == 0
        assert samples[1] == 16383
        assert samples[2] == -16383
        assert samples[3] == 32767
        assert samples[4] == -32767

    def test_wav_encoding(self):
        """WAV 编码返回有效 RIFF 头"""
        import soundfile as sf
        from io import BytesIO

        audio = np.random.randn(24000).astype(np.float32)  # 1秒
        audio = np.clip(audio, -1.0, 1.0)
        buffer = BytesIO()
        sf.write(buffer, audio, 24000, format="WAV")
        result = buffer.getvalue()

        assert result[:4] == b"RIFF"
        assert result[8:12] == b"WAVE"
        # WAV 大小应该合理。
        assert len(result) > 48000

    def test_pcm_roundtrip(self):
        """PCM 编码后解码应还原"""
        original = np.array([0.0, 0.3, -0.7, 1.0, -1.0], dtype=np.float32)
        audio_int16 = (original * 32767).astype(np.int16)
        encoded = audio_int16.tobytes()
        decoded = np.frombuffer(encoded, dtype=np.int16).astype(np.float32) / 32767

        np.testing.assert_array_almost_equal(original, decoded, decimal=4)

    def test_large_audio_encoding(self):
        """大块音频编码不崩溃"""
        audio = np.random.randn(24000 * 10).astype(np.float32)  # 10秒
        audio = np.clip(audio, -1.0, 1.0)
        audio_int16 = (audio * 32767).astype(np.int16)
        result = audio_int16.tobytes()

        assert len(result) == 24000 * 10 * 2  # 10秒 * 24000样本 * 2字节


class TestConfigStreamFields:
    """配置流式字段测试"""

    def test_stream_defaults(self):
        from kokoro_tts.config import TTSConfig
        config = TTSConfig()
        assert config.stream_enabled is True
        assert config.stream_format == "pcm_s16le"

    def test_stream_custom(self):
        from kokoro_tts.config import TTSConfig
        config = TTSConfig(stream_enabled=False, stream_format="wav")
        assert config.stream_enabled is False
        assert config.stream_format == "wav"


@pytest.mark.asyncio
async def test_v1_admin_cache_clear_alias_requires_admin_auth(mock_engine, tmp_path):
    """The legacy /v1/admin alias must not be callable with normal API credentials."""
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.server import create_app

    config = TTSConfig(admin_enabled=True, api_key="api-token", admin_credentials_file=tmp_path / "admin-credentials.json")
    app = create_app(config=config, engine=mock_engine)
    state = app.state.angevoice
    state.cache_set("nas-compat", (b"cache-bytes", "audio/wav"), text="缓存证据")
    assert state.cache_size() == 1
    token = base64.b64encode(b"admin:admin123").decode("ascii")
    admin_headers = {"Authorization": f"Basic {token}"}
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        api_response = await client.post("/v1/admin/cache/clear", headers={"Authorization": "Bearer api-token"})
        assert api_response.status_code == 401
        diagnostics_api_response = await client.post("/v1/diagnostics/resources/release", headers={"Authorization": "Bearer api-token"})
        assert diagnostics_api_response.status_code == 401
        response = await client.post("/v1/admin/cache/clear", headers=admin_headers)
        assert response.status_code == 200
        payload = response.json()
        assert payload["cleared_cache_items"] == 1
        assert payload["after"]["cache_items"] == 0
        assert payload["compatibility_alias"] == "/v1/admin/cache/clear"
        assert payload["canonical_endpoint"] == "/v1/diagnostics/resources/release"

        state.cache_set("canonical", (b"cache-bytes", "audio/wav"), text="缓存证据")
        canonical_response = await client.post("/v1/diagnostics/resources/release", headers=admin_headers)
        assert canonical_response.status_code == 200
        assert canonical_response.json()["cleared_cache_items"] == 1
