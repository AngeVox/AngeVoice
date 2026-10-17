# AngeVoice v2.7.1

## 中文

2.7.1 修复模型加载期间的请求响应问题，保持现有模型ID、HTTP/WebSocket载荷、模型权重及GPU依赖组合。

- 状态列表、当前模型、首页、API文档、资源诊断及音频响应元数据在工作线程读取同步状态，等待模型加载时不再占住事件循环。
- 合法WebSocket首包的引擎查询、后台模型metadata及修复后的资源读取同样离开事件循环。后台配置写入、Profile应用和运行配置清除保持串行顺序。
- Kokoro、MOSS、ZipVoice统一使用独立静态能力声明，消除具体引擎对Registry的反向依赖；原Registry查询入口保留。MOSS文本直接引用共享规范化函数。
- 无Git元数据的源码归档明确跳过两项历史快照检查；其余行为合同照常执行，真实仓库的快照变更或损坏仍失败。
- Docker与fnOS模板同步v2.7.1，持久化挂载和三个互斥运行profile保持。

本次没有解除Manager生命周期锁：状态和健康请求本身仍可能等待下载或加载，线程池容量也有限。普通取消保留已加载模型的策略不变，不保证原生推理立即停止。

升级前备份持久化数据及自定义ENV，修改默认管理员凭据并使用认证TLS部署。旧GPU的Torch公告与系统组件残余风险继续保留，见[依赖安全基线](DEPENDENCY_SECURITY.md)。已有P4真实模型证据来自2.7.0；本次修补不等于所有GPU、长期负载或主观音质重新认证。

## English

2.7.1 fixes event-loop blocking while models load. Public model IDs, HTTP/WebSocket payloads, model assets and GPU dependency combinations remain compatible.

- Synchronous status, page, resource and audio metadata reads run in worker threads. Authenticated WebSocket initialization and remaining administrator model operations use the same execution boundary.
- Configuration changes, profile application and runtime configuration removal remain serialized; model rebuilds share one implementation.
- Product capabilities have one independent declaration owner. Existing Registry queries remain compatible, and MOSS text uses the shared normalizer directly.
- Source archives without Git metadata skip only historical snapshot comparisons. Behavior tests still run, and changed snapshots or corrupt Git repositories still fail.
- Docker and fnOS templates use v2.7.1 and retain persistent data mounts.

The Manager lifecycle lock remains: status and health responses may still wait for loading, and worker-thread capacity is finite. Ordinary cancellation retains loaded models. Legacy GPU and OS dependency warnings remain documented; earlier P4 model validation belongs to2.7.0 and is not a new certification of all hardware or long-running audio workloads.
