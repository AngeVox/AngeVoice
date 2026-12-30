"""Read-only pre-start check, run inside an immutable image without mounting user data."""
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
import sys


def check(root, profile, tag):
    marker = Path("/app/IMAGE_REVISION")
    suffix = marker.read_text().strip() if marker.is_file() else ""
    base = "v" + version("angevoice")
    valid = {base} if not suffix else {base + suffix, base + "-" + suffix}
    if not re.fullmatch(r"(?:r[1-9][0-9]*)?", suffix) or tag not in valid:
        raise ValueError("image and application versions differ")
    arch = {"aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    backend = {"gpu": "cu126", "legacy-gpu": "cu118", "cpu": "cpu"}[profile]
    provenance = json.loads((root / "provenance.json").read_text())
    if provenance["variant"] != f"{backend}-{arch}" or not re.fullmatch("[0-9a-f]{64}", provenance["manifest_sha256"]):
        raise ValueError("wrong native runtime variant or manifest")
    files = provenance["files"]
    required = {"cosyvoice3/libaudiocpp.so", "ming-omni/libaudiocpp.so", "model_specs/ming_omni_tts.json"}
    extras = {"cosyvoice3/libaudiocpp-avx2.so", "ming-omni/libaudiocpp-avx2.so"}
    sidecars = (root / name for name in extras)
    if extras.intersection(files) or any(path.exists() or path.is_symlink() for path in sidecars):
        if provenance["variant"] != "cpu-amd64":
            raise ValueError("unexpected AVX2 runtime")
        required.update(extras)
    if set(files) != required:
        raise ValueError("incomplete native runtime")
    for name, expected in files.items():
        path = root / name
        if path.resolve() != path or not path.stat().st_size:
            raise ValueError("missing or linked runtime file")
        digest = sha256()
        with path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError("native runtime checksum mismatch")


if __name__ == "__main__":
    try:
        check(Path("/opt/angevoice/native"), *sys.argv[1:])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"Invalid release runtime: {exc}") from exc
