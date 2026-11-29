"""Browser credentials remain usable behind TLS/Host-rewriting proxies."""

from __future__ import annotations

import pytest
from fastapi import WebSocket

from kokoro_tts.browser_origins import http_origin, normalize_browser_origins
from kokoro_tts.config import TTSConfig, load_config
from kokoro_tts.admin_config import (
    apply_admin_config_values, export_env_patch, save_runtime_config_values,
    validate_admin_config_values,
)
from kokoro_tts.security import API_SESSION_COOKIE, create_api_session_cookie, verify_ws_key
from tests.test_security_auth import _browser_auth_client


@pytest.mark.parametrize("raw", [
    "*", "https://*.example.test", "null", "file:///tmp", "https://user:pass@example.test",
    "https://example.test/", "https://example.test/path", "https://example.test?",
    "https://example.test#", "https://example.test:0", "https://example.test:65536",
    "https://example.test:bad", "https://example.test\\@evil.test", "https://exa\nmple.test",
    "https://example.test\x00", "https://%65xample.test", "https://[not-ipv6]",
    "https://example.test https://evil.test", "https://[::1]suffix", "https://example.test:",
])
def test_browser_origin_settings_reject_ambiguous_and_wildcard_values(raw):
    assert http_origin(raw) is None
    with pytest.raises(ValueError):
        validate_admin_config_values({"browser_allowed_origins": raw})


def test_browser_origin_settings_canonicalize_without_losing_nonstandard_ports():
    assert normalize_browser_origins(" HTTPS://VOICE.EXAMPLE.TEST:443 ,http://[0:0:0:0:0:0:0:1]:8000,https://voice.example.test ") == (
        "https://voice.example.test,http://[::1]:8000"
    )
    assert normalize_browser_origins("") == ""
    for raw in ([], None, "x" * 8193):
        with pytest.raises(ValueError):
            normalize_browser_origins(raw)


