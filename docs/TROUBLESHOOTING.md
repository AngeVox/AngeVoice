# 故障排查

先核对实际版本、部署画像和已保存配置。本文示例使用 GPU 端口 8101；CPU/legacy 默认分别为 8100/8102。认证、字段与响应见 [API 参考](API_REFERENCE.md)。

## 启动、连接与健康

```bash
docker compose ps
docker logs --tail 100 angevoice-gpu
curl http://127.0.0.1:8101/health
```

`ok` 为已加载、`idle` 为未预载或已空闲卸载，均可服务。默认启动不下载并预载所有模型；首次合成会加载资产。`loading`、`degraded` 和 `restarting` 需结合日志/重启配置判断。只看到 HTTP 200 不代表目标模型健康或已加载。

支持 `/livez` 的版本可单独检查 HTTP 进程是否响应，例如 `curl http://127.0.0.1:8101/livez`。已发布的 `v2.7.1` 镜像可继续使用 `/health`。

宿主机访问映射端口 8101，不是容器内部 8000。反向代理须支持 WebSocket Upgrade、正确外部协议和 Host，信任转发头时必须限制直连后端；`KOKORO_TRUST_PROXY_HEADERS` 只用于限流地址判断，不替代 ASGI 代理信任配置。

## HTTPS 反代下浏览器请求 403

若页面可显示模型列表，但模型加载、合成或后台保存返回 `browser_origin_forbidden`，从内网打开管理后台，在「配置 → 运行配置 → 安全访问」填写「浏览器允许来源 / 反代外部地址」并保存，例如 `https://voice.example.com,https://voice.example.com:8443`。也可在首次启动前设置 `KOKORO_BROWSER_ALLOWED_ORIGINS`。后台持久配置优先于环境变量。来源必须包含协议和非默认端口，不含路径、末尾斜杠或通配符。内网同源访问继续可用，普通显式 Bearer API 不受此来源策略影响。如果仍使用已发布的 `v2.7.1` 镜像，需升级至包含该选项的构建。

单进程保存立即生效；多进程部署需重启全部 worker，使各进程读取同一份持久配置。

该设置为 HTTP Cookie/Basic 写请求和 Cookie WebSocket 共用，独立于通用 CORS。它不自动改写请求 URL、不信任任意转发头，也不重配置现有网关。仍应在可信代理中保留外部 Host 和 HTTPS 协议：

