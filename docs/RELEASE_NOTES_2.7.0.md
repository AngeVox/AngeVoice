# AngeVoice v2.7.0 Release Notes

## 中文

2.7.0 修复了流式播放重复和停止后卡住的问题，并更新了浏览器会话与上传保护。现有 Kokoro、MOSS-TTS-Nano、ZipVoice 模型 ID 和 HTTP、WebSocket 请求格式仍可使用。

- 每次 API 请求按所选的规则整理文本一次。直接使用 Python 引擎的调用方式仍可使用，MOSS 的专用文本设置继续生效。
- 修复流式播放收到重复音频、取消后子进程退出卡住的问题。普通停止会保留已加载模型。
- Kokoro 重复合成时复用推理线程，减少反复创建线程造成的内存增长。已经开始的推理会在释放模型前结束。
- 浏览器 HttpOnly cookie 会话继续用于记住 API key 访问。Cookie 写请求、Cookie WebSocket 与缓存 Basic 凭据的写请求增加来源校验，允许同源或显式配置的精确 CORS 来源。显式 Bearer/token 客户端保持兼容。
- HTTP JSON/表单在解析前按实际字节限制读取；管理员音色上传先认证，超限及业务校验失败关闭临时文件。非法规范化参数、JSON编码/深度错误返回客户端错误；闲置限流桶按时间回收，模型控制失败不回显底层异常正文。
- 更新 CPU/标准 GPU 的 Torch 与音频工具链、三个画像的 setuptools 和发行版系统组件，保持 legacy GPU 的 CUDA 11.8 兼容路径。
- Python 发行包和 fnOS 安装包包含项目及第三方许可。fnOS 安装使用 `v2.7.0` 镜像，原有数据目录和三种运行模式可继续使用。

升级前备份 credentials、config、models、prompts 和 outputs，保留自定义 ENV 与挂载。标准 GPU 优先用于具备合适驱动的 NVIDIA 主机；legacy GPU 继续作为兼容选择。默认管理员凭据必须在公网开放前修改，并配置 API key、TLS 和受信反向代理。

旧 GPU 的 Torch 2.6 及部分系统组件仍有已知上游告警；请阅读 [依赖安全基线](DEPENDENCY_SECURITY.md)，不要加载不可信模型权重。Tesla P4 上的有限实测不能保证全部旧卡、驱动、长时间运行或声音质量。MOSS 中英混合效果仍是模型的已知限制。

## English

2.7.0 fixes repeated audio in streams and stalls after cancellation. It also updates browser-session and upload protection. Existing model IDs, HTTP requests, and WebSocket messages remain compatible.

- The service applies the selected text normalization once per request. Direct Python engine calls and MOSS text settings remain compatible.
- Streaming delivers each audio frame once. Stopping playback keeps the model loaded for the next request.
- Kokoro reuses inference threads and finishes work already accepted before unloading the model.
- HttpOnly cookie sessions retain API key access without storing the raw key in localStorage. Automatic Cookie/Basic writes and Cookie WebSockets require a matching or explicitly allowed origin; explicit Bearer/token clients remain compatible.
- JSON and form readers enforce byte budgets before parsing; administrator voice uploads authenticate before reading the body. Upload limits close partial temporary files, invalid normalization/JSON input returns client errors, idle rate-limit buckets are reclaimed, and model-control failures no longer echo underlying exception text.
- CPU and standard GPU dependencies, packaging tools and distribution system packages are updated. The legacy CUDA 11.8 profile remains available with documented residual Torch risks.
- wheel, sdist and fnOS FPK preserve declared licenses. Versioned Docker/fnOS templates use v2.7.0 and retain shared persistent data directories.

Back up persistent data and review custom environment settings before upgrading. Change default administrator credentials before public access and use authenticated TLS deployment. Known dependency warnings and hardware limitations remain documented; tested P4 behavior is not a guarantee for all GPUs or long-running workloads.
