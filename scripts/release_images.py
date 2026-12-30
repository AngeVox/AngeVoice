"""Stage an immutable three-image set; promote only that set after hardware evidence."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib

TARGETS = {"cpu": ("amd64", "arm64"), "gpu": ("amd64",), "legacy-gpu": ("amd64",)}
SHA = r"[a-f0-9]{64}"
DIGEST = "sha256:" + SHA
TAG = r"v[0-9]+\.[0-9]+\.[0-9]+(?:r[1-9][0-9]*|[-.][a-zA-Z0-9.-]+)?"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def image_version(root):
    """Keep distribution and image revisions independent of PyPI normalization."""
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    version = data["project"]["version"]
    marker = root / "docker/IMAGE_REVISION"
    revision = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    require(re.fullmatch(r"(?:r[1-9][0-9]*)?", revision), "Invalid image revision")
    return f"{version}-{revision}" if revision else version


def validate_lock(lock, tag):
    require(re.fullmatch(TAG, tag) and lock["tag"] == tag, "Release version mismatch")
    require(re.fullmatch(SHA, lock["native_sha256"]), "Missing approved native digest")
    require(re.fullmatch("[0-9a-f]{40}", lock["revision"]), "Missing source revision")
    images = lock["images"]
    require(images.keys() == TARGETS.keys() and len(set(images.values())) == len(TARGETS),
            "Expected three distinct release images")
    require(all(re.fullmatch(DIGEST, d) for d in images.values()), "Invalid release digest")
    return images


def inspect_image(ref, *, missing_ok=False):
    result = subprocess.run(["docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", ref],
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        # Authentication, timeouts and ambiguous failures must NOT be treated as an absent tag.
        if missing_ok and re.search(r"(?:\bmanifest unknown\b|: not found\s*$)", result.stderr, re.I):
            return None
        raise ValueError(f"Could not verify registry manifest for {ref}")
    return json.loads(result.stdout)


def verify_remote(ref, profile, digest):
    manifest = inspect_image(ref)
    require(manifest["digest"] == digest, f"Registry digest mismatch: {ref}")
    platforms = {}
    for child in manifest["manifests"]:
        if child.get("annotations", {}).get("vnd.docker.reference.type") == "attestation-manifest":
            continue
        platform = child["platform"]
        require(platform["os"] == "linux" and re.fullmatch(DIGEST, child["digest"]), "Wrong OS or child digest")
        require(platform["architecture"] not in platforms, "Ambiguous release platform")
        platforms[platform["architecture"]] = child["digest"]
    require(sorted(platforms) == sorted(TARGETS[profile]), f"Platform matrix mismatch: {ref}")
    return platforms


def assemble(digests, owner):
    """Join native CPU builds by digest, without creating a public version or latest tag."""
    parts = {}
    for profile, arches in TARGETS.items():
        for arch in arches:
            value = (digests / f"{profile}-{arch}.txt").read_text().strip()
            require(re.fullmatch(DIGEST, value), f"Invalid {profile}/{arch} digest")
            parts[profile, arch] = value
    require(len(set(parts.values())) == len(parts), "Repeated platform digest")
    cpu = None
    for profile, repo, _ in repositories(owner, dict.fromkeys(TARGETS)):
        if profile != "cpu":
            continue
        sources = [f"{repo}@{parts[profile, arch]}" for arch in TARGETS[profile]]
        cmd = ["docker", "buildx", "imagetools", "create"]
        # Buildx prints the serialized index followed by one extra newline.
        raw = subprocess.check_output([*cmd, "--dry-run", *sources], timeout=120).removesuffix(b"\n")
        digest = "sha256:" + sha256(raw).hexdigest()
        require(cpu is None or cpu == digest, "Different CPU indexes across registries")
        cpu = digest
        target = f"{repo}@{digest}"
        subprocess.run([*cmd, "--tag", target, *sources], check=True, timeout=180)
        verify_remote(target, profile, digest)
    for profile in TARGETS:
        value = cpu if profile == "cpu" else parts[profile, "amd64"]
        (digests / f"{profile}.txt").write_text(value + "\n")


def repositories(owner, images):
    require(re.fullmatch(r"[a-z0-9-]+", owner), "Invalid registry owner")
    for profile in TARGETS:
        for namespace in ("maxblack777", "ghcr.io/" + owner):
            yield profile, f"{namespace}/angevoice-{profile}", images[profile]


def promote(lock, owner, reports=()):
    # Complete all checks (both registries, all platforms and version conflicts)
    # before the first tag write. Registry writes themselves cannot be atomic.
    plan = []
    for profile, repo, digest in repositories(owner, lock["images"]):
        platforms = verify_remote(f"{repo}@{digest}", profile, digest)
        for report in reports:
            if report["profile"] == profile and "oci" in report:
                child = platforms[report["arch"]]
                require(child == report["oci"]["manifest"], "Different tested platform manifest")
                raw = subprocess.check_output(["docker", "buildx", "imagetools", "inspect", "--raw",
                                               f"{repo}@{child}"], timeout=120)
                require("sha256:" + sha256(raw).hexdigest() == child
                        and json.loads(raw)["config"]["digest"] == report["oci"]["config"],
                        "Different tested OCI config")
        previous = inspect_image(f"{repo}:{lock['tag']}", missing_ok=True)
        require(previous is None or previous.get("digest") == digest, f"Refusing to replace {repo}:{lock['tag']}")
        plan.append((profile, repo, digest, previous is not None))
    for tag in (lock["tag"], "latest"):
        for profile, repo, digest, pinned in plan:
            ref = f"{repo}:{tag}"
            if not (pinned and tag == lock["tag"]):
                print(f"Promoting {ref} -> {digest}", flush=True)
                subprocess.run(["docker", "buildx", "imagetools", "create", "--prefer-index=false",
                                "--tag", ref, f"{repo}@{digest}"], check=True, timeout=180)
            verify_remote(ref, profile, digest)
            print(f"Verified {ref} -> {digest}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("assemble", "collect", "promote"))
    parser.add_argument("lock", type=Path)
    parser.add_argument("--digests", type=Path)
    args = parser.parse_args()
    env = os.environ
    tag, revision = env["GITHUB_REF_NAME"], env["GITHUB_SHA"]
    native = env["NATIVE_SHA"]
    owner = env["GITHUB_REPOSITORY_OWNER"].lower()
    if args.action == "assemble":
        require(env.get("GITHUB_REF") == "refs/heads/main", "Only assemble from main")
        assemble(args.lock, owner)
        return
    if args.action == "collect":
        if env.get("GITHUB_REF") == "refs/heads/main":
            project = Path(__file__).resolve().parents[1] / "pyproject.toml"
            tag = "v" + image_version(project.parent)
        images = {p: (args.digests / f"{p}.txt").read_text().strip() for p in TARGETS}
        lock = {"revision": revision, "tag": tag, "native_sha256": native, "images": images}
        validate_lock(lock, tag)
        for profile, repo, digest in repositories(owner, images):
            verify_remote(f"{repo}@{digest}", profile, digest)
        args.lock.write_bytes(canonical(lock))
        return
    if __package__:
        from .release_audio import validate_reports
    else:
        from release_audio import validate_reports

    lock = json.loads(args.lock.read_bytes())
    validate_lock(lock, tag)
    require(lock["revision"] == revision and lock["native_sha256"] == native, "Changed source or native inputs")
    reports = json.loads(env["AUDIO_REPORTS"])
    require(sha256(canonical(reports)).hexdigest() == env["APPROVED_AUDIO_SHA"], "Unapproved report digest")
    validate_reports(lock, reports)
    promote(lock, owner, reports)


if __name__ == "__main__":
    main()