@pytest.mark.parametrize("mode", ["cookie", "basic"])
def test_exact_external_origins_work_after_tls_and_host_rewrite(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("KOKORO_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("KOKORO_ADMIN_PASSWORD", "synthetic-password")
    with _browser_auth_client(tmp_path, mode, base_url="http://backend.internal:8000",
                              browser_origins="https://voice.example.test,https://studio.example.test:8443") as client:
        for headers in ({"Origin": "https://voice.example.test"},
                        {"Referer": "https://studio.example.test:8443/admin"},
                        {"Origin": "http://backend.internal:8000"}):
            assert client.post("/write", headers=headers).status_code == 200
        for origin in ("https://evil.test", "http://voice.example.test", "https://voice.example.test:8443",
                       "https://voice.example.test.evil.test", "null"):
            response = client.post("/write", headers={
                "Origin": origin, "X-Forwarded-Host": "voice.example.test", "X-Forwarded-Proto": "https",
            })
            assert response.status_code == 403
            assert response.json()["detail"]["code"] == "browser_origin_forbidden"
        assert client.app.state.calls == 3


def test_explicit_browser_policy_is_independent_of_cors(tmp_path):
    with _browser_auth_client(tmp_path, "cookie", base_url="http://backend.internal:8000",
                              origins=["https://other.example.test", "*"],
                              browser_origins="https://voice.example.test") as client:
        assert client.post("/write", headers={"Origin": "https://voice.example.test"}).status_code == 200
        assert client.post("/write", headers={"Origin": "https://other.example.test"}).status_code == 403


def test_proxy_headers_alone_cannot_authorize_external_origin(tmp_path):
    with _browser_auth_client(tmp_path, "cookie", base_url="http://backend.internal:8000") as client:
        assert client.post("/write", headers={"Origin": "https://voice.example.test",
                           "X-Forwarded-Host": "voice.example.test", "X-Forwarded-Proto": "https"}).status_code == 403


@pytest.mark.asyncio
async def test_websocket_proxy_origins_and_explicit_token_clients():
    cfg = TTSConfig(api_key="synthetic-session-key", browser_allowed_origins="https://voice.example.test")
    cookie = create_api_session_cookie(cfg.api_key)
    for origin, allowed in [("https://voice.example.test", True), ("https://evil.test", False),
                            ("https://voice.example.test:8443", False), ("null", False)]:
        ws = WebSocket({"type": "websocket", "scheme": "ws", "path": "/ws/v1/tts", "query_string": b"",
                        "headers": [(b"host", b"backend.internal:8000"), (b"origin", origin.encode()),
                                    (b"cookie", f"{API_SESSION_COOKIE}={cookie}".encode())]}, receive=None, send=None)
        assert await verify_ws_key(cfg, ws) is allowed
        assert await verify_ws_key(cfg, ws, token=cfg.api_key) is True


def test_origin_policy_hot_apply_persistence_and_env_export(tmp_path, monkeypatch):
    cfg = TTSConfig(runtime_config_file=tmp_path / "runtime.json", output_dir=tmp_path / "outputs")
    values = {"browser_allowed_origins": "https://VOICE.example.test:443,https://voice.example.test"}
    changed, restart, rebuild = apply_admin_config_values(cfg, values)
    assert changed == ["browser_allowed_origins"]
    assert restart == [] and rebuild is False
    assert cfg.browser_allowed_origins == "https://voice.example.test"
    save_runtime_config_values(cfg, values)
    monkeypatch.setenv("ANGEVOICE_RUNTIME_CONFIG_FILE", str(cfg.runtime_config_file))
    monkeypatch.setenv("KOKORO_BROWSER_ALLOWED_ORIGINS", "https://env.example.test")
    restored = load_config(output_dir=tmp_path / "outputs")
    assert restored.browser_allowed_origins == "https://voice.example.test"
    assert export_env_patch({"browser_allowed_origins": cfg.browser_allowed_origins}) == (
        "KOKORO_BROWSER_ALLOWED_ORIGINS=https://voice.example.test\n"
    )


def test_origin_policy_environment_validation_and_worker_inheritance(tmp_path, monkeypatch):
    from kokoro_tts import server
    monkeypatch.setenv("ANGEVOICE_RUNTIME_CONFIG_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setenv("KOKORO_BROWSER_ALLOWED_ORIGINS", "HTTPS://VOICE.example.test:443")
    cfg = load_config(output_dir=tmp_path / "outputs")
    assert cfg.browser_allowed_origins == "https://voice.example.test"
    server._export_config_for_workers(cfg)
    assert load_config().browser_allowed_origins == cfg.browser_allowed_origins
    monkeypatch.setenv("KOKORO_BROWSER_ALLOWED_ORIGINS", "*")
    with pytest.raises(ValueError):
        load_config()


@pytest.mark.parametrize("invalid", ["*", "https://voice.example.test/path", []])
def test_admin_endpoint_rejects_invalid_origins_without_modifying_saved_policy(tmp_path, monkeypatch, invalid):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from kokoro_tts.routes.admin import create_admin_router

    monkeypatch.setenv("KOKORO_ADMIN_USERNAME", "auditadmin")
    monkeypatch.setenv("KOKORO_ADMIN_PASSWORD", "synthetic-password")
    cfg = TTSConfig(admin_enabled=True, runtime_config_file=tmp_path / "runtime.json",
                    credentials_dir=tmp_path, admin_credentials_file=tmp_path / "admin.json")
    app = FastAPI()
    app.include_router(create_admin_router(SimpleNamespace(cfg=cfg, model_manager=MagicMock())))
    with TestClient(app) as client:
        client.auth = ("auditadmin", "synthetic-password")
        valid = client.patch("/admin/api/config", json={"browser_allowed_origins": "https://voice.example.test"})
        assert valid.status_code == 200
        persisted = cfg.runtime_config_file.read_bytes()
        rejected = client.patch("/admin/api/config", json={"browser_allowed_origins": invalid})
        assert rejected.status_code == 422
        assert rejected.json()["detail"]["code"] == "invalid_config_value"
        assert cfg.browser_allowed_origins == "https://voice.example.test"
        assert cfg.runtime_config_file.read_bytes() == persisted


@pytest.mark.parametrize("valid_cookie,code", [(True, "browser_origin_forbidden"), (False, "invalid_api_key")])
def test_websocket_first_frame_distinguishes_origin_rejection_from_bad_credentials(valid_cookie, code):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from kokoro_tts.routes.ws import create_ws_router
    from kokoro_tts.service_state import ServiceState

    cfg = TTSConfig(api_key="example-key", model_idle_timeout_seconds=0)
    app = FastAPI()
    app.include_router(create_ws_router(ServiceState(cfg)))
    cookie = create_api_session_cookie(cfg.api_key if valid_cookie else "other-key")
    with TestClient(app) as client:
        with client.websocket_connect("/ws/v1/tts", headers={
            "origin": "https://foreign.example.test", "cookie": f"{API_SESSION_COOKIE}={cookie}",
        }) as ws:
            ws.send_json({"text": "Testing authentication"})
            error = ws.receive_json()
            assert error["type"] == "error"
            assert error["code"] == code
            assert error["request_id"]
