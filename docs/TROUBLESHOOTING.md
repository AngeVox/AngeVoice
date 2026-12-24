# 故障排查

先核对版本、运行模式和已保存的设置。以下命令以 Docker 标准 GPU 端口 8101 为例；Docker 的 CPU 和 Legacy GPU 端口默认分别为 8100 和 8102。飞牛各模式默认都是 8101，请以安装时填写的端口为准。认证、字段与响应见 [API 参考](API_REFERENCE.md)。

如果启动预加载失败、管理凭据文件不可读，或升级后找不到新保存的音频，先看 [数据保留与恢复](RECOVERY.md)。

## NAS 上多个应用同时退出

先记下故障时间，查看系统事件和同一时段的内核日志。查找 `Out of memory`、`Killed process` 和 `oom-kill`。出现 `global_oom` 表示主机发生内存不足。被终止的进程可能只是受影响的应用。容器的 `OOMKilled=false` 也无法排除主机上其他服务被终止。

CPU 使用比例只调节计算资源。内存紧张时，先暂停批量任务，避免同时加载多个模型或导入大镜像。记录主机可用内存、交换空间、容器内存和文件系统缓存的变化。确认余量后再逐个恢复任务。需要隔离内存时，按实际模型峰值设置容器内存上限，过低会使加载或合成失败。

## 启动、连接与健康

