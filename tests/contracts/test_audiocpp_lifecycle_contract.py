"""Exercise audio.cpp model/session ownership without requiring a native build."""

import ctypes as c
import struct
from pathlib import Path

import pytest

from kokoro_tts.engines import audiocpp


class _FakeFunction:
    def __init__(self, callback):
        self.callback = callback
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        return self.callback(*args)


class _FakeLibrary:
    def __init__(self):
        self.events = []
        self.next_handle = 100
        self.samples = (c.c_float * 4)(0.125, -0.25, 0.5, -0.75)
        self.fail_model_load = False
        self._install("abi_version", lambda: 0x000600)
        self._install("last_error", lambda: b"fake native failure")
        self._install("registry_create", self.registry_create)
        self._install("model_load", self.model_load)
        self._install("session_create", self.session_create)
        self._install("session_backend", self.session_backend)
        self._install("session_run", self.session_run)
        self._install("request_create", self.request_create)
        self._install("request_set_text", lambda *_: 0)
        self._install("request_set_option", lambda *_: 0)
        self._install("request_set_voice_audio", lambda *_: 0)
        self._install("result_audio", self.result_audio)
        for kind in ("registry", "model", "session", "request", "result"):
            self._install(
                f"{kind}_free",
                lambda handle, name=kind: self.events.append((f"{name}_free", self.value(handle))),
            )

    def _install(self, name, callback):
        setattr(self, f"audiocpp_{name}", _FakeFunction(callback))

    def handle(self):
        self.next_handle += 1
        return self.next_handle

    @staticmethod
    def value(handle):
        return handle.value if isinstance(handle, c.c_void_p) else int(handle)

    @staticmethod
    def set_out(pointer, ctype, value):
        c.cast(pointer, c.POINTER(ctype))[0] = value

    def registry_create(self, _config, output):
        self.events.append(("registry_create",))
        self.set_out(output, c.c_void_p, c.c_void_p(self.handle()))
        return 0

    def model_load(self, registry, weights, config, _options, output):
        self.events.append(("model_load", self.value(registry), weights))
        if self.fail_model_load:
            return 7
        self.set_out(output, c.c_void_p, c.c_void_p(self.handle()))
        return 0

    def session_create(self, model, task, mode, backend_ptr, _options, output):
        backend = c.cast(backend_ptr, c.POINTER(audiocpp._BackendConfig)).contents
        handle = self.handle()
        self.events.append(
            ("session_create", self.value(model), task.decode(), mode.decode(), backend.backend.decode(), handle)
        )
        self.set_out(output, c.c_void_p, c.c_void_p(handle))
        return 0

    def session_backend(self, _session, provider_out, device_out, name_out, _impl_out):
        self.set_out(provider_out, c.c_char_p, c.c_char_p(b"cpu"))
        self.set_out(device_out, c.c_int, 0)
        self.set_out(name_out, c.c_char_p, c.c_char_p(b"Fake CPU"))
        return 0

    def request_create(self):
        handle = self.handle()
        self.events.append(("request_create", handle))
        return handle

    def session_run(self, session, request, output):
        self.events.append(("session_run", self.value(session), self.value(request)))
        self.set_out(output, c.c_void_p, c.c_void_p(self.handle()))
        return 0

    def result_audio(self, _result, samples_out, frames_out, rate_out, channels_out):
        self.set_out(samples_out, audiocpp._FloatPointer, c.cast(self.samples, audiocpp._FloatPointer))
        self.set_out(frames_out, c.c_size_t, 4)
        self.set_out(rate_out, c.c_int, 24000)
        self.set_out(channels_out, c.c_int, 1)
        return 0


def _install_fake_library(monkeypatch, tmp_path: Path):
    library = tmp_path / "libaudiocpp.so"
    weights = tmp_path / "model.gguf"
    library.write_bytes(b"test library placeholder")
    weights.write_bytes(b"test weights placeholder")
    fake = _FakeLibrary()
    monkeypatch.setattr(audiocpp.c, "CDLL", lambda _path: fake)
    return fake, library, weights


