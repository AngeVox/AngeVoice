# CosyVoice 3 与 Ming-Omni：CUDA 运行库构建与验证

这是 Linux x86-64 维护者指南。**下表是编译目标，不是实测通过的显卡列表。** 只想用模型时，请看[模型安装说明](MODEL_RUNTIME.md)。下载 GGUF 不会安装 CUDA 库。显存不够、驱动太旧或没有匹配的运行库时，请改用 CPU 版本离线合成。

## 选择运行环境

每个档位为两个模型分别编译独立的 `libaudiocpp.so`，不替换系统库。驱动列采用 NVIDIA 同版工具链对应的 Linux 驱动版本作验证基线，不是所有设备的最低版本。

| 档位 | 工具链与运行环境 | 驱动基线 | 原生 SASS 目标（SM） |
| --- | --- | --- | --- |
| `cu126` | CUDA 12.6.3，标准 GPU 镜像 | 560.35.05 | 50、52、60、61、70、75、80、86、89、90 |
| `cu118` | CUDA 11.8，Legacy GPU 镜像 | 按目标显卡验证 | 50、52、60、61、70、75、80、86、89、90 |

- 上游两份固定源码的 CMake 配置要求 CUDA ≥12.0。构建 Legacy 版本时，脚本仅在临时源码副本中将工具链要求调整为 11.8，并单独编译两套运行库。请核对实际链接的库、显卡架构及完整合成结果。CUDA 13 已移除 Maxwell、Pascal、Volta 离线编译和库支持，也不能作为统一替代。公开 GPU 镜像只维护标准版和 Legacy 两种；不要把其它工具链产物混装进来。CUDA 12.x 的小版本兼容有条件，仍需确认宿主驱动支持具体显卡、容器允许启动、所需库和算子可用。
- 50：GTX 750 Ti、Quadro K2200；52：GTX 980、Quadro M4000、Tesla M60；60：P100、Quadro GP100；61：GTX 1080、Quadro P4000、Tesla P4/P40；70：V100、Quadro GV100。小显存卡即使有匹配的 SASS，也可能无法容纳权重和工作区。
- 75：RTX 20、Quadro RTX、T4；80：A100/A30；86：RTX 30、RTX A6000、A10/A40；89：RTX 40、RTX 6000 Ada、L4/L40S；90：H100/H200。86 同时用于两种环境的对照。
- 本版的标准镜像只有表内的原生编译目标，不声明 Blackwell（如 RTX 50、B 系列）CUDA 已通过。若将来适配，优先评估升级标准版并回归旧卡，而不是额外维护公开画像。不按未列明的商品后缀推断算力。Jetson、GB10/DGX Spark 等 Arm 平台需要独立的主机 ABI 和运行环境。此处不涵盖它们、其他新架构或 Windows 原生 DLL。

## 准备固定源码

使用两个新目录。设 `BUNDLE` 为从 [Ming-Omni 模型仓库](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF) 取得的补丁和规格目录的绝对路径。只需这两个文件，不必为编译下载权重。以下命令在 Bash 下执行：

```bash
set -euo pipefail
work=$(mktemp -d)
git clone --no-checkout https://github.com/0xShug0/audio.cpp.git "$work/upstream"
git -C "$work/upstream" worktree add --detach "$work/cosyvoice3" 12fdf0fc1ddaf6960a3b31b05ea1d53fca610b36
git -C "$work/upstream" worktree add --detach "$work/ming-omni" 2b19fdec9a1507610fa423ecc88bb49a52a1a07d
(
  cd "${BUNDLE:?set BUNDLE}"
  echo '1a952fc2b36d364b11c4ec654c7f11f149fd75d73f90628163c18384b1e72ff9  audio.cpp.patch' | sha256sum -c -
  echo 'f80da8e47772faa90e503958f7e83eb1a1454b68c524fc12535d7e2bb3fe0265  model_specs/ming_omni_tts.json' | sha256sum -c -
)
git -C "$work/ming-omni" apply --check "$BUNDLE/audio.cpp.patch"
git -C "$work/ming-omni" apply "$BUNDLE/audio.cpp.patch"
cp "$BUNDLE/model_specs/ming_omni_tts.json" "$work/ming-omni/model_specs/"
```

## 单独验证 CUDA 11.8

仅用于独立构建。使用 CUDA 11.8 开发环境（NVCC 11.8.89、GCC 11、CMake、Ninja、tar 和 Binutils），将下方的 `profile` 改为 `cu118`，并将 `BUILDER` 指向对应的开发镜像。脚本核对源码后复制到输出目录，只在副本中将 CMake 要求从 12.0 调整到 11.8。标准构建仍使用上游要求。请保留固定源码、脚本版本、编译器信息和输出校验文件。

