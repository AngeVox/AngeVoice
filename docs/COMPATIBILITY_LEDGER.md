# 兼容与迁移指南

2.7.0 保留下列旧入口。新增调用使用替代接口；最早移除版本是下限，不是删除日期。删除前仍需满足使用方、发布公告及行为验证条件。

| ID | 当前兼容层 | 替代接口 | 维护域 | 最早移除 | 移除门槛 |
| --- | --- | --- | --- | --- | --- |
| COMP-001 | `src/kokoro_tts/moss/process_worker.py::MossProcessClient` | `workers.EngineProcessClient(config=cfg, spec=spec)`；spec 为产品 owner 创建的 `EngineWorkerSpec` | Worker isolation | 2.8.0 | 仓库内调用清零；发布说明至少提示一个稳定版本；兼容导入测试改为拒绝旧入口 |
| COMP-002 | `moss-nano`、`moss-nano-cpu`、`moss-nano-cuda` 模型别名 | 公共模型 ID `moss` + Provider policy | Model compatibility | 3.0.0 | API/小智/文档调用清零；状态接口持续报告 deprecated alias；完成主版本迁移说明 |
| COMP-003 | `/v1/admin/cache/clear` | `/v1/diagnostics/resources/release` | Admin diagnostics | 3.0.0 | 管理前端和公开文档不再引用；保留一个主版本迁移窗口 |
| COMP-004 | `src/kokoro_tts/admin_config_schema.py` facade | `kokoro_tts.admin_config` package | Configuration | 2.8.0 | 第一方 import 清零；第三方扩展指南更新；facade characterization test 转为新入口合同 |
| COMP-005 | `moss/postprocess.py`、`moss/streaming.py` 的纯 helper re-export，以及 `moss/prompt.py::prompt_audio_cache_key` re-export | `moss_runtime.audio/streaming/prompt::prompt_audio_cache_key` | MOSS runtime | 2.8.0 | 第一方旧 helper import 清零；MOSS adapter contract 和真实 smoke 通过。`moss/prompt.py` 仍负责参考音频准备与缓存，不属于整模块可删除 shim |
| COMP-006 | 旧 runtime config 路径迁移 | `ANGEVOICE_RUNTIME_CONFIG_FILE` 指向统一配置目录 | Configuration migration | 3.0.0 | Docker/fnOS 已跨两个稳定版本写入新路径；迁移事件可诊断；文档不再指导旧路径 |
| COMP-007 | `KOKORO_MP3_ENABLED` 映射 FFmpeg 总开关 | `ANGEVOICE_FFMPEG_ENABLED` | Deployment configuration | 3.0.0 | 部署模板和文档清零；启动诊断能提示旧变量；保留一个主版本迁移窗口 |
| COMP-008 | service_extras.register_extra_routes 与 ServiceState.as_service_extras_kwargs | register_service_routes 应用组装入口，领域 handler 接收显式依赖 | Route composition | 未排期 | 明确外部使用方与迁移说明后单独确定窗口；新旧 HTTP 行为合同保持，未经独立决策不删除 |

## 迁移注意事项

- Python 调用从 `kokoro_tts.admin_config_schema` 改为 `kokoro_tts.admin_config`；旧 facade 仍可导入。
- 模型请求使用 `moss`，CPU/CUDA 由 Provider 配置决定；旧别名继续解析。
- MOSS 通用 helper 改从 `moss_runtime` 导入，但 `moss/prompt.py` 仍负责参考音频准备与缓存，不能整体删除。
- Worker 必须由产品提供可信顶层 factory；`EngineProcessClient(config=cfg, spec=spec)` 不接受 `engine_id=` 构造方式。完整接入见 [Adapter 指南](NEW_MODEL_ADAPTER_GUIDE.md)。
- 新部署使用 `ANGEVOICE_RUNTIME_CONFIG_FILE` 与 `ANGEVOICE_FFMPEG_ENABLED`，升级保留持久化数据；路由组装使用 `register_service_routes`。

## 维护规则

每处 `DeprecationWarning` 必须在表中登记源文件与替代接口。内部迁移完成不等于外部调用方已迁移；移除前更新发布说明、验证兼容窗口，并调整目标行为测试。新能力加到正式入口，不继续扩展旧 shim。未排期入口须先公布迁移窗口。
