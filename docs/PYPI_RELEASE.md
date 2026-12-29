# 通过 PyPI 安装 AngeVoice

AngeVoice 的 PyPI 包名是 `angevoice`。请在 Python 3.12 虚拟环境中安装 [PyPI 修复版](https://pypi.org/project/angevoice/2.7.3.post1/)，以解决首次从魔搭下载 Kokoro 失败的问题。

```bash
python -m pip install "angevoice==2.7.3.post1"
export ANGEVOICE_MODELS_ROOT="$HOME/.angevoice/models"
angevoice serve --host 127.0.0.1 --port 8100
```

每次打开新终端，启动前先设置模型目录，这样普通用户也能把模型下载到自己的主目录。Windows PowerShell 请把 `export` 那一行换成 `$env:ANGEVOICE_MODELS_ROOT = "$HOME/.angevoice/models"`。

在同一台电脑打开 `http://127.0.0.1:8100`，用 Kokoro 生成第一段语音。第一次生成需要准备模型权重和音色文件。PyPI 包不包含模型权重、其他模型的运行库、系统音频库或 GPU 驱动。

如果要在 NAS 上运行，或想更省事地使用其他模型，请用 [Docker](DEPLOYMENT_PROFILES.md) 或 [飞牛安装包](FNOS_FPK.md)。[Python 包说明](../packaging/pypi/README.md)列出了可选依赖和各模型还需要哪些文件。

如果另装 `zipvoice` 可选依赖，Vocos 0.1.0 还会安装标注为非商业性使用的 EnCodec 0.1.1。商用或再分发前，请先看[安装方式和许可区别](LICENSE_COMPLIANCE.md)。
