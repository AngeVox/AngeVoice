# 添加语音模型

## 选择接入方式

要在 AngeVoice 中接入模型，请实现一个适配器，再注册模型 ID、可用设备、资产来源和生成参数。使用同一个模型 ID 支持 CPU 和 CUDA，可复用现有 HTTP、WebSocket 和 Studio 界面。

以下模块可供适配器使用。

```text
contracts/SynthesisRequest、VoiceCondition、GenerationParameters、SynthesisResult
contracts/StreamingRequest、StreamingResult、CancellationContext
services/SynthesisService、StreamingService、VoiceProfileService
engines/ProviderPolicy、EngineParameterSchema、EngineRegistry
resources/RuntimeResourceStatus
Studio capability 驱动的录音、上传、Profile 试听/保存/删除 UI
```

## 实现模型适配器

以下片段展示合成和能力声明。实现 `engines/base.py::EngineAdapter` 时，还需提供加载、卸载、健康状态、采样率、声道和音色列表。请从实际推理组件读取设备和健康状态。

```python
from ..base import EngineCapabilities, ProviderStatus
from ..capabilities import capabilities_for

class ExampleAdapter:
    public_id = "example"
    public_name = "Example TTS"

    def __init__(self, cfg, runtime=None, *, requested_provider="cpu", profile_store=None):
        self.cfg = cfg
        self.runtime = runtime or ExistingStableRuntime(cfg)
        self.requested_provider = requested_provider
        self.profile_store = profile_store

    def capabilities(self) -> EngineCapabilities:
        return capabilities_for(
            self.public_id,
            self.cfg,
            provider=self.requested_provider,
        )

    def metadata(self) -> dict:
        result = {"id": self.public_id, "name": self.public_name}
        result.update(self.capabilities().as_dict())
        result.update(ProviderStatus(self.requested_provider, self.actual_provider, self.fallback, self.fallback_reason).as_dict())
        return result

    def synthesize(self, text: str, voice: str = "", speed: float = 1.0, **kwargs) -> bytes:
        return self.runtime.synthesize(text=text, voice=voice, speed=speed, **kwargs)

    def synthesize_stream(self, text: str, voice: str = "", speed: float = 1.0, fmt: str = "pcm_s16le", *, cancel_check=None, **kwargs):
        yield from self.runtime.synthesize_stream(text, voice, speed, fmt, cancel_check=cancel_check, **kwargs)
```

## 接入步骤

在 `EngineRegistry` 的 `list_specs()` 和 `create_engine()` 注册模型。在 `engines/capabilities.py` 声明能力后，接口与 Studio 会根据模型能力提供合适的操作。

1. 在 `engines/adapters/` 新增适配器，从这里调用模型的推理组件。
2. 为模型注册唯一的 ID 和页面名称。适配器的 `capabilities()` 从 `engines/capabilities.py` 读取已声明的能力。
3. 在 `ProviderPolicy` 定义模型支持的设备，以及 GPU 不可用时的回退策略。
4. 在 `EngineParameterSchema` 注册模型专用参数。Studio 使用这份定义显示控件，HTTP 和 WebSocket 采用相同的参数格式。
5. 支持保存参考音色时，向 `VoiceProfileService.register_store(engine_id, store, requires_reference=...)` 注册 store；需要参考录音推荐文本时，再调用 `register_recommended_prompts(engine_id, prompts)`；随后自动复用：

```text
GET/POST /v1/voice-profiles?engine=<id> 及 /v1/voice-profiles/<id>
PATCH/DELETE /v1/voice-profiles/{engine}/{voice_id}
POST /v1/reference-audio/{engine}/preview
GET /v1/voice-profiles/{engine}/{voice_id}/reference.wav
```

6. 声明 `supports_saved_voice_profiles`、`requires_prompt_audio` 和 `requires_prompt_text` 后，Studio 可复用录音、上传、保存、试听和删除操作。
7. 提供模型文件的状态检查及修复方法，将实际运行设备和资源状态接入诊断。
8. 测试设备切换、音色保存、HTTP 和 WebSocket、取消及资源释放。

## 新模型合入前的用户验收

不要在 Studio 增加一份固定的模型清单。产品注册层负责模型身份与可用性，能力接口负责输出模式、参考录音限制、合成参数和流式支持；Studio 根据返回值显示对应控件。只有确实不同的交互（例如 Ming-Omni 生成背景）才加专用组件，不在通用表单里堆模型分支。新模型默认不加入安装镜像的启用列表，除非已验证其默认依赖、下载体积和低配设备体验。

