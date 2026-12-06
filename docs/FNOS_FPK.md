# 在飞牛 fnOS 和 FygoOS 上安装 AngeVoice

同一个签名 FPK 可在 fnOS 和 FygoOS 手动安装。应用介绍和安装、设置、升级、卸载向导按系统界面语言显示简体中文或英文。

## 第一次使用

1. 在 fnOS 应用中心选择 AngeVoice。手动安装时，使用维护者提供的已签名 FPK。
2. 安装向导中，没有 NVIDIA 显卡选 **CPU**，有 NVIDIA 显卡先选 **NVIDIA GPU**。只有标准 GPU 模式无法运行时才选 **Legacy GPU**。
3. 安装完成后从 fnOS 应用入口打开语音工作台。页面要求访问密钥时，从后台的「访问与安全 → 登录与密钥」获取。
4. 保留 Kokoro 和示例文字，点「立即生成」。第一次可能要下载模型。生成完成后点击「下载」，保存一段 WAV。

升级前备份[持久化目录](#持久化目录)，再使用同一安装入口升级。

## 容器与运行模式

安装向导按所选模式启动一个 AngeVoice 容器。安装包使用 `app/docker/docker-compose.yaml`，通过 `COMPOSE_PROFILES` 选择下表中的服务。镜像从 Docker Hub 下载，并使用与应用包对应的版本。

### 安装运行模式

| 向导选项 | Compose 模式和服务名 | 镜像 | 默认运行设备 |
|---|---|---|---|
| CPU | `cpu` / `angevoice-cpu` | `maxblack777/angevoice-cpu:v2.7.2` | Kokoro、MOSS-TTS-Nano、ZipVoice 均走 CPU |
| NVIDIA GPU | `gpu` / `angevoice-gpu` | `maxblack777/angevoice-gpu:v2.7.2` | 三个模型优先使用 CUDA，MOSS 和 ZipVoice 可回退 CPU |
| Legacy GPU | `legacy-gpu` / `angevoice-legacy-gpu` | `maxblack777/angevoice-legacy-gpu:v2.7.2` | Kokoro 使用 CUDA，MOSS 和 ZipVoice 默认使用 CPU |

有 NVIDIA 显卡时先选 **NVIDIA GPU**。若标准模式无法在旧驱动上启动，再选 **Legacy GPU**。

推荐 4 核 CPU 与 8GB 内存起步。资源较低的设备可以优先使用 Kokoro、降低并发或关闭预载，以获得更稳定的首次下载与长文本合成体验。

## 模型加载和内存设置

第一次生成时会加载模型，闲置后可释放模型以腾出内存和显存。想缩短首次等待，可在管理后台启用「启动时加载模型」。需要空闲后释放更多资源时，可启用「空闲后彻底清理」。应用会在确认空闲后退出，由 fnOS 或 Docker 重新启动。

下面是安装包的默认环境变量，可用于核对自定义配置。

```env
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

升级前请备份上表目录和本地覆盖配置。升级会清理旧版生成的临时文件 `${TRIM_PKGVAR}/docker/.env`、`${TRIM_PKGVAR}/app/docker/.env` 和 `${TRIM_PKGVAR}/cmd/_mode_env.sh`。若曾手动编辑过这些文件，请先备份修改，升级后通过向导或管理后台重新设置。[安全说明](SECURITY.md)

## 本地打包

检出要打包的版本标签，再运行以下命令。

```bash
bash scripts/build_fnos_release.sh --sign dist/AngeVoice.fpk
```

签名模式需要支持签名的 `fnpack`，并使用它在本机已配置的开发者证书。若环境中指定了发行标签，标签须与应用版本一致。省略 `--sign` 可构建本地调试用的无签名包。两种模式都生成 FPK、文件清单和 SHA-256 校验文件。安装前确认包内引用的同版本镜像已发布，并在测试设备验证最终包的安装或升级。 [飞牛应用签名](https://developer.fnnas.com/docs/quick-started/app-signing)
