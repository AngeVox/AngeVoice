"""真实 spawn 的关闭诊断与取消资源保留；替身不代表模型推理或显存验证。"""

from __future__ import annotations

import os
import multiprocessing as mp
import struct
import sys
import time
import uuid
from types import SimpleNamespace

import pytest

from kokoro_tts.workers import EngineProcessClient, EngineWorkerSpec


pytestmark = pytest.mark.integration


class _ShutdownEngine:
    def __init__(self, fail_unload: bool):
        self.fail_unload = fail_unload

    def load(self):
        pass

    def metadata(self):
        return {"pid": os.getpid()}

    def unload(self):
        if self.fail_unload:
            raise RuntimeError("secret=synthetic-unload-token")


def _shutdown_factory(config, _provider):
    return _ShutdownEngine(config.fail_unload)


def test_shutdown_failure_is_visible_and_next_spawn_clears_it():
    config = SimpleNamespace(fail_unload=True, engine_process_kill_grace_seconds=3.0)
    client = EngineProcessClient(
        config=config, spec=EngineWorkerSpec("shutdown-recording", _shutdown_factory)
    )
    try:
        first_pid = client.load(timeout=15)["pid"]
        client.close()
        assert not client.alive
        assert "engine_runtime_failed" in client.last_exit_reason
        assert "退出码：" in client.last_exit_reason
        assert "secret=" not in client.last_exit_reason

        config.fail_unload = False
        second_pid = client.load(timeout=15)["pid"]
        assert second_pid != first_pid
        assert client.last_exit_reason == ""
        client.close()
        assert client.last_exit_reason == ""
    finally:
        client.close(kill=True)


class _CancellationEngine:
    def __init__(self, config):
        self.config = config
        self.resource_id = uuid.uuid4().hex
        self.load_calls = 0

    def load(self):
        self.load_calls += 1

    def unload(self):
        pass

    def metadata(self):
        return {"loaded": True, "pid": os.getpid(), "resource_id": self.resource_id,
                "load_calls": self.load_calls}

    def synthesize(self, **_kwargs):
        return self.metadata()

    def synthesize_stream(self, *, cancel_check):
        yield {"type": "audio", "index": 0}
        self.config.entered.set()
        if self.config.block_until_release:
            # 模拟原生任务尚未返回，父端排空截止不能卸载已加载资源。
            if not self.config.release.wait(timeout=10):
                raise TimeoutError("test release barrier was not opened")
        else:
            deadline = time.monotonic() + 10
            while not cancel_check():
                if time.monotonic() >= deadline:
                    raise TimeoutError("test cancellation was not delivered")
                time.sleep(0.01)


def _cancellation_factory(config, _provider):
    return _CancellationEngine(config)


@pytest.mark.parametrize("block_until_release", [False, True], ids=["soft-cancel", "drain-deadline"])
def test_cancel_preserves_loaded_resource_and_next_request_reuses_worker(block_until_release):
    context = mp.get_context("spawn")
    config = SimpleNamespace(
        entered=context.Event(), release=context.Event(), block_until_release=block_until_release,
        engine_process_stream_drain_seconds=0.15, engine_process_kill_grace_seconds=3.0,
    )
    client = EngineProcessClient(config=config, spec=EngineWorkerSpec("cancel-retention", _cancellation_factory))
    cancelled = False
    try:
        before = client.load(timeout=15)
        assert before["load_calls"] == 1 and before["pid"] != os.getpid()
        stream = client.stream({}, timeout=15, cancel_check=lambda: cancelled)
        assert next(stream) == {"type": "audio", "index": 0}
        assert config.entered.wait(timeout=3)
        cancelled = True
        assert list(stream) == []
        assert client.alive and client.is_loaded and client.pid == before["pid"]
        assert client.last_exit_reason == ""
        assert not config.release.is_set()
        config.release.set()
        # PID 相同仍不足以证明未重载；实例资源身份和 load 次数也必须保持。
        assert client.request("synthesize", {}, timeout=15) == before
        assert client.pid == before["pid"] and client.is_loaded
    finally:
        config.release.set()
        client.close()
        assert not client.alive


def _partial_frame_worker(command_queue, result_queue, ready, wait_for_shutdown):
    if wait_for_shutdown:
        ready.set()
        _request_id, command, _payload = command_queue.get(timeout=10)
        assert command == "shutdown"
    # 只在 POSIX 管道夹具中注入部分帧；生产代码不写私有传输格式。
    result_queue._writer._send(struct.pack("!i", 65536) + b"x")
    if wait_for_shutdown:
        os._exit(3)
    ready.set()
    command_queue.get(timeout=10)


def _partial_frame_close_case(wait_for_shutdown, connection):
    context = mp.get_context("spawn")
    client = EngineProcessClient(
        config=SimpleNamespace(engine_process_kill_grace_seconds=1.0),
        spec=EngineWorkerSpec("partial-frame", _shutdown_factory),
    )
    command_queue, result_queue = context.Queue(), context.Queue()
    ready = context.Event()
    process = context.Process(
        target=_partial_frame_worker,
        args=(command_queue, result_queue, ready, wait_for_shutdown),
    )
    process.start()
    try:
        assert ready.wait(timeout=5)
        client._process, client._command_queue, client._result_queue = process, command_queue, result_queue
        client.close(kill=not wait_for_shutdown)
        assert not client.alive and client._result_queue is None and client._command_queue is None
        assert ("worker_protocol_failed" if wait_for_shutdown else "worker_process_failed") in client.last_exit_reason
        # 损坏队列不能带入新一代worker；正常关闭继续保留原匹配回执语义。
        client.config.fail_unload = False
        metadata = client.load(timeout=15)
        assert metadata["pid"] != process.pid and client.last_exit_reason == ""
        client.close()
        assert client.last_exit_reason == ""
        connection.send("close-and-restart-passed")
    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=5)
        client.close(kill=True)
        connection.close()


@pytest.mark.skipif(sys.platform == "win32", reason="部分字节帧夹具使用 POSIX 管道；Windows 正常/卸载失败与重启另有真实 spawn 覆盖")
@pytest.mark.parametrize("wait_for_shutdown", [False, True], ids=["forced-disposal", "broken-shutdown-reply"])
def test_partial_frame_close_is_bounded_and_next_spawn_uses_fresh_queues(wait_for_shutdown):
    context = mp.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    probe = context.Process(target=_partial_frame_close_case, args=(wait_for_shutdown, child))
    probe.start()
    child.close()
    try:
        assert parent.poll(25), "部分帧不应让关闭或重启无限等待"
        assert parent.recv() == "close-and-restart-passed"
        probe.join(timeout=5)
        assert probe.exitcode == 0
    finally:
        if probe.is_alive():
            probe.kill()
            probe.join(timeout=5)
        parent.close()
