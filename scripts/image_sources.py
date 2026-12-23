"""Check offline source materials against the packages found in an actual image."""
from __future__ import annotations

from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import shutil

if __package__:
    from .release_images import SHA, canonical, require
else:
    from release_images import SHA, canonical, require


def dsc_files(dsc, expected, version):
    """Pin the .dsc itself to the authenticated distro Sources record, not a local sidecar."""
    require(re.fullmatch(r"ffmpeg_[a-zA-Z0-9+~._-]+\.dsc", dsc.name) and dsc.is_file()
            and not dsc.is_symlink() and dsc.stat().st_size < 1_000_000, "Invalid .dsc")
    raw = dsc.read_bytes()
    require(sha256(raw).hexdigest() == expected, "Untrusted FFmpeg .dsc")
    text = raw.decode()
    require(re.findall("^Source: (.+)$", text, re.M) == ["ffmpeg"]
            and re.findall("^Version: (.+)$", text, re.M) == [version], "Wrong FFmpeg source version")
    files = {dsc.name: expected}
    (rows,) = re.findall(r"^Checksums-Sha256:\n((?:[ \t].+\n)+)", text, re.M)
    for row in rows.splitlines():
        checksum, size, name = row.split()
        require(re.fullmatch(SHA, checksum) and re.fullmatch(r"ffmpeg_[a-zA-Z0-9+~._-]+", name)
                and name not in files, "Invalid .dsc source entry")
        path = dsc.parent / name
        require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size == int(size),
                f"Missing or wrong-sized source: {name}")
        files[name] = checksum
    require(all(any(re.search(kind + r"\.(?:xz|bz2|gz)$", name) for name in files)
                for kind in (r"\.orig\.tar", r"\.debian\.tar")), "Missing upstream or distro source")
    return files


def voice_files(probe):
    """The wrapper license does not cover the eSpeak NG binaries and dictionaries."""
    components = probe["components"]
    loader = components["espeakng-loader"]
    fork = components["phonemizer-fork"]
    require(loader["version"] == "0.2.4" and fork["version"] == "3.3.2", "Recheck speech package versions")
    files = loader["file_sha256"]
    data = {n.split("/espeak-ng-data/")[1]: h for n, h in files.items() if "/espeak-ng-data/" in n}
    libs = {h for n, h in files.items() if "/libespeak-ng.so" in n}
    py = {n: h for n, h in fork["file_sha256"].items() if n.endswith(".py")}
    expected = {
        "amd64": "b15ce0803b26254e8a0d088c6b9281a2637b2b02613147cc320cfdefaf2c3ccf",
        "arm64": "fe3022609ec80d5f740e046ceb8a0039225fd3de177d99f918858059095b8729",
    }
    require(files["espeakng_loader/__init__.py"] == "3900f0b174feebccb8991fd6f3888f037c7bfa23d9a3bdec480e894f75b03f3f"
            and libs == {expected[probe["arch"]]}
            and sha256(canonical(data)).hexdigest() == "cb4ff717e3c4cf0d087ffd977ef4c2b99043bdfdfbdaa8343f6bd8f133236a6a"
            and sha256(canonical(py)).hexdigest() == "d6419e12d3a35cbc60ff18a53aab8414f99697a5b58968e3c522f3d59a5766a3",
            "Speech code, eSpeak NG binary or data differ from reviewed sources")
    return json.loads(Path(__file__).with_name("image_voice_sources.json").read_bytes())


def stage_files(root, destination, files):
    for name, checksum in files.items():
        source, target = root / name, destination / name
        require(source.is_file() and source.resolve().is_relative_to(root.resolve()) and not source.is_symlink()
                and not Path(name).is_absolute() and ".." not in Path(name).parts, "Unsafe source path")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        with target.open("rb") as stream:
            require(file_digest(stream, "sha256").hexdigest() == checksum, f"Wrong source checksum: {name}")
