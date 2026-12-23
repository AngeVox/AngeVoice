"""Request-local MOSS settings shared by the cache and warm inference workers."""

from contextvars import ContextVar, copy_context
from copy import copy

from .admin_config.groups.moss import FIELDS


_LOAD_ONLY = frozenset({"moss_quality_gate_enabled", "moss_process_isolation_enabled"})
_CONTROLS = frozenset(field.key for field in FIELDS if not field.restart and field.key not in _LOAD_ONLY) | {
    "moss_apply_angevoice_rules", "text_single_newline_policy",
}
_CONFIG = ContextVar("moss_request_config", default=None)


def moss_request_controls(cfg) -> dict:
    current = vars(cfg).copy()
    return {key: current[key] for key in _CONTROLS if key in current}


def active_moss_config(owner, fallback):
    active = _CONFIG.get()
    return active[1] if active is not None and active[0] is owner else fallback


def moss_request_context(owner, cfg, controls):
    request_cfg = copy(cfg)
    if controls is not None:
        vars(request_cfg).update({key: value for key, value in controls.items() if key in _CONTROLS})
    context = copy_context()
    context.run(_CONFIG.set, (owner, request_cfg))
    return context


def iterate_in_moss_context(context, iterator):
    """Keep the context local even when a generator is suspended at yield."""
    try:
        while True:
            try:
                item = context.run(next, iterator)
            except StopIteration:
                return
            yield item
    finally:
        context.run(iterator.close)
