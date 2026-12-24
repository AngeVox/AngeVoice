"""Build a public source ZIP from four trusted stage_image_sources outputs. No network or publishing."""
from __future__ import annotations

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

if __package__:
    from .image_sources import dsc_files
    from .release_images import DIGEST, TARGETS, canonical, require, validate_lock
else:
    from image_sources import dsc_files
    from release_images import DIGEST, TARGETS, canonical, require, validate_lock


def bundle(lock, reviews, output, *, speech):
    """Reviews must come directly from --lock staging, not third-party JSON submissions."""
    tag = lock["tag"]
    images = validate_lock(lock, tag)
    set_sha = sha256(canonical(lock)).hexdigest()
    entries, targets = {}, []
    for profile, arches in TARGETS.items():
        for arch in arches:
            directory = reviews / f"{profile}-{arch}"
            r = json.loads((directory / "receipt.json").read_bytes())
            require((r["scope"], r["revision"], r["version"], r["profile"], r["arch"], r["digest"], r["set_sha256"])
                    == ("component-review-only", lock["revision"], tag[1:], profile, arch, images[profile], set_sha),
                    f"Source receipt does not match {profile}/{arch} and this lock")
            require(re.fullmatch(DIGEST, r["manifest"]) and re.fullmatch(DIGEST, r["image_id"]), "Invalid OCI binding")
            version = r["inventory"]["ffmpeg"]["source_version"]
            require(re.fullmatch(r"[0-9a-zA-Z+~:.\-]+", version) and r["layer_ffmpeg_versions"] == [version],
                    "Missing or mixed FFmpeg versions")
            require(r["speech_sources"] == speech, "Unknown speech source set")
            names = r["ffmpeg_sources"]
            dsc, = (n for n in names if re.fullmatch(r"ffmpeg_[a-zA-Z0-9+~._-]+\.dsc", n))
            verified = dsc_files(directory / "ffmpeg" / dsc, names[dsc], version)
            require(verified == names, "FFmpeg manifest differs from verified .dsc")
            ffdir = "ffmpeg/" + verified[dsc]
            for section, files, destination in [("speech", speech, "speech"), ("ffmpeg", verified, ffdir)]:
                base = directory / section
                for name, expected in files.items():
                    source = base / name
                    require(source.is_file() and not source.is_symlink()
                            and source.resolve().is_relative_to(base.resolve()), "Invalid source file")
                    with source.open("rb") as handle:
                        require(file_digest(handle, "sha256").hexdigest() == expected, f"Changed source: {name}")
                    entries[f"{destination}/{name}"] = (source, expected)
            targets.append({"profile": profile, "architecture": arch, "index": images[profile],
                            "manifest": r["manifest"], "config": r["image_id"], "ffmpeg_version": version,
                            "ffmpeg_source": ffdir + "/" + dsc, "speech_sources": "speech/"})
    require(not output.exists(), "Refusing to overwrite an existing artifact")
    with TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / "sources.zip"
        with ZipFile(archive, "x") as z:
            for arc, (source, digest) in sorted(entries.items()):
                raw = source.read_bytes()
                require(sha256(raw).hexdigest() == digest, "Source changed during packaging")
                z.writestr(ZipInfo(arc), raw)
            z.writestr(ZipInfo("index.json"), json.dumps(
                {"tag": tag, "revision": lock["revision"], "targets": targets}, indent=2).encode() + b"\n")
            z.writestr(ZipInfo("SHA256SUMS"), "".join(
                f"{h}  {n}\n" for n, (_, h) in sorted(entries.items())).encode())
        # Install atomically without replacing a concurrent build.
        output.hardlink_to(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, required=True, help="Private root with profile-arch subdirectories")
    parser.add_argument("--out", type=Path, required=True, help="New public .zip; parent directory must exist")
    args = parser.parse_args()
    bundle(json.loads(args.lock.read_bytes()), args.reviews, args.out,
           speech=json.loads(Path(__file__).with_name("image_voice_sources.json").read_bytes()))
