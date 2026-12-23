"""Entry-point regressions with deterministic audio instead of model weights."""

import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import wave

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from kokoro_tts import moss_engine, reference_profiles
from kokoro_tts.config import TTSConfig
from kokoro_tts.engine import TTSEngine
from kokoro_tts.moss.runtime import analyze_waveform
from kokoro_tts.server import create_app


def _cfg(tmp_path, model, **options):
    return TTSConfig(
        enabled_models=[model], default_model=model, model_dir=tmp_path / "models",
        zipvoice_profiles_dir=tmp_path / "zipvoice", output_dir=tmp_path / "outputs",
        runtime_config_file=tmp_path / "runtime.json", credentials_dir=tmp_path / "credentials",
        model_idle_timeout_seconds=0, startup_preload_enabled=False, model_source="offline",
        angevoice_tn_engine="off", request_timeout_seconds=15, max_concurrent_requests=1, **options,
    )


def _wav(level=1000):
    buffer = BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        output.writeframes(np.full(6000, level, dtype="<i2").tobytes())
    return buffer.getvalue()


def _frames(socket):
    for _ in range(30):
        frame = socket.receive_json()
        assert frame["type"] not in {"error", "segment_error", "cancelled"}, frame
        if frame["type"] != "progress":
            yield frame
        if frame["type"] == "done":
            return
    pytest.fail("no terminal frame")


@pytest.mark.parametrize("transport", ["http", "ws"])
def test_zipvoice_queued_request_keeps_its_recording_and_transcript(tmp_path, monkeypatch, transport):
    cfg = _cfg(tmp_path, "zipvoice", zipvoice_process_isolation_enabled=False)
    app = create_app(cfg)
    state = app.state.angevoice
    calls = []
    queued = Event()
    mark_request = state.mark_request

    def mark(request_id, status, **extra):
        mark_request(request_id, status, **extra)
        if status == "queued":
            queued.set()

    def render(**kwargs):
        recording = Path(kwargs["prompt_audio_path"])
        calls.append((kwargs["prompt_text"], hashlib.sha256(recording.read_bytes()).hexdigest(), recording))
        return _wav()

    def save(client, level, text, version=None):
        fields = {"voice_id": "demo", "prompt_text": text}
        if version is not None:
            fields["replace_version"] = version
        response = client.post("/v1/voice-profiles/zipvoice", data=fields,
                               files={"reference_audio": ("ref.wav", _wav(level), "audio/wav")})
        assert response.status_code == 200, response.text
        return response.json()["profile"]

    monkeypatch.setattr(state, "mark_request", mark)
    request = {"model": "zipvoice", "voice": "demo"}
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        a = save(client, 1000, "原录音对应的文字。")
        engine = state.model_manager.get_engine("zipvoice", load=False)
        engine.runtime = SimpleNamespace(loaded=True, sample_rate=24000, last_metrics={}, synthesize=render)
        client.portal.call(state.tts_semaphore.acquire)

        def replace_twice():
            try:
                assert queued.wait(4)
                b = save(client, 2000, "改后的录音文字。", a["edit_version"])
                return save(client, 3000, "最终的录音文字。", b["edit_version"])
            finally:
                client.portal.call(state.tts_semaphore.release)

        if transport == "http":
            future = pool.submit(client.post, "/v1/audio/speech", json={**request, "input": "请读这一句。"})
            c = replace_twice()
            assert future.result(timeout=8).status_code == 200
        else:
            with client.websocket_connect("/ws/v1/tts") as socket:
                socket.send_json({**request, "text": "请读这一句。这是第二句。"})
                c = replace_twice()
                assert [f["type"] for f in _frames(socket)] == ["started", "audio", "audio", "done"]
                assert socket.receive()["type"] == "websocket.close"

        assert len(calls) == (1 if transport == "http" else 2)
        assert all((text, digest) == (a["prompt_text"], a["reference_audio_sha256"]) for text, digest, _ in calls)
        assert all(not path.exists() for _, _, path in calls)
        assert [p.stem for p in (cfg.zipvoice_profiles_dir / "demo").glob("*.wav")] == [c["reference_audio_sha256"]]
        assert client.post("/v1/audio/speech", json={**request, "input": "请读这一句。"}).status_code == 200
        assert calls[-1][:2] == (c["prompt_text"], c["reference_audio_sha256"])


def test_zipvoice_legacy_layout_and_failed_commit_keep_last_good_profile(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, "zipvoice")
    store = create_app(cfg).state.angevoice.zipvoice_profiles
    saved = store.save(voice_id="old", prompt_text="原始文字。", audio_bytes=_wav())
    folder = store.root / "old"
    original = folder / "reference.wav"
    meta = folder / "profile.json"
    assert "reference_audio_storage" not in saved
    saved.pop("edit_version")
    meta.write_text(json.dumps(saved), encoding="utf-8")
    baseline, content = store.load_snapshot("old", max_bytes=100000)
    assert baseline["reference_audio_path"] == str(original)
    assert content == _wav()

    def fail(*args):
        raise OSError("injected metadata write failure")

    with monkeypatch.context() as fault:
        fault.setattr(reference_profiles, "_write_profile", fail)
        with pytest.raises(OSError):
            store.save(voice_id="old", prompt_text="新文字。", audio_bytes=_wav(2000),
                       create_only=False, replace_version=baseline["edit_version"])
        with pytest.raises(OSError):
            store.save(voice_id="new", prompt_text="新文字。", audio_bytes=_wav(2000))
    assert store.load_snapshot("old", max_bytes=100000) == (baseline, content)
    assert store.verify("old")["ready"]
    assert not (store.root / "new").exists()
    assert sorted(p.name for p in folder.iterdir()) == ["profile.json", "reference.wav"]
    assert store.save(voice_id="new", prompt_text="新文字。", audio_bytes=_wav(2000))


