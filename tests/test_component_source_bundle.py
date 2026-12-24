"""Check public export independently of an actual registry; never publish private receipts."""
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from scripts.build_component_source_bundle import bundle
from scripts.release_images import TARGETS, canonical


def test_public_source_export_is_bound_complete_deterministic_and_private(tmp_path):
    digest = lambda b: sha256(b).hexdigest()
    images = {p: "sha256:" + digest(p.encode()) for p in TARGETS}
    lock = {"tag": "v2.7.3", "revision": "b" * 40, "native_sha256": "c" * 64, "images": images}
    speech = {"speech.tar.gz": digest(b"voice-source")}
    ff = {"ffmpeg_7.orig.tar.xz": b"upstream", "ffmpeg_7-1.debian.tar.xz": b"packaging"}
    dsc = "ffmpeg_7-1.dsc"
    ff[dsc] = ("Source: ffmpeg\nVersion: 7:7-1\nChecksums-Sha256:\n" + "".join(
        f" {digest(b)} {len(b)} {n}\n" for n, b in ff.items())).encode()
    dirs = []
    for profile, arches in TARGETS.items():
        for arch in arches:
            d = tmp_path / f"{profile}-{arch}"
            dirs.append(d)
            (d / "ffmpeg").mkdir(parents=True)
            (d / "speech").mkdir()
            (d / "speech/speech.tar.gz").write_bytes(b"voice-source")
            (d / "speech/private.txt").write_text("PRIVATE-HOST-NEVER-EXPORT")
            for n, b in ff.items():
                (d / "ffmpeg" / n).write_bytes(b)
            (d / "receipt.json").write_text(json.dumps({
                "scope": "component-review-only", "profile": profile, "arch": arch, "revision": lock["revision"],
                "version": "2.7.3", "digest": images[profile], "set_sha256": digest(canonical(lock)),
                "manifest": "sha256:" + digest(("manifest" + d.name).encode()),
                "image_id": "sha256:" + digest(("config" + d.name).encode()), "inventory": {
                    "ffmpeg": {"source_version": "7:7-1"}, "private": "PRIVATE-HOST-NEVER-EXPORT"},
                "layer_ffmpeg_versions": ["7:7-1"], "speech_sources": speech,
                "ffmpeg_sources": {n: digest(b) for n, b in ff.items()}}))

    def generate(n):
        p = tmp_path / n
        bundle(lock, tmp_path, p, speech=speech)
        return p

    p = generate("one.zip")
    assert p.read_bytes() == generate("two.zip").read_bytes()
    assert b"PRIVATE-HOST-NEVER-EXPORT" not in p.read_bytes()
    with ZipFile(p) as z:
        assert len(z.namelist()) == len(ff) + len(speech) + 2
        assert len(json.loads(z.read("index.json"))["targets"]) == 4
    with pytest.raises(ValueError, match="overwrite"):
        generate("one.zip")
    (dirs[-1] / "speech/speech.tar.gz").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed source"):
        generate("bad.zip")
    assert not (tmp_path / "bad.zip").exists()
    (dirs[-1] / "speech/speech.tar.gz").write_bytes(b"voice-source")
    rp = dirs[-1] / "receipt.json"
    r = json.loads(rp.read_bytes())
    r["scope"] = "unbound-inventory-only"
    rp.write_text(json.dumps(r))
    with pytest.raises(ValueError, match="does not match"):
        generate("unbound.zip")
    rp.unlink()
    with pytest.raises(FileNotFoundError):
        generate("missing.zip")
