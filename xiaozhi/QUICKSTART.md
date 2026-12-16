# 让小智用 AngeVoice 说出第一句话

## 1. 确认 AngeVoice 能出声

如果还没安装，先按 [AngeVoice 安装指南](../README.md#安装与启动)完成安装。从电脑打开实际的 NAS 地址和端口，先在工作台生成一段 Kokoro 语音。

在「管理后台 → 访问与安全 → 登录与密钥」获取访问密钥。Docker 默认会生成密钥。小智连接同一台 Docker 宿主机上的 AngeVoice 可用 `host.docker.internal`。两者在不同机器时，填写 AngeVoice 那台 NAS 的局域网地址。把下面示例的地址和端口换成实际值，Docker 的 CPU、GPU 和旧显卡兼容模式默认端口分别为 8100、8101 和 8102；飞牛应用默认使用 8101。

## 2. 安装适配器

小智安装脚本提供 Kokoro、MOSS 和 ZipVoice 选项。第一次建议用 Kokoro。CosyVoice 3 和 Ming-Omni 请在 AngeVoice 工作台或通过 [API](../docs/API_REFERENCE.md) 使用。

在小智的 Compose 文件所在目录执行。按提示输入 AngeVoice 的访问密钥。服务未启用密钥时直接回车。

```bash
cd /path/to/xiaozhi-server
ANGEVOICE_URL=http://192.168.1.10:8101
read -rs -p 'AngeVoice access key: ' ANGEVOICE_ACCESS_KEY
printf '\n'

bash <(curl -fsSL https://raw.githubusercontent.com/AngeVox/AngeVoice/main/xiaozhi/scripts/install-xiaozhi-adapter.sh) \
  --angevoice-url "$ANGEVOICE_URL" \
  --api-key "$ANGEVOICE_ACCESS_KEY" \
  --mode kokoro-stream
```

- **使用智控台**时，选择导入模型预设。进入「模型配置 → 语音合成」，检查 AngeVoice 条目的地址与 `api_key`，再给当前设备或智能体选用这个模型。[智控台设置](MANAGER_PRESETS.md)
- **使用本地配置**时，选择让脚本写入 `data/.config.yaml`。确认 `selected_module.TTS` 指向 AngeVoice 条目，并核对该条目的地址和 `api_key`。新增挂载后需要重建小智 server 容器，安装脚本有相应提示。

## 3. 验证声音

让小智用一句话打招呼。听到回复，就完成了第一次接入。如果小智没出声，在运行小智的机器上执行下面的命令，核对地址和密钥。如果配置里用了容器专用的 `host.docker.internal`，在宿主机终端测试时把 `ANGEVOICE_URL` 换成 NAS 的实际地址。

```bash
curl --fail --silent --show-error "$ANGEVOICE_URL/v1/audio/speech" \
  -H "Authorization: Bearer $ANGEVOICE_ACCESS_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary @- --output angevoice-check.wav <<'JSON'
{"model":"kokoro","voice":"zm_010","input":"你好，小智。","response_format":"wav"}
JSON
unset ANGEVOICE_ACCESS_KEY
```

返回 401 就重新核对访问密钥。连接失败则检查小智容器能否访问 NAS 地址，以及是否用了正确端口。命令能生成语音但小智没出声时，核对设备正在使用的语音模型。[小智故障排查](TROUBLESHOOTING.md)

## 换成克隆音色

先跑通预置音色，再换克隆。MOSS 模式使用 `--mode moss-clone-stream --prompt-audio ./reference.wav`。ZipVoice 模式使用 `--mode zipvoice-stream --prompt-audio ./reference.wav --prompt-text "录音里实际念的文字"`，并确认 AngeVoice 已启用 ZipVoice。继续带上安装时的服务地址和访问密钥。[适配器完整参数](README.md)