def test_model_reuses_weights_for_task_sessions_and_releases_handles_in_order(monkeypatch, tmp_path):
    fake, library, weights = _install_fake_library(monkeypatch, tmp_path)
    model = audiocpp.AudioCppModel(library, weights, family="cosyvoice3")
    with pytest.raises(ValueError, match="offline sessions only"):
        model.get_session(task="vdes", mode="streaming", provider="cpu", threads=4)

    clone = model.get_session(task="clon", provider="cpu", threads=4)
    assert model.get_session(task="clon", provider="cpu", threads=4) is clone

    assert clone.synthesis_progress == "opaque"
    result = clone.render("你好", options={"seed": "42"})
    assert result.sample_rate == 24000
    assert result.channels == 1
    assert result.frames == 4
    assert result.samples == struct.pack("<4f", 0.125, -0.25, 0.5, -0.75)
    assert clone.device_name == "Fake CPU"

    design = model.get_session(task="vdes", provider="cpu", threads=4)
    assert design is not clone
    assert clone.closed
    with pytest.raises(audiocpp.AudioCppError, match="session is closed"):
        clone.render("再次调用", options={})

    assert sum(event[0] == "model_load" for event in fake.events) == 1
    assert sum(event[0] == "session_create" for event in fake.events) == 2
    assert [event[0] for event in fake.events if event[0] in {"result_free", "request_free"}] == [
        "result_free", "request_free",
    ]
    session_free = next(i for i, event in enumerate(fake.events) if event[0] == "session_free")
    next_session_create = max(i for i, event in enumerate(fake.events) if event[0] == "session_create")
    assert session_free < next_session_create

    model.close()
    model.close()
    names = [event[0] for event in fake.events]
    assert names.count("session_free") == 2
    assert names.index("session_free") < names.index("model_free") < names.index("registry_free")
    with pytest.raises(audiocpp.AudioCppError, match="model is closed"):
        model.get_session(task="clon", provider="cpu", threads=4)


@pytest.mark.parametrize(("symbol", "capability"), [
    ("angevoice_session_run_v1", "native_segments_v1"),
    ("angevoice_session_run_v2", "native_units_v2"),
])
def test_native_progress_is_synchronous_request_scoped_and_fails_closed(monkeypatch, tmp_path, symbol, capability):
    from concurrent.futures import ThreadPoolExecutor

    from kokoro_tts.workers.watchdog import reporting

    fake, library, weights = _install_fake_library(monkeypatch, tmp_path)
    callbacks, units = [], []

    def run(session, request, output, callback, context):
        callbacks.append(callback)
        if len(callbacks) == 1:
            assert callback(1, context) == callback(2, context) == 0
        elif len(callbacks) == 2:
            assert callbacks[0](3, context) != 0  # ended invocation
            assert callback(1, context) == 0
            assert callback(1, context) != 0  # duplicate
        elif len(callbacks) == 3:
            with ThreadPoolExecutor(1) as pool:
                assert pool.submit(callback, 1, context).result() != 0
        else:
            assert callback(1, context) != 0
        return fake.session_run(session, request, output)

    fake._install("angevoice_session_run_v1", lambda *_: pytest.fail("v2 should take precedence"))
    fake._install(symbol, run)
    model = audiocpp.AudioCppModel(library, weights, family="cosyvoice3")
    try:
        session = model.get_session(task="clon", provider="cpu", threads=1)
        assert session.synthesis_progress == capability
        with reporting(lambda: units.append(len(callbacks))):
            assert session.render("第一句。第二句。", options={}).frames == 4
            for _ in range(2):
                with pytest.raises(audiocpp.AudioCppError, match="Invalid native synthesis progress"):
                    session.render("测试。", options={})
        with reporting(lambda: (_ for _ in ()).throw(InterruptedError())):
            with pytest.raises(InterruptedError):
                session.render("取消。", options={})
        assert units == [1, 1, 2]
        for name in ("result_free", "request_free"):
            assert sum(event[0] == name for event in fake.events) == 4
    finally:
        model.close()


def test_closing_one_session_allows_a_fresh_session_without_reloading_model(monkeypatch, tmp_path):
    fake, library, weights = _install_fake_library(monkeypatch, tmp_path)
    model = audiocpp.AudioCppModel(library, weights, family="cosyvoice3")

    first = model.get_session(task="clon", provider="cpu", threads=4)
    first.close()
    second = model.get_session(task="clon", provider="cpu", threads=4)

    assert second is not first
    assert sum(event[0] == "model_load" for event in fake.events) == 1
    assert sum(event[0] == "session_create" for event in fake.events) == 2
    assert sum(event[0] == "session_free" for event in fake.events) == 1
    model.close()


def test_failed_model_load_releases_registry(monkeypatch, tmp_path):
    fake, library, weights = _install_fake_library(monkeypatch, tmp_path)
    fake.fail_model_load = True

    with pytest.raises(audiocpp.AudioCppError, match="model_load failed"):
        audiocpp.AudioCppModel(library, weights, family="cosyvoice3")

    names = [event[0] for event in fake.events]
    assert names == ["registry_create", "model_load", "registry_free"]
