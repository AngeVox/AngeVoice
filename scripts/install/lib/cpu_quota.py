"""Resolve only the additional CPU policy owned by the AngeVoice installer.

Never read the Web-writable runtime config here. The install operator controls
the outer ceiling; admin changes can lower the target but cannot raise it.
"""
import json
from pathlib import Path
import re
import subprocess
import sys

MARKER = "io.angevoice.installer.cpu-nanos"
PERCENT = "ANGEVOICE_CPU_LIMIT_PERCENT"
BASE = "ANGEVOICE_CPU_BASE_CORES"


def _cpuset_width(value):
    """Count distinct logical CPUs, including sparse/overlapping ranges."""
    ids = set()
    for token in value.split(","):
        if not re.fullmatch(r"[0-9]{1,5}(?:-[0-9]{1,5})?", token):
            raise ValueError("invalid Compose cpuset")
        bounds = token.split("-")
        lo, hi = int(bounds[0]), int(bounds[-1])
        if lo > hi:
            raise ValueError("invalid Compose cpuset range")
        ids.update(range(lo, hi + 1))
    return len(ids)


def _has_quota(service):
    limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
    return any((service.get("cpus"), service.get("cpu_period"), service.get("cpu_quota"),
                limits.get("cpus")))


def capture_cpu(service, old):
    """The previous installer override was transient. Freeze its *live* values."""
    host = old.get("HostConfig", {})
    for key, field in (("cpuset", "CpusetCpus"), ("cpu_quota", "CpuQuota"), ("cpu_period", "CpuPeriod")):
        if field in host:
            service.pop(key, None)
            if host[field]:
                service[key] = host[field]
    if "NanoCpus" in host:
        service.pop("cpus", None)
        service.get("deploy", {}).get("resources", {}).get("limits", {}).pop("cpus", None)
        if host["NanoCpus"]:
            service["cpus"] = host["NanoCpus"] / 1_000_000_000
    marker = (old["Config"].get("Labels") or {}).get(MARKER)
    if marker and marker == str(host.get("NanoCpus")):
        service.setdefault("labels", {})[MARKER] = marker
    else:
        service.get("labels", {}).pop(MARKER, None)


def _engine_cpus():
    report = subprocess.check_output(
        ["docker", "info", "--format", "{{.NCPU}} {{.CPUCfsQuota}} {{.CPUCfsPeriod}}"], text=True,
    ).strip().split()
    if len(report) != 3 or not report[0].isdigit() or int(report[0]) < 1:
        raise ValueError("cannot determine Docker CPU capacity")
    return int(report[0]) if report[1:] == ["true", "true"] else None


def budget(service, previous, engine=_engine_cpus):
    """Return a small Compose patch. Never replace operator-managed CPU policy."""
    result = {}
    if previous.get("cpuset") and not service.get("cpuset"):
        result["cpuset"] = previous["cpuset"]
    if _has_quota(service):
        return result
    if _has_quota(previous) and not previous.get("labels", {}).get(MARKER):
        # A Docker-side quota set outside the installer must survive even a 0 setting.
        result.update({k: previous[k] for k in ("cpus", "cpu_quota", "cpu_period") if k in previous})
        return result
    env = service.get("environment", {})
    percent = env.get(PERCENT, "0")
    if not isinstance(percent, str) or not re.fullmatch(r"0|[1-9][0-9]?|100", percent):
        raise ValueError("ANGEVOICE_CPU_LIMIT_PERCENT must be an integer from 0 to 100")
    if percent == "0":
        return result
    cpus = engine()
    if cpus is None:
        print("Docker 未提供 CPU CFS 配额，未设置容器硬上限。", file=sys.stderr)
        return result
    cpuset = service.get("cpuset") or result.get("cpuset")
    if cpuset:
        cpus = min(cpus, _cpuset_width(cpuset))
    # Use hundredths of a CPU, not an integer thread count. 4 × 80% -> 3.2.
    hundredths = cpus * int(percent)
    result.update(
        cpus=hundredths / 100,
        environment={BASE: str(cpus)},
        labels={MARKER: str(hundredths * 10_000_000)},
    )
    return result


def write_override(profile, image, snapshot):
    name = "angevoice-" + profile
    config = json.loads(subprocess.check_output(["docker", "compose", "config", "--format", "json"]))
    previous = json.loads(snapshot.read_bytes())["services"][name] if snapshot.exists() else {}
    patch = budget(config["services"][name], previous)
    patch["image"] = image
    print(json.dumps({"services": {name: patch}}))


if __name__ == "__main__":
    write_override(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
