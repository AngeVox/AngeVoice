# AngeVoice

> 面向 NAS、家用服务器和应用接入的自托管中文 TTS 服务。集成 Kokoro v1.1 Chinese、MOSS-TTS-Nano 和 ZipVoice，提供 HTTP API、WebSocket 流式、Studio 与参考音色管理。

[English](README_EN.md) | 中文 | [文档目录](docs/README.md)

[![CI](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml/badge.svg)](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml)
[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

**第一次使用** · [Docker 安装](#安装与启动) · [飞牛 fnOS 安装](docs/FNOS_FPK.md) · [连接小智](xiaozhi/QUICKSTART.md) · [调用 API](#api-快速接入)

升级到 2.7.2 前，请查看 [发布说明](docs/RELEASE_NOTES_2.7.2.md)。使用 NVIDIA 显卡时可查阅 [依赖版本与硬件兼容性](docs/DEPENDENCY_SECURITY.md)。

## 安装与启动

在安装 AngeVoice 的 NAS 或服务器上运行下方命令，需要 Docker 和 Docker Compose V2。安装菜单会帮助你选择 CPU 或 NVIDIA GPU 模式。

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

查看状态、停止或重启时不会更新源码。升级会保留本地配置和持久化数据。切换运行模式失败时，安装器会尝试恢复旧容器。[升级和恢复细节](docs/DEPLOYMENT_PROFILES.md#安装器更新与恢复)

也可进入下表对应目录，直接用 Compose 启动。

| 运行模式 | 启动位置 | 默认端口 | 适用场景 |
| --- | --- | --- | --- |
| CPU | `docker/cpu` | `8100` | 没有 NVIDIA 显卡 |
| GPU | `docker/gpu` | `8101` | 有 NVIDIA 显卡时优先选 |
| 旧显卡兼容模式 | `docker/legacy-gpu` | `8102` | 标准 GPU 模式无法正常运行 |

```bash
cd docker/gpu
docker compose up -d
```

模板使用 `maxblack777/angevoice-*:v2.7.2`。NVIDIA 主机先尝试标准 GPU；Tesla P4 的实测不代表所有驱动/旧卡兼容。网络较慢时配置可信 Docker registry mirror，核对版本标签或 digest。部署覆盖、持久化及 fnOS 安装见 [Docker 指南](docs/DEPLOYMENT_PROFILES.md)、[fnOS / FPK](docs/FNOS_FPK.md)。

## 首次访问与安全

1. 用电脑浏览器打开 `http://NAS的IP:端口`。例如 GPU 模式可打开 `http://192.168.1.10:8101`。只有在安装 AngeVoice 的机器上才用 `localhost`。
2. 如果页面要求密钥，打开「管理后台 → 访问与安全 → 登录与密钥」，点击「显示密钥」，再回工作台点「输入访问密钥」。Docker 默认首次登录为 **`admin / admin123`**。自管部署也可在安装目录读取 `credentials/.angevoice-api-key`。
3. 保留示例文字和 Kokoro 默认音色，点「立即生成」。第一次可能需要下载并加载模型。听到声音后，在播放器旁点「下载」保存 WAV。

浏览器会记住访问权限，管理员更换访问密钥后需要重新输入。公网开放前先改默认密码，再按[安全说明](docs/SECURITY.md)配置访问密钥、HTTPS 和受信反向代理。

反代会重写后端 Host 时，在后台「访问与安全 → 网页访问」添加浏览器看到的外部 HTTPS 来源，例如 `https://voice.example.com`。也可通过 `KOKORO_BROWSER_ALLOWED_ORIGINS` 设置。具体步骤见 [HTTPS 反代排查](docs/TROUBLESHOOTING.md#https-反代下浏览器请求-403)。

升级或切换画像保留 **models、prompts、outputs、credentials、config、logs**。不要把真实凭据写入公开 ENV、日志或截图；不要加载不可信 `.pt`/checkpoint。旧 GPU 依赖仍有已知告警，详见 [安全说明](docs/SECURITY.md)。

## 模型与能力

| 模型 ID | 用途 | 参考条件 |
| --- | --- | --- |
| `kokoro` | 预置中文音色、交互默认模型 | Kokoro `.pt` 音色，不使用参考录音克隆 |
| `moss` | 预置音色与参考音频克隆 | 清晰单人录音；中英混合仍有已知质量限制 |
| `zipvoice` | 参考克隆与长文本 | 录音及对应文本，或已保存 Voice Profile |

Kokoro/MOSS 的下载源默认是 `ANGEVOICE_MODEL_SOURCE=auto`：先探测 Hugging Face 与 ModelScope 的可达性，无法据此确定优先源时再参考地区。设为 `huggingface` 或 `modelscope` 表示优先使用该源；失败时仍可尝试已配置的备用仓库。

ZipVoice 使用独立的 Hugging Face 资产清单和下载开关，不随上述自动选源切换。离线准备应分别设置 `ANGEVOICE_MODEL_SOURCE=offline` 和 `ZIPVOICE_DOWNLOAD_ENABLED=false`，并预置完整、可校验的资产；这些开关不是整个进程的网络隔离保证。路径与来源排查见 [排障手册](docs/TROUBLESHOOTING.md)。

Studio 支持上传或录制参考音频、保存音色以及边生成边播放。网页录音需要 HTTPS 或本机 localhost。API 支持 OpenAI 风格合成、批量下载和请求状态查询。[选择模型与使用音色](docs/MODEL_RUNTIME.md)

Docker 和 fnOS 会在第一次生成时加载模型。点击「停止」后可以修改文字重新生成，已加载的模型会保留。GPU 或 NAS 上建议保持一个服务进程，以免多次加载模型。[Docker 设置](docs/DEPLOYMENT_PROFILES.md)

![在 Studio 选择 Kokoro 模型和内置音色](docs/assets/studio-model-switch.png)

![在 Studio 上传 ZipVoice 参考录音并填写对应原文](docs/assets/studio-voice-clone.png)

## API 快速接入

在工作台点「API 文档」即可复制已填好访问地址的示例。下面也可手动运行，把地址和访问密钥换成自己的。

```bash
BASE_URL=http://192.168.1.10:8101
curl --fail --silent --show-error "$BASE_URL/v1/audio/speech" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @- --output output.wav <<'JSON'
{"model":"kokoro","input":"你好世界","voice":"zm_010","response_format":"wav"}
JSON
```

`/health` 报告模型状态，`ok` 和 `idle` 均可服务，`idle` 包括未预载和空闲卸载。`v2.7.2` 镜像每 30 秒通过 `/livez` 检查 HTTP 进程，启动宽限为 300 秒。`v2.7.1` 镜像使用 `/health`。

| 入口 | 用途 |
| --- | --- |
| `/api-docs`、`/docs`、`/redoc` | 调用示例、Swagger、ReDoc |
| `/v1/models`、`/v1/audio/voices`、`/v1/tts/capabilities` | 模型、音色及能力发现 |
| `/v1/audio/speech`、`/api/tts` | JSON 合成、multipart 参考克隆 |
| `/ws/v1/tts` | 流式首包使用 `text`，支持 JSON/base64 或 binary 音频 |
| `/v1/voice-profiles` | 通用保存音色管理 |

ZipVoice 临时克隆须提供与录音对应的 `prompt_text`。MP3、OGG Opus、M4A 需要 FFmpeg 转码开关；WS 使用 PCM/WAV 分包。完整字段、认证和错误见 [API 参考](docs/API_REFERENCE.md)，阅读器集成见 [接入指南](docs/ANGE_READER_BACKEND_ADAPTER.md)。

遇到多音字误读，可在 Kokoro 或 ZipVoice 的合成正文中把汉字换成拼音标记，例如 `录音的时<chang2>约三秒。`。[手动指定读音](docs/MODEL_RUNTIME.md#手动指定读音)

## 小智与开发

第一次连接请走[小智快速指南](xiaozhi/QUICKSTART.md)。已有部署可查看[适配器参数和智控台预设](xiaozhi/README.md)。

从源码开发可使用 Python 3.11–3.13。Python 模块名为 `kokoro_tts`，命令行入口为 `angevoice` 或 `kokoro-tts`。贡献代码时可参考 [运行测试](docs/TESTING.md)、[架构说明](docs/ARCHITECTURE.md)和 [新增模型](docs/NEW_MODEL_ADAPTER_GUIDE.md)。

## 限制与许可

AngeVoice 集成已有模型，不重新训练模型；语言、音色与质量受上游能力限制。流式为分段/小包输出，不承诺 token 级实时生成。关闭隔离时原生 RAM/VRAM 仅尽力释放；有限测试不保证长期无泄漏。问题定位见 [排障手册](docs/TROUBLESHOOTING.md)，MOSS 调优见 [音频质量](docs/MOSS_AUDIO_QUALITY.md)。

框架按 [Apache License 2.0](LICENSE) 发布。Kokoro、MOSS-TTS-Nano 与 ZipVoice 保留上游署名，其他运行时资产按各自许可证使用。分发时保留 [NOTICE](NOTICE)、[第三方声明](THIRD_PARTY_NOTICES.md)、[致谢](ACKNOWLEDGEMENTS.md)和上游许可证；详情见 [许可证说明](docs/LICENSE_COMPLIANCE.md)。
