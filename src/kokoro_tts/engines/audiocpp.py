"""Shared audio.cpp C ABI bindings with explicit model/session lifetimes."""

from __future__ import annotations

import ctypes as c
import os
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from threading import RLock, get_ident

from ..workers.watchdog import completed_unit

_Handle = c.c_void_p
_HandleOutput = c.POINTER(_Handle)
_FloatPointer = c.POINTER(c.c_float)
_SegmentCallback = c.CFUNCTYPE(c.c_int, c.c_uint64, c.c_void_p)
_PROGRESS_APIS = (("angevoice_session_run_v2", "native_units_v2"),
                  ("angevoice_session_run_v1", "native_segments_v1"))


class AudioCppError(RuntimeError):
    """The native runtime could not complete an operation."""


@dataclass(frozen=True, slots=True)
class FloatPCM:
    """Owned, interleaved float32 audio at the reported sample rate."""

    samples: bytes
    sample_rate: int
    channels: int

    def __post_init__(self) -> None:
        if self.channels <= 0 or self.sample_rate <= 0:
            raise ValueError("PCM sample rate and channel count must be positive")
        if not self.samples or len(self.samples) % (self.channels * c.sizeof(c.c_float)):
            raise ValueError("PCM must contain complete float32 frames")

    @property
    def frames(self) -> int:
        return len(self.samples) // (self.channels * c.sizeof(c.c_float))


def mono_pcm_samples(pcm: FloatPCM, *, sample_rate: int):
    """Return mono audio only when the runtime produced finite samples."""
    import numpy as np

    if (pcm.sample_rate, pcm.channels) != (sample_rate, 1):
        raise RuntimeError(f"audio.cpp did not return {sample_rate} Hz mono PCM")
    samples = np.frombuffer(pcm.samples, dtype=np.float32)
    if not np.isfinite(samples).all():
        raise RuntimeError("audio.cpp returned non-finite PCM samples")
    return samples


class _ModelConfig(c.Structure):
    _fields_ = [
        ("family_hint", c.c_char_p),
        ("config_id", c.c_char_p),
        ("weight_id", c.c_char_p),
        ("model_spec_override", c.c_char_p),
    ]


class _BackendConfig(c.Structure):
    _fields_ = [("backend", c.c_char_p), ("device", c.c_int), ("threads", c.c_int)]


def _utf8(value: str) -> bytes:
    if "\0" in value:
        raise ValueError("audio.cpp text and options cannot contain a NUL character")
    return value.encode("utf-8")


