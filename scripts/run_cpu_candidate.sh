#!/usr/bin/env bash
# Native Linux CPU acceptance. Only the validated JSON report leaves the runner.
set -euo pipefail
if [[ $# != 2 ]] && ! [[ $# == 4 && ${3:-} == --calibrate-arm-ming && ${4:-} =~ ^(short|long|ws)$ ]]; then
    echo "Usage: $0 lock.json output-dir [--calibrate-arm-ming short|long|ws]" >&2
    exit 2
fi
calibrate=0
if [[ $# == 4 ]]; then
    [[ "$(uname -m)" == aarch64 ]] || { echo "ARM64 CPU required" >&2; exit 1; }
    calibrate=1
fi
lock=${1:?candidate lock required}
out=${2:?new report directory required}
image=$(python3 - "$lock" <<'PY'
import json, os, sys
from scripts.release_images import validate_lock

with open(sys.argv[1]) as stream:
    lock = json.load(stream)
if lock["revision"] != os.environ["GITHUB_SHA"]:
    raise SystemExit("Candidate revision differs from this workflow")
print("maxblack777/angevoice-cpu@" + validate_lock(lock, lock["tag"])["cpu"])
PY
)
docker pull "$image"
tmp=$(mktemp -d)
volume=$(docker volume create)
cid=
cleanup() {
    if [[ -n "$cid" ]]; then docker rm -fv "$cid" >/dev/null; fi
    docker volume rm "$volume" >/dev/null
    rm -f "$tmp/qa.wav"
    rmdir "$tmp"
}
trap cleanup EXIT

# Exercise the fnOS default before the independent Hugging Face/offline matrix.
if [[ "$calibrate" == 0 ]]; then
    cid=$(docker run -d --pull=never --env-file packaging/fnos/AngeVoice/app/docker/angevoice.env \
        -e ANGEVOICE_MODEL_SOURCE=modelscope -e HF_HUB_OFFLINE=1 -e ANGEVOICE_DEPLOYMENT_PROFILE=cpu \
        -e KOKORO_PROCESS_ISOLATION_ENABLED=true -e KOKORO_API_KEY=auto \
        -e ANGEVOICE_STARTUP_PRELOAD_ENABLED=false -e KOKORO_CACHE_ENABLED=false "$image")
    docker exec "$cid" python3 -c 'import time, socket
for _ in range(90):
    try:
        socket.create_connection(("127.0.0.1", 8000), timeout=2).close()
        break
    except OSError:
        time.sleep(1)
else:
    raise SystemExit("Cold service did not start")'
    docker exec -i "$cid" python3 - < scripts/check_kokoro_cold.py
    docker rm -fv "$cid" >/dev/null
    cid=
fi

# Populate only the model volume. The service starts separately in offline mode.
docker run --rm -i --pull=never -v "$volume:/app/models" \
    -e ANGEVOICE_MODELS_ROOT=/app/models -e ANGEVOICE_MODEL_SOURCE=huggingface \
    -e KOKORO_MODEL_DIR=/app/models/models--hexgrad--Kokoro-82M-v1.1-zh \
    -e MOSS_MODEL_DIR=/app/models/MOSS-TTS-Nano-100M-ONNX \
    -e MOSS_AUDIO_TOKENIZER_MODEL_DIR=/app/models/MOSS-Audio-Tokenizer-Nano-ONNX \
    -e "CALIBRATE_ARM_MING=$calibrate" -e HF_HOME=/app/models/.hf -e HF_HUB_CACHE=/app/models -e HF_HUB_DISABLE_XET=1 \
    --entrypoint python3 "$image" - <<'PY'
import os
import subprocess
from kokoro_tts.config import load_config
from kokoro_tts.model_assets import ModelAssetService

assets = ModelAssetService(load_config())
calibrate = os.environ["CALIBRATE_ARM_MING"] == "1"
for model in (("kokoro",) if calibrate else ("kokoro", "moss", "zipvoice")):
    if not assets.repair(model)["ok"]:
        raise SystemExit(f"Failed to prepare {model}")
for model in (("ming-omni",) if calibrate else ("cosyvoice3", "ming-omni")):
    subprocess.run(["angevoice", "prepare-weights", model, "--source", "huggingface"], check=True)
PY

ws_env=()
# ARM release acceptance uses the documented slow-CPU WS settings. The
# matrix client still enforces the original 300s total/120s PCM-idle
# ceilings for all other ARM models.
if [[ "$calibrate" == 0 && "$(uname -m)" == aarch64 ]] ||
   [[ "$calibrate" == 1 && ${4:-} == ws && ${ARM_MING_SLOW_WS:-0} == 1 ]]; then
    ws_env=(-e ANGEVOICE_WEBSOCKET_STREAM_IDLE_TIMEOUT_SECONDS=600
            -e ANGEVOICE_ENGINE_PROCESS_STREAM_IDLE_TIMEOUT_SECONDS=600)
fi
cid=$(docker run -d "${ws_env[@]}" --pull=never -p 127.0.0.1::8000 -v "$volume:/app/models" \
    -e ANGEVOICE_RUN_MODE=cpu -e ANGEVOICE_DEPLOYMENT_PROFILE=cpu \
    -e ANGEVOICE_MODEL_SOURCE=offline -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
    -e ANGEVOICE_STARTUP_PRELOAD_ENABLED=false -e ANGEVOICE_UPDATE_CHECK_ENABLED=false \
    -e KOKORO_ADMIN_ENABLED=false -e KOKORO_API_KEY=auto -e KOKORO_CACHE_ENABLED=false \
    -e MING_OMNI_STREAMING_ENABLED=true -e ZIPVOICE_DOWNLOAD_ENABLED=false \
    -e MOSS_AUTO_FALLBACK_CPU=false -e ZIPVOICE_AUTO_FALLBACK_CPU=false \
    -e KOKORO_PROCESS_ISOLATION_ENABLED=true -e ZIPVOICE_PROCESS_ISOLATION_ENABLED=true \
    -e MOSS_PROCESS_ISOLATION_ENABLED=true -e MOSS_PROCESS_ISOLATION_PROVIDERS=cpu,cuda "$image")
base="http://$(docker port "$cid" 8000/tcp)"
curl -fs --retry 40 --retry-delay 2 --retry-all-errors --max-time 3 "$base/livez" >/dev/null
API_KEY=$(docker exec "$cid" cat /app/credentials/.angevoice-api-key)
test -n "$API_KEY"
echo "::add-mask::$API_KEY"
export API_KEY SHARED_SMOKE_VOICE=qa-shared
auth="Authorization: Bearer $API_KEY"
text='今天天气很好，我们一起去散步吧。'
curl -fsS --max-time 300 -H "$auth" -H 'Content-Type: application/json' \
    -d "{\"model\":\"kokoro\",\"voice\":\"zm_010\",\"input\":\"$text\",\"response_format\":\"wav\"}" \
    -o "$tmp/qa.wav" "$base/v1/audio/speech"
curl -fsS --max-time 30 -H "$auth" --form-string "voice_id=$SHARED_SMOKE_VOICE" \
    --form-string "name=QA synthetic" --form-string "prompt_text=$text" \
    -F "reference_audio=@$tmp/qa.wav;type=audio/wav" "$base/v1/voice-profiles/shared" |
    python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["profile"]["duration_seconds"] <= 1)'
if [[ $# == 4 ]]; then
    export CALIBRATION_REFERENCE_SHA256
    CALIBRATION_REFERENCE_SHA256=$(sha256sum "$tmp/qa.wav" | cut -c1-64)
    python3 scripts/calibrate_arm_ming.py "$lock" --container "$cid" --case "$4" --out "$out"
else
    python3 scripts/release_audio.py "$lock" --profile cpu --container "$cid" --out "$out"
fi
