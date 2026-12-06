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
.venv\Scripts\python.exe -m pytest -q --cov=kokoro_tts --cov-report=term-missing --cov-fail-under=70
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
| 认证、来源与速率 | `tests/test_security_auth.py`、`tests/test_security_hardening.py`、`tests/test_rate_limit_static_assets.py` |
| UI、i18n 与静态资源 | `tests/quality/test_i18n_contract.py`、`tests/test_i18n_runtime.py`、`tests/test_static_asset_manifest.py`、`tests/test_studio_recording.py`、`tests/test_studio_reference_audio_preview.py` |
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

wheel/sdist 验证许可、递归资源、隔离导入及 CLI；FPK 需要 Bash/GNU tar，Windows 缺少工具时跳过须由发行 Linux 补验。新增静态模块必须进入 wheel，不能只在源码目录运行成功。

## 浏览器与真实模型

Docker CI 使用 `SMOKE_MODE=api bash scripts/smoke_test.sh`，校验服务就绪、认证与非法输入，不下载模型或宣称推理通过。脚本通过环境变量 `API_KEY` 接收凭据，禁止把密钥写入仓库或日志。

已有权重的 Kokoro 服务可运行 `API_KEY="$API_KEY" bash scripts/smoke_test.sh`；默认合成模式检查 HTTP 状态、可解析且完整的 WAV、PCM、长文本与并发请求。JSON 错误响应即使保存为音频扩展名也不能通过。`BASE_URL`、`VOICE` 和 `OUT_DIR` 可指定服务、音色和输出目录。

Playwright 不进入默认 CI。UI 改动需要验证 Studio/Admin/API Docs 的中英切换、语言持久化、刷新恢复、动态 Toast/状态与用户输入保持；静态资源需检查 import map、内容哈希、200、无 404 和 console/page error。涉及认证需测试刷新后的 HttpOnly Cookie、同源及同站不同源请求，而非只看登录页面。

已有真实模型脚本：

```bash
ZIPVOICE_SMOKE_VOICE=voice_001 bash scripts/e2e_loop_test.sh http://127.0.0.1:8101 "$API_KEY" 3
```

运行前准备真实模型资产和 ZipVoice Profile。缺少模型或音色的 SKIP 不能算通过。硬件变更核对实际 Provider、无意 CPU fallback、HTTP/WS、取消保留与恢复；音质还需人工试听。

在独立的测试环境运行要发布的版本。模型文件可以从已下载的副本复制，测试凭据、音色、配置和输出请使用独立目录。依次检查三个模型的首次生成和实际运行设备，再检查 MOSS 录音克隆、ZipVoice 临时克隆、保存音色后再次生成，以及流式停止后立即重新生成。如果使用会改写 Host 的 HTTPS 反向代理，请分别测试浏览器登录、网页合成、后台保存和 WebSocket。

资源稳定性使用固定和变化输入，预热后观察 RSS、线程、FD、worker PID 和活动数。关闭响应缓存并确认实际推理命令；HTTP 200、同 PID 或短循环均不能单独证明长期无泄漏。部署与依赖风险见 [依赖安全基线](DEPENDENCY_SECURITY.md)。

## Python 3.11–3.13 推理依赖

按文首顺序安装通用测试依赖，再安装 CPU 版 Torch 相关依赖。这样 Web 依赖仍从默认索引下载。旧版 GPU 镜像使用 TorchAudio 2.6；测试旧版兼容模式时请使用对应镜像。

完整推理验收还需 FFmpeg 动态库、模型资产、MOSS 上游固定源码和 ZipVoice vendor，不能以轻量测试通过推导全部推理可用。CPU Docker 可用 `--build-arg PYTHON_VERSION=3.11.18` 或 `3.13.18` 验证边界版本，默认保持 3.12.16。Windows 本地的 FFmpeg DLL 配置与 Linux 发行镜像需分别验收。
