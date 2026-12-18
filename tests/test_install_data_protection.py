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
        assert "Compose" in result.stderr and "旧服务未停止" in result.stderr
        assert git(installed, "rev-parse", "HEAD") == git(upstream, "rev-parse", "HEAD")
        assert (installed / incoming).read_text() == "VALUE=upstream\n"
    assert (installed / ".env").read_text() == "VALUE=local\n"
    assert (installed / "credentials/test-marker").read_text() == "persistent fixture\n"


@pytest.mark.parametrize("daemon,expected", [
    (None, ""), ({}, ""), ({"proxy": "https://not-a-mirror"}, ""),
    ({"registry-mirrors": ["https://a", "https://b"], "dns": ["1.2.3.4"]}, "https://a https://b"),
])
def test_mirror_detection_under_pipefail(tmp_path, daemon, expected):
    import json

    config = tmp_path / "daemon.json"
    if daemon is not None:
        config.write_text(json.dumps(daemon))
    result = subprocess.run(
        ["bash", "-euc", 'set -o pipefail; source "$1"; _detect_registry_mirrors "$2"; echo "$REGISTRY_MIRRORS"',
         "network", ROOT / "scripts/install/lib/network.sh", config],
        check=True, capture_output=True, text=True,
    )
    assert result.stdout.strip() == expected


def test_admin_env_preserves_literal_credentials_and_unrelated_settings(tmp_path):
    path = tmp_path / "custom.env"
    path.write_text("KEEP=ok\nexport ANGEVOICE_ADMIN_USERNAME=old\nANGEVOICE_ADMIN_PASSWORD=old\n")
    command = 'source "$1"; IFS= read -r value; write_admin_env "$2" qa "$value"'
    subprocess.run(["bash", "-c", command, "_", ROOT / "scripts/install/lib/common.sh", path],
                   input='a|b&c $HOME "test" \\n # space \n', text=True, check=True)
    assert path.read_text().splitlines() == [
        "KEEP=ok", "", "KOKORO_ADMIN_ENABLED=true", 'ANGEVOICE_ADMIN_USERNAME="qa"',
        r'ANGEVOICE_ADMIN_PASSWORD="a|b&c $$HOME \"test\" \\n # space "',
    ]
    assert path.stat().st_mode & 0o077 == 0


