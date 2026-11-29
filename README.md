# AngeVoice

> 面向 NAS、家用服务器和应用接入的自托管中文 TTS 服务。集成 Kokoro v1.1 Chinese、MOSS-TTS-Nano 和 ZipVoice，提供 HTTP API、WebSocket 流式、Studio 与参考音色管理。

[English](README_EN.md) | 中文 | [文档目录](docs/README.md)

[![CI](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml/badge.svg)](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml)
[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

2.7.1 的升级条件和行为变化见 [发布说明](docs/RELEASE_NOTES_2.7.1.md)。[依赖安全基线](docs/DEPENDENCY_SECURITY.md)说明旧 GPU 告警和硬件验证范围。

## 安装与启动

需要 Docker 与 Docker Compose V2。交互式安装脚本检测运行环境并选择画像：

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/AngeVox/AngeVoice/main/scripts/install.sh)
```

已有源码目录时可就地安装：

```bash
git clone https://github.com/AngeVox/AngeVoice.git
cd AngeVoice
bash scripts/install.sh
```

安装脚本提供 `AngeVoice` 菜单及 `scripts/install.sh --status/--restart/--stop/--uninstall`。远程安装默认目录为 `/opt/angevoice`；就地安装使用当前源码目录。卸载容器不删除持久化数据。

也可直接使用 Compose：

| 画像 | 启动位置 | 默认访问地址 | 选择依据 |
| --- | --- | --- | --- |
| CPU | `docker/cpu` | `http://localhost:8100` | 无 NVIDIA GPU；三模型 CPU 路径 |
| GPU | `docker/gpu` | `http://localhost:8101` | NVIDIA 主路径，CUDA 不可用时按模型策略回退 |
| Legacy GPU | `docker/legacy-gpu` | `http://localhost:8102` | 标准 GPU 无法可靠运行时的 CUDA 11.8 兼容选择 |

```bash
cd docker/gpu
docker compose up -d
```

模板使用 `maxblack777/angevoice-*:v2.7.1`。NVIDIA 主机先尝试标准 GPU；Tesla P4 的实测不代表所有驱动/旧卡兼容。网络较慢时配置可信 Docker registry mirror，核对版本标签或 digest。部署覆盖、持久化及 fnOS 安装见 [Docker 指南](docs/DEPLOYMENT_PROFILES.md)、[fnOS / FPK](docs/FNOS_FPK.md)。

## 首次访问与安全

打开 Studio `/` 和管理后台 `/admin`。Docker 首次管理员凭据是 **`admin / admin123`**，公网开放前必须改密、配置 API key、TLS 和受信反向代理。修改后凭据以 PBKDF2 哈希保存在 `credentials/`；管理员用户名支持中文。

Docker 默认 `KOKORO_API_KEY=auto`。从管理后台获取 key，或读取安装目录的 `credentials/.angevoice-api-key`，在 Studio 设置中输入。Studio 使用 HttpOnly 签名 Cookie 记住访问，刷新或重新打开无需重新填写有效 key；原始 key 不存入 localStorage。轮换 key 后旧会话失效。

