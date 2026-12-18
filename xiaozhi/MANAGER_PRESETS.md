# 在小智智控台添加 AngeVoice

如果小智在 `data/.config.yaml` 中配置了 `manager-api.url`，请在智控台选择语音模型。不要再向本地配置写入 `selected_module` 和 `TTS`，否则两套配置可能冲突。还没装适配器时，先看[快速指南](QUICKSTART.md)。

## 先选安装方式

- **已有 AngeVoice 接口**：在「模型配置 → 语音合成」新增或复制一个条目，参考 [presets.yaml](manager/presets.yaml)。填好实际地址和访问密钥，给一台设备选用即可。
- **没有 AngeVoice 接口**：使用[安装脚本](README.md)时，同意「补充缺少的 AngeVoice 预设」。脚本只添加缺少的接口和模型，保留原有地址、密钥、音色、启用状态和默认 TTS。

**只有再同意切换默认 TTS，才会改变其他使用默认模型的设备。** 如果只是想试用，保留原来的默认模型。重装不会用新参数覆盖已有配置；要改密钥、录音原文等，请在智控台编辑已有条目。

## 安装时怎样选

1. 确认你有 Docker 权限，进入启动这套小智时用的目录。如果有多份 Compose 文件，指定实际使用的文件名，例如 `--compose-file docker-compose_all.yml`。启动时如果用过 `-p`，请先设置相同的 `COMPOSE_PROJECT_NAME`。
2. 第一次安装时，同意添加挂载并重建小智 server。设备会短暂断开。脚本只重建当前项目的 `xiaozhi-esp32-server`，不会删除或重建 MySQL、Redis。只执行 `docker restart` 不能加载新增挂载。
3. 同意导入预设。非交互运行需要显式传 `--import-manager`；切换默认模型还要加 `--set-default`。`--yes` 只是关闭提问，不会自动同意这些操作。
4. 重新打开「模型配置 → 语音合成」，检查设备选中的模型、地址及访问密钥。先选 Kokoro，让小智说一句话。脚本检查通过不代表已经合成或播放过语音。

脚本会补充 3 种接口（`angevoice`、`angevoice_stream`、`angevoice_clone`）和 8 个预设：Kokoro、MOSS 预置、MOSS 克隆、ZipVoice 克隆各有流式和非流式。CosyVoice 3 和 Ming-Omni 请在 AngeVoice 工作台或通过 [API](../docs/API_REFERENCE.md) 使用。

## 配置 ZipVoice

- 临时克隆：将 `voice` 留空。把 `prompt_audio_path` 填为容器内路径，例如 `/opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav`。`prompt_text` 填录音里实际念的文字。
- 已存音色：只填 `voice`，例如 `profile:zipvoice:voice_001`。删除参考音频路径、文件名和参考文本。

导入其他模型时一并添加的克隆预设，还需要你补齐录音或选择已存音色，才能使用。

## 导入没有成功怎么办

- **找不到唯一的项目或服务**：核对 Compose 文件、项目名和服务状态。脚本要求当前项目中有正在运行的 `xiaozhi-esp32-server` 和 `xiaozhi-esp32-server-db`，不会按相似名称连接其他数据库。外部数据库、自定义服务名或多文件部署，请在智控台手动设置。
- **没有确认提交**：先刷新智控台，核对现有条目和默认模型。检查数据库容器内是否设置了 `MYSQL_DATABASE` 和 `MYSQL_ROOT_PASSWORD`。脚本不会尝试默认密码，也不保存含密钥的 SQL 文件。
- **提示已回滚**：核对 `ai_model_provider` 和 `ai_model_config` 是否为 InnoDB 表，检查同名预设是否属于其他模型、目标模型是否被禁用。回滚只影响这次数据库导入。此前保存的适配器、Compose 改动和重建操作仍然生效。

更多问题见[小智排障](TROUBLESHOOTING.md)。
