# AngeVoice 架构说明

本文描述 2.7 的职责边界。接口字段和调用示例见 [API 参考](API_REFERENCE.md)，扩展步骤见 [Adapter 指南](NEW_MODEL_ADAPTER_GUIDE.md)，旧入口窗口见 [兼容与迁移](COMPATIBILITY_LEDGER.md)。

## 模块与状态归属

| 模块 | 职责 | 边界 |
| --- | --- | --- |
| `server.py` | 创建 FastAPI 应用、组装依赖、启动与关闭 | 对外保留 `create_app()`、`run_server()`；不执行模型推理 |
| `routes/`、`ws/` | HTTP 校验、首包解析、事件发送和连接清理 | WS session 持有本次参考音频文件与连接状态 |
| `service_state.py`、`services/state_parts/` | 单个应用的请求、缓存、统计与并发状态 | 领域 mixin 使用同一实例；不再建立副本状态服务 |
| `services/` | HTTP/WS 合成编排、参考条件和 Voice Profile | 使用统一请求契约，借用 Manager 中的 Adapter |
| `contracts/` | 请求、音频结果、流事件、取消和错误载荷 | 内部请求不等于公共 JSON schema |
| `engine_manager.py` | 引擎实例、当前选择、借用计数、切换、卸载和关闭 | 生命周期状态及其 RLock 由 Manager 独占 |
| `engines/` | 产品 ID、能力、Provider policy、参数 schema 与 Adapter | `capabilities.py` 统一提供静态能力；Registry 负责解析和按需构造，引擎不回指 Registry |
| `workers/` | 通用子进程调度、队列、取消、超时和退出诊断 | 通过可信 `EngineWorkerSpec.factory` 构造；不导入具体引擎 |
| `engine.py`、`moss_engine*`、`zipvoice/` | 模型专属加载、推理、设备和资源生命周期 | 不让公共路由承担具体模型实现 |
| `config.py`、`config_env*`、领域 metadata | 配置 facade、ENV 执行和领域声明 | Admin/ENV 使用领域投影，保留既有优先级 |
| `model_sources.py`、`model_source_probe.py` | 下载来源策略与 HTTP 探测传输 | 保留 offline/revision/fallback；共享 URL 与重定向校验 |
| `security.py`、`admin_auth.py` | API 会话与来源校验、管理员凭据认证 | Admin 使用 Basic；API 使用 key、token 或签名 Cookie |
| `templates/`、`static/`、`static_assets.py` | Studio/Admin/API Docs、原生 ESM 和内容哈希 | 不需要前端构建器，资源随 wheel 打包 |

`ServiceState` 中的缓存、请求集合、统计和推理信号量都是进程内状态。多个 Uvicorn worker 各自拥有模型、缓存和配置实例，不能提供全局单模型预算；GPU/NAS 部署建议 `KOKORO_WORKERS=1`。

## 请求与文本准备

```text
HTTP route / WS session
  → SynthesisService / StreamingService.build_request()
  → Manager.borrow() → Adapter → core engine
  → 本进程 runtime，或 WorkerSpec → 子进程 runtime
```

service 负责本次请求的通用文本规范化、参数解析和参考条件选择。内部 `text_prepared=True` 通过 kwargs/dict 传给支持它的 Adapter/core/worker；它不属于用户可设置字段，也不写入共享状态。

HTTP 与 WebSocket 共用 `services/request_preparation.py` 的模型解析、请求级文本策略、参考文本准备和 Adapter 参数投影。各服务保留原有校验顺序和传输格式，HTTP 缓存与 WebSocket 取消继续由各自服务持有。

Kokoro prepared 路径保留安全清理和校验；MOSS 跳过重复的 generic TN 与下游 WeText，保留分段、中英策略和配置控制的 robust 整理。ZipVoice 分别传递正文与参考文本的 prepared 标记。直接调用引擎默认 raw，保留旧行为。`off` 关闭通用语义规范化，基础清理和模型必要处理仍执行。

HTTP 结果缓存包含模型、文本、音色、参数和参考条件身份。WS 不使用 HTTP 结果缓存；流式发送支持 JSON/base64 或音频元数据后紧跟 binary 字节。拥有迭代器的层显式关闭它，缺少语义结束事件不能当作成功。

## 生命周期与取消

Manager 在同一锁域中管理加载、失败重建、provider 替换与借用。旧模型忙碌返回 409，释放失败阻断新模型加载并返回 503。查询当前模型和音色在 Manager 中采集，不为显示复制生命周期状态；目录列表仍不是整批原子快照。

`GET /livez` 是进程探活，直接返回最小文本响应，不读模型生命周期锁，也不等待合成队列。新构建镜像用它执行 Docker 健康检查。Compose 由所选镜像继承探测命令，仍设置各部署的超时与重试。兼容的 `GET /health` 继续提供模型状态与既有访问边界，在 Manager 的同一锁内取得当前模型和目录，模型切换时仍可能等待。