反代会重写后端 Host 时，在后台「配置 → 运行配置 → 安全访问」添加浏览器看到的外部 HTTPS 来源，例如 `https://voice.example.com`。也可通过 `KOKORO_BROWSER_ALLOWED_ORIGINS` 设置。具体步骤见 [HTTPS 反代排查](docs/TROUBLESHOOTING.md#https-反代下浏览器请求-403)。

升级或切换画像保留 **models、prompts、outputs、credentials、config、logs**。不要把真实凭据写入公开 ENV、日志或截图；不要加载不可信 `.pt`/checkpoint。旧 GPU 依赖仍有已知告警，详见 [安全说明](docs/SECURITY.md)。

## 模型与能力

| 模型 ID | 用途 | 参考条件 |
| --- | --- | --- |
| `kokoro` | 预置中文音色、交互默认模型 | Kokoro `.pt` 音色，不使用参考录音克隆 |
| `moss` | 预置音色与参考音频克隆 | 清晰单人录音；中英混合仍有已知质量限制 |
| `zipvoice` | 参考克隆与长文本 | 录音及对应文本，或已保存 Voice Profile |

Kokoro/MOSS 的下载源默认是 `ANGEVOICE_MODEL_SOURCE=auto`：先探测 Hugging Face 与 ModelScope 的可达性，无法据此确定优先源时再参考地区。设为 `huggingface` 或 `modelscope` 表示优先使用该源；失败时仍可尝试已配置的备用仓库。

ZipVoice 使用独立的 Hugging Face 资产清单和下载开关，不随上述自动选源切换。离线准备应分别设置 `ANGEVOICE_MODEL_SOURCE=offline` 和 `ZIPVOICE_DOWNLOAD_ENABLED=false`，并预置完整、可校验的资产；这些开关不是整个进程的网络隔离保证。路径与来源排查见 [排障手册](docs/TROUBLESHOOTING.md)。

Studio 支持浏览器录音、上传、Profile 保存/试听/删除、流式播放和停止。浏览器录音需要 HTTPS 或 localhost。API 提供 OpenAI 风格合成、批量 ZIP、base64 音频响应、请求状态、缓存与资源诊断。

三模型在 Docker/fnOS 默认隔离运行、按需加载。**普通停止保留已加载模型**，不会每次停止后重新加载；模型切换、空闲卸载、强制释放和故障超时分别处理。正在运行的原生任务可能需要时间返回。多 Uvicorn worker 各自加载模型，GPU/NAS 建议保持 1。

![Studio 模型切换](docs/assets/studio-model-switch.png)

![Studio 参考音频克隆](docs/assets/studio-voice-clone.png)

## API 快速接入

```bash
BASE_URL=http://localhost:8101
curl "$BASE_URL/health"
curl -X POST "$BASE_URL/v1/audio/speech" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"kokoro","input":"你好世界","voice":"zm_010","response_format":"wav"}' \
  --output output.wav
```

`/health` 报告模型状态，`ok` 和 `idle` 均可服务，`idle` 包括未预载和空闲卸载。从当前源码构建的镜像每 30 秒通过 `/livez` 检查 HTTP 进程，启动宽限为 300 秒。已发布的 `v2.7.1` 镜像仍使用 `/health`。

| 入口 | 用途 |
| --- | --- |
| `/api-docs`、`/docs`、`/redoc` | 调用示例、Swagger、ReDoc |
| `/v1/models`、`/v1/audio/voices`、`/v1/tts/capabilities` | 模型、音色及能力发现 |
| `/v1/audio/speech`、`/api/tts` | JSON 合成、multipart 参考克隆 |
| `/ws/v1/tts` | 流式首包使用 `text`，支持 JSON/base64 或 binary 音频 |
| `/v1/voice-profiles` | 通用保存音色管理 |

ZipVoice 临时克隆须提供与录音对应的 `prompt_text`。MP3、OGG Opus、M4A 需要 FFmpeg 转码开关；WS 使用 PCM/WAV 分包。完整字段、认证和错误见 [API 参考](docs/API_REFERENCE.md)，阅读器集成见 [接入指南](docs/ANGE_READER_BACKEND_ADAPTER.md)。

## 小智与开发

小智适配器、安装脚本和智控台数据库预设位于 [xiaozhi](xiaozhi/README.md)。新增挂载需重建 server 容器；带智控台时不要混写本地 TTS 配置。ZipVoice 参考录音需同时配置实际朗读文本。

开发环境支持 Python 3.11–3.13。发行包名为 `angevoice`，Python import 包名仍为 `kokoro_tts`，CLI 同时支持 `angevoice` 和 `kokoro-tts`。安装、测试锁与质量门禁见 [测试指南](docs/TESTING.md)；职责和新模型接入分别见 [架构说明](docs/ARCHITECTURE.md)、[Adapter 指南](docs/NEW_MODEL_ADAPTER_GUIDE.md)。

## 限制与许可

AngeVoice 集成已有模型，不重新训练模型；语言、音色与质量受上游能力限制。流式为分段/小包输出，不承诺 token 级实时生成。关闭隔离时原生 RAM/VRAM 仅尽力释放；有限测试不保证长期无泄漏。问题定位见 [排障手册](docs/TROUBLESHOOTING.md)，MOSS 调优见 [音频质量](docs/MOSS_AUDIO_QUALITY.md)。

框架按 [Apache License 2.0](LICENSE) 发布。Kokoro、MOSS-TTS-Nano 与 ZipVoice 保留上游署名，其他运行时资产按各自许可证使用。分发时保留 [NOTICE](NOTICE)、[第三方声明](THIRD_PARTY_NOTICES.md)、[致谢](ACKNOWLEDGEMENTS.md)和上游许可证；详情见 [许可证说明](docs/LICENSE_COMPLIANCE.md)。
