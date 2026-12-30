# AngeVoice

> Self-hosted Chinese TTS for NAS, home servers and application integration. AngeVoice integrates Kokoro v1.1 Chinese, MOSS-TTS-Nano, ZipVoice, CosyVoice 3 and Ming-Omni with HTTP APIs, WebSocket streaming, Studio and reference voice management.

English | [中文](README.md) | [Documentation index](docs/README.md)

[![CI](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml/badge.svg)](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml)
[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

**Get started** · [Install with Docker](#install-and-start) · [Install on fnOS](docs/FNOS_FPK.md) · [Connect Xiaozhi](xiaozhi/QUICKSTART.md) · [Call the API](#api-quick-start)

See the [2.7.3 release notes](docs/RELEASE_NOTES_2.7.3.md) for upgrade requirements and behavior changes. The [dependency security baseline](docs/DEPENDENCY_SECURITY.md) records legacy GPU warnings and hardware validation limits.

## Install and start

Run `docker compose version` on your NAS or server first. A standard Docker deployment needs Docker Engine and the Compose plugin. We recommend **Compose 2.24.1 or later for CPU and 2.33.0 or later for either GPU mode**. [Check template compatibility](docs/DEPLOYMENT_PROFILES.md#安装器更新与恢复). On fnOS, use the [app wizard](docs/FNOS_FPK.md).

For a stable install, download the release ZIP from the [latest release](https://github.com/AngeVox/AngeVoice/releases/latest). The online installer and Git commands below use the main branch. If its matching images have not been published yet, the image pull will fail.

The installer and management menu require Bash and `flock` (usually part of `util-linux`). The online command below also needs `curl` and Git. Have Python 3 available when updating existing containers.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/AngeVox/AngeVoice/main/scripts/install.sh)
```

To install from source, use the following commands. If you already have a checkout, run only the last line from its root:

```bash
git clone https://github.com/AngeVox/AngeVoice.git
cd AngeVoice
bash scripts/install.sh
```

Online installs default to `/opt/angevoice`. A local checkout installs in place. Use `AngeVoice` to open the management menu or run `bash scripts/install.sh --status` in the installation directory. Stopping, restarting or uninstalling containers keeps your data.

**Recreate or update?** From the original directory, `bash scripts/install.sh --reinstall` recreates containers from the current checkout without fetching source updates. For a Git branch tracking an upstream, [back up your data and settings](docs/DEPLOYMENT_PROFILES.md#持久化目录), then run `bash scripts/install.sh --dir . --reinstall` to fetch and fast-forward. The installer keeps the current mode by default. To switch, specify `--profile cpu`, `--profile gpu` or `--profile legacy-gpu`. [Update and recovery details](docs/DEPLOYMENT_PROFILES.md#安装器更新与恢复)

If you prefer manual Compose, choose one of these directories instead of using the installer.

| Mode | Compose directory | Default port | Use |
| --- | --- | --- | --- |
| CPU | `docker/cpu` | `8100` | ARM64 or x86-64 without an NVIDIA GPU |
| GPU | `docker/gpu` | `8101` | x86-64 with an NVIDIA GPU |
| Legacy GPU | `docker/legacy-gpu` | `8102` | x86-64 when the standard GPU image is incompatible with the driver or runtime. |

Both GPU images target multiple NVIDIA generations. Compatibility depends on the model, driver and runtime. See the [GPU build targets](docs/DEPENDENCY_SECURITY.md#nvidia-显卡兼容范围).

On ARM64 devices with 4 GB of RAM, start with Kokoro. CosyVoice 3 and Ming-Omni may run out of memory while loading.

On ARM64, select `cpu` even if the installer detects NVIDIA hardware. Example for CPU mode:

```bash
cd docker/cpu
docker compose up -d
```

Templates use `maxblack777/angevoice-*:v2.7.3-r1`. The release ZIP also pins the image digest. The installer will not build a developer image if download fails. Try the standard GPU profile first on x86-64 NVIDIA hosts. Tested Tesla P4 behavior does not guarantee every old card or driver. For slow networks, configure a trusted registry mirror and verify image tags or digests. See [Docker deployment](docs/DEPLOYMENT_PROFILES.md) and [fnOS / FPK](docs/FNOS_FPK.md).

### Install with pip (Python 3.12)

Install the [PyPI update](https://pypi.org/project/angevoice/2.7.3.post1/) in a Python 3.12 virtual environment to fix the first Kokoro download from ModelScope.

```bash
python -m pip install "angevoice==2.7.3.post1"
export ANGEVOICE_MODELS_ROOT="$HOME/.angevoice/models"
angevoice serve --host 127.0.0.1 --port 8100
```

Set the model folder before starting in each new terminal. This lets a regular user download models into their home directory. In Windows PowerShell, replace the `export` line with `$env:ANGEVOICE_MODELS_ROOT = "$HOME/.angevoice/models"`.

Open `http://127.0.0.1:8100` on the same computer and try Kokoro. The pip package does not include model weights, the runtimes for the other models, or GPU drivers. For a NAS or an easier setup with other models, use Docker or fnOS. See the [Python package guide](packaging/pypi/README.md).

## First access and security

1. From your computer, open your NAS address and port in a browser, for example `http://192.168.1.10:8101` for GPU mode. Use `localhost` when browsing from the machine running AngeVoice.
2. If Studio asks for a key, go to **Admin → Access and Security → Sign-in and Keys**, reveal the key, and return to Studio to enter it. Use the admin credentials you chose during setup. If you left the Docker defaults **`admin / admin123`** in place, change the password immediately. On a self-managed installation, you can also read `credentials/.angevoice-api-key` in the installation directory.
3. Keep the example text and Kokoro's default voice, then click **Generate**. The first attempt can take time to download and load model files. When the audio is ready, click **Download** next to the player to save a WAV.

The browser remembers access until the key changes or the session ends. Before opening the service to the public, change the default password and follow the [security guide](docs/SECURITY.md) to configure the key, HTTPS, and your trusted proxy.

If a reverse proxy rewrites the upstream Host, add the browser-facing HTTPS origin under Admin → Access & Security → Web Access. For example, use `https://voice.example.com`. You can also set `KOKORO_BROWSER_ALLOWED_ORIGINS`. See [HTTPS reverse proxy troubleshooting](docs/TROUBLESHOOTING.md#https-反代下浏览器请求-403).

Before upgrading or switching modes, back up **models, prompts, outputs, credentials, config and logs**. For Docker, also save `docker/angevoice.local.env` and any [per-mode `.env` and Compose overrides](docs/DEPLOYMENT_PROFILES.md#持久化目录). Keep actual credentials out of public ENV files, logs and screenshots. Never load untrusted `.pt` or checkpoint files. Legacy GPU dependencies retain known advisories; see [security notes](docs/SECURITY.md).

## Models and features

| Model ID | Use | Reference condition |
| --- | --- | --- |
| `kokoro` | Preset Chinese voices, default for interaction | Kokoro `.pt` voices; no reference recording clone |
| `moss` | Preset voices and reference-audio cloning | Clear single-speaker recording; mixed-language quality remains limited |
| `zipvoice` | Reference cloning and long text | Recording plus its transcript, or a saved Voice Profile |
| `cosyvoice3` (weights on demand) | Clone a voice with sentence-by-sentence playback | Recording plus its transcript, or a saved Voice Profile |
| `ming-omni` (weights on demand) | Read aloud, clone a voice, create music or sound effects, or try speech with background audio (experimental) | [Runtime included in release images; weights are downloaded as needed](docs/MODEL_RUNTIME.md#使用-ming-omni). Use up to 8 seconds of speech. Include the transcript for ordinary cloning. It is optional for scenes with background audio. Standalone music has a 1–30 second limit (default 30 seconds) and may end earlier. |

For CosyVoice 3 or Ming-Omni, open **Admin → Models** and choose **Download to server**. The server verifies and saves the weights in its model directory. For offline setups, download the file manually and copy it to the server.

Use English for standalone Ming-Omni sound effects. Chinese prompts may produce noise or unrelated audio. Select **Convert to English** in Studio to try a built-in phrase or an installed browser translator. Review the English field before generating.

Docker and fnOS enable all five models by default. Kokoro is selected first. Release images include the CosyVoice 3 and Ming-Omni runtimes and the Ming model specification. Download weights only for the models you use. [Model setup](docs/MODEL_RUNTIME.md)

**GPU or CPU?** Standard GPU (CUDA 12.6) and Legacy GPU (CUDA 11.8) request CUDA for all five models. MOSS and ZipVoice can fall back to CPU. CosyVoice 3 and Ming-Omni also support CPU, but neither GPU image includes their two additional CPU libraries, to keep downloads smaller. They won’t switch to CPU automatically. Choose the **CPU image** to run them on CPU. After generating a clip, check the actual device in Admin.

To cap container memory, set `ANGEVOICE_MEMORY_LIMIT` in your Compose `.env` file (for example `8g`) and recreate the container. On fnOS, enter the limit in GiB in the setup wizard. The default `0` leaves memory uncapped. Allow room for peak usage when loading models.

**On CPU-only machines, turn off live playback for CosyVoice 3 and Ming-Omni.** Generate the whole clip before playing or downloading it. Use Kokoro for interactive speech. [Synthesis speed by device](docs/NATIVE_TTS_BENCHMARK.md)

If long requests still time out after an upgrade, check **Admin → Settings → Service & Files → Synthesis Time Limit**. Set it to `0` and save to remove the overall limit for non-streaming requests. The default wait for progress is 600 seconds (`ANGEVOICE_SYNTHESIS_IDLE_TIMEOUT_SECONDS`). Older or custom runtime libraries that cannot report progress must finish each call within that time. Queueing, model loading, streaming and your proxy have separate limits. Even with the model already loaded, Ming-Omni can take more than five minutes to produce the first sentence on some ARM64 machines. If you still need sentence-by-sentence streaming on a slow CPU, set both `ANGEVOICE_WEBSOCKET_STREAM_IDLE_TIMEOUT_SECONDS=600` and `ANGEVOICE_ENGINE_PROCESS_STREAM_IDLE_TIMEOUT_SECONDS=600` in `docker/angevoice.local.env` and recreate the container. You can tune each from 5 to 3600 seconds for your hardware. These settings apply to all streaming requests in that container; they do not speed up inference.

If you see `worker_draining`, the previous request is still finishing. Try again later. Switching models only helps if another synthesis slot is available.

CosyVoice 3 and Ming-Omni read and verify the entire weight file on each model load, even with GPU acceleration. For faster cold starts, store weights on a local SSD and mount the directory into the container. For frequent use, enable startup preload and increase the idle time before the model is unloaded.

The fnOS wizard prefers ModelScope by default. In a standard Docker installation, Kokoro and MOSS default to `ANGEVOICE_MODEL_SOURCE=auto`: probe Hugging Face and ModelScope reachability first, then use country detection when reachability does not determine a preferred provider. Setting `huggingface` or `modelscope` selects a preferred source; configured fallback repositories may still be tried if it fails. CosyVoice 3 and Ming-Omni also support both sources. See [weight downloads](docs/MODEL_RUNTIME.md#按需下载权重).

ZipVoice downloads separately from Hugging Face. Before going offline, prepare the models you need and set both `ANGEVOICE_MODEL_SOURCE=offline` and `ZIPVOICE_DOWNLOAD_ENABLED=false`. These switches do not block all network access. Copy the **entire** `models/zipvoice/` folder from your verified installation, including its original `assets_status.json`. Use the same version and provider. If you see `zipvoice_assets_offline`, restore the folder from a trusted backup or download and verify it again on a trusted online installation. Check that `HF_HUB_OFFLINE=1` is not blocking the repair. Never create a record by hand or accept one from an untrusted source. [Offline migration](docs/TROUBLESHOOTING.md#zipvoice-离线迁移)

To reuse a voice in MOSS, ZipVoice, CosyVoice 3 and Ming-Omni, upload or record a 3–7 second WAV of one speaker, enter the transcript if the field is visible, then choose **Save to shared library**. Enter a name and, if prompted, the transcript. Studio assigns the shared voice ID automatically. Get permission first: other users of this service can access the recording and transcript. Browser recording requires HTTPS or localhost. [Use saved voices](docs/MODEL_RUNTIME.md#保存和复用音色)

Docker and fnOS load the model when you first generate speech. The next request may reload an isolated model after you click Stop. Use one server worker on a GPU host or NAS to avoid loading a separate copy of the model for each worker. [Docker settings](docs/DEPLOYMENT_PROFILES.md)

![Selecting Kokoro and a preset voice in Studio](docs/assets/studio-model-switch.png)

![Uploading a reference recording and entering its transcript for ZipVoice](docs/assets/studio-voice-clone.png)

**Sharing a NAS with other services?** In **Admin → Settings → Resource Limits**, lower the CPU target, save, then restart the service after active jobs finish. Docker and fnOS default to 80%. The target controls inference threads, not total CPU time. Setting 0 only removes the app’s own limit.

The installer can set a hard cap if the host has Python 3 and Docker supports CPU quotas. With manual Compose or fnOS, set the hard cap in CPU cores. For example, enter `3.2` for 80% of four logical CPUs. The fnOS wizard defaults to `0` (no additional cap). For manual Compose, if `cpus: "3.2"` already represents 80% of four logical CPUs, set `ANGEVOICE_CPU_BASE_CORES: "4"` in that service’s environment to avoid applying the percentage twice. Changing a hard cap requires recreating the container, not just restarting it.

## API quick start

For [batch ZIP export](docs/API_REFERENCE.md#批量-zip-合成), the entire JSON request is limited to 2 MiB by default. If you get HTTP 413, split the items across smaller requests.

Open **API Docs** in Studio for examples filled with your server address. To run the command below directly, replace the address and access key.

```bash
BASE_URL=http://192.168.1.10:8101
curl --fail --silent --show-error "$BASE_URL/v1/audio/speech" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @- --output output.wav <<'JSON'
{"model":"kokoro","input":"Hello world","voice":"zm_010","response_format":"wav"}
JSON
```

`/health` reports model state. Both `ok` and `idle` can serve requests, and `idle` includes lazy startup and idle unloading. Since `v2.7.2`, images check HTTP process liveness through `/livez` every 30 seconds, with a 300-second startup grace period. Images tagged `v2.7.1` use `/health`.

| Endpoint | Use |
| --- | --- |
| `/api-docs`, `/docs`, `/redoc` | Examples, Swagger and ReDoc |
| `/v1/models`, `/v1/audio/voices`, `/v1/tts/capabilities` | Model, voice and capability discovery |
| `/v1/audio/speech`, `/api/tts` | JSON synthesis and multipart reference cloning |
| `/ws/v1/tts` | Initial JSON uses `text`; JSON/base64 or binary audio |
| `/v1/voice-profiles` | Generic saved voice management |

When you upload a reference recording, include its transcript in `prompt_text` for ZipVoice, CosyVoice 3 and ordinary Ming-Omni voice cloning. Ming-Omni speech with background audio uses the recording only for the voice and ignores the transcript. MP3, OGG Opus and M4A require enabled FFmpeg conversion; WebSockets use PCM/WAV chunks. A `progress` message with `stage: "queued"` means your request is waiting for a slot. You can send `{"type":"cancel"}` while waiting. See [API reference](docs/API_REFERENCE.md) and [reader integration](docs/ANGE_READER_BACKEND_ADAPTER.md).

To correct a Mandarin reading in Kokoro or ZipVoice, replace the character with a lowercase pinyin syllable and its tone number, such as `<chang2>` for cháng or `<zhang3>` for zhǎng. Put each syllable in its own pair of angle brackets. [Examples](docs/MODEL_RUNTIME.md#手动指定读音)

## Xiaozhi and development

Start with the [Xiaozhi quick start](xiaozhi/QUICKSTART.md). The [Xiaozhi installer and console presets](xiaozhi/README.md) cover Kokoro, MOSS and ZipVoice. Use Studio or the API for CosyVoice 3 and Ming-Omni.

Use Python 3.11–3.13 to work from source. Import `kokoro_tts` in Python or run `angevoice` or `kokoro-tts` on the command line. For contributions, see [running tests](docs/TESTING.md), [architecture](docs/ARCHITECTURE.md), and [adding a model](docs/NEW_MODEL_ADAPTER_GUIDE.md).

## Limits and licensing

AngeVoice integrates existing models; upstream models determine language and voice quality. Streaming sends the complete text first, then plays the audio as it arrives. If Ming-Omni switches to sentence streaming, only the way audio is delivered changes. It has not switched to CPU. See [troubleshooting](docs/TROUBLESHOOTING.md) and [MOSS audio tuning](docs/MOSS_AUDIO_QUALITY.md).

The framework uses [Apache License 2.0](LICENSE). Each of the five models, its runtime and any extra assets remain subject to their respective licenses. Preserve [NOTICE](NOTICE), [third-party notices](THIRD_PARTY_NOTICES.md), [acknowledgements](ACKNOWLEDGEMENTS.md) and upstream licenses when redistributing. See [license compliance](docs/LICENSE_COMPLIANCE.md).
