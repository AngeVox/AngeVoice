"""Application-level inference budgets; the deployment owns any hard CFS cap."""

from __future__ import annotations

import math
import os
from dataclasses import asdict, dataclass

from .cpu_capacity import available_logical_cpus, visible_quota


@dataclass(frozen=True, slots=True)
class CpuBudget:
    percent: int
    effective_cpus: float
    base_cpus: float
    quota_cpus: float | None
    target_cpus: float | None
    threads: int | None
    mode: str


def _positive_env(key: str) -> float | None:
    try:
        value = float(os.environ.get(key, ""))
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def _plan(config, percent: int) -> CpuBudget:
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("cpu_limit_percent must be an integer from 0 to 100")
    allowed = float(available_logical_cpus())
    quota = visible_quota()
    effective = min(allowed, quota) if quota is not None else allowed
    # A deployment may already have applied 80% of a 4-core budget as 3.2 cores.
    # Treat this as the ceiling, not another base to multiply down to 2.56.
    advertised = _positive_env("ANGEVOICE_CPU_BASE_CORES")
    if advertised is None and _positive_env("ANGEVOICE_FNOS_CPU_QUOTA_CORES") is not None:
        # fnOS stores a manually selected absolute ceiling, not a new CPU base.
        advertised = allowed
    base = min(allowed, advertised) if advertised is not None else effective
    if not percent:
        return CpuBudget(0, effective, base, quota, None, None, "disabled")
    requested = base * percent / 100
    target = min(requested, effective)
    slots = max(1, int(getattr(config, "workers", 1))) * max(
        1, int(getattr(config, "max_concurrent_requests", 1))
    )
    threads = max(1, math.floor(target / slots))
    # A positive thread count can never enforce fractional CPU time. Only
    # claim a hard ceiling with a measured controller limit and a known base.
    hard = advertised is not None and quota is not None and quota <= requested
    return CpuBudget(percent, effective, base, quota, target, threads, "hard" if hard else "soft")


def bind_cpu_budget(config) -> None:
    """Freeze the policy before model creation, including future spawned workers."""
    config._cpu_budget = _plan(config, config.cpu_limit_percent)


def _active(config) -> CpuBudget:
    budget = getattr(config, "_cpu_budget", None)
    if isinstance(budget, CpuBudget):
        return budget
    # Standalone engine and CLI callers may not use the API application factory.
    return _plan(config, getattr(config, "cpu_limit_percent", 0))


def cpu_limit_snapshot(config) -> dict:
    active = _active(config)
    # Re-read the visible ceiling in case an operator changed the outer limit.
    current = _plan(config, active.percent)
    return {
        **asdict(current),
        "threads": active.threads,
        "pending_restart": (
            config.cpu_limit_percent != active.percent or current.threads != active.threads
        ),
    }


def inference_threads(config, preferred: int) -> int:
    """Never raise the engine's own tuning to fill the available budget."""
    threads = _active(config).threads
    return min(threads, preferred) if threads is not None else preferred


def configure_child_pools(config) -> None:
    """Only called in a spawned engine process, before its heavy imports."""
    threads = _active(config).threads
    if threads is None:
        return
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        current = os.environ.get(key)
        if current:
            try:
                if 0 < int(current) <= threads:
                    continue
            except ValueError:
                continue  # Preserve explicit runtime-specific syntax, e.g. OMP lists.
        os.environ[key] = str(threads)