# Run the real CLI, including relative --dir, discovery, rollback trap and profile selection.
# Only Docker/network/shortcut destinations are fixtures; mutations are recorded by ID.
FAKE_DOCKER = r"""#!/usr/bin/env bash
set -eu
record() { printf '%s\n' "$*" >> "$OPERATIONS"; }
repo=maxblack777/angevoice-legacy-gpu
image="$(printf 'sha256:%064d' 2)"
case "$*" in
  'compose version') exit 0 ;;
  'ps -a --no-trunc '*)
    echo 'foreign-id angevoice-gpu'
    if [[ "$SCENARIO" == foreign* ]]; then
      echo 'legacy-id angevoice-legacy-gpu'
    elif [[ "$SCENARIO" == same* ]]; then
      if [[ ! -e "$OPERATIONS.up" ]]; then echo 'old-id angevoice-legacy-gpu'; fi
      if [[ "$SCENARIO" == same-inactive ]]; then echo 'cpu-id angevoice-cpu'; fi
    else
      echo 'cpu-id angevoice-cpu'
    fi
    if [[ -e "$OPERATIONS.up" ]]; then echo 'new-id angevoice-legacy-gpu'; fi ;;
  'ps -a --filter id=cpu-id '*) echo 'owned-cpu' ;;
  'inspect --type container --format {{json .}} old-id')
    printf '{"Name":"/angevoice-legacy-gpu","Image":"sha256:%064d","Config":{"Env":["VALUE=old$dollar"]}}\n' 1 ;;
  'inspect '*foreign-id) echo 'true|angevoice-gpu|always|/other-install' ;;
  'inspect '*legacy-id) echo 'true|angevoice-legacy-gpu|always|/other-install' ;;
  'inspect '*cpu-id) echo "true|angevoice-cpu|always|$INSTALLATION/docker/cpu" ;;
  'inspect '*old-id) [[ "$SCENARIO" == same-inactive ]] && running=false || running=true
    echo "$running|angevoice-legacy-gpu|always|$INSTALLATION/docker/legacy-gpu" ;;
  'inspect '*new-id) echo "true|angevoice-legacy-gpu|always|$INSTALLATION/docker/legacy-gpu" ;;
  'compose config --images')
    if [[ "$SCENARIO" == cache ]]; then echo "$repo:v2.7.3@$image"; else echo "$repo:v2.7.3"; fi ;;
  'compose config --format json')
    echo '{"services":{"angevoice-legacy-gpu":{"volumes":[{"target":"/app/src/kokoro_tts/static"},{"target":"/app/config"}]}}}' ;;
  'compose up --help') echo --wait-timeout ;;
  'compose pull') record pull; [[ "$SCENARIO" != image-failed && "$SCENARIO" != cache ]] ;;
  'image inspect '*)
    echo "$image"
    if [[ "$SCENARIO" != image-failed && "$*" == *"RepoDigests"* ]]; then echo "$repo@$image"; fi
    ;;
  'run -i --rm --network none '*) record verify; [[ "$SCENARIO" != missing-libs ]] ;;
  'stop cpu-id'|'stop old-id') record "$*"; [[ "$SCENARIO" != stop-failed ]] ;;
  'stop new-id') record "$*"; [[ "$SCENARIO" != cleanup-failed ]] ;;
  'restart cpu-id'|'start cpu-id'|'update --restart=no new-id'|'update --restart=no cpu-id') record "$*" ;;
  'compose -f docker-compose.yml -f '*)
    grep -F "$repo@$image" "$5" >/dev/null || exit 81
    record up
    touch "$OPERATIONS.up"
    echo changed > "$INSTALLATION/config/runtime-config.json"
    [[ "$SCENARIO" == success || "$SCENARIO" == cache ]] ;;
  'compose --project-directory '*)
    if [[ "$SCENARIO" == same-inactive ]]; then record restore-inactive-failed; exit 1; fi
    grep -F "$(printf 'sha256:%064d' 1)" "$5" >/dev/null || exit 82
    grep -F '"VALUE": "old$$dollar"' "$5" >/dev/null || exit 83
    ! grep -F '/app/src/' "$5" >/dev/null || exit 84
    grep -F '/app/config' "$5" >/dev/null || exit 85
    record 'restore old image, environment and UI' ;;
  *) echo "Unexpected Docker command: $*" >&2; exit 80 ;;
esac
"""


