#!/usr/bin/env python3
"""Validate fnOS package and Compose Docker image tags."""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tarfile
from pathlib import Path


IMAGE_LINE_RE = re.compile(r"^\s*image:\s*[\"']?([^\"'\s#]+)", re.MULTILINE)
ANGEVOICE_IMAGE_RE = re.compile(r"^maxblack777/(angevoice-(?:cpu|gpu|legacy-gpu)):(?P<tag>[^:@]+)(?:@(?P<digest>sha256:[a-f0-9]{64}))?$")
BARE_RELEASE_TAG_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-.].*)?$")


def image_tag_for_release(release_tag: str | None = None, package_version: str | None = None) -> str:
    """Return the Docker image tag used for release assets.

    Application/package versions remain bare (for example, 2.6.615), but Docker
    images published by the release workflow use the git release tag including v.
    """
    if release_tag and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:[-.].*)?", release_tag):
        return release_tag
    if package_version and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-.].*)?", package_version):
        return f"v{package_version}"
    raise ValueError("release_tag or package_version must look like X.Y.Z")


def extract_image_references(compose_text: str) -> list[str]:
    return IMAGE_LINE_RE.findall(compose_text)


def pin_reference(image: str, tag: str, images: dict | None = None) -> str:
    match = ANGEVOICE_IMAGE_RE.fullmatch(image)
    if not match:
        raise ValueError("Unrecognized release image")
    profile = match.group(1).removeprefix("angevoice-")
    pinned = match.group("digest")
    if pinned and (match.group("tag") != tag or (images and pinned != images[profile])):
        raise ValueError("Pinned digest/version mismatch")
    digest = images[profile] if images else pinned
    return f"maxblack777/angevoice-{profile}:{tag}" + (f"@{digest}" if digest else "")


def normalize_fnos_image_tags(compose_text: str, tag: str, images: dict | None = None) -> str:
    count = 0

    def normalize(match):
        nonlocal count
        image = match.group(1)
        if not ANGEVOICE_IMAGE_RE.fullmatch(image):
            return match.group(0)
        count += 1
        start = match.start(1) - match.start()
        return match.group(0)[:start] + pin_reference(image, tag, images)

    normalized = IMAGE_LINE_RE.sub(normalize, compose_text)
    if count != 3:
        raise ValueError(f"expected to normalize 3 AngeVoice services, got {count}")
    return normalized


def _read_member_text(archive: tarfile.TarFile, member_name: str) -> str | None:
    try:
        member = archive.getmember(member_name)
    except KeyError:
        return None
    extracted = archive.extractfile(member)
    if extracted is None:
        return None
    return extracted.read().decode("utf-8")


def _read_compose_from_app_tgz(payload: bytes) -> str | None:
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as app_archive:
        for name in ("docker/docker-compose.yaml", "./docker/docker-compose.yaml"):
            text = _read_member_text(app_archive, name)
            if text is not None:
                return text
    return None


def read_compose_text(path: Path) -> str:
    if path.is_dir():
        for candidate in (path / "app/docker/docker-compose.yaml", path / "docker-compose.yaml"):
            if candidate.exists():
                return candidate.read_text(encoding="utf-8")
        raise FileNotFoundError(f"No docker-compose.yaml found under {path}")
    if path.suffix.lower() in {".yaml", ".yml"}:
        return path.read_text(encoding="utf-8")
    with tarfile.open(path, mode="r:*") as archive:
        for name in ("app/docker/docker-compose.yaml", "./app/docker/docker-compose.yaml"):
            text = _read_member_text(archive, name)
            if text is not None:
                return text
        for member in archive.getmembers():
            if member.name.rstrip("/") in {"app.tgz", "./app.tgz"}:
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                text = _read_compose_from_app_tgz(extracted.read())
                if text is not None:
                    return text
    raise FileNotFoundError(f"No fnOS docker-compose.yaml found in {path}")


def validate_images(images: list[str], *, allow_latest: bool = False) -> list[str]:
    errors: list[str] = []
    for image in images:
        match = ANGEVOICE_IMAGE_RE.match(image)
        if not match:
            if image.startswith("maxblack777/") and ("angevoice-" in image or "${" in image):
                errors.append(f"{image} is not a recognized AngeVoice image reference")
            continue
        tag = match.group("tag")
        if tag == "latest" and not allow_latest:
            errors.append(f"{image} uses latest; release packages must pin a version tag")
        if BARE_RELEASE_TAG_RE.match(tag):
            errors.append(f"{image} is missing the leading v in the release image tag")
    return errors


def verify_package(images, *, tag=None, lock_path=None, remote=False):
    # Lazy import keeps pure tag parsing usable in build tooling and unit tests.
    if __package__:
        from .release_images import TARGETS, TAG, require, validate_lock, verify_remote
    else:
        from release_images import TARGETS, TAG, require, validate_lock, verify_remote

    parsed = [ANGEVOICE_IMAGE_RE.fullmatch(image) for image in images]
    require(len(parsed) == len(TARGETS) and all(parsed), "Expected exactly three versioned images")
    refs = {match.group(1).removeprefix("angevoice-"): match for match in parsed}
    require(refs.keys() == TARGETS.keys(), "Missing or repeated fnOS profile")
    tag = tag or parsed[0].group("tag")
    require(re.fullmatch(TAG, tag) and all(m.group("tag") == tag for m in parsed), "Inconsistent package version")
    approved = validate_lock(json.loads(lock_path.read_bytes()), tag) if lock_path else {}
    for profile, match in refs.items():
        digest = match.group("digest")
        if approved:
            require(digest == approved[profile], "Package and approved image set differ")
        if remote:
            require(digest, "Registry preflight requires an approved image digest")
            verify_remote(f"maxblack777/angevoice-{profile}:{tag}", profile, digest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="fnOS .fpk, package directory, or docker-compose.yaml path")
    parser.add_argument("--no-remote", action="store_true", help="Do not query registries; local format check only")
    parser.add_argument("--allow-latest", action="store_true", help="Allow :latest for explicit development builds")
    parser.add_argument("--image-lock", type=Path, help="Reviewed release-images.json")
    parser.add_argument("--tag", help="Required release tag, including v")
    args = parser.parse_args(argv)

    compose_text = read_compose_text(args.path)
    images = extract_image_references(compose_text)
    for image in images:
        print(image)
    errors = validate_images(images, allow_latest=args.allow_latest)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if not args.allow_latest:
        try:
            verify_package(images, tag=args.tag, lock_path=args.image_lock, remote=not args.no_remote)
        except (ValueError, KeyError, OSError) as exc:
            parser.error(str(exc))
    elif args.image_lock or not args.no_remote:
        parser.error("--allow-latest is for local development without --image-lock only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
