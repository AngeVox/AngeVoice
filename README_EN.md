# AngeVoice

> Self-hosted Chinese TTS for NAS, home servers and application integration. AngeVoice integrates Kokoro v1.1 Chinese, MOSS-TTS-Nano and ZipVoice with HTTP APIs, WebSocket streaming, Studio and reference voice management.

English | [中文](README.md) | [Documentation index](docs/README.md)

[![CI](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml/badge.svg)](https://github.com/AngeVox/AngeVoice/actions/workflows/ci.yml)
[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

See the [2.7.1 release notes](docs/RELEASE_NOTES_2.7.1.md) for upgrade requirements and behavior changes. The [dependency security baseline](docs/DEPENDENCY_SECURITY.md) records legacy GPU warnings and hardware validation limits.

## Install and start

Docker and Docker Compose V2 are required. The interactive installer detects the environment and selects a profile:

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

| Profile | Compose directory | Default URL | Use |
| --- | --- | --- | --- |
| CPU | `docker/cpu` | `http://localhost:8100` | All three models use CPU paths |
| GPU | `docker/gpu` | `http://localhost:8101` | NVIDIA primary path with model-specific CPU fallback |
| Legacy GPU | `docker/legacy-gpu` | `http://localhost:8102` | CUDA 11.8 compatibility option when the standard profile cannot run reliably |

```bash
cd docker/gpu
docker compose up -d
```

Templates use `maxblack777/angevoice-*:v2.7.1`. Try the standard GPU profile first on NVIDIA hosts. Tested Tesla P4 behavior does not guarantee every old card or driver. For slow networks, configure a trusted registry mirror and verify image tags or digests. See [Docker deployment](docs/DEPLOYMENT_PROFILES.md) and [fnOS / FPK](docs/FNOS_FPK.md).

## First access and security

Open Studio at `/` and Admin at `/admin`. Docker bootstrap administrator credentials are **`admin / admin123`**. Change them before public exposure and configure an API key, TLS and a trusted reverse proxy. Changed credentials are stored as PBKDF2 hashes in `credentials/`; Chinese administrator names are supported.

Docker defaults to `KOKORO_API_KEY=auto`. Obtain the key through Admin or the install directory's `credentials/.angevoice-api-key`, then enter it in Studio. Studio remembers access through a signed HttpOnly Cookie; a valid session survives reloads without storing the raw key in localStorage. Key rotation invalidates previous sessions.

If a reverse proxy rewrites the upstream Host, add the browser-facing HTTPS origin under Admin → Configuration → Runtime Settings → Security and access. For example, use `https://voice.example.com`. You can also set `KOKORO_BROWSER_ALLOWED_ORIGINS`. See [HTTPS reverse proxy troubleshooting](docs/TROUBLESHOOTING.md#https-反代下浏览器请求-403).

Preserve **models, prompts, outputs, credentials, config and logs** during upgrades or profile changes. Keep actual credentials out of public ENV files, logs and screenshots. Never load untrusted `.pt` or checkpoint files. Legacy GPU dependencies retain known advisories; see [security notes](docs/SECURITY.md).

## Models and features

| Model ID | Use | Reference condition |
| --- | --- | --- |
| `kokoro` | Preset Chinese voices, default for interaction | Kokoro `.pt` voices; no reference recording clone |
| `moss` | Preset voices and reference-audio cloning | Clear single-speaker recording; mixed-language quality remains limited |
| `zipvoice` | Reference cloning and long text | Recording plus its transcript, or a saved Voice Profile |

Kokoro/MOSS default to `ANGEVOICE_MODEL_SOURCE=auto`: probe Hugging Face and ModelScope reachability first, then use country detection when reachability does not determine a preferred provider. Setting `huggingface` or `modelscope` selects a preferred source; configured fallback repositories may still be tried if it fails.

ZipVoice uses a separate Hugging Face asset manifest and download switch, independent of this automatic selection. For offline preparation, set both `ANGEVOICE_MODEL_SOURCE=offline` and `ZIPVOICE_DOWNLOAD_ENABLED=false`, and preinstall complete, verifiable assets. These switches do not provide process-wide network isolation. See [troubleshooting](docs/TROUBLESHOOTING.md) for paths and source diagnostics.

Studio supports browser recording, upload, Profile save/preview/delete, streaming and stop. Recording requires HTTPS or localhost. APIs provide OpenAI-style synthesis, batch ZIP, base64 responses, request status, caching and resource diagnostics.

Docker/fnOS isolate all models and load them on demand. **Normal cancellation keeps the loaded model**; switching, idle unloading, forced release and failure timeouts have separate policies. Native inference may take time to return. Each Uvicorn worker owns its own models and state; keep one worker on GPU/NAS hosts.

![Studio model switch](docs/assets/studio-model-switch.png)

![Studio reference-audio clone](docs/assets/studio-voice-clone.png)

## API quick start

```bash
BASE_URL=http://localhost:8101
curl "$BASE_URL/health"
curl -X POST "$BASE_URL/v1/audio/speech" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"kokoro","input":"Hello world","voice":"zm_010","response_format":"wav"}' \
  --output output.wav
```

`/health` reports model state. Both `ok` and `idle` can serve requests, and `idle` includes lazy startup and idle unloading. Images built from the current source check HTTP process liveness through `/livez` every 30 seconds, with a 300-second startup grace period. Published `v2.7.1` images still use `/health`.

| Endpoint | Use |
| --- | --- |
| `/api-docs`, `/docs`, `/redoc` | Examples, Swagger and ReDoc |
| `/v1/models`, `/v1/audio/voices`, `/v1/tts/capabilities` | Model, voice and capability discovery |
| `/v1/audio/speech`, `/api/tts` | JSON synthesis and multipart reference cloning |
| `/ws/v1/tts` | Initial JSON uses `text`; JSON/base64 or binary audio |
| `/v1/voice-profiles` | Generic saved voice management |

Temporary ZipVoice cloning requires `prompt_text` matching the recording. MP3, OGG Opus and M4A require enabled FFmpeg conversion; WebSockets use PCM/WAV chunks. See [API reference](docs/API_REFERENCE.md) and [reader integration](docs/ANGE_READER_BACKEND_ADAPTER.md).

## Xiaozhi and development

The [xiaozhi adapter kit](xiaozhi/README.md) contains adapters, the installer and database console presets. New mounts require recreating the server container. Console-managed deployments must not mix local TTS configuration. ZipVoice requires the recording's actual transcript.

Python 3.11–3.13 is supported. The distribution is `angevoice`; the import package remains `kokoro_tts`, with both `angevoice` and `kokoro-tts` CLI commands. See [testing](docs/TESTING.md), [architecture](docs/ARCHITECTURE.md) and [new model adapters](docs/NEW_MODEL_ADAPTER_GUIDE.md).

## Limits and licensing

AngeVoice integrates existing models; upstream models determine language and voice quality. Streaming delivers segments or audio chunks rather than guaranteeing token-level generation. In-process native memory release is best-effort, and limited tests do not guarantee leak-free long-term operation. See [troubleshooting](docs/TROUBLESHOOTING.md) and [MOSS audio tuning](docs/MOSS_AUDIO_QUALITY.md).

The framework uses [Apache License 2.0](LICENSE). Kokoro, MOSS-TTS-Nano and ZipVoice retain upstream attribution; other runtime assets follow their own licenses. Preserve [NOTICE](NOTICE), [third-party notices](THIRD_PARTY_NOTICES.md), [acknowledgements](ACKNOWLEDGEMENTS.md) and upstream licenses when redistributing. See [license compliance](docs/LICENSE_COMPLIANCE.md).
