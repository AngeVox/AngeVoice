# AngeVoice 安全说明 / Security Notes

AngeVoice 默认面向本地、内网或可信环境部署。若要公网暴露，请先完成管理员改密、API Key 配置、受信反向代理与日志脱敏。接口位置见 [API 参考](API_REFERENCE.md)。

## 首次进入与管理员凭据

为避免用户首次拉取镜像后无法进入控制台或取得 API Key，Docker 部署保留开箱首次登录：

```text
用户名：admin
密码：admin123
```

管理后台会在默认凭据仍有效时显示显著风险提示。**公网暴露前必须修改**；管理页支持中文管理员用户名。修改完成后，应用只将 PBKDF2-HMAC-SHA256 哈希凭据写入：

```text
/app/credentials/admin-credentials.json
```

磁盘不会写入修改后的明文密码。`credentials/` 必须作为持久化卷随重启、镜像更新和 profile 切换保留。

管理页面、`/admin/api/*` 及旧管理入口只接受管理员 Basic Auth；普通 API Bearer key 和 Studio 的 API 会话 Cookie 不提供管理员权限。资源释放 `POST /v1/diagnostics/resources/release` 及旧别名 `POST /v1/admin/cache/clear` 也要求 Basic。未配置 API key 不会关闭管理员认证；禁用管理后台时相关接口返回 404。

Docker 用户如果要在首次启动前设置自定义管理员凭据，请在安装根目录创建本地覆盖文件。已有该文件时直接编辑，避免覆盖原来的设置。

```bash
(umask 077; cp -n docker/angevoice.local.env.example docker/angevoice.local.env)
```

在本机文件中填写管理员用户名和强密码。初始密码会以明文保存在此文件中，请限制读取权限。通过后台改密并确认能用新密码登录后，可以删除文件中的初始密码行。请妥善保管[本地设置和备份](DEPLOYMENT_PROFILES.md#持久化目录)，不要提交到公开仓库。

## API Key

推荐 Docker 配置：

```bash
KOKORO_API_KEY=auto
ANGEVOICE_API_KEY_FILE=/app/credentials/.angevoice-api-key
```

首次启动会生成随机 API Key。登录管理后台后可查看或更换。在 GitHub 报告问题或分享日志和截图前，请遮住密钥。

## 浏览器会话与来源

Studio 通过签名的 HttpOnly、SameSite=Lax Cookie 记住 API Key 访问，HTTPS 下使用 Secure。JavaScript 不持久化原始 key；轮换 key 后旧会话失效。浏览器自动 Cookie/Basic 写请求以及 Cookie WebSocket 校验 Origin，并兼顾 Referer/Fetch Metadata。同源请求可用。反代外部来源通过后台「访问与安全 → 网页访问」的「允许的外部访问地址」配置，也可设置 `KOKORO_BROWSER_ALLOWED_ORIGINS`。多个准确的 `scheme://host[:port]` 用英文逗号分隔，不含路径、凭据或通配符。保存后单进程立即生效并持久化；多进程部署需重启全部 worker 同步配置。显式设置后独立于 CORS；留空时兼容原精确 CORS 来源。遇到 `browser_origin_forbidden` 时先核对浏览器来源和反代设置。

普通业务 API 的有效显式 Bearer/token 客户端保持兼容，管理 API 仍使用 Basic。无浏览器线索的旧客户端仍可调用，因此来源检查不是身份验证的替代品，也不能阻止持有凭据的客户端。生产反向代理的受信范围、外部协议和 Host 必须配置正确，不应无条件信任转发头。

## 依赖与运行环境

版本固定不能保证没有漏洞。CPU/标准 GPU 与 legacy GPU 的工具链、已知告警及实测限制见 [依赖安全基线](DEPENDENCY_SECURITY.md)。模型目录与运行代码必须由可信管理员维护，不能接收任意来源的 checkpoint。容器共享宿主机内核；主机安全更新应独立维护。

## 持久化目录

CPU、标准 GPU 与 Legacy GPU 兼容画像统一保留：

```text
/app/credentials  管理员哈希凭据和 API Key
/app/config       后台 runtime-config
/app/models       模型资产与下载缓存
/app/prompts      Voice Profiles 和参考 WAV
/app/outputs      输出音频
/app/logs         日志/诊断资料
```

## 安全地分享诊断信息

共享诊断资料或提交问题报告前，检查整个目录和归档中的敏感信息；未经脱敏的配置、日志和截图不得公开。至少不得包含：

```text
管理员明文密码
完整 API Key / Token
Authorization: Basic ...
Authorization: Bearer ...
本地 docker/angevoice.local.env
```

## 上传与模型资产

- Voice Profile / 浏览器录音仅保存用户提供的参考 WAV 与文本；公网部署应限制访问者。
- Kokoro `.pt` 音色上传仅允许完全可信来源；不可信 PyTorch 权重可能存在代码执行风险。
- 模型资产修复/下载接口必须受管理鉴权保护，下载源应由管理员选择并在诊断中可见。旧版 ZipVoice 资产状态和修复路径仍可使用，但也需要管理员登录，普通 API Key 不适用。

## 更新提示

管理后台提供轻量版本检查与发布说明链接，只用于提示新版本；本版不做自动拉取镜像或自动升级。升级仍应先阅读发布说明、备份持久目录并在版本化镜像或测试部署中验证。

## HTTP 输入与上传预算

`/api/tts` 和 `/v1/audio/speech` 要求 `Content-Length`；批量接口 `/v1/audio/batch` 不要求，可分块发送。三个接口的请求体都受 `KOKORO_TTS_REQUEST_MAX_BYTES` 限制（默认 2 MiB），声明或实际接收的字节数超限都会返回 413。启用 API key 时，批量接口会先验证密钥，再读取请求体。参考音频保存/试听和管理员音色上传按各自文件上限另加 64 KiB 表单开销限制总请求体，文件本身的上限不变。参考音频接口未提供长度时仍可按流计数接收。

管理员音色上传先检查 Basic 身份与功能开关，再开始读取表单。已创建的上传文件在正常完成、业务校验失败和字节超限时关闭；上传 `.pt` 的可信权重要求不因这一限制而改变。模型加载/切换的未预期错误使用固定响应，首方日志只记录操作名及异常类型。

这些限制不替代反向代理的总请求大小、读取超时和 Host 校验，也不覆盖所有第三方解码器的资源消耗。公网部署须同时配置上游限制与认证，不能将文件扩展名或一次安全扫描当作内容安全保证。


## 默认入口保护与 WebSocket 边界

正式 Docker/fnOS 模板默认启用以下基础保护：

```env
KOKORO_RATE_LIMIT_QPS=10
KOKORO_RATE_LIMIT_BURST=20
KOKORO_MAX_QUEUE_LENGTH=50
KOKORO_WS_MAX_CONNECTIONS=16
KOKORO_WS_MAX_MESSAGE_BYTES=33554432
```

- HTTP 令牌桶按 API Key 或客户端地址限制请求速率；只有在可信内网或上游反向代理已负责限流时才建议将其设为 `0`。
- WebSocket 同时会话数量默认受限，防止大量空闲连接耗尽应用资源。
- WebSocket 单条 JSON 消息限制为 32 MiB，以容纳最大 20 MiB 参考音频的 base64 首包，同时阻止异常大消息。
- `KOKORO_API_KEY` 显式留空仍是未配置持久密钥时的源码开发/可信内网兼容模式；服务绑定非回环地址时会输出警告，公网部署不得依赖该模式。持久密钥不可用时，受保护接口不会回退到匿名访问或旧启动密钥。请恢复凭据目录或在管理后台轮换密钥。