```nginx
location / {
    proxy_pass http://angevoice:8000;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

让后端 Uvicorn 的 `FORWARDED_ALLOW_IPS` 只包含实际连接后端的代理 IP/CIDR，并限制后端直连。这样 Secure Cookie 和 HTTPS/WSS 协议才能正确识别。多级 Cloudflare/Lucky 链路必须在边界清理客户端转发头，保留可信外部协议；不要直接信任 `*`。`KOKORO_TRUST_PROXY_HEADERS` 仍只控制限流地址推导，不代替 Uvicorn 代理信任。旧的精确 CORS 来源在新设置留空时继续兼容；`KOKORO_CORS_ORIGINS=*` 不会授权浏览器自动凭据。

## 登录、401 与来源拒绝

- Studio 通过 HttpOnly Cookie 保存访问会话。清除会话只删除当前浏览器的 Cookie。轮换 API Key 会让该 key 签发的全部会话失效。
- HTTP API 使用 Bearer，原生 WS 可带 Authorization，浏览器 WS 首包可传 `token`。管理员接口使用 Basic，普通 API key 不提供 Admin 权限。
- 管理后台先核对是否启用，持久化凭据存在时优先于启动 ENV。修改 ENV 密码不覆盖已保存的哈希凭据。
- Cookie/Basic 写请求的 `403 browser_origin_forbidden` 与 Cookie WebSocket 同名错误指向来源配置。检查反代的协议和 Host，或在后台添加精确浏览器来源。凭据缺失或无效时，HTTP 返回 401，WebSocket 首包返回 `invalid_api_key`。

Docker 首次 `admin / admin123` 仅作进入路径，公网开放前必须改密。查看自动 key 可从 Admin 或安装目录的 `credentials/.angevoice-api-key`，不要公开整段 key、Authorization 或凭据日志。更多见 [安全说明](SECURITY.md)。

## 资产缺失、反复下载与权重错误

模型路径、下载来源和 runtime 配置可能覆盖 ENV。用 Admin 资产状态核对路径、缺少文件和摘要，修复前备份数据，不清空整个 models 目录。

Kokoro/MOSS 的 `ANGEVOICE_MODEL_SOURCE=auto` 先探测 HF/ModelScope 可达性，再按需参考地区；解析结果在当前配置实例中缓存，不是每次合成都重新探测。显式 `huggingface`/`modelscope` 是优先源，下载失败仍会尝试已配置的备用仓库；MOSS ONNX 默认只配置 ModelScope 仓库，选 HF 不会自动产生不存在的 HF 仓库。诊断中的 `model_source_effective` 表示优先策略，不保证每个文件最后都从该源下载。

ZipVoice 按独立 Hugging Face 清单下载，不受上述选源控制。预置离线资产时分别使用 `ANGEVOICE_MODEL_SOURCE=offline`（Kokoro/MOSS）和 `ZIPVOICE_DOWNLOAD_ENABLED=false`（ZipVoice），并保留资产校验记录；仅有文件但缺少可验证身份可能仍无法加载。这不是整个进程或第三方 SDK 的断网保证。

Kokoro 主权重通常位于 `models/models--hexgrad--Kokoro-82M-v1.1-zh/`，音色在其 `voices/` 或 HF 快照目录。Git LFS pointer、HTML/JSON 错误页和不完整下载都不是合法权重；`Weights only load failed` 也可能来自损坏或不兼容的可信权重，不能单凭错误判断为 LFS。

确认文件为文本指针后仅处理该文件，不按体积批量删除所有小 `.pt`。不要盲目将 `weights_only=False` 作为修复；不可信权重可能执行代码。

手动下载 Kokoro 的例子（在独立工具环境安装，避免改变服务依赖）：

```bash
pipx install 'huggingface_hub>=1.3,<2'
hf download hexgrad/Kokoro-82M-v1.1-zh \
  --local-dir models/models--hexgrad--Kokoro-82M-v1.1-zh \
  --include 'config.json' 'kokoro-v1_1-zh.pth' 'voices/*.pt'
