# 运行 AngeVoice 测试

可以先在没有模型权重的环境运行代码测试。需要检查显卡、输出音频或音质时，请使用实际安装的模型。

## 可复现环境

支持 Python 3.11–3.13；完整套件还需要 Node.js、Git，音频/发行环境需要 FFmpeg。以 Python 3.12 / PowerShell 为例：

```powershell
uv venv .venv --python 3.12
uv pip sync requirements/test.lock --python .venv\Scripts\python.exe
uv pip install -r requirements/test-torch-cpu.lock --python .venv\Scripts\python.exe
uv pip check --python .venv\Scripts\python.exe
uv pip install -e . --no-deps --python .venv\Scripts\python.exe
.venv\Scripts\python.exe -m pytest -q tests/quality
.venv\Scripts\python.exe -m pytest -q --ignore=tests/quality --cov=kokoro_tts --cov-report=term-missing --cov-fail-under=70
```

Linux 将虚拟环境路径换成 `.venv/bin/python`。Windows 的 pytest 路径通配符需先由 PowerShell 展开；临时目录不可写时为 `TEMP`/`TMP` 指定独立可写目录。

两份锁按上述顺序安装，避免 Torch 专用索引覆盖轻量包索引。这里 `pip check` 在无依赖安装项目之前执行，只验证锁定测试依赖，不能证明完整模型依赖齐全。模型环境须按 Dockerfile 安装并单独执行 `pip check` 与真实导入。运行历史 blob 合同时必须保留 Git 元数据及其换行规则。

更新测试输入后重新生成锁，并检查 Python 最低/最高版本：

```bash
uv pip compile requirements/test.in --universal --python-version 3.11 --generate-hashes --output-file requirements/test.lock
uv pip compile requirements/test-torch-cpu.in --universal --python-version 3.11 --generate-hashes --emit-index-url --output-file requirements/test-torch-cpu.lock
```

## 测试层与入口

| 层 | 位置 / marker | 用途 |
| --- | --- | --- |
| Quality | `tests/quality/` / `quality` | 代码复杂度、模块依赖、翻译和依赖锁 |
| Contract | `tests/contracts/` / `contract` | 配置优先级、公共接口、适配器、错误和模型状态 |
| Unit | 其他离线测试 | 纯逻辑与单模块行为 |
| Integration | `integration` | FastAPI、线程、真实 spawn 和包构建；可使用轻量 runtime 替身 |
| Model smoke | `model_smoke`、`scripts/e2e_loop_test.sh` | 真实权重、Provider、输出音频与部署硬件；按环境运行 |

添加测试时，优先在下表对应的文件中补充用例。可从请求与响应、配置优先级、错误、取消和资源清理等可观察行为编写断言。部分文件名含有最初添加测试时的版本号。

