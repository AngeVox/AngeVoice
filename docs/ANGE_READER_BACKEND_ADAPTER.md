# 阅读器与客户端接入

面向 AngeReader、Koodo 或自定义阅读器。完整协议见 [API 参考](API_REFERENCE.md)。启用 API key 时 HTTP 带 `Authorization: Bearer <key>`；浏览器 WS 可在首包传 `token`，原生 WS 也可带 Authorization 头。

## 能力与音色发现

`GET /v1/tts/capabilities` 返回服务 envelope，音色位于 `models[].voices`。下面仅展示与阅读器有关的字段，省略其他能力：

```json
{
  "service": "AngeVoice",
  "current_model": "kokoro",
  "formats": ["wav", "pcm"],
  "models": [{
    "id": "kokoro",
    "formats": ["wav", "pcm"],
    "voices": [{"id": "zm_010", "display_name": "中文男声 010", "gender": "male", "role_hints": ["male"]}]
  }]
}
```

`GET /v1/audio/voices?model=kokoro&detail=true` 也返回对象，`voices` 是 ID 列表，详细信息位于 `voice_details`，不是顶层数组：

```json
{
  "model": "kokoro",
  "voices": ["zm_010"],
  "count": 1,
  "voice_details": [{"id": "zm_010", "display_name": "中文男声 010", "gender": "male", "role_hints": ["male"]}]
}
```

只读发现不会加载模型权重。格式随 FFmpeg 配置变化，目录公开性由 `public_status_endpoints` 控制。

## HTTP 与 WebView 播放

从 `GET /v1/models` 读取可用模型和设备状态，不要把模型菜单写死。Docker 和飞牛默认开启 `kokoro`、`moss`、`zipvoice`、`cosyvoice3` 和 `ming-omni`。最小 JSON 请求：

```http
POST /v1/audio/speech
Content-Type: application/json
Authorization: Bearer YOUR_TOKEN

{"model":"kokoro","input":"要朗读的文本","voice":"zm_010","response_format":"wav","response_encoding":"base64"}
```

`response_encoding=base64` 返回 JSON，`audio` 是裸 base64，`audio_base64` 是 data URL，可赋给 `<audio>.src`。同时返回 `request_id`、`model`、`voice`、`media_type`、`sample_rate`、`channels` 和 `bytes`。默认 `binary` 直接返回音频字节。

MOSS 克隆使用 `/api/tts` multipart：`model=moss`、`text`、`voice=Junhao`、`prompt_audio=@reference.wav`。ZipVoice 临时克隆还须传入录音对应的 `prompt_text`。CosyVoice 3 和 Ming-Omni 普通语音克隆也需要这个字段。Ming-Omni 的带背景语音只用参考音色，无需原文。重复朗读建议先[保存一份共用音色](MODEL_RUNTIME.md#保存和复用音色)，在这四个模型中用 `"voice":"profile:shared:音色ID"` 复用。

## WS 播放与停止

连接 `/ws/v1/tts` 后发送 `text`，不要沿用 HTTP 的 `input`：

```json
{"model":"kokoro","text":"长文本内容","voice":"zm_010","format":"pcm_s16le","binary":false,"token":"YOUR_TOKEN"}
```

JSON 模式解码每个 audio 事件的 base64 `data`；binary 模式先收 audio 元数据，再收下一二进制消息。PCM 按事件的采样率/声道播放，不要假定所有模型的输出格式都相同。WAV 分包各有头，不能直接串接成一个合法 WAV。

发送 `{"type":"cancel"}` 或 `{"type":"stop"}` 取消本次请求。取消后底层任务可能仍短暂忙碌；若独立进程退出，下次合成需重新加载模型。监听 `done`、`cancelled`、`error`，并处理 `segment_error`；连接关闭或队列耗尽不等于成功完成。

401 时核对 key；有声音但无法播放时先检查 PCM/WAV、采样率和声道；克隆相似度需试听，清晰单人参考比延长录音更重要。参考录音的要求见 [用参考录音克隆声音](MODEL_RUNTIME.md#用参考录音克隆声音)。
