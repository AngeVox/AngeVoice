"""Release closeout contracts for the current AngeVoice version."""

from __future__ import annotations

import ast
import re
from scripts.validate_fnos_package_images import extract_image_references

from pathlib import Path

import tomllib


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
from scripts.release_images import image_version

IMAGE_TAG = "v" + image_version(ROOT)


def _module_version() -> str:
    tree = ast.parse((ROOT / "src/kokoro_tts/__init__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    assert isinstance(node.value, ast.Constant)
                    return str(node.value.value)
    raise AssertionError("__version__ not found")


def test_package_and_manifest_versions_match_pyproject():
    assert _module_version() == VERSION

    manifest = (ROOT / "packaging/fnos/AngeVoice/manifest").read_text(encoding="utf-8")
    assert f"version               = {IMAGE_TAG[1:].replace('-r', '-')}\n" in manifest
    assert "${app.changelog}" in manifest
    for locale in ("zh-CN", "en-US"):
        catalog = (ROOT / "packaging/fnos/AngeVoice/i18n" / locale).read_text(encoding="utf-8")
        assert re.search(r'^changelog="[^"]+"$', catalog, re.M)


def test_release_docker_and_fnos_templates_use_v_prefixed_version_tags():
    compose_files = [
        ROOT / "docker/cpu/docker-compose.yml",
        ROOT / "docker/gpu/docker-compose.yml",
        ROOT / "docker/legacy-gpu/docker-compose.yml",
        ROOT / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml",
    ]
    for path in compose_files:
        text = path.read_text(encoding="utf-8")
        tags = [image.rsplit(":", 1)[-1] for image in extract_image_references(text)]
        assert tags, path
        assert all(tag == IMAGE_TAG for tag in tags), (path, tags)
        assert f":{VERSION}" not in text
        assert ":latest" not in text


def test_public_release_docs_do_not_contain_internal_coordination_terms():
    docs = [
        ROOT / "README.md",
        ROOT / "README_EN.md",
        ROOT / "CHANGELOG.md",
        ROOT / "docs/README.md",
        ROOT / f"docs/RELEASE_NOTES_{VERSION}.md",
        ROOT / "packaging/fnos/AngeVoice/manifest",
    ]
    disallowed = re.compile(
        r"GPT gate|Codex|Mimo|Batch [0-9]|审查 gate|internal recovery|ba3f525|feature branch",
        re.IGNORECASE,
    )
    for path in docs:
        assert not disallowed.search(path.read_text(encoding="utf-8")), path


def test_release_notes_are_copy_ready_and_scope_bounded():
    # 此合同保留原热修复说明；当前版本的公开文档由上面的清洁合同覆盖。
    notes = (ROOT / "docs/RELEASE_NOTES_2.6.616.md").read_text(encoding="utf-8")
    for required in (
        "cookie",
        "API key",
        "HttpOnly",
        "v2.6.616",
    ):
        assert required.lower() in notes.lower()
    # Hotfix release notes should not claim new features
    assert "does not restore localStorage" in notes or "not restore localStorage" in notes.lower() or "not restore" in notes.lower()
