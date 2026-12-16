from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/build_source_release_zip.py"


def _write(root, rel, text="fixture"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("mode", ["git-working-tree", "git-release", "extracted"])
def test_source_archive_keeps_public_source_but_not_runtime_state(tmp_path, mode):
    if mode != "extracted" and not shutil.which("git"):
        pytest.skip("git is required to test checkout packaging")
    root = tmp_path / "source"
    root.mkdir()
    (root / "scripts").mkdir()
    shutil.copy2(SCRIPT, root / "scripts/build_source_release_zip.py")
    _write(root, "pyproject.toml", '[project]\nname="fixture"\nversion="1.2.3"\n')
    fixture = {
        "docker/.env.example", "docker/angevoice.env", "docker/angevoice.local.env.example",
        "packaging/fnos/AngeVoice/app/docker/angevoice.env",
        "src/kokoro_tts/init.py", ".env.example", "packaging/fnos/AngeVoice/config/resource",
        "xiaozhi/prompts/README.md", "vendor/ZipVoice/zipvoice/models/zipvoice.py",
    }
    for name in fixture:
        _write(root, name)
    excluded = {
        "credentials/.angevoice-api-key", "models/voice.gguf", "prompts/demo/reference.wav",
        "config/runtime-config.json", "logs/deploy.log", "outputs/known.txt",
        "docker/gpu/config/private.json", "docker/gpu/prompts/private.json",
        "docker/angevoice.local.env", "docker/angevoice.local.env.bak", "docker/private.env.example",
        "packaging/fnos/AngeVoice/app/docker/local.env", "docker/native-bundle/manifest.json",
        "docker/gpu/.env.local", "src/kokoro_tts/.env", "docs/internal/notes.md",
        "secrets.txt", "docker/gpu/credentials/key.json",
    }
    for name in excluded:
        _write(root, name, "SYNTHETIC_PRIVATE_MARKER")
    link_target = _write(tmp_path, "outside.txt", "SYNTHETIC_PRIVATE_MARKER")
    (root / "src/kokoro_tts/outside.txt").symlink_to(link_target)
    (root / "src/kokoro_tts/inside.txt").symlink_to(root / "README.md")
    expected = fixture | {"scripts/build_source_release_zip.py", "pyproject.toml"}
    _write(root, "README.md")
    expected.add("README.md")
    if mode != "extracted":
        git = lambda *args: subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
        git("init", "-q")
        # Ensure the shared release filter even handles accidentally indexed runtime files.
        git("add", "--", *sorted(expected | excluded | {"src/kokoro_tts/outside.txt", "src/kokoro_tts/inside.txt"}))
        _write(root, ".env.prod", "SYNTHETIC_PRIVATE_MARKER")
    _write(root, "src/kokoro_tts/new_module.py")
    if mode != "git-release":
        expected.add("src/kokoro_tts/new_module.py")
    output = tmp_path / "release.zip"
    args = ["python3", "scripts/build_source_release_zip.py", str(output)]
    if mode == "git-release":
        args.append("--tracked-only")
    subprocess.run(args, cwd=root, check=True, capture_output=True)
    with ZipFile(output) as archive:
        assert set(archive.namelist()) == {"AngeVoice-1.2.3/" + name for name in expected}
        assert all(b"SYNTHETIC_PRIVATE_MARKER" not in archive.read(name) for name in archive.namelist())
    checksum_bytes = output.read_bytes()
    subprocess.run(args, cwd=root, check=True, capture_output=True)
    assert output.read_bytes() == checksum_bytes
