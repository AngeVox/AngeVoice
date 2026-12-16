"""Isolated request ownership and privacy at the matrix CLI boundary."""

import io
import json
from pathlib import Path
import wave

import pytest


@pytest.fixture
def matrix(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import speech_matrix

    monkeypatch.setenv("OUT_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("SHARED_SMOKE_VOICE", "private-voice")
    monkeypatch.setenv("API_KEY", "private-token")
    return speech_matrix


def test_diagnostic_never_substitutes_for_a_gate(matrix):
    for args in (["--gate", "--diagnose", "ws"], ["--gate", "--first-timeout", "3"],
                 ["--diagnose", "short", "--first-timeout", "301"], ["--diagnose", "ws", "--stream"]):
        with pytest.raises(SystemExit):
            matrix.parse_plan(["--models", "kokoro", *args])


@pytest.mark.parametrize("match,lag", [(True, 0), (True, 2), (False, 0)])
def test_retry_same_body_only_after_matching_terminal_and_idle(matrix, monkeypatch, tmp_path, match, lag):
    from types import SimpleNamespace
    import smoke_test
    import speech_lifecycle

    clock = SimpleNamespace(monotonic=iter(range(1000)).__next__, sleep=lambda _: None)
    monkeypatch.setattr(speech_lifecycle, "time", clock)
    polls = 0

    renders, cancels = [], []
    state = "running"

    def dispatch(req, timeout):
        nonlocal state, polls
        url = req.selector
        response = io.BytesIO()
        response.status, response.headers = 200, {"X-AngeVoice-Provider": "private-value"}
        if url == "/stats":
            data = {"cache_enabled": False}
        elif url == "/v1/models":
            data = {"models": [{"id": "cosyvoice3", "loaded": bool(renders), "active_count": 0}]}
        elif url == "/v1/audio/speech":
            renders.append((req.get_header("X-client-request-id"), req.data, timeout))
            if len(renders) == 1:
                raise TimeoutError("private-data")
            assert state == "cancelled"
            state = "done"
            with wave.open(response, "wb") as audio:
                audio.setparams((1, 2, 24000, 0, "NONE", ""))
                audio.writeframes(b"\x11\x11\xef\xee" * 24000)
            response.headers = {"X-AngeVoice-Provider": "cpu", "X-AngeVoice-Provider-Source": "worker",
                                "X-AngeVoice-Fallback": "false", "Content-Type": "audio/wav"}
            data = None
        elif url == "/requests":
            polls += 1
            data = {"requests": [{"id": renders[-1][0] if match and polls > lag else "private-other",
                                  "model": "cosyvoice3", "status": state, "voice": "private-voice"}]}
        else:
            assert match and polls > lag
            cancels.append(url)
            state = "cancelled"
            data = {"request_id": renders[0][0], "known": True, "status": "cancelling"}
        if data is not None:
            response.write(json.dumps(data).encode())
        response.seek(0)
        return response

    monkeypatch.setattr(smoke_test, "urlopen", dispatch)
    assert matrix.main(["--models", "cosyvoice3", "--diagnose", "short", "--first-timeout", "2"]) == 1
    out = tmp_path / "run"
    assert not (out / "gate.json").exists()
    report = (out / "metrics.jsonl").read_text()
    assert "private-" not in report and renders[0][0] not in report
    first, second = map(json.loads, report.splitlines())
    assert first["client_timeout"] and first["initial_state"] == "cold"
    assert first["stage"] == "http_headers" and first["admission_clear"] is match
    if not match:
        assert polls == 4 and first["observation_error"] == "request_not_seen"
        assert len(renders) == 1 and not cancels and second["attempted"] is False
        return
    assert cancels == [f"/v1/audio/requests/{renders[0][0]}/cancel"]
    assert first["server_state"] == "cancelled" and first["cancel_sent"] is True
    assert renders[0][0] != renders[1][0] and renders[0][1] == renders[1][1]
    assert [r[2] for r in renders] == [2, 300]
    assert second["initial_state"] == "warm" and second["seconds"] == 2 and "error" not in second


def test_ws_first_chunk_is_not_metadata_or_progress(matrix):
    from speech_stream import collect_stream

    fmt = {"format": "pcm_s16le", "sample_rate": 24000, "channels": 1}
    events = [dict(fmt, type="started", stream_mode="segmented"), {"type": "progress"}]
    trace = {}
    with pytest.raises(ValueError):
        collect_stream(events + [{"type": "error", "message": "流式合成等待音频超时（120s）"}], trace=trace)
    assert trace["ws_code"] == "server_audio_timeout" and trace["stage"] == "ws_wait_audio"
    assert "first_chunk_s" not in trace and trace["progress"] == 1 and trace["chunks"] == 0
    trace = {}
    with pytest.raises(ValueError):
        collect_stream(events + [dict(fmt, type="audio", data="AAE=", index=0),
                                 {"type": "segment_error", "message": "private-result", "code": "private-code"}],
                       trace=trace)
    assert trace["ws_event"] == "segment_error" and trace["first_chunk_s"] >= trace["started_s"]
    assert trace["chunks"] == 1 and "private-" not in json.dumps(trace)


def test_release_stops_at_first_wrong_device(matrix, tmp_path, monkeypatch):
    attempts = []
    monkeypatch.setattr(matrix, "preflight", lambda *args: None)
    monkeypatch.setattr(matrix, "gate_flags", lambda *args: [])

    def render(*args, **kwargs):
        attempts.append(args[2])
        return dict(provider_source="worker", provider="cpu", fallback=False)

    monkeypatch.setattr(matrix, "run_case", render)
    assert matrix.main(["--gate", "--models", "kokoro,moss", "--release-profile", "legacy-gpu"]) == 1
    assert attempts == ["kokoro"]
    report = tmp_path / "run"
    assert json.loads((report / "metrics.jsonl").read_text())["error"] == "unexpected_worker_or_stream"
    assert not json.loads((report / "gate.json").read_text())["passed"]
