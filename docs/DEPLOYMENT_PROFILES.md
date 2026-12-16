# Docker 安装、设置与数据备份

## 安装器更新与恢复

先备份下面六个目录和 docker/angevoice.local.env。管理已有安装时用原目录，例如 bash scripts/install.sh --dir . --status。状态、停止、重启和卸载都只操作此目录的容器，不联网拉取源码或镜像。卸载保留网络和数据。若旧版安装器不具备这些保护，请用新版入口并指定原目录。

安装器使用 flock 锁定目录，更新已有服务时需 Python 3、Git 和支持 --wait-timeout 的 Docker Compose。Git 只做快进更新；有冲突时先备份并处理本地修改。正式安装不回退到本地构建。已下载带摘要的发行包且 Docker 已缓存相同摘要的镜像时，可断网使用；只有版本名的本地镜像不作为可信缓存。离线合成还需提前准备模型权重。

安装器先核对镜像和运行库，再停旧容器。新容器启动失败时，尝试按旧镜像 ID、环境、配套前端和运行配置恢复。工作树可能已快进，不会硬重置文件。切换成功后，旧容器不再自动启动。若自动恢复失败，不要同时启动两套服务。妥善保管提示中的临时目录，里面可能包含密钥；恢复后清理。预加载或凭据异常见[故障恢复](RECOVERY.md)。

## 选择运行模式

| 模式 | 适用设备 | 默认运行设备 |
| --- | --- | --- |
| `cpu` | ARM64 设备，或没有 NVIDIA 显卡的 x86-64 电脑 / NAS | 五个模型都使用 CPU，ZipVoice 使用 ONNX INT8 |
| `gpu` | 有 NVIDIA 显卡的 x86-64 主机 | 五个模型优先使用 CUDA，MOSS 和 ZipVoice 可回退 CPU |
| `legacy-gpu` | 标准 GPU 镜像无法运行的 x86-64 旧驱动环境 | 五个模型默认请求 CUDA，MOSS 和 ZipVoice 可回退 CPU |

镜像构建目标：CPU 为 `linux/amd64` 和 `linux/arm64`，两种 GPU 镜像仅为 `linux/amd64`。ARM64 请手动选 `cpu`，即使设备有 NVIDIA 显卡也不要照搬 GPU 命令。正式镜像已随平台提供运行库；低内存 ARM64 上先用 Kokoro 验证短句，其他模型的设备建议见[合成方式](NATIVE_TTS_BENCHMARK.md)。

两种 GPU 镜像分别使用标准 CUDA 12.6 和 Legacy CUDA 11.8。**CosyVoice 3 和 Ming-Omni 都能用 CPU，但在这两种 GPU 镜像里都不会自动切到 CPU。** 为减小镜像体积，每个模型只带当前模式需要的运行库。需要用 CPU 时，请用原安装入口切换到 `cpu` 镜像，保留原有数据目录。仅把设备参数改成 `cpu` 不会安装缺少的运行库。[显卡与驱动要求](NATIVE_CUDA_RELEASE.md)

在 Studio 选择需要的模型。实际使用的设备以及回退到 CPU 的原因可在管理后台查看。[模型选择与使用](MODEL_RUNTIME.md)

## 默认值与覆盖

Compose 先读取 `docker/angevoice.env`，再读取可选的 `docker/angevoice.local.env`。运行模式还会设置设备、超时和播放缓冲。管理后台已保存的设置优先于环境变量。fnOS 使用应用包内的配置。

