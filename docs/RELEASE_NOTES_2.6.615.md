# AngeVoice v2.6.615 Release Notes

## 中文

AngeVoice 2.6.615 更新了参考录音清理、日志和依赖安全。现有合成 API、WebSocket 请求格式和模型可继续使用。

### 安全更新

- AngeVoice 只清理由应用生成、位于指定目录的参考录音临时文件。
- 限流日志不再记录 API Key、Bearer Token 或 token 片段。
- Studio 默认只在当前页面会话中保存 API Key，刷新后需要重新输入。

### 依赖与安装

- `sentencepiece` 更新到 `>=0.2.1`。
- `modelscope` 更新到 `>=1.27.0`。
- `transformers` 使用 4.53 稳定线，避免引入 5.x 预发布版本风险。
- 修正 ZipVoice 可编辑安装中的 `piper_phonemize` 解析路径，降低普通开发安装失败概率。

### Docker / fnOS

- Docker 与 fnOS 模板统一使用带 `v` 前缀的版本镜像标签，例如 `maxblack777/angevoice-gpu:v2.6.615`。

### 兼容性

- 支持 Python 3.10 到 3.12。
- Python 3.13 暂不支持，原因是上游 Kokoro / Misaki 依赖尚未完成兼容。

## English

AngeVoice 2.6.615 improves temporary audio cleanup, logging, and dependency security. Existing synthesis API calls, WebSocket messages, and models remain compatible.

### Security

- Prompt-audio temporary cleanup now validates the safe root and only removes valid AngeVoice-generated temporary files.
- Rate-limit logs no longer include API keys, Bearer tokens, or token fragments.
- Studio keeps the API key in the current page session by default; refresh requires re-entry.

### Dependencies and Installation

- `sentencepiece` is updated to `>=0.2.1`.
- `modelscope` is updated to `>=1.27.0`.
- `transformers` uses the 4.53 stable line instead of a 5.x pre-release build.
- ZipVoice editable installs now resolve `piper_phonemize` through pinned wheel references for supported platforms.

### Docker / fnOS

- Docker and fnOS templates now use `v`-prefixed versioned image tags, such as `maxblack777/angevoice-gpu:v2.6.615`.

### Compatibility

- Supported Python versions: 3.10 to 3.12.
- Python 3.13 is not supported yet because upstream Kokoro / Misaki dependencies are not compatible.
