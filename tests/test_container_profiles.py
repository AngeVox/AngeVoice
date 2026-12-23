"""Unified CPU/GPU/legacy image contracts and deployment contract tests."""

import json
from pathlib import Path
import subprocess
import zipfile
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from kokoro_tts import __version__
from kokoro_tts.config import TTSConfig
from kokoro_tts.server import create_app


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_all_compose_profiles_share_persistent_state_contract_and_zipvoice_provider_policy():
    root = _root()
    expected_mounts = ["/app/models", "/app/prompts", "/app/outputs", "/app/credentials", "/app/config", "/app/logs"]
    for profile in ("cpu", "gpu", "legacy-gpu"):
        compose = (root / f"docker/{profile}/docker-compose.yml").read_text(encoding="utf-8")
        repository = f"angevoice-{profile}"
        assert f"{repository}:v{__version__}" in compose
        assert f"ANGEVOICE_DEPLOYMENT_PROFILE: {profile}" in compose
        assert "zipvoice" in compose
        for mount in expected_mounts:
            assert mount in compose
    gpu = (root / "docker/gpu/docker-compose.yml").read_text(encoding="utf-8")
    legacy = (root / "docker/legacy-gpu/docker-compose.yml").read_text(encoding="utf-8")
    env = (root / "docker/angevoice.env").read_text(encoding="utf-8")
    assert "ANGEVOICE_ENABLED_MODELS=kokoro,moss,zipvoice,cosyvoice3,ming-omni" in env.splitlines()
    for profile in ("cpu", "gpu", "legacy-gpu"):
        compose = (root / f"docker/{profile}/docker-compose.yml").read_text(encoding="utf-8")
        assert "ANGEVOICE_ENABLED_MODELS:" not in compose
        assert compose.index("- ../angevoice.env") < compose.index("path: ../angevoice.local.env")
    legacy_overlay = (root / "docker/legacy-gpu/docker-compose.moss-cuda.yml").read_text(encoding="utf-8")
    assert "ANGEVOICE_ENABLED_MODELS:" not in legacy_overlay
    assert 'MOSS_EXECUTION_PROVIDER: cuda' in gpu
    assert 'ZIPVOICE_EXECUTION_PROVIDER: cuda' in gpu
    assert 'ZIPVOICE_CUDA_ENABLED: "true"' in gpu
    assert "moss-nano-cuda" not in legacy and 'MOSS_EXECUTION_PROVIDER: cuda' in legacy
    assert 'ZIPVOICE_EXECUTION_PROVIDER: cuda' in legacy
    assert 'ZIPVOICE_CUDA_ENABLED: "true"' in legacy


def test_fnos_wizards_and_fallbacks_follow_the_docker_catalog():
    root = _root()
    package = root / "packaging/fnos/AngeVoice"
    model_key = "ANGEVOICE_ENABLED_MODELS="
    lines = (root / "docker/angevoice.env").read_text(encoding="utf-8").splitlines()
    catalog, = (line.removeprefix(model_key) for line in lines if line.startswith(model_key))
    env = (package / "app/docker/angevoice.env").read_text(encoding="utf-8").splitlines()
    assert model_key + catalog in env
    compose = (package / "app/docker/docker-compose.yaml").read_text(encoding="utf-8")
    fallback = "${wizard_enabled_models:-" + catalog + "}"
    assert compose.count(f'ANGEVOICE_ENABLED_MODELS: "{fallback}"') == compose.count("profiles:")
    for action in ("install", "config", "upgrade"):
        steps = json.loads((package / "wizard" / action).read_text(encoding="utf-8"))
        field, = (item for step in steps for item in step["items"] if item.get("field") == "wizard_enabled_models")
        assert field["initValue"] == catalog
        choices = {option["value"] for option in field["options"]}
        base = "kokoro,moss,zipvoice"
        assert choices == {base, base + ",cosyvoice3", base + ",ming-omni", catalog}
        callback = (package / "cmd" / (action + "_callback")).read_text(encoding="utf-8")
        assert "/validate_setup" in callback
        assert fallback in (package / "cmd/validate_setup").read_text(encoding="utf-8")


def test_gpu_dockerfiles_bundle_zipvoice_cuda_adapter_and_cpu_fallback_without_overwriting_onnxruntime_gpu():
    root = _root()
    for profile in ("gpu", "legacy-gpu"):
        dockerfile = (root / f"docker/{profile}/Dockerfile").read_text(encoding="utf-8")
        assert "ARG INSTALL_ZIPVOICE=true" in dockerfile
        assert "COPY vendor/ZipVoice/ /opt/ZipVoice/" in dockerfile
        assert "CPUExecutionProvider" in dockerfile
        assert '.[zipvoice]' not in dockerfile
        assert "不额外安装 onnxruntime CPU 包" in dockerfile
    gpu = (root / "docker/gpu/Dockerfile").read_text(encoding="utf-8")
    assert "runtime_cuda_torch" in gpu
    assert "支持 PyTorch CUDA runtime" in gpu


