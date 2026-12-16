#!/usr/bin/env python3
"""Build a deterministic UTF-8 ZIP from the AngeVoice source tree."""
from __future__ import annotations

import argparse
import fnmatch
import json
import shutil
import subprocess
import tomllib
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

_RELEASE_ROOTS = {
    ".github", "docker", "docs", "licenses", "packaging", "requirements", "scripts",
    "src", "tests", "vendor", "xiaozhi",
}
_ROOT_TEMPLATES = {".env.dev", ".env.example", ".env.prod", ".env.staging"}
_PUBLIC_TEMPLATES = _ROOT_TEMPLATES | {
    "docker/.env.example", "docker/angevoice.env", "docker/angevoice.local.env.example",
    "packaging/fnos/AngeVoice/app/docker/angevoice.env",
}
_RELEASE_TOP_LEVEL = {
    ".dockerignore", ".gitattributes", ".gitignore", "ACKNOWLEDGEMENTS.md", "CHANGELOG.md",
    "constraints.txt", "LICENSE", "NOTICE", "pyproject.toml", "README_EN.md",
    "README.md", "THIRD_PARTY_NOTICES.md",
} | _ROOT_TEMPLATES
_EXCLUDED_PARTS = {
    ".git", ".cache", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv",
    "__pycache__", ".idea", ".vscode", "node_modules", "dist", "build",
    "credentials", "secrets", "outputs", "logs",
}
_EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".log", ".gguf", ".onnx", ".safetensors", ".pth", ".pt",
    ".key", ".pem", ".p12", ".wav", ".mp3", ".flac", ".pcm",
}
_EXCLUDED_PREFIXES = {
    "docs/delivery/", "docs/internal/", "docs/refactor/", "docker/native-bundle/",
    "docker/cpu/models/", "docker/gpu/models/", "docker/legacy-gpu/models/",
    "docker/cpu/prompts/", "docker/gpu/prompts/", "docker/legacy-gpu/prompts/",
    "docker/cpu/config/", "docker/gpu/config/", "docker/legacy-gpu/config/",
}
_MAX_SOURCE_FILE_BYTES = 32 * 1024 * 1024


def _include_file(root: Path, path: Path, output: Path) -> bool:
    rel = path.relative_to(root)
    name = rel.as_posix()
    if (len(rel.parts) == 1 and name not in _RELEASE_TOP_LEVEL
            or len(rel.parts) > 1 and rel.parts[0] not in _RELEASE_ROOTS):
        return False
    if (
        any(part.casefold() in _EXCLUDED_PARTS or part.startswith(".tmp_") for part in rel.parts)
        or any(name.startswith(prefix) for prefix in _EXCLUDED_PREFIXES)
        or path.suffix.casefold() in _EXCLUDED_SUFFIXES
        or fnmatch.fnmatch(name, "README_*_FOR_*.md")
    ):
        return False
    leaf = path.name.casefold()
    if name not in _PUBLIC_TEMPLATES and ".env" in leaf:
        return False
    # A local Compose override can carry private settings even in an extracted tree.
    if rel.parts[:-1] in {("docker", "cpu"), ("docker", "gpu"), ("docker", "legacy-gpu")} and leaf in {
        "docker-compose.override.yml", "docker-compose.override.yaml", "compose.override.yml", "compose.override.yaml",
    }:
        return False
    # Reject symlinks (even inside the tree) and do not follow links outside it.
    if path == output or path.is_symlink() or path.resolve() != path or not path.is_file():
        return False
    return path.stat().st_size <= _MAX_SOURCE_FILE_BYTES


def _git_source_files(root: Path, *, tracked_only: bool) -> list[Path]:
    cmd = ["git", "ls-files", "-z", "--cached"]
    if not tracked_only:
        cmd.extend(("--others", "--exclude-standard"))
    out = subprocess.check_output(cmd, cwd=root)
    return [root / part.decode("utf-8") for part in out.split(b"\0") if part]


