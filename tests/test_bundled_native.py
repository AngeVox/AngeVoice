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


def test_cpu_sidecar_requires_active_features_and_complete_immutable_pair(tmp_path, monkeypatch):
    from hashlib import sha256
    import json
    from kokoro_tts.engines import cpu_library as cpu
    from kokoro_tts.engines.bundled_native import BundledNativeRuntime

    monkeypatch.setattr(cpu.sys, "platform", "linux")
    monkeypatch.setattr(cpu.platform, "machine", lambda: "x86_64")
    manifest = tmp_path / "provenance.json"
    files = {}
    for model in ("cosyvoice3", "ming-omni"):
        for suffix in ("", "-avx2"):
            rel = f"{model}/libaudiocpp{suffix}.so"
            (tmp_path / rel).parent.mkdir(exist_ok=True)
            (tmp_path / rel).write_bytes(rel.encode())
            files[rel] = sha256(rel.encode()).hexdigest()
    spec = "model_specs/ming_omni_tts.json"
    (tmp_path / spec).parent.mkdir()
    (tmp_path / spec).write_bytes(b"{}")
    files[spec] = sha256(b"{}").hexdigest()
    bundled = BundledNativeRuntime(tmp_path, tmp_path, "cpu")
    standard = tmp_path / "ming-omni/libaudiocpp.so"
    active = {"SSE3", "SSSE3", "SSE41", "SSE42", "POPCNT", "AVX", "AVX2", "F16C", "FMA3"}
    monkeypatch.setattr(cpu, "_active_features", lambda: active)
    assert bundled.library("ming-omni") == standard  # unrecorded sidecar
    manifest.write_text(json.dumps({"variant": "cpu-amd64", "files": files, "manifest_sha256": "a" * 64}))
    for model in ("cosyvoice3", "ming-omni"):
        assert bundled.library(model) == tmp_path / model / "libaudiocpp-avx2.so"
    assert BundledNativeRuntime(tmp_path, tmp_path, "cuda").library("ming-omni") == standard
    for flag in tuple(active):
        active.remove(flag)
        assert bundled.library("ming-omni") == standard
        active.add(flag)
    monkeypatch.setattr(cpu.platform, "machine", lambda: "aarch64")
    assert bundled.library("ming-omni") == standard
    monkeypatch.setattr(cpu.platform, "machine", lambda: "x86_64")
    other = tmp_path / "cosyvoice3/libaudiocpp-avx2.so"
    other.write_bytes(b"x" * other.stat().st_size)
    assert bundled.library("ming-omni") == standard  # no stale cached digest
    manifest.write_text("{")
    assert bundled.library("ming-omni") == standard