如果启动前就出现 `env_file` 或 `gpus` 格式错误，先检查 [Compose 版本和模板](DEPLOYMENT_PROFILES.md#安装器更新与恢复)。以下命令请在所选模式的 Compose 目录中运行。

```bash
docker compose ps
docker logs --tail 100 angevoice-gpu
curl http://127.0.0.1:8101/health
```

`ok` 为已加载、`idle` 为未预载或已空闲卸载，均可服务。默认启动不下载并预载所有模型；首次合成会加载资产。`loading`、`degraded` 和 `restarting` 需结合日志/重启配置判断。只看到 HTTP 200 不代表目标模型健康或已加载。

从 `v2.7.2` 起，可使用 `/livez` 单独检查 HTTP 进程是否响应，例如 `curl http://127.0.0.1:8101/livez`。`v2.7.1` 镜像使用 `/health`。

从宿主机访问时，请用映射端口（本例为 8101），不要用容器内部的 8000。反向代理须支持 WebSocket Upgrade、正确外部协议和 Host，信任转发头时必须限制直连后端；`KOKORO_TRUST_PROXY_HEADERS` 只用于限流地址判断，不替代 ASGI 代理信任配置。

## HTTPS 反代下浏览器请求 403

若页面可显示模型列表，但模型加载、合成或后台保存返回 `browser_origin_forbidden`，从内网打开管理后台，在「访问与安全 → 网页访问」填写「允许的外部访问地址」并保存，例如 `https://voice.example.com,https://voice.example.com:8443`。也可在首次启动前设置 `KOKORO_BROWSER_ALLOWED_ORIGINS`。后台持久配置优先于环境变量。来源必须包含协议和非默认端口，不含路径、末尾斜杠或通配符。内网同源访问继续可用，普通显式 Bearer API 不受此来源策略影响。这个选项从 `v2.7.2` 起可用。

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

CosyVoice 3 和 Ming-Omni 用[按需下载权重](MODEL_RUNTIME.md#按需下载权重)准备。ZipVoice 另用 Hugging Face 清单和下载开关，不能通过切换魔搭来修复。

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

## ZipVoice 离线迁移

**文件都在，为什么还提示无法验证（`zipvoice_assets_offline`）？** 有些文件的校验值来自首次可信下载。只有文件而没有原始校验记录，服务无法确认它们属于指定仓库和版本，离线时也无法重新下载。

1. 在自己的联网设备上，用相同版本、相同运行方式准备 ZipVoice。CPU 默认用 `cpu_onnx_int8`，标准 GPU 和 Legacy GPU 优先用 `cuda_pytorch`，两者所需文件不同。先用目标方式实际克隆一句，确认成功且没有意外回退。
2. 等下载和合成结束。备份目标目录，再完整复制已验证的 `models/zipvoice/`（容器内默认 `/app/models/zipvoice/`），包括 `zipvoice_distill/`、`vocos-mel-24khz/` 和原始 `assets_status.json`。如果改过 `ZIPVOICE_MODEL_ROOT`、`ZIPVOICE_DISTILL_DIR` 或 `ZIPVOICE_VOCOS_DIR`，按实际路径迁移。运行账户需要读写权限，以保存锁文件和更新校验记录。
3. 备齐其他模型后，设置 `ANGEVOICE_MODEL_SOURCE=offline` 和 `ZIPVOICE_DOWNLOAD_ENABLED=false`。让部署配置生效，检查后台实际设置，再断网试一次短句和流式播放。只设 `ANGEVOICE_MODEL_SOURCE=offline` 不会关闭 ZipVoice 下载。若设备上另设了 `HF_HUB_OFFLINE=1`，ZipVoice 也会按离线处理，联网修复前请先检查此项。这些开关不等于给整个进程断网。

如果记录丢失或校验失败，恢复同一批可信备份，或回到联网设备重新下载、验证后再整体迁移。**不要手填哈希、拼接不同版本的记录，或接受来源不明的校验文件。**

## 模型不可用、GPU 回退与 OOM

先查询 `/v1/models` 和 `/v1/models/current` 中的 `requested_provider`、`actual_provider`、`fallback`、`fallback_reason`；界面选择 GPU 不证明推理实际使用 CUDA。

- 用 `GET /v1/models` 核对该服务器实际提供的模型 ID 和可用状态；没列出来时，检查部署配置是否启用了该模型。
- MOSS 不可用时检查官方 `onnx_tts_runtime` 安装及 `MOSS_TTS_NANO_PATH`；仅复制 AngeVoice 源码不提供该 runtime。
- x86-64 NVIDIA 主机先用标准 GPU。ARM64 使用 CPU 镜像。标准 MOSS 的 ONNX Runtime/CUDA/cuDNN 必须成套匹配，缺 cuDNN 9 时可能回退 CPU；不要单独降级某个库消除错误。
- 标准 GPU 和 Legacy GPU 都会先为 MOSS 和 ZipVoice 请求 CUDA，失败时可按配置改用 CPU。若只缓存了 ZipVoice 的 CPU 文件，升级前先联网准备 CUDA 权重，或按[兼容模式说明](../docker/legacy-gpu/README.md)保留 CPU。
- **CosyVoice 3 和 Ming-Omni 能不能用 CPU？** 能，请选 CPU 镜像。为减小镜像体积，标准 CUDA 12.6 和 Legacy CUDA 11.8 镜像都没有额外内置这两套 CPU 运行库，显卡不可用时不会自动改用 CPU。要切换，请先备份数据，再从原安装入口选择 CPU 模式。只改环境变量不能补上缺少的运行库。
- **升级后少了两个模型？** 先检查飞牛向导中的模型选项，或 Docker 的 `docker/angevoice.local.env` 是否还限制着 `ANGEVOICE_ENABLED_MODELS`。如果模型已列出但无法使用，按[模型说明](MODEL_RUNTIME.md#按需下载权重)核对权重、运行库和模型配置。

OOM 时保持单 worker/单并发，核对其他 GPU 进程，缩短参考录音或文本段。不要以切 CPU 后成功证明 CUDA 已恢复。可查看[依赖组合和旧显卡风险](DEPENDENCY_SECURITY.md)以及[不同设备的合成速度](NATIVE_TTS_BENCHMARK.md)。

## 克隆路径、输入与音质

MOSS 参考录音通过 `/api/tts` multipart `prompt_audio`，或 WS 首包 `prompt_audio.data` 上传；它不是 Kokoro `.pt` 音色。服务端固定默认录音使用可读取的 `MOSS_PROMPT_AUDIO_PATH`。上传同时受总 HTTP 请求体限制和音频单文件限制，20 MiB 单文件上限不代表默认 2 MiB HTTP 请求允许 20 MiB 上传。

临时上传参考录音时，不要再指定已保存的音色。ZipVoice、CosyVoice 3 和 Ming-Omni 普通语音克隆还需填写录音原文 `prompt_text`；用 Ming-Omni 生成带背景的语音时不用填。使用已保存的音色时则无需上传录音。ZipVoice 和 CosyVoice 3 默认最长 15 秒，Ming-Omni 最长 8 秒；MOSS 默认裁剪至 8 秒。跨模型复用建议录 3–7 秒。网页录音需要 HTTPS 或 localhost。

中英混合、音色相似度、吞字等需人工试听。先固定输入/种子，再小步改变分段和帧预算；网页卡顿但 WAV 正常时对照预缓冲。MOSS 已知混合语言限制及参数见 [音频调优](MOSS_AUDIO_QUALITY.md)。

URL、代码、日志、纯符号会被自然语言校验拒绝。数字与日期处理由本次 `text_normalization` 或服务默认策略决定；纯数字在 WeText 下可能读英文，要求保守中文读法时选 `legacy`。

## 长文本生成到一半就超时

- **每次都在差不多的时间停止**：到「管理后台 → 设置 → 服务与文件」检查「合成总时限」。旧设置仍可能是 120、300 或 600 秒。需要取消总时限时，只把这一项改成 `0`，点「保存全部更改」。不用重置其他设置。
- **提示很久没有合成进度**：先试一句短文本。旧版或自备的运行库如果不能分段报告进度，一次调用超过默认的 10 分钟仍会超时。可分段生成，或在 Docker 的 `docker/angevoice.local.env` 里调大 `ANGEVOICE_SYNTHESIS_IDLE_TIMEOUT_SECONDS`（最多 3600 秒），再重建容器。
- **停止后重新生成，显示“排队中”**：上一条请求可能还在收尾。新请求已提交，轮到后会自动生成，无需重复点击。等待时可点“下载上一份”保存上次完整生成的音频。播放区显示最近更新的 5 条请求。
- **提示上次合成还没完全结束**：停止后，模型可能还在处理最后一段音频。只有一个合成名额时，切换模型也要等它释放。请稍后重试。如果长时间没有恢复，先检查后台请求记录和服务日志。
- **只有外部客户端或反向代理报 504**：用同一段文字在局域网直接访问工作台，关闭「边生成边播放」再试。直连成功时，检查客户端和代理的等待时限。[按错误码排查](API_REFERENCE.md#合成超时)

## WS 无音频、停止后仍忙

首包必须使用 `text`、正确音色和 `format:"pcm_s16le"` 或 `wav`，不要把 HTTP 的 `input` 当作 WS 文本字段。binary 模式先接 audio 元数据再接字节；PCM 按返回的采样率/声道解码。

Ming-Omni 显示「已切换为分句播放」时，只是从原生流式改成按句发送，**没有切换到 CPU**。等待第一句完成即可。音乐、音效和带背景的语音不支持 WebSocket，请改用 HTTP 等待整段音频。

普通 `cancel`/`stop` 不等于显式卸载。取消确认不代表底层线程已退出；有些独立进程会在中止任务时退出，下一次生成需要重新加载。请查看请求状态与实际 worker。反复失败先保存日志和状态，再重启，避免重启抹掉定位证据。

默认情况下，排队和等待首个音频包分别最多 5 分钟。收到音频后，每次等下一包默认最多 120 秒。`started` 或进度消息不会重新计时。在部分 ARM64 小主机上，Ming-Omni 即使已加载模型，生成第一句也可能超过 5 分钟。如果需要在这类慢 CPU 上使用分句流式，可按[合成超时](API_REFERENCE.md#合成超时)同时调整 WebSocket 与隔离 Worker 的两个等待时间；不需要边生成边播放时优先改用整段合成。只有收到 `done` 才算完整结束；`cancelled` 表示已取消，不能把部分音频当成完整文件。

## 输出、FFmpeg 与限流

HTTP 结果落盘需 `ANGEVOICE_SAVE_OUTPUTS=true`、可写输出挂载和正确目录；WS 默认不落盘。磁盘保留量按 `ANGEVOICE_OUTPUT_MAX_FILES` 裁剪。

MP3、OGG Opus、M4A 需 `ANGEVOICE_FFMPEG_ENABLED=true`，核对 `ffmpeg -version` 与 `/v1/audio/formats`。旧 `KOKORO_MP3_ENABLED` 是兼容项，新增配置使用正式开关。WS 不支持这些转码格式。

429 可能来自客户端 QPS 或全局入口容量；读取 `Retry-After` 退避重试。放宽队列不提高模型吞吐，不以关闭限流解决公网承压问题。

## 关闭与兼容调用

Linux worker 退出码 -15 可能表示关闭宽限内未退出后被 terminate，并不单独证明此前音频生成失败。库默认宽限为 2 秒，正式模板为 5 秒；核对真实运行配置。反复发生时记录活动数、PID、退出原因及子进程栈，区分卸载阻塞与进程退出耗时，不只延长截止。

`kokoro-tts serve/synth` 与 `from kokoro_tts import TTSEngine` 继续兼容，推荐 CLI 为 `angevoice`。升级保留持久化数据，旧 Python 入口的窗口见 [兼容与迁移](COMPATIBILITY_LEDGER.md)。小智专属问题见 [小智排障](../xiaozhi/TROUBLESHOOTING.md)。
