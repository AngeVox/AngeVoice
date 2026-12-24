# API 参考

本文档是 AngeVoice v2.7.3 的 API 参考手册，涵盖 Studio Web UI、可复制示例页面 `/api-docs`、OpenAI 兼容 HTTP 合成、旧版 `/api/tts` 接口、模型切换、参考音频克隆与共用音色、WebSocket 流式合成、批量导出及可选管理接口。

## 调用地址

| 部署方式 | HTTP / Web UI | WebSocket |
|---|---|---|
| Docker CPU | `http://localhost:8100` | `ws://localhost:8100/ws/v1/tts` |
| Docker GPU | `http://localhost:8101` | `ws://localhost:8101/ws/v1/tts` |
| Docker 旧架构 GPU | `http://localhost:8102` | `ws://localhost:8102/ws/v1/tts` |

飞牛安装向导的三种模式都默认使用 `8101`。以下示例使用本机直接运行服务时的 `8000` 端口。使用 Docker 或飞牛时，请把示例改成浏览器打开工作台时的地址和端口：

```bash
BASE_URL=http://localhost:8000
WS_URL=ws://localhost:8000/ws/v1/tts
```

外部设备应使用 NAS 主机名或 IP 和实际映射端口，例如 `http://nas.example:8101`。通过 HTTPS 反代时，HTTP 请求使用 `https://`，WebSocket 使用 `wss://`。打开 `/api-docs` 可直接复制使用当前访问地址的示例。

## 文档页面

| 路径 | 用途 |
|---|---|
| `/` | Studio Web UI |
| `/api-docs` | 首次 WAV 合成、流式播放与音色克隆示例 |
| `/docs` | FastAPI Swagger UI |
| `/redoc` | FastAPI ReDoc |

## 鉴权

合成与普通业务 API 使用 API key；管理页面及管理 API 使用独立的管理员 Basic Auth，普通 API key 或 Studio 会话不提供管理员权限。

| 入口 | 认证方式 |
| --- | --- |
| 合成、请求状态与普通业务 API | 配置 API key 后使用 Bearer 或有效的 API 会话 Cookie；部分只读目录默认公开 |
| `/admin`、`/admin/api/*`、`/admin/cache`、`/admin/voices*` | 启用管理后台后，使用管理员用户名/密码的 Basic Auth |
| `POST /v1/diagnostics/resources/release`、旧别名 `POST /v1/admin/cache/clear` | 同样要求管理员 Basic Auth，即使路径不以 `/admin` 开头 |

当 `KOKORO_API_KEY` 为空时，本地可信部署的普通业务 API 无需 token；这不会关闭管理接口的 Basic Auth。当设置了 API key 后，原生 HTTP 客户端可携带：

```bash
-H "Authorization: Bearer YOUR_TOKEN"
```

WebSocket 客户端可通过 `Authorization` 头或首条 JSON 消息传递 token：

```json
{
  "text": "你好世界",
  "voice": "zm_010",
  "token": "YOUR_TOKEN"
}
```

内置 Studio 在用户输入 API key 后，通过 `POST /v1/auth/session`（显式 Bearer）创建签名的 HttpOnly、SameSite=Lax Cookie；HTTPS 下同时设置 Secure。该 Cookie 保存访问记忆，原始 key 不持久化到 localStorage。`DELETE /v1/auth/session` 清除浏览器会话；轮换 API key 后，旧签名会话失效。

自动 Cookie 写请求、Cookie WebSocket 和浏览器缓存 Basic 凭据的写请求必须同源，或来自 `KOKORO_BROWSER_ALLOWED_ORIGINS` 中精确配置的来源。该设置留空时沿用 `KOKORO_CORS_ORIGINS` 中的精确来源，`*` 不授权自动凭据。来源校验拒绝非法 Origin，缺少 Origin 时使用 Referer/Fetch Metadata 线索。无浏览器线索的原生客户端保持兼容。普通业务 API 可用显式 Bearer 或 WebSocket token 独立认证，管理接口使用 Basic。反向代理须由可信节点转发外部协议并支持 WebSocket Upgrade。

接口表中的公开状态与目录入口按默认配置说明；关闭 `public_status_endpoints` 后，相应状态查询也需要 API key。

