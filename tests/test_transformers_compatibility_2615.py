"""Transformers security baseline manifest and downloader compatibility contract."""

from __future__ import annotations

import ast
import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 compatibility
    import tomli as tomllib


REPO_ROOT = Path(__file__).resolve().parents[1]
CONSTRAINT_FILES = [
    REPO_ROOT / "constraints.txt",
    REPO_ROOT / "docker" / "constraints-gpu.lock",
    REPO_ROOT / "docker" / "constraints-legacy-gpu.lock",
]
RUNTIME_CONSTRAINTS = {
    "tokenizers==0.22.2",
    "huggingface_hub==1.23.0",
}


def _locked_packages() -> dict[str, set[str]]:
    packages: dict[str, set[str]] = {}
    for line in (REPO_ROOT / "requirements" / "test.lock").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([a-z0-9][a-z0-9_.-]*)==([^\s\\;]+)", line)
        if match:
            packages.setdefault(match.group(1), set()).add(match.group(2))
    return packages


def test_pyproject_uses_patched_transformers_line_without_rc_or_latest():
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = pyproject["project"]["dependencies"]
    gpu_dependencies = pyproject["project"]["optional-dependencies"]["gpu"]

    assert "transformers>=5.10.4,<5.12" in dependencies
    assert "transformers>=5.10.4,<5.12" in gpu_dependencies
    transformer_specs = [
        dependency.lower()
        for dependency in dependencies + gpu_dependencies
        if dependency.startswith("transformers")
    ]
    assert all("rc" not in spec and "latest" not in spec for spec in transformer_specs)


def test_transformers_runtime_constraints_are_synchronized():
    for path in CONSTRAINT_FILES:
        lines = {
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith(("transformers", "tokenizers", "huggingface_hub"))
        }
        # Torch 2.6 GPU profiles need the upstream optional-FP8 import fix.
        # CPU stays on its independently validated security baseline.
        version = "5.10.4" if path.name == "constraints.txt" else "5.11.0"
        assert lines == RUNTIME_CONSTRAINTS | {f"transformers=={version}"}


def test_security_profiles_keep_explicit_torch_and_audio_pairs():
    expected = {"cpu": ("2.13.0", "2.11.0"), "gpu": ("2.13.0", "2.11.0"), "legacy-gpu": ("2.6.0", "2.6.0")}
    for profile, (torch_version, audio_version) in expected.items():
        dockerfile = (REPO_ROOT / "docker" / profile / "Dockerfile").read_text(encoding="utf-8")
        compose = (REPO_ROOT / "docker" / profile / "docker-compose.dev.yml").read_text(encoding="utf-8")
        assert "RUN python3 scripts/check_runtime_audio_io.py" in dockerfile
        assert f"ARG PYTORCH_VERSION={torch_version}" in dockerfile
        assert f'PYTORCH_VERSION: "{torch_version}"' in compose
        if profile in {"cpu", "gpu"}:
            assert f"ARG TORCHAUDIO_VERSION={audio_version}" in dockerfile
            assert "ARG TORCHCODEC_VERSION=0.13.0" in dockerfile
        else:
            assert '"torchaudio==${PYTORCH_VERSION}' in dockerfile
    assert "torch==2.13.0" in (REPO_ROOT / "requirements/test-torch-cpu.in").read_text()
    assert "/whl/cu118" in (REPO_ROOT / "docker/legacy-gpu/Dockerfile").read_text()
    assert "/whl/cu126" in (REPO_ROOT / "docker/gpu/Dockerfile").read_text()


def test_standard_gpu_cudnn_lock_is_compatible_with_public_extra_without_compose_override():
    from packaging.requirements import Requirement

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extra = pyproject["project"]["optional-dependencies"]["moss-gpu"]
    requirement = next(Requirement(spec) for spec in extra if spec.startswith("nvidia-cudnn-cu12"))
    locked = (REPO_ROOT / "docker/constraints-gpu.lock").read_text(encoding="utf-8")
    version = re.search(r"^nvidia-cudnn-cu12==([^\s]+)$", locked, re.MULTILINE).group(1)
    assert version == "9.10.2.21"
    assert requirement.specifier.contains(version)
    compose = (REPO_ROOT / "docker/gpu/docker-compose.yml").read_text(encoding="utf-8")
    assert "MOSS_CUDNN_PACKAGE:" not in compose
    dockerfile = (REPO_ROOT / "docker/gpu/Dockerfile").read_text(encoding="utf-8")
    assert "FROM nvidia/cuda:12.6.3-runtime-ubuntu22.04" in dockerfile
    assert "ARG MOSS_CUDNN_PACKAGE=nvidia-cudnn-cu12\n" in dockerfile


