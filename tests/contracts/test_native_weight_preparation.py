import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from kokoro_tts.engines.native_weights import HubCheckpoint, HubLocation, WeightPreparationError, prepare_weights
import kokoro_tts.engines.native_weights as weights


CONTENT = b"valid model"
HF_LOCATION = HubLocation("owner/test", "0" * 40, "gguf/test.gguf")
MS_LOCATION = HubLocation("mirror/test", "master", "test.gguf")
CHECKPOINT = HubCheckpoint(len(CONTENT), hashlib.sha256(CONTENT).hexdigest(), {"huggingface": HF_LOCATION})
DUAL_CHECKPOINT = HubCheckpoint(
    CHECKPOINT.size, CHECKPOINT.sha256, {"huggingface": HF_LOCATION, "modelscope": MS_LOCATION},
)
HF_CONFIG = SimpleNamespace(model_source="huggingface")
OFFLINE_CONFIG = SimpleNamespace(model_source="offline")


def test_partial_download_retries_in_the_same_location(monkeypatch, tmp_path):
    output = tmp_path / "test.gguf"
    attempts = []

    def fetch(source, location, *, staging, candidate):
        assert (source, location) == ("huggingface", HF_LOCATION)
        assert not output.exists()
        assert not candidate.exists()
        attempts.append(staging)
        partial = staging / "test.incomplete"
        if not partial.exists():
            partial.write_bytes(CONTENT[:3])
            raise weights.WeightPreparationError("interrupted")
        assert partial.read_bytes() == CONTENT[:3]
        candidate.parent.mkdir()
        candidate.write_bytes(CONTENT)

    monkeypatch.setattr(weights, "_fetch_checkpoint", fetch)
    with pytest.raises(WeightPreparationError, match="可用下载源均未完成"):
        prepare_weights(CHECKPOINT, output, config=HF_CONFIG)
    assert not output.exists()
    assert prepare_weights(CHECKPOINT, output, config=HF_CONFIG) == output
    assert attempts[0] == attempts[1]
    assert output.read_bytes() == CONTENT
    assert not (attempts[0] / HF_LOCATION.filename).exists()
    assert prepare_weights(CHECKPOINT, output, config=OFFLINE_CONFIG) == output
    assert len(attempts) == 2


def test_bad_digest_never_publishes_and_retry_replaces_only_staging(monkeypatch, tmp_path):
    output = tmp_path / "test.gguf"
    force_flags = []

    def fetch(source, location, *, staging, candidate):
        force_download = candidate.exists()
        force_flags.append(force_download)
        candidate.parent.mkdir(exist_ok=True)
        candidate.write_bytes(CONTENT if force_download else b"x" * len(CONTENT))

    monkeypatch.setattr(weights, "_fetch_checkpoint", fetch)
    with pytest.raises(WeightPreparationError, match="SHA-256"):
        prepare_weights(CHECKPOINT, output, config=HF_CONFIG)
    assert not output.exists()
    prepare_weights(CHECKPOINT, output, config=HF_CONFIG)
    assert force_flags == [False, True]
    assert output.read_bytes() == CONTENT


def test_offline_absent_destination_and_existing_wrong_file_remain_untouched(tmp_path):
    output = tmp_path / "absent" / "test.gguf"
    with pytest.raises(WeightPreparationError, match="离线"):
        prepare_weights(CHECKPOINT, output, config=OFFLINE_CONFIG)
    assert not output.parent.exists()
    output.parent.mkdir()
    output.write_bytes(b"wrong model")
    with pytest.raises(WeightPreparationError, match="已有文件"):
        prepare_weights(CHECKPOINT, output, config=HF_CONFIG)
    assert output.read_bytes() == b"wrong model"
    assert list(output.parent.iterdir()) == [output]


