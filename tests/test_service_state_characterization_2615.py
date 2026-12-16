from __future__ import annotations

from pathlib import Path

from kokoro_tts.config import TTSConfig
from kokoro_tts.service_state import ServiceState


def test_2615_service_state_facade_import_and_core_attributes_are_stable(tmp_path):
    cfg = TTSConfig(
        model_dir=tmp_path / "models",
        output_dir=tmp_path / "outputs",
        enabled_models=["kokoro"],
        default_model="kokoro",
        cache_max_items=2,
        queue_status_enabled=True,
    )
    state = ServiceState(cfg)

    assert state.cfg is cfg
    assert state.model_manager.current_model_id == "kokoro"
    assert hasattr(state, "voice_profiles")
    assert hasattr(state, "streaming")
    assert hasattr(state, "synthesis")
    assert hasattr(state, "runtime_resources")
    assert hasattr(state, "tts_semaphore")
    assert isinstance(state.tts_cache, dict)
    assert isinstance(state.active_requests, dict)
    assert isinstance(state.cancelled_requests, set)


def test_2615_service_state_cache_stats_and_resource_snapshot_shape(tmp_path):
    state = ServiceState(TTSConfig(model_dir=tmp_path, cache_enabled=True, cache_max_items=2, cache_max_bytes=6))

    assert state.cache_get("missing") is None
    state.cache_set("a", (b"1234", "audio/wav"), text="短文本")
    state.cache_set("b", (b"5678", "audio/wav"), text="短文本")

    assert state.cache_size() == 1
    assert state.cache_bytes() == 4
    assert state.cache_get("b") == (b"5678", "audio/wav")

    stats = state.snapshot_stats()
    assert stats["cache_misses"] == 1
    assert stats["cache_hits"] == 1

    resources = state.resource_snapshot()
    assert {"rss_bytes", "cache_items", "cache_bytes", "models", "current_model", "sampled_at"}.issubset(resources)
    assert resources["cache_items"] == 1


def test_2615_service_state_request_registry_cancel_and_pruning_contract():
    state = ServiceState(TTSConfig(queue_status_enabled=True))

    state.mark_request("running", "running", updated_at=-1.0)
    assert state.request_is_active("running") is True
    assert state.request_info("running")["status"] == "running"
    assert state.request_cancel("running") is True
    assert state.is_cancelled("running") is True
    assert state.request_info("running")["status"] == "cancelling"
    state.finish_request("running", "cancelled", elapsed_seconds=0.1)
    assert state.is_cancelled("running") is False

    for index in range(121):
        state.mark_request(f"done-{index}", "done", updated_at=float(index))
    state.finish_request("done-120", "done", updated_at=120.0)

    snapshot = state.request_snapshot(limit=3)
    assert snapshot[0]["id"] == "running"
    assert snapshot[0]["status"] == "cancelled"
    assert [item["id"] for item in snapshot[1:]] == ["done-120", "done-119"]
    full_snapshot = {item["id"]: item for item in state.request_snapshot()}
    assert "running" in full_snapshot
    assert full_snapshot["running"]["status"] == "cancelled"


def test_2615_service_state_output_save_contract(tmp_path):
    state = ServiceState(TTSConfig(output_dir=tmp_path / "outputs", save_outputs=True))

    saved = state.save_generated_output(
        request_id="req/unsafe",
        audio_bytes=b"RIFFdata",
        response_format="wav",
        media_type="audio/wav",
        model_id="kokoro",
        voice="zm_010",
    )

    assert isinstance(saved, Path)
    assert saved.exists()
    assert saved.name.endswith(".wav")
    assert "/" not in saved.name and "\\" not in saved.name
    assert saved.read_bytes() == b"RIFFdata"


def test_http_audio_remains_available_when_output_cannot_be_published(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from kokoro_tts.server import create_app

    output_dir = tmp_path / "outputs"
    cfg = TTSConfig(
        model_dir=tmp_path / "models", output_dir=output_dir, save_outputs=True,
        model_idle_timeout_seconds=0, enabled_models=["kokoro"], api_key="delivery-test-key",
    )
    app = create_app(config=cfg)
    state = app.state.angevoice
    monkeypatch.setattr(state.synthesis, "response_bytes", lambda request: (b"RIFFdata", "audio/wav"))
    replace = Path.replace

    def fail_output_replace(path, target):
        if output_dir in path.parents:
            raise PermissionError("test output publication failure")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_output_replace)
    with TestClient(app) as client:
        response = client.post(
            "/v1/audio/speech", json={"input": "测试音频", "voice": "zm_010"},
            headers={"Authorization": "Bearer delivery-test-key"},
        )
        assert response.status_code == 200
        assert response.content == b"RIFFdata"
        record = state.request_info(response.headers["X-Request-ID"])
        assert record["status"] == "done"
        assert record["output_save_failed"] is True
        assert "output_path" not in record
        stats = state.snapshot_stats()
        assert (stats["requests_ok"], stats["requests_error"], stats["outputs_save_errors_total"]) == (1, 0, 1)
        assert not any(path.is_file() for path in output_dir.rglob("*"))


def test_2615_service_state_parts_do_not_import_routes():
    import kokoro_tts.services.state_parts.cache_state as cache_state
    import kokoro_tts.services.state_parts.model_registry as model_registry
    import kokoro_tts.services.state_parts.request_registry as request_registry
    import kokoro_tts.services.state_parts.resource_state as resource_state
    import kokoro_tts.services.state_parts.stats_state as stats_state

    for module in (cache_state, model_registry, request_registry, resource_state, stats_state):
        assert "routes" not in module.__dict__


def test_output_retention_preserves_legacy_and_external_audio(tmp_path):
    state = ServiceState(TTSConfig(output_dir=tmp_path, save_outputs=True, output_max_files=2))
    def save(audio):
        return state.save_generated_output(
            request_id="same", audio_bytes=audio, response_format="wav",
            media_type="audio/wav", model_id="kokoro", voice="default",
        )
    first = save(b"first")
    assert first is not None
    import os
    os.utime(first, (1, 1))
    unmanaged = first.parent / "user-reference.wav"
    unmanaged.write_bytes(b"reference")
    legacy = tmp_path / "legacy.wav"
    legacy.write_bytes(b"legacy")
    second = save(b"second")
    third = save(b"third")
    assert len({first, second, third}) == 3
    assert not first.exists()
    assert second.read_bytes() == b"second"
    assert third.read_bytes() == b"third"
    assert unmanaged.read_bytes() == b"reference"
    assert legacy.read_bytes() == b"legacy"
