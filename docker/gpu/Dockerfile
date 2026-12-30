# syntax=docker/dockerfile:1
# Isolate the GPL-covered ZipVoice phonemizer and keep compilation offline.
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS zipvoice-piper
ARG INSTALL_ZIPVOICE=true
RUN install -d -o 65534 -g 65534 /build && \
    if [ "$INSTALL_ZIPVOICE" = true ]; then \
      apt-get update && apt-get install -y --no-install-recommends g++-12 cmake ninja-build; \
    fi
WORKDIR /build
USER 65534:65534
COPY scripts/zipvoice_piper/ /recipe/
RUN --mount=type=cache,id=angevoice-piper-sources,target=/cache,uid=65534,gid=65534,sharing=locked \
    if [ "$INSTALL_ZIPVOICE" = true ]; then python3 -IB /recipe/prepare.py /cache source; fi
RUN --network=none if [ "$INSTALL_ZIPVOICE" = true ]; then bash source/build.sh; else mkdir out; fi

FROM nvidia/cuda:12.6.3-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# 安装系统依赖；Python 3.12 独立于系统运行时
# ffmpeg 用于可选 MP3 转码；建议配置 ANGEVOICE_FFMPEG_ENABLED，旧变量仍兼容
# 使用 --no-install-recommends 减少依赖，并加重试逻辑应对网络抖动
RUN for i in 1 2 3; do \
      apt-get update && break || sleep 5; \
    done && \
    apt-get install -y --no-install-recommends \
      ca-certificates \
      git \
      libsndfile1 \
      libgomp1 libatomic1 libstdc++6 \
      ffmpeg && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Official python-build-standalone runtime, pinned by release and SHA256.
# Keep CUDA/driver compatibility independent from the Ubuntu system Python.
ADD --checksum=sha256:6774c7f49ee21c1723f7ac91961a5bf9f3ee3ae6e4d82ff58bd358958b546461 https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-x86_64-unknown-linux-gnu-install_only.tar.gz /tmp/python-runtime.tar.gz
RUN tar -xzf /tmp/python-runtime.tar.gz -C /opt && rm /tmp/python-runtime.tar.gz
ENV PATH="/opt/python/bin:${PATH}"
RUN python3 -c "import sys; assert sys.version_info[:3] == (3, 12, 16)" && python3 -m pip install --upgrade pip

ARG PYTORCH_VERSION=2.13.0
ARG TORCHAUDIO_VERSION=2.11.0
ARG TORCHCODEC_VERSION=0.13.0

# 依赖约束先复制到镜像中，后续 pip install 全部使用同一份约束，避免 transformers 等间接依赖漂移。

# GPU 版 PyTorch。AngeVoice/MOSS 推理不需要 torchvision，保持镜像更轻。
# 注意：不使用 -c constraints-gpu.lock，因为 CUDA index 无法解析其中的非 torch 依赖。
RUN python3 -m pip install --no-cache-dir \
    "torch==${PYTORCH_VERSION}+cu126" \
    "torchaudio==${TORCHAUDIO_VERSION}+cu126" \
    --index-url https://download.pytorch.org/whl/cu126

# TorchAudio 2.11 的稳定 ABI 支持 Torch 2.13；音频读写使用 CPU TorchCodec。
# 明确使用 CPU 索引，避免引入面向新显卡的 CUDA 音视频解码依赖。
RUN python3 -m pip install --no-cache-dir \
    "torchcodec==${TORCHCODEC_VERSION}" \
    --index-url https://download.pytorch.org/whl/cpu

# Keep Torch bootstrap cache independent from security constraints.
COPY docker/constraints-gpu.lock /app/docker/constraints-gpu.lock

# 打包工具版本由本画像 constraints 管理；jieba 使用自身文件读取兼容分支。
# 安装顺序区分 Torch 专用索引与画像工具约束。
RUN --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    python3 -m pip install -c /app/docker/constraints-gpu.lock setuptools "wheel==0.48.0"

ARG INSTALL_MOSS=true
ARG INSTALL_ZIPVOICE=true
ARG MOSS_REPO=https://github.com/OpenMOSS/MOSS-TTS-Nano.git
ARG MOSS_REF=b09d1962a7df4d4007146ea53880c4b282d83e39
ARG MOSS_RUNTIME_PACKAGE=onnxruntime-gpu==1.20.2
ARG MOSS_CUDNN_PACKAGE=nvidia-cudnn-cu12
ENV MOSS_TTS_NANO_PATH=/opt/MOSS-TTS-Nano
ENV ZIPVOICE_REPO_PATH=/opt/ZipVoice
ENV LD_LIBRARY_PATH=/usr/local/cuda/lib64:/usr/local/nvidia/lib:/usr/local/nvidia/lib64:${LD_LIBRARY_PATH}

