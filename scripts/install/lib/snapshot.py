"""Freeze old Compose inputs before changing files; keep resolved secrets local and private."""
import json
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from .cpu_quota import capture_cpu
else:
    from cpu_quota import capture_cpu


def capture_memory(service, host):
    """Use the running container's limits, not newer Compose/env values."""
    resources = service.get("deploy", {}).get("resources", {})
    limits = resources.get("limits", {})
    reservations = resources.get("reservations", {})
    for field, key, section in (
        ("Memory", "mem_limit", limits),
        ("MemoryReservation", "mem_reservation", reservations),
        ("MemorySwap", "memswap_limit", None),
    ):
        if field not in host:
            continue
        value = host[field]
        if type(value) is not int or value < (-1 if field == "MemorySwap" else 0):
            raise ValueError(f"invalid Docker HostConfig.{field}")
        service.pop(key, None)
        if section is not None:
            section.pop("memory", None)
        # Zero is Docker's unset value; swap also has an explicit -1 sentinel.
        if value:
            service[key] = value


def freeze(profile, container, destination):
    name = "angevoice-" + profile
    compose = json.loads(subprocess.check_output(["docker", "compose", "config", "--format", "json"]))
    if set(compose["services"]) != {name}:
        raise ValueError("unexpected service in old project")
    service = compose["services"][name]
    old = json.loads(subprocess.check_output(["docker", "inspect", "--type", "container",
                                              "--format", "{{json .}}", container]))
    if old["Name"] != "/" + name or not re.fullmatch(r"sha256:[a-f0-9]{64}", old["Image"]):
        raise ValueError("wrong container identity or invalid image ID")
    # The previous image ships its own matching UI, including when upgrading from bind-mounted UI.
    service["volumes"] = [v for v in service.get("volumes", []) if not v["target"].startswith("/app/src/")]
    capture_cpu(service, old)
    host = old.get("HostConfig", {})
    capture_memory(service, host)
    service["image"] = old["Image"]
    policy = host.get("RestartPolicy", {})
    if policy.get("Name"):
        service["restart"] = policy["Name"]
        if policy["Name"] == "on-failure" and policy.get("MaximumRetryCount"):
            service["restart"] += ":" + str(policy["MaximumRetryCount"])
    service["pull_policy"] = "never"
    service.pop("build", None)
    service.pop("env_file", None)
    service["environment"] = dict(s.split("=", 1) for s in old["Config"]["Env"] if "=" in s)
    # Compose performs interpolation on the next read too, even on JSON inputs.
    with Path(destination).open("x", encoding="utf-8") as out:
        out.write(json.dumps(compose, ensure_ascii=False).replace("$", "$$"))


if __name__ == "__main__":
    freeze(*sys.argv[1:])