class AudioCppRuntime:
    """Load and bind one audio.cpp shared library inside its owning worker."""

    def __init__(self, library: Path) -> None:
        self.path = Path(library).resolve(strict=True)
        self._api = c.CDLL(os.fsdecode(self.path))
        self.abi_version = self._bind_symbols()

    def _bind(self, name, result_type, *argument_types):
        function = getattr(self._api, f"audiocpp_{name}")
        function.restype = result_type
        function.argtypes = argument_types
        return function

    def _bind_symbols(self) -> tuple[int, int, int]:
        packed = self._bind("abi_version", c.c_uint32)()
        version = packed >> 16, (packed >> 8) & 0xff, packed & 0xff
        if version[0] != 0 or version[1] < 6:
            raise AudioCppError(f"audio.cpp ABI 0.6 or later within ABI 0 required, found {version}")

        self._bind("last_error", c.c_char_p)
        self._bind("registry_create", c.c_int, c.c_char_p, _HandleOutput)
        self._bind("model_load", c.c_int, _Handle, c.c_char_p, c.POINTER(_ModelConfig), _Handle, _HandleOutput)
        self._bind(
            "session_create", c.c_int, _Handle, c.c_char_p,
            c.c_char_p, c.POINTER(_BackendConfig), _Handle, _HandleOutput,
        )
        self._bind(
            "session_backend", c.c_int, _Handle, c.POINTER(c.c_char_p), c.POINTER(c.c_int),
            c.POINTER(c.c_char_p), c.POINTER(c.c_char_p),
        )
        self._bind("session_run", c.c_int, _Handle, _Handle, _HandleOutput)
        self.synthesis_progress = "opaque"
        self._progress_api = None
        for symbol, capability in _PROGRESS_APIS:
            if hasattr(self._api, f"audiocpp_{symbol}"):
                self._bind(symbol, c.c_int, _Handle, _Handle, _HandleOutput, _SegmentCallback, _Handle)
                self._progress_api, self.synthesis_progress = symbol, capability
                break
        self._bind("request_create", _Handle)
        self._bind("request_set_text", c.c_int, _Handle, c.c_char_p, c.c_char_p)
        self._bind("request_set_option", c.c_int, _Handle, c.c_char_p, c.c_char_p)
        self._bind("request_set_voice_audio", c.c_int, _Handle, _FloatPointer, c.c_size_t, c.c_int, c.c_int)
        self._bind(
            "result_audio", c.c_int, _Handle, c.POINTER(_FloatPointer), c.POINTER(c.c_size_t),
            c.POINTER(c.c_int), c.POINTER(c.c_int),
        )
        for kind in ("registry", "model", "session", "request", "result"):
            self._bind(f"{kind}_free", None, _Handle)
        return version

    def supports_ming_scene_speaker_only(self) -> bool:
        """Old external libraries remain usable for ordinary synthesis."""
        symbol = "angevoice_ming_scene_speaker_only_v1"
        return hasattr(self._api, f"audiocpp_{symbol}") and self._bind(symbol, c.c_int)() == 1

    def supports_ming_music_budget(self) -> bool:
        symbol = "angevoice_ming_music_budget_v1"
        return hasattr(self._api, f"audiocpp_{symbol}") and self._bind(symbol, c.c_int)() == 1

    def run_offline(self, session, request, result):
        """The progress callback is borrowed only for this synchronous call, never stored on the session."""
        if self._progress_api is None:
            return self.call("session_run", session, request, result)
        active, owner, expected, failure = True, get_ident(), 1, None

        @_SegmentCallback
        def notify(sequence, _context):
            nonlocal expected, failure
            if not active or failure is not None:
                return 1
            try:
                if get_ident() != owner or sequence != expected:
                    raise AudioCppError("Invalid native synthesis progress")
                completed_unit()
                expected += 1
                return 0
            except BaseException as exc:
                # Never propagate a Python exception through the C callback.
                failure = exc
                return 1

        try:
            self.call(self._progress_api, session, request, result, notify, None)
        finally:
            active = False
            if failure is not None:
                raise failure

    def call(self, name: str, *arguments) -> None:
        status = getattr(self._api, f"audiocpp_{name}")(*arguments)
        if status:
            detail = (self._api.audiocpp_last_error() or b"").decode(errors="replace")
            raise AudioCppError(f"audio.cpp {name} failed ({status}): {detail}")


class AudioCppModel:
    """Own one registry/model and at most one task-specific session.

    Switching task/mode releases the previous session before creating the
    next one, avoiding simultaneous task caches over the same model. The
    model remains loaded until close. Calls are serialized because audio.cpp
    handles are not thread-safe.
    """

    def __init__(self, library: Path, weights: Path, *, family: str, model_spec: Path | None = None) -> None:
        self.runtime = AudioCppRuntime(library)
        self.weights = Path(weights).resolve(strict=True)
        self.family = str(family).strip()
        if not self.family:
            raise ValueError("audio.cpp model family is required")

        self._lock = RLock()
        self._handles = ExitStack()
        self._session: AudioCppSession | None = None
        self._session_key: tuple[str, str, str, int, int] | None = None
        self._registry = _Handle()
        self._model = _Handle()
        self._closed = False

        try:
            try:
                self.runtime.call("registry_create", None, c.byref(self._registry))
            except BaseException:
                if self._registry:
                    self.runtime._api.audiocpp_registry_free(self._registry)
                    self._registry = _Handle()
                raise
            if not self._registry:
                raise AudioCppError("audio.cpp returned an empty registry handle")
            self._handles.callback(self.runtime._api.audiocpp_registry_free, self._registry)

            override = os.fsencode(Path(model_spec).resolve(strict=True)) if model_spec is not None else None
            config = _ModelConfig(_utf8(self.family), None, None, override)
            try:
                self.runtime.call(
                    "model_load", self._registry, os.fsencode(self.weights),
                    c.byref(config), None, c.byref(self._model),
                )
            except BaseException:
                if self._model:
                    self.runtime._api.audiocpp_model_free(self._model)
                    self._model = _Handle()
                raise
            if not self._model:
                raise AudioCppError("audio.cpp returned an empty model handle")
            self._handles.callback(self.runtime._api.audiocpp_model_free, self._model)
        except BaseException:
            self._handles.close()
            self._registry = _Handle()
            self._model = _Handle()
            self._closed = True
            raise

    def get_session(
        self,
        *,
        task: str,
        mode: str = "offline",
        provider: str,
        threads: int,
        device: int = 0,
    ) -> AudioCppSession:
        key = (str(task), str(mode), str(provider), int(threads), int(device))
        with self._lock:
            if self._closed:
                raise AudioCppError("audio.cpp model is closed")
            existing = self._session
            if existing is not None and not existing.closed and self._session_key == key:
                return existing
            if existing is not None:
                existing.close()
            session = AudioCppSession(
                self, task=key[0], mode=key[1], provider=key[2], threads=key[3], device=key[4],
            )
            self._session = session
            self._session_key = key
            return session

    def _forget_session(self, session: AudioCppSession) -> None:
        if self._session is session:
            self._session = None
            self._session_key = None

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            if self._session is not None:
                self._session.close()
            self._handles.close()
            self._model = _Handle()
            self._registry = _Handle()
            self._closed = True