# MOSS-TTS-Nano ONNX 推理运行时已预装在 GPU 镜像中，Web UI 可在
# Kokoro、MOSS CPU、MOSS CUDA 之间切换而无需重新构建。
# ONNX Runtime 1.20.x 在 CUDA 12 上需要 cuDNN 9 运行时。
# cuDNN 精确版本统一由 constraints-gpu.lock 管理，与 Torch 依赖保持一致。
# 保留上游 OpenMOSS 许可证到预构建镜像中。
# Only export files required by the upstream ONNX runtime, never demo/training media.
COPY scripts/stage_runtime_sources.py /app/scripts/stage_runtime_sources.py
RUN if [ "$INSTALL_MOSS" = "true" ]; then \
      python3 /app/scripts/stage_runtime_sources.py stage-openmoss \
        "$MOSS_REPO" "$MOSS_REF" "$MOSS_TTS_NANO_PATH" && \
      mkdir -p /app/licenses && \
      cp "$MOSS_TTS_NANO_PATH/LICENSE" /app/licenses/MOSS-TTS-Nano-LICENSE && \
      python3 -m pip install --no-cache-dir -c /app/docker/constraints-gpu.lock sentencepiece huggingface_hub modelscope "$MOSS_RUNTIME_PACKAGE" "$MOSS_CUDNN_PACKAGE" && \
      python3 -c "import sys; sys.path.insert(0, '$MOSS_TTS_NANO_PATH'); import onnx_tts_runtime; print('MOSS ONNX runtime import smoke check: OK')"; \
    fi

# 先安装 pyproject 声明的完整依赖，再复制经常变化的源码。
# editable 安装指向 /app/src；后续复制的模块和静态资源直接生效。
# 可选 pip_config secret 只在构建时提供镜像源，不写入最终镜像。
COPY pyproject.toml README.md LICENSE NOTICE THIRD_PARTY_NOTICES.md ACKNOWLEDGEMENTS.md ./
COPY vendor/ZipVoice/LICENSE vendor/ZipVoice/LICENSE
COPY src/kokoro_tts/__init__.py src/kokoro_tts/__init__.py
RUN --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    python3 -m pip install -c /app/docker/constraints-gpu.lock -e ".[tn]" && \
    python3 /app/scripts/stage_runtime_sources.py prune-misaki

