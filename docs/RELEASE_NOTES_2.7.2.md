# AngeVoice v2.7.2

## 中文

- **安装和升级**。重新运行一键安装器会保留本地配置、凭据、音色和模型。切换 CPU 或 GPU 模式失败时，安装器会尝试恢复原来的容器。
- **Studio 和管理后台**。优化首次合成等待、停止后再次生成和音频下载。后台按用途组织设置，刷新或切换语言时可保留未保存的配置。
- **中文读法**。公历年份按数字逐位读，时长按数量读，例如「二零二六年」和「长达二千零二十六年」。Kokoro 和 ZipVoice 支持用 `时<chang2>` 手动指定读音。
- **反向代理**。代理改写后端 Host 时，在「访问与安全 → 网页访问」添加浏览器实际使用的 HTTPS 地址。该设置适用于浏览器会话和 WebSocket。
- **部署**。源码支持 Python 3.11–3.13。Docker 使用 `v2.7.2` 镜像标签。fnOS 和 FygoOS 共用同一个签名 FPK，安装向导支持简体中文和英文。镜像通过 `/livez` 检查服务连接，模型状态可继续通过 `/health` 查询。

升级前备份模型、参考音色、输出、运行配置和凭据。fnOS 手动安装请使用与镜像版本对应的已签名 FPK。

[Docker 安装与升级](DEPLOYMENT_PROFILES.md) · [fnOS 安装](FNOS_FPK.md) · [模型与读音](MODEL_RUNTIME.md) · [反代排查](TROUBLESHOOTING.md#https-反代下浏览器请求-403) · [完整变更](../CHANGELOG.md)

## English

- **Installation and upgrades.** Rerunning the installer preserves local settings, credentials, saved voices, and models. If switching between CPU and GPU modes fails, the installer attempts to restore the previous container.
- **Studio and Admin.** The update improves first-run synthesis, stopping and restarting generation, and audio downloads. Admin groups settings by purpose and keeps unsaved changes when you refresh or switch languages.
- **Mandarin pronunciation.** Calendar years are read digit by digit. Durations are read as quantities. Use `时<chang2>` to specify a reading in Kokoro or ZipVoice.
- **Reverse proxies.** If your proxy rewrites the upstream Host, add the HTTPS address you use in the browser under **Access & Security → Web Access**. This setting applies to browser sessions and WebSocket connections.
- **Deployment.** Source installations support Python 3.11–3.13. Docker uses the `v2.7.2` image tag. fnOS and FygoOS share one signed FPK with English and Simplified Chinese setup. Check service liveness with `/livez` and model status with `/health`.

Back up models, reference voices, generated audio, settings, and credentials before upgrading. For a manual fnOS installation, use the signed FPK that matches the image version.

[Docker deployment](DEPLOYMENT_PROFILES.md) · [fnOS installation](FNOS_FPK.md) · [Models and pronunciation](MODEL_RUNTIME.md) · [Reverse proxy troubleshooting](TROUBLESHOOTING.md#https-反代下浏览器请求-403) · [Full changelog](../CHANGELOG.md)
