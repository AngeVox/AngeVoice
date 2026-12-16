"""Key storage, credential updates and legacy admin asset route contracts."""

from copy import copy
from dataclasses import replace
import pickle
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.config_api_key import ApiKeyStoreError, effective_api_key, rotate_api_key
from kokoro_tts.server import create_app
from kokoro_tts.zipvoice.assets import ZipVoiceAssetManager


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGEVOICE_ADMIN_USERNAME", "operator")
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Fixture-Admin-2026")
    return TTSConfig(
        host="127.0.0.1", device="cpu", model_source="offline", public_status_endpoints=False,
        admin_enabled=True, model_idle_timeout_seconds=0, zipvoice_download_enabled=False,
        enabled_models=["zipvoice"], default_model="zipvoice", output_dir=tmp_path / "outputs",
        credentials_dir=tmp_path / "credentials", api_key_file=tmp_path / "credentials" / "key",
        admin_credentials_file=tmp_path / "credentials" / "admin.json", model_dir=tmp_path / "models",
        zipvoice_model_root=tmp_path / "models" / "zipvoice",
        zipvoice_distill_dir=tmp_path / "models" / "zipvoice" / "distill",
        zipvoice_vocos_dir=tmp_path / "models" / "zipvoice" / "vocos",
        zipvoice_profiles_dir=tmp_path / "prompts" / "zipvoice",
    )


def test_persistence_not_confused_with_unconfigured_mode(cfg, monkeypatch):
    assert effective_api_key(cfg) == ""
    before = replace(cfg, api_key="Fixture-Startup-Key")
    assert effective_api_key(before) == "Fixture-Startup-Key"
    current = rotate_api_key(cfg)
    assert effective_api_key(before) == current

    # A running worker or trusted copy must remember credential authority even
    # if the entire credentials volume is temporarily absent.
    directory = cfg.api_key_file.parent
    detached = directory.rename(directory.with_name("credentials-detached"))
    try:
        for worker in (before, copy(before), pickle.loads(pickle.dumps(before))):
            with pytest.raises(ApiKeyStoreError):
                effective_api_key(worker)
    finally:
        detached.rename(directory)

    read = Path.read_text

    def temporarily_unavailable(path, *args, **kwargs):
        if path == cfg.api_key_file:
            raise PermissionError("fixture credential storage offline")
        return read(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", temporarily_unavailable)
        with pytest.raises(ApiKeyStoreError):
            effective_api_key(before)
    assert effective_api_key(before) == current

    with TestClient(create_app(config=before)) as client:
        headers = {"Authorization": f"Bearer {current}"}
        assert client.get("/v1/models", headers=headers).status_code == 200
        cfg.api_key_file.write_text("", encoding="utf-8")
        assert client.get("/health").json()["auth_required"] is True
        response = client.get("/v1/models", headers=headers)
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "api_key_unavailable"
        assert client.post("/v1/auth/session", headers=headers).status_code == 503
        with client.websocket_connect("/ws/v1/tts", headers=headers) as stream:
            stream.send_json({"text": "Test utterance."})
            assert stream.receive_json()["code"] == "api_key_unavailable"
        cfg.api_key_file.unlink()
        fresh_worker = TTSConfig(api_key_file=cfg.api_key_file)
        with pytest.raises(ApiKeyStoreError):
            effective_api_key(fresh_worker)
        next_key = rotate_api_key(cfg)
        assert effective_api_key(fresh_worker) == next_key != current
        assert client.get("/v1/models", headers={"Authorization": f"Bearer {next_key}"}).status_code == 200


@pytest.mark.parametrize("provider", ["cpu", "cuda"])
def test_legacy_zipvoice_routes_use_admin_repair_and_provider_manifest(cfg, monkeypatch, provider):
    cfg.zipvoice_execution_provider = provider
    cfg.zipvoice_cuda_enabled = provider == "cuda"
    app = create_app(config=cfg)
    manager = app.state.angevoice.model_manager
    selected = []

    def fixture_ensure(assets):
        status = assets.status()
        selected.append(status["files"])
        return {**status, "ready": True}

    monkeypatch.setattr(ZipVoiceAssetManager, "ensure", fixture_ensure)
    auth = ("operator", "Fixture-Admin-2026")
    with TestClient(app) as client:
        original = client.get("/v1/zipvoice/assets", auth=auth).json()
        canonical = client.get("/admin/api/assets", auth=auth).json()["models"]["zipvoice"]
        assert original == canonical
        assert any(item["filename"].endswith("model.pt") for item in original["files"]) == (provider == "cuda")
        with monkeypatch.context() as patch:
            patch.setitem(manager._active_counts, "zipvoice", 1)
            assert client.post("/v1/zipvoice/assets/ensure", auth=auth).status_code == 409
        assert selected == []
        legacy = client.post("/v1/zipvoice/assets/ensure", auth=auth)
        normal = client.post("/admin/api/assets/zipvoice/repair", auth=auth)
        assert legacy.status_code == normal.status_code == 200
        assert legacy.json() == normal.json()["assets"]
        assert legacy.json()["ready"] and len(selected) == 2

        def storage_failure(_):
            raise OSError(f"Test storage error at {cfg.zipvoice_model_root}")

        monkeypatch.setattr(ZipVoiceAssetManager, "ensure", storage_failure)
        unavailable = client.post("/v1/zipvoice/assets/ensure", auth=auth)
        assert unavailable.status_code == 500
        assert unavailable.json()["detail"]["code"] == "model_asset_repair_failed"
        assert str(cfg.zipvoice_model_root) not in unavailable.text


def test_credential_length_feedback_is_redacted(cfg):
    with TestClient(create_app(config=cfg)) as client:
        response = client.put(
            "/admin/api/security/credentials", auth=("operator", "Fixture-Admin-2026"),
            json={"username": "newadmin", "password": "short123"},
        )
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "invalid_admin_credentials"
        assert set(response.json()["detail"]) == {"code", "message"}
        assert "short123" not in response.text and not cfg.admin_credentials_file.exists()