# ZipVoice 在标准 GPU 镜像中支持 PyTorch CUDA runtime，同时保留已冻结的 ONNX INT8 CPU fallback。
# 仍复用 onnxruntime-gpu 的 CPUExecutionProvider，不额外安装 onnxruntime CPU 包，避免覆盖 MOSS CUDA runtime。
COPY scripts/build_vocos_mel.py /app/scripts/build_vocos_mel.py
RUN --mount=type=tmpfs,target=/tmp/vocos-mel \
    --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    if [ "$INSTALL_ZIPVOICE" = "true" ]; then \
      python3 /app/scripts/build_vocos_mel.py --build /tmp/vocos-mel && \
      python3 -m pip install -c /app/docker/constraints-gpu.lock huggingface_hub lhotse /tmp/vocos-mel/*.whl pydub cn2an inflect safetensors; \
    fi

# 预装 spaCy 英文模型（misaki/kokoro 依赖，避免每次启动重新下载）。
COPY requirements/english-model.lock /app/requirements/english-model.lock
RUN --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    python3 -m pip install --no-deps --require-hashes -r /app/requirements/english-model.lock

COPY README_EN.md ./
COPY licenses/ licenses/
COPY src/ src/
COPY scripts/ scripts/
RUN python3 scripts/configure_nvidia_runtime.py && \
    python3 -c "import ctypes; ctypes.CDLL('libcudnn.so.9'); ctypes.CDLL('libcublas.so.12'); print('ONNX CUDA loader dependencies: OK')"
COPY vendor/ZipVoice/ /opt/ZipVoice/

COPY --from=zipvoice-piper /build/out/ /opt/angevoice/zipvoice-piper/
RUN if [ "$INSTALL_ZIPVOICE" = "true" ]; then \
      mkdir -p /app/licenses && cp /opt/ZipVoice/LICENSE /app/licenses/ZipVoice-Apache-2.0-LICENSE && \
      python3 -IB scripts/zipvoice_piper/install.py install /opt/angevoice/zipvoice-piper && \
      python3 /app/scripts/build_vocos_mel.py --verify && \
      python3 -c "import sys, onnxruntime as ort; assert 'CPUExecutionProvider' in ort.get_available_providers(); sys.path.insert(0, '/opt/ZipVoice'); from zipvoice.bin.infer_zipvoice_onnx import OnnxModel, generate_sentence; from zipvoice.tokenizer.tokenizer import EmiliaTokenizer; from zipvoice.utils.feature import VocosFbank; from kokoro_tts.zipvoice.runtime_cuda_torch import ZipVoiceTorchCudaRuntime; print('ZipVoice CUDA adapter + ONNX CPU fallback import smoke check: OK')"; \
    fi

# 构建阶段验证已安装依赖元数据一致性，尽早发现运行时依赖冲突。
RUN python3 -m pip check && \
    python3 -c "from importlib.metadata import version; assert version('torch') == '${PYTORCH_VERSION}+cu126'; assert version('torchaudio') == '${TORCHAUDIO_VERSION}+cu126'; assert version('torchcodec').split('+')[0] == '${TORCHCODEC_VERSION}'; print('Torch and audio runtime versions: OK')" && \
    python3 -c "from importlib.metadata import version; import jieba, tempfile; scratch = tempfile.TemporaryDirectory(); jieba.dt.tmp_dir = scratch.name; assert version('setuptools') == '84.1.0'; assert version('wheel') == '0.48.0'; assert list(jieba.cut('北京欢迎你')); scratch.cleanup(); print('Packaging tools and jieba smoke check: OK')"

# 仅更新 Ubuntu 主来源的系统组件，不更新 NVIDIA 附加来源的运行库。
RUN apt-get -o Dir::Etc::sourceparts=- update && \
    apt-get -o Dir::Etc::sourceparts=- upgrade -y --no-install-recommends && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# 构建阶段验证 Kokoro import 链，避免 transformers/torch 版本组合漂移到运行时才失败。
RUN python3 /app/scripts/stage_runtime_sources.py verify-misaki && \
    python3 -c "import torch, transformers; from kokoro import KModel, KPipeline; print('Kokoro import smoke check: OK'); print('torch:', torch.__version__); print('transformers:', transformers.__version__)"

# 验证参考音频与输出音频的实际读写，及时发现解码库缺失。
RUN python3 scripts/check_runtime_audio_io.py

# The release workflow requires a pinned native bundle. Local dev builds may omit it.
ARG TARGETARCH
ARG NATIVE_BUNDLE_REQUIRED=0
ARG NATIVE_MANIFEST_SHA256
RUN --mount=type=bind,source=.,target=/release-inputs,ro \
    set -eu; \
    if [ -n "${NATIVE_MANIFEST_SHA256:-}" ]; then \
      python3 /app/scripts/stage_native_runtime.py \
        --bundle /release-inputs/docker/native-bundle --profile gpu --cuda-profile cu126 \
        --arch "$TARGETARCH" --manifest-sha256 "$NATIVE_MANIFEST_SHA256" \
        --dest /opt/angevoice/native; \
    elif [ "$NATIVE_BUNDLE_REQUIRED" != 0 ]; then \
      echo "Missing NATIVE_MANIFEST_SHA256: a release requires the native runtime bundle." >&2; exit 1; \
    fi
COPY licenses/native/ /opt/angevoice/native-licenses/
ENV ANGEVOICE_NATIVE_ROOT=/opt/angevoice/native ANGEVOICE_NATIVE_PROVIDER=cuda

COPY docker/IMAGE_REVISION /app/IMAGE_REVISION
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 8000

# 容器探活只检查 HTTP 进程；模型状态由 /health 提供。
HEALTHCHECK --interval=30s --timeout=10s --start-period=300s --retries=3 \
  CMD ["python3", "-c", "import urllib.request; response = urllib.request.urlopen('http://localhost:8000/livez'); raise SystemExit(response.status != 200 or response.read(3) != b'ok')"]

ENTRYPOINT ["/entrypoint.sh"]
