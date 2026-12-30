# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.12.16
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

FROM python:${PYTHON_VERSION}-slim-bookworm

WORKDIR /app

# 系统依赖
# ffmpeg 用于可选 MP3 转码；建议配置 ANGEVOICE_FFMPEG_ENABLED，旧变量仍兼容
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    git \
    libsndfile1 \
    libgomp1 libatomic1 libstdc++6 \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ARG INSTALL_MOSS=true
ARG MOSS_REPO=https://github.com/OpenMOSS/MOSS-TTS-Nano.git
ARG MOSS_REF=b09d1962a7df4d4007146ea53880c4b282d83e39
ARG MOSS_RUNTIME_PACKAGE=onnxruntime>=1.20.0
ARG PYTORCH_VERSION=2.13.0
ARG TORCHAUDIO_VERSION=2.11.0
ARG TORCHCODEC_VERSION=0.13.0
ARG PIP_BOOTSTRAP_VERSION=26.2.1
ARG INSTALL_ZIPVOICE=true
ENV MOSS_TTS_NANO_PATH=/opt/MOSS-TTS-Nano
ENV ZIPVOICE_REPO_PATH=/opt/ZipVoice

# 依赖约束先复制到镜像中，后续 pip install 全部使用同一份约束，避免 transformers 等间接依赖漂移。

# CPU 版 PyTorch。官方 CPU index 的安装命令使用不带 +cpu 后缀的版本约束；
# 这样同一 Dockerfile 可同时解析 linux/amd64 与 linux/arm64 wheel。
# AngeVoice/MOSS 推理不需要 torchvision，保持镜像更轻。
# 注意：不使用 -c constraints.txt，因为 PyTorch 专用 index 无法解析其中的 jinja2 等非 torch 依赖。
# Pin pip before CPU-index resolution to avoid the old PEP 658 non-canonical-name bug.
RUN python3 -m pip install --no-cache-dir \
    "pip==${PIP_BOOTSTRAP_VERSION}"

RUN python3 -m pip install --no-cache-dir \
    "torch==${PYTORCH_VERSION}" \
    "torchaudio==${TORCHAUDIO_VERSION}" \
    "torchcodec==${TORCHCODEC_VERSION}" \
    --index-url https://download.pytorch.org/whl/cpu

# constraints 不会主动升级未被请求的包，显式替换基础镜像的打包工具。
# Keep Torch bootstrap cache independent from security constraints.
COPY constraints.txt ./

RUN python3 -m pip install --no-cache-dir -c /app/constraints.txt setuptools "wheel==0.48.0"

# MOSS-TTS-Nano CPU ONNX 推理运行时。MOSS-TTS-Nano 官方仓库是推理代码来源，
# AngeVoice 通过 MOSS_TTS_NANO_PATH 环境变量引用它。
# 保留上游 OpenMOSS 许可证到预构建镜像中。
# Only export files required by the upstream ONNX runtime, never demo/training media.
COPY scripts/stage_runtime_sources.py /app/scripts/stage_runtime_sources.py
RUN if [ "$INSTALL_MOSS" = "true" ]; then \
      python3 /app/scripts/stage_runtime_sources.py stage-openmoss \
        "$MOSS_REPO" "$MOSS_REF" "$MOSS_TTS_NANO_PATH" && \
      mkdir -p /app/licenses && \
      cp "$MOSS_TTS_NANO_PATH/LICENSE" /app/licenses/MOSS-TTS-Nano-LICENSE && \
      python3 -m pip install --no-cache-dir -c /app/constraints.txt sentencepiece huggingface_hub modelscope "$MOSS_RUNTIME_PACKAGE" && \
      python3 -c "import sys; sys.path.insert(0, '$MOSS_TTS_NANO_PATH'); import onnx_tts_runtime; print('MOSS ONNX runtime import smoke check: OK')"; \
    fi

# 复制项目
COPY pyproject.toml README.md README_EN.md LICENSE NOTICE THIRD_PARTY_NOTICES.md ACKNOWLEDGEMENTS.md ./
COPY vendor/ZipVoice/LICENSE vendor/ZipVoice/LICENSE
COPY licenses/ licenses/
COPY src/ src/
COPY scripts/ scripts/
COPY vendor/ZipVoice/ /opt/ZipVoice/