@pytest.mark.skipif(not shutil.which("flock"), reason="Profile switching requires flock")
@pytest.mark.parametrize("scenario,actions", [
    ("success", ["pull", "verify", "stop cpu-id", "up", "update --restart=no cpu-id"]),
    ("cache", ["verify", "stop cpu-id", "up", "update --restart=no cpu-id"]),
    ("unhealthy", ["pull", "verify", "stop cpu-id", "up", "update --restart=no new-id", "stop new-id", "start cpu-id"]),
    ("stop-failed", ["pull", "verify", "stop cpu-id", "start cpu-id"]),
    ("cleanup-failed", ["pull", "verify", "stop cpu-id", "up", "update --restart=no new-id", "stop new-id"]),
    ("image-failed", ["pull"]), ("missing-libs", ["pull", "verify"]),
    ("same-inactive", ["pull", "verify", "stop cpu-id", "up", "update --restart=no new-id", "stop new-id",
                       "start cpu-id", "restore-inactive-failed"]),
    ("same-auto", ["pull", "verify", "stop old-id", "up", "update --restart=no new-id", "stop new-id",
                   "restore old image, environment and UI"]),
    ("same-unhealthy", ["pull", "verify", "stop old-id", "up", "update --restart=no new-id", "stop new-id",
                        "restore old image, environment and UI"]),
    ("offline-restart", ["restart cpu-id"]), ("foreign-target", []), ("locked", []),
    ("foreign-restart", []), ("foreign-stop", []), ("foreign-uninstall", []), ("foreign-status", []),
])
def test_install_cli_only_manages_owned_containers(tmp_path, scenario, actions):
    root = tmp_path / "relative path"
    shutil.copytree(ROOT / "scripts/install", root / "scripts/install")
    (root / "scripts/install/lib/network.sh").write_text("check_network() { :; }\n")
    for profile in ("cpu", "gpu", "legacy-gpu"):
        (root / "docker" / profile).mkdir(parents=True)
    (root / "docker/angevoice.env").write_text("VALUE=public\n")
    (root / "config").mkdir()
    runtime = root / "config/runtime-config.json"
    runtime.write_text("before\n")
    (tmp_path / "docker").write_text(FAKE_DOCKER)
    (tmp_path / "docker").chmod(0o755)
    log = tmp_path / "docker-operations"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "OPERATIONS": str(log),
           "INSTALLATION": str(root), "SCENARIO": scenario, "TMPDIR": str(tmp_path)}
    script = tmp_path / "install.sh"
    shutil.copyfile(ROOT / "scripts/install.sh", script)
    action = "--restart" if scenario == "offline-restart" else "--reinstall"
    if scenario.startswith("foreign-") and scenario != "foreign-target":
        action = "--" + scenario.split("-")[1]
    cmd = ["bash", script, "--dir", root.name, "--yes", "--profile", "legacy-gpu", action]
    if scenario == "same-auto":
        cmd.remove("--profile")
        cmd.remove("legacy-gpu")
    if scenario == "locked":
        cmd = ["flock", "-n", root, *cmd]
    result = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20)
    success = scenario in ("success", "cache", "offline-restart", "foreign-status")
    assert (result.returncode == 0) is success, result.stdout + result.stderr
    assert "Unexpected Docker command" not in result.stderr
    assert (log.read_text().splitlines() if log.exists() else []) == actions
    if scenario not in ("success", "cache", "cleanup-failed"):
        assert runtime.read_text() == "before\n"
    if scenario in ("cleanup-failed", "same-inactive"):
        assert "自动恢复未完成" in result.stdout and list(tmp_path.glob("tmp.*/keep"))

@pytest.mark.parametrize("live,expected", [
    (
        {"Memory": 8 << 30, "MemoryReservation": 4 << 30, "MemorySwap": -1},
        {"mem_limit": 8 << 30, "mem_reservation": 4 << 30, "memswap_limit": -1},
    ),
    (
        {"Memory": 8 << 30, "MemoryReservation": 0, "MemorySwap": 12 << 30},
        {"mem_limit": 8 << 30, "memswap_limit": 12 << 30},
    ),
    (
        {"Memory": 0, "MemoryReservation": 0, "MemorySwap": 0},
        {},
    ),
])
@pytest.mark.parametrize("incoming_limit", [0, 1 << 30], ids=["no-current-limit", "new-current-limit"])
def test_rollback_snapshot_restores_live_memory_not_changed_compose(
    tmp_path, monkeypatch, live, expected, incoming_limit,
):
    import json

    from scripts.install.lib.snapshot import freeze

    compose = {"services": {"angevoice-cpu": {
        "mem_limit": incoming_limit,
        "mem_reservation": 512 << 20,
        "memswap_limit": 2 << 30,
        "deploy": {"resources": {
            "limits": {"memory": incoming_limit, "pids": 256},
            "reservations": {"memory": 512 << 20},
        }},
    }}}
    inspect = {
        "Name": "/angevoice-cpu",
        "Image": "sha256:" + "1" * 64,
        "HostConfig": {**live, "NanoCpus": 3_200_000_000},
        "Config": {"Env": ["VALUE=old"]},
    }

    def docker(args):
        if args == ["docker", "compose", "config", "--format", "json"]:
            return json.dumps(compose)
        assert args == ["docker", "inspect", "--type", "container", "--format", "{{json .}}", "old-id"]
        return json.dumps(inspect)

    monkeypatch.setattr(subprocess, "check_output", docker)
    path = tmp_path / "rollback.json"
    freeze("cpu", "old-id", path)
    restored = json.loads(path.read_bytes())["services"]["angevoice-cpu"]
    assert {key: value for key, value in restored.items() if key.startswith("mem")} == expected
    assert restored["deploy"]["resources"] == {"limits": {"pids": 256}, "reservations": {}}
    assert restored["cpus"] == 3.2
    assert restored["image"] == inspect["Image"]
    assert restored["environment"] == {"VALUE": "old"}
