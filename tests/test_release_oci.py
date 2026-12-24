"""Offline transport tests: no registry, hardware, credentials or publication."""
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from scripts import release_audio as audio, release_images as release


def test_corrupt_native_files_stop_release_before_synthesis(monkeypatch, tmp_path):
    import subprocess

    monkeypatch.setattr(audio, "inspect_target", lambda *a: ("candidate",))
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        assert cmd[:4] == ["docker", "exec", "-i", "candidate"]
        assert cmd[-2:] == ["legacy-gpu", "v2.7.3"]
        assert kwargs["check"] and kwargs["input"]
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(audio.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        audio.probe({"tag": "v2.7.3"}, "legacy-gpu", "candidate", tmp_path)
    assert len(calls) == 1


def blob(root, value):
    raw = release.canonical(value)
    name = sha256(raw).hexdigest()
    (root / name).write_bytes(raw)
    return {"digest": "sha256:" + name, "size": len(raw)}


@pytest.mark.parametrize("fault", [None, "public", "mutable", "missing-platform", "index", "manifest", "config",
                                   "revision", "native", "mount", "override", "layers", "extra-port"])
def test_identity_before_synthesis(tmp_path, monkeypatch, fault):
    rev, native, layer = "a" * 40, "b" * 64, "sha256:" + "c" * 64
    config = blob(tmp_path, {"os": "linux", "architecture": "amd64", "rootfs": {"diff_ids": [layer]},
                             "config": {"Env": ["PATH=/bin"], "Labels": {"org.opencontainers.image.version": "2.7.3",
                                        "org.opencontainers.image.revision": "x" if fault == "revision" else rev}}})
    child = blob(tmp_path, {"schemaVersion": 2, "config": config, "layers": [{"digest": layer}]})
    child.update(platform={"os": "linux", "architecture": "amd64"},
                 mediaType="application/vnd.oci.image.manifest.v1+json")
    index = blob(tmp_path, {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                            "manifests": [] if fault == "missing-platform" else [child]})
    lock = {"revision": rev, "native_sha256": native, "tag": "v2.7.3", "images": {"gpu": index["digest"]}}
    for key, obj in [("index", index), ("manifest", child), ("config", config)]:
        if key == fault:
            (tmp_path / obj["digest"][7:]).write_bytes(b"{}")
    image = config["digest"]
    ref = "local:latest" if fault == "mutable" else image
    ports = {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8901"}]}
    if fault == "extra-port":
        ports["22/tcp"] = [{"HostIp": "0.0.0.0", "HostPort": "2222"}]

    def docker(cmd, **kwargs):
        if cmd[1] == "exec":
            return json.dumps({"manifest_sha256": native, "variant": "cu118-amd64" if fault == "native" else "cu126-amd64"})
        if "RootFS" in cmd[-2]:
            return json.dumps([] if fault == "layers" else [layer])
        if cmd[1] == "image":
            return f"linux|amd64|{rev}|[]"
        if "ReadonlyRootfs" in cmd[-2]:
            return "bad" if fault == "override" else "I"
        mounts = "/app/src;" if fault == "mount" else "/app/outputs;"
        return f"cid|{image}|start|true|{ref}|{json.dumps(ports)}|{mounts}"

    monkeypatch.setattr(audio.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(audio.subprocess, "check_output", docker)
    monkeypatch.setattr(audio.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    if fault:
        with pytest.raises(ValueError):
            audio.inspect_target(lock, "gpu", "test", None if fault == "public" else tmp_path)
    else:
        target = audio.inspect_target(lock, "gpu", "test", tmp_path)
        assert target[3] == {"manifest": child["digest"], "config": image}


@pytest.mark.parametrize("fault", ["child", "config", "bytes"])
def test_inconsistent_public_copy_blocks_every_tag(monkeypatch, fault):
    raw = b'{"config":{"digest":"sha256:config"}}'
    child = "sha256:" + sha256(raw).hexdigest()
    report = {"profile": "gpu", "arch": "amd64", "oci": {"manifest": child, "config": "sha256:config"}}
    report["oci"].update({"child": {"manifest": "other"}, "config": {"config": "other"}, "bytes": {}}[fault])
    monkeypatch.setattr(release, "repositories", lambda *a: [("gpu", "registry/image", "unused")])
    monkeypatch.setattr(release, "verify_remote", lambda *a: {"amd64": child})
    monkeypatch.setattr(release.subprocess, "check_output", lambda *a, **kw: raw + (b" " if fault == "bytes" else b""))
    monkeypatch.setattr(release.subprocess, "run", lambda *a, **kw: pytest.fail("Unexpected registry operation"))
    with pytest.raises(ValueError, match="Different tested"):
        release.promote({"images": {}, "tag": "v2.7.3"}, "owner", [report])


def test_arm_candidate_config_must_match_slow_profile_before_render(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(audio, "inspect_target",
                        lambda *a: ("cid", "image", "start", {}, "arm64", "http://127.0.0.1:1234"))
    monkeypatch.setattr(audio.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    monkeypatch.setattr(audio, "configured_budgets", lambda cid: dict(
        request_timeout_seconds=0, synthesis_idle_timeout_seconds=600,
        websocket_stream_idle_timeout_seconds=600, engine_process_stream_idle_timeout_seconds=120))
    with pytest.raises(ValueError, match="ARM CPU requires both"):
        audio.probe({"tag": "v2.7.3"}, "cpu", "candidate", tmp_path)
    assert len(calls) == 1 and calls[0][:4] == ["docker", "exec", "-i", "cid"]
    assert not (tmp_path / "evidence.json").exists()
