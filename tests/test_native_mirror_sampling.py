from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace

import pytest

from kokoro_tts import model_sources as sources

LOCATIONS = {"huggingface": "hf", "modelscope": "ms"}


@pytest.mark.parametrize(("elapsed", "expected"), [
    ({"hf": 0.8, "ms": 0.3}, "modelscope"),
    ({"hf": 0.3, "ms": None}, "huggingface"),
    ({"hf": 0.3, "ms": 0.33}, None),
    ({"hf": None, "ms": None}, None),
])
def test_range_speed_prefers_clear_winner_or_leaves_existing_policy(monkeypatch, elapsed, expected):
    monkeypatch.setattr(sources, "_probe_artifact_sample", lambda url, size, timeout: elapsed[url])
    assert sources._prefer_artifact_source(LOCATIONS, 1_000_000, 1.0) == expected


@pytest.mark.parametrize("mode", ["huggingface", "modelscope", "offline"])
def test_manual_and_offline_do_not_probe_artifact(monkeypatch, mode):
    def unexpected(*args):
        pytest.fail("Only auto may probe the CDN")
    monkeypatch.setattr(sources, "_prefer_artifact_source", unexpected)
    assert sources.resolve_model_source(
        SimpleNamespace(model_source=mode), artifact_urls=LOCATIONS, artifact_size=1_000_000,
    ) == mode


def test_auto_uses_artifact_measurement_before_generic_region(monkeypatch):
    monkeypatch.setattr(sources, "_prefer_artifact_source", lambda *args: "huggingface")
    monkeypatch.setattr(sources, "_probe_reachability", lambda cfg: pytest.fail("generic probe not needed"))
    cfg = SimpleNamespace(model_source="auto", model_source_country="CN", model_source_effective="modelscope")
    assert sources.resolve_model_source(cfg, artifact_urls=LOCATIONS, artifact_size=1_000_000) == "huggingface"


def test_auto_falls_back_to_existing_country_with_no_meaningful_difference(monkeypatch):
    monkeypatch.setattr(sources, "_prefer_artifact_source", lambda *args: None)
    monkeypatch.setattr(sources, "_probe_reachability", lambda cfg: (True, True))
    cfg = SimpleNamespace(model_source="auto", model_source_country="CN")
    assert sources.resolve_model_source(cfg, artifact_urls=LOCATIONS, artifact_size=1_000_000) == "modelscope"


@pytest.mark.parametrize(("status", "range_header", "payload", "is_valid"), [
    (206, "bytes 0-65535/1000000", b"GGUF", True),
    (206, "bytes 0-65535/1000001", b"GGUF", False),
    (200, None, b"GGUF", False),
    (206, "bytes 0-65535/1000000", b"html", False),
])
def test_probe_bounded_and_rejects_non_artifact_responses(monkeypatch, status, range_header, payload, is_valid):
    calls = []
    def read(amount):
        calls.append(amount)
        return BytesIO(payload + b"\x00" * (65536 - len(payload))).read(amount)
    def open_probe(url, *, timeout, sample_bytes):
        assert url == "fixture" and timeout == 1.5 and sample_bytes == 65536
        return nullcontext(SimpleNamespace(status=status, headers={"Content-Range": range_header}, read=read))
    monkeypatch.setattr(sources, "open_probe", open_probe)
    observed = sources._probe_artifact_sample("fixture", 1_000_000, 1.5)
    assert (observed is not None) == is_valid
    assert calls == ([65536] if range_header == "bytes 0-65535/1000000" else [])


@pytest.mark.parametrize("model, env_key", [("cosyvoice3", "COSYVOICE3_WEIGHTS_PATH"), ("ming-omni", "MING_OMNI_WEIGHTS")])
def test_same_cli_uses_correct_checkpoint_and_per_call_primary(monkeypatch, tmp_path, model, env_key):
    import sys
    from kokoro_tts.cli import _native_weight_providers, main
    from kokoro_tts.engines import native_weights

    target = tmp_path / "test.gguf"
    monkeypatch.setenv(env_key, str(target))
    monkeypatch.setenv("ANGEVOICE_RUNTIME_CONFIG_FILE", str(tmp_path / "runtime.json"))
    monkeypatch.setenv("ANGEVOICE_MODEL_SOURCE", "huggingface")
    monkeypatch.setattr(sys, "argv", ["angevoice", "prepare-weights", model, "--source", "modelscope"])
    calls = []

    def fake_prepare(checkpoint, destination, *, config):
        calls.append((checkpoint, destination, config.model_source))
        return destination

    monkeypatch.setattr(native_weights, "prepare_weights", fake_prepare)
    main()
    assert calls == [(_native_weight_providers()[model].weights_checkpoint, target, "modelscope")]


def test_temporary_source_override_cannot_bypass_saved_offline_policy(monkeypatch, tmp_path, capsys):
    import sys
    from kokoro_tts.cli import main

    runtime = tmp_path / "runtime.json"
    runtime.write_text('{"values": {"model_source": "offline"}}')
    monkeypatch.setenv("ANGEVOICE_RUNTIME_CONFIG_FILE", str(runtime))
    target = tmp_path / "unchanged" / "ming.gguf"
    monkeypatch.setattr(sys, "argv", ["angevoice", "prepare-weights", "ming-omni", "--source", "huggingface", "-o", str(target)])
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 1 and "离线" in capsys.readouterr().err
    assert not target.parent.exists()
