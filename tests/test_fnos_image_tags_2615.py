"""fnOS and Compose image tag contracts for the 2.7.0 packaging fix."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from scripts.release_images import image_version

IMAGE_VERSION = image_version(Path(__file__).resolve().parents[1])


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/validate_fnos_package_images.py"


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_fnos_package_images", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_tag_keeps_v_for_docker_image_tags():
    validator = _load_validator()
    assert validator.image_tag_for_release(release_tag="v2.7.0", package_version="2.7.0") == "v2.7.0"
    assert validator.image_tag_for_release(package_version="2.7.0") == "v2.7.0"


def test_validator_rejects_bare_release_tags_and_latest_by_default():
    validator = _load_validator()
    errors = validator.validate_images([
        "maxblack777/angevoice-gpu:2.7.0",
        "maxblack777/angevoice-cpu:latest",
        "maxblack777/angevoice-legacy-gpu:v2.7.0",
    ])
    assert any("missing the leading v" in error for error in errors)
    assert any("uses latest" in error for error in errors)


def test_current_compose_files_use_v_prefixed_release_image_tags():
    validator = _load_validator()
    compose_files = [
        ROOT / "docker/cpu/docker-compose.yml",
        ROOT / "docker/gpu/docker-compose.yml",
        ROOT / "docker/legacy-gpu/docker-compose.yml",
        ROOT / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml",
    ]
    for path in compose_files:
        images = validator.extract_image_references(path.read_text(encoding="utf-8"))
        assert images
        assert not validator.validate_images(images), path
        assert all(image.endswith(f":v{IMAGE_VERSION}") for image in images if "maxblack777/angevoice-" in image)
        assert all(not image.endswith(f":{IMAGE_VERSION}") for image in images)


def test_validate_script_cli_reports_current_fnos_images():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(ROOT / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml"), "--no-remote"],
        text=True,
        capture_output=True,
        check=True,
    )
    assert f"maxblack777/angevoice-cpu:v{IMAGE_VERSION}" in result.stdout
    assert f"maxblack777/angevoice-gpu:v{IMAGE_VERSION}" in result.stdout
    assert f"maxblack777/angevoice-legacy-gpu:v{IMAGE_VERSION}" in result.stdout


def test_validate_script_reads_nested_fpk_app_tgz(tmp_path):
    validator = _load_validator()
    compose = (
        "services:\n"
        "  angevoice-gpu:\n"
        "    image: maxblack777/angevoice-gpu:v2.7.0\n"
    )
    app_tgz = tmp_path / "app.tgz"
    compose_file = tmp_path / "docker-compose.yaml"
    compose_file.write_text(compose, encoding="utf-8")
    with tarfile.open(app_tgz, "w:gz") as app_archive:
        app_archive.add(compose_file, arcname="docker/docker-compose.yaml")
    fpk = tmp_path / "AngeVoice_v2.7.0.fpk"
    with tarfile.open(fpk, "w:gz") as fpk_archive:
        fpk_archive.add(app_tgz, arcname="app.tgz")

    text = validator.read_compose_text(fpk)
    assert validator.extract_image_references(text) == ["maxblack777/angevoice-gpu:v2.7.0"]


@pytest.mark.skipif(sys.platform == "win32", reason="The FPK builder requires Bash and GNU tar")
def test_sign_mode_rejects_unsigned_output_without_overwriting_existing_package(tmp_path):
    fnpack = tmp_path / "fnpack"
    fnpack.write_text(
        '#!/usr/bin/env bash\n'
        '[[ "$1" == build ]] || exit 2\n'
        'exec tar -czf AngeVoice.fpk --files-from /dev/null\n',
        encoding="utf-8",
    )
    fnpack.chmod(0o755)
    output = tmp_path / "AngeVoice.fpk"
    # Only synthetic binaries are used: the signature rejection test must
    # still run after the new digest and platform checks pass.
    lock = tmp_path / "release-images.json"
    lock.write_text(json.dumps({
        "revision": "a" * 40, "native_sha256": "b" * 64, "tag": f"v{IMAGE_VERSION}",
        "images": {p: "sha256:" + str(i) * 64 for i, p in enumerate(("cpu", "gpu", "legacy-gpu"), 1)},
    }))
    docker = tmp_path / "docker"
    docker.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert sys.argv[1:4] == ["buildx", "imagetools", "inspect"]
images = json.loads(Path(__file__).with_name("release-images.json").read_text())["images"]
p = sys.argv[-1].split("angevoice-")[1].split(":")[0]
arches = ["amd64", "arm64"] if p == "cpu" and not os.getenv("QA_MISSING_ARM") else ["amd64"]
print(json.dumps({"digest": images[p], "manifests": [
    {"platform": {"os": "linux", "architecture": arch}, "digest": "sha256:" + "c" * 64} for arch in arches]}))
""")
    docker.chmod(0o755)
    original = b"previous package"
    output.write_bytes(original)
    args = ["bash", str(ROOT / "scripts/build_fnos_release.sh"), "--sign", "--image-lock", str(lock), str(output)]
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    missing = subprocess.run(args, env={**env, "QA_MISSING_ARM": "1"}, text=True, capture_output=True, timeout=30)
    assert missing.returncode != 0 and "Platform matrix mismatch" in missing.stderr
    assert output.read_bytes() == original
    result = subprocess.run(
        args, env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "META-INF/signature.json" in result.stderr
    assert output.read_bytes() == original


@pytest.mark.skipif(sys.platform == "win32", reason="The FPK builder requires Bash and GNU tar")
def test_sign_mode_rejects_release_tag_mismatch_before_building(tmp_path):
    fnpack = tmp_path / "fnpack"
    fnpack.write_text("#!/usr/bin/env bash\nexit 77\n", encoding="utf-8")
    fnpack.chmod(0o755)
    output = tmp_path / "AngeVoice.fpk"
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/build_fnos_release.sh"), "--sign", str(output)],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "GITHUB_REF_NAME": "v0.0.1"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert "与镜像标签 v0.0.1 不一致" in result.stderr
    assert not output.exists()
