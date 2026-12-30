"""Exercise the actual ZIP and nested, unsigned fnOS payload without starting services."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_source_release_zip import _PUBLIC_TEMPLATES, version

PROFILES = ("cpu", "gpu", "legacy-gpu")
CATALOG = "kokoro,moss,zipvoice,cosyvoice3,ming-omni"


def check_config(path, profile, tag, state=None, *, images=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "wizard_", "TRIM_"))}
    if state:
        env.update(TRIM_PKGVAR=str(state), COMPOSE_PROFILES=profile)
        # Docker Desktop may invoke the Windows Compose CLI from WSL.
        if "WSL_DISTRO_NAME" in env:
            env["WSLENV"] = "TRIM_PKGVAR:COMPOSE_PROFILES"
    raw = subprocess.check_output(
        ["docker", "compose", "-f", path.name, "config", "--no-path-resolution", "--format", "json"],
        cwd=path.parent, env=env,
    )
    services = json.loads(raw)["services"]
    name = "angevoice-" + profile
    if set(services) != {name}:
        raise ValueError(f"{profile}: wrong service selection")
    service = services[name]
    expected = f"maxblack777/{name}:{tag}" + ("@" + images[profile] if images else "")
    if service["image"] != expected or "build" in service:
        raise ValueError(f"{profile}: unpinned image or developer build")
    if service.get("restart") != "unless-stopped":
        raise ValueError(f"{profile}: wrong supervisor restart policy")
    base = state if state else Path("../..")
    folders = ("models", "prompts", "outputs", "credentials", "config", "logs")
    expected_mounts = {f"/app/{folder}": base / folder for folder in folders}
    mounts = service["volumes"]
    actual = {m["target"]: Path(m["source"]) for m in mounts if m["type"] == "bind" and not m.get("read_only")}
    if state:
        if service.get("network_mode") != "bridge" or service.get("networks"):
            raise ValueError(f"{profile}: fnOS must use the built-in bridge")
        boot = [m for m in mounts if m["target"] == "/fnos-bootstrap.py"]
        if (len(boot) != 1 or not boot[0].get("read_only") or boot[0]["type"] != "bind"
                or Path(boot[0]["source"]) != Path("fnos_bootstrap.py")
                or not (path.parent / "fnos_bootstrap.py").is_file()):
            raise ValueError(f"{profile}: missing read-only fnOS bootstrap")
    if len(mounts) != len(expected_mounts) + int(bool(state)) or actual != expected_mounts:
        raise ValueError(f"{profile}: incorrect persistent data bindings")
    settings = service["environment"]
    if settings.get("ANGEVOICE_ENABLED_MODELS") != CATALOG or settings.get("ANGEVOICE_DEPLOYMENT_PROFILE") != profile:
        raise ValueError(f"{profile}: wrong deployment profile or model list")
    device = "cpu" if profile == "cpu" else "cuda"
    for key in ("KOKORO_DEVICE", "MOSS_EXECUTION_PROVIDER", "ZIPVOICE_EXECUTION_PROVIDER"):
        if settings.get(key) != device:
            raise ValueError(f"{profile}: expected {key}={device}")
    if settings.get("ANGEVOICE_CPU_LIMIT_PERCENT") != "80":
        raise ValueError(f"{profile}: unexpected default CPU target")
    if settings.get("KOKORO_REQUEST_TIMEOUT_SECONDS", "0") != "0":
        raise ValueError(f"{profile}: unexpected default synthesis deadline")
    print("Verified", "FPK" if state else "ZIP", profile, service["image"], flush=True)


def verify_zip(path: Path, lock_path=None):
    with TemporaryDirectory() as tmp:
        with ZipFile(path) as archive:
            members = [PurePosixPath(item) for item in archive.namelist()]
            if not members or any(name.is_absolute() or ".." in name.parts for name in members):
                raise ValueError("Unsafe ZIP paths")
            roots = {m.parts[0] for m in members}
            if len(roots) != 1 or len(set(members)) != len(members):
                raise ValueError("Wrong archive root or duplicate file")
            archive.extractall(tmp)
        root = Path(tmp) / roots.pop()
        for name in _PUBLIC_TEMPLATES:
            if not (root / name).is_file():
                raise ValueError(f"Missing public template {name}")
        tag = "v" + version(root)
        images = None
        if lock_path:
            from release_images import validate_lock
            images = validate_lock(json.loads(lock_path.read_bytes()), tag)
        for profile in PROFILES:
            check_config(root / f"docker/{profile}/docker-compose.yml", profile, tag, images=images)

        fpk = Path(tmp) / "preflight.fpk"
        subprocess.run(["bash", "scripts/build_fnos_release.sh", str(fpk)], cwd=root,
                       env={**os.environ, "GITHUB_REF_NAME": tag}, check=True)
        payload = Path(tmp) / "payload"
        payload.mkdir()
        with tarfile.open(fpk) as bundle:
            app = bundle.extractfile("./app.tgz").read()
            with tarfile.open(fileobj=io.BytesIO(app)) as inner:
                for name in ("angevoice.env", "docker-compose.yaml", "fnos_bootstrap.py"):
                    (payload / name).write_bytes(inner.extractfile("./docker/" + name).read())
        for profile in PROFILES:
            check_config(payload / "docker-compose.yaml", profile, tag, Path(tmp) / "state", images=images)


if __name__ == "__main__":
    verify_zip(*map(Path, sys.argv[1:]))
