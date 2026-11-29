# 依赖安全基线

## 当前源码依赖基线（未发布）

源码支持 Python 3.11–3.13，三种镜像构建默认使用 3.12.16。Python 3.10 已结束上游支持。标准 GPU 使用 CUDA 12.6 / Torch 2.13.0，legacy GPU 使用 CUDA 11.8 / Torch 2.6.0。Tesla P4 优先使用已通过真机验证的标准 GPU 组合。

统一约束：filelock 4.2.1、setuptools 84.1.0、certifi 2026.10.18、opentelemetry-api 1.45.2、NumPy 2.2.6、Safetensors 0.6.2。测试锁保持哈希校验；Torch CPU 索引缺少的 filelock / setuptools 使用明确的 PyPI wheel URL 与哈希，不更换 Torch 索引。

PyPI 上的 Kokoro/Misaki 0.9.4 声明 Python `<3.13`。三个受支持的 Python 版本使用同一组具备 3.13 支持的上游提交，通过提交 ID 和归档 SHA256 固定来源。

- [Kokoro dfb907a](https://github.com/hexgrad/kokoro/commit/dfb907a02bba8152ca444717ca5d78747ccb4bec)
- [Misaki fba1236](https://github.com/hexgrad/misaki/commit/fba1236595f2d2bf21d414ba6e57d25256afada3)

Python 3.13 的 ZipVoice extra 安装 `audioop-lts`，补齐从标准库移除的 audioop。该依赖组合的验证覆盖 Linux 三个 Python 版本的 CPU 三模型 HTTP/WS、Python 3.12.16 的 Tesla P4 标准 GPU 三模型，以及隔离 HTTPS/WSS。Windows 三个 Python 版本完成了 Kokoro 合成；ARM64、全音色及长期负载仍需验证。

修复依据：[filelock](https://github.com/tox-dev/filelock/releases/tag/4.2.1)、[setuptools](https://github.com/advisories/GHSA-xmj3-9gf7-h52w)、[certifi](https://github.com/advisories/GHSA-6q48-6c7w-9gw2)、[OpenTelemetry API](https://github.com/advisories/GHSA-mf5v-w3w3-f6cg)、[Python 生命周期](https://devguide.python.org/versions/)。上述修复不代表 legacy Torch 或系统库的历史告警已全部消除。

## v2.7.0–v2.7.1 已发布依赖基线

下表是 v2.7.0 和 v2.7.1 使用的依赖配置。请通过镜像摘要和实装版本核对部署是否包含后续安全更新。

| 构建画像 | Torch / TorchAudio | CUDA | TorchCodec | Transformers |
| --- | --- | --- | --- | --- |
| CPU | 2.13.0 / 2.11.0 | CPU | 0.13.0 | 5.10.4 |
| GPU | 2.13.0 / 2.11.0 | 12.6 | 0.13.0 CPU | 5.11.0 |
| legacy-gpu | 2.6.0 / 2.6.0 | 11.8 | 旧 TorchAudio 音频链 | 5.11.0 |

TorchAudio 2.11 的稳定 ABI 支持 Torch 2.13，音频读写使用 TorchCodec/FFmpeg。标准 GPU 使用 CPU TorchCodec，ONNX Runtime 1.20.2 和 cuDNN 9.10.2.21；cuDNN 精确版本由 `docker/constraints-gpu.lock` 管理，extra 只声明兼容范围。三画像固定 setuptools 83.0.0 与 wheel 0.48.0；jieba 继续使用自身兼容文件读取分支，不注入第三方 shim。

资料：[TorchAudio 官方矩阵](https://docs.pytorch.org/audio/stable/installation.html)、[TorchCodec 兼容表](https://github.com/meta-pytorch/torchcodec#compatibility-with-torch-versions)、[ONNX Runtime CUDA 依赖](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)、[setuptools 更新](https://setuptools.pypa.io/en/stable/history.html#v83-0-0)。

## Python 与模型资产风险

2026-10-11 按已验证镜像的实装 Python 包清单重新查询 PyPI/OSV：CPU 与标准 GPU 未报告已知公告；legacy GPU 的 OSV 仍报告 Torch 2.6 的 19 个不同公告 ID，PyPI 未报告。这是依赖清单的当日公告复核，不代表当日重建了镜像。数据库差异不能相互抵消，未知风险仍可能存在。轻量测试锁不代表完整发行依赖；源码安装的宽泛下限也不会自动得到上述组合。

| 公告 | 影响 | Torch 2.13 | legacy Torch 2.6 |
| --- | --- | --- | --- |
| [GHSA-53q9-r3pm-6pq6](https://github.com/advisories/GHSA-53q9-r3pm-6pq6) | weights_only 反序列化代码执行 | 越过受影响范围 | 越过受影响范围 |
| [GHSA-63cw-57p8-fm3p](https://github.com/pytorch/pytorch/security/advisories/GHSA-63cw-57p8-fm3p) | 恶意 checkpoint 绕过 weights_only | 越过受影响范围 | 保留告警 |
| [GHSA-rrmf-rvhw-rf47](https://github.com/advisories/GHSA-rrmf-rvhw-rf47) | jit.script 内存破坏 | 越过受影响范围 | 保留告警 |

模型权重须来自可信来源并通过既有完整性校验。ZipVoice vendor 显式使用 `weights_only=False`，Torch 升级不会使此路径成为安全反序列化；不得将不可信权重放入可加载模型目录。第一方来源日志只输出固定操作摘要，不能保证第三方 SDK 自行输出的日志不含敏感信息。

## 系统组件

Dockerfile 在实际导入和音频 I/O 检查前更新发行版系统组件；GPU 仅使用 Ubuntu 主来源，排除 NVIDIA 附加来源，保留 CUDA/cuDNN/NCCL 运行库。更新不执行 dist-upgrade，也不跨发行版混装组件。需要新安全补丁时应重新执行这一构建层，不能仅复用旧 Docker 缓存。

2026-10-03 的 Trivy 0.75.0 全量 OS 基线和更新后复扫保留全部严重度及未修复记录。已更新当前发行版提供补丁的组件；仍有 FFmpeg、系统库等上游告警，不能宣称镜像无漏洞。GPU 报告中的大量内核公告归于 `linux-libc-dev` 头文件包，容器实际使用宿主机内核，主机补丁需单独核对。CPU 的 CVE-2026-6653 被 NVD 标为 Critical，而 Debian 标为 Minor/no-dsa；[Debian 状态](https://security-tracker.debian.org/tracker/CVE-2026-6653)不等于该风险消失。

## 模型与硬件验证边界

Tesla P4（驱动 580.142、8 GB、SM 6.1）在标准与 legacy GPU 画像中通过三模型的隔离 HTTP/WS、取消与恢复验证，显式 CUDA 场景未自动回退。标准 P4 无需强制使用 legacy；legacy 模板仍默认 MOSS/ZipVoice CPU。其他 GPU、驱动与显存规模须分别验证。

2.7.1 未更换下列 GPU 依赖组合；以下实际硬件证据来自 2.7.0，并不自动等同于新版本的全部模型复验。三个 2.7.0 构建画像完成有限 HTTPS/WSS 和浏览器会话/来源验证；CPU ZipVoice 使用 ONNX INT8。普通取消保留已加载模型和 worker，运行中的原生任务可能继续执行；故障超时、显式 force 和空闲卸载独立处理。有限负载下的资源趋势不能证明长期无泄漏，隔离自签 TLS 测试也不替代生产代理和证书验收。

人工试听样本可接受，MOSS 中英混合较差仍是已知模型能力限制。全面品牌读音、真人克隆、长时间负载、其他硬件和 ARM64 实机仍需单独验证。这里的结果仅适用于被验证的源码、实装依赖与镜像摘要，不保证未来重建产物或全部输入。

## 版本与更新策略

将通过验收的源码标签、镜像 digest、实装依赖清单及模型 revision/摘要作为部署基线。测试锁提供哈希约束，生产约束固定关键依赖；它们尚不是全部传递依赖和系统组件的完整可复现锁。

固定部署基线用于回滚和复核，不代替持续安全更新。依赖调整需重新核对兼容组合、Python 导入、音频 I/O、真实模型与目标硬件；旧 GPU 兼容组合的残余告警继续保留，不以永久冻结或放宽扫描消除风险。
