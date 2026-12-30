import io
import logging

from kokoro_tts import synthesis_log
from kokoro_tts.native_stderr import NOTICE, forward


def test_exact_notice_once_and_faults_intact():
    error = b"CUDA error: out of memory\n"
    line = NOTICE + b"\n"
    tail = b"x" * 65536 + line + b"\xff" + line + b"last"
    out = io.BytesIO()
    forward(io.BytesIO(line * 200 + error + line + error + tail), out)
    assert out.getvalue() == line + error * 2 + tail


def test_progress_and_privacy(caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    now = 0
    monkeypatch.setattr(synthesis_log.time, "perf_counter", lambda: now)
    synthesis_log.lifecycle("private-id", "queued", dict(model="kokoro", chars=12, voice="private"))
    report = synthesis_log.WorkerProgress("kokoro", True)
    for _ in range(1000):
        report.poll(audio=True)
    assert len(caplog.records) == 2
    now = 31
    report.poll()
    assert "音频块=1000" in caplog.text
    synthesis_log.lifecycle("private-id", "error", dict(status_code=500, error="private"))
    assert "private" not in caplog.text
    assert "500" in caplog.text
    assert caplog.records[-1].levelno == logging.WARNING