def _session_modes(model):
    return ("offline", "streaming") if getattr(model, "family", "") == "ming_omni_tts" else ("offline",)


class AudioCppSession:
    """Own one task/mode session whose parent model must outlive it."""

    def __init__(
        self,
        model: AudioCppModel,
        *,
        task: str,
        mode: str,
        provider: str,
        threads: int,
        device: int = 0,
    ) -> None:
        if provider not in {"cpu", "cuda"}:
            raise ValueError(f"Unsupported audio.cpp provider: {provider}")
        if not task or mode not in _session_modes(model):
            raise ValueError("audio.cpp exposes offline sessions only for this request")
        if threads < 1 or device < 0:
            raise ValueError("audio.cpp requires a positive thread count and a non-negative device index")

        self._model = model
        self._runtime = model.runtime
        self.synthesis_progress = self._runtime.synthesis_progress
        self._key = (task, mode, provider, threads, device)
        self._handles = ExitStack()
        self._session = _Handle()
        self._closed = False
        self.actual_provider = ""
        self.device_index = -1
        self.device_name = ""

        with model._lock:
            if model._closed:
                raise AudioCppError("audio.cpp model is closed")
            try:
                backend = _BackendConfig(_utf8(provider), device, threads)
                try:
                    self._runtime.call(
                        "session_create", model._model, _utf8(task), _utf8(mode),
                        c.byref(backend), None, c.byref(self._session),
                    )
                except BaseException:
                    if self._session:
                        self._runtime._api.audiocpp_session_free(self._session)
                        self._session = _Handle()
                    raise
                if not self._session:
                    raise AudioCppError("audio.cpp returned an empty session handle")
                self._handles.callback(self._runtime._api.audiocpp_session_free, self._session)

                actual_provider, actual_device, device_name = c.c_char_p(), c.c_int(), c.c_char_p()
                self._runtime.call(
                    "session_backend", self._session, c.byref(actual_provider),
                    c.byref(actual_device), c.byref(device_name), None,
                )
                self.actual_provider = (actual_provider.value or b"").decode()
                self.device_index = actual_device.value
                self.device_name = (device_name.value or b"").decode(errors="replace")
                if self.actual_provider != provider or self.device_index != device:
                    raise AudioCppError(
                        f"Requested audio.cpp device {provider}:{device}, "
                        f"received {self.actual_provider}:{self.device_index}"
                    )
            except BaseException:
                self._handles.close()
                self._session = _Handle()
                self._closed = True
                raise

    @property
    def closed(self) -> bool:
        return self._closed

    def render(
        self,
        text: str,
        *,
        options: Mapping[str, str],
        reference: FloatPCM | None = None,
    ) -> FloatPCM:
        with self._model._lock:
            if self._closed or self._model._closed or not self._session:
                raise AudioCppError("audio.cpp session is closed")

            with ExitStack() as handles:
                request = self._runtime._api.audiocpp_request_create()
                if not request:
                    raise AudioCppError("audio.cpp could not allocate a request")
                handles.callback(self._runtime._api.audiocpp_request_free, request)
                self._runtime.call("request_set_text", request, _utf8(text), None)
                for key, value in options.items():
                    self._runtime.call("request_set_option", request, _utf8(key), _utf8(value))
                if reference is not None:
                    sample_count = reference.frames * reference.channels
                    reference_samples = (c.c_float * sample_count).from_buffer_copy(reference.samples)
                    self._runtime.call(
                        "request_set_voice_audio", request, reference_samples,
                        reference.frames, reference.sample_rate, reference.channels,
                    )

                result = _Handle()
                try:
                    self._runtime.run_offline(self._session, request, c.byref(result))
                except BaseException:
                    if result:
                        self._runtime._api.audiocpp_result_free(result)
                    raise
                if not result:
                    raise AudioCppError("audio.cpp returned an empty result handle")
                handles.callback(self._runtime._api.audiocpp_result_free, result)

                samples, frames, rate, channels = _FloatPointer(), c.c_size_t(), c.c_int(), c.c_int()
                self._runtime.call(
                    "result_audio", result, c.byref(samples), c.byref(frames),
                    c.byref(rate), c.byref(channels),
                )
                if not samples or not frames.value or rate.value <= 0 or channels.value <= 0:
                    raise AudioCppError("audio.cpp returned invalid audio")
                # PCM is borrowed from the result. Copy it before releasing the native handle.
                size = frames.value * channels.value * c.sizeof(c.c_float)
                return FloatPCM(c.string_at(samples, size), rate.value, channels.value)

    def render_stream(self, text, *, options, on_pcm, reference=None):
        """Emit owned PCM from the native callbacks, then verify the result tail."""
        from hashlib import sha256

        with self._model._lock, ExitStack() as handles:
            if self._closed or self._model._closed or self._key[1] != "streaming":
                raise AudioCppError("audio.cpp streaming session is not available")
            api = self._runtime
            callback_type = c.CFUNCTYPE(None, _Handle, _Handle)
            setter = api._bind("stream_set_event_callback", c.c_int, _Handle, callback_type, _Handle)
            api._bind("stream_start", c.c_int, _Handle, _Handle)
            api._bind("stream_finish", c.c_int, _Handle, _HandleOutput)
            api._bind("event_as_result", _Handle, _Handle)
            api._bind("event_is_final", c.c_int, _Handle)
            request = api._api.audiocpp_request_create()
            if not request:
                raise AudioCppError("audio.cpp could not allocate a streaming request")
            handles.callback(api._api.audiocpp_request_free, request)
            api.call("request_set_text", request, _utf8(text), None)
            for key, value in options.items():
                api.call("request_set_option", request, _utf8(key), _utf8(value))
            if reference is not None:
                buf = (c.c_float * (reference.frames * reference.channels)).from_buffer_copy(reference.samples)
                api.call("request_set_voice_audio", request, buf, reference.frames,
                         reference.sample_rate, reference.channels)

            def read_pcm(result):
                data, frames, rate, channels = _FloatPointer(), c.c_size_t(), c.c_int(), c.c_int()
                api.call("result_audio", result, c.byref(data), c.byref(frames),
                         c.byref(rate), c.byref(channels))
                if not data or not frames.value or rate.value <= 0 or channels.value <= 0:
                    raise AudioCppError("audio.cpp stream returned invalid PCM")
                return FloatPCM(c.string_at(data, frames.value * channels.value * 4), rate.value, channels.value)

            pcm_hash = sha256()
            failures = []
            count = 0

            @callback_type
            def receive(event, _):
                nonlocal count
                if failures:
                    return
                try:
                    chunk = read_pcm(api._api.audiocpp_event_as_result(event))
                except AudioCppError as exc:
                    if not api._api.audiocpp_event_is_final(event):
                        failures.append(exc)
                    return
                try:
                    on_pcm(chunk)
                    count += chunk.frames
                    pcm_hash.update(chunk.samples)
                except Exception as exc:
                    failures.append(exc)

            api.call("stream_set_event_callback", self._session, receive, None)
            result = _Handle()
            try:
                api.call("stream_start", self._session, request)
                api.call("stream_finish", self._session, c.byref(result))
                if failures:
                    raise AudioCppError("audio.cpp PCM callback failed") from failures[0]
                final = read_pcm(result)
                if not count or count != final.frames or pcm_hash.digest() != sha256(final.samples).digest():
                    raise AudioCppError("audio.cpp stream tail did not match final PCM")
                return count
            finally:
                if result:
                    api._api.audiocpp_result_free(result)
                setter(self._session, callback_type(), None)

    def close(self) -> None:
        with self._model._lock:
            if self._closed:
                return
            self._handles.close()
            self._session = _Handle()
            self._closed = True
            self._model._forget_session(self)
