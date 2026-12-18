"""Use tiny real tar layers and distro source manifests, not registry access."""
import gzip
from hashlib import sha256
import io
import tarfile

import pytest

from scripts.image_layers import inspect_layers
from scripts.image_sources import dsc_files, stage_files
from scripts.release_images import canonical


def test_matching_distro_source_requires_full_epoch_patch_and_exact_contents(tmp_path):
    tarballs = {"ffmpeg_5.orig.tar.xz": b"upstream", "ffmpeg_5-1.debian.tar.xz": b"rules"}
    dsc = tmp_path / "ffmpeg_5-1.dsc"
    text = "Source: ffmpeg\nVersion: 7:5-1\nChecksums-Sha256:\n"
    for name, data in tarballs.items():
        (tmp_path / name).write_bytes(data)
        text += f" {sha256(data).hexdigest()} {len(data)} {name}\n"
    dsc.write_bytes(text.encode())
    expected = sha256(text.encode()).hexdigest()
    valid = dsc_files(dsc, expected, "7:5-1")
    stage_files(tmp_path, tmp_path / "good", valid)
    assert {p.name for p in (tmp_path / "good").iterdir()} == {*tarballs, dsc.name}
    with pytest.raises(ValueError, match="version"):
        dsc_files(dsc, expected, "5-1")
    with pytest.raises(ValueError, match="Untrusted"):
        dsc_files(dsc, "0" * 64, "7:5-1")
    (tmp_path / "ffmpeg_5-1.debian.tar.xz").write_bytes(b"edits")
    with pytest.raises(ValueError, match="checksum"):
        stage_files(tmp_path, tmp_path / "bad", valid)


def test_missing_or_changed_attribution_fails_before_source_approval():
    from scripts.stage_image_sources import ROOT, check_notices, notice_files

    notices = {name: sha256(path.read_bytes()).hexdigest() for name, path in notice_files(ROOT).items()}
    notices["/app/licenses/MOSS-TTS-Nano-LICENSE"] = "0" * 64
    probe = {"notice_sha256": notices}
    with pytest.raises(ValueError, match="OpenMOSS"):
        check_notices(probe)
    for name in ("/opt/ZipVoice/NOTICE", "/opt/ZipVoice/LICENSE.tacotron",
                 "/opt/angevoice/native-licenses/ming-omni/adapter/NOTICE"):
        original = notices.pop(name)
        with pytest.raises(ValueError, match="Missing or changed notice"):
            check_notices(probe)
        notices[name] = original


def _layer(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for path, payload in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return stream.getvalue()


def test_oci_index_binds_platform_config_layers_and_exposes_superseded_ffmpeg(tmp_path):
    def blob(data):
        digest = sha256(data).hexdigest()
        (tmp_path / digest).write_bytes(data)
        return {"digest": "sha256:" + digest, "size": len(data)}

    def scan(*layers):
        config = blob(canonical({"os": "linux", "architecture": "amd64",
                                 "rootfs": {"diff_ids": ["sha256:" + sha256(b).hexdigest() for b in layers]}}))
        child = blob(canonical({"config": config, "layers": [blob(gzip.compress(b)) for b in layers]}))
        child["platform"] = {"os": "linux", "architecture": "amd64"}
        index = blob(canonical({"manifests": [child]}))
        return inspect_layers(tmp_path, index["digest"], "amd64", config["digest"])

    status = "var/lib/dpkg/status"
    text = b"Package: ffmpeg\nStatus: install ok installed\nVersion: 7:5-"
    base = _layer({status: text + b"1\n"})
    top = _layer({status: text + b"2\n", "site-packages/transformers/models/encodec/__init__.py": b""})
    assert scan(base, top)["layer_ffmpeg_versions"] == ["7:5-1", "7:5-2"]
    for hidden in ("encodec-0.1.1.dist-info/licenses/LICENSE", "piper_phonemize_cpp.so", "misaki/vi.py"):
        older = _layer({"usr/lib/python3/site-packages/" + hidden: b"disallowed"})
        with pytest.raises(ValueError, match="Excluded package present in layer"):
            scan(older, top)
