"""发行 smoke 的真实 HTTP 边界，不加载模型或访问公网。"""

import io
import json
import os
from pathlib import Path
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
    ],
)
def test_smoke_checks_http_status_and_audio_instead_of_filenames(
    mode, audio_response, key, expected, tmp_path
):
    calls = []
    samples = io.BytesIO()
    with wave.open(samples, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x01\x00" * 2400)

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
        assert calls and list(tmp_path.glob("*.wav"))
        assert json.loads(result.stdout)["model_inference_checked"] is True
    else:
        assert not list(tmp_path.glob("*.wav"))
