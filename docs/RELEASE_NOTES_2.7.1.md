# AngeVoice v2.7.1

## 中文

这次更新修复了模型加载时，Studio、管理后台和 API 的其他请求也可能一起卡住的问题。升级后可继续使用原有模型 ID、HTTP 请求和 WebSocket 消息。

- 模型下载或加载时，服务可以继续处理其他请求。依赖模型状态的查询仍可能要等加载完成。
- 管理后台按顺序处理保存配置、应用预设和清除已保存配置的操作。
- 点击「停止」后，模型会保持加载，方便继续生成。已提交给设备的推理可能需要等当前分段完成。
- Docker 镜像和 fnOS 模板使用 `v2.7.1` 标签。

升级前请备份模型、音色、输出、配置和凭据目录，并保留自定义环境变量。在公网开放前，修改默认管理员密码并配置 HTTPS。Tesla P4 的实机测试使用的是 2.7.0 镜像。旧版 GPU 和系统组件的已知告警见 [依赖版本与硬件兼容性](DEPENDENCY_SECURITY.md)。

## English

This release fixes a problem that could make Studio, the admin console, and API requests stall while a model was loading. Existing model IDs, HTTP requests, and WebSocket messages remain compatible.

- The service can handle other requests while downloading or loading a model. Queries that read model state may still wait for loading to finish.
- The admin console processes configuration saves, preset changes, and resets in order.
- Stopping generation keeps the model loaded for the next request. Inference already running on the device may finish its current segment first.
- Docker images and the fnOS templates use the `v2.7.1` tag.

Back up model files, saved voices, generated audio, settings, and credentials before upgrading. Keep your custom environment settings. Change the default administrator password and configure HTTPS before allowing public access. Tesla P4 testing used the v2.7.0 images. See [dependency and hardware notes](DEPENDENCY_SECURITY.md) for known warnings.
