# PyPI 发布说明

AngeVoice 2.7.3 的 PyPI 包名为 `angevoice`，适用于 Python 3.12。源码仍支持 Python 3.11–3.13。用户安装方式见 [安装与启动](../README.md#安装与启动)。

## 发布条件

PyPI 要求发行包的所有依赖都能通过索引解析，包括可选依赖。源码安装使用 GitHub 上的 Kokoro、Misaki 和 Piper Phonemize。发布前需确认公共索引中的版本适用于目标系统，从实际构建的 wheel 安装基础包，验证 Kokoro 合成，再为其他模型分别准备运行组件和权重，逐一验证。[Python 直接 URL 依赖规则](https://setuptools.pypa.io/en/latest/userguide/dependency_management.html#direct-url-dependencies)

## 构建并检查发行包

从空的 `dist` 目录开始，用 Python 3.12 和公共索引构建脚本生成 wheel 和源码包。直接从仓库运行 python -m build 会保留源码开发用的直接 URL。

```bash
python -m pip install build twine tomli-w
python scripts/build_pypi_dist.py
python -m twine check --strict dist/*
python scripts/check_pypi_dist.py dist
```

检查脚本验证包名、版本、依赖和 `Requires-Python: ==3.12.*`。正式发布时传入与版本号匹配的 `--tag`。**PyPI Package** 工作流检查 Linux 和 Windows 的 Python 3.12 依赖解析、Piper 原生模块和命令行入口。不把这些检查当成真实合成；还需用同一份 wheel 在两个系统的空环境安装并合成，核对音频、许可证和模型依赖。Docker 和 fnOS 不依赖 PyPI 上传。

从 wheel 验证 MOSS 时，安装官方 ONNX 运行组件，或将 `MOSS_TTS_NANO_PATH` 指向 OpenMOSS 源码。验证 ZipVoice 时，将 `ZIPVOICE_REPO_PATH` 指向包含 `zipvoice/` 的源码根目录。CosyVoice 3 和 Ming-Omni 需另备各自的 audio.cpp 运行库及 GGUF 权重，Ming-Omni 还需配套的 `ming_omni_tts.json`。验证 Kokoro 英文语音时，在同一 Python 环境准备 `en_core_web_sm`，并选择已经下载的英文音色。[spaCy 英文模型](https://spacy.io/models/en#en_core_web_sm)

## 使用 GitHub Trusted Publishing

在 PyPI 将 `angevoice` 关联到 `AngeVox/AngeVoice`、工作流 `pypi.yml` 和 GitHub 环境 `pypi`。首次上传时可使用 Pending Trusted Publisher。将该环境的部署权限限制到发布标签。

打标签不会自动上传 PyPI。在 GitHub Actions 手动运行 **PyPI Package**，默认只构建和检查。正式发布时选择与包版本相同的 `v` 标签，再启用 `publish`。工作流检查通过后上传同一批包。[配置 Trusted Publishing](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
