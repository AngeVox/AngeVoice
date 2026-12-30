# 在飞牛 fnOS 和 FygoOS 上安装 AngeVoice

同一个签名 FPK 可在 fnOS 和 FygoOS 手动安装。应用介绍和安装、设置、升级、卸载向导按系统界面语言显示简体中文或英文。

本次修订要求 fnOS 1.2.1200 或更高版本。安装时系统会检查所选端口。应用使用 Docker 内置的桥接网络。

## 第一次使用

1. 先在应用中心搜索 **AngeVoice**，核对版本后安装。手动安装时只用对应版本的已签名 FPK。[GitHub 发行页](https://github.com/AngeVox/AngeVoice/releases/latest) 不一定有 FPK，源码 ZIP 不是安装包。
2. 安装向导中，ARM64 设备或没有 NVIDIA 显卡的设备选 **CPU**，x86-64 设备有 NVIDIA 显卡先选 **NVIDIA GPU**。只有标准 GPU 模式无法运行时才选 **Legacy GPU**。
3. 安装完成后从 fnOS 应用入口打开语音工作台。页面要求访问密钥时，用向导中设置的管理员账号和密码登录后台，在「访问与安全 → 登录与密钥」获取密钥。如果从未在后台改过密码，升级时请保留或重新填写原安装密码。已在后台改过密码的用户请用原凭据，升级向导不会覆盖已保存的密码。
4. 保留 Kokoro 和示例文字，点「立即生成」。第一次可能要下载模型。生成完成后点击「下载」，保存一段 WAV。

升级前备份[持久化目录](#持久化目录)，再使用同一安装入口升级。如果提示 `Missing fnOS data directory`，请先确认应用所在的存储空间已挂载，再从应用中心重试。不要手动创建同名空目录。

## 容器与运行模式

安装向导按所选模式启动一个 AngeVoice 容器。安装包使用 `app/docker/docker-compose.yaml`，通过 `COMPOSE_PROFILES` 选择下表中的服务。镜像从 Docker Hub 下载。正式签名包按版本号和摘要固定镜像。三种模式的向导端口都默认是 `8101`，可填 1024 至 65535。模型来源默认优先使用魔搭；[ZipVoice 单独下载](TROUBLESHOOTING.md#zipvoice-离线迁移)。应用状态只报告当前模式下挂载本应用配置目录的容器。

### 安装运行模式

| 向导选项 | Compose 模式和服务名 | 镜像 | 默认运行设备 |
|---|---|---|---|
| CPU | `cpu` / `angevoice-cpu` | `maxblack777/angevoice-cpu:v2.7.3-r1` | 五个模型均走 CPU |
| NVIDIA GPU | `gpu` / `angevoice-gpu` | `maxblack777/angevoice-gpu:v2.7.3-r1` | 五个模型优先使用 CUDA，MOSS 和 ZipVoice 可回退 CPU |
| Legacy GPU | `legacy-gpu` / `angevoice-legacy-gpu` | `maxblack777/angevoice-legacy-gpu:v2.7.3-r1` | 五个模型默认请求 CUDA，MOSS 和 ZipVoice 可回退 CPU |

GPU 镜像只支持 x86-64，ARM64 请选 **CPU**。标准 GPU 使用 CUDA 12.6，Legacy GPU 使用 CUDA 11.8。为减小镜像体积，这两种 GPU 镜像都不额外打包 CosyVoice 3 和 Ming-Omni 的 CPU 运行库。两款模型都能用 CPU，但不会自动回退。需要纯 CPU 合成时，在应用设置向导中选 **CPU**，按提示重建容器。

向导中的容器内存上限按 GiB 填写。默认 0 不另设上限，设置过低会导致模型加载失败。

安装、设置或升级向导默认开放五个模型。首次使用 CosyVoice 3 或 Ming-Omni 前，只需准备相应权重；默认用 Kokoro，不会在安装时下载两份大权重。正式镜像已含运行库和 Ming 配置，**不要手动改应用包**。在「管理后台 → 模型管理」点「下载到服务器」，校验后会自动保存到 NAS。也可在飞牛终端执行（例为 CPU 模式，GPU 请换成对应上表容器名）：

```bash
docker exec angevoice-cpu angevoice prepare-weights cosyvoice3
docker exec angevoice-cpu angevoice prepare-weights ming-omni
```

只需执行想用的模型对应的命令。如果工作台没有这两个模型，请在应用设置里检查启用的模型名单。下载完成后到模型管理重新检测，然后试听一句。更改向导选项后按系统提示重启应用；权重和音色留在原位置。

推荐 4 核 CPU 与 8GB 内存起步。资源较低的设备可以优先使用 Kokoro、降低并发或关闭预载，以获得更稳定的首次下载与长文本合成体验。

## 为其他服务留出 CPU

| 在哪里设置 | 填什么 | 怎样生效 |
|---|---|---|
| AngeVoice 管理后台 → 设置 → 资源限制 | CPU 使用目标，默认 80%。0 表示应用不额外限制线程数 | 保存后等任务结束，重启服务 |
| 飞牛安装、设置或升级向导 → 容器 CPU 硬上限 | 按逻辑核数填，默认 0 表示向导不加上限 | 保存后按提示重建容器，仅重启服务不生效 |

例如，NAS 有 4 个逻辑核，想让容器最多使用约 80% 的 CPU 时间，向导中填 **3.2**，不要填 80。后台目标用于调整推理线程数，不等于容器硬上限。任何一处填 0 都不会移除另一处或宿主机的限制。重建后到管理后台查看「当前运行状态」。[CPU 与空闲回收](MODEL_RUNTIME.md#cpu-与空闲回收)

## 模型加载和内存设置

第一次生成时会加载模型，闲置后可释放模型以腾出内存和显存。想缩短首次等待，可在管理后台启用「启动时加载模型」。需要空闲后释放更多资源时，可启用「空闲后彻底清理」。应用会在确认空闲后退出，由 fnOS 或 Docker 重新启动。

下面是安装包的默认环境变量，可用于核对自定义配置。

```env
ANGEVOICE_CPU_LIMIT_PERCENT=80
KOKORO_PROCESS_ISOLATION_ENABLED=true
MOSS_PROCESS_ISOLATION_ENABLED=true
MOSS_PROCESS_ISOLATION_PROVIDERS=cpu,cuda
ZIPVOICE_PROCESS_ISOLATION_ENABLED=true
ANGEVOICE_WEBSOCKET_STREAM_IDLE_TIMEOUT_SECONDS=120
ANGEVOICE_ENGINE_PROCESS_STREAM_IDLE_TIMEOUT_SECONDS=120
ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD=false
ANGEVOICE_STARTUP_PRELOAD_ENABLED=false
ANGEVOICE_STARTUP_PRELOAD_MODEL=kokoro
```

## FFmpeg 转码开关

如果要下载 MP3、M4A 或 Telegram 语音（OGG Opus），可以在 fnOS 向导或 AngeVoice 管理后台开启 FFmpeg 转码。默认输出 WAV。向导的转码选项会设置下列变量。

```env
ANGEVOICE_FFMPEG_ENABLED=${wizard_ffmpeg_enabled:-false}
ANGEVOICE_FFMPEG_BINARY=ffmpeg
ANGEVOICE_FFMPEG_TIMEOUT_SECONDS=30
ANGEVOICE_AUDIO_MP3_BITRATE=192k
ANGEVOICE_AUDIO_OPUS_BITRATE=32k
ANGEVOICE_AUDIO_AAC_BITRATE=96k
```

## 持久化目录

| 目录 | 用途 |
|---|---|
| `${TRIM_PKGVAR}/models` | 模型资产 |
| `${TRIM_PKGVAR}/prompts` | 参考音频与 Voice Profile |
| `${TRIM_PKGVAR}/outputs` | 合成输出 |
| `${TRIM_PKGVAR}/credentials` | 管理员哈希凭据与 API Key |
| `${TRIM_PKGVAR}/config` | 后台运行配置 |
| `${TRIM_PKGVAR}/logs` | 运行日志与诊断资料 |

升级或重新创建容器时，必须保留上述目录。模型不包含在 FPK 内；首次使用某个模型时可能需要下载资产并等待 Worker 加载。

升级前等合成和下载结束，备份上表目录和本地覆盖配置，记下运行模式、端口、启用的模型、下载源、CPU 上限与转码选项。备份中含密钥、录音及原文，切勿公开。升级会清理旧版生成的临时文件（含数据根目录中的 docker-compose.yaml 和 docker-compose.yml）以及 `${TRIM_PKGVAR}/docker/.env`、`${TRIM_PKGVAR}/app/docker/.env` 和 `${TRIM_PKGVAR}/cmd/_mode_env.sh`。若曾手动编辑过这些文件，请先备份修改，升级后通过向导或管理后台重新设置。[安全说明](SECURITY.md)

## 升级后检查

1. 从原入口登录，核对端口、启用模型和 CPU 设置。确认旧 API 密钥仍能调用服务。
2. 用原有音色合成一句，试听并下载 WAV，确认历史文件仍在。离线环境检查 [ZipVoice 校验记录](TROUBLESHOOTING.md#zipvoice-离线迁移)。
3. 如果升级失败，先停用新实例，保留日志与原备份。不要让两个版本同时写入同一组目录。需要回退时，先在独立环境确认旧版签名包和升级前备份能配套恢复，不要直接覆盖现有数据。