- 三种模式默认开放 Kokoro、MOSS、ZipVoice、CosyVoice 3 和 Ming-Omni，每次处理一个合成请求，模型按需加载。
- 升级后只看到部分模型？检查 `docker/angevoice.local.env` 中的 `ANGEVOICE_ENABLED_MODELS`。旧名单会覆盖默认值。要恢复全部模型，可删除这一项，或将它设为 `kokoro,moss,zipvoice,cosyvoice3,ming-omni`，再用原安装方式重建容器。首次使用 CosyVoice 3 或 Ming-Omni 前请[准备权重](MODEL_RUNTIME.md#按需下载权重)。
- 如果旧版 GPU 安装只备份了 ZipVoice 的 CPU 文件，请先[准备 CUDA 权重](TROUBLESHOOTING.md#zipvoice-离线迁移)，或[让 MOSS 或 ZipVoice 继续使用 CPU](../docker/legacy-gpu/README.md)。
- 模型进程有 5 秒的关闭宽限。WebSocket 从排队到首个音频包共用一次预算，取请求超时与流式空闲窗口的较大值。进度消息不会重置计时；有了音频后才按空闲窗口（默认 120 秒）等待下一包。普通停止不会主动卸载所有模型，但中止独立进程中的任务可能导致下次生成重新加载。
- MOSS 浏览器预缓冲：程序/共用 ENV 与 fnOS 为 0.75 秒，标准/legacy Compose 覆盖为 3.0 秒。

MOSS 听感调优见 [音频质量](MOSS_AUDIO_QUALITY.md)，完整字段见 [API 参考](API_REFERENCE.md)。

## CPU 配额与重启

「管理后台 → 设置 → 资源限制」中的 CPU 使用目标调整推理线程数。Docker 默认 80%，填 0 只取消应用自身的限制。保存后等任务完成，再重启服务。**要给同机服务预留 CPU，请另设容器硬上限。** 更改上限后必须重建容器，不能只重启。

- 一键安装：在 `docker/angevoice.local.env` 中设置 `ANGEVOICE_CPU_LIMIT_PERCENT`，用原安装器和目录执行 `--reinstall`，选择原模式。安装器依据目标 Docker 引擎的可用逻辑核数设置配额，保留已有自定义配额。留意缺少 Python 3 或不支持 CPU 配额的提示。后台另存过的目标需单独调整。
- 手动 Compose：在所用服务中设置 `cpus`，例如 4 个逻辑核的 80% 是 `cpus: "3.2"`。在原目录带上原来的覆盖配置重新执行 `docker compose up -d`。仅填百分比不会设置硬上限。手动配额默认作为应用计算百分比的基数。如果 3.2 核已经是 4 核的 80%，可在同一服务的 `environment` 中设 `ANGEVOICE_CPU_BASE_CORES: "4"`，避免应用再按 3.2 核计算 80%。此值不会提高容器上限。
- 飞牛：按[向导](FNOS_FPK.md#为其他服务留出-cpu)设置核数。重建后核对容器配额和后台的「当前运行状态」。[计算方式和空闲回收](MODEL_RUNTIME.md#cpu-与空闲回收)

## 容器内存上限

CPU 配额不限制内存。多服务共用 NAS 时，可以在 Compose 文件所在目录的 `.env` 中设置 `ANGEVOICE_MEMORY_LIMIT=8g`，再执行 `docker compose up -d` 重建容器。这里的 8 GiB 只是示例，默认值 `0` 不设上限。请根据加载模型时的峰值留足余量，同时给系统和其他服务预留内存。设置过低时，容器内的进程可能被系统终止。

飞牛安装、升级和设置向导中请直接填写整数 GiB。此项只限制 AngeVoice 容器，不包括显存、镜像传输或其他应用。

## 启动方式

以下命令适用于手动 Compose 部署。从源码根目录开始，按设备选择一组命令，不要依次执行三组。一键安装和飞牛用户请继续用原入口管理，避免丢失额外的容器配置。

```bash
# CPU
cd docker/cpu && docker compose up -d

# NVIDIA GPU
cd docker/gpu && docker compose up -d

# Legacy GPU 兼容模式
cd docker/legacy-gpu && docker compose up -d
```

默认 Compose 使用 Docker Hub 的 maxblack777/angevoice-*，不从本地源码构建，也不挂载宿主机前端。发行 ZIP 用版本号及 SHA-256 摘要固定镜像。Git 检出使用版本标签。升级前记录镜像摘要、模型版本和设置。

开发调试请使用独立的 Docker 环境，在对应模式的目录运行以下命令。开发版使用 `:dev` 镜像和本地页面，可能没有原生运行库，不应用作正式安装。

    docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

Compose 继承镜像的健康检查命令。从`v2.7.2` 起，镜像使用 `/livez` 检查进程存活，`v2.7.1` 镜像使用 `/health`。需要查看模型状态时访问 `/health`。

第一次生成时会加载选中的模型。需要缩短等待，可在管理后台启用「启动时加载模型」。如果长期空闲后仍有较高的内存或显存占用，可启用「空闲后彻底清理」。该选项默认关闭，开启后会等模型释放且服务空闲再退出，由 Docker 重新拉起。关闭模型的进程隔离后，模型卸载时可能仍有部分内存留在服务进程中。

## 持久化目录

离线迁移 ZipVoice 时，请连同 `assets_status.json` 复制整套[已验证的模型目录](TROUBLESHOOTING.md#zipvoice-离线迁移)，不能只复制权重。

升级前同时备份 `docker/angevoice.local.env`（如有）和下面六个目录。切勿把含凭据的文件提交到公开仓库。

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


可对照 [Tesla P4 等设备的合成速度](NATIVE_TTS_BENCHMARK.md)和[旧版 GPU 镜像的依赖告警](DEPENDENCY_SECURITY.md)。