1. 用轻量测试模型走一遍「目录发现 → 选择 → 发起 HTTP 合成」；支持流式再走 WebSocket。不应为它改 Studio 模型列表，也不应触发服务全局切换。
2. 验证能力说到做到：不支持克隆就不显示共用音色入口；有参考时长上限时，切过来要重新验证已选音色；不支持流式或被全局禁用时，不宣传二进制流式。
3. 用真实权重在至少一个支持的设备跑首次合成、停止后重试、闲置释放后唤醒。记录实际设备、回退、内存和测试范围；编译通过或接口返回成功不能代替有效 WAV。
4. 补齐安装说明：给出运行库、权重和配置的匹配版本、校验值及放置路径。说明缺文件和不支持当前设备时该怎么做，不要让用户从一个灰掉的开关反推原因。

新增一种能力时，先在现有模块的边界扩展，不把下载策略、推理分支或表单细节塞进模型注册表。模型缺少能力时使用安全默认值；新模式只有在显式声明并有端到端验收后才出现在客户端。

## 在独立进程中运行模型

如果需要在卸载后释放模型占用的内存和显存，请把推理组件放在独立进程中。API 进程负责处理请求、记录状态和访问音色资料。

```text
workers/process_worker.py    EngineProcessClient：启动、请求串行、流式事件、取消、退出与异常状态
workers/spec.py              EngineWorkerSpec：spawn-safe runtime construction contract
engines/adapters/*           稳定产品 adapter 与 capabilities/provider/status 映射
```

新增可隔离模型的最小步骤：

1. 在模型模块中定义可以序列化的顶层构造函数，签名为 `(config, requested_provider)`。
2. 构造 `EngineWorkerSpec(engine_id=..., factory=..., requested_provider=...)`，通过 `EngineProcessClient(config=cfg, spec=spec)` 转发加载、生成、流式和释放请求。如需调试，也可以让适配器直接在当前进程调用模型。
3. 产品注册层只在 `create_engine()` 真正实例化该模型时延迟导入 native runtime；不得在 `engines/__init__.py`、`engines/adapters/__init__.py` 或 registry 模块顶层提前导入会反向依赖 `engines.base` 的模型实现，以免形成循环导入。
4. 在 `engines/capabilities.py`、`ProviderPolicy` 和动态参数 schema 分别声明静态产品能力、provider 与参数；Registry 只消费这些声明，adapter 不得再维护第二套静态 capability literal。
5. 有参考音频/Profile 能力时接入 `VoiceProfileService`，不复制路由或 Studio 表单。
6. 在资源状态中提供运行设备和适用的进程诊断字段，例如 `worker_pid`、`worker_healthy` 和 `worker_last_exit_reason`。
7. 添加单模型唤醒/释放、流式取消、异常退出重启、三模型或多模型轮换后的 RSS/VRAM 回落测试。

Worker 设计约束：

```text
同一 Worker 的 request/stream 必须单飞读取结果队列；
每次重新启动必须新建命令和结果队列，不能复用被强杀进程的队列；
正常空闲退出属于 healthy，已加载 Worker 意外退出才记录为 unhealthy；
强制取消和释放必须能终止卡死 Worker，不被普通请求锁阻塞。
WorkerSpec 的构造函数必须由模型模块注册，来自用户请求的模块路径不能用于加载；
worker 基础设施只消费 spec protocol，不允许 import 或判断具体 engine 类型。
```

## 验证文本处理、错误与取消

- service 的 `build_request()` 已执行请求选择的通用 TN；adapter/runtime 接受内部 `text_prepared` keyword 并沿隔离 payload 传递，不能把它注册为用户可覆盖的生成参数。默认 false 保留直接 raw 调用；prepared 路径只保留明确的模型专属处理，不再执行通用 TN。
- 复用 `contracts/errors.py` 的错误码与 `WorkerFailureEnvelope`，保留超时类型兼容。stream 必须给出语义终止事件；拥有迭代器的层负责 close，取消不能泄漏下一请求状态。
- 可参考 `test_engine_adapter_conformance_contract.py`、`test_engine_worker_spec_contract.py` 和 `test_engine_error_worker_failure_envelope_contract.py`。先用轻量构造函数检查子进程启动与调度，再加载真实模型验证输出音频。
- 兼容窗口见 [兼容与迁移](COMPATIBILITY_LEDGER.md)，职责与限制见 [架构说明](ARCHITECTURE.md)。
