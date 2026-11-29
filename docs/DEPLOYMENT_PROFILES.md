# Docker 部署画像与持久化

## 支持画像

| profile | 适用场景 | 关键策略 |
| --- | --- | --- |
| `cpu` | 无 GPU NAS、ARM64 CPU NAS | 三模型均使用 CPU 可用路径；ZipVoice 为 ONNX INT8 |
| `gpu` | NVIDIA x86_64 主路径 | Kokoro/MOSS/ZipVoice 请求 CUDA；ZipVoice 不可用时自动回退 CPU |
| `legacy-gpu` | 标准 GPU 镜像无法正常运行的旧驱动/兼容环境 | 使用更保守的 provider 配置 |

用户在界面中选择 `Kokoro v1.1 Chinese`、`MOSS-TTS-Nano` 或 `ZipVoice`；实际 Provider 与回退原因在状态/诊断中展示。

## 默认值与覆盖

Compose 读取 `docker/angevoice.env`，再由各画像覆盖 Provider、超时和预缓冲；fnOS 使用包内模板。后台 runtime 配置优先于 ENV。配置建议以模板和后台实际值为准，不另维护整份参数副本。

- 三画像启用 `kokoro,moss,zipvoice`、单 worker/单请求并发、隔离运行、默认不预载。
- CPU 全部使用 CPU；标准 GPU 请求 CUDA 并保留 MOSS/ZipVoice CPU fallback。
- Legacy 默认 Kokoro CUDA、MOSS CPU、ZipVoice CPU ONNX INT8；它可显式启用 CUDA，不是禁止 CUDA 的模型版本。
- Worker 关闭宽限为 5 秒。流式空闲窗口为 120 秒，普通取消保留模型。
- MOSS 浏览器预缓冲：程序/共用 ENV 与 fnOS 为 0.75 秒，标准/legacy Compose 覆盖为 3.0 秒。

MOSS 听感调优见 [音频质量](MOSS_AUDIO_QUALITY.md)，完整字段见 [API 参考](API_REFERENCE.md)。

## 启动方式

```bash
# CPU
cd docker/cpu && docker compose up -d

# NVIDIA GPU
cd docker/gpu && docker compose up -d

# Legacy GPU 兼容模式
cd docker/legacy-gpu && docker compose up -d
```

默认 Compose 从 Docker Hub 的 `maxblack777/angevoice-*` 仓库拉取当前版本镜像标签，例如 `v2.7.1`。需要固定已验收环境时，可在本地 Compose 或 fnOS 镜像覆盖变量中使用 digest，并保存实装依赖清单和模型 revision/摘要。版本标签不等于不可变镜像或安全保证；更新时先验证兼容性，再替换部署基线。

Compose 继承镜像的健康检查命令。当前源码构建使用 `/livez` 检查进程存活，已发布的 `v2.7.1` 镜像继续使用自身的 `/health` 检查。需要查看模型状态时访问 `/health`。

正式 Docker 画像默认启用 Kokoro、MOSS-TTS-Nano 与 ZipVoice 的可销毁进程隔离，并将启动预载关闭：Studio 仍默认选择 Kokoro，首次生成时自动唤醒模型。管理后台可开启启动预载、关闭单模型隔离，或开启“空闲后彻底清理”。彻底清理默认关闭，只在模型因空闲卸载成功后且服务完全空闲时退出进程，适合需要清理 CUDA/ONNX Runtime 底层残留的 NAS/GPU 环境；关闭隔离后，主机 RAM 不保证在模型释放时完整回落。

## 持久化目录

所有画像使用同一套持久化目录：

```text
models/       模型资产与下载缓存
prompts/      Voice Profiles 与参考音频
outputs/      输出音频
credentials/  管理员哈希凭据与 API Key
config/       后台运行配置
logs/         日志与诊断资料
```

在 CPU、GPU 和 Legacy GPU 模式之间切换时，请继续挂载同一组数据目录。

## NVIDIA 说明

标准 `gpu` 是 NVIDIA 主路径；在宿主机驱动或 CUDA/cuDNN 组合无法兼容标准镜像时，再使用 `legacy-gpu`。ZipVoice 的实际运行方式可在模型状态中查看，CUDA 不可用时可按配置自动回退 CPU ONNX INT8。

fnOS 用户请参阅 [fnOS / FPK 部署](FNOS_FPK.md)。


普通流式停止保留已加载模型，不按每次取消卸载；故障超时、显式强制释放和空闲卸载分别治理。标准 GPU 在 Tesla P4 的实测范围、legacy 的依赖告警及其他硬件限制见 [依赖安全基线](DEPENDENCY_SECURITY.md)。
