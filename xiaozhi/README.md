# AngeVoice 接入小智 ESP32 后端

安装 AngeVoice 语音适配器后，小智可以使用内置音色，也可以用参考录音生成相似的声音。第一次接入建议从 [小智快速指南](QUICKSTART.md) 开始。已有部署可在下文查找安装参数、智控台预设和克隆配置。

小智安装脚本和智控台预设目前支持 Kokoro、MOSS 和 ZipVoice。AngeVoice 本身还提供 CosyVoice 3 和 Ming-Omni，可在工作台或通过 [API](../docs/API_REFERENCE.md) 使用。

- **日常对话**可选择 Kokoro 流式播放。
- **排查连接**时可用 Kokoro 非流式，先确认能生成完整音频。
- **克隆声音**可选择 MOSS 或 ZipVoice。ZipVoice 还需提供参考录音里实际念的文字。

## 前置条件

1. 已通过 Docker 部署小智后端。找到保存 Compose 文件和本地配置的目录，例如下面的结构。

```text
xiaozhi-server/
├─ docker-compose_all.yml  # 也可能是 docker-compose.yml 或 compose.yml
├─ data/
│  └─ .config.yaml
└─ models/
   └─ SenseVoiceSmall/
      └─ model.pt
```

> 脚本只在指定目录或当前目录查找 Compose。目录里有多份文件时，用 `--compose-file docker-compose_all.yml` 指定启动时用的那一份。如果启动时用了 `-p` 指定项目名，请先把 `COMPOSE_PROJECT_NAME` 设为同一个名字。

下列安装步骤适用于小智 v0.9.8 的单服务和全模块 Compose 配置。使用其他版本时，请按快速指南先确认小智能播放预置音色。[小智 v0.9.8](https://github.com/xinnan-tech/xiaozhi-esp32-server/releases/tag/v0.9.8)

2. 已启动 AngeVoice，例如：

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/angevox/AngeVoice/main/scripts/install.sh)
```

3. 小智容器能访问 AngeVoice。Docker 场景下推荐使用：

```text
http://host.docker.internal:8101
ws://host.docker.internal:8101/ws/v1/tts
```

如果分开部署，请把下面的地址换成运行 AngeVoice 的局域网地址。

```text
http://192.168.1.10:8101
ws://192.168.1.10:8101/ws/v1/tts
```

## 方式一：一键安装，推荐

在小智目录执行。第一次安装请先按[快速指南](QUICKSTART.md)准备 Python 的 `ruamel.yaml` 和访问密钥。脚本不会自动安装依赖。需要鉴权时，可在下列命令的 `bash` 前加 `ANGEVOICE_ACCESS_KEY="$ANGEVOICE_ACCESS_KEY"`，避免把密钥放进命令行参数。

```bash
cd /path/to/xiaozhi-server
bash <(curl -fsSL https://raw.githubusercontent.com/angevox/AngeVoice/main/xiaozhi/scripts/install-xiaozhi-adapter.sh)
```

默认选中 Kokoro 流式。修改配置、导入预设、切换默认模型和重建服务都需要明确同意。直接回车或单独使用 `--yes` 只下载适配器。

- `--dry-run` 只预览，`--adapters-only` 只安装适配器。
- `--patch-compose` 添加挂载，`--restart` 只重建当前项目的 server 并检查适配器和连接。
- 本地配置用 `--write-config`；智控台用 `--import-manager`，只有另加 `--set-default` 才切换智控台默认 TTS。已有的同名条目保留原内容。
- 脚本在修改 YAML 前备份到同目录的 `*.angevoice.*.bak`。备份可能含密钥，请妥善保管。遇到重复键时先手动合并，不要把示例直接追加到文件末尾。

指定 MOSS 克隆流式：

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/angevox/AngeVoice/main/xiaozhi/scripts/install-xiaozhi-adapter.sh) \
  --mode moss-clone-stream \
  --prompt-audio ./reference.wav
```

指定 ZipVoice 克隆流式：

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/angevox/AngeVoice/main/xiaozhi/scripts/install-xiaozhi-adapter.sh) \
  --mode zipvoice-stream \
  --prompt-audio ./reference.wav \
  --prompt-text "参考音频实际朗读文本"
