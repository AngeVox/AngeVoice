import sys
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest

from kokoro_tts.moss import runtime


@pytest.mark.parametrize("provider", ["cpu", "cuda"])
@pytest.mark.parametrize("legacy", [False, True])
def test_runtime_output_stays_outside_installation(monkeypatch, tmp_path, provider, legacy):
    def current(*, output_dir, **kwargs):
        return Path(output_dir)

    def previous(*, model_dir, thread_count, max_new_frames, do_sample, sample_mode, execution_provider):
        return execution_provider

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(version=SimpleNamespace(cuda=None)))
    module = SimpleNamespace(OnnxTtsRuntime=previous if legacy else current)
    monkeypatch.setitem(sys.modules, "onnx_tts_runtime", module)
    monkeypatch.setattr(runtime.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(runtime, "ensure_moss_model_dir", lambda *a, **kw: tmp_path / "models")
    monkeypatch.setattr(runtime, "ensure_moss_audio_tokenizer_dir", lambda *a, **kw: None)
    config = SimpleNamespace(
        moss_cpu_threads=2, moss_max_new_frames=320, moss_sample_mode="fixed", moss_cuda_memory_limit_mb=0,
    )
    result = runtime.create_runtime(config=config, provider=provider, provider_patch_lock=Lock(), logger=None)
    if legacy:
        assert result == provider
    else:
        assert result.is_dir() and result.parent == tmp_path
        assert result == Path(runtime.temp_output_path()).parent


def test_no_gpu_rejected_before_native_session_creation(monkeypatch):
    torch = SimpleNamespace(version=SimpleNamespace(cuda="11.8"), cuda=SimpleNamespace(is_available=lambda: False))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "onnx_tts_runtime", None)
    with pytest.raises(RuntimeError, match="no NVIDIA device"):
        runtime.create_runtime(config=SimpleNamespace(), provider="cuda", provider_patch_lock=Lock(), logger=None)
