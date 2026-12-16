# Third-Party Notices

AngeVoice framework code is released under the Apache License 2.0. See `LICENSE`.

AngeVoice integrates upstream models, runtime source and dependencies. Matching the core upstream license simplifies distribution, but upstream copyrights, notices and asset licenses remain with their respective authors.

## Core Apache-2.0 integrations

### Kokoro

- Upstream model family: Kokoro / Kokoro-82M
- Default model: `hexgrad/Kokoro-82M-v1.1-zh`
- Upstream license: Apache License 2.0, as declared by the upstream model card
- Role: default Chinese TTS engine/model integration
- Runtime source: Kokoro 0.9.4 at `dfb907a02bba8152ca444717ca5d78747ccb4bec` and Misaki 0.9.4 at `fba1236595f2d2bf21d414ba6e57d25256afada3`, the upstream Python 3.13 support commits. Source archives are SHA256-pinned in the dependency manifest and constraints; model asset revisions remain independently verified.

### MOSS-TTS-Nano / OpenMOSS

- Upstream project: `OpenMOSS/MOSS-TTS-Nano`
- Upstream license: Apache License 2.0
- Upstream copyright: OpenMOSS Team, Fudan University, SII and MOSI, as stated by the upstream license file
- Role: MOSS-TTS-Nano CPU/CUDA synthesis, preset voices and reference-audio cloning

### ZipVoice / ZipVoice-Distill

- Upstream project and model: `k2-fsa/ZipVoice`
- Upstream license: Apache License 2.0
- Role: zero-shot voice cloning on CPU through ONNX INT8 assets and on supported GPU deployments
- Vendored component: upstream Python inference source under `vendor/ZipVoice/` with its upstream `LICENSE` preserved
- Runtime assets: ZipVoice model assets are downloaded into the operator's persistent model directory when selected or first used

## Optional speech models and runtime

The following components are installed separately. AngeVoice does not bundle their shared libraries, GGUF weights or sample recordings.

| Component | License | Source |
| --- | --- | --- |
| audio.cpp (Copyright 2026 ShugoAI LLC) | Apache-2.0 | [Runtime license](https://github.com/0xShug0/audio.cpp/blob/12fdf0fc1ddaf6960a3b31b05ea1d53fca610b36/LICENSE) |
| Fun-CosyVoice3-0.5B-2512 | Apache-2.0 | [Original model](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) · [CosyVoice3 GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf/blob/e6b3a235765c7ded60d53f3bd40429cec9157c31/README.md) |

GGUF conversions retain the original model license. If you redistribute these components, include the applicable license texts and notices, identify modifications where required, and check the terms of any additional libraries. Use reference recordings only with permission.

## Other third-party runtime assets

### Vocos mel-24khz vocoder

ZipVoice synthesis uses a Vocos vocoder asset retrieved at runtime.

- Upstream model: `charactr/vocos-mel-24khz`
- Upstream license: MIT, as declared by the upstream model repository
- Runtime assets: `config.yaml` and `pytorch_model.bin`
- Persistent location: `/app/models/zipvoice/vocos-mel-24khz/`

## Distribution notes

Docker images may download or contain upstream runtime code or model assets. When redistributing source archives, Docker images or derived packages, preserve `LICENSE`, this notice, bundled upstream license files, and any license notices required by runtime assets. AngeVoice does not claim ownership of third-party model weights, voices, tokenizer assets, training data or upstream runtime code.
