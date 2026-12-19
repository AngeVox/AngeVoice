"""Private opt-in spans for a single model; no payloads, paths, or public API changes."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import json
import logging
import os
from time import monotonic_ns

# Keep application logging untouched. Spawned workers have independent log configuration.
_log = logging.Logger("angevoice.phase_timing", logging.INFO)
_log.addHandler(logging.StreamHandler())
_PHASES = frozenset({
    "parent_load", "parent_spawn", "child_pools", "child_factory", "child_load",
    "child_render", "weight_sha256", "open_model", "get_session", "first_render",
})


def phase_span(engine_id: str, phase: str):
    if phase not in _PHASES or not engine_id or os.getenv("ANGEVOICE_TRACE_COLD_START_MODEL") != engine_id:
        return nullcontext()
    return _timed(phase)


@contextmanager
def _timed(phase: str):
    start = monotonic_ns()
    ok = False
    try:
        yield
        ok = True
    finally:
        # No exception text, user prompt, environment, filename or voice identifier.
        try:
            _log.info(json.dumps({
                "event": "angevoice.phase.v1", "phase": phase, "pid": os.getpid(),
                "ppid": os.getppid(), "start_ns": start, "duration_ns": monotonic_ns() - start,
                "ok": ok,
            }, separators=(",", ":")))
        except Exception:
            # Telemetry must not turn successful audio into a failure or hide the original error.
            pass
