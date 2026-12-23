# 依赖版本、硬件兼容性与安全

## 从源码构建时使用的依赖

源码支持 Python 3.11–3.13，三种镜像构建默认使用 3.12.16。Python 3.10 已结束上游支持。标准 GPU 使用 CUDA 12.6 / Torch 2.13.0，legacy GPU 使用 CUDA 11.8 / Torch 2.6.0。默认建议先尝试标准 GPU 模式；驱动或运行库不匹配时，再考虑 Legacy。

构建和测试约束中的主要版本为 filelock 4.3.3、setuptools 84.1.0、certifi 2026.10.18、opentelemetry-api 1.45.2、NumPy 2.2.6 和 Safetensors 0.8.0。测试依赖包含哈希校验。

PyPI 上的 Kokoro/Misaki 0.9.4 声明 Python `<3.13`。三个受支持的 Python 版本使用同一组具备 3.13 支持的上游提交，通过提交 ID 和归档 SHA256 固定来源。

- [Kokoro dfb907a](https://github.com/hexgrad/kokoro/commit/dfb907a02bba8152ca444717ca5d78747ccb4bec)
- [Misaki fba1236](https://github.com/hexgrad/misaki/commit/fba1236595f2d2bf21d414ba6e57d25256afada3)

使用 Python 3.13 安装 ZipVoice 可选依赖时，会同时安装 `audioop-lts`，补齐标准库移除的音频处理功能。源码安装按操作系统、架构和 Python 版本选择 Piper 安装包，并校验 SHA-256。Docker 使用单独从源码构建的 Piper 组件。

三种 Docker 镜像都预装 [spaCy 英文模型 3.8.0](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.8.0)。[安装文件与摘要](../requirements/english-model.lock)在三个版本间共用。依赖约束只固定列出的包，系统更新和其他间接依赖仍可能变化。需要重现相同部署时，请保留镜像摘要。

修复依据：[filelock](https://github.com/tox-dev/filelock/releases/tag/4.3.3)、[setuptools](https://github.com/advisories/GHSA-xmj3-9gf7-h52w)、[certifi](https://github.com/advisories/GHSA-6q48-6c7w-9gw2)、[OpenTelemetry API](https://github.com/advisories/GHSA-mf5v-w3w3-f6cg)、[Python 生命周期](https://devguide.python.org/versions/)。上述修复不代表 legacy Torch 或系统库的历史告警已全部消除。

## v2.7.3 镜像中的依赖

CPU、标准 GPU 和 Legacy GPU 均固定使用 Transformers 5.25.0、Tokenizers 0.23.3、Hugging Face Hub 2.8.0 和 Kernels 0.19.3。Transformers 5.25.0 修复了其独立推理服务的[模型加载权限问题](https://github.com/advisories/GHSA-p9cj-vqc4-6qf6)。AngeVoice 使用自己的语音服务。

## v2.7.0–v2.7.1 镜像中的依赖

下表是 v2.7.0 和 v2.7.1 使用的依赖配置。请通过镜像摘要和实装版本核对部署是否包含后续安全更新。

| 构建画像 | Torch / TorchAudio | CUDA | TorchCodec | Transformers |
| --- | --- | --- | --- | --- |
| CPU | 2.13.0 / 2.11.0 | CPU | 0.13.0 | 5.10.4 |
| GPU | 2.13.0 / 2.11.0 | 12.6 | 0.13.0 CPU | 5.11.0 |
| legacy-gpu | 2.6.0 / 2.6.0 | 11.8 | 旧 TorchAudio 音频链 | 5.11.0 |

TorchAudio 2.11 支持 Torch 2.13，音频读写使用 TorchCodec 和 FFmpeg。标准 GPU 镜像包含 CPU 版 TorchCodec、ONNX Runtime 1.20.2 和 cuDNN 9.10.2.21。完整版本以 `docker/constraints-gpu.lock` 为准。三种镜像使用 setuptools 83.0.0 与 wheel 0.48.0。

资料：[TorchAudio 官方矩阵](https://docs.pytorch.org/audio/stable/installation.html)、[TorchCodec 兼容表](https://github.com/meta-pytorch/torchcodec#compatibility-with-torch-versions)、[ONNX Runtime CUDA 依赖](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)、[setuptools 更新](https://setuptools.pypa.io/en/stable/history.html#v83-0-0)。

## NVIDIA 显卡兼容范围

Legacy 适合仍需 CUDA 11.8 的旧显卡和驱动环境。两种 GPU 镜像均面向 x86-64 主机，实际支持还取决于显卡、驱动和所选模型。

| 2.7.3 运行库 | 标准 GPU | Legacy GPU |
|---|---|---|
| CosyVoice 3 和 Ming-Omni 的 audio.cpp 原生编译目标 | SM 50、52、60、61、70、75、80、86、89、90 | 同标准 GPU |
| PyTorch 声明的编译目标 | SM 50、60、70、75、80、86、90 | SM 37、50、60、70、75、80、86、90 |

编译目标只反映对应组件的构建范围。MOSS 还依赖 ONNX Runtime 的 CUDA 支持。即使其中一项支持某张显卡，也不能据此推断五个模型全部可用。请在目标设备上检查各模型生成时的实际设备及回退状态。

## Python 与模型资产风险

下表列出仍值得关注的上游安全公告。使用前请以已安装的包版本和当前公告为准。

| 公告 | 影响 | Torch 2.13 | legacy Torch 2.6 |
| --- | --- | --- | --- |
| [GHSA-53q9-r3pm-6pq6](https://github.com/advisories/GHSA-53q9-r3pm-6pq6) | weights_only 反序列化代码执行 | 越过受影响范围 | 越过受影响范围 |
| [GHSA-63cw-57p8-fm3p](https://github.com/pytorch/pytorch/security/advisories/GHSA-63cw-57p8-fm3p) | 恶意 checkpoint 绕过 weights_only | 越过受影响范围 | 保留告警 |
| [GHSA-rrmf-rvhw-rf47](https://github.com/advisories/GHSA-rrmf-rvhw-rf47) | jit.script 内存破坏 | 越过受影响范围 | 保留告警 |

模型权重须来自可信来源并通过既有完整性校验。ZipVoice 的本地 Vocos 声码器使用 `weights_only=True`。随附的通用检查点读取工具仍包含 `weights_only=False` 的路径。请勿将来源不明的权重放入模型目录。第一方来源日志只输出固定操作摘要，不能保证第三方 SDK 自行输出的日志不含敏感信息。

## 系统组件

Dockerfile 在实际导入和音频 I/O 检查前更新发行版系统组件；GPU 仅使用 Ubuntu 主来源，排除 NVIDIA 附加来源，保留 CUDA/cuDNN/NCCL 运行库。更新不执行 dist-upgrade，也不跨发行版混装组件。需要新安全补丁时应重新执行这一构建层，不能仅复用旧 Docker 缓存。

系统包仍可能存在上游未修复的风险；使用时请更新镜像和宿主机。容器使用宿主内核，不能用容器镜像扫描替代宿主机补丁核查。

## GPU 模式与实际运行设备

2.7.3 的标准 GPU（CUDA 12.6）和 Legacy GPU（CUDA 11.8）都默认对五个模型请求 CUDA。MOSS 和 ZipVoice 可在 CUDA 不可用时改用 CPU。CosyVoice 3 和 Ming-Omni 的 CPU 运行库只随 CPU 镜像提供，在两种 GPU 镜像中均不自动回退 CPU。生成后请在管理后台查看实际设备。如果以前指定了 CPU，升级后请检查环境变量和 Compose 覆盖文件。

实际部署时，请在自己的设备及反向代理上测试登录与合成。CPU 模式中的 ZipVoice 使用 ONNX INT8。

MOSS 的中英混合效果受模型能力限制。对读音、真人克隆或长时间运行有要求时，请用目标设备、实际文本和参考录音试听并测试。其他 GPU 和 ARM64 设备需要单独验证。

## 版本与更新策略

为了方便回退，请记录源码标签、镜像摘要、安装的依赖版本和模型版本。升级时先核对目标硬件和依赖，再试跑常用模型、输出格式和克隆音色。使用旧版 GPU 模式时，请定期查看已知告警和可用更新。
