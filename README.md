# AngeVoice

> 面向 NAS、家用服务器和应用接入的自托管中文 TTS 服务。集成 Kokoro v1.1 Chinese、MOSS-TTS-Nano、ZipVoice、CosyVoice 3 和 Ming-Omni，提供 HTTP API、WebSocket 流式、Studio 与参考音色管理。

[English](README_EN.md) | 中文 | [文档目录](docs/README.md)

[![CI](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml/badge.svg)](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml)
[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

**第一次使用** · [Docker 安装](#安装与启动) · [飞牛 fnOS 安装](docs/FNOS_FPK.md) · [连接小智](xiaozhi/QUICKSTART.md) · [调用 API](#api-快速接入)

升级到 2.7.3 前，请查看 [发布说明](docs/RELEASE_NOTES_2.7.3.md)。使用 NVIDIA 显卡时可查阅 [依赖版本与硬件兼容性](docs/DEPENDENCY_SECURITY.md)。

## 安装与启动

先在 NAS 或服务器上运行 `docker compose version`。普通 Docker 部署需要 Docker Engine 和 Compose 插件。建议 **CPU 使用 Compose 2.24.1 或更新版，标准 GPU 和 Legacy GPU 使用 2.33.0 或更新版**。[检查模板兼容性](docs/DEPLOYMENT_PROFILES.md#安装器更新与恢复)。飞牛用户直接用[安装向导](docs/FNOS_FPK.md)。

想装稳定版，请从[最新发行页](https://github.com/AngeVox/AngeVoice/releases/latest)下载该版本的发行 ZIP。下面的在线安装和 Git 命令使用主分支；如果对应版本的镜像尚未发布，会拉取失败。

一键安装和管理都需要 Bash 和 `flock`（通常由 `util-linux` 提供）。下面的在线安装还需要 `curl` 和 Git，更新已有容器请备好 Python 3。

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/AngeVox/AngeVoice/main/scripts/install.sh)
```

也可以先下载源码再启动安装菜单。已有源码时，在项目根目录只运行最后一行：

```bash
git clone https://github.com/AngeVox/AngeVoice.git
cd AngeVoice
bash scripts/install.sh
```

在线安装默认目录为 `/opt/angevoice`，从源码运行则就地安装。安装后用 `AngeVoice` 打开管理菜单，或在安装目录运行 `bash scripts/install.sh --status` 查看状态。停止、重启或卸载容器不会删除数据。

**重建还是升级？** 在原目录运行 `bash scripts/install.sh --reinstall` 会按当前源码重建容器，不会拉取新源码。要更新已跟踪上游分支的 Git 安装，请先[备份数据和本地设置](docs/DEPLOYMENT_PROFILES.md#持久化目录)，再用 `bash scripts/install.sh --dir . --reinstall`，选择原来的模式。[升级和恢复细节](docs/DEPLOYMENT_PROFILES.md#安装器更新与恢复)

如果不使用安装器，也可在源码目录中选择下面一种模式，直接用 Compose 启动。

| 运行模式 | 启动位置 | 默认端口 | 适用场景 |
| --- | --- | --- | --- |
| CPU | `docker/cpu` | `8100` | ARM64，或没有 NVIDIA 显卡的 x86-64 设备 |
| GPU | `docker/gpu` | `8101` | x86-64 设备有 NVIDIA 显卡时优先选 |
| 旧显卡兼容模式 | `docker/legacy-gpu` | `8102` | x86-64 标准 GPU 模式因驱动或运行库不兼容而无法使用时再选 |

两种 GPU 镜像均支持多代 NVIDIA 显卡。可用范围随模型、驱动及运行库而异，详见[显卡兼容范围](docs/DEPENDENCY_SECURITY.md#nvidia-显卡兼容范围)。

4 GB 内存的 ARM64 设备建议先用 Kokoro。CosyVoice 3 和 Ming-Omni 需要更多可用内存，加载时可能因内存不足退出。

ARM64 请手动选 `cpu`，即使检测到 NVIDIA 显卡也是如此。下面以 CPU 为例：

```bash
cd docker/cpu
docker compose up -d
```

模板使用 `maxblack777/angevoice-*:v2.7.3-r1`，发行 ZIP 还固定镜像摘要。拉取失败不会自动改用本地开发构建。x86-64 NVIDIA 主机先尝试标准 GPU；Tesla P4 的实测不代表所有驱动/旧卡兼容。网络较慢时配置可信 Docker registry mirror，核对版本标签或 digest。部署覆盖、持久化及 fnOS 安装见 [Docker 指南](docs/DEPLOYMENT_PROFILES.md)、[fnOS / FPK](docs/FNOS_FPK.md)。

### 用 pip 安装（Python 3.12）

请在 Python 3.12 虚拟环境中安装 [PyPI 修复版](https://pypi.org/project/angevoice/2.7.3.post1/)，以解决首次从魔搭下载 Kokoro 失败的问题。

```bash
python -m pip install "angevoice==2.7.3.post1"
export ANGEVOICE_MODELS_ROOT="$HOME/.angevoice/models"
angevoice serve --host 127.0.0.1 --port 8100
```

每次打开新终端，启动前先设置模型目录，这样普通用户也能把模型下载到自己的主目录。Windows PowerShell 请把 `export` 那一行换成 `$env:ANGEVOICE_MODELS_ROOT = "$HOME/.angevoice/models"`。

在同一台电脑打开 `http://127.0.0.1:8100`，用 Kokoro 试播。pip 包不含模型权重、额外模型的运行库或 GPU 驱动。要在 NAS 上跑，或想更省事地使用其他模型，优先选上面的 Docker 或飞牛安装。详见 [Python 包说明](packaging/pypi/README.md)。

## 首次访问与安全

1. 用电脑浏览器打开 `http://NAS的IP:端口`。例如 GPU 模式可打开 `http://192.168.1.10:8101`。只有在安装 AngeVoice 的机器上才用 `localhost`。
2. 如果页面要求密钥，打开「管理后台 → 访问与安全 → 登录与密钥」，点击「显示密钥」，再回工作台点「输入访问密钥」。首次登录用安装时设置的管理员账号和密码；普通 Docker 未自定义时为 **`admin / admin123`**，请立即修改。自管部署也可在安装目录读取 `credentials/.angevoice-api-key`。
3. 保留示例文字和 Kokoro 默认音色，点「立即生成」。第一次可能需要下载并加载模型。听到声音后，在播放器旁点「下载」保存 WAV。

浏览器会记住访问权限，管理员更换访问密钥后需要重新输入。公网开放前先改默认密码，再按[安全说明](docs/SECURITY.md)配置访问密钥、HTTPS 和受信反向代理。

反代会重写后端 Host 时，在后台「访问与安全 → 网页访问」添加浏览器看到的外部 HTTPS 来源，例如 `https://voice.example.com`。也可通过 `KOKORO_BROWSER_ALLOWED_ORIGINS` 设置。具体步骤见 [HTTPS 反代排查](docs/TROUBLESHOOTING.md#https-反代下浏览器请求-403)。

升级或切换模式前，请备份 **models、prompts、outputs、credentials、config、logs**。Docker 用户还要保留 `docker/angevoice.local.env` 和[各模式的 `.env` 与 Compose 覆盖文件](docs/DEPLOYMENT_PROFILES.md#持久化目录)（如有）。不要把真实凭据写入公开 ENV、日志或截图；不要加载不可信 `.pt`/checkpoint。旧 GPU 依赖仍有已知告警，详见 [安全说明](docs/SECURITY.md)。

## 模型与能力

| 模型 ID | 用途 | 参考条件 |
| --- | --- | --- |
| `kokoro` | 预置中文音色、交互默认模型 | Kokoro `.pt` 音色，不使用参考录音克隆 |
| `moss` | 预置音色与参考音频克隆 | 清晰单人录音；中英混合仍有已知质量限制 |
| `zipvoice` | 参考克隆与长文本 | 录音及对应文本，或已保存音色 |
| `cosyvoice3`（权重按需下载） | 克隆音色，支持分句播放 | 录音及对应文本，或已保存音色 |
| `ming-omni`（权重按需下载） | 朗读、克隆、生成音乐和音效，或尝试生成带背景的人声（实验性） | [按任务选择输入内容](docs/MODEL_RUNTIME.md#使用-ming-omni)，正式镜像已内置运行库 |

首次使用 CosyVoice 3 或 Ming-Omni，在「管理后台 → 模型管理」点「下载到服务器」。校验后自动保存到模型目录。离线安装可选[手动下载](docs/MODEL_RUNTIME.md#按需下载权重)。

Ming-Omni 独立音效建议用英文描述。中文输入可能生成杂音或无关声音，可在工作台点「转成英文」并核对结果。

Docker 和飞牛默认启用五个模型，第一次试听用 Kokoro。CosyVoice 3 和 Ming-Omni 的运行库已随镜像安装，只需下载你要用的模型权重。

**用显卡还是 CPU？** 标准 GPU（CUDA 12.6）和 Legacy GPU（CUDA 11.8）默认都让五个模型使用显卡。MOSS 和 ZipVoice 在显卡不可用时可自动改用 CPU。CosyVoice 3 和 Ming-Omni 也支持 CPU，但为减小镜像体积，两种 GPU 镜像都没再放入这两套 CPU 运行库，因此不会自动切到 CPU。想用 CPU 合成，请选 **CPU 镜像**。生成后可在管理后台查看[实际运行设备](docs/MODEL_RUNTIME.md#查看正在使用-cpu-还是-gpu)。

**只用 CPU 时，CosyVoice 3 和 Ming-Omni 建议关闭「边生成边播放」，等整段生成后再收听或下载**。需要快速对话时先试 Kokoro。[模型选择与使用](docs/MODEL_RUNTIME.md) · [不同设备的合成速度](docs/NATIVE_TTS_BENCHMARK.md) · [长文本合成超时](docs/TROUBLESHOOTING.md#长文本生成到一半就超时)

容器内存上限默认是 0（不另设上限）。需要限制内存时，在飞牛向导里填 GiB 数，或在 [Docker 部署设置](docs/DEPLOYMENT_PROFILES.md#容器内存上限)里设置 `ANGEVOICE_MEMORY_LIMIT`，然后重建容器。上限要能容纳模型加载时的峰值。

飞牛向导默认优先使用魔搭。普通 Docker 安装中，Kokoro/MOSS 的下载源默认是 `ANGEVOICE_MODEL_SOURCE=auto`：先探测 Hugging Face 与 ModelScope 的可达性，无法据此确定优先源时再参考地区。设为 `huggingface` 或 `modelscope` 表示优先使用该源；失败时仍可尝试已配置的备用仓库。CosyVoice 3 和 Ming-Omni 也支持这两个来源，见[按需下载权重](docs/MODEL_RUNTIME.md#按需下载权重)。

ZipVoice 单独从 Hugging Face 下载，不跟随自动选源。离线使用前先备齐所需模型，再设 `ANGEVOICE_MODEL_SOURCE=offline` 和 `ZIPVOICE_DOWNLOAD_ENABLED=false`。迁移 ZipVoice 时，复制自己已验证的整个 `models/zipvoice/` 目录，包含原始 `assets_status.json`，不要只拷权重。[离线迁移与校验失败处理](docs/TROUBLESHOOTING.md#zipvoice-离线迁移)

想让 MOSS、ZipVoice、CosyVoice 3 和 Ming-Omni 复用同一音色？上传或录制一段 3–7 秒的单人 WAV，页面上有原文框时先填好原文。点「保存到共用库」，填写音色名称，按需补上原文。共用音色 ID 由工作台自动生成。这份录音和原文会与本服务的其他用户共享，请先取得授权。网页录音需要 HTTPS 或本机 localhost。[选择与保存音色](docs/MODEL_RUNTIME.md#保存和复用音色)

Docker 和 fnOS 会在第一次生成时加载模型。点击「停止」后可以修改文字重新生成；中止独立进程中的任务后，下次生成可能需要重新加载模型。GPU 或 NAS 上建议保持一个服务进程，以免多次加载模型。[Docker 设置](docs/DEPLOYMENT_PROFILES.md)

![在 Studio 选择 Kokoro 模型和内置音色](docs/assets/studio-model-switch.png)

![在 Studio 上传 ZipVoice 参考录音并填写对应原文](docs/assets/studio-voice-clone.png)

**NAS 同时跑着其他服务？** 在「管理后台 → 设置 → 资源限制」调低 CPU 使用目标，保存后等任务结束再重启服务。Docker 和飞牛默认目标是 80%，填 0 只取消应用自身的限制。一键安装会在支持时自动设置容器配额；手动 Compose 和飞牛需按核数另设硬上限。修改硬上限要重建容器，只重启不生效。[CPU 与空闲回收](docs/MODEL_RUNTIME.md#cpu-与空闲回收)

## API 快速接入

[批量导出 ZIP](docs/API_REFERENCE.md#批量-zip-合成)时，整个 JSON 请求默认最多 2 MiB。收到 HTTP 413 就把条目拆成几批再发。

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

`/health` 报告模型状态，`ok` 和 `idle` 均可服务，`idle` 包括未预载和空闲卸载。从 `v2.7.2` 起，镜像每 30 秒通过 `/livez` 检查 HTTP 进程，启动宽限为 300 秒。`v2.7.1` 镜像使用 `/health`。

| 入口 | 用途 |
| --- | --- |
| `/api-docs`、`/docs`、`/redoc` | 调用示例、Swagger、ReDoc |
| `/v1/models`、`/v1/audio/voices`、`/v1/tts/capabilities` | 模型、音色及能力发现 |
| `/v1/audio/speech`、`/api/tts` | JSON 合成、multipart 参考克隆 |
| `/ws/v1/tts` | 流式首包使用 `text`，支持 JSON/base64 或 binary 音频 |
| `/v1/voice-profiles` | 通用保存音色管理 |

临时上传参考录音时，ZipVoice、CosyVoice 3 和 Ming-Omni 普通语音克隆需填写录音原文 `prompt_text`；Ming-Omni 的带背景语音只从录音提取音色，不用填原文。MP3、OGG Opus、M4A 需要 FFmpeg 转码开关；WS 使用 PCM/WAV 分包。完整字段、认证和错误见 [API 参考](docs/API_REFERENCE.md)，阅读器集成见 [接入指南](docs/ANGE_READER_BACKEND_ADAPTER.md)。

遇到多音字误读，可在 Kokoro 或 ZipVoice 的合成正文中把汉字换成拼音标记，例如 `录音的时<chang2>约三秒。`。[手动指定读音](docs/MODEL_RUNTIME.md#手动指定读音)

## 小智与开发

第一次连接请看[小智快速指南](xiaozhi/QUICKSTART.md)。[小智安装脚本和智控台预设](xiaozhi/README.md)目前提供 Kokoro、MOSS 和 ZipVoice。CosyVoice 3 和 Ming-Omni 请用 Studio 或 API。

从源码开发可使用 Python 3.11–3.13。Python 模块名为 `kokoro_tts`，命令行入口为 `angevoice` 或 `kokoro-tts`。贡献代码时可参考 [运行测试](docs/TESTING.md)、[架构说明](docs/ARCHITECTURE.md)和 [新增模型](docs/NEW_MODEL_ADAPTER_GUIDE.md)。

## 限制与许可

AngeVoice 集成已有模型，不重新训练模型；语言、音色与质量受上游能力限制。「边生成边播放」会先提交完整文本，再陆续播放音频。Ming-Omni 提示「已切换为分句播放」时，只是改变了[播放方式](docs/MODEL_RUNTIME.md#流式播放与首次等待)，没有切到 CPU。问题定位见 [排障手册](docs/TROUBLESHOOTING.md)，MOSS 调优见 [音频质量](docs/MOSS_AUDIO_QUALITY.md)。

框架按 [Apache License 2.0](LICENSE) 发布。五个模型、运行库和其他资源各有自己的许可证。分发时保留 [NOTICE](NOTICE)、[第三方声明](THIRD_PARTY_NOTICES.md)、[致谢](ACKNOWLEDGEMENTS.md)和上游许可证；详情见 [许可证说明](docs/LICENSE_COMPLIANCE.md)。
