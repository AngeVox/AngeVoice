"""ZipVoice offline migration: preserve the trust boundary and guide recovery."""

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.contracts.errors import OfflineAssetError
from kokoro_tts.server import create_app
from kokoro_tts.zipvoice.assets import ZipVoiceAssetIntegrityError
from kokoro_tts.zipvoice.engine import ZipVoiceEngine


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "models" / "zipvoice"
    return TTSConfig(
        host="127.0.0.1", model_switch_timeout_seconds=20, startup_preload_enabled=False,
        enabled_models=["zipvoice"], default_model="zipvoice",
        model_idle_timeout_seconds=0, output_dir=tmp_path / "outputs", credentials_dir=tmp_path / "credentials",
        admin_credentials_file=tmp_path / "credentials" / "admin.json", api_key_file=tmp_path / "credentials" / "key",
        runtime_config_file=tmp_path / "config" / "runtime.json", zipvoice_model_root=root,
        zipvoice_distill_dir=root / "zipvoice_distill", zipvoice_vocos_dir=root / "vocos-mel-24khz",
        zipvoice_profiles_dir=tmp_path / "prompts" / "zipvoice",
    )


@pytest.mark.parametrize("hub_offline", ["1", "true", "ON", "yes", "0"])
def test_offline_migration_requires_the_trusted_receipt(cfg, monkeypatch, hub_offline):
    engine = ZipVoiceEngine(cfg, requested_provider="cuda", process_isolation=False)
    assets = engine._cuda_runtime.assets
    # Tiny pinned fixtures use real SHA checks and the CPU/CUDA manifest topology.
    for manager in (assets, engine._cpu_runtime.assets):
        for item in manager.manifest["assets"]:
            path = manager._destination(item)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(item["id"].encode())
            if item["sha256"]:
                item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    def download(*, filename, local_dir, force_download, **kwargs):
        assert force_download
        fixture = Path(local_dir) / filename
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_bytes(b"trusted-metadata")
        return fixture

    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(hf_hub_download=download))
    assert assets.ensure()["ready"]
    receipt = assets.status_path.rename(assets.status_path.with_suffix(".saved"))
    cfg.zipvoice_download_enabled = hub_offline != "0"
    monkeypatch.setenv("HF_HUB_OFFLINE", hub_offline)
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    monkeypatch.setattr(engine._cuda_runtime, "load", assets.ensure)
    monkeypatch.setattr(engine._cpu_runtime, "load", lambda: pytest.fail("shared failure retried on CPU"))
    status = assets.status(full_verify=True)
    assert all(item["exists"] for item in status["files"]) and not status["ready"]
    with pytest.raises(OfflineAssetError, match="assets_status.json") as failure:
        engine.load()
    assert failure.value.code == status["reason"] == "zipvoice_assets_offline"
    assert not assets.status_path.exists()
    receipt.rename(assets.status_path)
    assert assets.ensure()["ready"]
    # A CUDA-only gap still permits fallback to a verified CPU installation.
    (assets.distill_dir / "model.pt").unlink()
    monkeypatch.setattr(engine._cpu_runtime, "load", engine._cpu_runtime.assets.ensure)
    assert engine.load().runtime is engine._cpu_runtime
    (assets.distill_dir / "tokens.txt").write_bytes(b"tampered")
    with pytest.raises(ZipVoiceAssetIntegrityError):
        engine._cpu_runtime.assets.ensure()


def test_offline_error_survives_worker_http_websocket_and_repair(cfg, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Offline-Fixture-2026")
    cfg.zipvoice_process_isolation_enabled = cfg.stream_enabled = cfg.admin_enabled = True
    app = create_app(config=cfg)
    app.state.angevoice.zipvoice_profiles.save(voice_id="offline", prompt_text="参考。", audio_bytes=b"RIFF-fixture")
    with TestClient(app) as client:
        ensure = client.post("/v1/zipvoice/assets/ensure", auth=("admin", "Offline-Fixture-2026"))
        assert ensure.status_code == 503
        detail = ensure.json()["detail"]
        assert detail["code"] == "zipvoice_assets_offline" and "assets_status.json" in detail["message"]
        assert str(cfg.zipvoice_model_root) not in str(detail)
        repair = client.post("/admin/api/assets/zipvoice/repair", auth=("admin", "Offline-Fixture-2026"))
        assert repair.status_code == 503 and repair.json()["detail"] == detail
        selection = {"model": "zipvoice", "voice": "offline"}
        response = client.post("/v1/audio/speech", json={**selection, "input": "测试。"})
        assert response.status_code == 500 and response.json()["detail"] == detail
        with client.websocket_connect("/ws/v1/tts") as ws:
            ws.send_json({**selection, "text": "测试。", "format": "pcm_s16le"})
            frame = ws.receive_json()
            while frame["type"] == "progress":
                frame = ws.receive_json()
        assert frame["type"] == "error" and frame["code"] == detail["code"] and frame["message"] == detail["message"]
