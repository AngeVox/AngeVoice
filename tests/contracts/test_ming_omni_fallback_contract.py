from types import SimpleNamespace

import pytest

from kokoro_tts.engines.adapters.ming_omni import MingOmniAdapter


class StubWorker:
    def __init__(self,native):
        self.native=native
        self.calls=[]
        self.closes=[]

    def close(self,*,kill):
        self.closes.append(kill)

    def stream(self,payload,**kwargs):
        mode=payload.get("delivery_mode","native")
        self.calls.append((mode,kwargs.get("terminate_on_cancel",False),payload.get("fallback_from")))
        if mode=="segmented":
            yield {"type":"started","stream_mode":"segmented","fallback_from":payload.get("fallback_from")}
            yield {"type":"audio","data":"segmented-sample"}
            yield {"type":"done"}
            return
        yield {"type":"started","stream_mode":"native"}
        if self.native=="before":
            raise RuntimeError("native fault before any PCM")
        yield {"type":"audio","data":"native-sample"}
        if self.native=="after":
            raise RuntimeError("native fault after PCM")
        yield {"type":"done"}


def adapter(provider="cuda",native=True,fault=None):
    result=object.__new__(MingOmniAdapter)
    result.cfg=SimpleNamespace(request_timeout_seconds=10)
    result.settings=SimpleNamespace(provider=provider,streaming_enabled=native)
    result._worker=StubWorker(fault)
    return result


@pytest.mark.parametrize(("provider", "enabled", "expected"), [
    ("cuda", True, "native"), ("cuda", False, "segmented"), ("cpu", True, "segmented"),
])
def test_catalog_matches_worker_even_if_environment_changes(monkeypatch, provider, enabled, expected):
    from kokoro_tts.engines.registry import EngineRegistry

    monkeypatch.setenv("MING_OMNI_PROVIDER", provider)
    monkeypatch.setenv("MING_OMNI_STREAMING_ENABLED", str(enabled))
    registry = EngineRegistry(enable_ming_omni=True)
    monkeypatch.setenv("MING_OMNI_PROVIDER", "cuda")
    monkeypatch.setenv("MING_OMNI_STREAMING_ENABLED", str(expected != "native"))
    engine = adapter(provider, enabled)
    engine.settings = registry.ming_omni_settings
    assert registry.capabilities_for("ming-omni", engine.cfg).stream_mode == expected
    assert engine.capabilities().stream_mode == expected
    assert list(engine.synthesize_stream("文本"))[0]["stream_mode"] == expected


def test_early_failure_falls_back_without_leaking_native_started():
    e=adapter(fault="before")
    frames=list(e.synthesize_stream("文本"))
    assert frames[0]=={"type":"started","stream_mode":"segmented","fallback_from":"native"}
    assert [x.get("data") for x in frames if x["type"]=="audio"]==["segmented-sample"]
    assert e._worker.calls==[("native",True,None),("segmented",False,"native")]
    assert e._worker.closes==[]


def test_error_after_pcm_does_not_replay_in_segmented_mode():
    e=adapter(fault="after")
    gen=e.synthesize_stream("文本")
    assert next(gen)["stream_mode"]=="native"
    assert next(gen)["data"]=="native-sample"
    with pytest.raises(RuntimeError,match="after PCM"):
        next(gen)
    assert e._worker.calls==[("native",True,None)]
    assert e._worker.closes==[]


@pytest.mark.parametrize(("provider","native"),[("cpu",True),("cuda",False)])
def test_no_native_requested_goes_direct_to_segments(provider,native):
    e=adapter(provider,native)
    assert list(e.synthesize_stream("文本"))[0]["stream_mode"]=="segmented"
    assert e._worker.calls==[("segmented",False,"")]


def test_cancel_before_request_is_neither_started_nor_retried():
    from fastapi import HTTPException
    e=adapter()
    with pytest.raises(HTTPException) as exc:
        list(e.synthesize_stream("文本",cancel_check=lambda:True))
    assert exc.value.status_code==499 and e._worker.calls==[]


@pytest.mark.parametrize("terminal", ["error", "done"])
def test_empty_stream_retires_only_its_own_worker(terminal):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from threading import Event, RLock
    from kokoro_tts.workers.process_worker import EngineProcessClient, WorkerResult

    engine = adapter()
    worker = engine._worker = object.__new__(EngineProcessClient)
    worker._request_lock, worker._lifecycle_lock = RLock(), RLock()
    worker.config, worker.engine_id, worker.logger = engine.cfg, "ming-omni", None
    first, second = object(), object()
    worker._process = first
    closed = []
    def retire(*, kill):
        assert kill
        closed.append(worker._process)
        worker._process = None
    worker._close_locked = retire
    queue = Queue()
    queue.put(WorkerResult("a", terminal, "native failed"))
    worker._send = lambda *_: "a"
    worker._require_result_queue = lambda: queue
    worker._raise_if_worker_exited = lambda: None
    worker._drain_stream_tail = lambda *args, **kwargs: iter(())
    released, active, retry = Event(), Event(), Event()
    native = worker.stream

    def interleave(payload, **kwargs):
        if payload.get("delivery_mode") == "segmented":
            retry.set()
            with worker._request_lock:
                yield {"type": "audio", "data": "retry"}
            return
        try:
            yield from native(payload, **kwargs)
        finally:
            released.set()
            assert active.wait(3)

    def next_request():
        assert released.wait(3)
        with worker._request_lock:
            worker._process = second
            active.set()
            assert retry.wait(3)
            assert worker._process is second

    worker.stream = interleave
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(next_request)
        assert list(engine.synthesize_stream("A"))[0]["data"] == "retry"
        future.result()
    assert closed == [first]


def test_only_overload_is_attenuated_and_waveform_is_preserved():
    import numpy as np
    from kokoro_tts.engines.adapters.ming_omni import _protect_offline_peaks

    quiet = np.array([0, 0.2, -1.0], dtype=np.float32)
    assert _protect_offline_peaks(quiet) is quiet
    loud = np.array([0, -1.26, 0.63, 1.1], dtype=np.float32)
    result = _protect_offline_peaks(loud)
    assert result.dtype == loud.dtype
    assert max(abs(result)) == pytest.approx(10 ** (-1 / 20))
    np.testing.assert_allclose(result, loud * (10 ** (-1 / 20) / 1.26), rtol=1e-6)
