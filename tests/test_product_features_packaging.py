"""Product feature and packaging regression tests for stable public behavior."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.validate_fnos_package_images import extract_image_references

from scripts.release_images import image_version

IMAGE_VERSION = image_version(Path(__file__).resolve().parents[1])
from kokoro_tts.admin_credentials import AdminCredentialStore
from kokoro_tts.config import TTSConfig
from kokoro_tts.engine_manager import EngineManager
from kokoro_tts.routes.zipvoice import create_zipvoice_router
from kokoro_tts.service_state import ServiceState
from kokoro_tts.update_checker import UpdateChecker


_RELEASE_LICENSE_FILES = (
    "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "ACKNOWLEDGEMENTS.md",
    "vendor/ZipVoice/LICENSE",
)


@pytest.fixture(scope="module")
def built_release_archives(tmp_path_factory):
    """实际构建发行包，避免只检查配置文本却漏掉产物。"""
    root = Path(__file__).resolve().parents[1]
    source = tmp_path_factory.mktemp("release-source")
    for name in ("pyproject.toml", "README.md", *_RELEASE_LICENSE_FILES):
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
    shutil.copytree(root / "src", source / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    result = subprocess.run(
        [sys.executable, "-c", "from setuptools.build_meta import build_sdist; build_sdist('dist')"],
        cwd=source, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    sdist = next((source / "dist").glob("*.tar.gz"))
    unpacked = source / "unpacked"
    with tarfile.open(sdist) as archive:
        archive.extractall(unpacked, filter="data")
    rebuilt = next(unpacked.iterdir())
    result = subprocess.run(
        [sys.executable, "-c", "from setuptools.build_meta import build_wheel; build_wheel('dist')"],
        cwd=rebuilt, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "project.license` as a TOML table" not in result.stderr
    assert "License classifiers are deprecated" not in result.stderr
    return sdist, next((rebuilt / "dist").glob("*.whl"))


def test_wheel_and_sdist_preserve_release_licenses(built_release_archives):
    root = Path(__file__).resolve().parents[1]
    sdist, wheel = built_release_archives
    with zipfile.ZipFile(wheel) as archive, tarfile.open(sdist) as source:
        metadata_path = next(name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        metadata = BytesParser().parsebytes(archive.read(metadata_path))
        assert metadata["License-Expression"] == "Apache-2.0"
        assert set(metadata.get_all("License-File", [])) == set(_RELEASE_LICENSE_FILES)
        assert not any(value.startswith("License ::") for value in metadata.get_all("Classifier", []))
        license_root = metadata_path.removesuffix("METADATA") + "licenses/"
        for name in _RELEASE_LICENSE_FILES:
            assert archive.read(license_root + name) == (root / name).read_bytes()
            member = source.extractfile(f"{sdist.name.removesuffix('.tar.gz')}/{name}")
            assert member is not None
            assert member.read() == (root / name).read_bytes()


def test_rebuilt_wheel_preserves_source_resources_and_entry_points(built_release_archives):
    root = Path(__file__).resolve().parents[1]
    _, wheel = built_release_archives
    with zipfile.ZipFile(wheel) as archive:
        for path in (root / "src/kokoro_tts").rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                assert archive.read(path.relative_to(root / "src").as_posix()) == path.read_bytes()
        entry_path = next(name for name in archive.namelist() if name.endswith(".dist-info/entry_points.txt"))
        from configparser import ConfigParser
        entries = ConfigParser()
        entries.read_string(archive.read(entry_path).decode("utf-8"))
        assert dict(entries["console_scripts"]) == {
            "angevoice": "kokoro_tts.cli:main", "kokoro-tts": "kokoro_tts.cli:main",
        }


@pytest.mark.skipif(sys.platform == "win32", reason="fnOS 发行脚本需要 Linux Bash/GNU tar")
def test_fnos_fpk_preserves_release_licenses_and_app_checksum(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "release.fpk"
    result = subprocess.run(
        ["bash", str(root / "scripts/build_fnos_release.sh"), str(output)],
        env={**os.environ, "GITHUB_REF_NAME": "local-validation"},
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    import hashlib
    with tarfile.open(output) as archive:
        for hook in (root / "packaging/fnos/AngeVoice/cmd").iterdir():
            member = archive.getmember("./cmd/" + hook.name)
            assert member.mode & 0o111 == 0o111
            assert archive.extractfile(member).read() == hook.read_bytes().replace(b"\r\n", b"\n")
        for name in _RELEASE_LICENSE_FILES:
            member = archive.extractfile("./" + name)
            assert member is not None
            assert member.read() == (root / name).read_bytes()
        for locale in ("zh-CN", "en-US"):
            entry = f"i18n/{locale}"
            expected = root / "packaging/fnos/AngeVoice" / entry
            assert archive.extractfile("./" + entry).read() == expected.read_bytes()
        manifest = archive.extractfile("./manifest").read().decode("utf-8")
        payload = archive.extractfile("./app.tgz").read()
        fields = dict(line.split("=", 1) for line in manifest.splitlines() if "=" in line)
        fields = {key.strip(): value.strip() for key, value in fields.items()}
        assert fields["checksum"] == hashlib.md5(payload).hexdigest()
        assert fields["version"] == IMAGE_VERSION.replace("-r", "-")
        with tarfile.open(fileobj=BytesIO(payload)) as app:
            compose = app.extractfile("./docker/docker-compose.yaml").read().decode("utf-8")
        for profile in ("cpu", "gpu", "legacy-gpu"):
            assert f'profiles: ["{profile}"]' in compose
            assert f"maxblack777/angevoice-{profile}:v{IMAGE_VERSION}" in extract_image_references(compose)


def _cfg(tmp_path: Path) -> TTSConfig:
    return TTSConfig(
        enabled_models=["kokoro", "moss", "zipvoice"], default_model="kokoro",
        zipvoice_profiles_dir=tmp_path / "prompts/zipvoice",
        zipvoice_model_root=tmp_path / "models/zipvoice",
        zipvoice_distill_dir=tmp_path / "models/zipvoice/zipvoice_distill",
        zipvoice_vocos_dir=tmp_path / "models/zipvoice/vocos-mel-24khz",
        admin_credentials_file=tmp_path / "credentials/admin-credentials.json",
        model_idle_timeout_seconds=0,
    )


def _wav(seconds: float = 0.5) -> bytes:
    buffer = BytesIO()
    frames = max(1, int(24000 * seconds))
    sf.write(buffer, np.zeros(frames, dtype=np.float32), 24000, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def test_chinese_admin_username_is_persisted_as_hashed_credentials(tmp_path):
    cfg = _cfg(tmp_path)
    store = AdminCredentialStore(cfg)
    status = store.set_credentials("管理员01", "Strong-Pass-2026")
    assert status["persisted"] is True
    assert store.verify("管理员01", "Strong-Pass-2026") is True
    raw = cfg.admin_credentials_file.read_text(encoding="utf-8")
    assert "Strong-Pass-2026" not in raw


def test_stable_product_model_names_do_not_leak_runtime_provider(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.zipvoice_execution_provider = "cuda"
    cfg.zipvoice_cuda_enabled = True
    models = EngineManager(cfg).list_models()
    by_id = {item["id"]: item for item in models}
    assert by_id["moss"]["name"] == "MOSS-TTS-Nano"
    assert by_id["zipvoice"]["name"] == "ZipVoice"
    assert "CUDA" not in by_id["zipvoice"]["name"]
    assert "CPU" not in by_id["zipvoice"]["name"]
    assert by_id["zipvoice"]["requested_provider"] == "cuda"


def test_generic_voice_profile_route_can_save_preview_and_delete_without_zipvoice_route_branch(tmp_path):
    cfg = _cfg(tmp_path)
    manager = EngineManager(cfg)
    state = ServiceState(cfg, model_manager=manager)

    async def verify():
        return True

    app = FastAPI()
    app.include_router(create_zipvoice_router(state, verify))
    try:
        with TestClient(app) as client:
            saved = client.post(
                "/v1/voice-profiles/zipvoice",
                data={"voice_id": "1", "name": "霸总", "prompt_text": "这是参考文本。"},
                files={"reference_audio": ("reference.wav", _wav(), "audio/wav")},
            )
            assert saved.status_code == 200
            assert saved.json()["engine"] == "zipvoice"
            listed = client.get("/v1/voice-profiles?engine=zipvoice")
            assert listed.json()["profiles"][0]["voice_id"] == "1"
            renamed = client.patch("/v1/voice-profiles/zipvoice/1", json={"name": "霸总新版"})
            assert renamed.status_code == 200 and renamed.json()["profile"]["name"] == "霸总新版"
            preview = client.get("/v1/voice-profiles/zipvoice/1/reference.wav")
            assert preview.status_code == 200 and preview.headers["content-type"].startswith("audio/wav")
            prompts = client.get("/v1/reference-audio/zipvoice/recommended-prompts")
            assert prompts.status_code == 200 and prompts.json()["engine"] == "zipvoice"
            assert prompts.json()["items"]
            state.voice_profiles.register_recommended_prompts("zipvoice", ["新的通用提示词。"] )
            prompts_after_register = client.get("/v1/reference-audio/zipvoice/recommended-prompts")
            assert prompts_after_register.json()["items"] == ["新的通用提示词。"]
            deleted = client.delete("/v1/voice-profiles/zipvoice/1")
            assert deleted.json()["deleted"] is True
            assert not (cfg.zipvoice_profiles_dir / "1").exists()
    finally:
        manager.stop_idle_timer()


def test_zipvoice_allows_longer_reference_with_warning_but_rejects_over_product_limit(tmp_path):
    cfg = _cfg(tmp_path)
    assert cfg.zipvoice_prompt_audio_max_seconds == 15.0
    manager = EngineManager(cfg)
    state = ServiceState(cfg, model_manager=manager)

    async def verify():
        return True

    app = FastAPI()
    app.include_router(create_zipvoice_router(state, verify))
    try:
        with TestClient(app) as client:
            accepted = client.post(
                "/v1/voice-profiles/zipvoice",
                data={"voice_id": "long_ok", "name": "较长参考", "prompt_text": "这是参考文本。"},
                files={"reference_audio": ("reference.wav", _wav(4.0), "audio/wav")},
            )
            assert accepted.status_code == 200
            assert accepted.json()["duration_seconds"] == 4.0
            assert "加快合成" in accepted.json()["duration_warning"]
            preview = client.post(
                "/v1/reference-audio/zipvoice/preview",
                files={"reference_audio": ("reference.wav", _wav(4.0), "audio/wav")},
            )
            assert preview.status_code == 200
            assert preview.headers["X-AngeVoice-Reference-Warning"] == "exceeds-recommended-duration"
            rejected = client.post(
                "/v1/voice-profiles/zipvoice",
                data={"voice_id": "too_long", "prompt_text": "这是参考文本。"},
                files={"reference_audio": ("reference.wav", _wav(15.5), "audio/wav")},
            )
            assert rejected.status_code == 400
            assert "最长支持 15 秒" in rejected.json()["detail"]
            assert "3 秒" not in rejected.json()["detail"]
            recommended = client.get("/v1/reference-audio/zipvoice/recommended-prompts")
            assert recommended.json()["recommended_duration_seconds"] == "<3"
            assert recommended.json()["maximum_duration_seconds"] == 15.0
    finally:
        manager.stop_idle_timer()


def test_api_docs_expose_zipvoice_http_examples_in_visible_navigation():
    root = Path(__file__).resolve().parents[1] / "src/kokoro_tts"
    html = (root / "templates/api_docs.html").read_text(encoding="utf-8")
    content = (root / "static/docs/docs-content.js").read_text(encoding="utf-8")
    assert 'docs.nav.zipvoice' in content
    assert "id: 'zipvoice-http'" in content
    assert 'model=zipvoice' in content
    assert 'prompt_audio=@reference.wav' in content
    assert 'response_format=telegram_voice' in content
    assert 'docs.zip.warn' in content
    assert "asset_url('docs/docs.js')" in html


def test_browser_favicon_is_packaged_once_and_used_by_all_pages():
    root = Path(__file__).resolve().parents[1] / "src/kokoro_tts"
    favicon = root / "static/favicon.svg"
    assert favicon.is_file()
    assert "<svg" in favicon.read_text(encoding="utf-8")
    for template in ("index.html", "admin.html", "api_docs.html"):
        source = (root / "templates" / template).read_text(encoding="utf-8")
        assert "{{ asset_url('favicon.svg') }}" in source


def test_reference_audio_file_chooser_keeps_the_native_input_as_the_file_owner():
    root = Path(__file__).resolve().parents[1] / "src/kokoro_tts"
    html = (root / "templates/index.html").read_text(encoding="utf-8")
    app = (root / "static/app.js").read_text(encoding="utf-8")
    preview = (root / "static/studio/reference-audio-preview.js").read_text(encoding="utf-8")
    assert 'id="prompt-audio"' in html
    assert re.search(r'<input type="file" id="prompt-audio"[^>]+ hidden', html)
    assert re.search(r'<button type="button"[^>]+id="prompt-audio-picker"', html)
    assert 'id="prompt-audio-picker"' in html
    assert 'id="prompt-audio-file-name"' in html
    assert 'aria-describedby="prompt-audio-file-name"' in html
    assert 'aria-live="polite"' in html
    assert 'data-i18n="studio.reference_audio.choose_file"' in html
    assert 'data-i18n="studio.reference_audio.no_file_selected"' in html
    assert "promptAudioPicker?.addEventListener('click'" in app
    assert "referenceAudioFileChooserController?.render(state.promptAudioFile)" in app
    assert "input.files" not in preview


def test_studio_recording_and_profile_delete_are_capability_driven():
    root = Path(__file__).resolve().parents[1] / "src/kokoro_tts"
    html = (root / "templates/index.html").read_text(encoding="utf-8")
    js = (root / "static/app.js").read_text(encoding="utf-8")
    profiles = (root / "static/studio/voice-profiles.js").read_text(encoding="utf-8")
    recording = (root / "static/studio/recording.js").read_text(encoding="utf-8")
    reference_preview = (root / "static/studio/reference-audio-preview.js").read_text(encoding="utf-8")
    imports = js[: js.index("const bootstrapEl")]
    assert 'id="record-reference-btn"' in html
    assert 'id="stop-record-reference-btn"' in html
    assert 'id="zipvoice-delete-profile"' in html
    assert 'id="zipvoice-update-profile"' in html
    assert 'id="zipvoice-toggle"' in html
    assert 'id="toast-stack"' in html
    assert "createReferenceRecorderController" in js
    assert "getUserMedia" in recording
    assert "isSecureContext" in recording
    assert "showToast" in js and "setZipVoiceExpanded" in js
    assert "RECORDING_AUTO_STOP_SECONDS = 14.8" in recording
    assert "encodeRecordedWav" in recording
    assert "createReferenceAudioPreviewController" in js
    assert "AbortController" in reference_preview
    assert "revokeObjectURL" in reference_preview
    assert "responseAudioWavBlob" in reference_preview
    assert "/v1/voice-profiles/${encodeURIComponent(profileEngineId())}" in js
    assert "modelSupportsProfiles()" in js
    assert "modelRequiresPromptText" in imports
    assert "requiresPromptText: modelRequiresPromptText(model)" in js
    assert "modelSupportsVoiceClone(currentModel())" in js
    assert "createVoiceProfileController" in js
    # Rename and confirmed-delete behavior: see the real button/session
    # scenario in test_studio_voice_profiles.py, not legacy app wrappers.
    assert "/v1/reference-audio/${encodeURIComponent(engineId)}/recommended-prompts" in js
    assert "isZipVoice" not in js
    assert "const engineId = currentEngineId();" in profiles
    assert "currentEngineId() !== engineId" in profiles
    assert "state.voices = profiles.map(profile => profile.voice_id);" in js


def test_update_checker_reports_new_release_without_auto_update():
    class Response:
        def read(self):
            return json.dumps({
                "tag_name": "v9.9.9", "name": "Future release", "html_url": "https://github.com/angevox/AngeVoice/releases/tag/v9.9.9", "body": "notes"
            }).encode("utf-8")

    checker = UpdateChecker(TTSConfig(), opener=lambda *_args, **_kwargs: Response())
    status = checker.check(force=True)
    assert status["update_available"] is True
    assert status["latest_version"] == "9.9.9"
    assert status["auto_update"] is False


def test_version_and_fnos_wizards_expose_verified_profile_modes_and_required_initial_password():
    root = Path(__file__).resolve().parents[1]
    install = json.loads((root / "packaging/fnos/AngeVoice/wizard/install").read_text(encoding="utf-8"))
    text = json.dumps(install, ensure_ascii=False)
    mode = next(item for item in install[0]["items"] if item["field"] == "COMPOSE_PROFILES")
    assert [option["value"] for option in mode["options"]] == ["cpu", "gpu", "legacy-gpu"]
    assert "COMPOSE_PROFILES" in text and "wizard_run_mode" not in text and "wizard_container_runtime" not in text
    assert "admin123" not in text and "${install.adminDescription}" in text
    cn_catalog = (root / "packaging/fnos/AngeVoice/i18n/zh-CN").read_text(encoding="utf-8")
    assert "10 至 128" in cn_catalog
    compose = (root / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml").read_text(encoding="utf-8")
    assert compose.count("profiles:") == 3
    assert 'profiles: ["cpu"]' in compose and 'profiles: ["gpu"]' in compose and 'profiles: ["legacy-gpu"]' in compose
    for profile in ("cpu", "gpu", "legacy-gpu"):
        assert f"maxblack777/angevoice-{profile}:v{IMAGE_VERSION}" in extract_image_references(compose)
    assert compose.count("${wizard_admin_password:-}") == 3
    assert compose.count("entrypoint: *fnos-entrypoint") == 3
    assert compose.count("${TRIM_PKGVAR:?Missing fnOS data directory}/credentials:/app/credentials") == 3
    assert compose.count("${TRIM_PKGVAR:?Missing fnOS data directory}/prompts:/app/prompts") == 3


def test_fnos_uses_verified_compose_profiles_and_release_workflow_publishes_source_only():
    root = Path(__file__).resolve().parents[1]
    compose = (root / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml").read_text(encoding="utf-8")
    install = (root / "packaging/fnos/AngeVoice/wizard/install").read_text(encoding="utf-8")
    callback = (root / "packaging/fnos/AngeVoice/cmd/install_callback").read_text(encoding="utf-8")
    workflow = (root / ".github/workflows/container.yml").read_text(encoding="utf-8")
    assert compose.count("profiles:") == 3
    for profile in ("cpu", "gpu", "legacy-gpu"):
        assert f"maxblack777/angevoice-{profile}:v{IMAGE_VERSION}" in extract_image_references(compose)
    assert "COMPOSE_PROFILES" in install and "wizard_run_mode" not in install
    assert "COMPOSE_PROFILES" in callback and "wizard_run_mode" not in callback
    assert not (root / "packaging/fnos/AngeVoice/cmd/_mode_env.sh").exists()
    assert not (root / "packaging/fnos/AngeVoice/app/docker/.env").exists()
    assert "Build source archive" in workflow
    assert "scripts/build_source_release_zip.py" in workflow
    assert '"dist/AngeVoice_Source_v${VERSION}.zip"' in workflow
    assert '"dist/AngeVoice_Source_v${VERSION}.zip.sha256"' in workflow
    assert "sha256sum" in workflow
    assert "gh release create" in workflow and "gh release upload" in workflow
    assert "build_fnos_release.sh" not in workflow
    assert ".fpk" not in workflow
    assert "release-assets:" not in workflow
    assert (root / "scripts/build_source_release_zip.py").exists()
