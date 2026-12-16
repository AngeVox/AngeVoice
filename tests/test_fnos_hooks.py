"""Black-box fnOS hook checks with disposable settings and an isolated Docker status fixture."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest


PACKAGE = Path(__file__).resolve().parents[1] / "packaging/fnos/AngeVoice"
pytestmark = pytest.mark.skipif(os.name != "posix" or not shutil.which("bash"), reason="fnOS hooks use Bash")


@pytest.mark.parametrize("action", ["install", "config", "upgrade"])
def test_wizard_and_hook_reject_invalid_values_before_cleanup(tmp_path, action):
    root = tmp_path / "state"
    root.mkdir()
    legacy = root / "docker-compose.yaml"
    legacy.write_text("preserve until verified")
    (tmp_path / "ss").write_text("#!/bin/sh\nexit 0\n")
    (tmp_path / "ss").chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "TRIM_PKGVAR": str(root)}
    args = ["bash", PACKAGE / "cmd" / (action + "_callback")]
    wizard = json.loads((PACKAGE / "wizard" / action).read_text(encoding="utf-8"))
    port = next(v for step in wizard for v in step["items"] if v["field"] == "wizard_http_port")
    pattern = next(rule["pattern"] for rule in port["rules"] if "pattern" in rule)
    for invalid in ("", "08080", "-1", "99", "1023", "65536", "90000", "1234x"):
        assert not re.fullmatch(pattern, invalid)
        assert subprocess.run(args, env={**env, "wizard_http_port": invalid}).returncode != 0
        assert legacy.read_text() == "preserve until verified"
    for key in ("wizard_model_source", "COMPOSE_PROFILES", "wizard_enabled_models", "wizard_ffmpeg_enabled"):
        assert subprocess.run(args, env={**env, key: "unknown"}).returncode != 0
        assert legacy.read_text() == "preserve until verified"
    for valid in ("1024", "8101", "65535"):
        assert re.fullmatch(pattern, valid)
        subprocess.run(args, env={**env, "wizard_http_port": valid}, check=True)
    assert legacy.exists() == (action == "config")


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
