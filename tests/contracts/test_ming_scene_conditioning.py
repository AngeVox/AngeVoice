"""Narrow behavior and compatibility contracts for Ming scene references."""
from io import BytesIO
from types import SimpleNamespace
import wave

import pytest

from kokoro_tts.engines.adapters.ming_omni import _Worker


def recording():
    out = BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(b"\x08\x00" * 1600)
    return out.getvalue()


@pytest.mark.parametrize("mode", ["speech_sound", "speech_music"])
def test_only_reference_scenes_use_speaker_identity(mode):
    worker = object.__new__(_Worker)
    ref = recording()
    text, opts, pcm = worker._prepare("你好", "", 7, mode, ref, "原音文字", "birds", 10)
    assert text == "你好" and pcm.frames == 1600
    assert opts["omni_scene_speaker_only"] == "true" and "reference_text" not in opts
    _, opts, pcm = worker._prepare("你好", "", 7, mode, None, "", "birds", 10)
    assert pcm is None and opts["zero_speaker_embedding"] == "true" and "omni_scene_speaker_only" not in opts
    _, opts, _ = worker._prepare("你好", "", 7, "speech", ref, "原音文字")
    assert opts["reference_text"] == "原音文字" and "omni_scene_speaker_only" not in opts


def test_old_library_cannot_silently_render_wrong_reference_scene():
    worker = object.__new__(_Worker)
    worker.model = SimpleNamespace(runtime=SimpleNamespace(supports_ming_scene_speaker_only=lambda: False))
    with pytest.raises(RuntimeError, match="更新 Ming"):
        worker.synthesize_array(text="你好", style="", seed=7, mode="speech_sound",
                                reference=recording(), transcript="原音文字", background="birds")


@pytest.mark.parametrize(("mode", "clone", "task"), [
    ("sound", False, "sound"), ("music", False, "music"),
    ("speech", False, None), ("speech", True, None),
    ("speech_sound", False, None), ("speech_sound", True, None),
    ("speech_music", False, None), ("speech_music", True, None),
])
def test_standalone_sampler_routing(mode, clone, task):
    worker = object.__new__(_Worker)
    _, opts, pcm = worker._prepare("Rainfall", "", 42, mode, recording() if clone else None,
                                   "reference" if clone else "", background="rain")
    assert opts.get("omni_audio_task") == task
    assert (pcm is not None) == clone
    assert opts["seed"] == "42"
    if task == "sound":
        assert "omni_caption_json" not in opts and "omni_style" not in opts
        assert (opts["sigma"], opts["temperature"], opts["guidance_scale"]) == ("0.3", "2.5", "4.5")
    else:
        assert "temperature" not in opts and "sigma" not in opts