Docker/fnOS 默认开启三模型进程隔离，启动预载关闭。首次生成唤醒模型；单个 Manager 只允许一个热模型，切换、空闲卸载和显式释放结束相应 worker。库级调用仍可关闭隔离。应用 lifespan 关闭时停止新借用、取消或等待活动请求、释放资源；失败的释放保留可诊断或重试边界。

**普通取消保留已加载模型。** 请求取消代次和 request_id 防止旧帧污染下一请求；取消排空截止不主动 kill。原生 ONNX/CUDA 任务可能继续运行，消费者结束不等于推理线程已退出。故障超时、显式 force、空闲卸载独立处理；故障恢复重建队列，不复用被强杀进程的旧队列。

Kokoro 的同步 executor 归引擎实例持有，卸载阻止新提交并等待已接收工作退出；等待不持模型锁。MOSS producer 在实际退出前保持 runtime 锁，codec 清理不覆盖主异常。Kokoro 与 ZipVoice 加载先局部构造，成功后发布实例引用；失败可重试，但不保证原生分配器或异常 traceback 立即释放内存。

`moss/prompt.py` 仍拥有参考准备与编码缓存逻辑，不能视为纯兼容模块。`moss_runtime/` 提供纯 prompt/audio/stream helper；`moss/process_worker.py` 是旧进程客户端 shim。ZipVoice CPU/CUDA 复用 `runtime_common.py` 的参考校验、参数、路径、指标和临时输出清理，设备加载和推理继续各自维护。

## 配置、资产与安全

配置顺序为默认值 → ENV → Admin runtime 文件 → 显式调用参数 → 路径归一化 → 校验。`apply_env` 编排标量、凭据/CORS 和模型路径步骤；领域声明不负责执行，解析器不负责 clamp。运行路径先展开，再生成凭据；显式 ZipVoice 子路径覆盖根目录派生值。

runtime 配置保存、删除及迁移使用同一读改写锁：POSIX 使用 flock，Windows 使用 filelock，加上进程内 RLock。锁内重读并原子替换；有效只读加载不要求目录可写。它仅协调同机合作写入者，不让已运行实例的内存配置自动同步。

ZipVoice 资产先在同文件系统暂存并验证，再发布单文件；按目标路径排序持有 filelock 至最终验证。来源身份和摘要共同决定能否复用记录。单文件原子发布不保证整批回滚、断电持久性、网络文件系统互斥或已加载 runtime 固定资产版本。

来源探测只允许合法 HTTP/HTTPS 初始与重定向 URL，保留内网镜像、默认代理/TLS、HEAD 和读取上限。第一方来源日志仅输出固定操作摘要；无法控制第三方 SDK 自行输出。

浏览器 Cookie/Basic 写请求及 Cookie WS 经过来源校验；有效显式 Bearer/token 保持兼容。Studio 用 HttpOnly 签名 Cookie 记住访问，不持久化原始 key。安全要求和依赖告警分别见 [安全说明](SECURITY.md)、[依赖安全基线](DEPENDENCY_SECURITY.md)。

## 前端与扩展

Studio/Admin/API Docs 共用按页面组合的 i18n runtime。catalog 保存纯文本与命名 slot，不解析翻译 HTML。Toast 和进度保存 `{key, params}`，切换语言可重绘；用户编辑内容保持。录音模块独占媒体轨道与 AudioContext；参考试听控制器独占 AbortController、迟到响应隔离和 Object URL 清理。

Admin 分别更新服务状态和运行配置。每个资源独立取消旧读取并丢弃过期结果，单侧失败保留最近一份成功数据和时间。保存操作完成后，界面单独报告写入结果与随后读取的状态。

`static_assets.py` 为打包资源计算内容哈希并注入 ESM import map，源文件使用普通相对 import。新增模型复用 Adapter、Provider policy、参数 schema 与 Profile 能力；Registry 当前是显式产品注册代码，不是可动态安装的插件系统。未支持的能力应先定义契约，不能靠复制路由或新增全局注册中心接入。

## 演进约束与限制

复杂度、模块加载依赖和 worker 方向由 [测试门禁](TESTING.md) 保护；结构指标不能代替取消、异常和资源行为测试。现有 mixin、Registry 静态回边及 HTTP/WS 的少量重复逻辑仍有维护成本，只有在真实调用方和收益明确时才继续抽取。

当前未保证跨主机配置同步、整批资产事务、任意旧 GPU 可运行、长时间无泄漏或所有文本音质。模型/硬件测试范围见 [依赖安全基线](DEPENDENCY_SECURITY.md)。保留这些限制，避免把有限验收扩展为长期保证。