## 接口列表

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/` | Studio Web UI | 否 |
| `GET` | `/api-docs` | 可复制示例文档页 | 否 |
| `GET` | `/health` | 服务健康状态、当前模型、音色列表、流式能力 | 否 |
| `GET` | `/livez` | HTTP 进程存活探测，返回文本 `ok` | 否 |
| `POST` | `/v1/auth/session` | 创建浏览器 HttpOnly 会话 | 显式 Bearer |
| `DELETE` | `/v1/auth/session` | 清除浏览器会话 | 浏览器来源校验 |
| `GET` | `/stats` | 运行时指标快照 | 设置 API key 后需要 |
| `GET` | `/requests` | 最近请求状态 | 设置 API key 后需要 |
| `GET` | `/v1/models` | 已启用模型列表及当前模型 | 否 |
| `GET` | `/v1/models/current` | 当前模型元信息 | 否 |
| `GET` | `/v1/engines/parameter-schema` | 按公开模型 ID 返回动态生成参数 schema | 否 |
| `POST` | `/v1/models/switch` | 加载并切换当前模型 | 需要 |
| `POST` | `/v1/models/{model_id}/load` | 预热加载模型 | 需要 |
| `POST` | `/v1/models/{model_id}/unload` | 卸载已加载模型 | 需要 |
| `GET` | `/v1/audio/voices` | 音色列表，支持 `?model=` 和 `?detail=true` 参数 | 否 |
| `GET` | `/v1/audio/formats` | 支持的输出格式列表 | 否 |
| `GET` | `/v1/tts/capabilities` | TTS 能力查询：模型列表、可用格式、音色详情、前端提示 | 否 |
| `POST` | `/v1/audio/speech` | OpenAI 兼容语音合成 | 设置 API key 后需要 |
| `GET` | `/api/tts` | 旧版 query-string 语音合成 | 设置 API key 后需要 |
| `POST` | `/api/tts` | 旧版 JSON/表单语音合成；multipart 支持 MOSS、ZipVoice、CosyVoice 3 和 Ming-Omni 上传参考录音 | 设置 API key 后需要 |
| `WS` | `/ws/v1/tts` | WebSocket 流式合成；首条消息携带请求参数 | 设置 API key 后需要 |
| `POST` | `/v1/audio/batch` | 批量合成 ZIP，返回 `manifest.json` | 设置 API key 后需要 |
| `POST` | `/v1/audio/requests/{request_id}/cancel` | 标记正在执行的请求为取消状态 | 设置 API key 后需要 |
| `GET` | `/v1/diagnostics/resources` | 统一 Runtime Resource 状态快照 | 设置 API key 后需要 |
| `POST` | `/v1/diagnostics/resources/release` | 清理缓存并可选释放模型 | Basic 管理员 |
| `POST` | `/v1/admin/cache/clear` | 上述资源释放接口的旧兼容别名 | Basic 管理员 |
| `GET` | `/v1/zipvoice/profiles` | ZipVoice 保存音色列表（旧兼容路径） | 设置 API key 后需要 |
| `GET` | `/v1/voice-profiles?engine=zipvoice` | 通用 Voice Profile 列表 | 设置 API key 后需要 |
| `GET` | `/v1/voice-profiles/verify?engine=zipvoice` | 验证 Profile 元数据、WAV 与 SHA256 完整性 | 设置 API key 后需要 |
| `PATCH` | `/v1/voice-profiles/{engine}/{voice_id}` | 修改 Profile 展示名/描述/标签 | 设置 API key 后需要 |
| `POST` | `/v1/voice-profiles/{engine}` | 保存支持 Profile 的模型参考音色 | 设置 API key 后需要 |
| `DELETE` | `/v1/voice-profiles/{engine}/{voice_id}` | 删除保存音色及其持久化参考资产 | 设置 API key 后需要 |
| `POST` | `/v1/reference-audio/{engine}/preview` | 上传或浏览器录制参考 WAV 试听，返回 PCM16 WAV | 设置 API key 后需要 |
| `GET` | `/v1/reference-audio/{engine}/recommended-prompts` | 获取参考录音推荐朗读文本 | 设置 API key 后需要 |
| `GET` | `/v1/voice-profiles/{engine}/{voice_id}/reference.wav` | 试听保存 Profile 的参考音频 | 设置 API key 后需要 |
| `POST` | `/v1/zipvoice/profiles` | 保存 ZipVoice 参考音色（旧版兼容路径） | 设置 API key 后需要 |
| `POST` | `/v1/zipvoice/reference-preview` | 参考试听（旧版兼容路径） | 设置 API key 后需要 |
| `GET` | `/admin/api/update` | 查看轻量版本更新提示状态 | 需开启 Admin，使用 Basic 管理员凭据 |
| `POST` | `/admin/api/update/check` | 手动检查最新发布版本，不执行自动更新 | 需开启 Admin，使用 Basic 管理员凭据 |
| `DELETE` | `/admin/cache` | 清空内存中的合成缓存 | 需开启 Admin，使用 Basic 管理员凭据 |
| `GET` | `/admin/voices` | 查看本地 Kokoro 音色目录 | 需开启 Admin，使用 Basic 管理员凭据 |
| `POST` | `/admin/voices/upload` | 上传可信的 `.pt` Kokoro 音色文件 | 需开启 Admin + 上传功能，使用 Basic 管理员凭据 |


### `/health` status 字段

容器探活使用 `/livez`。它验证 HTTP 进程可响应，不读取模型状态。保持使用 `/health` 查看模型运行状态和可用能力。

| status | 说明 |
|---|---|
| `ok` | 服务正常，当前模型已加载 |
| `idle` | 服务正常，模型未预载或已空闲卸载；下次请求按需加载 |
| `loading` | 服务已启动但当前模型正在首次加载或尚未加载完成 |
| `degraded` | 至少有一个已加载模型 unhealthy |
| `restarting` | 已安排卸载后的进程退出；确认容器/服务管理器会自动拉起 |

`ok` 和 `idle` 都是正常的 `/health` 状态，不能用容器 `/livez` 探活结果代替模型检查。镜像中的 `/health` 响应还包含 `deployment_profile`，用于区分 `cpu`、`gpu` 与 `legacy-gpu` 的实际测试路径；源码直跑默认显示 `source`。

## 模型 ID 与运行设备

2.7.3 的 Docker 和飞牛安装默认开启以下五个模型。服务可限制启用清单，请按 `GET /v1/models` 返回的实际状态展示选项。CosyVoice 3 和 Ming-Omni 需先[准备权重](MODEL_RUNTIME.md#按需下载权重)。

| 模型 ID | Studio 名称 | 可用音色 |
|---|---|---|
| `kokoro` | Kokoro v1.1 Chinese | Kokoro 预置音色 |
| `moss` | MOSS-TTS-Nano | 预置音色、上传参考录音或选择共用音色 |
| `zipvoice` | ZipVoice | 上传参考录音和原文，或选择已保存的音色 |
| `cosyvoice3` | CosyVoice 3 | 上传参考录音和原文，或选择已保存的音色。支持分句流式 |
| `ming-omni` | Ming-Omni | 朗读、克隆、音乐、音效和带背景的语音。见 [生成音效](#用-ming-omni-生成音效) |

使用 CosyVoice 3 时，通过 `POST /api/tts` 提交包含 `prompt_audio` 和 `prompt_text` 的表单。也可以在 `POST /v1/audio/speech` 中填写已保存的音色 ID。批量导出可复用保存音色。可选整数参数 `cosyvoice3_seed` 的初始默认值为 1986。[CosyVoice 3 设置](MODEL_RUNTIME.md#试用-cosyvoice-3)

请求中的 `model` 填表里的 ID。设备由服务端配置决定，生成后用 `/v1/models` 查询 `actual_provider`。标准 GPU（CUDA 12.6）和 Legacy GPU（CUDA 11.8）都默认请求 CUDA。MOSS 和 ZipVoice 可按配置回退到 CPU。ZipVoice 的 GPU 和 CPU 分别使用 `cuda_pytorch`、`cpu_onnx_int8`。CosyVoice 3 和 Ming-Omni 在两种 GPU 镜像中均不自动回退到 CPU，纯 CPU 合成请用 [CPU 镜像](MODEL_RUNTIME.md#查看正在使用-cpu-还是-gpu)。

已有客户端仍可使用 `moss-nano-cpu`、`moss-nano-cuda`、`moss-cpu` 或 `moss-gpu` 为 MOSS 指定设备。单条 HTTP、批量和 WebSocket 请求都支持这些旧名称。指定的设备被服务器禁用时会返回错误。临时克隆会使用接收参考音频时选定的模型。

## 状态查询与发现

```bash
curl "$BASE_URL/health"
curl "$BASE_URL/stats"
curl "$BASE_URL/requests"
curl "$BASE_URL/v1/audio/formats"
```

查询音色列表（当前模型或指定模型）：

```bash
curl "$BASE_URL/v1/audio/voices"
curl "$BASE_URL/v1/audio/voices?model=moss"
curl "$BASE_URL/v1/audio/voices?detail=false"  # 精简响应，不含 voice_details
```

查询 TTS 能力（模型列表、可用格式、音色详情、前端提示）：

```bash
curl "$BASE_URL/v1/tts/capabilities"
curl "$BASE_URL/v1/tts/capabilities?include_voices=false"  # 不含音色详情
```

模型加载、切换与卸载：

```bash
curl "$BASE_URL/v1/models"
curl "$BASE_URL/v1/models/current"

curl -X POST "$BASE_URL/v1/models/moss/load" \
  -H "Authorization: Bearer YOUR_TOKEN"

curl -X POST "$BASE_URL/v1/models/switch" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{"model":"moss","unload_previous":true}'

curl -X POST "$BASE_URL/v1/models/moss/unload" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

设置 `unload_previous=true` 会先释放旧引擎，再加载和切换目标模型；旧模型忙碌返回 409，释放失败返回 503，成功切换清空音频缓存。GPU/NAS 部署推荐使用此选项。

## OpenAI 兼容合成

接口地址：

```http
POST /v1/audio/speech
Content-Type: application/json
```

请求参数：

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `model` | string | 当前模型 | 以本机 `GET /v1/models` 返回的模型 ID 和可用状态为准；旧 MOSS ID 仍作为兼容输入 |
| `input` | string | 必填 | 待合成文本，`text` 也可作为别名 |
| `text_normalization` | string | `default` | 本次请求选择 `wetext`、`legacy`、`off` 或服务器默认；不保存到后台配置 |
| `voice` | string | 模型配置的默认音色 | Kokoro 和 MOSS 可省略。ZipVoice、CosyVoice 3 及 Ming-Omni 的克隆请求使用已保存音色 ID，共用音色写作 `profile:shared:音色ID`。Ming-Omni 设计音色时不要指定克隆音色 |
| `speed` | number | `1.0` | 范围 `0.5` 到 `2.0`；MOSS 和 Ming-Omni 只支持 `1.0`，否则返回 400 |
| `response_format` | string | `wav` | 可选 `wav`、`pcm`；启用 FFmpeg 后支持 `mp3`、`ogg_opus`/`telegram_voice`、`m4a` |
| `response_encoding` | string | `binary` | `binary` 返回音频字节流；`base64` 返回 JSON（含 `audio` 裸 base64、`audio_base64` data URL、`sample_rate`、`channels` 等） |
| `emotion` | string | null | 保留字段，预留未来情感控制；当前引擎忽略 |
| `emotion_strength` | number | null | 保留字段，归一化情感强度 `0.0`~`1.0`；当前引擎忽略 |
| `style_prompt` | string | null | 保留字段，预留风格指令；当前引擎忽略 |

Kokoro 示例：

WeText 自动选择文本语言，纯数字可能读作英文；需要固定使用保守中文数字规则时选择 `legacy`，例如 `{"input":"3.5","text_normalization":"legacy"}` 得到“三点五”。日期和技术字符串保护仍由文本准备入口处理；`off` 只保留基础清理。

