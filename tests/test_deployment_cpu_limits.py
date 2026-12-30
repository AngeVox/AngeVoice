"""CPU percentage, installation ownership and the fnOS hard ceiling are separate contracts."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from scripts.install.lib.cpu_quota import BASE, MARKER, PERCENT, budget, capture_cpu


def test_installer_counts_target_cpus_and_keeps_operator_limits():
    service = {"environment": {PERCENT: "80"}}
    assert budget(service, {}, lambda: 8)["cpus"] == 6.4
    scoped = budget({**service, "cpuset": "1,3-5"}, {}, lambda: 12)
    assert scoped["cpus"] == 3.2 and scoped["environment"][BASE] == "4"
    assert budget(service, {}, lambda: None) == {}  # no controller, not a fake ceiling
    for external in ({"cpus": 1.5}, {"cpu_period": 100000, "cpu_quota": 50000},
                     {"deploy": {"resources": {"limits": {"cpus": "1.75"}}}}):
        assert budget({**service, **external}, {}) == {}
    for invalid in ("", "-1", "101", "3.5", "5e1", "unlimited", None):
        with pytest.raises(ValueError):
            budget({"environment": {PERCENT: invalid}}, {})


def test_rollback_captures_live_ceiling_and_zero_releases_only_owned_quota():
    off = {"environment": {PERCENT: "0"}}
    assert budget(off, {}) == {}
    previous = {}
    old = {"Config": {"Labels": {MARKER: "3200000000"}}, "HostConfig": {"NanoCpus": 3_200_000_000}}
    capture_cpu(previous, old)
    assert previous["cpus"] == 3.2 and budget(off, previous) == {}
    # A later docker update was not made by the installer.
    old["HostConfig"].update(NanoCpus=1_500_000_000, CpusetCpus="0-1")
    capture_cpu(previous, old)
    external = {"cpus": 1.5, "cpuset": "0-1"}
    assert budget(off, previous) == external
    assert budget({"environment": {PERCENT: "80"}}, previous) == external
    capture_cpu(previous, {"Config": {}, "HostConfig": {"NanoCpus": 0, "CpusetCpus": "",
                                                        "CpuQuota": 75000, "CpuPeriod": 100000}})
    assert budget(off, previous) == {"cpu_period": 100000, "cpu_quota": 75000}


@pytest.mark.skipif(os.name != "posix" or not shutil.which("bash"), reason="fnOS hooks use Bash")
@pytest.mark.parametrize("action", ["install", "config", "upgrade"])
def test_fnos_quota_wizard_and_hooks_validate_before_changes(tmp_path, action):
    pkg = Path(__file__).resolve().parents[1] / "packaging/fnos/AngeVoice"
    items = json.loads((pkg / "wizard" / action).read_text(encoding="utf-8"))[0]["items"]
    key = "wizard_cpu_quota_cores"
    field = next(item for item in items if item["field"] == key)
    pattern = next(rule["pattern"] for rule in field["rules"] if "pattern" in rule)
    assert field["initValue"] == "0"
    for command, body in (("getconf", "echo 4"), ("ss", "exit 0")):
        shim = tmp_path / command
        shim.write_text("#!/bin/sh\n" + body + "\n")
        shim.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "TRIM_PKGVAR": str(tmp_path),
           "wizard_admin_password": "Fixture-Only123"}
    hook = ["bash", pkg / "cmd" / (action + "_callback")]
    legacy = tmp_path / "docker-compose.yaml"
    legacy.write_text("previous")
    for value in ("", "00", "-1", "0.00", "0.001", "1e2", "80%", "4.01"):
        if value != "4.01":  # only the callback knows the machine size
            assert not re.fullmatch(pattern, value)
        assert subprocess.run(hook, env={**env, key: value}).returncode != 0
        assert legacy.read_text() == "previous"
    for value in ("0", "0.01", "3.2", "4"):
        assert re.fullmatch(pattern, value)
        subprocess.run(hook, env={**env, key: value}, check=True)

    memory_key = "wizard_memory_limit_gib"
    memory = next(item for item in items if item["field"] == memory_key)
    rule = next(rule["pattern"] for rule in memory["rules"] if "pattern" in rule)
    assert memory["initValue"] == "0"
    for value in ("", "00", "-1", "1.5", "8g", "1e2", "100000"):
        assert not re.fullmatch(rule, value)
        legacy.write_text("unchanged")
        assert subprocess.run(hook, env={**env, memory_key: value}).returncode != 0
        assert legacy.read_text() == "unchanged"
    for value in ("0", "1"):
        assert re.fullmatch(rule, value)
        subprocess.run(hook, env={**env, memory_key: value}, check=True)
