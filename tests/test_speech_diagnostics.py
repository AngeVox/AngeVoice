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


def test_document_diagnostic_is_single_private_and_separate(matrix, tmp_path, monkeypatch):
    source = tmp_path / "private.txt"
    source.write_text("私有测试正文。" * 120, encoding="utf-8")
    args = ["--models", "kokoro", "--diagnose", "document", "--text-file", str(source), "--client-timeout", "2400"]
    for invalid in (args + ["--gate"], args + ["--first-timeout", "1"], args[:-1] + ["0"],
                    ["--models", "kokoro", "--gate", "--client-timeout", "2400"]):
        with pytest.raises(SystemExit):
            matrix.parse_plan(invalid)
    calls = []

    def render(base, key, model, params, text, path, **options):
        calls.append((text, options["timeout"]))
        return {"seconds": 290, "provider": "cpu", "provider_source": "worker", "fallback": False,
                "rate": 24000, "channels": [{"active_ratio": 0.8, "longest_silence_s": 0.2, "clip_ratio": 0, "tail_silence_s": 0}]}

    monkeypatch.setattr(matrix, "preflight", lambda *_: None)
    monkeypatch.setattr(matrix, "run_case", render)
    assert matrix.main(args) == 0
    assert calls == [(source.read_text(encoding="utf-8"), 2400)]
    gate, cases = matrix.parse_plan(["--models", "kokoro", "--gate", "--stream"])
    assert gate.client_timeout == 300 and [case[1] for case in cases] == ["short", "long", "ws"]
    out = tmp_path / "run"
    assert not (out / "gate.json").exists()
    report = (out / "metrics.jsonl").read_text(encoding="utf-8")
    assert "私有" not in report and "private.txt" not in report
    assert json.loads(report)["diagnostic"] is True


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


def test_queue_failure_reports_only_public_codes(matrix, tmp_path, monkeypatch):
    from speech_stream import collect_stream

    trace = {}
    with pytest.raises(ValueError):
        collect_stream([{"type": "progress", "stage": "queued"},
                        {"type": "error", "code": "queue_timeout", "message": "private"}], trace=trace)
    assert trace["stage"] == "ws_queued" and trace["ws_code"] == "queue_timeout"
    assert "first_chunk_s" not in trace and "private" not in json.dumps(trace)
    for body, expected in ((b'{"detail":{"code":"worker_timeout","message":"private"}}', "worker_timeout"),
                           (b'{"detail":{"code":"private"}}', None), (b"<html>private", None)):
        monkeypatch.setattr(matrix, "_render", lambda *args: (504, body, "application/json"))
        report = matrix.run_case("local", "", "kokoro", {}, "test", tmp_path)
        assert report["error"] == "HTTP" and report.get("http_code") == expected
        assert "private" not in json.dumps(report)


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


def test_failure_summary_only_prints_public_codes_and_numeric_metadata(matrix):
    row = {
        "error": "HTTP", "status": 504, "client_timeout_s": 300,
        "elapsed_s": 300.1, "first_chunk_s": 12.5, "chunks": 2,
        "http_code": "worker_timeout", "ws_code": "private-token",
        "initial_state": "cold", "body": "private-text",
        "voice": "private-voice", "seconds": True,
    }
    assert matrix.failure_summary(row) == {
        "status": 504, "client_timeout_s": 300, "elapsed_s": 300.1,
        "first_chunk_s": 12.5, "chunks": 2, "http_code": "worker_timeout",
        "initial_state": "cold",
    }
    assert matrix.failure_summary({"ws_code": "queue_timeout", "initial_state": "warm"}) == {
        "ws_code": "queue_timeout", "initial_state": "warm",
    }
    assert matrix.failure_summary({
        "http_code": ["private"], "ws_code": {"private": "value"},
        "initial_state": "private-state", "elapsed_s": "private-value",
    }) == {}


def test_matrix_logs_public_failure_summary_without_changing_verdict(matrix, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(matrix, "preflight", lambda *_: None)
    monkeypatch.setattr(matrix, "run_case", lambda *a, **kw: {
        "error": "HTTP", "status": 504, "http_code": "worker_timeout",
        "initial_state": "cold", "elapsed_s": 12.5,
    })
    assert matrix.main(["--gate", "--models", "kokoro", "--release-profile", "cpu"]) == 1
    output = capsys.readouterr().out
    assert "worker_timeout" in output and "cold" in output and "12.5" in output
    assert not json.loads((tmp_path / "run/gate.json").read_text())["passed"]
