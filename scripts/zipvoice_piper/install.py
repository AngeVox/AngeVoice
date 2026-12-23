"""Keep non-Docker extras intact; install only the private Linux module inside an image."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import sysconfig
import tomllib
from pathlib import Path


def requirements(project: Path) -> None:
    extra = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["optional-dependencies"]["zipvoice"]
    # Retain every other CPU dependency and its markers, including the version
    # constraint that pip checks against the explicit local Vocos Mel wheel.
    for item in extra:
        if not item.startswith("piper_phonemize @ "):
            print(item)


def install(root: Path) -> None:
    subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=root, check=True)
    package = root / "piper_phonemize"
    extension = package / ("_zipvoice" + sysconfig.get_config_var("EXT_SUFFIX"))
    if not extension.is_file() or importlib.util.find_spec("piper_phonemize") is not None:
        raise ValueError("Wrong Python ABI or pre-existing Piper package")
    site = Path(sysconfig.get_path("platlib"))
    (site / "piper_phonemize").symlink_to(package, target_is_directory=True)
    import piper_phonemize as adapter

    if Path(adapter.__file__).resolve() != package / "__init__.py":
        raise ValueError("ZipVoice loaded a different Piper package")
    cases = (
        ("en-us", "The audio is ready.", "dab6050205825706a91db3b888b6a8cac8adf36ecf25a771fb94a0efe58810e6"),
        ("cmn", "你好。语音已准备好。", "e483471027541575f2cbdff757dbab3b8be209184c4706f4ca755bbced2917e1"),
    )
    for voice, text, expected in cases:
        ipa = adapter.phonemize_espeak(text, voice)
        if hashlib.sha256(json.dumps(ipa, ensure_ascii=False).encode()).hexdigest() != expected:
            raise ValueError(f"Unexpected ZipVoice {voice} phonemes")
    print("ZipVoice private phonemes:", extension.name, "English / Mandarin OK")


if __name__ == "__main__":
    command, path = sys.argv[1:]
    {"requirements": requirements, "install": install}[command](Path(path).resolve())
