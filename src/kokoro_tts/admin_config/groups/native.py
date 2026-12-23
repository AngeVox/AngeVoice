"""Reference limits and sampling defaults for optional audio.cpp engines."""

from ...reference_limits import COSYVOICE3_MAX_SECONDS, MING_OMNI_MAX_SECONDS
from ...native_seed import COSYVOICE3_SEED, MING_OMNI_SEED, SEED_MAX
from ..fields import field_def

FIELDS = tuple(
    field_def(
        f"{key}_prompt_audio_max_seconds", f"{key.upper()}_PROMPT_AUDIO_MAX_SECONDS",
        "参考录音最长秒数", model, "float", limit, 1.0, limit, 0.5,
        help=f"最长 {limit:g} 秒。超过设置的录音不会自动截短。",
    )
    for model, key, limit in (("cosyvoice3", "cosyvoice3", COSYVOICE3_MAX_SECONDS), ("ming-omni", "ming_omni", MING_OMNI_MAX_SECONDS))
)

FIELDS += tuple(
    field_def(
        f"{key}_seed", f"{key.upper()}_SEED", "默认随机种子", model,
        "int", default, 0, SEED_MAX, 1, strict_integer=True, advanced=True,
        help="换个数字可尝试不同效果。工作台或接口可单次覆盖，种子不能锁定音色。",
    )
    for model, key, default in (
        ("cosyvoice3", "cosyvoice3", COSYVOICE3_SEED), ("ming-omni", "ming_omni", MING_OMNI_SEED),
    )
)