```

命令说明见 [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/guides/cli)。离线开关的模型范围见上文，必须先准备完整且可校验资产。MOSS ONNX 包包含 manifest、图文件及外部 `.data` 权重，仅有 README 或 tokenizer 不够；不要要求所有 ONNX 文件都大于 1 MB。

## 模型不可用、GPU 回退与 OOM

先查询 `/v1/models` 和 `/v1/models/current` 中的 `requested_provider`、`actual_provider`、`fallback`、`fallback_reason`；界面选择 GPU 不证明推理实际使用 CUDA。

- 使用 canonical ID `kokoro`、`moss`、`zipvoice`，并核对 `ANGEVOICE_ENABLED_MODELS`。
- MOSS 不可用时检查官方 `onnx_tts_runtime` 安装及 `MOSS_TTS_NANO_PATH`；仅复制 AngeVoice 源码不提供该 runtime。
- NVIDIA 主机先用标准 GPU。标准 MOSS 的 ONNX Runtime/CUDA/cuDNN 必须成套匹配，缺 cuDNN 9 时可能回退 CPU；不要单独降级某个库消除错误。
- Legacy 默认 MOSS/ZipVoice CPU；MOSS CUDA 试验覆盖必须合并基础 Compose：

```bash
cd docker/legacy-gpu
docker compose -f docker-compose.yml -f docker-compose.moss-cuda.yml up -d
```

OOM 时保持单 worker/单并发，核对其他 GPU 进程，缩短参考录音或文本段。不要以切 CPU 后成功证明 CUDA 已恢复。依赖组合、Tesla P4 范围及旧 GPU 风险见 [依赖安全基线](DEPENDENCY_SECURITY.md)。

## 克隆路径、输入与音质

MOSS 参考录音通过 `/api/tts` multipart `prompt_audio`，或 WS 首包 `prompt_audio.data` 上传；它不是 Kokoro `.pt` 音色。服务端固定默认录音使用可读取的 `MOSS_PROMPT_AUDIO_PATH`。上传同时受总 HTTP 请求体限制和音频单文件限制，20 MiB 单文件上限不代表默认 2 MiB HTTP 请求允许 20 MiB 上传。

ZipVoice 还需录音对应的 `prompt_text`，或保存 Profile。临时参考条件不会覆盖已经选择的有效 Profile。ZipVoice 官方建议短参考，服务最长 15 秒且不自动裁剪；MOSS 默认裁剪至 8 秒。网页录音须 HTTPS 或 localhost。

中英混合、音色相似度、吞字等需人工试听。先固定输入/种子，再小步改变分段和帧预算；网页卡顿但 WAV 正常时对照预缓冲。MOSS 已知混合语言限制及参数见 [音频调优](MOSS_AUDIO_QUALITY.md)。

URL、代码、日志、纯符号会被自然语言校验拒绝。数字与日期处理由本次 `text_normalization` 或服务默认策略决定；纯数字在 WeText 下可能读英文，要求保守中文读法时选 `legacy`。

## WS 无音频、停止后仍忙

首包必须使用 `text`、正确音色和 `format:"pcm_s16le"` 或 `wav`，不要把 HTTP 的 `input` 当作 WS 文本字段。binary 模式先接 audio 元数据再接字节；PCM 按返回的采样率/声道解码。

普通 `cancel`/`stop` 保留模型，不触发每次重新加载。活动原生任务可能仍在执行，取消确认不代表底层线程已退出。查看请求状态与实际 worker；只有故障超时、显式 force、模型切换/空闲卸载才进入对应释放策略。反复失败先保存日志和状态，再重启，避免重启抹掉定位证据。

长文本首帧/段间等待由独立流式空闲窗口控制，默认 120 秒；保活事件不代表音频已产生。缺少 done 或 cancelled 不能将部分音频当作正常成功。

## 输出、FFmpeg 与限流

HTTP 结果落盘需 `ANGEVOICE_SAVE_OUTPUTS=true`、可写输出挂载和正确目录；WS 默认不落盘。磁盘保留量按 `ANGEVOICE_OUTPUT_MAX_FILES` 裁剪。

MP3、OGG Opus、M4A 需 `ANGEVOICE_FFMPEG_ENABLED=true`，核对 `ffmpeg -version` 与 `/v1/audio/formats`。旧 `KOKORO_MP3_ENABLED` 是兼容项，新增配置使用正式开关。WS 不支持这些转码格式。

429 可能来自客户端 QPS 或全局入口容量；读取 `Retry-After` 退避重试。放宽队列不提高模型吞吐，不以关闭限流解决公网承压问题。

## 关闭与兼容调用

Linux worker 退出码 -15 可能表示关闭宽限内未退出后被 terminate，并不单独证明此前音频生成失败。库默认宽限为 2 秒，正式模板为 5 秒；核对真实运行配置。反复发生时记录活动数、PID、退出原因及子进程栈，区分卸载阻塞与进程退出耗时，不只延长截止。

`kokoro-tts serve/synth` 与 `from kokoro_tts import TTSEngine` 继续兼容，推荐 CLI 为 `angevoice`。升级保留持久化数据，旧 Python 入口的窗口见 [兼容与迁移](COMPATIBILITY_LEDGER.md)。小智专属问题见 [小智排障](../xiaozhi/TROUBLESHOOTING.md)。
