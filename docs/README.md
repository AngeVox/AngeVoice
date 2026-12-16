# AngeVoice 文档

用内置音色朗读文字，或上传参考录音来克隆声音。第一次使用请从安装和试听开始。

## 使用与部署

- [安装并生成第一段语音](../README.md#安装与启动)
- [五个模型怎么选，怎样复用音色](MODEL_RUNTIME.md#选哪个模型)
- [下载 CosyVoice 3 和 Ming-Omni 权重](MODEL_RUNTIME.md#按需下载权重)
- [查看实际使用的设备，了解哪些模型能自动切到 CPU](MODEL_RUNTIME.md#查看正在使用-cpu-还是-gpu)
- [为 NAS 上的其他服务留出 CPU](MODEL_RUNTIME.md#cpu-与空闲回收)
- [设置容器内存上限](DEPLOYMENT_PROFILES.md#容器内存上限)
- [离线迁移 ZipVoice](TROUBLESHOOTING.md#zipvoice-离线迁移)
- [给小智接入语音](../xiaozhi/QUICKSTART.md)

| 文档 | 内容 |
| --- | --- |
| [API 参考](API_REFERENCE.md) | HTTP、WebSocket、Voice Profile、管理接口与认证 |
| [Docker 安装与设置](DEPLOYMENT_PROFILES.md) | CPU、标准 GPU、旧版 GPU 兼容模式和数据备份 |
| [fnOS / FPK 部署](FNOS_FPK.md) | 飞牛系统安装、运行模式与持久化目录 |
| [安全说明](SECURITY.md) | 默认首次登录、改密、API Key 与上传安全 |
| [故障排查](TROUBLESHOOTING.md) | 启动、模型、音频质量与运行状态排错 |
| [模型选择与使用](MODEL_RUNTIME.md) | 选模型和音色、克隆声音、生成音乐与音效、修正读音 |
| [不同设备的合成速度](NATIVE_TTS_BENCHMARK.md) | 哪些设备适合实时播放，哪些适合生成完再听 |
| [MOSS 音频质量](MOSS_AUDIO_QUALITY.md) | MOSS 参数与音频听感排查 |

## API 接入与代码贡献

| 文档 | 内容 |
| --- | --- |
| [架构说明](ARCHITECTURE.md) | 请求如何处理、模型如何加载、配置如何保存 |
| [运行测试](TESTING.md) | 安装测试依赖、运行测试并检查真实模型 |
| [原生 CUDA 库构建](NATIVE_CUDA_RELEASE.md) | CUDA 架构、运行时搭配和实机核验 |
| [升级与接口迁移](COMPATIBILITY_LEDGER.md) | 旧名称、替代接口和兼容版本 |
| [新增模型](NEW_MODEL_ADAPTER_GUIDE.md) | 实现模型适配器并接入现有 API |
| [阅读器后端接入](ANGE_READER_BACKEND_ADAPTER.md) | 面向阅读器/第三方客户端的调用方式 |
| [许可证合规](LICENSE_COMPLIANCE.md) | 模型与第三方组件许可证说明 |

## 版本信息

查看 [v2.7.3 发布说明](RELEASE_NOTES_2.7.3.md) 或 [版本历史](../CHANGELOG.md)。使用 GPU 部署前可核对 [依赖版本与硬件兼容性](DEPENDENCY_SECURITY.md)。
