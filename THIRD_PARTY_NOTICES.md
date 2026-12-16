# Third-Party Notices

The AngeVoice framework is licensed under Apache License 2.0. See `LICENSE` and `NOTICE`. Model weights, runtime libraries, data and other third-party components retain their own terms and attribution.

## What each package includes

| Distribution | Contents |
| --- | --- |
| Source repository and release ZIP | AngeVoice source, vendored ZipVoice inference code, build scripts and license files. No prebuilt audio.cpp libraries, GGUF checkpoints or user recordings. |
| Release Docker images | The selected CPU or CUDA builds of the two audio.cpp libraries, the Ming-Omni JSON specification, OpenMOSS runtime and ZipVoice inference code. Model weights are downloaded separately. |
| fnOS / FygoOS FPK | The installer and configuration use the matching Docker image. The FPK itself does not carry the native libraries or model weights. |
| Python wheel and Python source distribution | Python package and the notices listed in `pyproject.toml`. Supply the OpenMOSS and ZipVoice runtime trees, native libraries, Ming specification and model files separately as needed. |

## Speech models and runtime sources

### Kokoro

- Model: [hexgrad/Kokoro-82M-v1.1-zh](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh/tree/01e7505bd6a7a2ac4975463114c3a7650a9f7218), Apache-2.0.
- The Git/Docker dependencies use pinned upstream revisions of [Kokoro](https://github.com/hexgrad/kokoro/blob/dfb907a02bba8152ca444717ca5d78747ccb4bec/LICENSE) and [Misaki](https://github.com/hexgrad/misaki/blob/fba1236595f2d2bf21d414ba6e57d25256afada3/LICENSE), both Apache-2.0. The separate public-index Python build instead selects the 0.9.4 releases.

### MOSS-TTS-Nano / OpenMOSS

- [Runtime and license](https://github.com/OpenMOSS/MOSS-TTS-Nano/blob/b09d1962a7df4d4007146ea53880c4b282d83e39/LICENSE): Apache-2.0. Copyright 2026 OpenMOSS Team, Fudan University, SII and MOSI.
- The [ONNX speech model](https://modelscope.cn/models/openmoss/MOSS-TTS-Nano-100M-ONNX) and [audio tokenizer](https://modelscope.cn/models/openmoss/MOSS-Audio-Tokenizer-Nano-ONNX) are separate downloads. Their model cards declare Apache-2.0.

### ZipVoice / ZipVoice-Distill

- [k2-fsa/ZipVoice inference source](https://github.com/k2-fsa/ZipVoice) and [ZipVoice-Distill checkpoints](https://huggingface.co/k2-fsa/ZipVoice/tree/3baef9f2f52009cac656f4f8445b6e8f618a8235): Apache-2.0. The vendored source license is preserved at `vendor/ZipVoice/LICENSE`.
- The [Vocos 24 kHz vocoder](https://huggingface.co/charactr/vocos-mel-24khz/tree/a91e656a21df4e98ed0640ece71211deadd67933) is licensed separately under MIT. Its configuration and weights are downloaded to `models/zipvoice/vocos-mel-24khz/` by default.

### CosyVoice 3

- Original model: [FunAudioLLM/Fun-CosyVoice3-0.5B-2512](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512), Apache-2.0.
- Converted weights: [audio-cpp/audio.cpp-gguf, CosyVoice3-GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf/blob/e6b3a235765c7ded60d53f3bd40429cec9157c31/README.md). AngeVoice uses `cosyvoice3-q8_0.gguf`. The Apache-2.0 entry for CosyVoice 3 applies to this model, not every model in that collection.

### Ming-Omni-TTS 0.5B

- Original model: [inclusionAI/Ming-omni-tts-0.5B](https://huggingface.co/inclusionAI/Ming-omni-tts-0.5B/tree/9154772e7fbc585907b6237e3190790676f28975), Apache-2.0.
- [AngeVox conversion and compatibility files](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/tree/be586c09a7d2612a1242f53304ffd649a3a48014): unofficial, Apache-2.0. The `orig` GGUF keeps the original tensor precision and includes the converted CAMPPlus speaker encoder from the source model. It is not a Q8 conversion or a fine-tune.
- The [conversion notice](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/blob/be586c09a7d2612a1242f53304ffd649a3a48014/NOTICE) identifies the original inputs, the converter and the local changes. No endorsement by the model or runtime authors is implied.

## Native runtime and modifications

[audio.cpp](https://github.com/0xShug0/audio.cpp) is licensed under Apache-2.0, Copyright 2026 ShugoAI LLC. Its license is separate from those of the models it runs.

- CosyVoice 3 uses [revision 12fdf0f](https://github.com/0xShug0/audio.cpp/tree/12fdf0fc1ddaf6960a3b31b05ea1d53fca610b36).
- Ming-Omni uses [revision 2b19fde](https://github.com/0xShug0/audio.cpp/tree/2b19fdec9a1507610fa423ecc88bb49a52a1a07d) with the [AngeVox patch](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/blob/be586c09a7d2612a1242f53304ffd649a3a48014/audio.cpp.patch) and matching model specification. The patch adds model registration, loading, prompt handling, generation, streaming and reference support.
- The Legacy GPU build adjusts the required CUDA Toolkit version in a temporary copy of each revision's CMake configuration from 12.0 to 11.8. This is a local change, not an upstream support claim.

The source tree preserves the runtime licenses in `licenses/native/`. Release images copy this directory to `/opt/angevoice/native-licenses/`. Keep both model directories and the shared notices together. They cover audio.cpp, the Ming conversion files, cJSON, cpp-httplib, ggml, libyaml, LZ4, SentencePiece, utf8proc and Unicode data. The two pinned source trees have identical SentencePiece third-party license files for absl, darts_clone, esaxx and protobuf-lite, stored once under `shared/sentencepiece/third_party/`.

## Redistribution

Retain the framework license, copyright notice, acknowledgements, this document and the applicable license and attribution files for the components you distribute. Identify modifications where required. Review the terms for the actual binary packages, codecs, system libraries, GPU runtime and model assets in your distribution. Use reference recordings only with permission. AngeVoice does not claim ownership of third-party model weights, voices, tokenizer assets, training data or upstream runtime code.
