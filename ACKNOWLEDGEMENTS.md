# 致谢 / Acknowledgements

AngeVoice 把已有的语音模型接入同一个工作台和 API。感谢以下模型作者、运行库维护者和贡献者。

AngeVoice brings existing speech models together in one studio and API. Thank you to the authors, maintainers and contributors below.

## Kokoro

感谢 **hexgrad** 和 Kokoro 社区提供 [Kokoro-82M v1.1 Chinese](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh)，以及 Kokoro 和 Misaki 的开发者提供推理和读音处理工具。

Thanks to **hexgrad** and the Kokoro community for the default Chinese voice model, and to the Kokoro and Misaki developers for synthesis and pronunciation tools.

## MOSS-TTS-Nano / OpenMOSS

感谢 **OpenMOSS Team、复旦大学、SII 和 MOSI** 提供 [MOSS-TTS-Nano](https://github.com/OpenMOSS/MOSS-TTS-Nano) 和 ONNX 运行组件，让用户能使用内置音色或参考录音合成语音。

Thanks to the **OpenMOSS Team, Fudan University, SII and MOSI** for MOSS-TTS-Nano and its ONNX runtime for preset voices and reference-audio cloning.

## ZipVoice / k2-fsa

感谢 **k2-fsa** 的 [ZipVoice](https://github.com/k2-fsa/ZipVoice) 作者和贡献者提供语音克隆模型和推理代码，感谢 **Vocos** 开发者提供[声码器](https://huggingface.co/charactr/vocos-mel-24khz)。

Thanks to the **k2-fsa** contributors for the ZipVoice models and inference code, and to the **Vocos** developers for the vocoder.

## CosyVoice 3 / FunAudioLLM

感谢 **FunAudioLLM** 团队发布 [Fun-CosyVoice3-0.5B-2512](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512)。AngeVoice 使用 **audio-cpp** 提供的 [CosyVoice 3 Q8_0 GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf/tree/e6b3a235765c7ded60d53f3bd40429cec9157c31/CosyVoice3-GGUF)。

Thanks to **FunAudioLLM** for the original CosyVoice 3 model and to **audio-cpp** for the Q8_0 GGUF conversion used by AngeVoice.

## Ming-Omni-TTS / inclusionAI

感谢 **inclusionAI** 团队发布 [Ming-omni-tts-0.5B](https://huggingface.co/inclusionAI/Ming-omni-tts-0.5B) 和[参考实现](https://github.com/inclusionAI/Ming-omni-tts)。**AngeVox** 提供[非官方 GGUF 转换、模型配置和 audio.cpp 兼容补丁](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/tree/be586c09a7d2612a1242f53304ffd649a3a48014)。转换保留原始精度，没有重新训练或微调。

Thanks to **inclusionAI** for the original Ming-Omni-TTS model and reference implementation. **AngeVox** provides the unofficial GGUF conversion, model specification and audio.cpp compatibility patch. The conversion preserves the original precision without retraining or fine-tuning.

## audio.cpp

感谢 **ShugoAI LLC** 和 [audio.cpp](https://github.com/0xShug0/audio.cpp) 的贡献者提供原生推理库、C 接口和 GGUF 转换工具。CosyVoice 3 和 Ming-Omni 使用分别构建的运行库。

Thanks to **ShugoAI LLC** and the **audio.cpp** contributors for the native inference runtime, C API and GGUF tooling. AngeVoice builds separate libraries for CosyVoice 3 and Ming-Omni.

## 其他项目 / Other projects

也感谢 FastAPI、Uvicorn、PyTorch、ONNX Runtime、Hugging Face、ModelScope、jieba、pypinyin 和其他开源项目的维护者。各模型和组件的来源与许可见[第三方声明](THIRD_PARTY_NOTICES.md)。

We also thank the maintainers of FastAPI, Uvicorn, PyTorch, ONNX Runtime, Hugging Face, ModelScope, jieba, pypinyin and the wider open-source community. See the [third-party notices](THIRD_PARTY_NOTICES.md) for sources and licenses.
