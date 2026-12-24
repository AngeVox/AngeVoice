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


@pytest.mark.parametrize("profile,arch", [("cpu", "arm64"), ("cpu", "amd64"), ("gpu", "amd64"),
                                          ("legacy-gpu", "amd64")])
def test_release_cli_applies_deadlines_without_skipping_any_case(matrix, monkeypatch, tmp_path, profile, arch):
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("SHARED_SMOKE_VOICE", "test-voice")
    monkeypatch.setattr(matrix, "preflight", lambda *_: None)
    attempts = []

    def render(base, key, model, params, text, path, *, stream, timeout, stream_idle_timeout, **kw):
        attempts.append((model, "ws" if stream else ("long" if text == matrix.CI_PROMPTS["long"] else "short"),
                         timeout, stream_idle_timeout))
        native = profile != "cpu" and model == "ming-omni"
        provider = ("cpu" if profile == "cpu" else "cuda") if model != "zipvoice" else (
            "cpu_onnx_int8" if profile == "cpu" else "cuda_pytorch")
        rate, channels = matrix.FORMATS[model]
        result = dict(client_timeout_s=timeout, provider=provider, provider_source="worker", fallback=False,
                      seconds=8 if text == matrix.CI_PROMPTS["long"] else 4, rate=rate,
                      channels=[dict(active_ratio=1, clip_ratio=0, longest_silence_s=0, tail_silence_s=0)] * channels,
                      sha256="a" * 64)
        if stream:
            result.update(chunks=2, stream_mode="native" if native else "segmented",
                          declared_stream="native" if native else "segmented", stream_fallback=False,
                          stream_idle_timeout_s=stream_idle_timeout, first_chunk_s=2,
                          max_chunk_gap_s=0.1, done_gap_s=0.1, ws_total_s=2.2, elapsed_s=2.3)
        return result
    monkeypatch.setattr(matrix, "run_case", render)
    assert matrix.main(["--gate", "--models", ",".join(matrix.FORMATS), "--stream",
                        "--release-profile", profile, "--release-arch", arch]) == 0
    expected = []
    for model in matrix.FORMATS:
        for case in ("short", "long", "ws"):
            slow = (profile, arch, model) == ("cpu", "arm64", "ming-omni")
            timeout = {"short": 600, "long": 1800, "ws": 600}[case] if slow else 300
            idle = (600 if slow else 120) if arch == "arm64" and case == "ws" else None
            expected.append((model, case, timeout, idle))
    assert attempts == expected
    summary = json.loads((tmp_path / "run/gate.json").read_text())
    assert summary["passed"] is True and summary["completed"] == 15

    with pytest.raises(SystemExit):
        matrix.parse_plan(["--gate", "--models", "ming-omni", "--release-arch", "arm64"])


@pytest.mark.parametrize("first,extra_gap,terminal,timeout,idle,success", [
    (388, 0.1, True, 600, 600, True),   # Calibrated slow Ming PCM, not progress.
    (301, 0.1, True, 300, 120, False),  # Other ARM model must not exceed original first PCM cap.
    (1, 121, False, 300, 120, False),   # Progress notices cannot refresh the next PCM window.
    (1, 121, True, 300, 120, False),    # Nor the wait for terminal done after PCM.
    (1, 119, False, 300, 120, True),    # A complete stream within those limits remains valid.
])
def test_stream_client_deadline_counts_only_actual_pcm(matrix, monkeypatch, first, extra_gap,
                                                      terminal, timeout, idle, success):
    from contextlib import nullcontext
    from types import SimpleNamespace

    import speech_stream
    import websockets.sync.client

    fmt = dict(sample_rate=44100, channels=1, format="pcm_s16le", request_id="test-id")
    pcm = base64.b64encode(struct.pack("<h", 1000) * 16).decode()
    start = dict(fmt, type="started", stream_mode="segmented")
    audio = dict(fmt, type="audio", index=0, data=pcm)
    done = dict(type="done", total_audio_chunks=1 if terminal else 2)
    events = [(0.1, start), (0.2, {"type": "progress"}), (first, audio),
              (first + extra_gap / 2, {"type": "progress"})]
    if not terminal:
        events.append((first + extra_gap, dict(audio, index=1)))
    events.append((first + extra_gap + 0.01, done))

    now, sent = [0.0], []

    class Socket:
        def send(self, data):
            sent.append(json.loads(data))

        def recv(self, timeout):
            when, event = events.pop(0)
            if when - now[0] >= timeout:
                now[0] += timeout
                raise TimeoutError
            now[0] = when
            return json.dumps(event)

    monkeypatch.setattr(websockets.sync.client, "connect", lambda *a, **kw: nullcontext(Socket()))
    monkeypatch.setattr(speech_stream, "time", SimpleNamespace(monotonic=lambda: now[0]))
    trace = {}
    if success:
        wav, meta = speech_stream.request_stream("http://127.0.0.1", "", "ming-omni", {}, "text",
                                                 trace=trace, timeout=timeout, idle_timeout=idle)
        assert wav and meta["chunks"] == done["total_audio_chunks"]
        assert trace["first_chunk_s"] == first
        assert trace["done_gap_s"] <= idle
        assert trace["ws_total_s"] == round(first + extra_gap + 0.01, 3)
    else:
        with pytest.raises(TimeoutError):
            speech_stream.request_stream("http://127.0.0.1", "", "ming-omni", {}, "text",
                                         trace=trace, timeout=timeout, idle_timeout=idle)
        assert sent[-1] == {"type": "cancel"} and trace["cancel_sent"] is True
        assert trace["chunks"] == (0 if first >= timeout else 1)


def test_arm_ming_long_http_receives_budget_and_still_fails_on_service_error(matrix, monkeypatch, tmp_path):
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("SHARED_SMOKE_VOICE", "test-voice")
    calls = []

    def request(base, path, key, payload=None, *, receipt=None, timeout=300):
        if path == "/stats":
            return 200, b'{"cache_enabled":false}', "application/json"
        if path == "/v1/models":
            return 200, b'{"models":[{"id":"ming-omni","loaded":true,"stream_mode":"segmented"}]}', "application/json"
        assert path == "/v1/audio/speech"
        calls.append(timeout)
        if payload["input"] == matrix.CI_PROMPTS["long"]:
            return 503, b'{"detail":{"code":"worker_draining"}}', "application/json"
        receipt.update(provider="cpu", provider_source="worker", fallback=False)
        data = io.BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setparams((1, 2, 44100, 0, "NONE", 0))
            wav.writeframes(struct.pack("<hh", 5000, -5000) * 44100)
        return 200, data.getvalue(), "audio/wav"

    monkeypatch.setattr(matrix, "request", request)
    assert matrix.main(["--gate", "--models", "ming-omni", "--stream",
                        "--release-profile", "cpu", "--release-arch", "arm64"]) == 1
    assert calls == [600, 1800]
    result = tmp_path / "run"
    short, long = map(json.loads, (result / "metrics.jsonl").read_text().splitlines())
    assert short["review"] == [] and long["status"] == 503
    assert not json.loads((result / "gate.json").read_text())["passed"]
