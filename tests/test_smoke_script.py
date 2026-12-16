"""发行 smoke 的真实 HTTP 边界，不加载模型或访问公网。"""

import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.mark.parametrize(
    ("mode", "audio_response", "key", "expected"),
    [
        ("api", "valid", "synthetic-smoke-key", 0),
        ("synthesis", "valid", "synthetic-smoke-key", 0),
        ("synthesis", "json", "synthetic-smoke-key", 1),
        ("synthesis", "mislabelled_json", "synthetic-smoke-key", 1),
        ("synthesis", "truncated", "synthetic-smoke-key", 1),
        ("synthesis", "unauthorized", "synthetic-smoke-key", 1),
        ("api", "valid", "wrong-key", 1),
        ("quality", "valid", "synthetic-smoke-key", 0),
        ("quality", "silent", "synthetic-smoke-key", 1),
        ("quality", "dc", "synthetic-smoke-key", 1),
        ("quality", "clipped", "synthetic-smoke-key", 1),
        ("quality", "gap", "synthetic-smoke-key", 1),
        ("quality", "wrong_rate", "synthetic-smoke-key", 1),
        ("quality", "too_short", "synthetic-smoke-key", 1),
    ],
)
def test_smoke_checks_http_status_and_audio_instead_of_filenames(
    mode, audio_response, key, expected, tmp_path
):
    calls = []
    samples = io.BytesIO()
    tone = b"".join(struct.pack("<h", int(5000 * math.sin(i * math.pi / 60))) for i in range(120)) * 200
    audio = {
        "silent": bytes(96000), "dc": b"\x00\x10" * 48000, "too_short": tone,
        "clipped": b"\xff\x7f\x00\x80" * 24000, "gap": tone + bytes(96000) + tone,
    }.get(audio_response, tone * 2)
    with wave.open(samples, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000 if audio_response == "wrong_rate" else 24000)
        wav.writeframes(audio)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, b'{"status":"idle"}')
            elif self.headers.get("Authorization") != "Bearer synthetic-smoke-key":
                self.reply(401, b'{"detail":"unauthorized"}')
            else:
                self.reply(200, b"{}")

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Authorization") != "Bearer synthetic-smoke-key":
                self.reply(401, b'{"detail":"unauthorized"}')
                return
            try:
                data = json.loads(body)
            except (ValueError, RecursionError):
                self.reply(400, b'{"detail":"invalid json"}')
                return
            if isinstance(data.get("text_normalization"), list):
                self.reply(400, b"{}")
                return
            if data.get("response_format") == "invalid" or data.get("speed", 1) == 5:
                self.reply(422, b"{}")
                return
            calls.append(self.path)
            if audio_response == "unauthorized":
                self.reply(401, b'{"detail":"unauthorized"}')
            elif audio_response == "json":
                self.reply(200, b'{"detail":"not audio"}')
            elif audio_response == "mislabelled_json":
                self.reply(200, b'{"detail":"not audio"}', "audio/wav")
            elif audio_response == "truncated":
                self.reply(200, samples.getvalue()[:-20], "audio/wav")
            elif data.get("response_format") == "pcm":
                self.reply(200, b"\x01\x00" * 100, "application/octet-stream")
            elif mode == "quality" and len(calls) == 2:
                second = io.BytesIO()
                with wave.open(second, "wb") as wav:
                    wav.setparams((1, 2, 24000, 0, "NONE", ""))
                    wav.writeframes(tone * 8)
                self.reply(200, second.getvalue(), "audio/wav")
            else:
                self.reply(200, samples.getvalue(), "audio/wav")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = dict(os.environ, BASE_URL=f"http://127.0.0.1:{server.server_port}",
               API_KEY=key, SMOKE_MODE=mode, OUT_DIR=str(tmp_path))
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/smoke_test.py")],
            env=env, capture_output=True, text=True, timeout=30,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert result.returncode == expected, result.stdout + result.stderr
    assert key not in result.stdout + result.stderr
    if mode == "api":
        assert not calls
        assert not list(tmp_path.iterdir())
    elif expected == 0:
        if mode == "quality":
            assert json.loads(result.stdout)["audio"]["long"]["seconds"] == 8
        assert calls and list(tmp_path.glob("*.wav"))
        assert json.loads(result.stdout)["model_inference_checked"] is True
    else:
        assert not list(tmp_path.glob("*.wav"))


def test_matrix_preserves_failed_cases_and_checks_both_channels(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import speech_matrix as matrix

    for model in ("ZIPVOICE", "COSYVOICE3"):
        monkeypatch.setenv(model + "_SMOKE_VOICE", "private-voice")
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "run"))
    calls = []

    def respond(base, path, key, payload=None, *, receipt=None):
        if receipt is not None:
            receipt.update(provider="cuda", provider_source="worker", fallback=False)
        if path == "/v1/models":
            models = [{"id": calls[-1]["model"], "actual_provider": "cuda"}]
            return 200, json.dumps({"models": models}), "application/json"
        calls.append(payload)
        if len(calls) == 1:
            return 503, "private-voice", "application/json"
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 48000, 0, "NONE", ""))
            right = 0 if len(calls) == 2 else 5000
            wav.writeframes(struct.pack("<hhhh", 5000, right, -5000, -right) * 4800)
        return 200, audio.getvalue(), "audio/wav"

    monkeypatch.setattr(matrix, "request", respond)
    assert matrix.main([]) == 1
    report = (tmp_path / "run" / "metrics.jsonl").read_text()
    assert "private-voice" not in report
    rows = [json.loads(line) for line in report.splitlines()]
    assert len({(r["model"], r["case"]) for r in rows}) == len(calls) == 20
    assert [r["error"] for r in rows if "error" in r] == ["HTTP", "inactive_channel"]
    assert calls[-1]["model"] == "cosyvoice3"
    assert rows[-1]["seconds"] == 0.2
    assert rows[-1]["provider"] == "cuda"
