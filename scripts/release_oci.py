"""Offline OCI identity for a read-only QA container started by full config ID."""
from __future__ import annotations

from hashlib import sha256
import json
import re
import subprocess

if __package__:
    from .release_images import DIGEST, TARGETS, require
else:
    from release_images import DIGEST, TARGETS, require


def _read(blobs, descriptor):
    digest = descriptor["digest"]
    require(re.fullmatch(DIGEST, digest), "Invalid OCI digest")
    path = blobs / digest[7:]
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 16 * 1024**2,
            "Missing, linked or oversized OCI metadata")
    raw = path.read_bytes()
    require("sha256:" + sha256(raw).hexdigest() == digest and len(raw) == descriptor.get("size", len(raw)),
            "OCI metadata digest or size mismatch")
    return json.loads(raw)


def _platform(index, profile, arch):
    require(index["schemaVersion"] == 2 and index["mediaType"] == "application/vnd.oci.image.index.v1+json",
            "Expected the final OCI index")
    platforms = {}
    for item in index["manifests"]:
        require(item["mediaType"] == "application/vnd.oci.image.manifest.v1+json"
                and re.fullmatch(DIGEST, item["digest"]) and item["size"] > 0, "Invalid platform descriptor")
        platform = item["platform"]
        if item.get("annotations", {}).get("vnd.docker.reference.type") == "attestation-manifest":
            require(platform["os"] == platform["architecture"] == "unknown", "Invalid attestation platform")
            continue
        name = platform["architecture"]
        require(platform["os"] == "linux" and name not in platforms, "Wrong or ambiguous OCI platform")
        platforms[name] = item
    require(set(platforms) == set(TARGETS[profile]), "Incomplete OCI platform matrix")
    return platforms[arch]


def _check_run(cid, config, profile):
    # Compare fixed values inside Docker. Never read the QA key or dump container environment.
    base = config["Env"]
    options = [
        "ANGEVOICE_RUN_MODE=" + profile, "ANGEVOICE_DEPLOYMENT_PROFILE=" + profile,
        "ANGEVOICE_MODEL_SOURCE=offline", "ANGEVOICE_STARTUP_PRELOAD_ENABLED=false",
        "ANGEVOICE_UPDATE_CHECK_ENABLED=false", "KOKORO_ADMIN_ENABLED=false", "KOKORO_CACHE_ENABLED=false",
        "MING_OMNI_STREAMING_ENABLED=true", "HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1",
        "MOSS_AUTO_FALLBACK_CPU=false", "ZIPVOICE_AUTO_FALLBACK_CPU=false", "ZIPVOICE_DOWNLOAD_ENABLED=false",
    ]
    # Match the deployed worker topology. In-process renders lack worker receipts.
    options.extend((
        "KOKORO_PROCESS_ISOLATION_ENABLED=true", "ZIPVOICE_PROCESS_ISOLATION_ENABLED=true",
        "MOSS_PROCESS_ISOLATION_ENABLED=true", "MOSS_PROCESS_ISOLATION_PROVIDERS=cpu,cuda",
    ))
    if profile in ("gpu", "legacy-gpu"):
        options.extend((
            "KOKORO_DEVICE=cuda", "MOSS_EXECUTION_PROVIDER=cuda", "MOSS_CUDA_ENABLED=true",
            "ZIPVOICE_EXECUTION_PROVIDER=cuda", "ZIPVOICE_CUDA_ENABLED=true",
        ))
    expected = " ".join(map(json.dumps, base))
    allowed = " ".join(map(json.dumps, options))
    fmt = (
        '{{if or (ne .Path "/entrypoint.sh") .Args (ne .Config.WorkingDir "/app") '
        '(ne .Config.User ' + json.dumps(config.get("User", "")) + ') '
        '(not .HostConfig.ReadonlyRootfs) .HostConfig.Privileged .HostConfig.CapAdd '
        '.HostConfig.VolumesFrom .HostConfig.Devices}}bad{{end}}'
        '{{range $p, $_ := .HostConfig.Tmpfs}}{{if ne $p "/tmp"}}bad{{end}}{{end}}'
        '{{range .Config.Env}}{{if eq . ' + expected + '}}{{print "I"}}'
        '{{else if not (or (eq . ' + allowed + ') (eq (index (split . "=") 0) "KOKORO_API_KEY"))}}bad{{end}}{{end}}'
    )
    flags = subprocess.check_output(["docker", "inspect", "--type", "container", "--format", fmt, cid], text=True)
    require(flags.strip() == "I" * len(base), "Unapproved OCI command, filesystem or environment override")
    subprocess.run(["docker", "exec", cid, "test", "!", "-e", "/app/config/runtime-config.json"], check=True)


def bind_oci(blobs, lock, profile, arch, image, cid):
    index = _read(blobs, {"digest": lock["images"][profile]})
    child = _platform(index, profile, arch)
    manifest = _read(blobs, child)
    require(manifest["schemaVersion"] == 2 and manifest["config"]["digest"] == image
            and manifest["config"]["size"] > 0,
            "Loaded image differs from the pinned OCI child")
    config = _read(blobs, manifest["config"])
    labels = config["config"]["Labels"]
    require(config["os"] == "linux" and config["architecture"] == arch
            and labels["org.opencontainers.image.revision"] == lock["revision"]
            and labels["org.opencontainers.image.version"] == lock["tag"][1:], "Wrong OCI build or platform")
    # Docker records the uncompressed layer hashes. The separate source audit checks compressed archives.
    layers = json.loads(subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{json .RootFS.Layers}}", image]))
    require(layers and layers == config["rootfs"]["diff_ids"] and len(layers) == len(manifest["layers"]),
            "Wrong loaded root filesystem")
    _check_run(cid, config["config"], profile)
    return {"manifest": child["digest"], "config": image}