```

指定小智目录和 AngeVoice 地址：

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/angevox/AngeVoice/main/xiaozhi/scripts/install-xiaozhi-adapter.sh) \
  --xiaozhi-dir /root/xiaozhi-server \
  --angevoice-url http://192.168.1.10:8101 \
  --angevoice-ws ws://192.168.1.10:8101/ws/v1/tts \
  --mode kokoro-stream
```

按你的选择，脚本可以做这些事：

1. 下载 `angevoice.py`、`angevoice_stream.py`、`angevoice_clone.py` 到 `xiaozhi-server/angevoice-adapter/`。
2. 自动识别并修改小智 compose 文件，把适配器挂载到小智容器内的 `core/providers/tts/`。
3. 添加 `host.docker.internal:host-gateway`，方便小智容器访问宿主机 AngeVoice。
4. 创建 `data/angevoice_prompts/`，用于放 MOSS/ZipVoice 克隆参考音频。
5. 可选写入 `data/.config.yaml` 示例配置。
6. 可选导入智控台数据库预设；检测 `manager-api` 时不写入本地 TTS 配置。
7. 仅重建 `xiaozhi-esp32-server` 容器，使新增挂载生效，并尝试导入适配器。

## 方式二：手动安装

### 1. 复制适配器

在小智目录创建：

```bash
mkdir -p angevoice-adapter data/angevoice_prompts
```

把下面三个文件复制进去：

```text
xiaozhi/adapters/angevoice.py
xiaozhi/adapters/angevoice_stream.py
xiaozhi/adapters/angevoice_clone.py
```

### 2. 修改小智 compose 文件

根据你的实际文件名修改 `docker-compose_all.yml`、`docker-compose.yml` 或 `compose.yml`，给 `xiaozhi-esp32-server` 服务增加挂载，参考：

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"

volumes:
  - ./angevoice-adapter/angevoice.py:/opt/xiaozhi-esp32-server/core/providers/tts/angevoice.py:ro
  - ./angevoice-adapter/angevoice_stream.py:/opt/xiaozhi-esp32-server/core/providers/tts/angevoice_stream.py:ro
  - ./angevoice-adapter/angevoice_clone.py:/opt/xiaozhi-esp32-server/core/providers/tts/angevoice_clone.py:ro
  - ./data/angevoice_prompts:/opt/xiaozhi-esp32-server/data/angevoice_prompts:ro
```

也可以看：`xiaozhi/examples/docker-compose.patch.example.yml`。

### 3. 重建小智 server 使挂载生效

```bash
# 按你的实际 compose 文件名执行，例如 docker-compose.yml：
docker compose -f docker-compose.yml up -d --no-deps --force-recreate xiaozhi-esp32-server
```

### 4. 测试适配器导入

```bash
docker exec -i xiaozhi-esp32-server python - <<'PY'
from core.providers.tts import angevoice, angevoice_stream, angevoice_clone
print('AngeVoice adapters import OK')
PY
```

## 推荐模式

### 第一层：OpenAI 非流式，最快成功

适合先跑通：

```yaml
selected_module:
  TTS: AngeVoiceKokoro

TTS:
  AngeVoiceKokoro:
    type: angevoice
    api_url: http://host.docker.internal:8101
    api_key: ""
    model: kokoro
    voice: zm_010
    response_format: wav
    speed: 1.0
    output_dir: tmp/
    tts_timeout: 120
```

### 第二层：WebSocket 流式，体验提升

推荐日常对话：

```yaml
selected_module:
  TTS: AngeVoiceKokoroStream

TTS:
  AngeVoiceKokoroStream:
    type: angevoice_stream
    api_url: ws://host.docker.internal:8101/ws/v1/tts
    http_url: http://host.docker.internal:8101
    api_key: ""
    model: kokoro
    voice: zm_010
    format: pcm_s16le
    speed: 1.0
    output_dir: tmp/
    tts_timeout: 180
