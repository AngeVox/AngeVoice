# Older NVIDIA GPUs / 旧版 NVIDIA 显卡兼容模式

`legacy-gpu` is a CUDA 11.8 compatibility fallback. Try the standard `docker/gpu` profile first on NVIDIA hosts. Use this profile only when the standard GPU image cannot start, CUDA/cuDNN is incompatible, or the host driver stack is too old.

`legacy-gpu` 使用 CUDA 11.8。有 NVIDIA 显卡时请先用 `docker/gpu`。若标准镜像因旧驱动或 CUDA、cuDNN 不兼容而无法运行，可以改用此模式。

## Quick start / 快速启动

Check `docker compose version` first. For both GPU templates we recommend Compose 2.33.0 or later. Some older versions reject `gpus: all`.

请先运行 `docker compose version`。两种 GPU 模板都建议使用 Compose 2.33.0 或更新版本。部分旧版无法解析 `gpus: all`。

```bash
cd docker/legacy-gpu
docker compose up -d
```

Default port / 默认端口：

```text
http://localhost:8102
```

Check status / 检查状态：

```bash
curl http://localhost:8102/health
curl http://localhost:8102/v1/models
```

## Default behavior / 默认行为

Kokoro uses CUDA. MOSS and ZipVoice try CUDA first and can fall back to CPU. CosyVoice 3 and Ming-Omni use CUDA 11.8 here. Neither the Legacy nor the standard CUDA 12.6 image includes the two extra CPU libraries. This keeps the images smaller, but these models won’t fall back to CPU. Both can run in the CPU image. After generating audio, check the actual device in Admin. Offline users need the ZipVoice PyTorch weights for CUDA.

Kokoro 使用 CUDA。MOSS 和 ZipVoice 优先尝试 CUDA，默认允许回退到 CPU。CosyVoice 3 和 Ming-Omni 在这里使用 CUDA 11.8。为了减小镜像体积，Legacy 和标准 CUDA 12.6 镜像都不额外打包这两套 CPU 库，所以不会自动回退到 CPU。两款模型都能在 CPU 镜像中运行。生成后请在管理后台查看实际设备。离线使用 ZipVoice CUDA 需要提前准备 PyTorch 权重。

## Keeping MOSS or ZipVoice on CPU / 让 MOSS 或 ZipVoice 继续使用 CPU

If GPU memory is tight or only the CPU weights are available, place these settings in `docker-compose.override.yml` in this directory and recreate the container. Leave `ANGEVOICE_RUN_MODE` unset so the entrypoint respects per-model settings.

如果显存不足、音频卡顿或只有 CPU 权重，将以下设置合并到本目录的 `docker-compose.override.yml`，再重建容器。只需调整一个模型时，保留该模型的两行即可。请勿同时设置会覆盖模型选项的 `ANGEVOICE_RUN_MODE`。

```yaml
services:
  angevoice-legacy-gpu:
    environment:
      MOSS_EXECUTION_PROVIDER: cpu
      MOSS_CUDA_ENABLED: "false"
      ZIPVOICE_EXECUTION_PROVIDER: cpu
      ZIPVOICE_CUDA_ENABLED: "false"
```

## Choosing a mode / 选择运行模式

- `docker/gpu`: recommended NVIDIA profile. Also try this first on Tesla P4/P40/V100 if the host driver is recent.
- `docker/legacy-gpu`: compatibility fallback, not necessarily faster.
- `docker/cpu`: no NVIDIA GPU, NAS, or lowest-risk deployment.

- `docker/gpu`：NVIDIA 显卡首选。宿主机驱动较新的 Tesla P4/P40/V100 也建议优先尝试。
- `docker/legacy-gpu`：兼容模式，不保证更快。
- `docker/cpu`：无 NVIDIA GPU、NAS、最低风险部署。


## Hardware and security / 硬件与安全

GPU support depends on the card, driver and available VRAM. Verify each model on your device. A CPU fallback does not confirm CUDA support.

显卡、驱动和可用显存都会影响兼容性。请在自己的设备上逐个验证模型。Legacy 保留 Torch 2.6 的已知上游告警，详见[依赖安全基线](../../docs/DEPENDENCY_SECURITY.md)。