def test_second_request_cannot_start_transfer_for_the_same_target(monkeypatch, tmp_path):
    output = tmp_path / "test.gguf"
    running = Event()
    finish = Event()

    def fetch(source, location, *, staging, candidate):
        running.set()
        if not finish.wait(5):
            raise RuntimeError("Test did not release transfer")
        candidate.parent.mkdir()
        candidate.write_bytes(CONTENT)

    monkeypatch.setattr(weights, "_fetch_checkpoint", fetch)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(prepare_weights, CHECKPOINT, output, config=HF_CONFIG)
        try:
            assert running.wait(5)
            with pytest.raises(WeightPreparationError, match="正在准备"):
                prepare_weights(CHECKPOINT, output, config=HF_CONFIG)
            assert not output.exists()
        finally:
            finish.set()
        assert pending.result(timeout=5) == output


def test_file_created_during_transfer_is_preserved(monkeypatch, tmp_path):
    output = tmp_path / "test.gguf"

    def fetch(source, location, *, staging, candidate):
        candidate.parent.mkdir()
        candidate.write_bytes(CONTENT)
        output.write_bytes(b"manual file")

    monkeypatch.setattr(weights, "_fetch_checkpoint", fetch)
    with pytest.raises(WeightPreparationError, match="已有文件"):
        prepare_weights(CHECKPOINT, output, config=HF_CONFIG)
    assert output.read_bytes() == b"manual file"


@pytest.mark.parametrize(
    ("policy", "order"),
    [
        ("modelscope", ["modelscope", "huggingface"]),
        ("huggingface", ["huggingface", "modelscope"]),
        ("auto", ["modelscope", "huggingface"]),
    ],
)
def test_download_order_and_integrity_failure_use_an_independent_fallback(
    monkeypatch, tmp_path, policy, order,
):
    from kokoro_tts import model_sources

    monkeypatch.setattr(model_sources, "_prefer_artifact_source", lambda *_: None)
    monkeypatch.setattr(model_sources, "_probe_reachability", lambda config: (False, True))
    output = tmp_path / "test.gguf"
    attempts = []

    def fetch(source, location, *, staging, candidate):
        assert candidate.is_relative_to(staging)
        assert not output.exists()
        attempts.append((source, staging))
        candidate.parent.mkdir(parents=True, exist_ok=True)
        candidate.write_bytes(b"x" * len(CONTENT) if len(attempts) == 1 else CONTENT)

    monkeypatch.setattr(weights, "_fetch_checkpoint", fetch)
    config = SimpleNamespace(model_source=policy)
    assert prepare_weights(DUAL_CHECKPOINT, output, config=config) == output
    assert [source for source, _ in attempts] == order
    assert attempts[0][1] != attempts[1][1]
    assert output.read_bytes() == CONTENT


def test_prepare_weights_rejects_internal_engine(monkeypatch, capsys):
    import sys
    from kokoro_tts.cli import main

    monkeypatch.setattr(sys, "argv", ["angevoice", "prepare-weights", "ming3"])
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 2
    assert "cosyvoice3" in capsys.readouterr().err


def test_cli_uses_legacy_offline_setting_without_migrating_config(monkeypatch, tmp_path, capsys):
    import sys

    from kokoro_tts.cli import main

    legacy = tmp_path / "outputs" / "runtime-config.json"
    legacy.parent.mkdir()
    legacy.write_text('{"values": {"model_source": "offline"}}', encoding="utf-8")
    current = tmp_path / "config" / "runtime-config.json"
    output = tmp_path / "weights" / "cosy.gguf"
    monkeypatch.setenv("ANGEVOICE_RUNTIME_CONFIG_FILE", str(current))
    monkeypatch.setenv("ANGEVOICE_OUTPUT_DIR", str(legacy.parent))
    monkeypatch.setenv("ANGEVOICE_MODEL_SOURCE", "modelscope")
    monkeypatch.setattr(sys, "argv", ["angevoice", "prepare-weights", "cosyvoice3", "--output", str(output)])

    with pytest.raises(SystemExit) as caught:
        main()

    assert caught.value.code == 1
    assert "离线" in capsys.readouterr().err
    assert not current.parent.exists()
    assert not output.parent.exists()
