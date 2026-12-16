
"""The CPU target is a per-pool hint. Only a visible OS quota can be a hard cap."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Event
from time import monotonic
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from kokoro_tts.admin_config import load_runtime_config
from kokoro_tts.config import TTSConfig
from kokoro_tts.config_env import apply_env
from kokoro_tts.engine import TTSEngine
from kokoro_tts.resources import cpu_budget as cpu
from kokoro_tts.resources import cpu_capacity
from kokoro_tts.server import create_app
from kokoro_tts.service_state import ServiceState
from kokoro_tts.workers import EngineProcessClient, EngineWorkerSpec


@pytest.mark.skipif(os.name != "posix", reason="Linux cgroup mount paths")
def test_cgroup_ancestors_v1_v2_and_namespace_root(tmp_path, monkeypatch):
    monkeypatch.setattr(cpu_capacity.sys, "platform", "linux")
    mount = tmp_path / "control"
    leaf = mount / "service"
    leaf.mkdir(parents=True)
    info, member = tmp_path / "mountinfo", tmp_path / "cgroup"
    info.write_text(f"1 2 0:1 /pod {mount} rw - cgroup2 none rw\n")
    member.write_text("0::/pod/service\n")
    (mount / "cpu.max").write_text("160000 100000")
    (leaf / "cpu.max").write_text("300000 100000")
    assert cpu_capacity.visible_quota(tmp_path) == 1.6
    member.write_text("0::/\n")
    assert cpu_capacity.visible_quota(tmp_path) == 1.6
    (mount / "cpu.max").write_text("max 100000")
    assert cpu_capacity.visible_quota(tmp_path) is None
    info.write_text(f"1 2 0:1 / {mount} rw - cgroup cgroup rw,cpu,cpuacct\n")
    member.write_text("5:cpu,cpuacct:/service\n")
    (leaf / "cpu.cfs_period_us").write_text("50000")
    (leaf / "cpu.cfs_quota_us").write_text("40000")
    assert cpu_capacity.visible_quota(tmp_path) == 0.8
    (leaf / "cpu.cfs_quota_us").write_text("-1")
    assert cpu_capacity.visible_quota(tmp_path) is None
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {0, 2, 7}, raising=False)
    assert cpu_capacity.available_logical_cpus() == 3


@pytest.fixture
def nas(monkeypatch):
    monkeypatch.setattr(cpu, "available_logical_cpus", lambda: 4)
    monkeypatch.setattr(cpu, "visible_quota", lambda: 3.2)
    monkeypatch.setenv("ANGEVOICE_CPU_BASE_CORES", "4")
    monkeypatch.setenv("ANGEVOICE_CPU_LIMIT_PERCENT", "80")
    monkeypatch.delenv("ANGEVOICE_FNOS_CPU_QUOTA_CORES", raising=False)


def test_no_double_budget_and_no_claim_of_unverified_enforcement(nas, monkeypatch):
    cfg = TTSConfig()
    assert cfg.cpu_limit_percent == 0
    apply_env(cfg)
    expected = dict(percent=80, effective_cpus=3.2, quota_cpus=3.2, base_cpus=4,
                    target_cpus=3.2, threads=3, mode="hard", pending_restart=False)
    assert cpu.cpu_limit_snapshot(cfg) == expected
    monkeypatch.delenv("ANGEVOICE_CPU_BASE_CORES")
    monkeypatch.setenv("ANGEVOICE_FNOS_CPU_QUOTA_CORES", "3.2")
    assert cpu.cpu_limit_snapshot(cfg) == expected
    monkeypatch.setenv("ANGEVOICE_FNOS_CPU_QUOTA_CORES", "0")
    assert cpu.cpu_limit_snapshot(cfg)["target_cpus"] == pytest.approx(2.56)
    assert cpu.cpu_limit_snapshot(cfg)["mode"] == "soft"
    monkeypatch.setattr(cpu, "visible_quota", lambda: None)
    assert cpu.cpu_limit_snapshot(cfg)["mode"] == "soft"
    cfg.workers = cfg.max_concurrent_requests = 2
    assert cpu.inference_threads(cfg, 8) == 1
    cfg.cpu_limit_percent = 0
    assert cpu.inference_threads(cfg, 8) == 8
    for invalid in ("-1", "100.5", "101", "not-a-number"):
        monkeypatch.setenv("ANGEVOICE_CPU_LIMIT_PERCENT", invalid)
        with pytest.raises(ValueError, match="ANGEVOICE_CPU_LIMIT_PERCENT"):
            apply_env(cfg)


class _PoolProbe:
    def __init__(self, cfg, provider):
        self.cfg = cfg

    def load(self):
        pass

    def unload(self):
        pass

    def metadata(self):
        return {"threads": cpu.inference_threads(self.cfg, 8),
                "omp": os.getenv("OMP_NUM_THREADS"), "blas": os.getenv("OPENBLAS_NUM_THREADS")}


@pytest.mark.integration
def test_spawn_inherits_active_budget_without_changing_parent(nas, monkeypatch):
    cfg = TTSConfig(cpu_limit_percent=80)
    cpu.bind_cpu_budget(cfg)
    cfg.cpu_limit_percent = 0  # Saved for next service restart, not the next worker.
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "64")
    worker = EngineProcessClient(config=cfg, spec=EngineWorkerSpec("probe", _PoolProbe, "cpu"))
    try:
        assert worker.load(timeout=10) == {"threads": 3, "omp": "1", "blas": "3"}
        assert os.environ["OPENBLAS_NUM_THREADS"] == "64"
    finally:
        worker.close()


def _config(tmp_path):
    return TTSConfig(
        model_dir=tmp_path / "models", output_dir=tmp_path / "outputs",
        credentials_dir=tmp_path, admin_credentials_file=tmp_path / "admin.json",
        api_key_file=tmp_path / "api-key", runtime_config_file=tmp_path / "config.json",
        enabled_models=["kokoro"], default_model="kokoro", admin_enabled=True,
        rate_limit_qps=0, model_idle_timeout_seconds=0, startup_preload_enabled=False,
        cache_enabled=False, save_outputs=False, cpu_limit_percent=80,
    )


def test_admin_concurrency_rejects_truncation_and_tracks_worker_restart(nas, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "secret")
    cfg = _config(tmp_path)
    cfg.cpu_limit_percent = 0  # The semaphore needs a restart even without a thread cap.
    path, auth = "/admin/api/config", ("admin", "secret")
    key = "max_concurrent_requests"
    with TestClient(create_app(cfg)) as client:
        for bad in (2.5, True):
            assert client.patch(path, auth=auth, json={key: bad}).status_code == 422
        assert cfg.max_concurrent_requests == 1 and not cfg.runtime_config_file.exists()
        assert client.patch(path, auth=auth, json={key: "2", "model_idle_timeout_seconds": 0.5}).is_success
        saved = client.get(path, auth=auth).json()
        assert saved["values"][key] == 2 and saved["values"]["model_idle_timeout_seconds"] == 0.5
        assert saved["config"]["cpu_limit"]["active_concurrency"] == 1
        assert saved["pending_restart_fields"] == [key]
        assert client.patch(path, auth=auth, json={key: 1}).is_success
        assert client.get(path, auth=auth).json()["pending_restart_fields"] == []


def test_admin_save_during_speech_then_idle_wake_and_service_restart(nas, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGEVOICE_ADMIN_PASSWORD", "secret")
    cfg = _config(tmp_path)
    engine = TTSEngine(cfg)
    engine._loaded = True
    entered, release = Event(), Event()

    def render(**kwargs):
        entered.set()
        assert release.wait(8)
        return b"complete"

    engine.synthesize = render
    engine.load = Mock(side_effect=lambda: setattr(engine, "_loaded", True))
    engine.unload = Mock(side_effect=lambda **kw: setattr(engine, "_loaded", False))
    app = create_app(cfg, engine=engine)
    manager = app.state.angevoice.model_manager
    path, auth = "/admin/api/config", ("admin", "secret")
    say, body = "/v1/audio/speech", {"input": "测试文本"}
    with TestClient(app) as client, ThreadPoolExecutor(1) as executor:
        task = executor.submit(client.post, say, json=body)
        try:
            assert entered.wait(3) and manager._idle_timer is None
            reply = client.patch(path, auth=auth, json={
                "cpu_limit_percent": 0, "model_idle_timeout_seconds": 3, "model_idle_check_interval": 120,
            })
            assert reply.status_code == 200, reply.text
            result = reply.json()
            assert result["restart_required"] == ["cpu_limit_percent"]
            assert result["config"]["cpu_limit_percent"] == 0
            active = result["config"]["cpu_limit"]
            assert active["pending_restart"] and active["percent"] == 80 and active["threads"] == 3
            old = manager._idle_timer
            assert old.interval == 120
            assert client.patch(path, auth=auth, json={"model_idle_check_interval": 60}).is_success
            assert old.finished.is_set() and manager._idle_timer.interval == 60
            manager._last_used["kokoro"] = monotonic() - 10
            manager._check_and_unload_idle_models()
            assert engine.is_loaded and not engine.unload.called
        finally:
            release.set()
        assert task.result(3).content == b"complete"
        manager._last_used["kokoro"] = monotonic() - 10
        manager._check_and_unload_idle_models()
        assert not engine.is_loaded and engine.unload.call_count == 1
        assert client.post(say, json=body).content == b"complete" and engine.is_loaded
        assert client.patch(path, auth=auth, json={"model_idle_timeout_seconds": 0}).is_success
        assert manager._idle_timer is None
        saved = cfg.runtime_config_file.read_bytes()
        for bad in (-1, 101, True, 1.5):
            assert client.patch(path, auth=auth, json={"cpu_limit_percent": bad}).status_code == 422
        assert cfg.runtime_config_file.read_bytes() == saved

    restored = _config(tmp_path)
    load_runtime_config(restored)
    with TestClient(create_app(restored)) as client:
        active = client.get(path, auth=auth).json()["config"]["cpu_limit"]
        assert active["percent"] == 0 and active["mode"] == "disabled" and not active["pending_restart"]
        assert active["threads"] is None and active["quota_cpus"] == 3.2


@pytest.mark.parametrize("event", ["disabled", "queued", "streaming", "websocket", "reserved"])
def test_no_process_exit_when_idle_grace_is_interrupted(tmp_path, event):
    cfg = _config(tmp_path)
    cfg.restart_after_idle_unload_enabled = True
    state = ServiceState(cfg)
    state._process_exit = Mock()
    state._timer_factory = Mock()
    state.handle_idle_unload_completed(["kokoro"])
    assert state.idle_restart_snapshot()["scheduled"]
    timer = state._timer_factory.call_args
    if event == "disabled":
        cfg.restart_after_idle_unload_enabled = False
    elif event == "websocket":
        state._websocket_connections = 1
    elif event == "reserved":
        cfg.queue_status_enabled = False
    else:
        state.mark_request("incoming", event)
    with state.reserve_request_id("incoming") if event == "reserved" else nullcontext():
        timer.args[1](*timer.kwargs["args"])
    state._process_exit.assert_not_called()
    assert not state.idle_restart_snapshot()["scheduled"]
