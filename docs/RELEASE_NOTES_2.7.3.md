# AngeVoice v2.7.3

## 中文

- **五个模型默认开放。** CosyVoice 3 适合参考音色克隆与分句播放；Ming-Omni-TTS 0.5B 支持朗读、克隆、音乐、音效和带背景的语音。Docker 和飞牛 FPK 默认开放五个模型，正式 Docker 镜像内置两款模型所需的运行库及 Ming 配置，权重仍按需下载；飞牛 FPK 使用同版本镜像。
- **录音保存一次，各模型复用。** ZipVoice、MOSS、CosyVoice 3 和 Ming-Omni 共用音色库。原模型专用音色不迁移。克隆他人声音前请取得授权。
- **内存管理。** Docker 和飞牛可单独设置容器内存上限。
- **旧版显卡加速。** Legacy GPU 下，五个模型默认请求 CUDA。离线升级前请先[准备对应的模型文件](TROUBLESHOOTING.md)。
- **NAS 资源限制。** 在「管理后台 → 设置 → 资源限制」调整 CPU 使用目标。Docker 和飞牛默认 80%，保存后重启服务。填 0 只取消应用自身的限制。保护同机服务还需核对容器硬上限，一键安装器在支持时会设置，手动 Compose 和飞牛按核数另设。修改硬上限后重建容器。[CPU 与空闲回收](MODEL_RUNTIME.md#cpu-与空闲回收)
- **两站下载同一权重。** 管理后台为 CosyVoice 3 和 Ming-Omni 提供 Hugging Face 和魔搭入口；命令可手动指定优先源，也可按下载机器的实际连接自动选源。完整文件通过大小及 SHA-256 校验后才安装。
- **发布验收和可靠性。** 修复未准备的模型可以被设为启动预载的问题。打包时排除本地运行数据，增加五模型真实合成音频验收。
- **工作台体验。** 浏览器不允许保存偏好时仍可生成语音；换模型时会提示共用音色是否太长；错误提示不再挡住语言菜单。
- **只用 CPU：建议关掉「边生成边播放」**，让 CosyVoice 3 或 Ming-Omni 生成完整音频后再听。快速交互先试 Kokoro。[模型选择与使用](MODEL_RUNTIME.md) · [设备实测](NATIVE_TTS_BENCHMARK.md)

升级前备份 **models、prompts、outputs、credentials、config、logs** 和自定义的 `docker/angevoice.local.env`（如有），并按 [Docker 部署说明](DEPLOYMENT_PROFILES.md) 或 [fnOS/FygoOS 指南](FNOS_FPK.md) 用原有入口升级。[离线迁移 ZipVoice](TROUBLESHOOTING.md#zipvoice-离线迁移)时请保留已验证的整个目录和原始 `assets_status.json`。不要把不同版本的镜像和本地工作台资源混用。旧卡支持与模型运行库的构建选项有关，不保证所有 CUDA 驱动兼容。

## English

- **Five engines on Docker and fnOS:** CosyVoice 3 for reference-voice cloning and sentence-based playback; Ming-Omni-TTS 0.5B for speech, cloning, music, sound effects and speech with a generated background track. Kokoro remains the default voice engine. All five engines are enabled by default. Release images include both native runtimes and the Ming configuration. Prepare weights on demand. The fnOS package uses the corresponding images.
- **Shared voice profiles:** save one authorized recording and transcript and reuse them across all four clone-capable engines. Existing engine-specific profiles stay in place.
- **CPU limits for shared servers:** in Admin → Settings → Resource Limits, adjust the CPU target (80% by default on Docker and fnOS), save, then restart the service. A value of 0 removes only the application limit. The installer sets a container quota where supported. For manual Compose or fnOS, set the hard cap separately in CPU cores. Recreate the container to change that cap. [CPU settings](MODEL_RUNTIME.md#cpu-与空闲回收)
- **Download CosyVoice 3 and Ming-Omni from Hugging Face or ModelScope:** choose a preferred source or let the download host select one. AngeVoice verifies size and SHA-256 before installing a download.
- **Release safeguards:** the admin panel rejects unavailable startup-preload targets. Source archives exclude local runtime data. Release-machine checks validate audio from all five models.
- **Studio reliability:** browser storage restrictions no longer prevent synthesis, switching models rechecks shared-voice length, and error notices no longer block the language menu.
- **CPU-only users:** turn live playback off for CosyVoice 3 and Ming-Omni. Generate the complete audio before listening or downloading. For interactive speech, try Kokoro. [Measured synthesis speed](NATIVE_TTS_BENCHMARK.md)

Back up `models`, `prompts`, `outputs`, `credentials`, `config`, `logs` and any `docker/angevoice.local.env` overrides. [Offline ZipVoice migration](TROUBLESHOOTING.md#zipvoice-离线迁移) requires the entire verified folder with its original `assets_status.json`. Use the same [Docker](DEPLOYMENT_PROFILES.md) or [fnOS/FygoOS](FNOS_FPK.md) installation method and keep frontend files and images on the same version.
