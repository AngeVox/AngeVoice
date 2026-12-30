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

FROM nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /app

# Legacy GPU 配置：使用 CUDA 11.8 运行时，兼容旧款驱动和显卡。
# ffmpeg 用于可选 MP3 输出；建议配置 ANGEVOICE_FFMPEG_ENABLED，旧变量仍兼容。
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      ca-certificates \
      git \
      libsndfile1 \
      libgomp1 libatomic1 libstdc++6 \
      ffmpeg \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# Official python-build-standalone runtime, pinned by release and SHA256.
# Keep CUDA/driver compatibility independent from the Ubuntu system Python.
ADD --checksum=sha256:6774c7f49ee21c1723f7ac91961a5bf9f3ee3ae6e4d82ff58bd358958b546461 https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-x86_64-unknown-linux-gnu-install_only.tar.gz /tmp/python-runtime.tar.gz
RUN tar -xzf /tmp/python-runtime.tar.gz -C /opt && rm /tmp/python-runtime.tar.gz
ENV PATH="/opt/python/bin:${PATH}"
RUN python3 -c "import sys; assert sys.version_info[:3] == (3, 12, 16)" && python3 -m pip install --upgrade pip

ARG PYTORCH_VERSION=2.6.0

# 依赖约束先复制到镜像中，后续 pip install 全部使用同一份约束，避免 transformers 等间接依赖漂移。

# CUDA 11.8 版 PyTorch 比 CUDA 12.x 更保守，适合旧 GPU 环境。
# AngeVoice/MOSS 推理不需要 torchvision，保持镜像更轻。
# 注意：不使用 -c constraints-legacy-gpu.lock，因为 CUDA index 无法解析其中的非 torch 依赖。
RUN python3 -m pip install --no-cache-dir \
    "torch==${PYTORCH_VERSION}+cu118" \
    "torchaudio==${PYTORCH_VERSION}+cu118" \
    --index-url https://download.pytorch.org/whl/cu118

# Keep Torch bootstrap cache independent from security constraints.
COPY docker/constraints-legacy-gpu.lock /app/docker/constraints-legacy-gpu.lock

# 打包工具版本由本画像 constraints 管理；jieba 使用自身文件读取兼容分支。
# 安装顺序区分 Torch 专用索引与画像工具约束。
RUN --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    python3 -m pip install -c /app/docker/constraints-legacy-gpu.lock setuptools "wheel==0.48.0"

ARG INSTALL_MOSS=true
ARG INSTALL_ZIPVOICE=true
ARG MOSS_REPO=https://github.com/OpenMOSS/MOSS-TTS-Nano.git
ARG MOSS_REF=b09d1962a7df4d4007146ea53880c4b282d83e39
ARG MOSS_RUNTIME_PACKAGE=onnxruntime-gpu==1.20.1
ARG MOSS_RUNTIME_INDEX_URL=https://aiinfra.pkgs.visualstudio.com/PublicPackages/_packaging/onnxruntime-cuda-11/pypi/simple/
ENV MOSS_TTS_NANO_PATH=/opt/MOSS-TTS-Nano
ENV ZIPVOICE_REPO_PATH=/opt/ZipVoice
ENV LD_LIBRARY_PATH=/usr/local/cuda/lib64:/usr/local/nvidia/lib:/usr/local/nvidia/lib64:${LD_LIBRARY_PATH}

# MOSS-TTS-Nano ONNX 推理运行时也预装在 legacy GPU 镜像中，
# Compose 默认启用 MOSS CUDA，允许在不可用时回退到 CPU。
# 保留上游 OpenMOSS 许可证到预构建镜像中。
# Only export files required by the upstream ONNX runtime, never demo/training media.
COPY scripts/stage_runtime_sources.py /app/scripts/stage_runtime_sources.py
RUN if [ "$INSTALL_MOSS" = "true" ]; then \
      python3 /app/scripts/stage_runtime_sources.py stage-openmoss \
        "$MOSS_REPO" "$MOSS_REF" "$MOSS_TTS_NANO_PATH" && \
      mkdir -p /app/licenses && \
      cp "$MOSS_TTS_NANO_PATH/LICENSE" /app/licenses/MOSS-TTS-Nano-LICENSE && \
      python3 -m pip install --no-cache-dir -c /app/docker/constraints-legacy-gpu.lock sentencepiece huggingface_hub modelscope coloredlogs flatbuffers numpy packaging protobuf sympy && \
      python3 -m pip install --no-cache-dir -c /app/docker/constraints-legacy-gpu.lock --index-url "$MOSS_RUNTIME_INDEX_URL" "$MOSS_RUNTIME_PACKAGE" && \
      python3 -c "import sys; sys.path.insert(0, '$MOSS_TTS_NANO_PATH'); import onnx_tts_runtime; print('MOSS ONNX runtime import smoke check: OK')"; \
    fi

