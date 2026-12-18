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
.venv\Scripts\python.exe -m pytest -q --ignore=tests/quality --cov=kokoro_tts --cov-report=term-missing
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

## 检查变更

优先运行与改动相关的测试，再运行完整套件。代码检查位于 `tests/quality/`；新增界面文字时，请同时更新中英文。报告问题时附上复现步骤，日志和音频中不要包含真实密钥或未获授权的声音。

## 并发与模型边界

线程/进程测试使用 Event、锁和有限等待，结束时显式关闭迭代器、timer、executor 和子进程。消费者收到 done 或 cancelled 不证明原生任务已退出；卸载必须验证实际资源所有者完成退出。替身覆盖故障传播与清理，硬件行为单独验证。

文本合同须在装有真实 WeText 的模型环境复跑；缺失后端场景显式模拟缺失。中文 legacy 黄金输出不代表 WeText 的自动语言规则，纯数字可能走英文。

wheel/sdist 验证许可、递归资源、隔离导入及 CLI；FPK 需要 Bash/GNU tar，Windows 缺少工具时跳过的项目需在 Linux 上补测。新增静态模块必须进入 wheel，不能只在源码目录运行成功。

## 浏览器与真实模型

如果你已经启动本地 AngeVoice，可用下面的命令试合成。第一次运行可能需要下载 Kokoro 的模型和音色。需要密钥时，用环境变量 `API_KEY` 提供，不要写进仓库或日志。

```bash
BASE_URL=http://127.0.0.1:8101 VOICE=zm_010 bash scripts/smoke_test.sh
```

只检查接口、不加载模型时，在同一命令前加 `SMOKE_MODE=api`。检查其他模型前，请先按[模型安装说明](MODEL_RUNTIME.md)准备实际运行库、权重和音色。打开生成的音频确认能播放；使用显卡时，在管理后台核对实际推理设备。如果是浏览器界面改动，可在桌面和手机宽度分别试用，并检查语言切换、取消、重试和下载。

### 用自己的长文试一次合成

在独立测试实例关闭合成缓存，准备 UTF-8 纯文本和一个尚不存在的输出目录。下面的命令只发送一次合成请求。使用 Kokoro 时无需设置共享音色，其余模型请将 `SHARED_SMOKE_VOICE` 设为已获授权的共享音色 ID。

```bash
BASE_URL=http://127.0.0.1:8101 OUT_DIR=./document-test \
  python scripts/speech_matrix.py --models kokoro --diagnose document \
  --text-file ./sample.txt --client-timeout 2400
```

`--client-timeout` 只设置本次 HTTP 客户端的网络等待时间（默认 300 秒，可设 1–7200 秒）。服务端和反向代理仍使用各自的时限。脚本保存音频和 `metrics.jsonl`，不生成发布验收报告。请试听开头、中段和结尾并核对原文，音频有效不代表全文都已读完。固定短句和长句的时长范围仅用于原有测试语料。

## Python 3.11–3.13 推理依赖

按文首顺序安装通用测试依赖，再安装 CPU 版 Torch 相关依赖。这样 Web 依赖仍从默认索引下载。旧版 GPU 镜像使用 TorchAudio 2.6；测试旧版兼容模式时请使用对应镜像。

完整推理测试还需 FFmpeg 动态库、模型文件、固定版本的 OpenMOSS 和 ZipVoice 源码、CosyVoice 3 和 Ming-Omni 各自的原生库及 Ming 模型配置，不能以轻量测试通过推导全部推理可用。CPU Docker 可用 `--build-arg PYTHON_VERSION=3.11.18` 或 `3.13.18` 验证边界版本，默认保持 3.12.16。Windows 本地的 FFmpeg DLL 配置与 Linux 发行镜像需分别测试。
