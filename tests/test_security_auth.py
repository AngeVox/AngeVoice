import pytest

from fastapi import Depends, FastAPI, WebSocket
from fastapi.testclient import TestClient


def _browser_auth_client(tmp_path, mode, *, origins=None, browser_origins="", base_url="https://voice.example.test"):
    """用真实认证依赖验证处理器能否被跨来源浏览器调用。"""
    from kokoro_tts.admin_auth import make_verify_admin
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import API_SESSION_COOKIE, create_api_session_cookie, make_verify_api_key

    cfg = TTSConfig(api_key="synthetic-session-key", admin_enabled=True, credentials_dir=tmp_path, browser_allowed_origins=browser_origins,
                    admin_credentials_file=tmp_path / "admin.json")
    if origins is not None:
        cfg.cors_origins = origins
    verify = make_verify_admin(cfg) if mode == "basic" else make_verify_api_key(cfg)
    app = FastAPI()
    app.state.calls = 0

    @app.post("/write", dependencies=[Depends(verify)])
    async def write():
        app.state.calls += 1
        return {"ok": True}

    client = TestClient(app, base_url=base_url)
    if mode == "basic":
        import base64
        client.headers["Authorization"] = "Basic " + base64.b64encode(b"admin:synthetic-password").decode()
    else:
        client.cookies.set(API_SESSION_COOKIE, create_api_session_cookie(cfg.api_key))
    return client


@pytest.mark.parametrize("mode", ["cookie", "basic"])
@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example.test", "Sec-Fetch-Site": "same-site"},
    {"Origin": "https://voice.example.test.evil.invalid"},
    {"Origin": "http://voice.example.test"},
    {"Origin": "https://voice.example.test:8443"},
    {"Origin": "null"},
    {"Origin": "https://voice.example.test/path"},
    {"Origin": "https://voice.example.test?"},
    {"Origin": "https://voice.example.test#"},
    {"Origin": "https://user@voice.example.test"},
    {"Origin": "https://voice.example.test:bad"},
    {"Origin": "https://voice.example.test:0"},
    {"Origin": "https://voice.example.test:65536"},
    {"Origin": "https://voice.example.test\n.evil.invalid"},
    {"Referer": "https://evil.example.test/form"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
])
def test_browser_automatic_credentials_reject_foreign_writes(tmp_path, monkeypatch, mode, headers):
    monkeypatch.setenv("KOKORO_ADMIN_PASSWORD", "synthetic-password")
    monkeypatch.setenv("KOKORO_ADMIN_USERNAME", "admin")
    with _browser_auth_client(tmp_path, mode) as client:
        response = client.post("/write", headers=headers, data={"text": "synthetic form"})
        assert response.status_code == 403
        assert client.app.state.calls == 0


@pytest.mark.parametrize("mode", ["cookie", "basic"])
@pytest.mark.parametrize("headers", [
    {}, {"Origin": "https://voice.example.test"},
    {"Origin": "https://VOICE.example.test:443"},
    {"Referer": "https://voice.example.test/studio"},
    {"Sec-Fetch-Site": "same-origin"},
])
def test_browser_auth_preserves_same_origin_and_native_clients(tmp_path, monkeypatch, mode, headers):
    monkeypatch.setenv("KOKORO_ADMIN_PASSWORD", "synthetic-password")
    monkeypatch.setenv("KOKORO_ADMIN_USERNAME", "admin")
    with _browser_auth_client(tmp_path, mode) as client:
        assert client.post("/write", headers=headers).status_code == 200
        assert client.app.state.calls == 1


def test_browser_auth_allows_only_explicit_cors_origin_and_keeps_bearer(tmp_path):
    with _browser_auth_client(tmp_path, "cookie", origins=["https://studio.example.test"]) as client:
        assert client.post("/write", headers={"Origin": "https://studio.example.test"}).status_code == 200
        assert client.post("/write", headers={"Origin": "https://foreign.invalid"}).status_code == 403
        assert client.post("/write", headers={"Origin": "https://foreign.invalid",
                           "Authorization": "Bearer synthetic-session-key"}).status_code == 200


def test_cors_wildcard_does_not_authorize_automatic_credentials(tmp_path):
    with _browser_auth_client(tmp_path, "cookie", origins=["*"]) as client:
        assert client.post("/write", headers={"Origin": "https://foreign.invalid"}).status_code == 403
        assert client.app.state.calls == 0