| 领域 | 主要测试（路径均相对仓库根） |
| --- | --- |
| 文本准备与进程传播 | `tests/contracts/test_text_preparation_boundary_contract.py`、`tests/test_text_preparation_process_integration.py`、`tests/test_text_frontend_recovery_tn.py` |
| Manager / Adapter / shutdown | `tests/contracts/test_engine_adapter_conformance_contract.py`、`tests/contracts/test_engine_manager_concrete_dependency_contract.py`、`tests/contracts/test_shutdown_lifecycle_contract.py`、`tests/test_runtime_resilience_and_admin.py` |
| Worker 构造、错误与关闭 | `tests/contracts/test_engine_worker_spec_contract.py`、`tests/contracts/test_engine_error_worker_failure_envelope_contract.py`、`tests/contracts/test_worker_load_failure_lifecycle_contract.py`、`tests/test_worker_shutdown_process_integration.py` |
| 配置优先级与跨进程保存 | `tests/contracts/test_config_env_contract.py`、`tests/contracts/test_ttsconfig_facade_contract.py`、`tests/test_runtime_config_process_integration.py` |
| 模型来源与完整性 | `tests/test_model_source_probe.py`、`tests/contracts/test_model_source_executor_fallback_contract.py`、`tests/contracts/test_model_source_revision_credential_offline_contract.py`、`tests/test_kokoro_managed_asset_integrity.py` |
| WS / 取消 / 迭代器 | `tests/test_ws_cancel_characterization_2615.py`、`tests/contracts/test_request_cancellation_resource_ownership_contract.py`、`tests/contracts/test_stream_event_error_transport_contract.py` |
| Kokoro / MOSS / ZipVoice | `tests/test_engine_lazy_english_g2p.py`、`tests/test_moss_characterization_2615.py`、`tests/test_zipvoice_cpu_runtime.py`、`tests/test_zipvoice_gpu_provider.py`、`tests/test_zipvoice_asset_process_integration.py` |
| CosyVoice 3 / Ming-Omni | `tests/contracts/test_cosyvoice3_contract.py`、`tests/contracts/test_ming_omni_fallback_contract.py`、`tests/contracts/test_native_weight_preparation.py`、`tests/test_native_runtime_stage.py` |
| 认证、来源与速率 | `tests/test_security_auth.py`、`tests/test_security_hardening.py`、`tests/test_rate_limit_static_assets.py` |
| UI、i18n 与静态资源 | `tests/quality/test_i18n_contract.py`、`tests/test_i18n_runtime.py`、`tests/test_static_asset_manifest.py`、`tests/test_studio_recording.py`、`tests/test_studio_reference_audio_preview.py` |
| CPU 使用目标与容器配额 | `tests/test_cpu_budget.py`、`tests/test_deployment_cpu_limits.py`、`tests/test_fnos_hooks.py` |
| 发行、文档和 fnOS | `tests/test_public_repository_cleanliness.py`、`tests/test_release_closeout_2615.py`、`tests/test_product_features_packaging.py`、`tests/test_admin_assets_fnos.py` |

## 棘轮与变更验证

- CI 的全量代码覆盖率要求为 **70%**。新增或修复的行为仍需有相应测试。
- `tests/quality/test_architecture_ratchets.py` 通过 AST 检查函数复杂度，一般上限为 **15**。已有例外记录各自的上限。局部函数独立计算，同名函数取最高值。
- 模块加载不得形成循环；worker 基础设施不得导入具体模型。扫描不证明运行时所有动态调用都无循环。
- `tests/quality/studio_copy_debt.json` 当前为空；i18n 扫描拒绝新的未登记固定文案和动态 key，不能扩大 allowlist 消除失败。
- 先执行变更相关合同、security、quality；生产改动完成后执行完整覆盖率与必要的 Python 3.11/3.12/3.13 验证。纯文档更新不重复模型推理或全量产品测试。

测试失败、runner 故障和缺少环境分别记录。日志、coverage、补丁及临时构建材料放仓库外；保留可重跑的命令，不能删除失败断言或提高门槛取得通过。

## 并发与模型边界

线程/进程测试使用 Event、锁和有限等待，结束时显式关闭迭代器、timer、executor 和子进程。消费者收到 done 或 cancelled 不证明原生任务已退出；卸载必须验证实际资源所有者完成退出。替身覆盖故障传播与清理，硬件行为单独验证。

文本合同须在装有真实 WeText 的模型环境复跑；缺失后端场景显式模拟缺失。中文 legacy 黄金输出不代表 WeText 的自动语言规则，纯数字可能走英文。

wheel/sdist 验证许可、递归资源、隔离导入及 CLI；FPK 需要 Bash/GNU tar，Windows 缺少工具时跳过的项目需在 Linux 上补测。新增静态模块必须进入 wheel，不能只在源码目录运行成功。

## 浏览器与真实模型

Docker CI 使用 `SMOKE_MODE=quality bash scripts/smoke_test.sh`。通过服务就绪、认证与非法输入检查后，CPU 容器用 Kokoro 的 `zm_010` 合成两段固定中文，首次运行需要下载模型。容器发布前会在同一提交上运行 Python 测试和这项合成检查。模型下载失败也会阻止发布，请先检查下载源和网络。

检查要求 WAV 为 24 kHz 单声道 PCM16。短句应为 1.2–8 秒，长句应为 5–25 秒且至少为短句的 1.8 倍。按 20 毫秒窗口统计，至少 25% 的窗口应有明显信号，连续静音不超过 1.5 秒，接近满幅的样本不超过 1%。这些范围仅适用于固定测试语料，无法判断多音字、漏读或音色相似度。

