# 模型选择与使用

打开 Studio，先选模型，再选音色或上传参考录音。第一次使用可以选 **Kokoro** 和一个内置音色，输入一句话试听。

## 选哪个模型

| 模型 | 适合什么场景 | 需要准备什么 |
| --- | --- | --- |
| Kokoro v1.1 Chinese | 日常朗读、短句试听和语音交互 | 选择一个内置音色 |
| MOSS-TTS-Nano | 使用内置音色，或根据一段录音生成相似的声音 | 选择内置音色，或上传参考录音 |
| ZipVoice | 用同一个声音朗读多段文字，或给长文配音 | 上传参考录音和对应原文，或选择已保存的音色 |

通过 API 调用时，三个模型的 ID 分别为 `kokoro`、`moss` 和 `zipvoice`。[API 参考](API_REFERENCE.md)

## 用参考录音克隆声音

尽量选一段清晰的单人录音，避开背景音乐、杂音和开头的长静音。可以上传 WAV 文件，也可以用 Studio 的麦克风录音。网页录音需要通过 HTTPS 或本机 `localhost` 打开 Studio。

- **MOSS-TTS-Nano**：上传录音后即可生成，参考录音的默认裁剪上限为 8 秒。[MOSS 音频调优](MOSS_AUDIO_QUALITY.md)
- **ZipVoice**：上传录音后，在「录音里念的文字」填写完全对应的原文。想在下次直接使用这组录音和原文，可以将它们保存为音色。

想缩短 ZipVoice 的合成等待，可用少于 3 秒的单人录音。AngeVoice 默认接受最长 15 秒的参考录音，并保留上传录音的完整时长。管理员可在后台调整上传上限。[ZipVoice 参考录音建议](https://github.com/k2-fsa/ZipVoice#31-prompt-length)

## 手动指定读音

在 Studio 选择 **Kokoro** 或 **ZipVoice**。在合成正文里，把要纠正的字换成小写拼音和声调数字，再用半角尖括号包住。每个音节写一对括号，`1` 到 `4` 对应一声到四声，`5` 表示轻声。未标注的文字按模型的普通读法处理。

| 想读的内容 | 粘贴到合成正文 |
| --- | --- |
| 时长，读 shí cháng | `录音的时<chang2>约三秒。` |
| 校长，读 xiào zhǎng | `校<zhang3>走进教室。` |
| 重新，读 chóng xīn | `我们<chong2><xin1>录一遍。` |

注意声母和声调。`<chang2>` 读 cháng，`<zhang3>` 读 zhǎng，`<chang3>` 读 chǎng。可使用默认的文本处理设置。克隆音色时，参考录音原文照实际录音填写。使用 MOSS-TTS-Nano 时，请在正文中输入普通汉字。[ZipVoice 手动标音说明](https://github.com/k2-fsa/ZipVoice#36-correcting-mispronounced-chinese-polyphone-characters)

## 流式播放与首次等待

开启流式播放后，Studio 会在收到可播放的音频时开始播放。Kokoro 和 ZipVoice 通常先生成一段再播，较长的第一句可能需要多等一会儿。生成过程中可以点「停止」，然后修改文字或开始下一次生成。

默认 Docker 和 fnOS 安装会在第一次生成时加载模型。长时间闲置或切换模型后，下次生成也可能需要重新加载。需要缩短首次等待时，可在管理后台启用「启动时加载模型」。这会提前占用内存或显存。[Docker 部署设置](DEPLOYMENT_PROFILES.md)

## 查看正在使用 CPU 还是 GPU

在管理后台的模型状态查看实际运行设备。服务配置为 CUDA 时，如果模型回退到了 CPU，状态中会显示原因。以下是 Docker 安装的默认设置。

| Docker 模式 | Kokoro | MOSS-TTS-Nano | ZipVoice |
| --- | --- | --- | --- |
| CPU | CPU | CPU | CPU |
| 标准 GPU | CUDA | CUDA 优先，可回退 CPU | CUDA 优先，可回退 CPU |
| 旧版 GPU 兼容模式 | CUDA | CPU | CPU |

通过 API 排查时，用 `/v1/models` 查看 `requested_provider` 和 `actual_provider`，再用 `fallback` 和 `fallback_reason` 确认是否回退及原因。如果后台显示模型处于休眠，可以发起一次合成再查看设备状态。[故障排查](TROUBLESHOOTING.md)
