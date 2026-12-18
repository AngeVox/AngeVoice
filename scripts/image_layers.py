"""Audit unchanged local OCI blobs, including files hidden by later layers."""
from __future__ import annotations

import gzip
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import tarfile

if __package__:
    from .release_images import DIGEST, require
else:
    from release_images import DIGEST, require


def checked_blob(blobs, descriptor):
    digest = descriptor["digest"]
    require(re.fullmatch(DIGEST, digest), "Invalid OCI digest")
    path = blobs / digest.split(":")[1]
    require(path.is_file() and not path.is_symlink(), f"Missing OCI blob: {digest}")
    if "size" in descriptor:
        require(path.stat().st_size == descriptor["size"], f"Wrong OCI size: {digest}")
    with path.open("rb") as stream:
        require("sha256:" + file_digest(stream, "sha256").hexdigest() == digest, f"Wrong OCI hash: {digest}")
    return path


def ffmpeg_versions(data):
    for block in data.decode("utf-8").split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(" ") and ": " in line)
        if fields.get("Status") != "install ok installed":
            continue
        source = fields.get("Source", fields["Package"])
        if fields["Package"] == "ffmpeg":
            require(source.split()[0] == "ffmpeg", "Unexpected FFmpeg package origin")
        if source.split()[0] == "ffmpeg":
            yield source.partition("(")[2].rstrip(")") or fields["Version"]


class LayerStream:
    def __init__(self, stream):
        self.stream, self.sha = stream, sha256()

    def read(self, size):
        data = self.stream.read(size)
        self.sha.update(data)
        return data


def check_layer(path: Path, digest, diff_id):
    # A Transformers module called models/encodec is not the EnCodec distribution.
    forbidden = re.compile(
        r"(?:^|/)(?:site|dist)-packages/(?:\.wh\.)?(?:encodec(?:/|$|\.py$|[-.][0-9])|"
        r"piper_phonemize(?:_cpp[.]|-[^/]+[.]dist-info)|"
        r"misaki/(?:vi\.py$|vi_cleaner(?:/|$)|__pycache__/vi\.))|"
        r"(?:^|/)(?:encodec|piper_phonemize)-[^/]+\.(?:whl|tar\.gz)$", re.I,
    )
    versions = set()
    with path.open("rb") as raw:
        magic = raw.peek(4)[:4]
        require(magic != b"\x28\xb5\x2f\xfd", "Need a reviewed zstd layer reader")
        with gzip.GzipFile(fileobj=raw) if magic[:2] == b"\x1f\x8b" else raw as decoded:
            stream = LayerStream(decoded)
            with tarfile.open(fileobj=stream, mode="r|", bufsize=256 * 1024) as tar:
                for item in tar:
                    if item.name.removeprefix("./") == "var/lib/dpkg/status":
                        require(item.isfile() and item.size < 32 * 1024 * 1024, "Unrecognized package status")
                        versions.update(ffmpeg_versions(tar.extractfile(item).read()))
                    if forbidden.search(item.name):
                        raise ValueError(f"Excluded package present in layer {digest}: {item.name}")
                    tar.members.clear()
            while stream.read(1024 * 1024):
                pass
            require("sha256:" + stream.sha.hexdigest() == diff_id, f"Wrong uncompressed layer hash: {digest}")
    return versions


def inspect_layers(blobs, digest, arch, image_id):
    # A registry index can also contain attestations for unknown/unknown.
    manifest = json.loads(checked_blob(blobs, {"digest": digest}).read_bytes())
    if "manifests" in manifest:
        choices = [entry for entry in manifest["manifests"] if entry.get("platform", {}).get("os") == "linux"
                   and entry["platform"].get("architecture") == arch]
        require(len(choices) == 1, "Missing or ambiguous platform manifest")
        manifest = json.loads(checked_blob(blobs, choices[0]).read_bytes())
        digest = choices[0]["digest"]
    require(manifest["config"]["digest"] == image_id, "Local image config differs from OCI manifest")
    config = json.loads(checked_blob(blobs, manifest["config"]).read_bytes())
    require(config["architecture"] == arch and config["os"] == "linux", "Wrong OCI platform")
    layers = manifest["layers"]
    require(layers and len(layers) == len(config["rootfs"]["diff_ids"]), "Incomplete OCI layer list")
    versions = set()
    for layer, diff_id in zip(layers, config["rootfs"]["diff_ids"], strict=True):
        versions.update(check_layer(checked_blob(blobs, layer), layer["digest"], diff_id))
    return {"manifest": digest, "layers": [layer["digest"] for layer in layers],
            "layer_ffmpeg_versions": sorted(versions)}
