from pathlib import Path
from subprocess import run
from sys import executable

from kokoro_tts.engines.cosyvoice3_assets import CosyVoice3Settings
from kokoro_tts.engines.ming_omni_assets import MingOmniSettings

def test_image_paths_are_separate_from_model_volume(monkeypatch):
    monkeypatch.setenv("ANGEVOICE_NATIVE_ROOT", "/opt/angevoice/native")
    monkeypatch.setenv("ANGEVOICE_NATIVE_PROVIDER", "cuda")
    monkeypatch.setenv("ANGEVOICE_MODELS_ROOT", "/mnt/voice-models")
    cosy = CosyVoice3Settings.from_env(profile="gpu")
    ming = MingOmniSettings.from_env()
    assert cosy.provider == ming.provider == "cuda"
    assert cosy.library == Path("/opt/angevoice/native/cosyvoice3/libaudiocpp.so")
    assert ming.library == Path("/opt/angevoice/native/ming-omni/libaudiocpp.so")
    assert ming.spec == Path("/opt/angevoice/native/model_specs/ming_omni_tts.json")
    assert cosy.weights == Path("/mnt/voice-models/audio.cpp/cosyvoice3-q8_0.gguf")
    assert ming.weights == Path("/mnt/voice-models/ming-omni/Ming-Omni-TTS-0.5B-orig.gguf")

def test_explicit_overrides_and_unbundled_source_keep_previous_behavior(monkeypatch):
    for key in ("ANGEVOICE_NATIVE_ROOT", "COSYVOICE3_LIBRARY_PATH", "COSYVOICE3_WEIGHTS_PATH",
                "AUDIOCPP_LIBRARY_PATH", "MING_OMNI_LIBRARY", "MING_OMNI_WEIGHTS", "MING_OMNI_MODEL_SPEC"):
        monkeypatch.delenv(key, raising=False)
    assert CosyVoice3Settings.from_env().library is None
    assert MingOmniSettings.from_env().spec is None
    monkeypatch.setenv("ANGEVOICE_NATIVE_ROOT", "/opt/angevoice/native")
    monkeypatch.setenv("AUDIOCPP_LIBRARY_PATH", "/custom/cosy.so")
    monkeypatch.setenv("MING_OMNI_LIBRARY", "/custom/ming.so")
    monkeypatch.setenv("MING_OMNI_MODEL_SPEC", "/custom/spec.json")
    assert CosyVoice3Settings.from_env().library == Path("/custom/cosy.so")
    assert MingOmniSettings.from_env().library == Path("/custom/ming.so")
    assert MingOmniSettings.from_env().spec == Path("/custom/spec.json")

def test_fpk_validator_expands_all_images_and_rejects_unknown_substitution(tmp_path):
    from scripts.validate_fnos_package_images import extract_image_references, normalize_fnos_image_tags, validate_images

    fpk = Path(__file__).resolve().parents[1] / "packaging/fnos/AngeVoice/app/docker/docker-compose.yaml"
    text = normalize_fnos_image_tags(fpk.read_text(), "v3.0.0")
    assert set(extract_image_references(text)) == {
        f"maxblack777/angevoice-{variant}:v3.0.0" for variant in ("cpu", "gpu", "legacy-gpu")
    }
    fake = '    image: "maxblack777/${unknown:-angevoice-gpu}:v3.0.0"'
    assert validate_images(extract_image_references(fake))


def test_ming_hand_copied_partial_weight_is_not_reported_ready(tmp_path):
    lib = tmp_path / "libaudiocpp.so"
    weight = tmp_path / "ming.gguf"
    spec = tmp_path / "ming.json"
    lib.write_bytes(b"placeholder runtime")
    spec.write_text("{}")
    settings = MingOmniSettings("cpu", lib, weight, spec)
    assert settings.issue() == "missing_weights"
    weight.write_bytes(b"partial download")
    assert settings.issue() == "wrong_weight_size"
