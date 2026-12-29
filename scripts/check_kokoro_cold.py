"""Probe the fnOS first request inside a fresh, isolated CPU container."""
import hashlib
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
import wave

from kokoro_tts.kokoro_assets import default_kokoro_model_dir, managed_kokoro_manifest


def main():
    root = default_kokoro_model_dir()
    manifest = managed_kokoro_manifest()["assets"]
    if any((root / key).exists() for key in manifest):
        raise RuntimeError("Cold probe requires an empty Kokoro cache")
    token = Path("/app/credentials/.angevoice-api-key").read_text().strip()
    request = Request(
        "http://127.0.0.1:8000/v1/audio/speech",
        data=json.dumps(dict(model="kokoro", voice="zm_010", input="你好，欢迎使用语音合成。", response_format="wav")).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=600) as response, wave.open(io.BytesIO(response.read())) as wav:
        if response.status != 200 or wav.getframerate() != 24000 or wav.getnframes() < 12000 or not any(wav.readframes(wav.getnframes())):
            raise RuntimeError("Invalid first synthesis")
        print("Cold Kokoro WAV frames:", wav.getnframes())
    for key, digest in manifest.items():
        with (root / key).open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise RuntimeError(f"Invalid asset: {key}")
    print("Verified Kokoro files:", len(manifest))


if __name__ == "__main__":
    main()
