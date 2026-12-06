# Docker 安装、设置与数据备份

## 安装器更新与恢复

查看状态、停止或重启时不会更新源码。安装器只允许 Git 快进更新，并保留本地修改和持久化文件。若遇到冲突，先备份并处理本地改动后再重试。

安装器等待新容器通过健康检查。切换运行模式失败时尝试重启旧容器。同一模式更新失败时，尝试使用更新前的镜像和当前 Compose 配置恢复。安装器使用 `flock` 防止同一目录并发启动，需要支持 `--wait-timeout` 的 Docker Compose。

## 选择运行模式

| 模式 | 适用设备 | 默认运行设备 |
| --- | --- | --- |
| `cpu` | 无 NVIDIA 显卡的电脑或 NAS | 三个模型都使用 CPU，ZipVoice 使用 ONNX INT8 |
| `gpu` | 有 NVIDIA 显卡的 x86-64 主机 | 三个模型优先使用 CUDA，MOSS 和 ZipVoice 可回退 CPU |
| `legacy-gpu` | 标准 GPU 镜像无法运行的旧驱动环境 | Kokoro 使用 CUDA，MOSS 和 ZipVoice 默认使用 CPU |

在 Studio 选择 Kokoro、MOSS-TTS-Nano 或 ZipVoice。实际使用的设备以及回退到 CPU 的原因可在管理后台查看。[模型选择与使用](MODEL_RUNTIME.md)

## 默认值与覆盖

Compose 读取 `docker/angevoice.env`，再按所选运行模式设置设备、超时和播放缓冲。管理后台已保存的设置优先于环境变量。fnOS 使用应用包内的配置。

- 三种模式都启用三个模型，默认每次处理一个合成请求，模型在独立进程中按需加载。
- 旧版 GPU 兼容模式可为 MOSS 或 ZipVoice 另行配置 CUDA。
- 模型进程有 5 秒的关闭宽限。WebSocket 收到第一个模型事件后，连续 120 秒没有下一帧时会超时。首帧使用合成超时。普通停止会保留已加载的模型。
- MOSS 浏览器预缓冲：程序/共用 ENV 与 fnOS 为 0.75 秒，标准/legacy Compose 覆盖为 3.0 秒。

MOSS 听感调优见 [音频质量](MOSS_AUDIO_QUALITY.md)，完整字段见 [API 参考](API_REFERENCE.md)。

## 启动方式

```bash
# CPU
cd docker/cpu && docker compose up -d

# NVIDIA GPU
cd docker/gpu && docker compose up -d

# Legacy GPU 兼容模式
cd docker/legacy-gpu && docker compose up -d
```

默认 Compose 从 Docker Hub 的 `maxblack777/angevoice-*` 拉取指定版本的镜像，例如 `v2.7.2`。如果要保留可恢复的安装版本，请记录镜像摘要和模型版本。可在本地 Compose 或 fnOS 的镜像配置中使用镜像摘要，方便以后拉回同一份镜像。

Compose 继承镜像的健康检查命令。`v2.7.2` 镜像使用 `/livez` 检查进程存活，`v2.7.1` 镜像使用 `/health`。需要查看模型状态时访问 `/health`。

第一次生成时会加载选中的模型。需要缩短等待，可在管理后台启用「启动时加载模型」。如果长期空闲后仍有较高的内存或显存占用，可启用「空闲后彻底清理」。该选项默认关闭，开启后会等模型释放且服务空闲再退出，由 Docker 重新拉起。关闭模型的进程隔离后，模型卸载时可能仍有部分内存留在服务进程中。

## 持久化目录

所有画像使用同一套持久化目录：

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


Tesla P4 的测试结果、旧版 GPU 镜像的已知告警和适用范围见 [依赖版本与硬件兼容性](DEPENDENCY_SECURITY.md)。
