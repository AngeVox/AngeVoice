import base64

from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.engines.ming_omni_assets import MingOmniSettings
from kokoro_tts.server import create_app


def test_admin_rejects_missing_preload_assets_before_live_apply_or_persistence(monkeypatch, tmp_path):
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Isolated-Fixture-Pass")
    monkeypatch.setenv("MING_OMNI_PROVIDER", "cpu")
    fake_files = {"MING_OMNI_LIBRARY": "library", "MING_OMNI_WEIGHTS": "weight", "MING_OMNI_MODEL_SPEC": "spec"}
    for env, filename in fake_files.items():
        monkeypatch.setenv(env, str(tmp_path / filename))
    path = tmp_path / "runtime-config.json"
    cfg = TTSConfig(
        admin_enabled=True, enabled_models=["kokoro", "ming-omni"], default_model="kokoro",
        runtime_config_file=path, admin_credentials_file=tmp_path / "credentials.json",
        startup_preload_enabled=False, model_idle_timeout_seconds=0,
    )
    auth = base64.b64encode(b"admin:Isolated-Fixture-Pass").decode()
    with TestClient(create_app(config=cfg), headers={"Authorization": "Basic " + auth}) as client:
        def save(**changes):
            return client.patch("/admin/api/config", json=changes)

        bad = save(startup_preload_enabled=True, startup_preload_model="ming-omni")
        assert bad.status_code == 422
        assert bad.json()["detail"]["code"] == "startup_preload_unavailable"
        assert not path.exists()
        assert cfg.startup_preload_enabled is False and cfg.startup_preload_model == "kokoro"

        disabled = save(startup_preload_enabled=True, startup_preload_model="cosyvoice3")
        assert disabled.status_code == 422 and not path.exists()

        # Metadata only: this save guard must not load any model or runtime.
        for filename in fake_files.values():
            (tmp_path / filename).write_bytes(b"fixture")
        with (tmp_path / "weight").open("wb") as fixture:
            fixture.truncate(MingOmniSettings.weights_checkpoint.size)
        accepted = save(startup_preload_enabled=True, startup_preload_model="ming-omni")
        assert accepted.status_code == 200 and path.exists()
        assert cfg.startup_preload_enabled is True and cfg.startup_preload_model == "ming-omni"

        (tmp_path / "weight").unlink()
        # Recovery or unrelated changes must remain possible even if a disk went missing.
        unrelated = save(cache_skip_audio_over_bytes=8388608)
        assert unrelated.status_code == 200
        disarm = save(startup_preload_enabled=False)
        assert disarm.status_code == 200 and cfg.startup_preload_enabled is False


def test_operator_can_bypass_saved_preload_to_repair_configuration(tmp_path, monkeypatch):
    from kokoro_tts.engine_manager import EngineManager
    from kokoro_tts.server import create_app

    cfg = TTSConfig(
        startup_preload_enabled=True, enabled_models=["kokoro"],
        model_dir=tmp_path / "models", credentials_dir=tmp_path / "credentials",
        model_idle_timeout_seconds=0, update_check_enabled=False,
    )
    attempted = []
    def fail(self, model):
        attempted.append(model)
        raise RuntimeError("test model unavailable")
    monkeypatch.setattr(EngineManager, "warm_model", fail)
    monkeypatch.delenv("ANGEVOICE_SKIP_STARTUP_PRELOAD", raising=False)
    import pytest
    with pytest.raises(RuntimeError, match="test model unavailable"), TestClient(create_app(cfg)):
        pass
    monkeypatch.setenv("ANGEVOICE_SKIP_STARTUP_PRELOAD", "1")
    with TestClient(create_app(cfg)) as client:
        assert client.get("/livez").status_code == 200
    assert attempted == ["kokoro"]
    assert cfg.startup_preload_enabled is True
