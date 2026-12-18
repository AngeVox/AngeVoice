# MOSS 音频质量与长文本调优

MOSS 中英混合效果受模型能力限制。AngeVoice 的分段、静音压缩、峰值保护和缓冲可以改善播放表现，不能保证修复吞字、漂移或英文读音。保留原始文本和音频作对照，最终以试听为准。

## 参数与实际默认值

| 参数 | 程序默认 | 用途与注意事项 |
| --- | --- | --- |
| `MOSS_SEGMENT_LENGTH` | 120 | 外层文本分段；增大可能提升连贯性，也增加延迟和资源压力 |
| `MOSS_VOICE_CLONE_MAX_TEXT_TOKENS` | 56 | runtime 内部文本切片预算 |
| `MOSS_MAX_NEW_FRAMES` | 320 | 生成帧上限；过小可能截尾，过大可能拖慢或重复 |
| `MOSS_SAMPLE_MODE` / `MOSS_SEED` | fixed / 1234 | 便于同输入对照；不保证跨硬件输出逐字节一致 |
| `MOSS_MIXED_ENGLISH_POLICY` | translate | 对已有映射的英文短语转中文；`preserve` 保留英文，不是通用翻译器 |
| `MOSS_REALTIME_STREAMING_DECODE` | true | 官方逐帧解码；设备出现边界噪声时对照关闭后的效果 |
| `MOSS_STREAM_CHUNK_SECONDS` | 0.40 | 输出小包时长 |
| `MOSS_STREAM_PREBUFFER_SECONDS` | 0.75 | 浏览器预缓冲；标准/legacy Docker Compose 覆盖为 3.0，fnOS 模板为 0.75 |
| `MOSS_STREAM_QUEUE_MAX_ITEMS` | 8 | producer 队列容量，不等于端到端背压 |
| `MOSS_MAX_SILENCE_MS` | 480 | 后处理连续静音上限，可能改变自然停顿 |
| `MOSS_CROSSFADE_MS` | 12 | 非流式拼接过渡；过大可能抹掉辅音 |
| `MOSS_SEGMENT_PAUSE_MS` | 80 | 外层分段间停顿 |
| `MOSS_RUNTIME_PAUSE_MAX_MS` | 350 | 内部分段停顿上限 |
| `MOSS_OUTPUT_TARGET_PEAK` / `MOSS_OUTPUT_GAIN` | 0.86 / 0.94 | 波形峰值保护与增益；不能补回缺失语音 |
| `MOSS_PROMPT_AUDIO_MAX_SECONDS` | 8 | 参考音频裁剪上限 |
| `MOSS_PROMPT_CACHE_MAX_ITEMS` | 8 | 编码参考缓存条目数 |

上述为源码默认，不代表后台已保存配置或部署覆盖值。配置按默认值 → ENV → runtime 文件 → 显式调用参数生效，实际值在管理后台查看。首次加载和流式播放的说明见 [模型使用指南](MODEL_RUNTIME.md#流式播放与首次等待)。

## 调整顺序

1. 固定文本、参考录音和种子；参考音频使用清晰单人声音，减少背景音乐。
2. 先用默认分段和单请求并发。OOM 时缩短参考音频到 5 秒，核对实际 Provider 与其他显存使用者，不先提高并发。
3. WAV 正常但网页播放断续时，提高预缓冲；这增加起播等待，不加速推理。
4. 中文过碎时，小步增加分段；吞尾时对照提高帧预算或缩短文本段。没有所有硬件通用的高显存参数档。
5. 混合英文读音仍差时，对照 `preserve` 与 `translate`，必要时改写文本或选择其他模型，勿靠音频滤镜宣称模型质量改善。

管理后台提供 NAS 稳定、长文本旁白、低延迟和克隆质量预设。应用前先看预设调整了哪些设置，再用同一段文本和参考录音试听，便于比较音质与等待时间。

## 客观诊断

从工作台下载一小段 WAV（PCM16），在 AngeVoice 源码根目录用 Python 3 运行下面的命令。把 `output.wav` 换成实际文件路径。这个检查只读取本地文件，不会启动模型。

```bash
python3 - output.wav <<'PYTHON'
import sys
import wave
from scripts.smoke_audio import measure_signal

with wave.open(sys.argv[1], "rb") as audio:
    pcm = audio.readframes(audio.getnframes())
    print(measure_signal(pcm, audio.getframerate(), audio.getnchannels(), audio.getsampwidth()))
PYTHON
```

每个声道返回一组数据。`active_ratio` 是有声时间窗的占比，`clip_ratio` 是接近满幅的采样点比例，`longest_silence_s` 和 `tail_silence_s` 是最长静音和结尾静音的秒数。这些数值有助于定位失真或长停顿，不能判断漏字、发音准确性或音色相似度。HTTP/WS 分句可能不同，不以时长差异单独判定丢词。当前部署依赖与硬件范围见 [依赖安全基线](DEPENDENCY_SECURITY.md)。
