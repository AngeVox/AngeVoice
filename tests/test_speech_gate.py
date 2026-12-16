"""Exercise release verdicts with local PCM; the CLI itself requires a real service."""

import base64
import io
import json
from pathlib import Path
import struct
import wave

import pytest


@pytest.fixture
def matrix(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import speech_matrix

    return speech_matrix


def test_gate_requires_explicit_uncached_targets(matrix, monkeypatch, tmp_path):
    for targets in ("", "unknown", "kokoro,kokoro"):
        with pytest.raises(SystemExit) as exc:
            matrix.main(["--gate", "--models", targets])
        assert exc.value.code != 0
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "cached"))
    monkeypatch.setattr(matrix, "request", lambda *_: (200, '{"cache_enabled":true}', "application/json"))
    assert matrix.main(["--gate", "--models", "kokoro"]) == 1
    assert json.loads((tmp_path / "cached/gate.json").read_text())["completed"] == 0


def test_gate_checks_actual_waveform_and_reports_every_target(matrix, monkeypatch, tmp_path):
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("SHARED_SMOKE_VOICE", "private-test-id")
    monkeypatch.setenv("API_KEY", "private-key")

    def respond(base, path, key, payload=None, *, receipt=None):
        if receipt is not None:
            receipt.update(provider="cpu", provider_source="worker", fallback=False)
        if path == "/stats":
            return 200, '{"cache_enabled":false}', "application/json"
        if path == "/v1/models":
            return 200, '{"models":[{"id":"kokoro"},{"id":"moss"}]}', "application/json"
        model = payload["model"]
        if model == "zipvoice":
            return 503, "private-test-id", "application/json"
        long = payload["input"] == matrix.CI_PROMPTS["long"]
        # Kokoro is valid. MOSS has a silent tail on the right, then a truncated long probe.
        rate, channels = (24000, 1) if model == "kokoro" else (48000, 2)
        seconds = (8 if model == "kokoro" else 6) if long else 4
        data = struct.pack("<hh", 5000, -5000) * (rate * seconds // 2)
        if channels == 2:
            frame = struct.pack("<hhhh", 5000, 5000, -5000, -5000)
            tail = 0 if long else int(1.2 * rate / 2)
            data = frame * (seconds * rate // 2 - tail) + struct.pack("<hhhh", 5000, 0, -5000, 0) * tail
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setparams((channels, 2, rate, 0, "NONE", ""))
            wav.writeframes(data)
        return 200, out.getvalue(), "audio/wav"

    monkeypatch.setattr(matrix, "request", respond)
    assert matrix.main(["--gate", "--models", "kokoro,moss,zipvoice"]) == 1
    contents = (tmp_path / "run/metrics.jsonl").read_text()
    assert "private-" not in contents
    rows = [json.loads(line) for line in contents.splitlines()]
    assert [row.get("error") for row in rows] == [None, None, "quality", "quality", "HTTP", "HTTP"]
    assert rows[2]["review"] == ["silent_tail"]
    assert rows[3]["review"] == ["shortened_long"]
    assert json.loads((tmp_path / "run/gate.json").read_text())["failed"] == 4

    monkeypatch.setenv("OUT_DIR", str(tmp_path / "kokoro"))
    assert matrix.main(["--gate", "--models", "kokoro"]) == 0
    summary = json.loads((tmp_path / "kokoro/gate.json").read_text())
    assert summary["passed"] and summary["completed"] == 2 and summary["models"] == ["kokoro"]


def test_stream_requires_ordered_aligned_pcm_and_terminal_count(matrix):
    from speech_stream import collect_stream

    fmt = dict(sample_rate=44100, channels=1, format="pcm_s16le")
    start = dict(fmt, type="started", stream_mode="native")
    pcm = struct.pack("<hh", 1000, -1000) * 22050
    chunk = dict(fmt, type="audio", index=0, data=base64.b64encode(pcm).decode())
    done = dict(type="done", total_audio_chunks=1)
    wav, meta = collect_stream([{"type": "progress"}, start, chunk, done])
    with wave.open(io.BytesIO(wav)) as audio:
        assert audio.readframes(44100) == pcm and meta["chunks"] == 1
    for bad in (dict(chunk, index=1), dict(chunk, sample_rate=24000),
                dict(chunk, data="AA=="), {"type": "cancelled"}, {"type": "segment_error"}):
        with pytest.raises(ValueError):
            collect_stream([start, bad, done])
    for ending in ([], [dict(done, total_audio_chunks=2)]):
        with pytest.raises(ValueError):
            collect_stream([start, chunk, *ending])


def test_audio_gate_rejects_catalog_only_or_unknown_provider(matrix):
    result = {"seconds": 3, "rate": 24000, "channels": [{"tail_silence_s": 0, "active_ratio": 1,
                                          "longest_silence_s": 0, "clip_ratio": 0}],
              "provider": "cuda", "fallback": False}
    for variant in [result, {**result, "provider": None, "provider_source": "worker"}]:
        assert "missing_worker_evidence" in matrix.gate_flags("kokoro", "short", variant, {})
