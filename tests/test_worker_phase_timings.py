"""Opt-in cold tracing cannot disclose diagnostic payloads or change load failure semantics."""
import json

import pytest

from kokoro_tts.workers import phase_timings as timings


def test_private_spans_are_filtered_and_measure_only_the_selected_engine(monkeypatch):
    records = []
    monkeypatch.setattr(timings._log, "info", records.append)
    monkeypatch.delenv("ANGEVOICE_TRACE_COLD_START_MODEL", raising=False)
    with timings.phase_span("ming-omni", "child_load"):
        pass
    monkeypatch.setenv("ANGEVOICE_TRACE_COLD_START_MODEL", "ming-omni")
    with timings.phase_span("other", "child_load"), timings.phase_span("ming-omni", "private input"):
        pass
    assert records == []
    with timings.phase_span("ming-omni", "child_load"):
        pass
    row = json.loads(records[0])
    assert set(row) == {"event", "phase", "pid", "ppid", "start_ns", "duration_ns", "ok"}
    assert row["event"] == "angevoice.phase.v1" and row["phase"] == "child_load"
    assert row["duration_ns"] >= 0 and row["ok"] is True
    assert len(records) == 1


def test_original_failure_preserved_and_payload_redacted_even_if_sink_fails(monkeypatch):
    records = []
    monkeypatch.setenv("ANGEVOICE_TRACE_COLD_START_MODEL", "ming-omni")
    monkeypatch.setattr(timings._log, "info", records.append)
    failure = ValueError("not for logs")
    with pytest.raises(ValueError) as got:
        with timings.phase_span("ming-omni", "child_load"):
            raise failure
    assert got.value is failure
    assert "not for logs" not in records[0] and json.loads(records[0])["ok"] is False

    def broken_sink(_msg):
        raise OSError("broken")

    monkeypatch.setattr(timings._log, "info", broken_sink)
    with timings.phase_span("ming-omni", "child_load"):
        pass
    with pytest.raises(ValueError) as got:
        with timings.phase_span("ming-omni", "child_load"):
            raise failure
    assert got.value is failure