def test_container_workflow_builds_arm64_cpu_and_publishes_latest_only_for_release_tags():
    workflow = (_root() / ".github/workflows/container.yml").read_text(encoding="utf-8")
    assert "branches: ['dev/**', 'release/**']" in workflow
    assert "workflow_dispatch" in workflow
    build, promotion = workflow.split("\n  promote:", 1)
    assert "push-by-digest" not in build and "push: true" not in build and "packages: write" not in build
    assert "tags:" not in build.split("  build-images:", 1)[1]
    assert "build-images:\n    if: github.ref_type != 'tag'" in build and "outputs: type=cacheonly" in build
    assert "verify_prebuilt.py --stage" in build and "needs.synthesis.result == 'success'" in build
    assert promotion.index("verify_prebuilt.py --check") < promotion.index("release_images.py promote")
    assert "environment: container-release" in promotion
    assert "APPROVED_AUDIO_SHA" in promotion
    assert promotion.index("verify_source_release.py") < promotion.index("release_images.py promote")
    assert "startsWith(github.ref, 'refs/tags/v')" in workflow
    stage = (_root() / ".github/workflows/stage-images.yml").read_text(encoding="utf-8")
    for pipeline in (workflow, stage):
        assert "setup-qemu" not in pipeline
        assert "matrix.arch == 'arm64' && 'ubuntu-24.04-arm'" in pipeline
        assert "platforms: linux/${{ matrix.arch }}" in pipeline
        assert "- profile: cpu\n            arch: arm64" in pipeline
    smoke = (_root() / ".github/workflows/docker-smoke.yml").read_text(encoding="utf-8")
    assert "platforms: linux/arm64" in smoke
    assert "Build CPU image\n        if: github.ref_type != 'tag'" in smoke
    assert "verify_prebuilt.py --cpu" in smoke and 'docker pull "$image"' in smoke
    cpu_dockerfile = (_root() / "docker/cpu/Dockerfile").read_text(encoding="utf-8")
    assert '"torch==${PYTORCH_VERSION}"' in cpu_dockerfile
    assert '"torchaudio==${TORCHAUDIO_VERSION}"' in cpu_dockerfile
    assert '"torchcodec==${TORCHCODEC_VERSION}"' in cpu_dockerfile
    assert '"torch==${PYTORCH_VERSION}+cpu"' not in cpu_dockerfile
    assert '"torchaudio==${PYTORCH_VERSION}+cpu"' not in cpu_dockerfile


def test_health_and_diagnostics_identify_runtime_deployment_profile(tmp_path):
    engine = MagicMock()
    engine.is_loaded = True
    engine.is_healthy = True
    engine.get_voices.return_value = ["zm_010"]
    engine.default_voice = "zm_010"
    engine.metadata.return_value = {"id": "kokoro", "loaded": True, "voice_clone_supported": False}
    cfg = TTSConfig(
        deployment_profile="gpu", enabled_models=["kokoro"], default_model="kokoro",
        output_dir=tmp_path / "outputs", credentials_dir=tmp_path / "credentials",
        admin_credentials_file=tmp_path / "credentials/admin-credentials.json",
        api_key_file=tmp_path / "credentials/.angevoice-api-key",
        runtime_config_file=tmp_path / "config/runtime-config.json",
        zipvoice_profiles_dir=tmp_path / "prompts/zipvoice",
        zipvoice_model_root=tmp_path / "models/zipvoice", model_idle_timeout_seconds=0,
    )
    app = create_app(config=cfg, engine=engine)
    try:
        with TestClient(app) as client:
            health = client.get("/health").json()
        assert health["deployment_profile"] == "gpu"
    finally:
        app.state.angevoice.model_manager.stop_idle_timer()


def test_admin_ui_exposes_first_entry_default_with_security_warning_and_inline_save_confirmation():
    root = _root()
    env_file = (root / "docker/angevoice.env").read_text(encoding="utf-8")
    html = (root / "src/kokoro_tts/templates/admin.html").read_text(encoding="utf-8")
    js = (root / "src/kokoro_tts/static/admin.js").read_text(encoding="utf-8")
    assert "KOKORO_ADMIN_ENABLED=true" in env_file
    assert "ANGEVOICE_ADMIN_USERNAME=admin" in env_file
    assert "ANGEVOICE_ADMIN_PASSWORD=admin123" in env_file
    assert "公网暴露前必须在安全页修改" in env_file
    for profile in ("cpu", "gpu", "legacy-gpu"):
        compose = (root / f"docker/{profile}/docker-compose.yml").read_text(encoding="utf-8")
        assert "angevoice.local.env" in compose
        assert "required: false" in compose
    assert "confirm-admin-credentials-btn" in html
    credential_handler = js.split("$('save-admin-credentials-btn').onclick", 1)[1].split("$('download-diagnostics-btn')", 1)[0]
    assert "confirm(" not in credential_handler
    assert "toggleCredentialConfirmation" in credential_handler
    assert "credentials.save_failed" in credential_handler


def test_legacy_entrypoint_resolves_cuda_and_preserves_explicit_compose_choices():
    import os
    import shutil
    import pytest

    if os.name != "posix" or not shutil.which("bash"):
        pytest.skip("Linux container entrypoint")
    entry = Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh"
    # Stop before the entrypoint creates persistent directories.
    setup = entry.read_text().split("mkdir -p", 1)[0]
    for mode, expected in (("legacy-gpu", "cuda"), ("", "cpu")):
        env = dict(ANGEVOICE_RUN_MODE=mode, ANGEVOICE_DEPLOYMENT_PROFILE="legacy-gpu",
                   MOSS_EXECUTION_PROVIDER="cpu", ZIPVOICE_EXECUTION_PROVIDER="cpu",
                   MOSS_CUDA_ENABLED="false", ZIPVOICE_CUDA_ENABLED="false")
        result = subprocess.check_output(["bash", "-c", setup + "\nenv"], env=env, text=True)
        values = dict(line.split("=", 1) for line in result.splitlines() if "=" in line)
        assert values["ANGEVOICE_DEPLOYMENT_PROFILE"] == "legacy-gpu"
        for prefix in ("MOSS", "ZIPVOICE"):
            assert values[prefix + "_EXECUTION_PROVIDER"] == expected
            assert values[prefix + "_CUDA_ENABLED"] == str(expected == "cuda").lower()
