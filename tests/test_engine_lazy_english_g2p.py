"""Hermetic lifecycle regressions for lazy English G2P initialization."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import sys
import threading
import time
from types import ModuleType, SimpleNamespace

import pytest

from kokoro_tts.config import TTSConfig
from kokoro_tts.engine import TTSEngine
import kokoro_tts.engine as engine_module


@pytest.fixture
def lazy_engine(monkeypatch, tmp_path):
    state = SimpleNamespace(
        language_codes=[],
        english_creations=0,
        english_repo_ids=[],
        fail_english=False,
        fail_phonemes=False,
        creation_delay=0.0,
        fail_stage=None,
        load_error=RuntimeError("fake runtime construction failed"),
        initialize_english_during_load=False,
    )

    class FakeKModel:
        MODEL_NAMES = {}

        def __init__(self, **_kwargs):
            if state.fail_stage == "model":
                raise state.load_error

        def to(self, _device):
            if state.fail_stage == "device":
                raise state.load_error
            return self

        def eval(self):
            if state.fail_stage == "eval":
                raise state.load_error
            return self

    class FakeKPipeline:
        def __init__(self, *, lang_code, repo_id, model, en_callable=None, **_kwargs):
            state.language_codes.append(lang_code)
            if lang_code == "z":
                if state.initialize_english_during_load:
                    en_callable("Hello")
                if state.fail_stage == "pipeline":
                    raise state.load_error
            if lang_code == "a":
                state.english_creations += 1
                state.english_repo_ids.append(repo_id)
                if state.creation_delay:
                    time.sleep(state.creation_delay)
                if state.fail_english:
                    raise RuntimeError("fake English G2P initialization failed")
            self.lang_code = lang_code
            self.repo_id = repo_id
            self.model = model
            self.en_callable = en_callable

        def __call__(self, text):
            if self.lang_code == "a" and state.fail_phonemes:
                raise RuntimeError("fake English phoneme generation failed")
            yield SimpleNamespace(phonemes=f"phonemes:{text}")

    fake_kokoro = ModuleType("kokoro")
    fake_kokoro.KModel = FakeKModel
    fake_kokoro.KPipeline = FakeKPipeline
    fake_torch = ModuleType("torch")
    fake_torch.set_num_threads = lambda _count: None
    monkeypatch.setitem(sys.modules, "kokoro", fake_kokoro)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(engine_module, "has_valid_kokoro_local_assets", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(engine_module, "_single_layer_rnn_dropout_compat", lambda: nullcontext())

    engine = TTSEngine(TTSConfig(model_dir=tmp_path, device="cpu", model_source="offline"))
    engine.load()
    try:
        yield engine, state
    finally:
        engine.unload()


def test_load_builds_only_chinese_pipeline(lazy_engine):
    engine, state = lazy_engine

    assert state.language_codes == ["z"]
    assert engine._en_pipeline is None
    assert engine._zh_pipeline is not None


def test_kokoro_pipeline_receives_contextual_readings(lazy_engine, monkeypatch):
    engine, _ = lazy_engine
    received = []

    def pipeline(text, *, voice, speed):
        received.append(text)
        yield SimpleNamespace(audio=None)

    monkeypatch.setattr(engine, "_resolve_voice_for_pipeline", lambda voice: voice)
    engine._synthesize_segment(pipeline, "录音时长，孩子长大了。", "zm_010", 1.0)

    assert received == ["录音时常，孩子长大了。"]


@pytest.fixture
def mandarin_phone_map(monkeypatch):
    module = ModuleType("misaki.zh_frontend")
    module.ZH_MAP = {
        "ch": "ㄔ", "zh": "ㄓ", "z": "ㄗ", "n": "ㄋ", "j": "ㄐ",
        "ang": "ㄤ", "ii": "ㄭ", "iii": "十", "v": "ㄩ", "ueng": "瓮",
        **{tone: tone for tone in "12345"},
    }
    monkeypatch.setitem(sys.modules, "misaki.zh_frontend", module)


@pytest.mark.parametrize(
    ("syllable", "phones"),
    [("chang2", "ㄔㄤ2"), ("zhang3", "ㄓㄤ3"), ("zhi4", "ㄓ十4"),
     ("zi3", "ㄗㄭ3"), ("nv3", "ㄋㄩ3"), ("ju2", "ㄐㄩ2"), ("weng1", "瓮1")],
)
def test_manual_pinyin_matches_kokoro_phone_symbols(mandarin_phone_map, syllable, phones):
    from kokoro_tts.text.kokoro_pinyin import pinyin_to_kokoro_phones

    assert pinyin_to_kokoro_phones(syllable) == phones


def test_request_rejects_unreadable_kokoro_pinyin(mandarin_phone_map):
    from fastapi import HTTPException
    from kokoro_tts.validation import prepare_text_for_synthesis

    with pytest.raises(HTTPException) as error:
        prepare_text_for_synthesis("请把<foo2>读出来。", TTSConfig(), model_id="kokoro")
    assert error.value.status_code == 400
    assert error.value.detail["code"] == "INVALID_PINYIN_TAG"


def test_kokoro_synthesizes_every_chunk_of_annotated_text(lazy_engine, mandarin_phone_map, monkeypatch):
    import numpy as np

    engine, _ = lazy_engine
    monkeypatch.setattr(engine, "_resolve_voice_for_pipeline", lambda voice: voice)
    monkeypatch.setattr(sys.modules["torch"], "Tensor", type("Tensor", (), {}), raising=False)
    received = []

    class Pipeline:
        def g2p(self, text):
            return {"录音": "ㄌㄨ4阴1", "结束。": "ㄐㄝ2ㄕㄨ4."}[text], None

        def generate_from_tokens(self, phones, *, voice, speed):
            received.append(phones)
            yield SimpleNamespace(audio=np.ones(2, dtype=np.float32))

    audio = engine._synthesize_segment(Pipeline(), "录音 <chang2>" + "<zhang3>" * 170 + " 结束。", "zm_010", 1.0)
    assert len(received) == 2
    assert all(len(phones) <= 510 for phones in received)
    assert "".join(received) == "ㄌㄨ4阴1 ㄔㄤ2" + "ㄓㄤ3" * 170 + " ㄐㄝ2ㄕㄨ4."
    assert len(audio) == 4


@pytest.mark.parametrize("stage", ["model", "device", "eval", "pipeline"])
@pytest.mark.parametrize("error_type", [RuntimeError, KeyboardInterrupt])
def test_failed_load_clears_owned_runtime_and_allows_retry(lazy_engine, stage, error_type):
    engine, state = lazy_engine
    engine.unload()
    state.fail_stage = stage
    state.load_error = error_type("fake runtime construction failed")
    state.initialize_english_during_load = True

    with pytest.raises(error_type) as caught:
        engine.load()

    assert caught.value is state.load_error
    assert not engine.is_loaded
    assert engine._model is None
    assert engine._zh_pipeline is None
    assert engine._en_pipeline is None

    state.fail_stage = None
    assert engine.load() is engine
    assert engine.is_loaded
    assert engine._zh_pipeline.model is engine._model
    assert engine._zh_pipeline.en_callable("Again") == "phonemes:Again"
    runtime = (engine._model, engine._zh_pipeline, engine._en_pipeline)
    creations = list(state.language_codes)
    assert engine.load() is engine
    assert runtime == (engine._model, engine._zh_pipeline, engine._en_pipeline)
    assert state.language_codes == creations
    engine.unload()
    assert not engine.is_loaded
    assert (engine._model, engine._zh_pipeline, engine._en_pipeline) == (None, None, None)


def test_first_english_callback_initializes_once_and_reuses_pipeline(lazy_engine):
    engine, state = lazy_engine
    callback = engine._zh_pipeline.en_callable

    assert callback("Hello") == "phonemes:Hello"
    assert callback("World") == "phonemes:World"

    assert state.english_creations == 1
    assert state.language_codes == ["z", "a"]
    assert engine._en_pipeline is not None


def test_failed_reload_preserves_last_successful_device(lazy_engine, monkeypatch):
    engine, state = lazy_engine
    engine.unload()
    monkeypatch.setattr(engine.config, "resolve_device", lambda: "cuda")
    state.fail_stage = "pipeline"
    with pytest.raises(RuntimeError):
        engine.load()
    assert engine.device == "cpu"
    state.fail_stage = None
    engine.load()
    assert engine.device == "cuda"
    engine.unload()
    assert engine.device == "cuda"


@pytest.mark.parametrize("message", ["WeightsUnpickler", "Unsupported operand 118"])
def test_failed_weight_load_retains_actionable_error_and_cause(lazy_engine, message):
    engine, state = lazy_engine
    engine.unload()
    state.fail_stage = "model"
    state.load_error = ValueError(message)
    with pytest.raises(RuntimeError, match="Kokoro 模型权重加载失败") as caught:
        engine.load()
    assert caught.value.__cause__ is state.load_error
    assert not engine.is_loaded
    assert engine._model is None


def test_remote_load_and_optional_thread_tuning_failure(lazy_engine, monkeypatch):
    engine, state = lazy_engine
    engine.unload()
    monkeypatch.setattr(engine, "_prepare_kokoro_load", lambda: (None, None, False))
    monkeypatch.setattr(engine_module, "resolve_model_source", lambda _config: "huggingface")

    def unavailable_thread_tuning(_count):
        raise RuntimeError("thread tuning unavailable")

    monkeypatch.setattr(sys.modules["torch"], "set_num_threads", unavailable_thread_tuning)
    assert engine.load() is engine
    assert engine.is_loaded
    assert engine._zh_pipeline.model is engine._model
    assert engine._en_pipeline is None


def test_lazy_english_pipeline_uses_repo_id_captured_during_load(lazy_engine):
    engine, state = lazy_engine
    load_time_repo_id = engine._zh_pipeline.repo_id
    engine.config.kokoro_hf_repo = "changed/repo"

    assert engine._zh_pipeline.en_callable("Hello") == "phonemes:Hello"
    assert state.english_repo_ids == [load_time_repo_id]
    assert state.english_repo_ids != ["changed/repo"]


@pytest.mark.parametrize(("text", "expected"), [("Kokoro", "kˈOkəɹO"), ("Sol", "sˈOl")])
def test_special_english_pronunciations_do_not_initialize_pipeline(lazy_engine, text, expected):
    engine, state = lazy_engine

    assert engine._zh_pipeline.en_callable(text) == expected
    assert engine._en_pipeline is None
    assert state.english_creations == 0


def test_failed_english_initialization_preserves_chinese_engine_and_can_retry(lazy_engine):
    engine, state = lazy_engine
    callback = engine._zh_pipeline.en_callable
    state.fail_english = True

    with pytest.raises(RuntimeError, match="fake English G2P initialization failed"):
        callback("Hello")

    assert engine._en_pipeline is None
    assert engine._zh_pipeline is not None
    assert engine.is_loaded

    state.fail_english = False
    assert callback("Hello") == "phonemes:Hello"
    assert state.english_creations == 2
    assert engine._en_pipeline is not None


def test_phoneme_generation_failure_falls_back_without_recreating_pipeline(lazy_engine):
    engine, state = lazy_engine
    callback = engine._zh_pipeline.en_callable

    assert callback("Hello") == "phonemes:Hello"
    existing_pipeline = engine._en_pipeline
    state.fail_phonemes = True
    assert callback("World") == "World"

    assert engine._en_pipeline is existing_pipeline
    assert state.english_creations == 1

    state.fail_phonemes = False
    assert callback("Again") == "phonemes:Again"
    assert engine._en_pipeline is existing_pipeline
    assert state.english_creations == 1


def test_concurrent_first_english_callbacks_construct_one_pipeline(lazy_engine):
    engine, state = lazy_engine
    callback = engine._zh_pipeline.en_callable
    state.creation_delay = 0.05

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(callback, f"word-{index}") for index in range(8)]
        results = [future.result(timeout=2) for future in futures]

    assert results == [f"phonemes:word-{index}" for index in range(8)]
    assert state.english_creations == 1
    assert engine._en_pipeline is not None


@pytest.mark.parametrize("error_type", [RuntimeError, KeyboardInterrupt])
def test_sync_inference_reuses_thread_after_error_and_releases_it_on_unload(
    lazy_engine, monkeypatch, error_type,
):
    """用真实线程验证复用与回收，不把替身推理当作显存验收。"""
    engine, _state = lazy_engine
    threads = []
    error = error_type("synthetic inference failure")

    def infer(text, _voice, _speed):
        threads.append(threading.current_thread())
        if text == "fail":
            raise error
        return text

    monkeypatch.setattr(engine, "_do_synthesize", infer)
    assert engine.synthesize_array("first", text_prepared=True) == "first"
    with pytest.raises(error_type) as caught:
        engine.synthesize_array("fail", text_prepared=True)
    assert caught.value is error
    assert engine.synthesize_array("again", text_prepared=True) == "again"
    assert all(thread is threads[0] for thread in threads)
    engine.unload()
    assert not threads[0].is_alive()
    with pytest.raises(RuntimeError, match="引擎未加载"):
        engine.synthesize_array("unloaded", text_prepared=True)
    engine.load()
    assert engine.synthesize_array("reload", text_prepared=True) == "reload"
    assert threads[-1] is not threads[0]
    engine.unload()
    assert not threads[-1].is_alive()


def test_running_timeout_and_unload_wait_for_actual_inference_exit(lazy_engine, monkeypatch):
    """超时不宣称强停线程，卸载也不能提前释放正在使用的模型。"""
    engine, _state = lazy_engine
    engine.config.request_timeout_seconds = 0.01
    entered, release, timed_out = threading.Event(), threading.Event(), threading.Event()
    unloaded = threading.Event()
    errors, inference_threads = [], []
    original_cancel = engine_module.concurrent.futures.Future.cancel

    def cancel(future):
        result = original_cancel(future)
        timed_out.set()
        return result

    def infer(*_args):
        inference_threads.append(threading.current_thread())
        entered.set()
        assert release.wait(3)
        assert engine.is_loaded
        return "finished"

    def request():
        try:
            engine.synthesize_array("timeout", text_prepared=True)
        except BaseException as error:
            errors.append(error)

    def unload():
        engine.unload()
        unloaded.set()

    monkeypatch.setattr(engine_module.concurrent.futures.Future, "cancel", cancel)
    monkeypatch.setattr(engine, "_do_synthesize", infer)
    caller = threading.Thread(target=request)
    closer = threading.Thread(target=unload)
    caller.start()
    try:
        assert entered.wait(2) and timed_out.wait(2)
        closer.start()
        assert caller.is_alive()
        assert not unloaded.wait(0.05)
    finally:
        release.set()
        caller.join(3)
        if closer.ident is not None:
            closer.join(3)
    assert not caller.is_alive() and not closer.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RuntimeError)
    assert "Kokoro 推理超时" in str(errors[0])
    assert unloaded.is_set() and not engine.is_loaded
    assert not inference_threads[0].is_alive()


def test_queued_timeout_does_not_execute_expired_request(lazy_engine, monkeypatch):
    """正在运行的请求保留资源；尚未开始的超时请求不再进入模型。"""
    engine, _state = lazy_engine
    engine.config.request_timeout_seconds = 10
    entered, release, timed_out = threading.Event(), threading.Event(), threading.Event()
    calls, results, errors = [], [], []
    original_cancel = engine_module.concurrent.futures.Future.cancel

    def cancel(future):
        result = original_cancel(future)
        timed_out.set()
        return result

    def infer(text, _voice, _speed):
        calls.append(text)
        if text == "first":
            entered.set()
            assert release.wait(3)
        return text

    def request(text):
        try:
            results.append(engine.synthesize_array(text, text_prepared=True))
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(engine_module.concurrent.futures.Future, "cancel", cancel)
    monkeypatch.setattr(engine, "_do_synthesize", infer)
    first = threading.Thread(target=request, args=("first",))
    second = threading.Thread(target=request, args=("expired",))
    first.start()
    try:
        assert entered.wait(2)
        engine.config.request_timeout_seconds = 0.01
        second.start()
        assert timed_out.wait(2)
        second.join(0.5)
        assert not second.is_alive()
        assert engine.is_loaded and first.is_alive()
    finally:
        release.set()
        first.join(3)
        if second.ident is not None:
            second.join(3)
    assert not first.is_alive() and not second.is_alive()
    assert calls == ["first"] and results == ["first"]
    assert len(errors) == 1 and "Kokoro 推理超时" in str(errors[0])
    engine.config.request_timeout_seconds = 5
    assert engine.synthesize_array("recovery", text_prepared=True) == "recovery"


def test_unload_drains_accepted_requests_and_rejects_new_admission(lazy_engine, monkeypatch):
    """卸载先收尾已接收工作，等待期间的新请求不能越过生命周期边界。"""
    engine, _state = lazy_engine
    entered, release = threading.Event(), threading.Event()
    queued, closing = threading.Event(), threading.Event()
    calls, results, errors = [], [], []
    submissions = []
    original_submit = ThreadPoolExecutor.submit
    original_shutdown = ThreadPoolExecutor.shutdown

    def submit(pool, *args, **kwargs):
        future = original_submit(pool, *args, **kwargs)
        submissions.append(future)
        if len(submissions) == 2:
            queued.set()
        return future

    def shutdown(pool, *args, **kwargs):
        closing.set()
        return original_shutdown(pool, *args, **kwargs)

    def infer(text, _voice, _speed):
        calls.append(text)
        if text == "first":
            entered.set()
            assert release.wait(3)
        assert engine.is_loaded
        return text

    def request(text):
        try:
            results.append(engine.synthesize_array(text, text_prepared=True))
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(ThreadPoolExecutor, "submit", submit)
    monkeypatch.setattr(ThreadPoolExecutor, "shutdown", shutdown)
    monkeypatch.setattr(engine, "_do_synthesize", infer)
    first = threading.Thread(target=request, args=("first",))
    second = threading.Thread(target=request, args=("accepted",))
    third = threading.Thread(target=request, args=("late",))
    closer = threading.Thread(target=engine.unload)
    first.start()
    try:
        assert entered.wait(2)
        second.start()
        assert queued.wait(2)
        closer.start()
        assert closing.wait(2)
        third.start()
        assert engine.is_loaded and closer.is_alive()
    finally:
        release.set()
        for thread in (first, second, closer, third):
            if thread.ident is not None:
                thread.join(3)
    assert all(not thread.is_alive() for thread in (first, second, closer, third))
    assert calls == ["first", "accepted"] and sorted(results) == ["accepted", "first"]
    assert len(errors) == 1 and "引擎未加载" in str(errors[0])
    assert not engine.is_loaded
