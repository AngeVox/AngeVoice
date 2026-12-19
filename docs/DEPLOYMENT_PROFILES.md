# Docker 安装、设置与数据备份

## 安装器更新与恢复

先运行 `docker compose version`。下表是普通 Docker 模板通过配置解析的最低实测版本。建议使用这一版本或更新版。飞牛使用[独立的应用模板](FNOS_FPK.md)。

| 模式 | 最低实测 Compose 版本 | 旧版可能出现的错误 |
| --- | --- | --- |
| CPU | 2.24.1 | `env_file.1 must be a string`。Compose 从 [2.24.0](https://docs.docker.com/compose/how-tos/environment-variables/set-environment-variables/) 开始支持可选环境文件。 |
| 标准 GPU、Legacy GPU | 2.33.0 | `Additional property gpus is not allowed` 或 `gpus must be a list`。即使插件认识 `gpus` 字段，某些旧版也无法解析 `gpus: all`。 |

在所选模式的目录（如 `docker/gpu`）运行 `docker compose config -q`，可在启动前检查模板和本地配置。若看到上表错误，请先更新 Compose 插件。能解析模板不等于显卡和驱动可用。

一键安装器首次安装和日常管理都需要 Bash 和 `flock`（通常在 `util-linux` 中），安装时还会检查 Compose 的 `--wait-timeout`。在线安装需要 `curl` 和 Git。更新已有容器前请准备 Python 3，用于保存恢复所需的配置。

先[备份数据与本地设置](#持久化目录)，然后在原安装目录里按需选择一项。重建或升级时请选回原模式，除非确实需要切换。

| 目的 | 命令或操作 |
| --- | --- |
| 查看状态 | `bash scripts/install.sh --status`。换成 `--stop`、`--restart` 或 `--uninstall` 分别停止、重启或移除容器。这些操作只管理本目录的容器，不更新源码或镜像，保留网络和数据。 |
| 只重建容器，例如应用新的资源上限 | `bash scripts/install.sh --reinstall` 使用当前源码目录中的模板，仍会检查和获取所需镜像，不自动更新源码。 |
| 更新 Git 安装 | `bash scripts/install.sh --dir . --reinstall`，或在已安装的 `AngeVoice` 菜单里选择「安装/更新并启动」。当前分支需跟踪上游，安装器只做快进更新。出现分叉或文件冲突时请先保留并处理本地修改。 |
| 从发行 ZIP 安装 | `--reinstall` 不会下载新版 ZIP。升级时先备份，再用新版发行包的文件和原来的数据、配置重建。 |

没有关联上游的 Git 检出仍使用本地版本。正式安装不回退到本地构建。已下载带摘要的发行包且 Docker 已缓存相同摘要的镜像时，可断网使用；只有版本名的本地镜像不作为可信缓存。离线合成还需提前准备模型权重。

重装或升级时，默认沿用当前运行模式。需要切换时，明确指定 `--profile cpu`、`--profile gpu` 或 `--profile legacy-gpu`。没有可沿用的模式时，安装器会根据硬件推荐模式。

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

如果你在 Windows 上通过 Docker Desktop（WSL 2）运行，模型目录放在 Windows 盘符下时，第一次使用大模型可能要等更久。新部署可以把模型目录放在 WSL 的 Linux 文件系统里，再从 WSL 启动 Compose。已有安装请先备份，不用为了提速关闭权重校验。[Docker 的 WSL 文件存放建议](https://docs.docker.com/desktop/features/wsl/best-practices/#performance)

## 默认值与覆盖

Compose 先读取 `docker/angevoice.env`，再读取可选的 `docker/angevoice.local.env`。各模式的 Compose `environment` 会覆盖同名的 `env_file` 设置，例如设备和播放缓冲。管理后台已保存的设置优先于环境变量。fnOS 使用应用包内的配置。

- 三种模式默认开放 Kokoro、MOSS、ZipVoice、CosyVoice 3 和 Ming-Omni，每次处理一个合成请求，模型按需加载。
- 升级后只看到部分模型？检查 `docker/angevoice.local.env` 中的 `ANGEVOICE_ENABLED_MODELS`。旧名单会覆盖默认值。要恢复全部模型，可删除这一项，或将它设为 `kokoro,moss,zipvoice,cosyvoice3,ming-omni`，再用原安装方式重建容器。首次使用 CosyVoice 3 或 Ming-Omni 前请[准备权重](MODEL_RUNTIME.md#按需下载权重)。
- 如果旧版 GPU 安装只备份了 ZipVoice 的 CPU 文件，请先[准备 CUDA 权重](TROUBLESHOOTING.md#zipvoice-离线迁移)，或[让 MOSS 或 ZipVoice 继续使用 CPU](../docker/legacy-gpu/README.md)。
- 生成整段音频时，默认不限制总用时。升级后若仍有时限，检查「管理后台 → 设置 → 服务与文件 → 合成总时限」以及本地环境文件和 Compose 覆盖文件中的 `KOKORO_REQUEST_TIMEOUT_SECONDS`。已保存的正数仍有效。要取消总时限，在后台填 `0` 并点「保存全部更改」。如果只改了环境文件或 Compose 配置，请用原安装方式重建容器。
- 排队、加载模型、等待合成进度和流式音频仍有[各自的时限](API_REFERENCE.md#合成超时)。模型进程有 5 秒的关闭宽限。中止独立进程中的任务后，下次生成可能需要重新加载模型。
- MOSS 浏览器预缓冲：程序/共用 ENV 与 fnOS 为 0.75 秒，标准/legacy Compose 覆盖为 3.0 秒。

MOSS 听感调优见 [音频质量](MOSS_AUDIO_QUALITY.md)，完整字段见 [API 参考](API_REFERENCE.md)。

## CPU 配额与重启

「管理后台 → 设置 → 资源限制」中的 CPU 使用目标调整推理线程数。Docker 默认 80%，填 0 只取消应用自身的限制。保存后等任务完成，再重启服务。**要给同机服务预留 CPU，请另设容器硬上限。** 更改上限后必须重建容器，不能只重启。

- 一键安装：在 `docker/angevoice.local.env` 中设置 `ANGEVOICE_CPU_LIMIT_PERCENT`，用原安装器和目录执行 `--reinstall`，选择原模式。安装器依据目标 Docker 引擎的可用逻辑核数设置配额，保留已有自定义配额。留意缺少 Python 3 或不支持 CPU 配额的提示。后台另存过的目标需单独调整。
- 手动 Compose：在所用服务中设置 `cpus`，例如 4 个逻辑核的 80% 是 `cpus: "3.2"`。在原模式目录带上原来的覆盖配置重新执行 `docker compose up -d`。仅填百分比不会设置硬上限。手动配额默认作为应用计算百分比的基数。如果 3.2 核已经是 4 核的 80%，可在同一服务的 `environment` 中设 `ANGEVOICE_CPU_BASE_CORES: "4"`，避免应用再按 3.2 核计算 80%。此值不会提高容器上限。
- 飞牛：按[向导](FNOS_FPK.md#为其他服务留出-cpu)设置核数。重建后核对容器配额和后台的「当前运行状态」。[计算方式和空闲回收](MODEL_RUNTIME.md#cpu-与空闲回收)

## 容器内存上限

CPU 配额不限制内存。多服务共用 NAS 时，可以在 Compose 文件所在目录的 `.env` 中设置 `ANGEVOICE_MEMORY_LIMIT=8g`，再用原入口重建容器。手动 Compose 用户在原模式目录执行 `docker compose up -d`，一键安装用户在安装根目录执行 `bash scripts/install.sh --reinstall` 并选择原模式。这里的 8 GiB 只是示例，默认值 `0` 不设上限。请根据加载模型时的峰值留足余量，同时给系统和其他服务预留内存。设置过低时，容器内的进程可能被系统终止。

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

升级或切换模式前，先等下载与合成结束，再备份安装根目录下的六个数据目录和以下本地设置（如有）：

- `docker/angevoice.local.env`：应用环境变量，例如 CPU 使用目标。
- `docker/<profile>/.env`：Compose 读取的设置，例如 `ANGEVOICE_MEMORY_LIMIT`。请把 `<profile>` 换成实际用过的 `cpu`、`gpu` 或 `legacy-gpu`。
- 同目录的 `docker-compose.override.yml` 或 `docker-compose.override.yaml`，以及手动部署时另外指定的覆盖文件、环境文件和自定义挂载目录。切换模式时，旧模式目录里的设置不会自动复制到新模式。

备份可能包含密码、密钥和参考录音，请妥善保管，不要发到公开仓库。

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