def test_patched_torch_preserves_tensor_checkpoint_and_rejects_untrusted_objects(tmp_path):
    import pickle
    from types import SimpleNamespace
    import pytest
    import torch

    checkpoint = tmp_path / "weights.pt"
    expected = torch.arange(8, dtype=torch.float32)
    torch.save({"weights": expected}, checkpoint)
    actual = torch.load(checkpoint, weights_only=True)
    assert torch.equal(actual["weights"], expected)
    torch.save(SimpleNamespace(value="untrusted"), checkpoint)
    with pytest.raises(pickle.UnpicklingError):
        torch.load(checkpoint, weights_only=True)


def test_optional_model_download_extras_require_compatible_hub_line():
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    optional = pyproject["project"]["optional-dependencies"]

    for extra in ("moss", "zipvoice", "moss-gpu"):
        assert "huggingface_hub>=1.3.0,<2" in optional[extra]


def test_packaging_security_baseline_has_one_profile_pin_and_no_obsolete_runtime_cap():
    """发行工具服从画像锁，运行时 extra 不阻止安全升级。"""
    from packaging.requirements import Requirement

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    builder = next(Requirement(spec) for spec in project["build-system"]["requires"]
                   if Requirement(spec).name == "setuptools")
    assert builder.specifier.contains("84.1.0")
    assert not builder.specifier.contains("80.9.0")
    for dependencies in project["project"]["optional-dependencies"].values():
        assert all(Requirement(spec).name != "setuptools" for spec in dependencies)
    for profile, path in zip(("cpu", "gpu", "legacy-gpu"), CONSTRAINT_FILES):
        tools = [line for line in path.read_text(encoding="utf-8").splitlines()
                 if line.startswith("setuptools")]
        assert tools == ["setuptools==84.1.0"]
        dockerfile = (REPO_ROOT / "docker" / profile / "Dockerfile").read_text(encoding="utf-8")
        assert "setuptools<81" not in dockerfile and "setuptools==80.9.0" not in dockerfile
        assert "assert version('setuptools') == '84.1.0'" in dockerfile


def test_transformers_upgrade_preserves_disallowed_runtime_pins():
    for path in CONSTRAINT_FILES:
        lines = path.read_text(encoding="utf-8").splitlines()
        source = "\n".join(lines).lower()
        manifest_lines = "\n".join(
            line for line in lines if line.startswith(("transformers", "tokenizers", "huggingface_hub"))
        ).lower()
        assert "torch==" not in source
        assert "kokoro @ https://github.com/hexgrad/kokoro/archive/dfb907a02bba8152ca444717ca5d78747ccb4bec.zip#sha256=" in source
        assert "misaki @ https://github.com/hexgrad/misaki/archive/fba1236595f2d2bf21d414ba6e57d25256afada3.zip#sha256=" in source
        assert "rc" not in manifest_lines
        assert "latest" not in manifest_lines


def test_lightweight_test_input_matches_kokoro_numpy_runtime():
    test_input = (REPO_ROOT / "requirements" / "test.in").read_text(encoding="utf-8")
    assert "numpy==2.2.6" in test_input.splitlines()


def test_lightweight_test_lock_matches_kokoro_numpy_runtime():
    numpy_versions = _locked_packages().get("numpy", set())
    assert numpy_versions == {"2.2.6"}


def test_hub_snapshot_download_call_does_not_pass_removed_symlink_option():
    source = (REPO_ROOT / "src" / "kokoro_tts" / "model_sources.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    functions = [
        node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "_huggingface_snapshot_download"
    ]
    assert len(functions) == 1
    downloader = functions[0]

    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "snapshot_download"
        for node in ast.walk(downloader)
    )

    dict_keys = {
        key.value
        for node in ast.walk(downloader)
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }
    keyword_names = {
        node.arg
        for node in ast.walk(downloader)
        if isinstance(node, ast.keyword) and node.arg is not None
    }
    subscript_keys = {
        node.slice.value
        for node in ast.walk(downloader)
        if isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, str)
    }

    retired_option = "local_dir_use_symlinks"
    assert retired_option not in dict_keys
    assert retired_option not in keyword_names
    assert retired_option not in subscript_keys
