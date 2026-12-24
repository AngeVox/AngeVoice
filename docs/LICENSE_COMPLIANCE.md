# 许可证与署名

AngeVoice 框架按 [Apache License 2.0](../LICENSE) 发布，版权信息见 [NOTICE](../NOTICE)。模型、运行库、音色和其他资源分别遵循各自的使用条款。AngeVoice 不主张拥有第三方模型权重、分词资产、训练数据、录音或上游代码的所有权。

## 模型来自哪里

| 模型 | 原始来源 | AngeVoice 使用的版本 |
| --- | --- | --- |
| Kokoro | [hexgrad](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh) | Kokoro-82M v1.1 Chinese |
| MOSS-TTS-Nano | [OpenMOSS](https://github.com/OpenMOSS/MOSS-TTS-Nano) | [ONNX 语音模型](https://modelscope.cn/models/openmoss/MOSS-TTS-Nano-100M-ONNX)和[音频分词器](https://modelscope.cn/models/openmoss/MOSS-Audio-Tokenizer-Nano-ONNX) |
| ZipVoice | [k2-fsa](https://github.com/k2-fsa/ZipVoice) | ZipVoice-Distill，另用 [Vocos 声码器](https://huggingface.co/charactr/vocos-mel-24khz) |
| CosyVoice 3 | [FunAudioLLM](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) | [audio-cpp 提供的 Q8_0 GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf/tree/e6b3a235765c7ded60d53f3bd40429cec9157c31/CosyVoice3-GGUF) |
| Ming-Omni | [inclusionAI](https://huggingface.co/inclusionAI/Ming-omni-tts-0.5B) | [AngeVox 提供的非官方原精度 GGUF、模型配置和兼容补丁](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/tree/be586c09a7d2612a1242f53304ffd649a3a48014) |

这五款模型的上游声明为 Apache-2.0，Vocos 声码器为 MIT。格式转换不改变原模型的许可。CosyVoice 3 和 Ming-Omni 用到的 audio.cpp 运行库也采用 Apache-2.0，但它的子组件有各自的许可。具体版本、署名和改动见[第三方声明](../THIRD_PARTY_NOTICES.md)和[许可证索引](../licenses/README.md)。

## 安装包里有什么

- **源码仓库和发行 ZIP** 包含 AngeVoice 源码、ZipVoice 推理源码、构建脚本和许可证，不包含编译好的 audio.cpp 库或 GGUF 权重。
- **正式 Docker 镜像** 内置 OpenMOSS ONNX 和 ZipVoice 推理组件（不含上游训练、评测代码或示例录音）、CosyVoice 3 与 Ming-Omni 各自的 audio.cpp 运行库及 Ming 模型配置。模型权重按需下载。每个镜像只带对应模式的原生库。
- **飞牛 FPK** 负责安装和配置，运行时使用同版本 Docker 镜像。原生库在镜像里，不在 FPK 里。
- **Python wheel 和 Python 源码包** 按 `pyproject.toml` 中的 `license-files` 携带声明。使用其他模型时，按需另备 OpenMOSS、ZipVoice 推理源码、原生库、模型配置和权重。

**ZipVoice 的两种安装方式有区别。** Docker 构建只保留 Vocos 0.1.0 中把 Mel 频谱还原成声音的代码，不安装 EnCodec。原始 MIT 许可证和改动说明保存在 `vocos-0.1.0+angevoice.mel.1.dist-info/licenses/`。通过 Python 安装 `zipvoice` 可选依赖时，上游 Vocos 0.1.0 会另装 [EnCodec 0.1.1](https://pypi.org/project/encodec/0.1.1/)。该版本的 PyPI 源码包标注为 CC BY-NC 4.0（非商业性使用）。商用或再分发前，请单独核对授权。

镜像内可在 `/opt/angevoice/native-licenses/` 查看 audio.cpp 和相关组件的许可文件，在 `/opt/ZipVoice/` 查看 ZipVoice 的许可证和修改说明。英文模型 `en_core_web_sm` 随附 `LICENSE` 和 `LICENSES_SOURCES`，可通过 `python3 -m pip show -f en-core-web-sm` 查看文件位置。

## 再分发前检查

1. 保留 `LICENSE`、`NOTICE`、[第三方声明](../THIRD_PARTY_NOTICES.md)、[致谢](../ACKNOWLEDGEMENTS.md)和所分发组件的上游授权文件。按许可要求标注修改。
2. 分发 Docker 镜像时，保留 `/app/` 下的上述文件、`/app/licenses/` 和 `/opt/angevoice/native-licenses/`。单独分发原生库时，一并保留对应的运行库和子组件声明。
3. 如果另外附带模型文件、编解码器或其他二进制依赖，按实际打包内容逐项核对条款。使用他人的声音前，请先取得录音和声音使用授权。

## 语音前端、转码与 GPU 组件

- Python 依赖与 Docker 镜像内容不同。镜像省去 Misaki 的无用越南语模块；AngeVoice 的 PyPI 包仅声明依赖，不把上游 Misaki wheel 打进自己的包。
- Piper 和 Kokoro 的英文处理链会用到 eSpeak NG。分发带这些组件的镜像时，应保留各自的授权文件，并对照实际二进制提供相应源码及构建材料。FFmpeg 在这里是独立转码程序，许可取决于发行版实际编译选项，而不是 AngeVoice 的 Apache-2.0。
- CUDA 镜像和库遵循对应版本的 NVIDIA 和组件条款，保留原始通知。组件范围、链接和许可证路径见[第三方声明](../THIRD_PARTY_NOTICES.md#phonemization-media-and-gpu-libraries)。

## 从哪里取得镜像组件的源码

- **ZipVoice 的 Piper 和 eSpeak NG**：镜像内自带对应的源码、构建脚本和声明。如果已创建容器，可以用 `docker cp 容器名:/opt/angevoice/zipvoice-piper/source.tar.gz ./zipvoice-piper-source.tar.gz` 把源码包复制出来，无需启动服务。
- **Kokoro 的英文发音组件**：源码分别是 [phonemizer-fork 3.3.2（源代码包）](https://pypi.org/project/phonemizer-fork/3.3.2/#files)、[espeakng-loader（含构建脚本）](https://github.com/thewh1teagle/espeakng-loader/tree/0ddc87adf77e5850d7eeb542ac8a87d421b64daa)、[eSpeak NG](https://github.com/espeak-ng/espeak-ng/tree/4870adfa25b1a32b4361592f1be8a40337c58d6c) 和 [Sonic](https://github.com/waywardgeek/sonic/tree/fbf75c3d6d846bad3bb3d456cbc5d07d9fd8c104)。这套 eSpeak NG 和上面的 ZipVoice 副本不是同一版本。
- **FFmpeg**：在容器中运行 `dpkg-query -W -f='${source:Package} ${source:Version}\n' ffmpeg` 查看源码包名和完整版本（不要省略冒号前的数字或发行版后缀）。再查看 `/etc/os-release`：Debian 镜像从 [Debian FFmpeg 源码归档](https://snapshot.debian.org/package/ffmpeg/) 取对应版本，Ubuntu 镜像从 [Ubuntu FFmpeg 历史版本](https://launchpad.net/ubuntu/+source/ffmpeg/+publishinghistory) 取对应版本。下载同一版本的 `.dsc` 及其中列出的原始源码包和发行版补丁，而不是 FFmpeg 官网最新源码。
