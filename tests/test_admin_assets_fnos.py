"""CPU 部署安全、持久化与校验入口测试。"""

from __future__ import annotations

import base64
import json
import os
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from kokoro_tts import __version__
from kokoro_tts.admin_config_schema import load_runtime_config, profile_values
from kokoro_tts.admin_credentials import AdminCredentialStore
from kokoro_tts.config import TTSConfig
from kokoro_tts.config_api_key import load_or_generate_api_key
from kokoro_tts.server import create_app
from kokoro_tts.zipvoice.profiles import ZipVoiceProfileStore


def basic(username: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def fake_engine() -> MagicMock:
    engine = MagicMock()
    engine.is_loaded = True
    engine.is_healthy = True
    engine.get_voices.return_value = ["zm_010"]
    engine.default_voice = "zm_010"
    engine.metadata.return_value = {"id": "kokoro", "loaded": True, "voice_clone_supported": False}
    return engine


def test_persisted_admin_credentials_store_hash_not_plaintext(tmp_path):
    cfg = TTSConfig(admin_credentials_file=tmp_path / "credentials" / "admin-credentials.json")
    store = AdminCredentialStore(cfg)
    status = store.set_credentials("operator", "StrongPass-2026")
    raw = cfg.admin_credentials_file.read_text(encoding="utf-8")
    assert status["persisted"] is True
    assert "StrongPass-2026" not in raw
    assert "pbkdf2_hmac_sha256" in raw
    assert store.verify("operator", "StrongPass-2026") is True
    assert store.verify("operator", "wrong-password") is False
    if os.name != "nt":
        assert (cfg.admin_credentials_file.stat().st_mode & 0o777) == 0o600


def test_api_key_and_runtime_config_migrate_from_legacy_outputs(tmp_path):
    outputs = tmp_path / "outputs"; outputs.mkdir()
    credentials = tmp_path / "credentials"
    config_dir = tmp_path / "config"
    legacy_key = "av_legacy-token"
    (outputs / ".angevoice-api-key").write_text(legacy_key + "\n", encoding="utf-8")
    (outputs / "runtime-config.json").write_text(json.dumps({"values": {"cache_max_items": 12}}), encoding="utf-8")
    cfg = TTSConfig(output_dir=outputs, api_key_file=credentials / ".angevoice-api-key", runtime_config_file=config_dir / "runtime-config.json")
    assert load_or_generate_api_key(cfg) == legacy_key
    assert (credentials / ".angevoice-api-key").read_text(encoding="utf-8").strip() == legacy_key
    assert load_runtime_config(cfg) == ["cache_max_items"]
    assert cfg.cache_max_items == 12
    migrated = json.loads((config_dir / "runtime-config.json").read_text(encoding="utf-8"))
    assert Path(migrated["migrated_from"]).as_posix().endswith("outputs/runtime-config.json")


def test_low_memory_deep_sleep_profile_is_explicit_profile():
    values = profile_values("nas_deep_sleep_cpu")
    assert values["model_idle_timeout_seconds"] == 180.0
    assert values["model_idle_unload_current"] is True
    assert values["cache_max_bytes"] == 134217728
    assert values["cache_skip_text_over_chars"] == 400
    assert values["max_concurrent_requests"] == 1


def test_voice_profile_metadata_and_integrity_verification(tmp_path):
    cfg = TTSConfig(zipvoice_profiles_dir=tmp_path / "prompts" / "zipvoice")
    store = ZipVoiceProfileStore(cfg)
    store.save(voice_id="profile_a", prompt_text="参考文字", audio_bytes=b"RIFF-profile-a", name="原名称")
    changed = store.update_metadata("profile_a", name="发布音色", description="正式候选", tags=["nas", "cpu"])
    assert changed["name"] == "发布音色"
    assert changed["tags"] == ["nas", "cpu"]
    assert store.verify("profile_a")["ready"] is True
    Path(store.load("profile_a")["reference_audio_path"]).write_bytes(b"modified")
    result = store.verify("profile_a")
    assert result["ready"] is False
    assert "reference_audio_sha256 mismatch" in result["profiles"][0]["issues"]


def test_cpu_profile_rejects_unavailable_cuda_provider(monkeypatch):
    from kokoro_tts.engines.registry import EngineRegistry

    monkeypatch.setenv("COSYVOICE3_EXECUTION_PROVIDER", "cuda")
    registry = EngineRegistry(enable_cosyvoice3=True, profile="cpu")
    assert registry.native_asset_status("cosyvoice3")["reason"] == "cpu_only_profile"


def test_legacy_native_cuda_proceeds_to_asset_checks(monkeypatch, tmp_path):
    from kokoro_tts.engines.registry import EngineRegistry

    monkeypatch.setenv("ANGEVOICE_NATIVE_ROOT", str(tmp_path))
    monkeypatch.setenv("ANGEVOICE_NATIVE_PROVIDER", "cuda")
    registry = EngineRegistry(enable_cosyvoice3=True, profile="legacy-gpu")
    assert registry.native_asset_status("cosyvoice3")["reason"] == "missing_library"


def test_optional_native_asset_status_explains_weight_problems(monkeypatch, tmp_path):
    from kokoro_tts.engines import cosyvoice3_assets

    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Fixture-Pass-2026")
    monkeypatch.setenv("COSYVOICE3_EXECUTION_PROVIDER", "cpu")
    monkeypatch.delenv("COSYVOICE3_LIBRARY_PATH", raising=False)
    library = tmp_path / "libaudiocpp.so"
    library.touch()
    weights = tmp_path / "cosy-q8.gguf"
    weights.write_bytes(b"x")
    monkeypatch.setenv("AUDIOCPP_LIBRARY_PATH", str(library))
    monkeypatch.setenv("COSYVOICE3_WEIGHTS_PATH", str(weights))
    monkeypatch.setattr(cosyvoice3_assets, "WEIGHTS_BYTES", 2)
    cfg = TTSConfig(
        admin_enabled=True, enabled_models=["kokoro", "ming3", "cosyvoice3"],
        default_model="kokoro", deployment_profile="legacy-gpu", model_idle_timeout_seconds=0,
        admin_credentials_file=tmp_path / "credentials" / "admin-credentials.json",
        runtime_config_file=tmp_path / "config" / "runtime-config.json",
    )
    app = create_app(config=cfg, engine=fake_engine())
    headers = basic("admin", "Fixture-Pass-2026")
    with TestClient(app) as client:
        data = client.get("/admin/api/assets", headers=headers).json()
        assert data["models"]["cosyvoice3"]["reason"] == "wrong_weight_size"
        assert data["models"]["cosyvoice3"]["repair_supported"] is False
        assert "cosyvoice3" in data["enabled_required"]

        models = {model["id"]: model for model in client.get("/v1/models").json()["models"]}
        assert "ming3" not in models and "ming3" not in data["models"]
        assert "ming3" not in data["enabled_required"]
        assert not models["cosyvoice3"]["available"]
        assert models["cosyvoice3"]["availability_reason"] == "wrong_weight_size"
        assert "weights_env" not in models["cosyvoice3"]
        assert client.get("/admin/api/status").status_code == 401

        def guides():
            return client.get("/admin/api/status", headers=headers).json()["asset_setup"]

        setup = guides()
        assert "ming3" not in setup
        assert setup["cosyvoice3"]["provider_env"] == "COSYVOICE3_EXECUTION_PROVIDER"
        assert setup["cosyvoice3"]["weights_env"] == "COSYVOICE3_WEIGHTS_PATH"
        assert "prepare_command" not in setup["cosyvoice3"]
        distribution = client.get("/admin/api/status", headers=headers).json()["asset_distribution"]["cosyvoice3"]
        assert distribution["weight_sha256"] == "d13bd731ead92d6d514d5749d9b59ea1b3ae735569fa46978250caaf5c983133"
        assert set(distribution["weight_sources"]) == {"huggingface", "modelscope"}
        assert all(url.endswith("/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf")
                   for url in distribution["weight_sources"].values())

        weights.unlink()
        weights.mkdir()
        assert "prepare_command" not in guides()["cosyvoice3"]
        weights.rmdir()
        assert guides()["cosyvoice3"]["prepare_command"] == "angevoice prepare-weights cosyvoice3"
        cfg.model_source = "offline"
        offline = guides()["cosyvoice3"]
        assert offline["offline"] is True
        assert "prepare_command" not in offline

        state = app.state.angevoice
        unload = MagicMock()
        clear = MagicMock()
        monkeypatch.setattr(state.model_manager, "unload_model", unload)
        monkeypatch.setattr(state, "cache_clear", clear)
        response = client.post("/admin/api/assets/cosyvoice3/repair", headers=headers, json={"force_unload": True})
        assert response.status_code == 400
        unload.assert_not_called()
        clear.assert_not_called()

        weights.write_bytes(b"q8")
        assert "cosyvoice3" not in guides()
        assert client.get("/admin/api/status", headers=headers).json()["asset_distribution"]["cosyvoice3"] == distribution
        updated = client.get("/admin/api/assets", headers=headers).json()
        assert updated["models"]["cosyvoice3"]["ready"]


def test_legacy_model_setting_cannot_enable_an_internal_engine(monkeypatch):
    monkeypatch.setenv("MING3_EXECUTION_PROVIDER", "cuda")
    cfg = TTSConfig(
        enabled_models=["MING3", "kokoro"], default_model="ming3",
        startup_preload_model="ming3", model_idle_timeout_seconds=0,
    )
    app = create_app(config=cfg, engine=fake_engine())
    with TestClient(app) as client:
        assert cfg.enabled_models == ["kokoro"]
        assert cfg.default_model == cfg.startup_preload_model == "kokoro"
        assert "ming3" not in client.get("/v1/models").text.lower()
        for path, field in (("/v1/audio/speech", "input"), ("/api/tts", "text")):
            response = client.post(path, json={"model": "ming3", field: "你好。"})
            assert response.status_code in {400, 404}


def test_admin_can_persist_new_credentials_and_download_redacted_diagnostics(monkeypatch, tmp_path):
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Bootstrap-Pass-2026")
    cfg = TTSConfig(
        admin_enabled=True,
        enabled_models=["kokoro"],
        default_model="kokoro",
        output_dir=tmp_path / "outputs",
        credentials_dir=tmp_path / "credentials",
        admin_credentials_file=tmp_path / "credentials" / "admin-credentials.json",
        api_key_file=tmp_path / "credentials" / ".angevoice-api-key",
        runtime_config_file=tmp_path / "config" / "runtime-config.json",
        zipvoice_profiles_dir=tmp_path / "prompts" / "zipvoice",
        zipvoice_model_root=tmp_path / "models" / "zipvoice",
        model_idle_timeout_seconds=0,
    )
    app = create_app(config=cfg, engine=fake_engine())
    try:
        with TestClient(app) as client:
            response = client.put(
                "/admin/api/security/credentials",
                headers=basic("admin", "Bootstrap-Pass-2026"),
                json={"username": "operator", "password": "New-Strong-Pass-2026"},
            )
            assert response.status_code == 200
            assert response.json()["admin_credentials"]["persisted"] is True
            assert client.get("/admin/api/security", headers=basic("admin", "Bootstrap-Pass-2026")).status_code == 401
            status = client.get("/admin/api/security", headers=basic("operator", "New-Strong-Pass-2026"))
            assert status.status_code == 200
            assert status.json()["admin_auth_source"] == "persisted_hash"
            voice_profiles = app.state.angevoice.voice_profiles
            monkeypatch.setattr(voice_profiles, "supported_engines", lambda: ["shared"])
            monkeypatch.setattr(voice_profiles, "list", lambda engine: [{
                "id": "sample", "name": "fictional voice profile",
                "prompt_text": "private transcript fixture",
                "audio_path": str(tmp_path / "reference.wav"),
            }])
            bundle = client.get("/admin/api/diagnostics/bundle", headers=basic("operator", "New-Strong-Pass-2026"))
            assert bundle.status_code == 200
            with zipfile.ZipFile(BytesIO(bundle.content)) as archive:
                names = set(archive.namelist())
                all_bytes = b"".join(archive.read(name) for name in names)
                assert json.loads(archive.read("runtime/models.json"))
                assert json.loads(archive.read("profiles/voice-profiles.json")) == {"shared": {"count": 1}}
            assert "security/security-redacted.json" in names
            assert b"New-Strong-Pass-2026" not in all_bytes
            assert b"Bootstrap-Pass-2026" not in all_bytes
            assert b"operator" not in all_bytes
            assert b"fictional voice profile" not in all_bytes
            assert b"private transcript fixture" not in all_bytes
            assert str(tmp_path).encode() not in all_bytes
    finally:
        app.state.angevoice.model_manager.stop_idle_timer()


def test_fnos_package_uses_verified_compose_profile_template_for_v26601():
    root = Path(__file__).resolve().parents[1]
    guide = (root / "docs/FNOS_FPK.md").read_text(encoding="utf-8")
    manifest = (root / "packaging/fnos/AngeVoice/manifest").read_text(encoding="utf-8")
    compose = (root / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml").read_text(encoding="utf-8")
    install_callback = (root / "packaging/fnos/AngeVoice/cmd/install_callback").read_text(encoding="utf-8")
    assert "app/docker/docker-compose.yaml" in guide
    assert "COMPOSE_PROFILES" in guide
    import re
    from scripts.release_images import image_version
    image_tag = image_version(root)
    assert f"version               = {image_tag.replace('-r', '-')}\n" in manifest
    assert compose.count("network_mode: bridge") == 3
    assert re.search(r"^checkport\s*=\s*true$", manifest, re.M)
    assert re.search(r"^service_port\s*=\s*\$\{wizard_http_port\}$", manifest, re.M)
    assert compose.count("profiles:") == 3
    assert "angevoice-cpu:" in compose and "angevoice-gpu:" in compose and "angevoice-legacy-gpu:" in compose
    assert f"maxblack777/angevoice-gpu:v{image_tag}" in compose
    assert compose.count("${wizard_admin_password:-}") == 3
    assert compose.count("entrypoint: *fnos-entrypoint") == 3
    assert "ZIPVOICE_PROCESS_ISOLATION_ENABLED" in compose
    assert "ANGEVOICE_STARTUP_PRELOAD_ENABLED" in compose
    assert "COMPOSE_PROFILES" in install_callback
    assert "wizard_run_mode" not in install_callback
    assert "wizard_container_runtime" not in install_callback
    assert "source \"${TRIM_PKGVAR}/cmd/_mode_env.sh\"" not in install_callback
    fnos_env = (root / "packaging/fnos/AngeVoice/app/docker/angevoice.env").read_text(encoding="utf-8")
    assert "KOKORO_PROCESS_ISOLATION_ENABLED=true" in fnos_env
    assert "MOSS_PROCESS_ISOLATION_ENABLED=true" in fnos_env
    assert "ZIPVOICE_PROCESS_ISOLATION_ENABLED=true" in fnos_env
    assert "ANGEVOICE_STARTUP_PRELOAD_ENABLED=false" in fnos_env
    assert "ANGEVOICE_FFMPEG_ENABLED=false" in fnos_env
    assert "ANGEVOICE_FFMPEG_BINARY=ffmpeg" in fnos_env
    assert "ANGEVOICE_FFMPEG_TIMEOUT_SECONDS=30" in fnos_env
    assert "ANGEVOICE_AUDIO_MP3_BITRATE=192k" in fnos_env
    assert "ANGEVOICE_AUDIO_OPUS_BITRATE=32k" in fnos_env
    assert "ANGEVOICE_AUDIO_AAC_BITRATE=96k" in fnos_env
    for wizard_name in ("install", "config", "upgrade"):
        wizard_text = (root / f"packaging/fnos/AngeVoice/wizard/{wizard_name}").read_text(encoding="utf-8")
        assert "wizard_ffmpeg_enabled" in wizard_text
    assert 'ANGEVOICE_FFMPEG_ENABLED: "${wizard_ffmpeg_enabled:-false}"' in compose


def test_ming_omni_guidance_offers_weight_download_without_installing_runtime(monkeypatch, tmp_path):
    from kokoro_tts.engines.ming_omni_assets import MingOmniSettings

    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Fixture-Pass-2026")
    monkeypatch.setenv("MING_OMNI_PROVIDER", "cpu")
    files = {"library": "MING_OMNI_LIBRARY", "weights": "MING_OMNI_WEIGHTS", "model_spec": "MING_OMNI_MODEL_SPEC"}
    for name, variable in files.items():
        monkeypatch.setenv(variable, str(tmp_path / name))
    cfg = TTSConfig(
        admin_enabled=True, enabled_models=["kokoro", "ming-omni"], default_model="kokoro",
        admin_credentials_file=tmp_path / "credentials.json", runtime_config_file=tmp_path / "config.json",
        model_idle_timeout_seconds=0,
    )
    headers = basic("admin", "Fixture-Pass-2026")
    with TestClient(create_app(config=cfg, engine=fake_engine())) as client:
        for name, variable in files.items():
            (tmp_path / name).touch()
            models = client.get("/v1/models").json()["models"]
            model = next(m for m in models if m["id"] == "ming-omni")
            assert model["availability_reason"] == "missing_" + name
            assert not model["available"] and variable not in str(model)
            guide = client.get("/admin/api/status", headers=headers).json()["asset_setup"]["ming-omni"]
            assert variable in guide.values()
            if name != "weights":
                assert "prepare_command" not in guide
            else:
                (tmp_path / name).unlink()
                model_guides = lambda: client.get("/admin/api/status", headers=headers).json()["asset_setup"]["ming-omni"]
                assert model_guides()["prepare_command"] == "angevoice prepare-weights ming-omni"
                cfg.model_source = "offline"
                assert model_guides()["offline"] and "prepare_command" not in model_guides()
                cfg.model_source = "auto"
            distribution = client.get("/admin/api/status", headers=headers).json()["asset_distribution"]["ming-omni"]
            assert distribution["weights_manual_only"] is True
            assert distribution["weight_format"] == "orig"
            assert distribution["weight_sources"]["modelscope"].endswith("/resolve/master/Ming-Omni-TTS-0.5B-orig.gguf")
            assert distribution["weight_sha256"] == "2c601a019e77b291c97760563e50f7b96e7eb2b7071e889fff6353c95c90144d"
            assert distribution["weight_sources"]["huggingface"].endswith(
                "/resolve/be586c09a7d2612a1242f53304ffd649a3a48014/Ming-Omni-TTS-0.5B-orig.gguf"
            )
            if name == "weights":
                # Status proves metadata readiness; no model is loaded by this test.
                with (tmp_path / name).open("wb") as fixture:
                    fixture.truncate(MingOmniSettings.weights_checkpoint.size)
            else:
                (tmp_path / name).write_bytes(b"x")
        assert "ming-omni" not in client.get("/admin/api/status", headers=headers).json()["asset_setup"]


def test_admin_storage_failure_does_not_enable_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("KOKORO_ADMIN_USERNAME", "operator")
    monkeypatch.setenv("KOKORO_ADMIN_PASSWORD", "QA-Bootstrap-123")
    cfg = TTSConfig(
        admin_enabled=True, model_dir=tmp_path / "models",
        admin_credentials_file=tmp_path / "admin-credentials.json",
        model_idle_timeout_seconds=0, update_check_enabled=False,
    )
    headers = basic("operator", "QA-Bootstrap-123")
    app = create_app(cfg, engine=fake_engine())
    with TestClient(app) as client:
        assert client.get("/admin/api/security", headers=headers).status_code == 200
        store = AdminCredentialStore(cfg)
        store.set_credentials("saved-operator", "QA-Persisted-123")
        backup = store.path.read_bytes()
        store.path.write_text("{unreadable-json", encoding="utf-8")
        response = client.get("/admin/api/security", headers=headers)
        assert response.status_code == 503 and "存储不可用" in response.json()["detail"]
        store.path.write_bytes(backup)
        read_text = Path.read_text
        def denied(path, *args, **kwargs):
            if path == store.path:
                raise PermissionError("fixture")
            return read_text(path, *args, **kwargs)
        with monkeypatch.context() as local:
            local.setattr(Path, "read_text", denied)
            assert client.get("/admin/api/security", headers=headers).status_code == 503
        assert client.get("/admin/api/security", headers=headers).status_code == 401
        recovered = client.get("/admin/api/security", headers=basic("saved-operator", "QA-Persisted-123"))
        assert recovered.status_code == 200
        assert recovered.json()["admin_auth_source"] == "persisted_hash"

def test_admin_downloads_install_verified_native_weights(monkeypatch, tmp_path):
    import hashlib
    from dataclasses import replace
    from kokoro_tts.engines import cosyvoice3_assets, native_weights
    from kokoro_tts.engines.ming_omni_assets import MingOmniSettings

    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "Fixture-Pass-2026")
    monkeypatch.setenv("ANGEVOICE_NATIVE_PROVIDER", "cuda")
    monkeypatch.setenv("ANGEVOICE_NATIVE_ROOT", str(tmp_path / "runtime"))
    monkeypatch.setenv("ANGEVOICE_MODELS_ROOT", str(tmp_path / "models"))
    payload = b"QA checkpoint"
    monkeypatch.setattr(cosyvoice3_assets, "WEIGHTS_BYTES", len(payload))
    targets = {}
    for key, cls in [("cosyvoice3", cosyvoice3_assets.CosyVoice3Settings), ("ming-omni", MingOmniSettings)]:
        monkeypatch.setattr(cls, "weights_checkpoint", replace(
            cls.weights_checkpoint, size=len(payload), sha256=hashlib.sha256(payload).hexdigest()))
        settings = cls.from_env()
        targets[key] = settings.weights
        for path in (settings.library, getattr(settings, "spec", None)):
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"test")

    attempts = []
    def fetch(source, location, *, staging, candidate):
        attempts.append(source)
        candidate.parent.mkdir(parents=True, exist_ok=True)
        candidate.write_bytes(payload if valid else b"damaged")

    monkeypatch.setattr(native_weights, "_fetch_checkpoint", fetch)
    monkeypatch.setattr(native_weights, "resolve_model_source", lambda config, **kw: "modelscope")
    cfg = TTSConfig(admin_enabled=True, enabled_models=["kokoro", *targets], default_model="kokoro",
                    model_idle_timeout_seconds=0, admin_credentials_file=tmp_path / "credentials.json",
                    runtime_config_file=tmp_path / "config.json")
    headers = basic("admin", "Fixture-Pass-2026")
    with TestClient(create_app(config=cfg, engine=fake_engine())) as client:
        status = "/admin/api/assets/downloads"
        assert client.get(status).status_code == 401
        assert client.post("/admin/api/assets/kokoro/download", headers=headers).status_code == 409
        for key, target in targets.items():
            url = f"/admin/api/assets/{key}/download"
            assert client.post(url).status_code == 401
            cfg.model_source = "offline"
            assert client.post(url, headers=headers).status_code == 409
            cfg.model_source = "modelscope"
            guide = client.get("/admin/api/status", headers=headers).json()["asset_setup"][key]
            assert guide["can_download"] and not target.exists()
            valid = False
            assert client.post(url, headers=headers).status_code == 202
            assert client.get(status, headers=headers).json()[key] == "failed"
            assert not target.exists()
            valid = True
            assert client.post(url, headers=headers).status_code == 202
            assert attempts[-1] == "modelscope"
            assert client.get(status, headers=headers).json()[key] == "complete"
            assert target.read_bytes() == payload
            models = client.get("/admin/api/status", headers=headers).json()["models"]
            assert next(m for m in models if m["id"] == key)["available"]
            before = len(attempts)
            assert client.post(url, headers=headers).status_code == 409
            assert len(attempts) == before


def test_weight_download_coalesces_while_in_progress(monkeypatch, tmp_path):
    from kokoro_tts.model_assets import ModelAssetService
    from kokoro_tts.engines.ming_omni_assets import MingOmniSettings

    monkeypatch.setenv("MING_OMNI_WEIGHTS", str(tmp_path / "missing.gguf"))
    service = ModelAssetService(TTSConfig(model_source="modelscope"))
    registry = MagicMock()
    registry.native_settings_for.return_value = MingOmniSettings.from_env()
    models = [{"id": "ming-omni", "available": False, "availability_reason": "missing_weights"}]
    scheduled = MagicMock()
    for _ in range(2):
        assert service.queue_download("ming-omni", models, registry, scheduled)
    assert service.download_status() == {"ming-omni": "running"}
    scheduled.assert_called_once()
