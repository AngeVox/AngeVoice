import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kokoro_tts.config import TTSConfig
from kokoro_tts.moss_engine import MossNanoEngine


@pytest.mark.parametrize("isolated,initialized", [(True, True), (True, False), (False, False), (False, True)])
def test_unload_only_cleans_existing_local_cuda_context(monkeypatch, isolated, initialized):
    cuda = Mock()
    cuda.is_initialized.return_value = initialized
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    engine = MossNanoEngine(TTSConfig(), execution_provider="cuda", process_isolation=isolated)
    worker = Mock()
    if isolated:
        engine._process_client = worker
    engine.unload()
    if isolated:
        worker.close.assert_called_once_with(kill=False)
        assert not cuda.mock_calls
    expected = int(initialized and not isolated)
    assert cuda.empty_cache.call_count == cuda.ipc_collect.call_count == expected


@pytest.mark.parametrize("stream", [False, True])
def test_isolated_parent_forwards_text_without_local_segmentation(monkeypatch, stream):
    engine = MossNanoEngine(TTSConfig(), execution_provider="cuda", process_isolation=True)
    engine._loaded = True
    clean = Mock()
    segment = Mock()
    monkeypatch.setattr(engine, "_clean_text", clean)
    monkeypatch.setattr(engine, "_segment_text", segment)
    send = Mock(return_value=[])
    if stream:
        monkeypatch.setattr(engine, "_synthesize_stream_process_isolated", send)
        list(engine.synthesize_stream("你好。", text_prepared=True))
    else:
        monkeypatch.setattr(engine, "_synthesize_array_process_isolated", send)
        engine.synthesize_array("你好。", text_prepared=True)
    send.assert_called_once()
    assert send.call_args.kwargs["text"] == "你好。"
    assert send.call_args.kwargs["text_prepared"] is True
    clean.assert_not_called()
    segment.assert_not_called()