COPY pyproject.toml README.md LICENSE NOTICE THIRD_PARTY_NOTICES.md ACKNOWLEDGEMENTS.md ./
COPY vendor/ZipVoice/LICENSE vendor/ZipVoice/LICENSE
COPY src/kokoro_tts/__init__.py src/kokoro_tts/__init__.py
# 完整项目依赖在源码复制前安装；pip_config secret 可选且不会进入镜像。
RUN --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    python3 -m pip install -c /app/docker/constraints-legacy-gpu.lock -e ".[tn]" && \
    python3 /app/scripts/stage_runtime_sources.py prune-misaki

# ZipVoice 使用已冻结的 ONNX INT8 CPU runtime。GPU 镜像复用 onnxruntime-gpu 的 CPUExecutionProvider，
# 不额外安装 onnxruntime CPU 包，避免覆盖 MOSS 的 CUDA runtime。
COPY scripts/build_vocos_mel.py /app/scripts/build_vocos_mel.py
RUN --mount=type=tmpfs,target=/tmp/vocos-mel \
    --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    if [ "$INSTALL_ZIPVOICE" = "true" ]; then \
      python3 /app/scripts/build_vocos_mel.py --build /tmp/vocos-mel && \
      python3 -m pip install -c /app/docker/constraints-legacy-gpu.lock huggingface_hub lhotse /tmp/vocos-mel/*.whl pydub cn2an inflect safetensors; \
    fi

# 预装 spaCy 英文模型，避免容器启动时联网下载。
COPY requirements/english-model.lock /app/requirements/english-model.lock
RUN --mount=type=cache,id=angevoice-pip,target=/root/.cache/pip,sharing=locked \
    --mount=type=secret,id=pip_config,target=/etc/pip.conf,required=false \
    python3 -m pip install --no-deps --require-hashes -r /app/requirements/english-model.lock

COPY README_EN.md ./
COPY licenses/ licenses/
COPY src/ src/
COPY scripts/ scripts/
RUN python3 scripts/configure_nvidia_runtime.py
COPY vendor/ZipVoice/ /opt/ZipVoice/

COPY --from=zipvoice-piper /build/out/ /opt/angevoice/zipvoice-piper/
RUN if [ "$INSTALL_ZIPVOICE" = "true" ]; then \
      mkdir -p /app/licenses && cp /opt/ZipVoice/LICENSE /app/licenses/ZipVoice-Apache-2.0-LICENSE && \
      python3 -IB scripts/zipvoice_piper/install.py install /opt/angevoice/zipvoice-piper && \
      python3 /app/scripts/build_vocos_mel.py --verify && \
      python3 -c "import sys, onnxruntime as ort; assert 'CPUExecutionProvider' in ort.get_available_providers(); sys.path.insert(0, '/opt/ZipVoice'); from zipvoice.bin.infer_zipvoice_onnx import OnnxModel, generate_sentence; from zipvoice.tokenizer.tokenizer import EmiliaTokenizer; from zipvoice.utils.feature import VocosFbank; print('ZipVoice ONNX CPU provider import smoke check: OK')"; \
    fi

# 构建阶段验证已安装依赖元数据一致性，尽早发现运行时依赖冲突。
RUN python3 -m pip check && \
    python3 -c "from importlib.metadata import version; import jieba, tempfile; scratch = tempfile.TemporaryDirectory(); jieba.dt.tmp_dir = scratch.name; assert version('setuptools') == '84.1.0'; assert version('wheel') == '0.48.0'; assert list(jieba.cut('北京欢迎你')); scratch.cleanup(); print('Packaging tools and jieba smoke check: OK')"

# 仅更新 Ubuntu 主来源的系统组件，不更新 NVIDIA 附加来源的运行库。
RUN apt-get -o Dir::Etc::sourceparts=- update && \
    apt-get -o Dir::Etc::sourceparts=- upgrade -y --no-install-recommends && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# 构建阶段验证 Kokoro import 链，避免 transformers/torch 版本组合漂移到运行时才失败。
RUN python3 /app/scripts/stage_runtime_sources.py verify-misaki && \
    python3 -c "import torch, transformers; from kokoro import KModel, KPipeline; print('Kokoro import smoke check: OK'); print('torch:', torch.__version__); print('transformers:', transformers.__version__)"

# Validate actual reference/output audio I/O, not only runtime imports.
RUN python3 scripts/check_runtime_audio_io.py

# The release workflow requires a pinned native bundle. Local dev builds may omit it.
ARG TARGETARCH
ARG NATIVE_BUNDLE_REQUIRED=0
ARG NATIVE_MANIFEST_SHA256
RUN --mount=type=bind,source=.,target=/release-inputs,ro \
    set -eu; \
    if [ -n "${NATIVE_MANIFEST_SHA256:-}" ]; then \
      python3 /app/scripts/stage_native_runtime.py \
        --bundle /release-inputs/docker/native-bundle --profile legacy-gpu --cuda-profile cu118 \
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