def _release_modes(root: Path) -> dict[str, int]:
    """Use Git's executable bit, not the checkout runner's umask."""
    modes = {}
    records = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=root)
    for record in records.split(b"\0"):
        if record:
            meta, name = record.split(b"\t", 1)
            mode, _, stage = meta.split()
            if stage != b"0":
                raise ValueError("Cannot package an unmerged Git index")
            modes[name.decode("utf-8")] = int(mode, 8)
    return modes


def source_files(root: Path, output: Path, *, tracked_only: bool = False) -> tuple[list[Path], str]:
    root = root.resolve()
    output = output.resolve()
    if (root / ".git").exists():
        candidates = _git_source_files(root, tracked_only=tracked_only)
        if not tracked_only:
            # An untracked lookalike must never become a public configuration template.
            indexed = set(_git_source_files(root, tracked_only=True))
            candidates = [p for p in candidates if p.relative_to(root).as_posix() not in _PUBLIC_TEMPLATES or p in indexed]
        mode = "git-tracked" if tracked_only else "git-tracked+unignored-new"
    else:
        if tracked_only:
            raise ValueError("--tracked-only requires a Git checkout")
        candidates = root.rglob("*")
        mode = "extracted-release"
    return sorted({path for path in candidates if _include_file(root, path, output)}), mode


def version(root: Path) -> str:
    with (root / "pyproject.toml").open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="Output .zip path")
    parser.add_argument("--prefix", default="", help="Archive root prefix; defaults to AngeVoice-<version>/")
    parser.add_argument("--tracked-only", action="store_true", help="Include only indexed paths; use for public release")
    parser.add_argument("--image-lock", type=Path, help="Pin Compose templates to reviewed registry digests")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    prefix = args.prefix or f"AngeVoice-{version(root)}/"
    if "\\" in prefix or PurePosixPath(prefix).is_absolute() or ".." in PurePosixPath(prefix).parts:
        parser.error("Unsafe archive root prefix")
    prefix = prefix.rstrip("/") + "/"

    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    files, mode = source_files(root, output, tracked_only=args.tracked_only)
    release_modes = _release_modes(root) if args.tracked_only else None
    pinned = {}
    if args.image_lock:
        from release_images import validate_lock
        from validate_fnos_package_images import pin_reference, normalize_fnos_image_tags

        tag = "v" + version(root)
        images = validate_lock(json.loads(args.image_lock.read_bytes()), tag)
        for profile in images:
            name = f"docker/{profile}/docker-compose.yml"
            image = f"maxblack777/angevoice-{profile}:{tag}"
            text = (root / name).read_text(encoding="utf-8")
            if text.count(image) != 1:
                raise ValueError(f"Expected the versioned release image in {name}")
            pinned[name] = text.replace(image, pin_reference(image, tag, images))
        name = "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml"
        pinned[name] = normalize_fnos_image_tags((root / name).read_text(encoding="utf-8"), tag, images)
        if not pinned.keys() <= {p.relative_to(root).as_posix() for p in files}:
            raise ValueError("Missing versioned deployment template")
    # A failed build must not replace a previous complete artifact.
    with NamedTemporaryFile(prefix=".source-release-", suffix=".zip", dir=output.parent, delete=False) as handle:
        staged = Path(handle.name)
    try:
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for path in files:
                if not _include_file(root, path, output):
                    raise ValueError("Source tree changed while building release")
                rel = path.relative_to(root).as_posix()
                info = ZipInfo(prefix + rel, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                if release_modes is not None:
                    if release_modes[rel] not in {0o100644, 0o100755}:
                        raise ValueError(f"Expected an indexed regular file: {rel}")
                    info.create_system = 3  # Unix permission bits on every release host.
                    info.external_attr = release_modes[rel] << 16
                else:
                    info.external_attr = (path.stat().st_mode & 0xFFFF) << 16
                info.flag_bits |= 0x800
                if rel in pinned:
                    archive.writestr(info, pinned[rel].encode("utf-8"))
                else:
                    with path.open("rb") as payload, archive.open(info, "w") as member:
                        shutil.copyfileobj(payload, member, length=1024 * 1024)
        staged.replace(output)
    finally:
        staged.unlink(missing_ok=True)
    print(f"Built UTF-8 source archive: {output}")
    print(f"Source mode: {mode}; files: {len(files)}; prefix: {prefix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