```

### 第三层：MOSS 克隆，高级玩法

使用 MOSS 或 MOSS 克隆前，请先确认 AngeVoice 侧已启用 MOSS，例如 `ANGEVOICE_ENABLED_MODELS` 中包含 `moss`。如果 AngeVoice 只启用了 `kokoro`，小智里选择 MOSS 会请求失败。

先准备一段参考音频：

```text
xiaozhi-server/data/angevoice_prompts/reference.wav
```

容器内路径固定是：

```text
/opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
```

配置：

```yaml
selected_module:
  TTS: AngeVoiceMossCloneStream

TTS:
  AngeVoiceMossCloneStream:
    type: angevoice_stream
    api_url: ws://host.docker.internal:8101/ws/v1/tts
    http_url: http://host.docker.internal:8101
    api_key: ""
    model: moss
    voice: Junhao
    format: pcm_s16le
    prompt_audio_path: /opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
    prompt_audio_filename: reference.wav
    output_dir: tmp/
    tts_timeout: 300
```

### 第四层：ZipVoice 克隆，参考文本驱动克隆

使用 ZipVoice 前，请先确认 AngeVoice 侧已启用 ZipVoice，例如 `ANGEVOICE_ENABLED_MODELS` 中包含 `zipvoice`。临时克隆和已保存音色请选择一种：

- 临时克隆：`voice: ""`，填写参考音频和录音中实际念的文字。
- 已保存音色：把 `voice` 填成实际音色 ID，例如 `profile:zipvoice:voice_001`；删除 `prompt_audio_path`、`prompt_audio_filename` 和 `prompt_text`。不要同时传音色 ID 和录音。

临时克隆示例：

```yaml
selected_module:
  TTS: AngeVoiceZipVoiceCloneStream

TTS:
  AngeVoiceZipVoiceCloneStream:
    type: angevoice_stream
    api_url: ws://host.docker.internal:8101/ws/v1/tts
    http_url: http://host.docker.internal:8101
    api_key: ""
    model: zipvoice
    voice: ""
    format: pcm_s16le
    prompt_audio_path: /opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
    prompt_audio_filename: reference.wav
    prompt_text: 请改成参考音频实际朗读文本。
    output_dir: tmp/
    tts_timeout: 360
```

也可以使用非流式 `AngeVoiceZipVoiceClone`，示例见 `xiaozhi/examples/config-zipvoice-clone.yaml`。`prompt_text` 不能保留占位文本，否则音色相似度和稳定性会明显下降。

## 如何更换克隆声音

只需要替换宿主机上的参考音频：

```text
xiaozhi-server/data/angevoice_prompts/reference.wav
```

建议：

- 清晰单人声音，时长按目标模型的参考要求选择。
- 尽量没有背景音乐和噪声。
- 使用真实 WAV 文件，不将 MP3 直接改扩展名。MOSS 参考遵循裁剪上限，ZipVoice 推荐少于 3 秒、最长允许 15 秒。
- 替换后无需重新安装适配器，下一次 TTS 请求会使用新音频。
- ZipVoice 还要同步修改 `prompt_text`，让它和参考音频实际朗读文本一致。

可以把多段参考录音按音色分别命名。

```text
data/angevoice_prompts/
├─ reference.wav
├─ girl.wav
├─ boy.wav
└─ narrator.wav
```

然后在智控台或 `.config.yaml` 中把 `prompt_audio_path` 改成对应容器内路径，例如：

```text
/opt/xiaozhi-esp32-server/data/angevoice_prompts/girl.wav
```

## 智控台用户注意

如果你安装的是带智控台的小智全模块，页面里的模型配置可能会覆盖 `data/.config.yaml`。

请到：

```text
智控台 → 语音合成 → 新增 / 创建副本
```

然后参考：

```text
xiaozhi/manager/presets.yaml
```

安装脚本可导入数据库预设；手动配置时复制对应预设并补全 API key 和参考文本。检测到 `manager-api` 的部署不要再混写本地 `selected_module/TTS`。持久化细节见 [智控台指南](MANAGER_PRESETS.md)。

我们只提供预设配置，不修改小智前端源码，避免侵入小智项目。

## 常见问题

更多排障见 [小智排障](TROUBLESHOOTING.md)。