只检查接口且不加载模型时使用 `SMOKE_MODE=api`。通过环境变量 `API_KEY` 提供凭据，避免将密钥写入仓库或日志。

### 检查指定模型的真实合成音频

在独立的测试服务上关闭合成缓存（`KOKORO_CACHE_ENABLED=false`），开启统计（`KOKORO_METRICS_ENABLED=true`）。预置权重和经授权的共用音色（带准确原文，建议 3–8 秒），通过环境变量传入 `API_KEY`。把 `qa-shared` 换成共用音色 ID；每次使用新目录：

```bash
BASE_URL=http://127.0.0.1:8101 OUT_DIR=../speech-gate-01 \
SHARED_SMOKE_VOICE=qa-shared python3 scripts/speech_matrix.py \
  --gate --models kokoro,moss,zipvoice,cosyvoice3,ming-omni --stream
```

- 每个指定模型走 `/v1/audio/speech` 合成上述短句、长句。Kokoro 用 `zm_010`，其余走同一份共用音色克隆，Ming 用语音模式。五模型发布须显式列全；只跑子集不能代替全量。无法确认缓存关闭、请求失败或目标不可用都不能通过。Docker CI 仍会单独检查 Kokoro。
- `--stream` 另用 `/ws/v1/tts` 合成短句，需要项目的 `websockets` 依赖。核对数据帧序号、元数据、字节对齐和完成帧计数，拼成 WAV 后同样检测。去掉它只检查整段合成。服务允许的分句回退保留；记录声明模式、起始帧报告的实际模式（未报则为 null）及回退，不以分块数量推断原生流式。
- WAV 要求 PCM16：MOSS 48 kHz 双声道，Ming 44.1 kHz 单声道，其他目标 24 kHz 单声道。复用上述时长、比例、活动度、连续静音和削波阈值，逐声道检查，尾部连续静音另限 1 秒。任一项失败退出非零；查看 `gate.json` 的 `passed`、`models`、`stream` 及逐条 `metrics.jsonl`。五模型离线加流式应有 15 条。请保管好输出 WAV，不要公开测试音色。
- 这只检查音频信号和传输完整性，不证明每个字都读对、音色一致或播放无卡顿。发布前仍要试听、检查实际推理设备、验证取消后重试，并单独验收音乐、音效和背景混合。

### 长文、工作台和资源限制测试

