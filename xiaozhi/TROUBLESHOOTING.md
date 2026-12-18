# 小智接入 AngeVoice 常见问题

## 1. 小智容器访问不到 AngeVoice

请把 `8101` 换成实际安装端口。先在 AngeVoice 宿主机测试：

```bash
curl http://127.0.0.1:8101/health
```

在小智容器里测试：

```bash
docker exec -it xiaozhi-esp32-server curl -fsS http://host.docker.internal:8101/health
```

如果失败，检查 `docker-compose_all.yml` 是否有：

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

如果还是失败，改成局域网 IP：

```yaml
api_url: ws://192.168.1.10:8101/ws/v1/tts
http_url: http://192.168.1.10:8101
```

## 2. 适配器导入失败

执行：

```bash
docker exec -i xiaozhi-esp32-server python - <<'PY'
from core.providers.tts import angevoice, angevoice_stream, angevoice_clone
print('OK')
PY
```

失败时检查挂载：

```bash
docker exec -it xiaozhi-esp32-server ls -lah /opt/xiaozhi-esp32-server/core/providers/tts/angevoice*.py
```

## 3. 智控台改了配置但没生效

使用智控台时，设备可能读取智控台中保存的语音配置。请检查以下位置。

```text
语音合成 → 新增 / 创建副本
```

按 `xiaozhi/manager/presets.yaml` 填。

## 4. MOSS 克隆没有变成新声音

在 AngeVoice 管理后台或通过 `GET /v1/models` 检查是否已启用 `moss`。CPU、标准 GPU 和 Legacy GPU 都用这个模型 ID。Docker 和飞牛默认开放五个模型；如果自行限制过 `ANGEVOICE_ENABLED_MODELS`，请在原列表中补上 `moss`，不要删掉其他要用的模型。

确认参考音频路径：

宿主机：

```text
xiaozhi-server/data/angevoice_prompts/reference.wav
```

容器内：

```text
/opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
```

检查容器内是否能看到：

```bash
docker exec -it xiaozhi-esp32-server ls -lah /opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
```

替换参考音频后，不需要重新安装适配器。下一次请求会读取新的文件。

## 5. 没声音或播放异常

优先使用：

```yaml
format: pcm_s16le
```

并确认 AngeVoice WebSocket 返回的是 PCM 流式音频。MOSS 首次加载可能比较慢，第一次请求要等模型载入。

## 6. ZipVoice 克隆失败或不像参考音色

先在 AngeVoice 侧确认已启用 `zipvoice`，并在工作台用同一份录音和原文试一次。

临时克隆时，把音色字段留空，并填写录音和原文：

```yaml
model: zipvoice
voice: ""
prompt_audio_path: /opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
prompt_text: 参考音频实际朗读文本
```

使用已保存音色时，只填 `voice`（例如 `profile:zipvoice:voice_001`），删除 `prompt_audio_path`、`prompt_audio_filename` 和 `prompt_text`。

临时克隆时，如果 `prompt_text` 还是占位文本，或者和参考音频不一致，合成会变慢、音色相似度下降，甚至报参数错误。ZipVoice 官方建议参考音频少于 3 秒，AngeVoice 最长允许 15 秒。

## 7. 401 Unauthorized

在 AngeVoice「管理后台 → 访问与安全 → 登录与密钥」查看实际访问密钥。`KOKORO_API_KEY=auto` 表示自动生成，不要把 `auto` 当作密钥填到小智中：

```yaml
api_key: "你的 KOKORO_API_KEY"
```

## 8. MOSS 或 ZipVoice 很慢

只使用 CPU 或使用低配 NAS 时， MOSS 克隆、ZipVoice 克隆可能很慢。建议先用 Kokoro 流式跑通，再启用克隆模型。
