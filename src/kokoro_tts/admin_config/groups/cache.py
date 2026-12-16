"""service admin configuration fields."""

from __future__ import annotations

from ...cache_config_metadata import CACHE_CONFIG_METADATA
from ..fields import AdminConfigField, field_def


_CACHE_ADMIN_COPY = {
    "cache_max_items": ("音频缓存数量", ""),
    "cache_max_bytes": (
        "缓存上限",
        "前端以 MiB 显示和编辑；0 表示不限制，默认约 512 MiB。",
    ),
    "cache_skip_text_over_chars": (
        "长文本跳过缓存",
        "超过该字符数的 HTTP 合成结果不写入缓存，0 表示关闭。",
    ),
    "cache_skip_audio_over_bytes": (
        "大音频跳过缓存",
        "前端以 MiB 显示和编辑；超过该大小的音频不写入缓存，0 表示关闭。",
    ),
}


def _cache_admin_fields() -> tuple[AdminConfigField, ...]:
    fields: list[AdminConfigField] = []
    for metadata in CACHE_CONFIG_METADATA:
        admin = metadata.admin
        if admin is None:
            continue
        label, help_text = _CACHE_ADMIN_COPY[metadata.key]
        fields.append(
            field_def(
                metadata.key,
                metadata.env_name,
                label,
                admin.group,
                admin.type,
                metadata.default,
                admin.min_value,
                admin.max_value,
                admin.step,
                restart=admin.restart,
                rebuild_moss=admin.rebuild_moss,
                advanced=admin.advanced,
                help=help_text,
            )
        )
    return tuple(fields)


FIELDS: tuple[AdminConfigField, ...] = (
    field_def(
        "cpu_limit_percent",
        "ANGEVOICE_CPU_LIMIT_PERCENT",
        "CPU 使用目标（%）",
        "service",
        "int",
        0,
        0,
        100,
        1,
        restart=True,
        strict_integer=True,
        help="0 表示应用不限制；调节推理线程数需重启服务，容器硬配额需重新部署。",
    ),
    field_def(
        "max_concurrent_requests",
        "KOKORO_MAX_CONCURRENT_REQUESTS",
        "最大并发",
        "service",
        "int",
        1,
        1,
        64,
        1,
        restart=True,
    ),
    field_def(
        "request_timeout_seconds",
        "KOKORO_REQUEST_TIMEOUT_SECONDS",
        "请求超时",
        "service",
        "float",
        300.0,
        1,
        3600,
        1,
    ),
    field_def(
        "model_idle_timeout_seconds",
        "ANGEVOICE_IDLE_TIMEOUT_SECONDS",
        "空闲释放",
        "service",
        "float",
        600.0,
        0,
        86400,
        1,
    ),
    field_def(
        "model_idle_check_interval",
        "ANGEVOICE_IDLE_CHECK_INTERVAL",
        "空闲检查间隔",
        "service",
        "float",
        30.0,
        5,
        3600,
        1,
        advanced=True,
    ),
    field_def(
        "model_idle_unload_current",
        "ANGEVOICE_IDLE_UNLOAD_CURRENT",
        "释放当前模型",
        "service",
        "bool",
        True,
    ),
    field_def(
        "restart_after_idle_unload_enabled",
        "ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD",
        "空闲后彻底清理",
        "service",
        "bool",
        False,
        help="模型因空闲自动释放后，如果服务没有活跃请求或 WebSocket，会退出当前进程并交给 Docker/服务管理器自动拉起，以清理底层运行时残留。",
    ),
    field_def(
        "restart_after_idle_unload_delay_seconds",
        "ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD_DELAY_SECONDS",
        "彻底清理延迟秒数",
        "service",
        "float",
        3.0,
        0.0,
        3600.0,
        1.0,
        advanced=True,
        help="空闲卸载成功后等待多久再退出进程；等待期间若出现新请求会取消本次退出。",
    ),
    field_def(
        "restart_after_idle_unload_cooldown_seconds",
        "ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD_COOLDOWN_SECONDS",
        "彻底清理冷却秒数",
        "service",
        "float",
        1800.0,
        0.0,
        86400.0,
        60.0,
        advanced=True,
        help="避免异常环境中频繁退出重启；只有距离上次计划退出超过该时间才会再次触发。",
    ),
    field_def(
        "restart_after_idle_unload_exit_code",
        "ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD_EXIT_CODE",
        "彻底清理退出码",
        "service",
        "int",
        75,
        0,
        255,
        1,
        advanced=True,
        help="用于日志和运维区分主动清理退出；请确认容器 restart 策略会自动拉起服务。",
    ),
    field_def(
        "startup_preload_enabled",
        "ANGEVOICE_STARTUP_PRELOAD_ENABLED",
        "启动时预载模型",
        "service",
        "bool",
        False,
        restart=True,
        help="默认关闭以保持 NAS 空闲低占用；开启后由独立 Worker 预热所选模型，首次生成更快。",
    ),
    field_def(
        "startup_preload_model",
        "ANGEVOICE_STARTUP_PRELOAD_MODEL",
        "预载模型",
        "service",
        "choice",
        "kokoro",
        choices=(("kokoro", "Kokoro"), ("moss", "MOSS-TTS-Nano"), ("zipvoice", "ZipVoice"),
                 ("cosyvoice3", "CosyVoice 3"), ("ming-omni", "Ming-Omni")),
        restart=True,
        help="只在启用启动预载时生效；预载仍遵循该模型的进程隔离设置。",
    ),
    field_def(
        "engine_process_kill_grace_seconds",
        "ANGEVOICE_ENGINE_PROCESS_KILL_GRACE_SECONDS",
        "Worker 退出等待秒数",
        "service",
        "float",
        2.0,
        0.1,
        30.0,
        0.1,
        advanced=True,
        help="Kokoro/ZipVoice 隔离 Worker 优雅退出宽限，超时后将终止进程以释放资源。",
    ),
    *_cache_admin_fields(),
    field_def(
        "save_outputs",
        "ANGEVOICE_SAVE_OUTPUTS",
        "保存合成结果",
        "service",
        "bool",
        False,
    ),
    field_def(
        "output_max_files",
        "ANGEVOICE_OUTPUT_MAX_FILES",
        "保留文件数",
        "service",
        "int",
        1000,
        0,
        100000,
        1,
    ),
)
