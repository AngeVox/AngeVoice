# 升级与接口迁移

如果现有客户端、扩展或部署脚本使用了下列旧入口，可以按表迁移。表中的版本是最早可能移除旧入口的版本，实际移除时间以发布说明为准。

## API 与部署

| 旧用法 | 建议用法 | 最早移除旧用法 |
| --- | --- | --- |
| `moss-nano`、`moss-nano-cpu`、`moss-nano-cuda` | 合成请求使用 `moss`，在服务器配置 CPU 或 CUDA | 3.0.0 |
| `POST /v1/admin/cache/clear` | 使用 `POST /v1/diagnostics/resources/release` 释放资源 | 3.0.0 |
| 旧版运行配置文件路径 | 用 `ANGEVOICE_RUNTIME_CONFIG_FILE` 指定配置文件。升级时保留配置目录 | 3.0.0 |
| `KOKORO_MP3_ENABLED` | 用 `ANGEVOICE_FFMPEG_ENABLED` 管理 FFmpeg 转码 | 3.0.0 |

请求示例和认证方式见 [API 参考](API_REFERENCE.md)。Docker 数据目录见 [安装与设置](DEPLOYMENT_PROFILES.md#持久化目录)。

## Python 扩展

| 旧用法 | 建议用法 | 最早移除旧用法 |
| --- | --- | --- |
| `MossProcessClient`（`src/kokoro_tts/moss/process_worker.py`） | 使用 `workers.EngineProcessClient(config=cfg, spec=spec)`，用 `EngineWorkerSpec` 提供模型构造函数 | 2.8.0 |
| `kokoro_tts.admin_config_schema`（`src/kokoro_tts/admin_config_schema.py`） | 从 `kokoro_tts.admin_config` 导入 | 2.8.0 |
| `moss/postprocess.py`、`moss/streaming.py` 的旧转发函数，以及 `moss/prompt.py` 转发的 `prompt_audio_cache_key` | 分别从 `moss_runtime.audio`、`moss_runtime.streaming`、`moss_runtime.prompt` 导入。参考录音准备和编码缓存仍由 `moss/prompt.py` 提供 | 2.8.0 |
| `service_extras.register_extra_routes`、`ServiceState.as_service_extras_kwargs` | 用 `register_service_routes` 注册路由，并向处理函数显式传入依赖 | 暂无计划 |

使用 `EngineProcessClient` 时，通过 `spec` 指定模型和设备。构造函数示例见 [新增模型指南](NEW_MODEL_ADAPTER_GUIDE.md)。
