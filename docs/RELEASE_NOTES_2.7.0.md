# AngeVoice v2.7.0 Release Notes

## 中文

2.7.0 改善请求边界、资源生命周期与部署安全，保持 Kokoro、MOSS-TTS-Nano、ZipVoice 三个模型入口以及现有 HTTP/WebSocket 请求格式。

- 请求选择的通用文本规范化只执行一次；直接调用引擎继续保留 raw 兼容行为，MOSS 的 robust 整理仍服从配置。
- 修复流式帧重复投递、取消后的线程退出，以及子进程关闭时损坏队列帧导致的阻塞。普通停止保留已加载模型；故障超时、显式强制释放和空闲卸载仍分别处理。
- Kokoro 同步推理复用实例所属线程池，避免反复创建线程造成持续内存增长；卸载等待已接收任务实际退出。
- 管理器、配置和模型资产继续由各自 owner 管理状态，失败清理保留主异常，可重试加载，不增加新的注册中心。
- 浏览器 HttpOnly cookie 会话继续用于记住 API key 访问。Cookie 写请求、Cookie WebSocket 与缓存 Basic 凭据的写请求增加来源校验，允许同源或显式配置的精确 CORS 来源。显式 Bearer/token 客户端保持兼容。
- HTTP JSON/表单在解析前按实际字节限制读取；管理员音色上传先认证，超限及业务校验失败关闭临时文件。非法规范化参数、JSON编码/深度错误返回客户端错误；闲置限流桶按时间回收，模型控制失败不回显底层异常正文。
- 更新 CPU/标准 GPU 的 Torch 与音频工具链、三个画像的 setuptools 和发行版系统组件，保持 legacy GPU 的 CUDA 11.8 兼容路径。
- wheel、sdist 与 fnOS FPK 保留全部声明的项目和第三方许可文件；fnOS 模板统一使用 v2.7.0 镜像标签，持久化目录和三个互斥 profile 保持。

升级前备份 credentials、config、models、prompts 和 outputs，保留自定义 ENV 与挂载。标准 GPU 优先用于具备合适驱动的 NVIDIA 主机；legacy GPU 继续作为兼容选择。默认管理员凭据必须在公网开放前修改，并配置 API key、TLS 和受信反向代理。

旧 GPU 的 Torch 2.6 及部分系统组件仍有已知上游告警；请阅读 [依赖安全基线](DEPENDENCY_SECURITY.md)，不要加载不可信模型权重。Tesla P4 上的有限实测不能保证全部旧卡、驱动、长时间运行或声音质量。MOSS 中英混合效果仍是模型的已知限制。

## English

2.7.0 improves request preparation, cancellation, resource ownership and deployment security while preserving the three model IDs and existing HTTP/WebSocket payloads.

- Generic text normalization runs once per service request; direct raw calls and configured MOSS robust formatting remain compatible.
- Streaming delivers each frame once. Normal cancellation keeps the loaded worker; failure timeouts, explicit force and idle unloading retain separate lifecycle policies.
- Kokoro reuses an instance-owned inference thread pool and waits for accepted work before releasing the model.
- HttpOnly cookie sessions retain API key access without storing the raw key in localStorage. Automatic Cookie/Basic writes and Cookie WebSockets require a matching or explicitly allowed origin; explicit Bearer/token clients remain compatible.
- JSON and form readers enforce byte budgets before parsing; administrator voice uploads authenticate before reading the body. Upload limits close partial temporary files, invalid normalization/JSON input returns client errors, idle rate-limit buckets are reclaimed, and model-control failures no longer echo underlying exception text.
- CPU and standard GPU dependencies, packaging tools and distribution system packages are updated. The legacy CUDA 11.8 profile remains available with documented residual Torch risks.
- wheel, sdist and fnOS FPK preserve declared licenses. Versioned Docker/fnOS templates use v2.7.0 and retain shared persistent data directories.

Back up persistent data and review custom environment settings before upgrading. Change default administrator credentials before public access and use authenticated TLS deployment. Known dependency warnings and hardware limitations remain documented; tested P4 behavior is not a guarantee for all GPUs or long-running workloads.