# 安装项目。使用 editable 模式让 Compose 挂载的模板/静态资源能立即生效。
RUN --mount=type=tmpfs,target=/tmp/vocos-mel \
    if [ "$INSTALL_ZIPVOICE" = "true" ]; then \
      python3 /app/scripts/build_vocos_mel.py --build /tmp/vocos-mel && \
      python3 -IB scripts/zipvoice_piper/install.py requirements pyproject.toml > /tmp/vocos-mel/zipvoice.txt && \
      python3 -m pip install --no-cache-dir -c /app/constraints.txt -e ".[tn]" /tmp/vocos-mel/*.whl -r /tmp/vocos-mel/zipvoice.txt && \
      python3 /app/scripts/stage_runtime_sources.py prune-misaki && \
      mkdir -p /app/licenses && cp /opt/ZipVoice/LICENSE /app/licenses/ZipVoice-Apache-2.0-LICENSE; \
    else \
      python3 -m pip install --no-cache-dir -c /app/constraints.txt -e ".[tn]" && \
      python3 /app/scripts/stage_runtime_sources.py prune-misaki; \
    fi

# 构建阶段即验证 ZipVoice ONNX CPU 推理导入链，避免到 NAS 首次合成时才暴露遗漏依赖。
# 此检查不下载权重、不加载模型，也不会将权重固化进镜像。
COPY --from=zipvoice-piper /build/out/ /opt/angevoice/zipvoice-piper/
RUN if [ "$INSTALL_ZIPVOICE" = "true" ]; then \
      python3 -IB scripts/zipvoice_piper/install.py install /opt/angevoice/zipvoice-piper && \
      python3 /app/scripts/build_vocos_mel.py --verify && \
      python3 -c "import sys; sys.path.insert(0, '/opt/ZipVoice'); from zipvoice.bin.infer_zipvoice_onnx import OnnxModel, generate_sentence; from zipvoice.tokenizer.tokenizer import EmiliaTokenizer; from zipvoice.utils.feature import VocosFbank; print('ZipVoice ONNX CPU import smoke check: OK')"; \
    fi

# 预装 spaCy 英文模型（misaki/kokoro 依赖，避免每次启动重新下载）
COPY requirements/english-model.lock /app/requirements/english-model.lock
RUN python3 -m pip install --no-cache-dir --no-deps --require-hashes -r /app/requirements/english-model.lock
RUN python3 -m pip check

# 更新基础镜像遗留的系统组件；保守升级不新增包、不切换发行版。
RUN apt-get update && apt-get upgrade -y --no-install-recommends && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# 构建阶段验证 Kokoro import 链，避免 transformers/torch 版本组合漂移到运行时才失败。
RUN python3 /app/scripts/stage_runtime_sources.py verify-misaki && \
    python3 -c "import torch, transformers; from kokoro import KModel, KPipeline; print('Kokoro import smoke check: OK'); print('torch:', torch.__version__); print('transformers:', transformers.__version__)"

# Validate actual reference/output audio I/O, not only runtime imports.
RUN python3 scripts/check_runtime_audio_io.py

# 同时验证实际工具版本与分词资源读取，避免旧上限或基础镜像工具残留。
RUN python3 -c "from importlib.metadata import version; import jieba, tempfile; scratch = tempfile.TemporaryDirectory(); jieba.dt.tmp_dir = scratch.name; assert version('setuptools') == '84.1.0'; assert version('wheel') == '0.48.0'; assert list(jieba.cut('北京欢迎你')); scratch.cleanup(); print('Packaging tools and jieba smoke check: OK')"

# The release workflow requires a pinned native bundle. Local dev builds may omit it.
ARG TARGETARCH
ARG NATIVE_BUNDLE_REQUIRED=0
ARG NATIVE_MANIFEST_SHA256
RUN --mount=type=bind,source=.,target=/release-inputs,ro \
    set -eu; \
    if [ -n "${NATIVE_MANIFEST_SHA256:-}" ]; then \
      python3 /app/scripts/stage_native_runtime.py \
        --bundle /release-inputs/docker/native-bundle --profile cpu \
        --arch "$TARGETARCH" --manifest-sha256 "$NATIVE_MANIFEST_SHA256" \
        --dest /opt/angevoice/native; \
    elif [ "$NATIVE_BUNDLE_REQUIRED" != 0 ]; then \
      echo "Missing NATIVE_MANIFEST_SHA256: a release requires the native runtime bundle." >&2; exit 1; \
    fi
COPY licenses/native/ /opt/angevoice/native-licenses/
ENV ANGEVOICE_NATIVE_ROOT=/opt/angevoice/native ANGEVOICE_NATIVE_PROVIDER=cpu

COPY docker/IMAGE_REVISION /app/IMAGE_REVISION
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 8000

# 容器探活只检查 HTTP 进程；模型状态由 /health 提供。
HEALTHCHECK --interval=30s --timeout=10s --start-period=300s --retries=3 \
  CMD ["python3", "-c", "import urllib.request; response = urllib.request.urlopen('http://localhost:8000/livez'); raise SystemExit(response.status != 200 or response.read(3) != b'ok')"]

ENTRYPOINT ["/entrypoint.sh"]
