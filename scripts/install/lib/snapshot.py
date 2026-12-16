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
    service["image"] = old["Image"]
    policy = old.get("HostConfig", {}).get("RestartPolicy", {})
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
