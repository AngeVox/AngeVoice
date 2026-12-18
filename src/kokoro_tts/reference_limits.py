"""Recording limits shared by configuration, catalog and synthesis."""

COSYVOICE3_MAX_SECONDS = 15.0
MING_OMNI_MAX_SECONDS = 8.0

MOSS_DEFAULT_SECONDS = 8.0
ZIPVOICE_DEFAULT_SECONDS = 15.0

_NATIVE_MAX = {"cosyvoice3": COSYVOICE3_MAX_SECONDS, "ming-omni": MING_OMNI_MAX_SECONDS}


def reference_limit(cfg, model_id: str) -> float:
    """Honor a shorter configured duration and the native models' hard limits."""
    model = model_id.strip().lower()
    ceiling = _NATIVE_MAX.get(model)
    default = ZIPVOICE_DEFAULT_SECONDS if model == "zipvoice" else MOSS_DEFAULT_SECONDS
    key = model.replace("-", "_") + "_prompt_audio_max_seconds"
    seconds = float(getattr(cfg, key, ceiling if ceiling is not None else default))
    return min(ceiling, seconds) if ceiling is not None else seconds
