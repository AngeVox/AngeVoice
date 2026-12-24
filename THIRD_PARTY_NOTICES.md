# Third-Party Notices

The AngeVoice framework is licensed under Apache License 2.0. See `LICENSE` and `NOTICE`. Model weights, runtime libraries, data and other third-party components retain their own terms and attribution.

## What each package includes

| Distribution | Contents |
| --- | --- |
| Source repository and release ZIP | AngeVoice source, vendored ZipVoice inference code, build scripts, local runtime patches and license files. No prebuilt audio.cpp libraries, GGUF checkpoints or user recordings. |
| Release Docker images | The selected CPU or CUDA builds of the two audio.cpp libraries, the Ming-Omni JSON specification, OpenMOSS ONNX runtime and ZipVoice inference code. Model weights are downloaded separately. The OS, Python packages and optional media converters retain their individual terms. |
| fnOS / FygoOS FPK | The installer and configuration use the matching Docker image. The FPK itself does not carry the native libraries or model weights. |
| Python wheel and Python source distribution | Python package and the notices listed in `pyproject.toml`. Supply the OpenMOSS and ZipVoice runtime trees, native libraries, Ming specification and model files separately as needed. |

## Speech models and runtime sources

### Kokoro

- Model: [hexgrad/Kokoro-82M-v1.1-zh](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh/tree/01e7505bd6a7a2ac4975463114c3a7650a9f7218), Apache-2.0.
- The Git/Docker dependencies use pinned upstream revisions of [Kokoro](https://github.com/hexgrad/kokoro/blob/dfb907a02bba8152ca444717ca5d78747ccb4bec/LICENSE) and [Misaki](https://github.com/hexgrad/misaki/blob/fba1236595f2d2bf21d414ba6e57d25256afada3/LICENSE), both using Apache-2.0 at the project level. Release images omit Misaki's unused Vietnamese modules and keep the upstream notice. The separate public-index Python build declares the upstream 0.9.4 releases as dependencies; it does not bundle them.

### MOSS-TTS-Nano / OpenMOSS

- [Runtime and license](https://github.com/OpenMOSS/MOSS-TTS-Nano/blob/b09d1962a7df4d4007146ea53880c4b282d83e39/LICENSE): Apache-2.0. Copyright 2026 OpenMOSS Team, Fudan University, SII and MOSI. Release images include only the ONNX runtime sources and license notices, not the upstream training data or demo recordings.
- The [ONNX speech model](https://modelscope.cn/models/openmoss/MOSS-TTS-Nano-100M-ONNX) and [audio tokenizer](https://modelscope.cn/models/openmoss/MOSS-Audio-Tokenizer-Nano-ONNX) are separate downloads. Their model cards declare Apache-2.0.

### ZipVoice / ZipVoice-Distill

- [k2-fsa/ZipVoice inference source](https://github.com/k2-fsa/ZipVoice/tree/2f7326fbfe999a3ad179e3f1af82a424d4a62819) and [ZipVoice-Distill checkpoints](https://huggingface.co/k2-fsa/ZipVoice/tree/3baef9f2f52009cac656f4f8445b6e8f618a8235): Apache-2.0. The vendored source license is preserved at `vendor/ZipVoice/LICENSE`. See [the vendored notices](vendor/ZipVoice/NOTICE) for local modifications and the MIT-licensed Tacotron material in the English text normalizer. The vendored CPU (ONNX) and CUDA (PyTorch) inference scripts also add an optional progress callback to `generate_sentence`. In an image, these files are under `/opt/ZipVoice/`.
- The [Vocos 24 kHz vocoder](https://huggingface.co/charactr/vocos-mel-24khz/tree/a91e656a21df4e98ed0640ece71211deadd67933) is licensed separately under MIT. Its configuration and weights are downloaded to `models/zipvoice/vocos-mel-24khz/` by default.
- Docker builds use a local Mel inference subset of [Vocos 0.1.0](https://pypi.org/project/vocos/0.1.0/) (MIT, copyright 2023 Charactr Inc.). `scripts/build_vocos_mel.py` verifies the upstream source archive, omits training and EnCodec code and records the changes in `vocos-0.1.0+angevoice.mel.1.dist-info/licenses/NOTICE` alongside the original `LICENSE`. This local wheel is not an upstream release or part of the AngeVoice Python distribution.
- Installing the Python `zipvoice` extra uses upstream Vocos instead. Vocos 0.1.0 requires [EnCodec 0.1.1](https://pypi.org/project/encodec/0.1.1/), whose PyPI archive specifies CC BY-NC 4.0. Review that version's terms before commercial use or redistribution. Neither Vocos nor EnCodec is bundled in the AngeVoice wheel.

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
- Both builds include an AngeVoice patch for offline progress reporting: [CosyVoice 3](scripts/native-progress/cosyvoice3-v1.patch) and [Ming-Omni](scripts/native-progress/ming-omni-v1.patch). The optional callback runs synchronously after a non-empty decoded segment. [Ming v2](scripts/native-progress/ming-render-units-v2.patch) additionally reports completed acoustic patches during offline inference. It does not deliver audio or signal that the request is complete. See [the native notice](licenses/native/NOTICE).
- The [Ming scene patch](scripts/native-scene/ming-omni-v1.patch) uses the reference voice identity without its acoustic history when synthesizing speech with a background. It also tracks the seed and random number offset for cached voice cloning references.
- The [Ming sound patch](scripts/native-scene/ming-sound-v1.patch) uses separate FP32 noise draws per step and returns the final prediction before the last noise shift for standalone sound effects.
- The [Ming music patch](scripts/native-scene/ming-music-v1.patch) allows standalone music to stop at the requested length. Running out of context remains an error.
- The Legacy GPU build adjusts the required CUDA Toolkit version in a temporary copy of each revision's CMake configuration from 12.0 to 11.8. This is a local change, not an upstream support claim.

The source tree preserves the runtime licenses in `licenses/native/`. Release images copy this directory to `/opt/angevoice/native-licenses/`. Keep both model directories and the shared notices together. They cover audio.cpp, the Ming conversion files, cJSON, cpp-httplib, ggml, libyaml, LZ4, SentencePiece, utf8proc and Unicode data. The two pinned source trees have identical SentencePiece third-party license files for absl, darts_clone, esaxx and protobuf-lite, stored once under `shared/sentencepiece/third_party/`.

## Phonemization, media and GPU libraries

- Docker images include Explosion's [en_core_web_sm 3.8.0](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.8.0). The installed distribution includes both `LICENSE` and `LICENSES_SOURCES` for the model and its source acknowledgements.
- [Certifi 2026.10.18](https://pypi.org/project/certifi/2026.10.18/#files) is the pinned certificate bundle for the Docker runtime Python dependencies. It retains [MPL-2.0](https://www.mozilla.org/en-US/MPL/2.0/) and its own license file. The corresponding unmodified source distribution is available on the same release page. Base images and Python tooling may carry additional copies; retain the notices for the versions actually distributed.
- Linux images build a Docker-only phonemizer for ZipVoice from the [Piper phonemization code](https://github.com/easyaspi314/piper-phonemize-fix/tree/527bb500f6b5039cca8710174702c703b1a04718) (MIT) and [eSpeak NG](https://github.com/rhasspy/espeak-ng/tree/0f65aa301e0d6bae5e172cc74197d32a6182200f) (GPL-3.0-or-later). It provides only `phonemize_espeak`, not Tashkeel or an additional ONNX runtime. Retain the [adapter notices](scripts/zipvoice_piper/NOTICE.md), `licenses/`, `source.tar.gz` and `SHA256SUMS` under `/opt/angevoice/zipvoice-piper/` with the binaries. This does not replace the [Piper wheels](https://github.com/csukuangfj/piper-phonemize/releases/tag/2025.06.23) requested by the separate source-install extra.
- Kokoro's English frontend also uses [phonemizer-fork](https://pypi.org/project/phonemizer-fork/) and [espeakng-loader](https://github.com/thewh1teagle/espeakng-loader). The [eSpeak NG GPL text](licenses/runtime/espeak-ng-COPYING) is copied into release images under /app/licenses/runtime/. Keep the notices and provide Corresponding Source for the actual GPL-covered binaries and data when redistributing them.
- The Dockerfiles install the distributor's [FFmpeg](https://ffmpeg.org/legal.html) package. AngeVoice invokes the separate executable for optional audio formats. [TorchCodec](https://github.com/meta-pytorch/torchcodec#installing-torchcodec) can also use FFmpeg shared libraries for audio I/O. FFmpeg's effective license depends on the build configuration; check the installed package's copyright files under /usr/share/doc/, FFmpeg build flags and matching distributor source packages. Retain the binary notices and make the applicable corresponding sources available when redistributing a binary image. To identify the packaged version and find its source, see [Obtaining component sources](docs/LICENSE_COMPLIANCE.md#从哪里取得镜像组件的源码).
- CUDA runtime libraries and container bases are not licensed under AngeVoice's Apache-2.0 license. Review the [NVIDIA CUDA 11.8 terms](https://docs.nvidia.com/cuda/archive/11.8.0/eula/index.html), [CUDA 12.6.3 terms](https://docs.nvidia.com/cuda/archive/12.6.3/eula/index.html), applicable [cuDNN 9.10.2 terms](https://docs.nvidia.com/deeplearning/cudnn/backend/v9.10.2/reference/eula.html) and the license shipped with the actual CUDA base image. Keep the NVIDIA and other proprietary notices intact.

## Redistribution

Retain the framework license, copyright notice, acknowledgements, this document and the applicable license and attribution files for the components you distribute. Identify modifications where required. Review the terms for the actual binary packages, codecs, system libraries, GPU runtime and model assets in your distribution. Use reference recordings only with permission. AngeVoice does not claim ownership of third-party model weights, voices, tokenizer assets, training data or upstream runtime code.