- `short` 是短句，`long` 只有两句，`ws` 是短句流式。五模型共 15 条，**不含千字长文**。另用千字级样本，记录正文哈希、分段数、首包与总耗时、实际设备、内存峰值及是否发生 OOM。核对开头、中段与尾句，分别记录音频检测、转写比对和人工听感。长文测试在不承担关键服务的隔离主机上做。
- 在桌面和手机宽度下分别用中英文检查：切换五个模型，保存并选择共用音色，取消后重试，试听和下载。确认失败的请求不覆盖上一次完整音频；合成过程中切换语言，检查按钮、错误提示和当前选择。
- 在管理后台设置非零 CPU 目标，核对保存后、重启前后的数值；模拟一次保存失败，修正并再次保存，刷新后核对结果。再改成 0 并重启，确认外部配额不变。重新部署不同容器上限后再核对实际配额。等待空闲卸载，再发起一次请求，确认能恢复输出。详见[资源限制](MODEL_RUNTIME.md#cpu-与空闲回收)。

### 四模型试听对比

这项人工试听只对比 Kokoro、MOSS、ZipVoice 和 CosyVoice 3，不包括 Ming-Omni，不能代替五个模型的完整测试。在独立测试服务上启用这四个模型，关闭合成缓存。为 ZipVoice 和 CosyVoice 3 分别保存有权使用的参考录音，建议使用同一份录音和对应文本。设置好 `API_KEY` 后运行以下命令，将两个示例音色 ID 换成已保存的 ID。

```bash
BASE_URL=http://127.0.0.1:8101 OUT_DIR=./speech-run-01 \
ZIPVOICE_SMOKE_VOICE=zip-test COSYVOICE3_SMOKE_VOICE=cosy-test \
python3 scripts/speech_matrix.py
```

每次指定新的输出目录。脚本依次为每个模型合成问候语、短句、长句、年份与多音字、中英混读，共 20 段。Kokoro 使用 `zm_010`，MOSS 使用 `Junhao`。脚本只在手动运行时生成 WAV 和 `metrics.jsonl`，请妥善保管音频。

按 `corpus`、`model`、`case` 对照两次报告。比较时保持模型权重、参考音色和硬件一致，核对 `provider` 和 `fallback`。首次请求耗时可能包括加载模型。SHA-256 用于核对文件完整性。

请求失败、音频损坏或任一声道没有有效信号时，脚本记录错误并继续，最后以非零状态退出。`review` 标记建议复听的片段，包括“你好。”超过 3 秒、活动窗口低于 25%、连续静音超过 1.5 秒或接近满幅的样本超过 1%。这些提示不阻止发布。请听辨“二零二六年”“银行行长”“重庆”“时长”，并检查长句结尾是否完整。

已有权重的 Kokoro 服务可运行 `API_KEY="$API_KEY" bash scripts/smoke_test.sh`；默认合成模式检查 HTTP 状态、可解析且完整的 WAV、PCM、长文本与并发请求。JSON 错误响应即使保存为音频扩展名也不能通过。`BASE_URL`、`VOICE` 和 `OUT_DIR` 可指定服务、音色和输出目录。

Playwright 不进入默认 CI。UI 改动需要验证 Studio/Admin/API Docs 的中英切换、语言持久化、刷新恢复、动态 Toast/状态与用户输入保持；静态资源需检查 import map、内容哈希、200、无 404 和 console/page error。涉及认证需测试刷新后的 HttpOnly Cookie、同源及同站不同源请求，而非只看登录页面。

已有真实模型脚本：

```bash
ZIPVOICE_SMOKE_VOICE=voice_001 bash scripts/e2e_loop_test.sh http://127.0.0.1:8101 "$API_KEY" 3
```

运行前准备真实模型资产和 ZipVoice Profile。缺少模型或音色的 SKIP 不能算通过。硬件变更核对实际 Provider、无意 CPU fallback、HTTP/WS、取消后能否重新合成；音质还需人工试听。

在独立的测试环境运行要发布的版本。可复用自己的已验证模型目录，迁移 ZipVoice 时必须保留[原始校验记录](TROUBLESHOOTING.md#zipvoice-离线迁移)。测试凭据、音色、配置和输出请使用独立目录。依次检查所有发布目标的首次生成和实际运行设备，再检查 MOSS 录音克隆，ZipVoice、CosyVoice 3 和 Ming-Omni 的录音加原文克隆，共用音色的跨模型复用，以及流式停止后立即重新生成。离线场景使用隔离副本分别覆盖记录缺失和可信记录恢复，核对前者拒绝加载且不联网、后者能合成完整语音。如果使用会改写 Host 的 HTTPS 反向代理，请分别测试浏览器登录、网页合成、后台保存和 WebSocket。

资源稳定性使用固定和变化输入，预热后观察 RSS、线程、FD、worker PID 和活动数。关闭响应缓存并确认实际推理命令；HTTP 200、同 PID 或短循环均不能单独证明长期无泄漏。部署与依赖风险见 [依赖安全基线](DEPENDENCY_SECURITY.md)。

## Python 3.11–3.13 推理依赖

按文首顺序安装通用测试依赖，再安装 CPU 版 Torch 相关依赖。这样 Web 依赖仍从默认索引下载。旧版 GPU 镜像使用 TorchAudio 2.6；测试旧版兼容模式时请使用对应镜像。

完整推理测试还需 FFmpeg 动态库、模型文件、固定版本的 OpenMOSS 和 ZipVoice 源码、CosyVoice 3 和 Ming-Omni 各自的原生库及 Ming 模型配置，不能以轻量测试通过推导全部推理可用。CPU Docker 可用 `--build-arg PYTHON_VERSION=3.11.18` 或 `3.13.18` 验证边界版本，默认保持 3.12.16。Windows 本地的 FFmpeg DLL 配置与 Linux 发行镜像需分别测试。
