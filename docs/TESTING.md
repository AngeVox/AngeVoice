# 测试与质量门禁

测试保护公开行为、资源生命周期和依赖方向。无权重替身通过不代表真实模型、GPU 或音质通过。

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
| Quality | `tests/quality/` / `quality` | 复杂度、依赖方向、i18n、锁文件和治理；CI 前置 job |
| Contract | `tests/contracts/` / `contract` | 配置优先级、公开载荷、Adapter、错误与生命周期 |
| Unit | 其他离线测试 | 纯逻辑与单模块行为 |
| Integration | `integration` | FastAPI、线程、真实 spawn 和包构建；可使用轻量 runtime 替身 |
| Model smoke | `model_smoke`、`scripts/e2e_loop_test.sh` | 真实权重、Provider、输出音频与部署硬件；按环境运行 |

新增测试按领域和行为命名，优先扩展已有合同。已有文件中的版本后缀保留历史来源，不代表断言只适用于旧版本。

合同分三类：长期行为合同验证输入/输出、错误、优先级、取消和清理；历史记录说明兼容行为或已知缺陷，修复时演进为目标断言；依赖/安全检查只约束明确的 owner、禁止 import 和敏感输出。不能用 helper 名称或唯一 AST 形状锁死合法实现。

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

- CI 全量覆盖率下限为 **70%**；同时核对同环境基线与变更路径，关键行为不能靠全局百分比抵消。
- `tests/quality/test_architecture_ratchets.py` 使用 AST 近似计数，通用函数门槛 **15**；登记热点只降不升，下降后立即收紧或移除其基线。局部函数独立计分，同名定义取最高分，不能用移动定义隐藏热点。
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

资源稳定性使用固定和变化输入，预热后观察 RSS、线程、FD、worker PID 和活动数。关闭响应缓存并确认实际推理命令；HTTP 200、同 PID 或短循环均不能单独证明长期无泄漏。部署与依赖风险见 [依赖安全基线](DEPENDENCY_SECURITY.md)。

## Python 3.11–3.13 推理依赖

CPU 测试锁同步固定 Torch、TorchAudio、CPU TorchCodec 和打包工具；按前述顺序先安装轻量锁，再安装 Torch CPU 锁，避免把 PyTorch 索引用于所有 Web 依赖。现代 MOSS/ZipVoice extras 声明配套音频依赖；legacy Docker 继续使用自身冻结的 TorchAudio 2.6 链路。

完整推理验收还需 FFmpeg 动态库、模型资产、MOSS 上游固定源码和 ZipVoice vendor，不能以轻量测试通过推导全部推理可用。CPU Docker 可用 `--build-arg PYTHON_VERSION=3.11.18` 或 `3.13.18` 验证边界版本，默认保持 3.12.16。Windows 本地的 FFmpeg DLL 配置与 Linux 发行镜像需分别验收。