Kokoro 和 ZipVoice 支持在 `input` 中用带声调的拼音替换正文中的汉字，例如 `{"model":"kokoro","voice":"zm_010","input":"录音的时<chang2>约三秒。"}`。使用 ZipVoice 时填入已保存的音色 ID，或通过 multipart 提供参考录音和原文。multipart 的 `text` 和 WebSocket 的 `text` 用同一写法。Kokoro 无法转换带调拼音标记时会返回 `INVALID_PINYIN_TAG`。[写法和声调示例](MODEL_RUNTIME.md#手动指定读音)

管理后台「设置 → 文本读法」的段内换行设置同时适用于 HTTP 和 WebSocket。智能合并适合从网页复制的文本，保留停顿适合按行编排的稿件，选择当作空格时段内换行按空格处理。三种设置都保留空行分段。

```bash
curl -X POST "$BASE_URL/v1/audio/speech" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{"model":"kokoro","input":"你好世界","voice":"zm_010","speed":1.0,"response_format":"wav"}' \
  --output kokoro.wav
```

MOSS 预设音色示例：

```bash
curl -X POST "$BASE_URL/v1/audio/speech" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{"model":"moss","input":"派大星，我们一起去抓水母吧。","voice":"Junhao","response_format":"wav"}' \
  --output moss.wav
```

响应说明：

- 响应体为音频字节流
- `Content-Type` 为 `audio/wav`、`audio/pcm`、`audio/mpeg`、`audio/ogg` 或 `audio/mp4`，取决于 `response_format`
- 响应头包含 `X-Request-ID`
- 当 `response_encoding=base64` 时，响应为 JSON，包含 `audio`（裸 base64）、`audio_base64`（data URL）、`sample_rate`、`channels` 等字段

### 跨模型使用已保存音色

同一模型内仍用原有音色 ID。跨模型时把 `voice` 写成 `profile:来源模型ID:音色ID`，例如 `profile:zipvoice:voice_001`。共用库请写 `profile:shared:音色ID`；旧音色也可指定已启用的 ZipVoice 或 CosyVoice 3 作为来源。目标可选 ZipVoice、CosyVoice 3、MOSS 或 Ming-Omni 的语音克隆。服务端读取原录音并检查目标模型的时长限制，MOSS 会忽略原文。无需再上传录音或发送 `prompt_text`。

例如，向 `POST /api/tts` 发送以下 JSON，使用 ZipVoice 保存的声音在 CosyVoice 3 中合成。

```json
{"model":"cosyvoice3","voice":"profile:zipvoice:voice_001","text":"欢迎收听今天的节目。","format":"wav"}
```

### ZipVoice 保存音色示例

```bash
curl -X POST "$BASE_URL/v1/audio/speech" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{"model":"zipvoice","input":"这是已保存 ZipVoice 音色测试。","voice":"voice_001","response_format":"telegram_voice"}' \
  --output zipvoice.ogg
```

> `/v1/audio/speech` 仅支持 JSON 格式。如需直接上传参考录音文件，请使用 `/api/tts` 的 multipart 方式。

## 旧版 `/api/tts` 接口

`/api/tts` 支持 JSON、query-string 和表单数据三种格式。上传录音文件时使用 multipart 表单。ZipVoice、CosyVoice 3 和 Ming-Omni 普通语音克隆还需填写录音原文 `prompt_text`。Ming-Omni 的带背景语音只使用参考音色，不需要录音原文。

JSON 请求：

```bash
curl -X POST "$BASE_URL/api/tts" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{"model":"kokoro","text":"你好世界","voice":"zm_010","format":"wav"}' \
  --output output.wav
```

Query-string 请求：

```bash
curl --get "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  --data-urlencode "text=你好世界" \
  --data-urlencode "voice=zm_010" \
  --data-urlencode "response_format=wav" \
  --output output.wav
```

Multipart 请求（不含克隆）：

```bash
curl -X POST "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F model=kokoro \
  -F text="你好世界" \
  -F voice=zm_010 \
  -F response_format=wav \
  --output output.wav
```

## MOSS 参考音频克隆

### 参考音频存放位置

MOSS 参考音频**不是** Kokoro 音色文件，不要放到 `models/models--hexgrad--Kokoro-82M-v1.1-zh/voices` 目录。`models/models--hexgrad--Kokoro-82M-v1.1-zh/voices` 仅用于存放 Kokoro 的 `.pt` 音色文件。

| 使用方式 | 音频存放位置 | 适用场景 |
|---|---|---|
| HTTP multipart 上传 | 客户端本地文件，例如 `./reference.wav`，通过 `-F prompt_audio=@reference.wav` 上传 | 最常用；每次请求携带一个参考文件 |
| WebSocket base64 | 客户端读取本地文件后以 base64/data URL 发送，放在首条 JSON 消息的 `prompt_audio.data` 字段 | 流式克隆、浏览器上传、实时播放 |
| 服务端默认 prompt | 将文件挂载到容器内，例如 `/app/prompts/reference.wav`，并设置 `MOSS_PROMPT_AUDIO_PATH` | 固定使用同一个克隆音色，无需每次上传 |

参考音频建议：

- 时长 3–8 秒。Docker 默认用前 8 秒，可通过 `MOSS_PROMPT_AUDIO_MAX_SECONDS` 调整。
- 单人说话
- 语音清晰，背景噪音低
- 避免过长的音乐或嘈杂片段

上传同时受 `KOKORO_TTS_REQUEST_MAX_BYTES` 总请求体上限（默认 2 MiB）和参考音频单文件上限约束；需要更大文件时合理调整服务及代理两处限制。

MOSS 临时克隆只用录音，会忽略 `prompt_text`。ZipVoice、CosyVoice 3 和 Ming-Omni 普通语音克隆使用与录音一致的原文。Ming-Omni 在 `speech_music` 和 `speech_sound` 模式下忽略原文。

相关环境变量：

| 变量 | 用途 |
|---|---|
| `MOSS_PROMPT_UPLOAD_MAX_BYTES` | 上传文件大小限制 |
| `MOSS_PROMPT_AUDIO_MAX_SECONDS` | prompt 编码前的截断时长 |
| `MOSS_PROMPT_CACHE_MAX_ITEMS` | 缓存已编码的 prompt 码，用于重复克隆请求 |

### HTTP multipart 克隆

```bash
curl -X POST "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F model=moss \
  -F text="这是参考音频克隆测试。" \
  -F voice=Junhao \
  -F response_format=wav \
  -F prompt_audio=@reference.wav \
  --output clone.wav
```

字段别名：

| 字段 | 别名 | 说明 |
|---|---|---|
| `prompt_audio` | `reference_audio` | multipart 上传字段 |
| `response_format` | `format` | 输出格式：`wav`、`pcm`；启用 FFmpeg 后支持 `mp3`、`ogg_opus`/`telegram_voice`、`m4a` |
| `text` | `input`、`prompt` | `/api/tts` 的文本字段 |
| `voice` | `speaker` | `/api/tts` 的音色字段 |

`/api/tts` 省略音色时，Kokoro 和 MOSS 使用所选模型配置的默认音色。下面以 CosyVoice 3 为例，`prompt_text` 请改为 `reference.wav` 里实际读出的原文。将模型 ID 改为 `zipvoice` 或 `ming-omni` 可使用相同的表单。Ming-Omni 的录音最长 8 秒，ZipVoice 和 CosyVoice 3 默认最长 15 秒；管理员可调低上限。

```bash
curl --fail --silent --show-error "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F model=cosyvoice3 \
  -F text="欢迎收听今天的节目。" \
  -F prompt_audio=@reference.wav \
  -F prompt_text="这是录音里实际说的话。" \
  -F response_format=wav --output cosyvoice3.wav
```

将 `prompt_audio` 上传到 `kokoro` 或其他不支持克隆的模型时，返回 `400 当前模型不支持参考音频克隆`。

### Python HTTP 上传克隆示例

```python
import requests

base_url = "http://localhost:8000"
headers = {"Authorization": "Bearer YOUR_TOKEN"}

with open("reference.wav", "rb") as audio:
    files = {"prompt_audio": ("reference.wav", audio, "audio/wav")}
    data = {
        "model": "moss",
        "text": "这是 Python 上传参考音频克隆测试。",
        "voice": "Junhao",
        "response_format": "wav",
    }
    resp = requests.post(f"{base_url}/api/tts", headers=headers, data=data, files=files)
    resp.raise_for_status()

with open("clone.wav", "wb") as out:
    out.write(resp.content)
```

### 服务端默认参考音频

如果所有 MOSS 克隆请求都使用同一段参考音频，可以将其挂载到容器内并设置 `MOSS_PROMPT_AUDIO_PATH`。

Docker Compose 示例：

```yaml
volumes:
  - ../../prompts:/app/prompts:ro

environment:
  - MOSS_PROMPT_AUDIO_PATH=/app/prompts/reference.wav
  - MOSS_PROMPT_AUDIO_MAX_SECONDS=8
  - MOSS_PROMPT_CACHE_MAX_ITEMS=8
```

之后调用 `/api/tts` 时无需传 `prompt_audio` 字段：

```bash
curl -X POST "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F model=moss \
  -F text="这次请求会使用服务端默认参考音频。" \
  -F voice=Junhao \
  -F response_format=wav \
  --output clone-default.wav
```

> 注意：这不会生成 Kokoro `.pt` 音色文件，只是为 MOSS 提供一条可复用的 prompt audio 路径。


## ZipVoice 参考音频克隆

ZipVoice 可使用已保存 Voice Profile，也可通过 `/api/tts` multipart 临时上传参考音频与参考文本。`prompt_text` 必须是参考音频中真实朗读的自然语言文本；代码、URL、纯符号或日志会被拒绝。

临时参考音频示例。省略 `voice` 或提交空字符串。填写保存音色 ID 时，服务会优先使用该音色的参考音频和文本。

```bash
curl -X POST "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F model=zipvoice \
  -F text="这是 ZipVoice 临时参考音频克隆测试。" \
  -F prompt_text="这是一段参考音频中实际朗读的文字。" \
  -F prompt_audio=@reference.wav \
  -F response_format=wav \
  --output zipvoice.wav
```

Telegram 语音格式示例，需启用 FFmpeg 转码：

```bash
curl -X POST "$BASE_URL/api/tts" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F model=zipvoice \
  -F text="这条语音将输出为 OGG Opus 格式。" \
  -F voice=voice_001 \
  -F response_format=telegram_voice \
  --output voice.ogg
```

## 合成超时

`/v1/audio/speech` 和 `/api/tts` 默认不限制整段合成的总用时。排队、加载模型和等待合成进度仍有各自的时限。

| 环境变量 | 默认值（秒） | 作用 |
|---|---|---|
| `KOKORO_REQUEST_TIMEOUT_SECONDS` | `0` | 所有模型通用。正数限制从排队到合成完成的总用时。设为 `0` 取消这项限制。 |
| `ANGEVOICE_SYNTHESIS_IDLE_TIMEOUT_SECONDS` | `600` | 合成开始后，连续多久收不到新进度才超时。可设为 1 到 3600 秒。与闲置时自动卸载模型的设置无关。 |

例如，连续合成 15 分钟，只要期间不断有新进度，就不会因为超过 10 分钟而中止。如果使用的旧版或自备运行库无法报告中间进度，单次调用仍需在等待时限内返回。

单条合成超时时，服务返回 HTTP 504。读取 `detail.code` 区分原因，按 `detail.request_id` 或响应头 `X-Request-ID` 查找对应请求。

| `detail.code` | 原因 | 建议 |
|---|---|---|
| `queue_timeout` | 排队时间过长 | 等其他任务完成再试。 |
| `worker_timeout` | 模型未能及时加载或返回新进度 | 先试短句，检查模型文件和可用内存。 |
| `synthesis_timeout` | 到达设置的总时限 | 缩短文本，或在「管理后台 → 设置 → 服务与文件」调整「合成总时限」。 |

遇到 HTTP 503 或 WebSocket 错误 `worker_draining`，说明上次合成仍在收尾。此时同一模型暂不可用。如果所有合成名额都被收尾任务占用，切换模型也需要等待。请稍后重试，避免连续提交。

WebSocket 排队最多 300 秒。排队超过 2 秒时，服务会发送带有 `request_id` 的 `progress` 消息。`stage: "queued"` 表示正在排队，`stage: "waiting_audio"` 表示正在等待音频。两种消息都不会延长等待时间。排队时也可以发送 `{"type":"cancel"}` 停止请求。

- 默认情况下，排队结束后才开始计算等待首个音频包的时间，取 300 秒和流式空闲时间中较长的一项。
- 如果 `KOKORO_REQUEST_TIMEOUT_SECONDS` 为正数，排队和首包共用一次时限，取该值和流式空闲时间中较长的一项。

慢 CPU（包括部分 ARM64 设备）使用 CosyVoice 3 或 Ming-Omni 时，首句或两句之间可能需要几分钟，推荐关闭「边生成边播放」，用 HTTP 等待完整音频。如果确实要使用分句流式，可在 CPU 部署的 `docker/angevoice.local.env` 中同时设置两个等待时间，再重建容器：

```dotenv
ANGEVOICE_WEBSOCKET_STREAM_IDLE_TIMEOUT_SECONDS=600
ANGEVOICE_ENGINE_PROCESS_STREAM_IDLE_TIMEOUT_SECONDS=600
```

这两个值都可设为 5–3600 秒，会影响该容器内的所有流式请求，只调整其中一个可能仍然超时。可以先设为 600 秒，再按设备实测调整，并确认客户端和反向代理能等待足够久。这不会加快合成或改变音质，排队仍有独立的时限。「合成总时限」可保留为 0，不必为慢 CPU 流式增加 HTTP 的总时限。

## WebSocket 流式合成

连接地址：

```text
ws://localhost:8000/ws/v1/tts
```

首条 JSON 消息参数：

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `model` | string | 当前默认模型 | 可选，指定模型 ID |
| `text` | string | 必填 | 待合成文本 |
| `text_normalization` | string | `default` | 与 HTTP 相同的单请求文本处理选择 |
| `voice` | string | 模型默认音色 | Kokoro 音色、MOSS 预设或克隆模型可用的已保存音色（共用库用 `profile:shared:音色ID`）。临时克隆时省略音色，提交参考录音和所需的参考文本 |
| `speed` | number | 配置默认值 | 范围 `0.5` 到 `2.0`；MOSS 和 Ming-Omni 只支持 `1.0` |
| `format` | string | `pcm_s16le` | 可选 `pcm_s16le` 或 `wav` |
| `binary` | boolean | `false` | 启用后发送二进制音频帧（需满足条件） |
| `token` | string | 空 | 启用 API key 时需传递 |
| `prompt_audio.data` | string | 空 | MOSS、ZipVoice、CosyVoice 3 或 Ming-Omni 参考录音的 base64 或 data URL |
| `prompt_text` | string | 空 | ZipVoice、CosyVoice 3 和 Ming-Omni 临时克隆需要参考录音对应的朗读文本 |
| `prompt_audio.filename` | string | `prompt.wav` | 用于后缀校验 |

首条消息一次提交完整文本，服务端陆续返回音频。Ming-Omni 只在纯语音模式支持 WebSocket，默认分句播放。音乐、音效和带背景语音请用 HTTP。

在标准或 Legacy GPU 镜像中设置 `MING_OMNI_STREAMING_ENABLED=true` 后，Ming-Omni 可尝试原生流式。若首包音频发出前失败，可重试一次分句播放。此时 `started` 帧会带上 `stream_mode: "segmented"` 和 `fallback_from: "native"`。**这是发送方式改变，不是 CUDA 切到 CPU**。已发出音频后不自动重播。

CosyVoice 3 由服务端按句合成，每句完成后发出音频。使用已保存音色时，在首条消息里填写音色 ID。

```json
{
  "model": "cosyvoice3",
  "text": "窗外下着小雨。我们明天再出发。",
  "voice": "voice_001",
  "format": "pcm_s16le"
}
```

### 基础浏览器流式示例

```javascript
const ws = new WebSocket("ws://localhost:8000/ws/v1/tts");

ws.onopen = () => {
  ws.send(JSON.stringify({
    model: "kokoro",
    text: "你好世界，这是一段流式合成测试。",
    voice: "zm_010",
    speed: 1.0,
    format: "pcm_s16le",
    binary: false,
    token: "YOUR_TOKEN"
  }));
};

ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  if (msg.type === "audio") {
    const pcmBytes = Uint8Array.from(atob(msg.data), (c) => c.charCodeAt(0));
    // 将 pcmBytes 送入 AudioWorklet、WebAudio buffer 或播放队列
  }
};

// 将此函数绑定到停止按钮；仅在已连接时发送。
function stopStream() {
  if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "cancel" }));
}
```

### MOSS 克隆流式首包

```json
{
  "model": "moss",
  "text": "这是参考音频克隆的流式测试。",
  "voice": "Junhao",
  "format": "pcm_s16le",
  "binary": false,
  "prompt_audio": {
    "filename": "reference.wav",
    "data": "<base64-or-data-url>"
  },
  "token": "YOUR_TOKEN"
}
```

为兼容旧版自定义客户端，也接受 `prompt_audio_data`、`reference_audio_data` 和 `prompt_audio_filename` 字段。

### 浏览器 FileReader 克隆流式

```javascript
async function fileToDataUrl(file) {
  return await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

async function startMossCloneStream(file) {
  const promptData = await fileToDataUrl(file);
  const ws = new WebSocket("ws://localhost:8000/ws/v1/tts");

  ws.onopen = () => {
    ws.send(JSON.stringify({
      model: "moss",
      text: "这是网页端 MOSS 克隆流式测试。",
      voice: "Junhao",
      format: "pcm_s16le",
      binary: false,
      token: "YOUR_TOKEN",
      prompt_audio: {
        filename: file.name || "reference.wav",
        data: promptData
      }
    }));
  };

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "audio") {
      const bytes = Uint8Array.from(atob(msg.data), c => c.charCodeAt(0));
      // bytes 为 PCM s16le 数据，送入 AudioWorklet/播放队列，或在客户端封装为 WAV
      console.log("audio chunk", bytes.byteLength);
    }
    if (msg.type === "done") ws.close();
    if (msg.type === "error" || msg.type === "segment_error") {
      console.error(msg.message);
    }
  };

  return ws;
}
```

### Python WebSocket 克隆流式示例

```python
import asyncio
import base64
import json
import websockets

async def main():
    with open("reference.wav", "rb") as f:
        prompt_b64 = base64.b64encode(f.read()).decode("ascii")

    async with websockets.connect("ws://localhost:8000/ws/v1/tts") as ws:
        await ws.send(json.dumps({
            "model": "moss",
            "text": "这是 Python WebSocket 克隆流式测试。",
            "voice": "Junhao",
            "format": "pcm_s16le",
            "binary": False,
            "token": "YOUR_TOKEN",
            "prompt_audio": {
                "filename": "reference.wav",
                "data": prompt_b64
            }
        }, ensure_ascii=False))

        with open("stream.pcm", "wb") as out:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "audio":
                    out.write(base64.b64decode(msg["data"]))
                elif msg.get("type") in {"done", "cancelled"}:
                    break
                elif msg.get("type") in {"error", "segment_error"}:
                    raise RuntimeError(msg.get("message"))

asyncio.run(main())
```

上面的示例保存原始 PCM s16le；按返回的 `sample_rate`、`channels` 封装 WAV。请求 `format:"wav"` 时每个音频块是独立 WAV，不可直接拼接文件头；需逐块解码后合并采样。

服务端消息类型：

| 类型 | 含义 |
|---|---|
| `started` | 流元信息：`segments`、`sample_rate`、`channels`、`format`、`dtype`，可选 `voice_clone` |
| `audio` | 音频块：`index`、可选 `segment_index`、`data`、`format`、`sample_rate`、`channels`、`request_id`、`model` |
| `segment_error` | 某个分段合成失败。将本次请求视为失败。即使随后收到生产端的结束帧，也不能视为完整合成成功 |
| API Key 或来源校验失败 | WebSocket 首包返回 error 帧。凭据缺失或无效时 code 为 invalid_api_key，有效 Cookie 被来源策略拒绝时为 browser_origin_forbidden |
| `done` | 合成完成；具体计数随引擎变化，不保证每种模型都返回相同计数字段 |
| `cancelled` | 客户端发送了 `cancel`/`stop`，或请求被标记为取消 |
| `error` | 请求级错误 |

二进制模式下，`audio` 消息的 JSON 部分不包含 `data` 字段，随后紧跟原始音频字节。JSON 模式始终在 `data` 字段中以 base64 编码传输。

## 批量 ZIP 合成

接口地址：

```http
POST /v1/audio/batch
Content-Type: application/json
```

示例：

```bash
curl -X POST "$BASE_URL/v1/audio/batch" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{
    "model":"kokoro",
    "voice":"zm_010",
    "speed":1.0,
    "response_format":"wav",
    "items":[
      {"text":"第一段","filename":"001"},
      {"text":"第二段","filename":"002","voice":"zf_001"},
      {"model":"moss","text":"第三段使用 MOSS。","voice":"Junhao","filename":"003"}
    ]
  }' \
  --output angevoice_batch.zip
```

单个批量 JSON 请求默认最多 2 MiB（`KOKORO_TTS_REQUEST_MAX_BYTES`），按整个请求体的字节数计算，不是每段文字的字数。批量接口不要求 `Content-Length`，分块上传也受同一上限约束。超限会返回 HTTP 413（`{"detail":"请求体过大"}`），请把条目拆到多个请求中。

响应为 `application/zip` 格式，包含：

- 每个成功项生成一个音频文件
- `manifest.json` 记录每项的状态、文件名、字节数或错误信息

批量项可单独覆盖 `model`、`voice`、`speed` 和 `filename`。批量请求和子项均未指定音色时，各条使用自己的模型默认值。ZipVoice、CosyVoice 3 必须指定已保存的音色 ID。MOSS 和 Ming-Omni 要使用共用音色时，请填写 `profile:shared:音色ID`。需要临时上传录音时，请改用 `/api/tts` 的 multipart 表单。文件名重复时按输入顺序追加数字后缀，使用 `manifest.json` 中的最终名称读取音频。

批次开始时会记录当前模型。子项和批次均省略 `model` 时，或实际使用的 `model` 为 `current`、`default` 时，条目沿用记录的模型。相邻的同模型同设备条目可按批量并发配置执行，切换模型或设备会等待前一组合成结束。

启用保存输出时，写入失败仍会返回已合成的音频。请求记录中会标记 `output_save_failed`，此时没有 `output_path`。

## 取消请求

HTTP 请求返回的响应头包含 `X-Request-ID`，WebSocket 消息中包含 `request_id`。取消正在执行的请求：

```bash
curl -X POST "$BASE_URL/v1/audio/requests/REQUEST_ID/cancel" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

WebSocket 客户端也可发送：

```json
{"type":"stop"}
```

或：

```json
{"type":"cancel"}
```

如果记录中请求已结束，取消接口保留并返回原来的终态。WebSocket 在排队时收到 `cancel` 或 `stop`，会撤销排队并返回 `cancelled` 帧，断开连接也会撤销排队。合成中的取消会阻止后续分段的推送。如果当前分段已进入同步推理阶段，通常会在该分段完成后停止。

调用批量合成时，可在 `X-Client-Request-ID` 请求头提供本次批次的唯一 ID。重复提交仍在运行的批次 ID 会返回 409。用该 ID 调用取消接口可取消整批。ZIP 保留已经完成的音频，未完成的条目在 `manifest.json` 中显示为 `cancelled`。已经进入同步推理的条目会等本次推理返回，再丢弃其输出。批次清单仍按输入顺序返回。

## 管理后台与 Docker 管理接口

Docker 部署模板默认开启管理入口，并保留 `admin / admin123` 作为首次进入路径，以便普通用户查看 API Key。后台会提示默认凭据风险，公网暴露前必须在“安全 → 管理员账号与密码”修改；管理员用户名支持中文。服务只在持久化 `credentials/admin-credentials.json` 中保存修改后的 PBKDF2 哈希，升级必须保留此目录。

```bash
KOKORO_ADMIN_ENABLED=true
ANGEVOICE_ADMIN_USERNAME=admin
ANGEVOICE_ADMIN_PASSWORD='admin123'  # 首次进入默认值；公网暴露前必须修改
ANGEVOICE_CREDENTIALS_DIR=/app/credentials
ANGEVOICE_ADMIN_CREDENTIALS_FILE=/app/credentials/admin-credentials.json
ANGEVOICE_API_KEY_FILE=/app/credentials/.angevoice-api-key
ANGEVOICE_RUNTIME_CONFIG_FILE=/app/config/runtime-config.json
```

| 方法 | 路径 | 用途 | 鉴权 |
|---|---|---|---|
| `GET` | `/admin/api/status` | 管理状态、资源、配置与安全摘要 | Basic 管理员 |
| `GET` | `/admin/api/security` | 脱敏凭据/API Key 状态 | Basic 管理员 |
| `PUT` | `/admin/api/security/credentials` | 保存新的哈希化管理员用户名/密码 | Basic 管理员 |
| `POST` | `/admin/api/security/key` | 轮换 API Key | Basic 管理员 |
| `GET` | `/admin/api/assets` | 查看 Kokoro、MOSS、ZipVoice 及已启用的原生模型资产状态。`?full_verify_zipvoice=true` 重新计算本地 ZipVoice 文件哈希，不会补建丢失的可信记录 | Basic 管理员 |
| `POST` | `/admin/api/assets/{model_id}/repair` | 仅适用于 Kokoro、MOSS、ZipVoice。卸载空闲模型后修复资产；CosyVoice 3 和 Ming-Omni 使用下方下载接口 | Basic 管理员 |
| `POST` | `/admin/api/assets/{model_id}/download` | 下载缺失的 CosyVoice 3 或 Ming-Omni 权重到服务器。返回 202，重复点击复用进行中的任务。离线、未启用或目标已存在时返回 409 | Basic 管理员 |
| `GET` | `/admin/api/assets/downloads` | 按模型 ID 查看当前进程中的下载状态（`running`、`complete`、`failed`） | Basic 管理员 |
| `GET` | `/admin/api/diagnostics/bundle` | 下载脱敏诊断 ZIP | Basic 管理员 |
| `GET` | `/admin/api/update` | 当前版本与更新提示状态 | Basic 管理员 |
| `POST` | `/admin/api/update/check` | 手动查询最新版本提示，不自动更新 | Basic 管理员 |
| `GET/PATCH` | `/admin/api/config` | 查询/保存持久化运行配置 | Basic 管理员 |
| `GET` | `/admin/api/config/schema` | 参数 schema 和预设 | Basic 管理员 |
| `GET` | `/admin/api/config/env` | 导出 ENV patch | Basic 管理员 |
| `POST` | `/admin/api/config/profile` | 应用预设，包括 `nas_deep_sleep_cpu` 低内存预设 | Basic 管理员 |

后台保存配置写入 `ANGEVOICE_RUNTIME_CONFIG_FILE`，Docker 默认 `/app/config/runtime-config.json`。启动按默认值、ENV、runtime 文件加载；已保存值优先于 ENV。后台也可导出 ENV patch。管理页集中提供状态、模型、调优、安全和诊断入口，预设以 `/admin/api/config/schema` 的实际返回为准。

**CPU 使用目标**：向 `PATCH /admin/api/config` 发送 JSON `{"cpu_limit_percent":80}`。只接受 0 到 100 的整数；0 仅取消应用额外的限制。重启服务后新目标才作用于推理线程。修改容器硬配额需在部署端操作并重建容器，详见 [CPU 与空闲回收](MODEL_RUNTIME.md#cpu-与空闲回收)。

- `GET /admin/api/config` 的 `values.cpu_limit_percent` 是保存的目标，`config.cpu_limit.percent` 是运行中的目标。`config.cpu_limit.pending_restart` 为 `true` 时需要重启服务以更新线程预算。
- 同一 GET 响应的顶层 `pending_restart_fields` 列出已保存但仍与本进程启动值不同的重启项。还原为启动值时，对应字段从列表移除。`config.cpu_limit.active_concurrency` 是本进程启动时的并发上限，不是正在运行的任务数。
- `GET /admin/api/status` 和配置接口均返回 `config.cpu_limit`。`base_cpus` 是百分比的基数，`effective_cpus` 是服务可用的核数，`target_cpus` 是合成预算，`threads` 是单个推理池的线程上限。`quota_cpus` 表示可见的 CPU 时间配额，`null` 不代表宿主机无限制。
- `mode` 为 `soft` 时应用通过线程数调节用量，不代表没有外层配额。`hard` 表示已知计算基数且检测到不高于目标的外层硬配额；`disabled` 表示应用未额外限用 CPU。外层配额始终独立生效。

修改管理员凭据示例：

```bash
curl -X PUT "$BASE_URL/admin/api/security/credentials" \
  -u "admin:admin123" \
  -H 'Content-Type: application/json' \
  -d '{"username":"管理员01","password":"Replace-With-A-Strong-Password-2026"}'
```

下载诊断包：

```bash
curl "$BASE_URL/admin/api/diagnostics/bundle" \
  -u "operator:NEW_PASSWORD" \
  -o angevoice-diagnostics.zip
```

诊断 ZIP 不包含明文 API Key 或管理员密码。模型资产修复可能重新下载文件，运行中的模型默认不会被强制中断。`.pt` 音色上传仍只允许可信来源，且公网场景不建议开放。

## 输出格式

| 格式 | 请求值 | 响应 Content-Type |
|---|---|---|
| WAV | `wav` | `audio/wav` |
| PCM s16le | HTTP: `pcm`；WebSocket: `pcm_s16le` | 原始 PCM 字节流 |
| MP3 | `mp3` | `audio/mpeg`；需启用 FFmpeg 转码且安装 ffmpeg |
| OGG Opus | `ogg_opus`、`ogg`、`opus`、`telegram_voice` | `audio/ogg`；适合 Telegram voice 场景尝试；需启用 FFmpeg 转码 |
| M4A/AAC | `m4a` | `audio/mp4`；需启用 FFmpeg 转码 |

启用方式：管理后台打开“启用 FFmpeg 转码”，或设置 `ANGEVOICE_FFMPEG_ENABLED=true`。旧 `KOKORO_MP3_ENABLED=true` 仍兼容视为启用转码。常用环境变量：

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `ANGEVOICE_FFMPEG_ENABLED` | `false` | 是否启用非流式 HTTP 转码 |
| `ANGEVOICE_FFMPEG_BINARY` | `ffmpeg` | ffmpeg 可执行文件名或路径 |
| `ANGEVOICE_FFMPEG_TIMEOUT_SECONDS` | `30` | 单次转码超时 |
| `ANGEVOICE_AUDIO_MP3_BITRATE` | `192k` | MP3 码率；兼容原 `KOKORO_MP3_BITRATE` |
| `ANGEVOICE_AUDIO_OPUS_BITRATE` | `32k` | OGG Opus 码率 |
| `ANGEVOICE_AUDIO_AAC_BITRATE` | `96k` | M4A/AAC 码率 |

可通过 `GET /v1/audio/formats` 查询当前可用格式、FFmpeg 是否启用以及容器中是否安装了 ffmpeg。WebSocket 流式暂不输出 OGG/MP3/M4A，仍使用 `pcm_s16le` 或 `wav` 分包。

转码相关结构化错误码：

| code | 含义 | 处理 |
|---|---|---|
| `FFMPEG_DISABLED` | 请求了转码格式，但未启用 FFmpeg 转码 | 在管理后台启用“启用 FFmpeg 转码”，或设置 `ANGEVOICE_FFMPEG_ENABLED=true` |
| `FFMPEG_UNAVAILABLE` | 已启用转码，但找不到可执行的 ffmpeg | 安装 ffmpeg，或设置 `ANGEVOICE_FFMPEG_BINARY` 到正确路径 |
| `FFMPEG_CONVERSION_FAILED` | ffmpeg 运行失败或缺少编码器 | 检查容器/系统 ffmpeg 是否支持 `libmp3lame`、`libopus`、`aac`，或改用 `wav` |

## 流式解码参数配置

以下环境变量控制 WebSocket 流式合成中的分段解码策略，适用于需要精细调节合成延迟和内存占用的场景。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `ANGEVOICE_RUNTIME_CONFIG_FILE` | `/app/config/runtime-config.json` | Admin 后台保存配置的位置；在环境变量之后加载，可导出 ENV patch |
| `MOSS_REALTIME_STREAMING_DECODE` | `true` | 是否启用 MOSS 官方逐帧实时解码；默认开启以保持低延迟流式体验，若特定设备出现边界噪声或显存压力，可在后台关闭 |
| `MOSS_SEGMENT_LENGTH` | `120` | MOSS 专用分段长度，减少中英文混合尾部漂移、卡顿和失真；不影响 Kokoro 的 `KOKORO_SEGMENT_LENGTH` |
| `MOSS_MIXED_ENGLISH_POLICY` | `translate` | MOSS 中英文混排策略；默认把常见英文词组转成自然中文，减少长停顿、怪声和尾部漂移；可设为 `preserve` 保留英文 |
| `KOKORO_RATE_LIMIT_QPS` | `10` | HTTP 按 API Key 或客户端地址的默认请求速率限制；可信内网可设为 `0` 关闭 |
| `KOKORO_RATE_LIMIT_BURST` | `20` | HTTP 单客户端短时突发容量 |
| `KOKORO_MAX_QUEUE_LENGTH` | `50` | HTTP 同时在途请求入口上限；`0` 表示关闭保护 |
| `KOKORO_WS_MAX_CONNECTIONS` | `16` | WebSocket 同时会话上限；`0` 表示关闭保护 |
| `KOKORO_WS_MAX_MESSAGE_BYTES` | `33554432` | WebSocket 单条 JSON 消息上限；默认兼容 20 MiB 参考音频经 base64 传输 |
| `KOKORO_BROWSER_ALLOWED_ORIGINS` | 空 | Cookie/Basic 写请求及 Cookie WebSocket 额外允许的精确外部来源，英文逗号分隔。单进程保存立即生效，多 worker 部署需重启加载。持久配置优先于环境变量。非空时独立于 CORS，空时兼容旧精确 CORS 来源。 |
| `KOKORO_TRUST_PROXY_HEADERS` | `false` | 是否信任 `X-Forwarded-For`/`X-Real-IP`；裸露公网保持 false，反代后确认可信再开启 |
| `KOKORO_TTS_REQUEST_MAX_BYTES` | `2097152` | `/api/tts`、`/v1/audio/speech` 和 `/v1/audio/batch` 的请求体上限，超限返回 413。前两者缺少 `Content-Length` 返回 411；批量接口可按分块实收字节计数。multipart 总大小与参考音频单文件上限分别生效 |
| `KOKORO_PUBLIC_STATUS_ENDPOINTS` | `true` | 是否公开 `/v1/models`、`/v1/models/current`、`/v1/audio/voices` 和页面模型目录 bootstrap；设为 false 后目录接口需要 Bearer Token，`/health` 仅返回最小健康信息 |
| `MOSS_STREAM_BUDGET_THRESHOLD_LOW` | `0.25` | 音频播放余量低阈值（秒）：低于此值每次只解码 1 帧，优先保证点生成后尽快出声 |
| `MOSS_STREAM_BUDGET_THRESHOLD_MID` | `0.65` | 音频播放余量中阈值（秒）：低于此值每次解码 2 帧 |
| `MOSS_STREAM_BUDGET_THRESHOLD_HIGH` | `1.20` | 音频播放余量高阈值（秒）：低于此值每次解码 4 帧，高于此值每次解码 8 帧以减少块间抖动 |
| `MOSS_STREAM_CHUNK_MIN_FLOOR` | `0.10` | 最小流式分包时长下限（秒）：防止过短碎片导致听感卡顿 |
| `MOSS_OUTPUT_DECLICK_ENABLED` | `true` | 是否启用 MOSS 孤立脉冲修复 |
| `MOSS_OUTPUT_EDGE_FADE_MS` | `1.5` | MOSS 片段边缘淡入淡出毫秒数，减少爆音但避免过度抹平辅音 |
| `MOSS_APPLY_ANGEVOICE_RULES` | `auto` | MOSS 文本规则：`auto` 中文为主走完整规则，中英文/技术文本保守处理；`true` 强制完整规则；`false` 仅温和清理 |
| `MOSS_VRAM_SNAPSHOT_TTL_SECONDS` | `10` | MOSS 显存快照缓存 TTL（秒），避免流式过程中频繁 torch.cuda/nvidia-smi 查询造成同步卡顿；0=每次查询 |
| `ANGEVOICE_WEBSOCKET_STREAM_IDLE_TIMEOUT_SECONDS` | `120` | WebSocket 两个音频包之间的最长等待时间（5–3600 秒）；也参与首包时限计算。[排队与首包时限](#合成超时) |
| `ANGEVOICE_ENGINE_PROCESS_STREAM_DRAIN_SECONDS` | `30` | 隔离 Worker 取消流式请求后的排空等待窗口 |
| `ANGEVOICE_ENGINE_PROCESS_STREAM_IDLE_TIMEOUT_SECONDS` | `120` | 隔离 Worker 等待流式音频的空闲时间（5–3600 秒）；慢 CPU 流式需与 WebSocket 空闲时间一并调整 |

这三个阈值（`LOW` < `MID` < `HIGH`）不是显存占用比例，而是“已生成音频领先实时播放的秒数”。余量越少，解码越小块，优先降低首包延迟；余量越充足，解码块越大，减少块间抖动。

## 空闲超时自动释放显存

默认安装只让当前使用的模型留在内存或显存中。空闲一段时间后，服务会自动卸载模型。下次请求会重新加载，首次响应可能较慢。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `ANGEVOICE_IDLE_TIMEOUT_SECONDS` | `600` | 空闲超时时间（秒）。模型在连续 N 秒内没有收到请求时自动卸载。设置为 `0` 表示禁用此功能 |
| `ANGEVOICE_IDLE_CHECK_INTERVAL` | `30` | 检查间隔（秒）。系统每隔 N 秒检查一次各模型的空闲状态 |
| `ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD` | `false` | 空闲卸载后彻底清理开关；开启后仅在模型因空闲卸载成功且服务完全空闲时退出进程，需 Docker/服务管理器自动拉起 |
| `ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD_DELAY_SECONDS` | `3` | 卸载成功后等待多久再退出；等待期间若有新请求或 WebSocket 会取消本次退出 |
| `ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD_COOLDOWN_SECONDS` | `1800` | 触发冷却时间，避免异常环境中频繁退出重启 |
| `ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD_EXIT_CODE` | `75` | 主动清理退出码，用于日志和运维区分 |

工作原理：

1. 系统每隔 `ANGEVOICE_IDLE_CHECK_INTERVAL` 秒检查一次各模型的最后请求时间
2. 如果某个已加载模型已空闲超过 `ANGEVOICE_IDLE_TIMEOUT_SECONDS` 秒，自动调用卸载
3. 下一次对该模型发起的 API 请求会先触发重新加载，加载完成后正常返回合成结果
4. 默认也会释放当前活跃模型；如需保持当前模型常驻，可设置 `ANGEVOICE_IDLE_UNLOAD_CURRENT=false`
5. 如启用 `ANGEVOICE_RESTART_AFTER_IDLE_UNLOAD=true`，系统只会在这次空闲卸载成功后、且无活跃请求和 WebSocket 连接时安排一次进程退出；退出由 Docker/服务管理器自动拉起，不会在单纯空闲但没有发生卸载时循环重启

推荐配置：

```bash
# 30 分钟无请求自动释放显存，每 30 秒检查一次
ANGEVOICE_IDLE_TIMEOUT_SECONDS=1800
ANGEVOICE_IDLE_CHECK_INTERVAL=30
```

> 注意：重新加载模型需要一定时间（通常几秒到十几秒），首次请求的延迟会略高。如果显存/内存充裕，可以设置 `ANGEVOICE_IDLE_TIMEOUT_SECONDS=0` 禁用空闲卸载。彻底清理功能默认关闭，只有在需要清理 CUDA/ONNX Runtime 底层残留且容器具备自动重启策略时才建议开启。


## 统一请求契约与动态参数

选择已保存的音色时，HTTP 和 WebSocket 都使用该音色保存的参考录音和原文。管理音色时使用 `/v1/voice-profiles/{engine}`，试听参考录音时使用 `/v1/reference-audio/{engine}/preview`。CosyVoice 3 的参考录音最长 15 秒，支持单声道或双声道、8–192 kHz 采样率。保存音色时请使用 WAV 文件。已有客户端可继续使用旧的 ZipVoice 专用路由。

ZipVoice 和 CosyVoice 3 的 `POST /v1/voice-profiles/{engine}` 默认只新建，旧的 `POST /v1/zipvoice/profiles` 也一样。重复的 `voice_id` 返回 409。要替换录音和原文，先从 `GET /v1/voice-profiles?engine=模型ID` 读取目标音色的 `edit_version`，确认后在上传表单中加上 `replace_version`，值为刚才读到的版本。替换保留名称、描述和标签；只改名称请用 PATCH。如果音色已修改或删除，返回 409，请重新读取并确认，不要自动重试。共用库不支持替换录音。

共用音色库对支持参考音频克隆的模型可用。用 `POST /v1/voice-profiles/shared` 保存 WAV、录音原文及名称（multipart：`voice_id`、`name`、`prompt_text`、`reference_audio`），用 `GET /v1/voice-profiles?engine=shared` 列出音色。HTTP 和 WebSocket 统一通过 `voice: "profile:shared:音色ID"` 引用，不要同时上传临时参考。录音与原文只存一份，调用时按目标模型校验参考时长；MOSS 不需要原文做推理，但保存到共用库时应填原文，便于其他模型使用。共用库的收录上限为 30 秒，不代表所有模型都能用 30 秒；跨模型使用建议录 3–7 秒。重复的共用音色 ID 返回 409，不静默覆盖。若使用标准 Docker 挂载，共用库位于 `prompts/zipvoice.shared`。原 ZipVoice 和 CosyVoice 3 音色不迁移、不覆盖，仍可用带来源的 ID 引用。

ZipVoice 建议用少于 3 秒的单人录音加快合成。超过 3 秒时，音色保存与试听会给出时长提示。AngeVoice 默认接受最长 15 秒的录音并保留完整时长。浏览器录音需要 HTTPS 或本机 localhost。[ZipVoice 参考录音说明](https://github.com/k2-fsa/ZipVoice#31-prompt-length)

动态引擎参数可通过模型元数据中的 `parameter_schema` 或下列接口发现：

```http
GET /v1/engines/parameter-schema
```

ZipVoice 当前提供的兼容参数如下：

| 参数 | 类型 | 范围/说明 |
|---|---|---|
| `zipvoice_num_steps` | integer | `1`–`32`；默认 8 |
| `zipvoice_remove_long_sil` | boolean | 可选移除长内部静音 |

HTTP multipart 仍可直接提交以上旧字段；OpenAI 风格 JSON 还可在 `engine_params` 对象中发送参数：

```json
{
  "model": "zipvoice",
  "text": "正文内容",
  "voice": "saved_voice_id",
  "engine_params": {
    "zipvoice_num_steps": 8,
    "zipvoice_remove_long_sil": false
  }
}
```

WebSocket 首包同样接受 `engine_params`。ZipVoice 当前实现为**分句流式**，不保证字级或 token 级实时输出；首段延迟须在目标 CPU/GPU、文本和参考条件下测量。标准 GPU 和 Legacy GPU 下，ZipVoice 均优先尝试 CUDA，并可按配置回退到 CPU。

## 常见错误

| 错误现象 | 原因 | 处理方式 |
|---|---|---|
| `当前模型不支持参考音频克隆` | 请求使用了 `kokoro` 或其他不支持克隆的模型 | 在 `GET /v1/tts/capabilities` 里选择可用且支持克隆的模型 |
| `NO_SYNTHESIZABLE_TEXT` / `未检测到可合成的中文或英文文本` | 输入是 URL、代码、日志、JSON、纯符号，或清理后没有可进入 tokenizer 的文本 | 改成自然语言后重试；纯数字如 `3.5` 会自动转成自然读法 |
| `FFMPEG_DISABLED` | 请求了 `mp3`、`ogg_opus`/`telegram_voice` 或 `m4a`，但未启用 FFmpeg 转码 | 管理后台启用 FFmpeg 转码，或设置 `ANGEVOICE_FFMPEG_ENABLED=true` |
| MOSS 模型不可用 | 未安装运行时或模型被部署配置隐藏 | 检查 `/v1/models`、`ANGEVOICE_ENABLED_MODELS`、`MOSS_CUDA_ENABLED` |
| WebSocket 已连接但无音频 | 首条消息缺少必要字段、token 错误或代理未正确转发 WebSocket | 先直接测试 `ws://host:port/ws/v1/tts`，再排查代理配置 |
| 克隆合成出现 OOM / 爆音 / 失真 | prompt 过长、CUDA provider 不稳定、显存不足 | 降低 `MOSS_PROMPT_AUDIO_MAX_SECONDS` 至 5-8，或令 `moss` 使用 CPU provider 测试 |
| `401 Unauthorized` | 已配置 `KOKORO_API_KEY` 但请求未携带 token | 在请求头添加 Bearer token，或在 WebSocket 首包中添加 `token` 字段 |

## 进程隔离与启动配置

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `KOKORO_PROCESS_ISOLATION_ENABLED` | 程序默认 `false`；正式模板 `true` | 是否将 Kokoro 运行于可销毁 Worker；释放后用于回收主机内存与显存 |
| `MOSS_PROCESS_ISOLATION_ENABLED` | 程序默认 `false`；正式模板 `true` | 是否启用 MOSS 进程级隔离；Docker/fnOS 正式模板默认开启，超时或底层卡死时可终止 worker 并恢复 |
| `MOSS_PROCESS_ISOLATION_PROVIDERS` | 程序默认 `cuda`；正式模板 `cpu,cuda` | 哪些 provider 使用隔离子进程 |
| `MOSS_PROCESS_KILL_GRACE_SECONDS` | 程序 `2`；正式模板 `5` | MOSS worker 关闭宽限 |
| `ANGEVOICE_WEBSOCKET_STREAM_IDLE_TIMEOUT_SECONDS` | `120` | WebSocket 长文本流式空闲等待窗口 |
| `ANGEVOICE_ENGINE_PROCESS_STREAM_DRAIN_SECONDS` | `30` | 隔离 Worker 取消后的排空等待窗口 |
| `ANGEVOICE_ENGINE_PROCESS_STREAM_IDLE_TIMEOUT_SECONDS` | `120` | 隔离 Worker 流式空闲等待窗口 |
| `ZIPVOICE_PROCESS_ISOLATION_ENABLED` | 程序默认 `false`；正式模板 `true` | 是否将 ZipVoice 运行于可销毁 Worker；NAS/GPU 长驻部署建议开启 |
| `ANGEVOICE_ENGINE_PROCESS_KILL_GRACE_SECONDS` | 程序 `2`；正式模板 `5` | Kokoro/ZipVoice Worker 关闭宽限 |
| `ANGEVOICE_CPU_LIMIT_PERCENT` | 程序默认 `0`；Docker/飞牛模板默认 `80` | CPU 使用目标（整数 0–100），0 表示应用不额外限制 |
| `ANGEVOICE_STARTUP_PRELOAD_ENABLED` | `false` | 是否启动时通过 Worker 预载模型；默认关闭以保持空闲低占用 |
| `ANGEVOICE_STARTUP_PRELOAD_MODEL` | `kokoro` | 启动预载目标模型 |

## 用 Ming-Omni 生成音效

[启用 Ming-Omni](MODEL_RUNTIME.md#管理员安装-ming-omni) 后，向 `POST /api/tts` 发送以下 JSON，响应为 WAV 音频。需要密钥时沿用快速开始中的授权请求头。

```json
{
  "model": "ming-omni",
  "text": "Gentle rain",
  "format": "wav",
  "engine_params": {"omni_mode": "sound"}
}
```

- `omni_mode` 默认是 `speech`，朗读 `text`。可用 `omni_style` 描述音色（最多 240 字），或提供最长 8 秒的参考录音和对应的 `prompt_text` 克隆声音，两者选一种。语速保持 1。
- `music` 或 `sound` 用 `text` 描述音乐或音效，最多 240 字，省略音色和录音。
- `speech_music` 或 `speech_sound` 用 `text` 填正文（最多 240 字），在 `engine_params.omni_background` 填背景描述（最多 160 字）。也可以提供参考录音或选择保存的音色，只用它保留音色，不必填写录音对应的文字。`omni_snr_db` 为 −10 至 30 的整数，默认 10，数值越小通常越突出背景。模型会同时生成人声和背景，实际音量比例可能不同，有时只能听到人声。
- `omni_seed` 初始默认为 42。只在纯语音任务使用 WebSocket，带音乐或音效时使用 HTTP 等待完整音频。

**单独生成音效时**，可以直接在 `text` 填英文，例如 `Birds chirping outside an open window`。想保留原文，又想试试另一种英文描述，可以把英文填入 `engine_params.omni_sound_english`（最多 240 字）。填了就用这段生成，留空就用 `text`。API 不翻译文本。Ming 的独立音效没有使用中文数据训练，直接输入中文可能生成杂音、音乐或无关声音。工作台中可点击「转成英文」，先匹配内置的常见场景，再尝试浏览器已安装的本地翻译功能。请核对英文后再生成。没有匹配或翻译不可用时，可自行填写英文。

**单独生成音乐时**，只传 `text` 也可以。想指定乐器或氛围时，可以这样写：

```json
{
  "model": "ming-omni",
  "text": "电子舞曲",
  "engine_params": {
    "omni_mode": "music",
    "omni_music_mood": "轻快",
    "omni_music_instrument": "架子鼓",
    "omni_music_theme": "节日",
    "omni_music_duration_seconds": 20
  }
}
```

这些参数都可省略。曲风默认取 `text`；另填 `omni_music_genre` 时，以它为准。曲风、氛围、乐器、主题每项最多 120 字，可以用中文。独立音乐最长时长可填 1 至 30 秒，默认 30 秒。达到上限时音乐会淡出，提前结束时不会补静音。上述独立音效和音乐参数不用于带背景的人声。

### 调整 CosyVoice 3 和 Ming-Omni 的随机种子

在管理后台的「语音设置」选择模型，展开高级设置可调整默认随机种子。工作台重新打开后会使用新的默认值。环境变量为 `COSYVOICE3_SEED` 和 `MING_OMNI_SEED`。
在工作台「高级合成选项」中可以单独调整。JSON 和 WebSocket 在 `engine_params` 里传 `cosyvoice3_seed` 或 `omni_seed`，表单则直接提交同名字段。省略时使用当前后台默认值，0 是有效值。范围为 0 到 2147483647 的整数。种子用于尝试不同效果，不能代替参考录音来固定音色。
