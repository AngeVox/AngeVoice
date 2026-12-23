"""Stage a private FFmpeg + speech-source review, never publish or approve an image."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

if __package__:
    from .build_source_release_zip import version
    from .image_layers import inspect_layers
    from .image_sources import dsc_files, stage_files, voice_files
    from .release_audio import check_native_provenance
    from .release_images import DIGEST, TARGETS, canonical, require, validate_lock
else:
    from build_source_release_zip import version
    from image_layers import inspect_layers
    from image_sources import dsc_files, stage_files, voice_files
    from release_audio import check_native_provenance
    from release_images import DIGEST, TARGETS, canonical, require, validate_lock

ROOT = Path(__file__).resolve().parents[1]


def local_image(image_id, profile):
    require(re.fullmatch(DIGEST, image_id), "Use an immutable full Docker image ID")
    fmt = ('{{.Id}}|{{.Os}}|{{.Architecture}}|{{index .Config.Labels "org.opencontainers.image.revision"}}|'
           '{{index .Config.Labels "org.opencontainers.image.version"}}')
    result = subprocess.check_output(["docker", "image", "inspect", "--format", fmt, image_id],
                                     text=True, timeout=30)
    identity, os_name, arch, revision, label = result.strip().split("|")
    require(identity == image_id and os_name == "linux" and arch in TARGETS[profile], "Wrong local image")
    return {"profile": profile, "image_id": image_id, "arch": arch, "revision": revision, "version": label}


def probe_image(image_id):
    return json.loads(subprocess.check_output([
        "docker", "run", "--rm", "--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--user=65534:65534", "--env=NVIDIA_VISIBLE_DEVICES=void",
        "--cpus=1", "--memory=384m", "--pids-limit=64", "--entrypoint=/usr/bin/nice", "-i", image_id,
        "-n", "15", "python3", "-IB", "-",
    ], input=Path(__file__).with_name("docker_license_probe.py").read_bytes(), timeout=150))


def notice_files(root):
    """Map the packaged attribution files to their checked-in originals."""
    expected = {"/app/" + name: root / name for name in (
        "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "ACKNOWLEDGEMENTS.md",
        "licenses/runtime/espeak-ng-COPYING", "licenses/runtime/espeakng-loader-MIT",
    )}
    expected.update({"/opt/ZipVoice/" + name: root / "vendor/ZipVoice" / name
                     for name in ("LICENSE", "LICENSE.tacotron", "NOTICE")})
    native = root / "licenses/native"
    expected.update({"/opt/angevoice/native-licenses/" + p.relative_to(native).as_posix(): p
                     for p in native.rglob("*") if p.is_file()})
    require((native / "NOTICE").is_file(), "Missing native notice directory")
    return expected


def check_notices(probe, root=ROOT):
    notices = probe["notice_sha256"]
    for path, source in notice_files(root).items():
        require(notices.get(path) == sha256(source.read_bytes()).hexdigest(), f"Missing or changed notice: {path}")
    # LICENSE at the pinned OpenMOSS b09d196 revision.
    require(notices.get("/app/licenses/MOSS-TTS-Nano-LICENSE") ==
            "1dc6904a1959e039b44569c6a726a611f75287051284de1b6cc0dc7712b14d11",
            "Missing or changed OpenMOSS license")
    model = probe["components"]["en-core-web-sm"]
    pin = (root / "requirements/english-model.lock").read_text(encoding="utf-8").strip()
    require(pin.endswith("--hash=sha256:" + str(model["archive_sha256"])), "Unexpected English model archive")
    english_notices = {
        "LICENSE": "3933c176979b68bc6d0bcc902c7d6c130f1d127f476f17ba5cdba8d99cfd0012",
        "LICENSES_SOURCES": "20d9dfacd215112251f15341edd1a47b1f98bf393a212f10f194ffdc7ee98a90",
    }
    for name, digest in english_notices.items():
        hashes = {h for path, h in model["file_sha256"].items() if Path(path).name == name}
        require(hashes == {digest}, f"Missing or changed English model {name}")


def check_components(info, lock, probe):
    profile, arch = info["profile"], info["arch"]
    check_native_provenance(probe["native"], lock["native_sha256"], profile, arch)
    ffmpeg = probe["ffmpeg"]
    require("--enable-nonfree" not in ffmpeg["build"] and "/usr/bin/ffmpeg" in ffmpeg["binary_sha256"],
            "Review FFmpeg build")
    require(info["layer_ffmpeg_versions"] == [ffmpeg["source_version"]],
            "Missing or superseded FFmpeg source in OCI layers")
    check_notices(probe)
    if profile != "cpu":
        require(any(p.startswith(("/NGC-", "/NVIDIA-")) for p in probe["notice_sha256"]),
                "NVIDIA container license not found; inspect actual base image terms")
    require(probe["private_piper"] and "piper-phonemize" not in probe["python"],
            "Require a verified fixed-source Piper runtime, not a prebuilt wheel")
    vocos = probe["components"]["vocos"]
    require(not probe["encodec_module"] and "encodec" not in probe["python"] and not vocos["requires_encodec"],
            "EnCodec still present or required")
    # Hash installed modules and notices, not host-dependent wheel compression or RECORD entries.
    mel = {n: h for n, h in vocos["file_sha256"].items()
           if n.endswith(".py") or Path(n).name in {"LICENSE", "NOTICE", "METADATA"}}
    require(sha256(canonical(mel)).hexdigest() == "7024473672e85fa08e5ddfd43d3c9281217be9e8ee8e7b1ef4dac963cb0597d8",
            "Vocos differs from the reviewed Mel-only code, metadata or notices")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--profile", choices=TARGETS, required=True)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit-only", action="store_true", help="Unbound inventory; not a candidate check")
    mode.add_argument("--lock", type=Path, help="Reviewed release-images.json")
    parser.add_argument("--blobs", type=Path, help="Local OCI blobs/sha256 directory, including the registry index")
    parser.add_argument("--dsc", type=Path, help="Exact distributor FFmpeg .dsc beside its payloads")
    parser.add_argument("--dsc-sha256", help="SHA-256 from authenticated Sources, not calculated from the download")
    parser.add_argument("--speech-sources", type=Path, help="Input directory matching image_voice_sources.json")
    args = parser.parse_args()
    if bool(args.dsc) != bool(args.dsc_sha256) or args.lock and not all((args.blobs, args.dsc, args.speech_sources)):
        parser.error("Pair --dsc and --dsc-sha256; --lock also requires --blobs, --dsc and --speech-sources")
    out = args.out.resolve()
    require(not out.exists() and not out.is_relative_to(ROOT), "Use a new output directory outside the checkout")
    info = local_image(args.image_id, args.profile)
    info["scope"] = "unbound-inventory-only" if args.audit_only else "component-review-only"
    if args.lock:
        lock = json.loads(args.lock.read_bytes())
        images = validate_lock(lock, "v" + version(ROOT))
        require(info["revision"] == lock["revision"] and info["version"] == version(ROOT), "Wrong image labels")
        info.update(set_sha256=sha256(canonical(lock)).hexdigest(), digest=images[args.profile])
        info.update(inspect_layers(args.blobs, info["digest"], info["arch"], args.image_id))
    probe = probe_image(args.image_id)
    require(probe["arch"] == info["arch"], "Wrong package architecture")
    if args.lock:
        check_components(info, lock, probe)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "review"
        stage.mkdir()
        if args.dsc:
            info["ffmpeg_sources"] = dsc_files(args.dsc, args.dsc_sha256, probe["ffmpeg"]["source_version"])
            stage_files(args.dsc.parent, stage / "ffmpeg", info["ffmpeg_sources"])
        if args.speech_sources:
            info["speech_sources"] = voice_files(probe)
            stage_files(args.speech_sources, stage / "speech", info["speech_sources"])
        (stage / "receipt.json").write_bytes(canonical({**info, "inventory": probe}))
        stage.rename(out)
    print(info["scope"], info["arch"], "ffmpeg", probe["ffmpeg"]["source_version"], "NOT release approval")


if __name__ == "__main__":
    main()
