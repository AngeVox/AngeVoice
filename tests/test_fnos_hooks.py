"""Black-box fnOS hook checks with disposable settings and an isolated Docker status fixture."""
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess

import pytest


PACKAGE = Path(__file__).resolve().parents[1] / "packaging/fnos/AngeVoice"
pytestmark = pytest.mark.skipif(os.name != "posix" or not shutil.which("bash"), reason="fnOS hooks use Bash")


@pytest.mark.parametrize("action", ["install", "config", "upgrade"])
def test_wizard_preserves_prior_routing_files_and_rejects_invalid_values(tmp_path, action):
    root = tmp_path / "state"
    root.mkdir()
    previous = ["docker-compose.yaml", "docker-compose.yml", "docker/.env", "app/docker/.env", "cmd/_mode_env.sh"]
    for name in previous:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("preserve original settings: " + name)
    def assert_preserved():
        for name in previous:
            assert (root / name).read_text() == "preserve original settings: " + name
    (tmp_path / "ss").write_text("#!/bin/sh\nexit 0\n")
    (tmp_path / "ss").chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "TRIM_PKGVAR": str(root), "wizard_admin_password": "Fixture-Only123"}
    args = ["bash", PACKAGE / "cmd" / (action + "_callback")]
    wizard = json.loads((PACKAGE / "wizard" / action).read_text(encoding="utf-8"))
    port = next(v for step in wizard for v in step["items"] if v["field"] == "wizard_http_port")
    pattern = next(rule["pattern"] for rule in port["rules"] if "pattern" in rule)
    for invalid in ("", "08080", "-1", "99", "1023", "65536", "90000", "1234x"):
        assert not re.fullmatch(pattern, invalid)
        assert subprocess.run(args, env={**env, "wizard_http_port": invalid}).returncode != 0
        assert_preserved()
    for key in ("wizard_model_source", "COMPOSE_PROFILES", "wizard_enabled_models", "wizard_ffmpeg_enabled"):
        assert subprocess.run(args, env={**env, key: "unknown"}).returncode != 0
        assert_preserved()
    for valid in ("1024", "8101", "65535"):
        assert re.fullmatch(pattern, valid)
        subprocess.run(args, env={**env, "wizard_http_port": valid}, check=True)
    assert_preserved()


def test_status_requires_selected_profile_and_its_own_config(tmp_path):
    (tmp_path / "config").mkdir()
    other = tmp_path / "other"
    other.mkdir()
    docker = tmp_path / "docker"
    docker.write_text("""#!/usr/bin/env bash
case "${!#}" in
  angevoice-cpu) echo "true|angevoice-cpu|$TRIM_PKGVAR/config" ;;
  angevoice-gpu) echo "$RUNNING|angevoice-gpu|$MOUNT" ;;
  *) exit 1 ;;
esac
""")
    docker.chmod(0o755)
    for profile, running, mount, expected in [
        ("gpu", "true", tmp_path / "config", 0), ("gpu", "false", tmp_path / "config", 3),
        ("gpu", "true", other, 3), ("legacy-gpu", "true", other, 3), ("invalid", "true", other, 3),
    ]:
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "COMPOSE_PROFILES": profile,
               "TRIM_PKGVAR": str(tmp_path), "RUNNING": running, "MOUNT": str(mount)}
        assert subprocess.run(["bash", PACKAGE / "cmd/main", "status"], env=env).returncode == expected

@pytest.mark.parametrize("action", ["install", "upgrade", "config"])
def test_arm_profiles_and_credential_preservation(tmp_path, action):
    state = tmp_path / "data"
    state.mkdir()
    snapshots = {"config/runtime-config.json": b'{"saved":true}', "credentials/admin-credentials.json": b"saved-hash",
                 "prompts/voice.wav": b"saved-audio", "credentials/.angevoice-api-key": b"saved-key"}
    for name, contents in snapshots.items():
        path = state / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(contents)
    (tmp_path / "ss").write_text("#!/bin/sh\nexit 0\n")
    (tmp_path / "ss").chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "TRIM_PKGVAR": str(state),
           "TRIM_SYS_ARCH": "aarch64", "TRIM_SYS_LANGUAGE": "en-US", "wizard_admin_password": "Fixture-Only123"}

    def check(ok, **change):
        result = subprocess.run(["bash", PACKAGE / "cmd" / (action + "_callback")],
                                env={**env, **change}, capture_output=True, text=True)
        assert (result.returncode == 0) == ok
        assert (change.get("wizard_admin_password") or "Fixture-Only123") not in result.stdout + result.stderr
        for name, contents in snapshots.items():
            assert (state / name).read_bytes() == contents
        return result.stderr

    for gpu in ("gpu", "legacy-gpu"):
        assert "CPU mode" in check(False, COMPOSE_PROFILES=gpu)
        check(False, COMPOSE_PROFILES=gpu, TRIM_SYS_ARCH="arm64")
        check(True, COMPOSE_PROFILES=gpu, TRIM_SYS_ARCH="x86_64")
    check(True, COMPOSE_PROFILES="cpu")
    # The host checks the file is present; the image validates its full schema.
    check(action != "install", wizard_admin_password="")
    check(action != "install", wizard_admin_password="admin123")
    if action == "install":
        for invalid in ("onlyletters", "a1" * 65, "strong-password", " STRONG-password ", "  admin123  ", " " * 12):
            check(False, wizard_admin_password=invalid)
        check(True, wizard_admin_password="aB$!#12345")

@pytest.mark.skipif(not shutil.which("ss"), reason="requires Linux listening-port inspection")
def test_port_conflict_accepts_only_the_current_installation(tmp_path):
    data = tmp_path / "state"
    (data / "config").mkdir(parents=True)
    other = tmp_path / "other"
    other.mkdir()
    docker = tmp_path / "docker"
    docker.write_text("""#!/usr/bin/env bash
[[ "$1" == version ]] && exit 0
[[ "${!#}" == angevoice-cpu ]] || exit 1
echo "true|angevoice-cpu|$MOUNT|$wizard_http_port "
""")
    docker.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "wizard_admin_password": "Fixture-Only123",
           "TRIM_PKGVAR": str(data), "COMPOSE_PROFILES": "cpu", "TRIM_SYS_LANGUAGE": "en-US"}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        env["wizard_http_port"] = str(listener.getsockname()[1])
        for action in ("install", "config", "upgrade"):
            hook = ["bash", PACKAGE / "cmd" / f"{action}_callback"]
            assert subprocess.run(hook, env={**env, "MOUNT": str(other)}).returncode != 0
            assert (subprocess.run(hook, env={**env, "MOUNT": str(data / "config")}).returncode == 0) == (action != "install")
