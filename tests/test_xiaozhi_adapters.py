from __future__ import annotations

import base64
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import wave

import pytest


ADAPTERS = Path(__file__).resolve().parents[1] / "xiaozhi" / "adapters"


@pytest.fixture
def xiaozhi_adapters(monkeypatch):
    """Run the bundled adapters without importing the Xiaozhi server."""
    class ProviderHost:
        def __init__(self, *_):
            self.opus_encoder = SimpleNamespace(sample_rate=16000, channels=1)
            self.conn = None

        def _apply_percentage_params(self, _):
            pass

    logger = SimpleNamespace(bind=lambda **_: SimpleNamespace(info=lambda _: None))
    namespaces = {
        "config.logger": SimpleNamespace(setup_logging=lambda: logger),
        "core.providers.tts.base": SimpleNamespace(TTSProviderBase=ProviderHost),
        "core.providers.tts.dto.dto": SimpleNamespace(
            ContentType=None, InterfaceType=SimpleNamespace(SINGLE_STREAM=None), SentenceType=None,
        ),
        "core.utils.tts": SimpleNamespace(MarkdownCleaner=None),
        "aiohttp": SimpleNamespace(
            WSMsgType=SimpleNamespace(TEXT="text", CLOSED="closed", ERROR="error"),
            ClientTimeout=lambda **kwargs: kwargs, ClientSession=None,
        ),
    }
    for name, module in namespaces.items():
        monkeypatch.setitem(sys.modules, name, module)
    # These scenarios use equal-rate, mono PCM; no conversion backend is needed.
    if sys.version_info >= (3, 13):
        monkeypatch.setitem(sys.modules, "audioop", SimpleNamespace())
    adapters = []
    for filename in ("angevoice_clone", "angevoice_stream"):
        spec = importlib.util.spec_from_file_location(filename, ADAPTERS / f"{filename}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        adapters.append(module)
    return adapters


@pytest.mark.parametrize("mode", ["temporary-reference", "saved-only", "moss-clone"])
async def test_xiaozhi_adapters_select_the_intended_voice(xiaozhi_adapters, monkeypatch, tmp_path, mode):
    clone, stream = xiaozhi_adapters
    pcm = b"\x04\x00" * 16
    reference = tmp_path / "reference.wav"
    with wave.open(str(reference), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(pcm)

    sent_http = []

    class HttpClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def post(self, url, data, files=None, headers=None):
            recording = files["prompt_audio"][1].read() if files else None
            sent_http.append((data, recording))
            return SimpleNamespace(status_code=200, content=b"synthetic response")

    monkeypatch.setattr(clone.httpx, "AsyncClient", HttpClient)
    config = {"model": "zipvoice", "voice": "xiaozhi_zipvoice"}
    if mode != "saved-only":
        config.update(prompt_audio_path=str(reference), prompt_text="临时参考 A")
    if mode == "moss-clone":
        config.update(model="moss", voice="Junhao")
    if mode == "saved-only":
        config["private_voice"] = "profile:zipvoice:saved"

    assert await clone.TTSProvider(config, False).text_to_speak("正文", None) == b"synthetic response"
    body, recording = sent_http[0]
    payload = stream.TTSProvider(config, False)._build_payload("正文")
    if mode == "saved-only":
        assert body["voice"] == payload["voice"] == "profile:zipvoice:saved"
        assert "prompt_audio" not in payload and recording is None
    else:
        assert body["prompt_text"] == payload["prompt_text"] == "临时参考 A"
        assert recording == base64.b64decode(payload["prompt_audio"]["data"]) == reference.read_bytes()
        if mode == "temporary-reference":
            assert "voice" not in body and "voice" not in payload
        else:
            assert body["voice"] == payload["voice"] == "Junhao"


class Socket:
    def __init__(self, frames):
        self.frames = frames
        self.sent = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.closed = True

    async def send_json(self, payload):
        self.sent.append(payload)

    async def __aiter__(self):
        for frame in self.frames:
            yield SimpleNamespace(type="text", data=json.dumps(frame))


@pytest.mark.parametrize("ending,expected", [
    ("done", None),
    ("before_audio_channels", None),
    ("error", "segment failed"),
    ("segment_error", "segment failed"),
    ("cancelled", "已取消"),
    ("disconnect", "完成前断开"),
    ("wrong_count", "完整音频"),
    ("no_audio", "完整音频"),
])
async def test_xiaozhi_stream_only_writes_a_complete_wav(xiaozhi_adapters, monkeypatch, tmp_path, ending, expected):
    _, stream = xiaozhi_adapters
    pcm = b"\x04\x00" * 16
    sample_rate = 24000 if ending == "before_audio_channels" else 16000
    frames = [{"type": "started", "sample_rate": sample_rate, "channels": 1}]
    if ending != "no_audio":
        frames.append({"type": "audio", "data": base64.b64encode(pcm).decode()})
    if ending != "disconnect":
        frames.append({
            "type": ending if ending in {"error", "segment_error", "cancelled"} else "done",
            "message": "segment failed",
            "total_audio_chunks": {"wrong_count": 2, "no_audio": 0}.get(ending, 1),
        })
    sockets = []

    def connect(*args, **kwargs):
        socket = Socket(frames)
        sockets.append(socket)
        return socket

    class Session:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return SimpleNamespace(ws_connect=connect)

        async def __aexit__(self, *_):
            pass

    monkeypatch.setattr(stream.aiohttp, "ClientSession", Session)
    adapter = stream.TTSProvider({"model": "kokoro"}, False)
    if ending == "before_audio_channels":
        # Xiaozhi creates this attribute only when a device opens its audio channels.
        del adapter.opus_encoder
    path = tmp_path / "output.wav"
    if expected is None:
        result = await adapter.text_to_speak("测试", None)
        with wave.open(BytesIO(result), "rb") as audio:
            assert audio.getframerate() == sample_rate
            assert audio.getnchannels() == 1
            assert audio.readframes(17) == pcm
    else:
        path.write_bytes(b"previous file")
        with pytest.raises(RuntimeError, match=expected):
            await adapter.text_to_speak("测试", path)
        assert path.read_bytes() == b"previous file"
    assert sockets[0].closed
    assert sockets[0].sent[0]["text"] == "测试"
