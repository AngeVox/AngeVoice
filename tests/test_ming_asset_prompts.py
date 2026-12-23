"""Public Ming asset controls reach the renderer; pure assets never run speech normalization."""
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from kokoro_tts.config import TTSConfig
from kokoro_tts.engines.adapters.ming_omni import _Worker
from kokoro_tts.engines.audiocpp import FloatPCM
from kokoro_tts.server import create_app


@pytest.fixture
def routes(tmp_path, monkeypatch):
    cfg = TTSConfig(model_source="offline", enabled_models=["kokoro", "ming-omni"],
                    cache_enabled=True, output_dir=tmp_path)
    with TestClient(create_app(config=cfg)) as client:
        state = client.app.state.angevoice
        adapter = state.model_manager.get_engine("ming-omni", load=False)
        worker = _Worker(adapter.settings, cfg)
        renders = []
        def render(text, *, options, reference):
            renders.append((text, dict(options)))
            return FloatPCM(np.ones(20, dtype=np.float32).tobytes(), 44100, 1)
        worker.model = SimpleNamespace(
            runtime=SimpleNamespace(supports_ming_scene_speaker_only=lambda: True,
                                    supports_ming_music_budget=lambda: True),
            get_session=lambda **kw: SimpleNamespace(render=render),
        )
        def request(cmd, payload, **kw):
            assert cmd == "synthesize_array"
            return worker.synthesize_array(**payload)
        monkeypatch.setattr(adapter._worker, "request", request)
        monkeypatch.setattr(adapter, "load", lambda: None)
        monkeypatch.setattr(state.model_manager, "borrow", lambda _: nullcontext(adapter))
        yield client, renders


def test_asset_sound_override_is_opt_in_and_has_own_cache_key(routes):
    client, renders = routes
    base = {"model": "ming-omni", "input": "窗外 120 BPM 的鸟鸣"}
    def call(**params):
        return client.post("/v1/audio/speech", json={**base, "engine_params": {"omni_mode": "sound", **params}})
    assert call().content[:4] == b"RIFF"
    assert call(omni_sound_english=" birds outside ").content[:4] == b"RIFF"
    assert call(omni_sound_english="birds outside").status_code == 200
    assert call(omni_sound_english="  ").status_code == 200
    assert [t for t, _ in renders] == [base["input"], "birds outside"]
    assert renders[1][1]["guidance_scale"] == "4.5"


def test_structured_music_form_and_original_json(routes):
    client, renders = routes
    base = {"model": "ming-omni", "text": "摇滚", "omni_mode": "music"}
    assert client.post("/api/tts", json=base).status_code == 200
    assert renders[-1][0] == ("Genre: 摇滚. Mood: Follow the description. Instrument: Follow the description. "
                              "Theme: Instrumental only. Duration: 30s.")
    fields = dict(omni_music_genre="电子舞曲.", omni_music_mood="自信 / 坚定", omni_music_instrument="架子鼓",
                  omni_music_theme="节日", omni_music_duration_seconds="20")
    assert client.post("/api/tts", data={**base, **fields}).status_code == 200
    assert renders[-1][0] == " Genre: 电子舞曲. Mood: 自信 / 坚定. Instrument: 架子鼓. Theme: 节日. Duration: 20s."
    assert renders[-1][1]["max_tokens"] == "63"
    assert client.post("/api/tts", data={**base, "omni_music_mood": "放松"}).status_code == 200
    assert renders[-1][0] == " Genre: 摇滚. Mood: 放松. Instrument:  Theme:  Duration: 30s."


@pytest.mark.parametrize("mode,extra", [
    ("music", {"omni_sound_english": "birds"}), ("sound", {"omni_music_mood": "upbeat"}),
    ("speech_sound", {"omni_sound_english": "birds"}), ("speech", {"omni_music_genre": "rock"}),
    ("sound", {"omni_sound_english": "a<b"}), ("music", {"omni_music_theme": "a\x00b"}),
    ("music", {"omni_music_duration_seconds": 31}), ("music", {"omni_music_duration_seconds": False}),
    ("music", {"omni_music_duration_seconds": 1.5}), ("sound", {"omni_sound_english": "x"*241}),
])
def test_invalid_asset_fields_are_rejected_before_work(routes, mode, extra):
    client, renders = routes
    reply = client.post("/api/tts", json={"model": "ming-omni", "text": "原描述",
                        "engine_params": {"omni_mode": mode, **extra}})
    assert reply.status_code == 400 and not renders


def test_reference_scene_http_does_not_require_or_cache_by_transcript(routes):
    client, renders = routes
    ref = BytesIO()
    with wave.open(ref, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        signal = np.arange(16000, dtype=np.float64)
        wav.writeframes((5000 * np.sin(signal * 2 * np.pi * 300 / 16000)).astype("<i2").tobytes())

    def call(mode, transcript=None):
        data = {"model": "ming-omni", "text": "我们来看一看。", "omni_mode": mode}
        if mode != "speech":
            data["omni_background"] = "Birds chirping"
        if transcript is not None:
            data["prompt_text"] = transcript
        return client.post("/api/tts", data=data, files={"prompt_audio": ("voice.wav", ref.getvalue(), "audio/wav")})

    assert call("speech_sound").status_code == 200
    assert call("speech_sound", "应忽略的参考文字").status_code == 200
    assert len(renders) == 1
    assert renders[0][1]["omni_scene_speaker_only"] == "true"
    assert "reference_text" not in renders[0][1]
    assert call("speech").status_code == 400
    assert call("speech", "应该保留的参考文字").status_code == 200
    assert renders[-1][1]["reference_text"] == "应该保留的参考文字"
    assert "omni_scene_speaker_only" not in renders[-1][1]


@pytest.mark.parametrize("seconds,steps", [(1, 4), (8, 25), (10, 32), (20, 63), (30, 94), (None, 94)])
@pytest.mark.parametrize("modern", [True, False])
def test_music_budget_and_fade(seconds, steps, modern):
    duration = seconds or 30
    limit = duration * 44100
    raw = np.full(steps * 14112 if modern else 31 * 44100, 0.5, dtype=np.float32)
    raw[limit:] = 2.0  # excess peaks must not attenuate the retained audio

    def render(text, *, options, reference):
        assert options["max_tokens"] == (str(steps) if modern else "400")
        assert f"Duration: {duration}s." in text
        return FloatPCM(raw.tobytes(), 44100, 1)

    worker = _Worker(SimpleNamespace(provider="cpu"), TTSConfig())
    worker.model = SimpleNamespace(
        runtime=SimpleNamespace(supports_ming_music_budget=lambda: modern),
        get_session=lambda **_: SimpleNamespace(render=render),
    )
    samples = worker.synthesize_array(text="Classical", style="", seed=1895, mode="music",
        reference=None, transcript="", asset_options={"omni_music_duration_seconds": seconds} if seconds else {})
    assert len(samples) == limit and samples[-1] == 0
    assert np.all(samples[:-4410] == 0.5)
    assert np.all(np.diff(samples[-4410:]) < 0)


def test_short_music_is_not_padded_or_faded():
    from kokoro_tts.engines.adapters.ming_omni import _finish_music

    samples = np.full(44100 - 1, 0.25, dtype=np.float32)
    assert _finish_music(samples, {"omni_music_duration_seconds": 1}) is samples