@pytest.mark.asyncio
async def test_browser_origin_checks_preserve_read_and_unconfigured_api(tmp_path):
    from fastapi import Request
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import API_SESSION_COOKIE, create_api_session_cookie, make_verify_api_key
    scope = {"type": "http", "method": "GET", "scheme": "https", "path": "/read",
             "query_string": b"", "headers": [(b"host", b"voice.example.test"),
             (b"origin", b"https://foreign.invalid"),
             (b"cookie", f"{API_SESSION_COOKIE}={create_api_session_cookie('synthetic-session-key')}".encode())]}
    cfg = TTSConfig(api_key="synthetic-session-key", api_key_file=tmp_path / "key")
    assert await make_verify_api_key(cfg)(Request(scope)) is None
    scope["method"] = "POST"
    cfg.api_key = ""
    assert await make_verify_api_key(cfg)(Request(scope)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("origin,allowed", [
    ("https://voice.example.test", True), ("https://VOICE.example.test:443", True),
    ("https://evil.example.test", False), ("null", False),
    ("https://voice.example.test:8443", False),
])
async def test_websocket_cookie_checks_origin_but_explicit_token_remains_compatible(origin, allowed):
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import API_SESSION_COOKIE, create_api_session_cookie, verify_ws_key
    cookie = f"{API_SESSION_COOKIE}={create_api_session_cookie('synthetic-session-key')}"
    connection = WebSocket({"type": "websocket", "scheme": "wss", "path": "/ws/v1/tts",
                            "query_string": b"", "headers": [(b"host", b"voice.example.test"),
                            (b"origin", origin.encode()), (b"cookie", cookie.encode())]}, receive=None, send=None)
    cfg = TTSConfig(api_key="synthetic-session-key")
    assert await verify_ws_key(cfg, connection) is allowed
    assert await verify_ws_key(cfg, connection, token="synthetic-session-key") is True


@pytest.mark.asyncio
async def test_browser_cookie_origin_handles_ipv6_without_trusting_forwarded_headers(tmp_path):
    from fastapi import HTTPException, Request
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import API_SESSION_COOKIE, create_api_session_cookie, make_verify_api_key
    cookie = f"{API_SESSION_COOKIE}={create_api_session_cookie('synthetic-session-key')}"
    verify = make_verify_api_key(TTSConfig(api_key="synthetic-session-key", api_key_file=tmp_path / "key"))
    for origin, allowed in [("http://[::1]:7860", True), ("http://[::1]", False),
                            ("https://public.example.test", False)]:
        request = Request({"type": "http", "method": "POST", "scheme": "http", "path": "/write",
                           "query_string": b"", "headers": [(b"host", b"[::1]:7860"),
                           (b"origin", origin.encode()), (b"cookie", cookie.encode()),
                           (b"x-forwarded-host", b"public.example.test"), (b"x-forwarded-proto", b"https")]})
        if allowed:
            assert await verify(request) is None
        else:
            with pytest.raises(HTTPException) as error:
                await verify(request)
            assert error.value.status_code == 403


def test_browser_session_logout_checks_origin(tmp_path):
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.routes.auth import create_auth_router
    app = FastAPI()
    app.include_router(create_auth_router(TTSConfig(api_key="synthetic-session-key")))
    with TestClient(app, base_url="https://voice.example.test") as client:
        assert client.delete("/v1/auth/session", headers={"Origin": "https://evil.example.test"}).status_code == 403
        assert client.delete("/v1/auth/session", headers={"Origin": "https://voice.example.test"}).status_code == 200


def test_extract_bearer_token_trims_whitespace_and_supports_mixed_case():
    from kokoro_tts.security import _extract_bearer_token

    assert _extract_bearer_token("Bearer abc123") == "abc123"
    assert _extract_bearer_token("bearer   abc123  ") == "abc123"
    assert _extract_bearer_token("BeAreR\tabc123\n") == "abc123"
    assert _extract_bearer_token("Token abc123") == ""


def test_extract_bearer_token_rejects_no_separator():
    """Bearer token whitespace validation."""
    from kokoro_tts.security import _extract_bearer_token

    assert _extract_bearer_token("Bearerexpected-token") == ""
    assert _extract_bearer_token("bearerabc123") == ""
    assert _extract_bearer_token("") == ""
    assert _extract_bearer_token("Bearer") == ""


def test_api_session_cookie_roundtrip_and_expiry():
    from kokoro_tts.security import create_api_session_cookie, verify_api_session_cookie

    cookie = create_api_session_cookie("expected-token", now=100.0)
    assert "expected-token" not in cookie
    assert verify_api_session_cookie(cookie, "expected-token", now=101.0) is True
    assert verify_api_session_cookie(cookie, "rotated-token", now=101.0) is False
    assert verify_api_session_cookie(cookie, "expected-token", now=100.0 + 31 * 24 * 60 * 60) is False


@pytest.mark.asyncio
async def test_verify_ws_key_accepts_token_with_surrounding_spaces():
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import verify_ws_key

    class _WS:
        headers = {"authorization": "Bearer   expected-token   "}

    cfg = TTSConfig(api_key="expected-token")
    assert await verify_ws_key(cfg, _WS()) is True


@pytest.mark.asyncio
async def test_verify_ws_key_accepts_httponly_api_session_cookie():
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import API_SESSION_COOKIE, create_api_session_cookie, verify_ws_key

    class _WS:
        headers = {"cookie": f"{API_SESSION_COOKIE}={create_api_session_cookie('expected-token')}"}

    assert await verify_ws_key(TTSConfig(api_key="expected-token"), _WS()) is True

@pytest.mark.asyncio
async def test_verify_api_key_unicode_token_returns_unauthorized_not_type_error():
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import make_verify_api_key
    from fastapi import HTTPException

    class _Request:
        headers = {"Authorization": "Bearer expected…token"}

    verify = make_verify_api_key(TTSConfig(api_key="expected-token"))
    with pytest.raises(HTTPException) as err:
        await verify(_Request())
    assert err.value.status_code == 401
    assert err.value.detail == "Invalid or missing API key"


@pytest.mark.asyncio
async def test_verify_ws_key_unicode_token_is_false_not_type_error():
    from kokoro_tts.config import TTSConfig
    from kokoro_tts.security import verify_ws_key

    class _WS:
        headers = {"authorization": "Bearer expected…token"}

    assert await verify_ws_key(TTSConfig(api_key="expected-token"), _WS()) is False
