"""CPU calibration must not substitute for a release or accept changed hardware."""
import json
from pathlib import Path

import pytest


@pytest.mark.parametrize("fault", [None, "oom", "provider", "replaced", "native", "fallback", "no_audio", "http_error"])
def test_real_candidate_is_required_and_never_yields_release_evidence(fault, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import calibrate_arm_ming as tool

    lock = {"tag": "v2.7.3", "revision": "a" * 40, "native_sha256": "f" * 64,
            "images": {p: "sha256:" + str(n) * 64 for n, p in enumerate(("cpu", "gpu", "legacy-gpu"), 1)}}
    target = ("cid", "cfg", "start", {}, "arm64", "http://127.0.0.1:123")
    checks = iter([target, ("other", *target[1:]) if fault == "replaced" else target, target])
    counts = iter([(0, 0), (1, 1) if fault == "oom" else (0, 0), (0, 0), (0, 0)])
    monkeypatch.setattr(tool, "inspect_target", lambda *_: next(checks))
    monkeypatch.setattr(tool, "memory_events", lambda *_: next(counts))
    monkeypatch.setattr(tool.subprocess, "run", lambda *_, **kw: None)
    monkeypatch.setattr(tool, "configured_budgets", lambda *_: {"request_timeout_seconds": 0.0})
    monkeypatch.setattr(tool, "preflight", lambda *_: None)
    monkeypatch.setenv("API_KEY", "private-key")
    monkeypatch.setenv("CALIBRATION_REFERENCE_SHA256", "c" * 64)
    monkeypatch.setenv("SHARED_SMOKE_VOICE", "private-voice")
    calls = []

    def attempt(base, key, model, params, text, path, **kw):
        calls.append(kw)
        row = {"provider_source": "worker", "provider": "cpu" if fault != "provider" else "cuda",
               "fallback": False, "stream_mode": "native" if fault == "native" else "segmented", "declared_stream": "segmented",
               "stream_fallback": fault == "fallback", "chunks": 0 if fault == "no_audio" else 1, "admission_clear": True,
               "seconds": 2.88, "rate": 44100, "channels": [{"active_ratio": .9, "clip_ratio": 0,
                                                             "longest_silence_s": 0, "tail_silence_s": .1}]}
        if fault == "http_error":
            row.update(error="HTTP", status=500)
        return row
    monkeypatch.setattr(tool, "run_case", attempt)
    out = tmp_path / "probe"
    assert tool.calibrate(lock, "container", "ws", out) == int(fault is not None)
    result = json.loads((out / "calibration.json").read_text())
    assert result["diagnostic"] is True and "private-" not in json.dumps(result)
    assert len(calls) == len(result["rows"]) == (1 if fault else 2)
    assert all(c["stream"] and c["diagnostic"] and c["timeout"] == 1080 for c in calls)
    assert set(p.name for p in out.iterdir()) == {"calibration.json"}
