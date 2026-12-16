"""Exercise automatic installer suggestions against the target Docker architecture."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("bash"), reason="Installer requires Bash")
@pytest.mark.parametrize(
    "arch,gpu,profile,expected",
    [
        ("x86_64", "yes", "auto", "gpu"),
        ("amd64", "yes", "auto", "gpu"),
        ("aarch64", "yes", "auto", "cpu"),
        ("arm64", "yes", "auto", "cpu"),
        ("x86_64", "no", "auto", "cpu"),
        ("", "yes", "auto", "cpu"),
        ("aarch64", "yes", "legacy-gpu", "legacy-gpu"),
    ],
)
def test_install_auto_profile_respects_target_docker_arch(arch, gpu, profile, expected):
    script = r'''
    source "$1"
    has_nvidia_gpu() { [[ "$QA_GPU" == yes ]]; }
    docker() {
      [[ "$*" == "info --format {{.Architecture}}" && -n "$QA_DOCKER_ARCH" ]] || return 1
      printf '%s\n' "$QA_DOCKER_ARCH"
    }
    recommend_profile
    '''
    helper = Path(__file__).resolve().parents[1] / "scripts/install/lib/docker.sh"
    result = subprocess.run(
        ["bash", "-ec", script, "qa", str(helper)],
        env={**os.environ, "PROFILE": profile, "QA_GPU": gpu, "QA_DOCKER_ARCH": arch},
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert result.stdout.strip() == expected


def test_release_runtime_preflight_does_not_require_weights_but_does_require_both_libraries(tmp_path, monkeypatch):
    from hashlib import sha256
    import json
    from scripts.install.lib import verify_image

    monkeypatch.setattr(verify_image, "version", lambda name: "2.7.3")
    monkeypatch.setattr(verify_image.platform, "machine", lambda: "x86_64")
    files = {}
    for name in ("ming-omni/libaudiocpp.so", "cosyvoice3/libaudiocpp.so", "model_specs/ming_omni_tts.json"):
        path = tmp_path / name
        path.parent.mkdir()
        path.write_bytes(name.encode())
        files[name] = sha256(path.read_bytes()).hexdigest()
    (tmp_path / "provenance.json").write_text(json.dumps({
        "files": files, "manifest_sha256": "a" * 64, "variant": "cpu-amd64",
    }))
    verify_image.check(tmp_path, "cpu", "v2.7.3")
    if os.name == "posix":
        dangling = tmp_path / "ming-omni/libaudiocpp-avx2.so"
        dangling.symlink_to("missing.so")
        with pytest.raises(ValueError, match="incomplete"):
            verify_image.check(tmp_path, "cpu", "v2.7.3")
        dangling.unlink()
    for model in ("cosyvoice3", "ming-omni"):
        name = f"{model}/libaudiocpp-avx2.so"
        (tmp_path / name).write_bytes(name.encode())
        files[name] = sha256(name.encode()).hexdigest()
        (tmp_path / "provenance.json").write_text(json.dumps({
            "files": files, "manifest_sha256": "a" * 64, "variant": "cpu-amd64",
        }))
        if model == "cosyvoice3":
            with pytest.raises(ValueError, match="incomplete"):
                verify_image.check(tmp_path, "cpu", "v2.7.3")
    verify_image.check(tmp_path, "cpu", "v2.7.3")
    (tmp_path / "ming-omni/libaudiocpp.so").unlink()
    with pytest.raises((OSError, ValueError)):
        verify_image.check(tmp_path, "cpu", "v2.7.3")
