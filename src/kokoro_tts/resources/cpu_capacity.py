"""Read the process CPU boundary. No cgroup writes or privileged daemon access."""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def _quota(directory: Path, unified: bool) -> float | None:
    try:
        if unified:
            raw, period = _read(directory / "cpu.max").split()
        else:
            raw = _read(directory / "cpu.cfs_quota_us")
            period = _read(directory / "cpu.cfs_period_us")
        quota_us, period_us = int(raw), int(period)
        if quota_us > 0 and period_us > 0:
            result = quota_us / period_us
            return result if math.isfinite(result) else None
    except (ValueError, OverflowError):
        pass  # v2 "max", v1 -1, missing controller and malformed files are not a quota.
    return None


def _membership(proc: Path) -> dict[bool, Path]:
    result = {}
    for line in _read(proc / "cgroup").splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3:
            continue
        controllers, path = fields[1], Path(fields[2])
        if not path.is_absolute() or ".." in path.parts:
            continue
        if not controllers or "cpu" in controllers.split(","):
            result[not controllers] = path
    return result


def _mounts(proc: Path):
    for line in _read(proc / "mountinfo").splitlines():
        left, sep, right = line.partition(" - ")
        info, fs = left.split(), right.split()
        if not sep or len(info) < 5 or len(fs) < 3:
            continue
        unified = fs[0] == "cgroup2"
        if not unified and not (fs[0] == "cgroup" and "cpu" in fs[2].split(",")):
            continue
        root, mount = (Path(value.replace("\\040", " ")) for value in info[3:5])
        if root.is_absolute() and mount.is_absolute():
            yield unified, root, mount


def _visible_quotas(mount: Path, leaf: Path, unified: bool):
    while leaf.is_relative_to(mount):
        quota = _quota(leaf, unified)
        if quota is not None:
            yield quota
        if leaf == mount:
            break
        leaf = leaf.parent


def visible_quota(proc: Path = Path("/proc/self")) -> float | None:
    """CFS core-equivalents for the current group and every *visible* ancestor."""
    if sys.platform != "linux":
        return None
    groups = _membership(proc)
    budgets: list[float] = []
    for unified, root, mount in _mounts(proc):
        member = groups.get(unified)
        if member is None:
            continue
        # A private cgroup namespace can expose its own group as "/" even when
        # mountinfo's root is a deeper subtree of the host's cgroup hierarchy.
        if member.is_relative_to(root):
            leaf = mount / member.relative_to(root)
        elif member == Path("/"):
            leaf = mount
        else:
            continue
        budgets.extend(_visible_quotas(mount, leaf, unified))
    return min(budgets, default=None)


def available_logical_cpus() -> int:
    """Affinity already accounts for cpusets and noncontiguous processor IDs."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError, NotImplementedError):
        process_count = getattr(os, "process_cpu_count", os.cpu_count)
        return max(1, process_count() or os.cpu_count() or 1)