两套库分别放在 `cu118-amd64/cosyvoice3` 和 `cu118-amd64/ming-omni` 下。创建清单时使用原始源码目录。暂存时需显式指定 `--profile legacy-gpu --arch amd64 --cuda-profile cu118`。只验证单张卡的构建无法通过完整目标检查。Legacy 构建要求该变体通过校验，不接受 CPU 库替代。

## 构建和检查

从 AngeVoice 根目录执行。将 `BUILDER` 设为固定到摘要、已在本地准备好的 CUDA 12.6.3 devel 镜像（Ubuntu 22.04、GCC 11、Ninja、Binutils、Git、NVCC 12.6.85）。对齐 [原生库工作流](../.github/workflows/native-runtime.yml)，使用 CMake 3.31.10。主机使用 Python 3.11 或更高版本。保存镜像摘要与源码版本。

```bash
profile=cu126
mode=configure  # 仅检查配置；确认后改成 build，重新执行本段
mkdir -p "$work/out"
for model in cosyvoice3 ming-omni; do
  docker run --rm --network none --pull never --user "$(id -u):$(id -g)" \
    -v "$PWD/scripts:/scripts:ro" -v "$work/$model:/src:ro" -v "$work/out:/out" \
    --entrypoint bash "${BUILDER:?set BUILDER}" /scripts/build_native_cuda.sh \
    "$mode" "$profile" "$model" /src "/out/$mode-$profile-$model"
done
if [[ $mode == build ]]; then
  python3 scripts/check_native_cuda.py --pair "$work/out/build-$profile-cosyvoice3" "$work/out/build-$profile-ming-omni"
fi
```

每轮输出目录必须是新目录。脚本默认串行，关闭按构建机 CPU 指令集优化及 NCCL；不使用 `native`、不靠 PTX 补缺。只配置成功不表示内核能编译。构建完成后用 `cuobjdump --list-elf` 和 `readelf -d` 留证。检查程序复算 SHA-256、核对两套模型、每条 NVCC 命令和各架构 cubin 数量。部分工具只显示数字 SM，还要核对生成命令。清单只作完整性检查，不能代替可信来源和实卡验证。

## 装入发行镜像

手动触发 GitHub Actions 的 **Build pinned native runtime inputs**。它生成 CPU amd64、CPU arm64、CUDA 11.8 和标准 CUDA 12.6 的库与 `manifest.json`，不会发布镜像。检查构建记录和实卡结果，再把该运行 ID 和已审核的清单 SHA-256 分别设置为仓库变量 `ANGEVOICE_NATIVE_BUNDLE_RUN_ID` 和 `ANGEVOICE_NATIVE_MANIFEST_SHA256`。容器发布流程在任何推送前先检查四套输入。分支 CI 可不带运行库；它不是发行镜像。

维护者本地可把同一份审核过的制品解包到 `docker/native-bundle/`，构建时显式传入 `NATIVE_BUNDLE_REQUIRED=1` 与 `NATIVE_MANIFEST_SHA256`。Legacy 镜像只装入 `cu118-amd64`，标准 GPU 镜像只装入 `cu126-amd64`。镜像内的运行库与配置位于 `/opt/angevoice/native`，发行来源和摘要随镜像可查；权重仍在独立数据卷。

## 部署后确认设备

合成一次，在管理后台查看请求设备、实际设备和回退状态。只有实际使用 CUDA 才能证明该模型在本机启用了显卡加速；有对应编译目标不保证驱动、显存或算子兼容。为减小镜像体积，标准 CUDA 12.6 和 Legacy CUDA 11.8 镜像都不额外打包这两套 CPU 运行库。CosyVoice 3 与 Ming-Omni 在 GPU 镜像中不会自动改跑 CPU。需要 CPU 合成时请选 CPU 镜像，或在开发环境中显式挂载匹配的 CPU 库并选择 CPU。

依据：[当前显卡算力](https://developer.nvidia.com/cuda/gpus) · [旧显卡算力](https://developer.nvidia.com/cuda/gpus/legacy) · [12.6 编译目标](https://docs.nvidia.com/cuda/archive/12.6.3/cuda-compiler-driver-nvcc/index.html) · [Linux 驱动表](https://docs.nvidia.com/cuda/archive/12.6.3/cuda-toolkit-release-notes/index.html) · [13.0 架构变动](https://docs.nvidia.com/cuda/archive/13.0.0/cuda-toolkit-release-notes/index.html) · [Blackwell 兼容性](https://docs.nvidia.com/cuda/blackwell-compatibility-guide/index.html)。
