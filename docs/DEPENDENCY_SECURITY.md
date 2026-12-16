# 依赖版本、硬件兼容性与安全

## 从源码构建时使用的依赖

源码支持 Python 3.11–3.13，三种镜像构建默认使用 3.12.16。Python 3.10 已结束上游支持。标准 GPU 使用 CUDA 12.6 / Torch 2.13.0，legacy GPU 使用 CUDA 11.8 / Torch 2.6.0。Tesla P4 优先使用已通过真机验证的标准 GPU 组合。

构建和测试约束中的主要版本为 filelock 4.3.3、setuptools 84.1.0、certifi 2026.10.18、opentelemetry-api 1.45.2、NumPy 2.2.6 和 Safetensors 0.6.2。测试依赖包含哈希校验。

PyPI 上的 Kokoro/Misaki 0.9.4 声明 Python `<3.13`。三个受支持的 Python 版本使用同一组具备 3.13 支持的上游提交，通过提交 ID 和归档 SHA256 固定来源。

- [Kokoro dfb907a](https://github.com/hexgrad/kokoro/commit/dfb907a02bba8152ca444717ca5d78747ccb4bec)
- [Misaki fba1236](https://github.com/hexgrad/misaki/commit/fba1236595f2d2bf21d414ba6e57d25256afada3)

Python 3.13 的 ZipVoice extra 安装 `audioop-lts`，补齐从标准库移除的 audioop。该依赖组合的验证覆盖 Linux 三个 Python 版本的 CPU 三模型 HTTP/WS、Python 3.12.16 的 Tesla P4 标准 GPU 三模型，以及隔离 HTTPS/WSS。Windows 三个 Python 版本完成了 Kokoro 合成；ARM64、全音色及长期负载仍需验证。

修复依据：[filelock](https://github.com/tox-dev/filelock/releases/tag/4.3.3)、[setuptools](https://github.com/advisories/GHSA-xmj3-9gf7-h52w)、[certifi](https://github.com/advisories/GHSA-6q48-6c7w-9gw2)、[OpenTelemetry API](https://github.com/advisories/GHSA-mf5v-w3w3-f6cg)、[Python 生命周期](https://devguide.python.org/versions/)。上述修复不代表 legacy Torch 或系统库的历史告警已全部消除。

## v2.7.0–v2.7.1 镜像中的依赖

下表是 v2.7.0 和 v2.7.1 使用的依赖配置。请通过镜像摘要和实装版本核对部署是否包含后续安全更新。

| 构建画像 | Torch / TorchAudio | CUDA | TorchCodec | Transformers |
| --- | --- | --- | --- | --- |
| CPU | 2.13.0 / 2.11.0 | CPU | 0.13.0 | 5.10.4 |
| GPU | 2.13.0 / 2.11.0 | 12.6 | 0.13.0 CPU | 5.11.0 |
| legacy-gpu | 2.6.0 / 2.6.0 | 11.8 | 旧 TorchAudio 音频链 | 5.11.0 |

TorchAudio 2.11 支持 Torch 2.13，音频读写使用 TorchCodec 和 FFmpeg。标准 GPU 镜像包含 CPU 版 TorchCodec、ONNX Runtime 1.20.2 和 cuDNN 9.10.2.21。完整版本以 `docker/constraints-gpu.lock` 为准。三种镜像使用 setuptools 83.0.0 与 wheel 0.48.0。

资料：[TorchAudio 官方矩阵](https://docs.pytorch.org/audio/stable/installation.html)、[TorchCodec 兼容表](https://github.com/meta-pytorch/torchcodec#compatibility-with-torch-versions)、[ONNX Runtime CUDA 依赖](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)、[setuptools 更新](https://setuptools.pypa.io/en/stable/history.html#v83-0-0)。

## Python 与模型资产风险

以下公告来自 2026-10-11 对已安装 Python 依赖的查询。PyPI 和 OSV 当时没有为 CPU 与标准 GPU 的包清单返回公告。针对旧版 GPU 的 Torch 2.6，OSV 报告了 19 条不同的公告，PyPI 未返回对应记录。检查自己的安装时，请以镜像内的实际包版本和最新安全公告为准。

| 公告 | 影响 | Torch 2.13 | legacy Torch 2.6 |
| --- | --- | --- | --- |
| [GHSA-53q9-r3pm-6pq6](https://github.com/advisories/GHSA-53q9-r3pm-6pq6) | weights_only 反序列化代码执行 | 越过受影响范围 | 越过受影响范围 |
| [GHSA-63cw-57p8-fm3p](https://github.com/pytorch/pytorch/security/advisories/GHSA-63cw-57p8-fm3p) | 恶意 checkpoint 绕过 weights_only | 越过受影响范围 | 保留告警 |
| [GHSA-rrmf-rvhw-rf47](https://github.com/advisories/GHSA-rrmf-rvhw-rf47) | jit.script 内存破坏 | 越过受影响范围 | 保留告警 |

模型权重须来自可信来源并通过既有完整性校验。ZipVoice vendor 显式使用 `weights_only=False`，Torch 升级不会使此路径成为安全反序列化；不得将不可信权重放入可加载模型目录。第一方来源日志只输出固定操作摘要，不能保证第三方 SDK 自行输出的日志不含敏感信息。

## 系统组件

Dockerfile 在实际导入和音频 I/O 检查前更新发行版系统组件；GPU 仅使用 Ubuntu 主来源，排除 NVIDIA 附加来源，保留 CUDA/cuDNN/NCCL 运行库。更新不执行 dist-upgrade，也不跨发行版混装组件。需要新安全补丁时应重新执行这一构建层，不能仅复用旧 Docker 缓存。

2026-10-03 的 Trivy 0.75.0 全量 OS 基线和更新后复扫保留全部严重度及未修复记录。已更新当前发行版提供补丁的组件；仍有 FFmpeg、系统库等上游告警，不能宣称镜像无漏洞。GPU 报告中的大量内核公告归于 `linux-libc-dev` 头文件包，容器实际使用宿主机内核，主机补丁需单独核对。CPU 的 CVE-2026-6653 被 NVD 标为 Critical，而 Debian 标为 Minor/no-dsa；[Debian 状态](https://security-tracker.debian.org/tracker/CVE-2026-6653)不等于该风险消失。

## 已测试的模型与硬件

从 2.7.3 起，Legacy GPU 的五个模型默认请求 CUDA。MOSS 和 ZipVoice 可在 CUDA 不可用时回退到 CPU。生成后请在管理后台查看实际设备。如果已为旧版设置 CPU，升级后请检查环境变量和 Compose 覆盖文件。

在 Tesla P4（驱动 580.142）和 GeForce RTX 3070（驱动 621.24，Docker Desktop）上，同一份 2.7.3 Legacy GPU 候选镜像通过了五个模型的 HTTP 短文、长文和 WebSocket 合成测试。两台设备上的推理均使用 CUDA，未回退到 CPU。这些结果仅覆盖上述显卡和驱动组合。

历史测试使用 2.7.0 镜像，覆盖 Kokoro、MOSS 和 ZipVoice 的 P4 合成、取消与恢复，以及 HTTPS、WSS 和浏览器会话。实际部署时，请用自己的反向代理和证书测试登录和合成。CPU 模式中的 ZipVoice 使用 ONNX INT8。

MOSS 的中英混合效果受模型能力限制。对读音、真人克隆或长时间运行有要求时，请用目标设备、实际文本和参考录音试听并测试。其他 GPU 和 ARM64 设备需要单独验证。

## 版本与更新策略

为了方便回退，请记录源码标签、镜像摘要、安装的依赖版本和模型版本。升级时先核对目标硬件和依赖，再试跑常用模型、输出格式和克隆音色。使用旧版 GPU 模式时，请定期查看已知告警和可用更新。
