# 镜像与音频发布门禁

适用于维护者。安装用户请看[部署说明](DEPLOYMENT_PROFILES.md)。三个公开画像只有 CPU、标准 GPU（CUDA 12.6）和 Legacy GPU（CUDA 11.8）。CPU 验证 Linux amd64、arm64；两个 GPU 画像各验证 Linux amd64。Legacy 必须使用 `cu118-amd64` 库。编译目标不能当作实卡成绩。

本地预验收先在私有仓库按摘要拉取镜像，记录源码归档 SHA-256、原生库清单 SHA-256、镜像摘要、平台、镜像配置 ID 和测试报告。私有仓库测试、旧镜像或单项补测不能替代正式四份报告。`release_audio.py` 会核对正式仓库引用，不要为复用本地结果改写报告或放宽检查。

## 1. 生成不可变镜像清单

- 按[原生库流程](NATIVE_CUDA_RELEASE.md)审核并固定运行 ID 和原生库清单摘要。启用受保护的 container-release 环境，只允许批准的版本标签和发布人员。不要给普通分支配置发布权限。
- 分支构建和普通手动运行均不发布。推送与项目版本一致的 v 标签时，流水线仅按 digest 向 Docker Hub 和 GHCR 暂存构建结果，不写版本或 latest 标签。镜像内容已上传，**不能当成私有存储**。
- 全矩阵构建后，复查两端清单和平台，再从跟踪文件生成带摘要的源码 ZIP。解压后执行三份真实 Compose 配置检查；从解压目录构建无签名结构测试包，再检查内层 app.tgz 的三份配置。下载本次 angevoice-release-set 制品，保留原始 release-images.json 和 ZIP。结构检查不代替安装、推理、签名或真机测试。

## 2. 从同一镜像组采集四份报告

在每台隔离测试机使用这份 ZIP，不使用开发挂载或真实用户数据。准备五套模型权重（ZipVoice 包含[原始校验记录](TROUBLESHOOTING.md#zipvoice-离线迁移)）、一份有权使用的共用音色及其原文。每次只启动一个服务，使用独立的模型、凭据和配置目录。仅把容器 8000 映射到本机回环端口，不要额外暴露到局域网。可在画像目录增加临时 Compose 覆盖（例为标准 GPU；Compose 需支持 !override）：

    services:
      angevoice-gpu:
        ports: !override
          - "127.0.0.1:18101:8000"
        environment:
          KOKORO_CACHE_ENABLED: "false"
          MING_OMNI_STREAMING_ENABLED: "true"

CPU 使用自己的服务名，Ming-Omni 分句输出。Legacy 使用 `angevoice-legacy-gpu`，与标准 GPU 一样启用 Ming-Omni 原生流式。建议在对应平台直接运行 Linux 和 Docker Engine，不用 QEMU 代替实机。标准 GPU 至少在原生 Linux 的 RTX 3070 上复核。Windows 原生测试与 Windows 上 Docker Desktop 的 Linux 容器分开记录，均不代替原生 Linux 实测。A311D 的短句或原生库调用也不代表 ARM64 整包通过。确认 Docker 上下文为本机，容器已健康，实际镜像引用含已核验摘要。通过环境临时传入 API_KEY、SHARED_SMOKE_VOICE，不要把值放进命令行或日志。

在同一份源码的根目录用 Python 3.12 及项目的 WebSocket 依赖执行。示例中报告目录应不存在：

    python3 scripts/release_audio.py release-images.json --profile gpu --container angevoice-gpu --out gpu-amd64

对 cpu/amd64、cpu/arm64 和 legacy-gpu/amd64 分别重复。脚本固定目标到该容器的本机端口，复核镜像、平台、原生清单与运行代次。每组五个模型各测 HTTP 短句、HTTP 两句文本和完整 WebSocket 短句，共 15 条，关闭缓存。每条需 `provider_source=worker` 且 `fallback=false`。CPU 组全部用 CPU，两组 GPU 都要求五个模型实际使用 CUDA。首条失败后停止本轮，修复后重新验收。另记录显卡型号、计算能力和驱动，按实际硬件分别验证。新卡上的 CUDA 11.8 结果不能证明旧卡兼容。ZipVoice 要看后端全名 `cpu_onnx_int8` 或 `cuda_pytorch`，其余为 `cpu` 或 `cuda`。两种 GPU 模式下 CosyVoice 3 应为分句流式，Ming-Omni 应为原生流式且至少两包，声明与实际模式须一致、不发生流式回退。完整 WAV 和日志留在受控测试机，另测冷安装、取消重试、故障恢复、[千字长文和资源限制](TESTING.md#短句门禁之外的验收)。只汇总脱敏的 evidence.json：

    python3 scripts/release_audio.py release-images.json --combine cpu-amd64/evidence.json cpu-arm64/evidence.json gpu-amd64/evidence.json legacy-gpu-amd64/evidence.json --out reports.json

## 3. 晋级与失败恢复

- 复核原始实音、测试机身份、完整记录和报告出处。报告摘要只能证明文件一致，不是独立的硬件认证。将汇总 SHA-256 维护在受保护环境变量 ANGEVOICE_RELEASE_EVIDENCE_SHA256，不要从待验证输入自动生成批准值。确认要发布后才手动运行 Container Images and Source Release：选择原 v 标签，candidate_run 为暂存运行 ID，audio_reports 为 reports.json 的原始紧凑 JSON，不要填音色、密钥或音频。
- 晋级前重建 ZIP 逐字节比对，再核对源码、原生清单、四组报告和两端所有平台。任何一项不符均不写正式标签。每个仓库先按 digest 创建版本标签并回读，全部成功后才逐个更新 latest，最后发布同一份 ZIP、校验和及清单。
- **不同仓库写入不是原子事务。** 若网络在写入期间中断，记录成功和失败的引用。先核实没有更新的发布或并发变更，再用原来的标签、运行 ID 和同一份报告重试。已匹配的版本标签不会重复写，版本冲突会中止；latest 会再同步。若已存在新版本，不要重放旧流程覆盖 latest。不要靠重建另一轮镜像来补缺。
- fnOS 由维护者在签发环境本地处理，不由 GitHub 上传。向本地打包入口传入 --image-lock 及该版本的 release-images.json。签发前会核验 Docker Hub 版本指向及全部平台，签后仍须在真机验收全新安装、从 2.7.2 升至 2.7.3，以及用升级前备份恢复旧版。按[升级后检查](FNOS_FPK.md#升级后检查)核对原有配置和合成结果。未签名包只用于结构检查。

[Docker 镜像导出](https://docs.docker.com/build/exporters/image-registry/) · [检查镜像清单](https://docs.docker.com/reference/cli/docker/buildx/imagetools/inspect/) · [按摘要复制镜像清单](https://docs.docker.com/reference/cli/docker/buildx/imagetools/create/)
