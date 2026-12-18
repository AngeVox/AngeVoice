# License files / 许可证索引

AngeVoice 框架使用 [Apache License 2.0](../LICENSE)。版权信息见 [NOTICE](../NOTICE)，五个模型的原始来源、转换版本和运行库修改见[第三方声明](../THIRD_PARTY_NOTICES.md)。模型权重和运行库不是同一个组件，再分发时请分别保留对应的声明。

The framework uses [Apache License 2.0](../LICENSE). See [NOTICE](../NOTICE) and the [third-party notices](../THIRD_PARTY_NOTICES.md) for the five models, conversion sources and runtime changes. Keep model and runtime notices separate.

| 路径 / Path | 内容 / Contents |
| --- | --- |
| [vendor/ZipVoice/LICENSE](../vendor/ZipVoice/LICENSE) · [NOTICE](../vendor/ZipVoice/NOTICE) | ZipVoice inference source and adaptations / 推理源码与改动 |
| [Tacotron MIT](../vendor/ZipVoice/LICENSE.tacotron) | English text normalization in the vendored ZipVoice subset / 英文文本规范化 |
| [eSpeak NG GPL](runtime/espeak-ng-COPYING) | eSpeak NG in the phonemization dependencies / 音素处理依赖 |
| [espeakng-loader MIT](runtime/espeakng-loader-MIT) | Python loader only, not eSpeak NG itself / 仅适用于 Python 加载器 |
| [native/cosyvoice3/LICENSE](native/cosyvoice3/LICENSE) | audio.cpp, [CosyVoice 3 revision](https://github.com/0xShug0/audio.cpp/tree/12fdf0fc1ddaf6960a3b31b05ea1d53fca610b36) |
| [native/ming-omni/LICENSE](native/ming-omni/LICENSE) | audio.cpp, [Ming-Omni revision](https://github.com/0xShug0/audio.cpp/tree/2b19fdec9a1507610fa423ecc88bb49a52a1a07d) |
| [Ming conversion notice](native/ming-omni/adapter/NOTICE) · [License](native/ming-omni/adapter/LICENSE) · [audio.cpp](native/ming-omni/adapter/LICENSE.audio.cpp) | [AngeVox GGUF conversion and compatibility patch](https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/tree/be586c09a7d2612a1242f53304ffd649a3a48014) / 格式转换与适配 |
| [CosyVoice 3 components](native/cosyvoice3/external/) · [Ming-Omni components](native/ming-omni/external/) | cJSON, cpp-httplib, ggml, libyaml, LZ4, SentencePiece, utf8proc and Unicode data |
| [absl](native/shared/sentencepiece/third_party/absl/LICENSE) · [darts_clone](native/shared/sentencepiece/third_party/darts_clone/LICENSE) · [esaxx](native/shared/sentencepiece/third_party/esaxx/LICENSE) · [protobuf-lite](native/shared/sentencepiece/third_party/protobuf-lite/LICENSE) | SentencePiece subcomponents shared by both revisions / 两版共用的子组件声明 |

发布镜像中的原生库许可证位于 `/opt/angevoice/native-licenses/`，其他随镜像保留的许可证见 `/app/licenses/`。单独分发运行库时，请一并保留这些文件。

In release images, native runtime notices are under `/opt/angevoice/native-licenses/`; other bundled notices are under `/app/licenses/`. Include the corresponding files if distributing the libraries separately.
