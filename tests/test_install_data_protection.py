"""Exercise the installer with local repositories and a stub Docker command."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("git") or not shutil.which("bash"),
    reason="Installer tests require Bash and Git on POSIX",
)
ROOT = Path(__file__).resolve().parents[1]


def git(folder, *args):
    return subprocess.run(
        ["git", "-C", str(folder), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def installation(tmp_path):
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-b", "main")
    git(upstream, "config", "user.name", "Installer Test")
    git(upstream, "config", "user.email", "installer-test@example.invalid")
    shutil.copy(ROOT / ".gitignore", upstream)
    (upstream / "docker/cpu").mkdir(parents=True)
    (upstream / "docker/cpu/docker-compose.yml").write_text("services: {}\n")
    (upstream / "docker/angevoice.env").write_text("VALUE=upstream\n")
    (upstream / "scripts").mkdir()
    shutil.copytree(ROOT / "scripts/install", upstream / "scripts/install")
    (upstream / "scripts/install/lib/network.sh").write_text("check_network() { :; }\n")
    # Any delegation to a previously installed script is visible to the test.
    (upstream / "scripts/install.sh").write_text("exit 99\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-m", "Initial checkout")

    installed = tmp_path / "installed"
    git(tmp_path, "clone", str(upstream), str(installed))
    (installed / "credentials").mkdir()
    (installed / "credentials/test-marker").write_text("persistent fixture\n")
    raw_installer = tmp_path / "install.sh"
    source = (ROOT / "scripts/install.sh").read_text(encoding="utf-8")
    source = source.replace('FALLBACK_INSTALL_DIR="/opt/angevoice"', f"FALLBACK_INSTALL_DIR={shlex.quote(str(installed))}")
    raw_installer.write_text(source, encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        '#!/usr/bin/env bash\n'
        '[[ "$*" == "compose version" || "$1" == ps ]] && exit 0\n'
        '[[ "$*" != "compose up --help" ]] || { echo --wait-timeout; exit 0; }\n'
        'echo "unexpected Docker mutation" >&2\n'
        'exit 80\n'
    )
    docker.chmod(0o755)
    return upstream, installed, raw_installer, {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def run_installer(raw_installer, env, *args):
    return subprocess.run(
        ["bash", str(raw_installer), *args], cwd=raw_installer.parent, env=env,
        capture_output=True, text=True, timeout=30,
    )


def test_remote_status_leaves_existing_checkout_and_data_untouched(installation):
    upstream, installed, installer, env = installation
    head = git(installed, "rev-parse", "HEAD")
    config = installed / "docker/angevoice.env"
    config.write_text("VALUE=local\n")
    git(installed, "add", "docker/angevoice.env")
    (upstream / "release-marker").write_text("new release\n")
    git(upstream, "add", "release-marker")
    git(upstream, "commit", "-m", "Advance upstream")
    result = run_installer(installer, env, "--status")
    assert result.returncode == 0, result.stdout + result.stderr
    assert git(installed, "rev-parse", "HEAD", "@{upstream}").splitlines() == [head, head]
    assert git(installed, "show", ":docker/angevoice.env") == "VALUE=local"
    assert config.read_text() == "VALUE=local\n"
    assert (installed / "credentials/test-marker").read_text() == "persistent fixture\n"


@pytest.mark.parametrize("conflict", [False, True])
def test_update_preserves_local_files_when_fast_forwarding_or_stops_on_conflict(installation, conflict):
    upstream, installed, installer, env = installation
    head = git(installed, "rev-parse", "HEAD")
    (installed / ".env").write_text("VALUE=local\n")
    incoming = ".env" if conflict else "release-marker"
    (upstream / incoming).write_text("VALUE=upstream\n")
    git(upstream, "add", "-f", incoming)
    git(upstream, "commit", "-m", "Advance upstream")
    result = run_installer(installer, env, "--reinstall", "--yes", "--profile", "cpu")
    if conflict:
        assert result.returncode == 1, result.stdout + result.stderr
        assert "无法快速前进更新" in result.stderr
        assert git(installed, "rev-parse", "HEAD") == head
    else:
        # The stub stops the installer at Compose before it writes a host shortcut.
        assert result.returncode == 80, result.stdout + result.stderr
        assert git(installed, "rev-parse", "HEAD") == git(upstream, "rev-parse", "HEAD")
        assert (installed / incoming).read_text() == "VALUE=upstream\n"
    assert (installed / ".env").read_text() == "VALUE=local\n"
    assert (installed / "credentials/test-marker").read_text() == "persistent fixture\n"


@pytest.mark.skipif(not shutil.which("flock"), reason="Profile switching requires flock")
@pytest.mark.parametrize(
    "scenario, expected_mutations",
    [
        ("success", ["pull", "stop cpu-id", "up"]),
        ("unhealthy", ["pull", "stop cpu-id", "up", "stop candidate", "start cpu-id"]),
        ("stop-failed", ["pull", "stop cpu-id", "start cpu-id"]),
        ("cleanup-failed", ["pull", "stop cpu-id", "up", "stop candidate"]),
        ("image-failed", ["pull", "build"]),
        ("same-profile-unhealthy", ["pull", "up", "restore same image"]),
        ("foreign-target", []),
        ("locked", []),
    ],
)
def test_profile_switch_only_stops_owned_containers_and_rolls_back(tmp_path, scenario, expected_mutations):
    for profile in ("cpu", "gpu", "legacy-gpu"):
        (tmp_path / "docker" / profile).mkdir(parents=True)
    operations = tmp_path / "docker-operations"
    env = {**os.environ, "INSTALL_DIR": str(tmp_path), "SCENARIO": scenario, "OPERATIONS": str(operations)}
    script = r'''
        set -euo pipefail
        source "$1/scripts/install/lib/common.sh"
        source "$1/scripts/install/lib/docker.sh"
        DOCKERHUB_OK=yes
        REGISTRY_MIRRORS=""
        record() { printf '%s\n' "$*" >> "$OPERATIONS"; }
        docker() {
          case "$*" in
            'ps -a '*)
              if [[ "$SCENARIO" == same-profile-unhealthy ]]; then
                printf '%s\n' 'owned-legacy-id angevoice-legacy-gpu'
              else
                printf '%s\n' 'cpu-id angevoice-cpu' 'gpu-id angevoice-gpu'
              fi
              if [[ "$SCENARIO" == foreign-target ]]; then
                printf '%s\n' 'legacy-id angevoice-legacy-gpu'
              fi
              ;;
            'inspect --type container --format {{.Image}} owned-legacy-id') printf 'sha256:%064d\n' 1 ;;
            'inspect '*owned-legacy-id) printf 'true|%s/docker/legacy-gpu\n' "$INSTALL_DIR" ;;
            'inspect '*cpu-id) printf 'true|%s/docker/cpu\n' "$INSTALL_DIR" ;;
            'inspect '*gpu-id|'inspect '*legacy-id) printf 'true|/other-install\n' ;;
            'compose pull') record pull; [[ "$SCENARIO" != image-failed ]] ;;
            'compose build') record build; return 1 ;;
            'compose up --help') printf '%s\n' '--wait-timeout' ;;
            'stop cpu-id') record "$@"; [[ "$SCENARIO" != stop-failed ]] ;;
            'compose up -d --no-build --pull never --wait --wait-timeout 600')
              record up; [[ "$SCENARIO" == success ]]
              ;;
            'compose stop angevoice-legacy-gpu') record 'stop candidate'; [[ "$SCENARIO" != cleanup-failed ]] ;;
            'compose -f docker-compose.yml -f '*)
              grep -F "image: \"$(printf 'sha256:%064d' 1)\"" "$5" >/dev/null || return 81
              record 'restore same image'
              ;;
            'start cpu-id') record "$@" ;;
            *) printf 'Unexpected Docker command: %s\n' "$*" >&2; return 80 ;;
          esac
        }
        if [[ "$SCENARIO" == locked ]]; then
          exec 7<"$INSTALL_DIR"
          flock -n 7
        fi
        run_compose legacy-gpu
    '''
    result = subprocess.run(
        ["bash", "-c", script, "profile-switch-test", str(ROOT)],
        env=env, capture_output=True, text=True, timeout=20,
    )
    assert (result.returncode == 0) is (scenario == "success"), result.stdout + result.stderr
    assert "Unexpected Docker command" not in result.stderr
    assert (operations.read_text().splitlines() if operations.exists() else []) == expected_mutations