@pytest.mark.parametrize("phone_count", [509, 510, 511, 1001])
def test_kokoro_http_and_ws_keep_the_complete_phone_sequence(tmp_path, monkeypatch, phone_count):
    cfg = _cfg(tmp_path, "kokoro", cache_enabled=False)
    engine = TTSEngine(cfg)
    heard = []
    phones = ("ㄕㄨ1" * 400)[:phone_count - 1] + "."

    class Mandarin:
        def g2p(self, text):
            return phones, None

        def generate_from_tokens(self, block, *, voice, speed):
            assert len(block) <= 510
            heard.append(block)
            yield SimpleNamespace(audio=np.full(800, 0.2, dtype=np.float32))

    engine._zh_pipeline, engine._loaded, engine._device = Mandarin(), True, "cpu"
    monkeypatch.setattr(engine, "_resolve_voice_for_pipeline", lambda voice: voice)
    with TestClient(create_app(cfg, engine=engine)) as client:
        response = client.post("/v1/audio/speech", json={"model": "kokoro", "input": "故事到这里结束。"})
        assert response.status_code == 200 and response.content.startswith(b"RIFF")
        assert "".join(heard) == phones
        heard.clear()
        with client.websocket_connect("/ws/v1/tts") as socket:
            socket.send_json({"model": "kokoro", "text": "故事到这里结束。"})
            assert [f["type"] for f in _frames(socket)] == ["started", "audio", "done"]
        assert "".join(heard) == phones


class _MossRuntime:
    codec_meta = {"codec_config": {"sample_rate": 24000, "channels": 1}}
    sessions = {}

    def __init__(self):
        self.manifest = {"generation_defaults": {}}

    def resolve_prompt_audio_codes(self, **kwargs):
        return [[1]]

    def prepare_synthesis_text(self, text, **kwargs):
        return {"text": text}

    def split_voice_clone_text(self, text, **kwargs):
        return [text]

    def synthesize_single_chunk(self, *, streaming, **kwargs):
        return {"waveform": (0.4 if streaming else 0.2) * np.sin(np.arange(3000) * np.pi / 24)}


def _moss_runtime_factory(config, provider):
    engine = moss_engine.MossNanoEngine(config, execution_provider=provider, process_isolation=False)
    engine._create_runtime = lambda _provider: _MossRuntime()
    return engine


@pytest.mark.parametrize("isolated", [False, True])
def test_moss_warm_http_cache_and_ws_use_the_saved_config(tmp_path, monkeypatch, isolated):
    auth = ("local-test-admin", "local-test-password")
    monkeypatch.setenv("ANGEVOICE_ADMIN_USERNAME", auth[0])
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", auth[1])
    cfg = _cfg(tmp_path, "moss", admin_enabled=True, cache_enabled=True, moss_quality_gate_enabled=False,
               moss_process_isolation_enabled=isolated, moss_process_isolation_providers="cpu",
               moss_output_gain=0.9, moss_output_peak_normalize_enabled=False, moss_output_edge_fade_ms=0.0)
    app = create_app(cfg)
    state = app.state.angevoice
    monkeypatch.setattr(moss_engine, "_create_moss_worker_engine", _moss_runtime_factory)
    with TestClient(app) as client:
        adapter = state.model_manager.get_engine("moss", load=False)
        if not isolated:
            monkeypatch.setattr(adapter._engine, "_create_runtime", lambda _provider: _MossRuntime())

        def speech(text):
            response = client.post("/v1/audio/speech", json={"model": "moss", "input": text})
            assert response.status_code == 200, response.text
            return np.max(sf.read(BytesIO(response.content))[0])

        assert speech("缓存里的这一句。") == pytest.approx(0.36, abs=0.01)
        assert speech("缓存里的这一句。") == pytest.approx(0.36, abs=0.01)
        worker = adapter._engine._process_client
        worker_pid = worker.pid if worker else None
        changed = client.patch("/admin/api/config", auth=auth, json={
            "moss_output_gain": 0.4, "moss_realtime_streaming_decode": False,
            "moss_stream_prebuffer_seconds": 1.0,
        })
        assert changed.status_code == 200, changed.text
        assert not changed.json()["model_rebuild_required"]
        assert speech("缓存里的这一句。") == pytest.approx(0.08, abs=0.01)
        assert speech("无缓存的新句子。") == pytest.approx(0.08, abs=0.01)
        with client.websocket_connect("/ws/v1/tts") as socket:
            socket.send_json({"model": "moss", "text": "流式使用已保存的新设置。"})
            start, audio, done = list(_frames(socket))
            assert start["recommended_prebuffer_seconds"] == 1.0
            data = np.frombuffer(base64.b64decode(audio["data"]), dtype="<i2")
            assert data.max() / 32767 == pytest.approx(0.08, abs=0.01)
            assert done["type"] == "done"
        assert adapter is state.model_manager.get_engine("moss", load=False)
        if isolated:
            assert adapter._engine._process_client.pid == worker_pid


def test_moss_quality_gate_rejects_nonfinite_samples_before_normalization():
    assert not analyze_waveform(np.array([0.2, np.nan, np.inf, -0.2]), 24000, max_clip_ratio=0.02)["ok"]
