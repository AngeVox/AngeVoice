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

公开模型使用 `kokoro`、`moss`、`zipvoice`。最小 JSON 请求：

```http
POST /v1/audio/speech
Content-Type: application/json
Authorization: Bearer YOUR_TOKEN

{"model":"kokoro","input":"要朗读的文本","voice":"zm_010","response_format":"wav","response_encoding":"base64"}
```

`response_encoding=base64` 返回 JSON，`audio` 是裸 base64，`audio_base64` 是 data URL，可赋给 `<audio>.src`。同时返回 `request_id`、`model`、`voice`、`media_type`、`sample_rate`、`channels` 和 `bytes`。默认 `binary` 直接返回音频字节。

MOSS 克隆使用 `/api/tts` multipart：`model=moss`、`text`、`voice=Junhao`、`prompt_audio=@reference.wav`。ZipVoice 临时克隆还必须传对应的 `prompt_text`；重复使用时推荐先保存 Profile，再以保存的音色 ID 请求 `zipvoice`。

## WS 播放与停止

连接 `/ws/v1/tts` 后发送 `text`，不要沿用 HTTP 的 `input`：

```json
{"model":"kokoro","text":"长文本内容","voice":"zm_010","format":"pcm_s16le","binary":false,"token":"YOUR_TOKEN"}
```

JSON 模式解码每个 audio 事件的 base64 `data`；binary 模式先收 audio 元数据，再收下一二进制消息。PCM 按事件的采样率/声道播放，不能硬编码三模型为同一格式。WAV 分包各有头，不能直接串接成一个合法 WAV。

发送 `{"type":"cancel"}` 或 `{"type":"stop"}` 取消本次请求。普通取消保留模型，底层原生任务仍可能短暂忙碌。监听 `done`、`cancelled`、`error`，并处理 `segment_error`；连接关闭或队列耗尽不等于成功完成。

401 时核对 key；有声音但无法播放时先检查 PCM/WAV、采样率和声道；克隆相似度需试听，清晰单人参考比延长录音更重要。ZipVoice 建议短参考，服务上限和 MOSS 裁剪规则见 [模型运行时](MODEL_RUNTIME.md)。
