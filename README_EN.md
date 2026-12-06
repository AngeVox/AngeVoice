# AngeVoice

> Self-hosted Chinese TTS for NAS, home servers and application integration. AngeVoice integrates Kokoro v1.1 Chinese, MOSS-TTS-Nano and ZipVoice with HTTP APIs, WebSocket streaming, Studio and reference voice management.

English | [中文](README.md) | [Documentation index](docs/README.md)

[![CI](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml/badge.svg)](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml)
[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

**Get started** · [Install with Docker](#install-and-start) · [Install on fnOS](docs/FNOS_FPK.md) · [Connect Xiaozhi](xiaozhi/QUICKSTART.md) · [Call the API](#api-quick-start)

See the [2.7.2 release notes](docs/RELEASE_NOTES_2.7.2.md) for upgrade requirements and behavior changes. The [dependency security baseline](docs/DEPENDENCY_SECURITY.md) records legacy GPU warnings and hardware validation limits.

## Install and start

Run the installer on your NAS or server with Docker and Docker Compose V2. The installer helps you choose CPU or NVIDIA GPU mode.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/AngeVox/AngeVoice/main/scripts/install.sh)
```

For an existing source checkout:

```bash
git clone https://github.com/AngeVox/AngeVoice.git
cd AngeVoice
bash scripts/install.sh
```

The installer provides the `AngeVoice` menu and `scripts/install.sh --status/--restart/--stop/--uninstall`. Remote installs default to `/opt/angevoice`; source installs work in place. Uninstalling containers preserves persistent data.

Checking status, stopping or restarting leaves your files intact. Upgrades preserve your settings and data. If a mode change fails, the installer attempts to bring the previous containers back. [Update and recovery details](docs/DEPLOYMENT_PROFILES.md#安装器更新与恢复)

| Mode | Compose directory | Default port | Use |
| --- | --- | --- | --- |
| CPU | `docker/cpu` | `8100` | No NVIDIA GPU |
| GPU | `docker/gpu` | `8101` | Start here if you have an NVIDIA GPU |
| Legacy GPU | `docker/legacy-gpu` | `8102` | Use when standard GPU mode fails |

```bash
cd docker/gpu
docker compose up -d
```

Templates use `maxblack777/angevoice-*:v2.7.2`. Try the standard GPU profile first on NVIDIA hosts. Tested Tesla P4 behavior does not guarantee every old card or driver. For slow networks, configure a trusted registry mirror and verify image tags or digests. See [Docker deployment](docs/DEPLOYMENT_PROFILES.md) and [fnOS / FPK](docs/FNOS_FPK.md).

## First access and security

1. From your computer, open your NAS address and port in a browser, for example `http://192.168.1.10:8101` for GPU mode. Use `localhost` when browsing from the machine running AngeVoice.
2. If Studio asks for a key, go to **Admin → Access and Security → Sign-in and Keys**, reveal the key, and return to Studio to enter it. Docker's initial admin login is **`admin / admin123`**. On a self-managed installation, you can also read `credentials/.angevoice-api-key` in the installation directory.
3. Keep the example text and Kokoro's default voice, then click **Generate**. The first attempt can take time to download and load model files. When the audio is ready, click **Download** next to the player to save a WAV.

The browser remembers access until the key changes or the session ends. Before opening the service to the public, change the default password and follow the [security guide](docs/SECURITY.md) to configure the key, HTTPS, and your trusted proxy.

If a reverse proxy rewrites the upstream Host, add the browser-facing HTTPS origin under Admin → Access & Security → Web Access. For example, use `https://voice.example.com`. You can also set `KOKORO_BROWSER_ALLOWED_ORIGINS`. See [HTTPS reverse proxy troubleshooting](docs/TROUBLESHOOTING.md#https-反代下浏览器请求-403).

Preserve **models, prompts, outputs, credentials, config and logs** during upgrades or profile changes. Keep actual credentials out of public ENV files, logs and screenshots. Never load untrusted `.pt` or checkpoint files. Legacy GPU dependencies retain known advisories; see [security notes](docs/SECURITY.md).

## Models and features

| Model ID | Use | Reference condition |
| --- | --- | --- |
| `kokoro` | Preset Chinese voices, default for interaction | Kokoro `.pt` voices; no reference recording clone |
| `moss` | Preset voices and reference-audio cloning | Clear single-speaker recording; mixed-language quality remains limited |
| `zipvoice` | Reference cloning and long text | Recording plus its transcript, or a saved Voice Profile |

Kokoro/MOSS default to `ANGEVOICE_MODEL_SOURCE=auto`: probe Hugging Face and ModelScope reachability first, then use country detection when reachability does not determine a preferred provider. Setting `huggingface` or `modelscope` selects a preferred source; configured fallback repositories may still be tried if it fails.

ZipVoice uses a separate Hugging Face asset manifest and download switch, independent of this automatic selection. For offline preparation, set both `ANGEVOICE_MODEL_SOURCE=offline` and `ZIPVOICE_DOWNLOAD_ENABLED=false`, and preinstall complete, verifiable assets. These switches do not provide process-wide network isolation. See [troubleshooting](docs/TROUBLESHOOTING.md) for paths and source diagnostics.

In Studio, you can record or upload reference audio, save a voice for later, and listen as audio is generated. Browser recording requires HTTPS or localhost. The API supports OpenAI-style synthesis, batch downloads, and request status. [Choose a model and use saved voices](docs/MODEL_RUNTIME.md)

Docker and fnOS load the model when you first generate speech. After you click Stop, the model stays loaded for the next request. Use one server worker on a GPU host or NAS to avoid loading a separate copy of the model for each worker. [Docker settings](docs/DEPLOYMENT_PROFILES.md)

![Selecting Kokoro and a preset voice in Studio](docs/assets/studio-model-switch.png)

![Uploading a reference recording and entering its transcript for ZipVoice](docs/assets/studio-voice-clone.png)

## API quick start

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

`/health` reports model state. Both `ok` and `idle` can serve requests, and `idle` includes lazy startup and idle unloading. Images tagged `v2.7.2` check HTTP process liveness through `/livez` every 30 seconds, with a 300-second startup grace period. Images tagged `v2.7.1` use `/health`.

| Endpoint | Use |
| --- | --- |
| `/api-docs`, `/docs`, `/redoc` | Examples, Swagger and ReDoc |
| `/v1/models`, `/v1/audio/voices`, `/v1/tts/capabilities` | Model, voice and capability discovery |
| `/v1/audio/speech`, `/api/tts` | JSON synthesis and multipart reference cloning |
| `/ws/v1/tts` | Initial JSON uses `text`; JSON/base64 or binary audio |
| `/v1/voice-profiles` | Generic saved voice management |

Temporary ZipVoice cloning requires `prompt_text` matching the recording. MP3, OGG Opus and M4A require enabled FFmpeg conversion; WebSockets use PCM/WAV chunks. See [API reference](docs/API_REFERENCE.md) and [reader integration](docs/ANGE_READER_BACKEND_ADAPTER.md).

To correct a Mandarin reading in Kokoro or ZipVoice, replace the character with a lowercase pinyin syllable and its tone number, such as `<chang2>` for cháng or `<zhang3>` for zhǎng. Put each syllable in its own pair of angle brackets. [Examples](docs/MODEL_RUNTIME.md#手动指定读音)

## Xiaozhi and development

Use the [Xiaozhi quick start](xiaozhi/QUICKSTART.md) for a first connection. See the [adapter reference](xiaozhi/README.md) for installer options and console presets.

Use Python 3.11–3.13 to work from source. Import `kokoro_tts` in Python or run `angevoice` or `kokoro-tts` on the command line. For contributions, see [running tests](docs/TESTING.md), [architecture](docs/ARCHITECTURE.md), and [adding a model](docs/NEW_MODEL_ADAPTER_GUIDE.md).

## Limits and licensing

AngeVoice integrates existing models; upstream models determine language and voice quality. Streaming delivers segments or audio chunks rather than guaranteeing token-level generation. In-process native memory release is best-effort, and limited tests do not guarantee leak-free long-term operation. See [troubleshooting](docs/TROUBLESHOOTING.md) and [MOSS audio tuning](docs/MOSS_AUDIO_QUALITY.md).

The framework uses [Apache License 2.0](LICENSE). Kokoro, MOSS-TTS-Nano and ZipVoice retain upstream attribution; other runtime assets follow their own licenses. Preserve [NOTICE](NOTICE), [third-party notices](THIRD_PARTY_NOTICES.md), [acknowledgements](ACKNOWLEDGEMENTS.md) and upstream licenses when redistributing. See [license compliance](docs/LICENSE_COMPLIANCE.md).
