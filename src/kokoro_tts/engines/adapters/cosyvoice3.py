"""CosyVoice 3 zero-shot cloning through an isolated audio.cpp worker."""

from __future__ import annotations

import hashlib
import logging
from functools import partial
from io import BytesIO
from pathlib import Path
from time import monotonic

from fastapi import HTTPException

from ...audio import encode_audio_segment
from ...resources.cpu_budget import inference_threads
from ...prompt_audio import validate_clone_reference
from ...native_seed import COSYVOICE3_SEED
from ...workers.process_worker import OfflineCommandCancelled, EngineProcessClient
from ...workers.spec import EngineWorkerSpec
from ...workers.watchdog import load_seconds
from ..audiocpp import AudioCppModel, FloatPCM, mono_pcm_samples
from ..capabilities import capabilities_for
from ...reference_limits import COSYVOICE3_MAX_SECONDS, reference_limit
from ..cosyvoice3_assets import CosyVoice3Settings, available, verified_paths
from ..segmented_stream import iter_segmented_clone

logger = logging.getLogger(__name__)
MODEL_ID = "cosyvoice3"
SAMPLE_RATE = 24000


class _CosyVoice3Worker:
    def __init__(self, config, settings: CosyVoice3Settings):
        self.config = config
        self.settings = settings
        self.model = None
        self.session = None

    def load(self):
        library, weights = verified_paths(self.settings)
        model = AudioCppModel(library, weights, family=MODEL_ID)
        try:
            session = model.get_session(task="clon", provider=self.settings.provider,
                                        threads=inference_threads(self.config, 4))
        except BaseException:
            model.close()
            raise
        self.model = model
        self.session = session

    def unload(self):
        if self.model is not None:
            self.model.close()
            self.model = None
        self.session = None

    def metadata(self):
        if self.session is None:
            return {"loaded": False}
        return {
            "loaded": True,
            "actual_provider": self.session.actual_provider,
            "fallback": self.session.actual_provider != self.settings.provider,
            "synthesis_progress": getattr(self.session, "synthesis_progress", "opaque"),
            "device": self.session.device_name,
            "device_index": self.session.device_index,
        }

    @staticmethod
    def _decode_reference(reference: bytes) -> FloatPCM:
        import soundfile as sf

        with sf.SoundFile(BytesIO(reference)) as recording:
            if (
                not 0 < recording.frames <= COSYVOICE3_MAX_SECONDS * recording.samplerate
                or not 8000 <= recording.samplerate <= 192000
                or not 1 <= recording.channels <= 2
            ):
                raise ValueError("Invalid CosyVoice 3 reference format or duration")
            audio = recording.read(dtype="float32", always_2d=True)
            return FloatPCM(audio.mean(axis=1).tobytes(), recording.samplerate, 1)

    def _render(self, text, *, speed, reference_pcm, prompt_text, seed):
        result = self.session.render(
            text,
            options={
                "template_name": "zero_shot",
                "reference_text": prompt_text,
                "text_chunk_size": "60",
                "speed": f"{speed:.3f}",
                "seed": str(seed),
            },
            reference=reference_pcm,
        )
        return mono_pcm_samples(result, sample_rate=SAMPLE_RATE)

    def synthesize_array(self, *, text, speed, reference, prompt_text, seed=COSYVOICE3_SEED):
        return self._render(
            text, speed=speed, reference_pcm=self._decode_reference(reference), prompt_text=prompt_text, seed=seed,
        )

    def synthesize_stream(self, *, text, speed, reference, prompt_text, fmt, seed=COSYVOICE3_SEED, cancel_check=None):
        render = partial(
            self._render, speed=speed, prompt_text=prompt_text, seed=seed,
            reference_pcm=self._decode_reference(reference),
        )

        def render_segment(segment):
            return render(segment), SAMPLE_RATE

        yield from iter_segmented_clone(
            text, fmt, config=self.config, model_id=MODEL_ID, sample_rate=SAMPLE_RATE,
            render=render_segment, cancel_check=cancel_check,
        )


def _create_worker(config, _provider, *, settings: CosyVoice3Settings):
    return _CosyVoice3Worker(config, settings)


class CosyVoice3Adapter:
    public_id = MODEL_ID
    public_name = "CosyVoice 3"
    sample_rate = SAMPLE_RATE
    _process_isolated = True

    def __init__(self, cfg, settings: CosyVoice3Settings):
        self.cfg = cfg
        self.settings = settings
        self.requested_provider = settings.provider
        factory = partial(_create_worker, settings=settings)
        spec = EngineWorkerSpec(self.public_id, factory, settings.provider)
        self._worker = EngineProcessClient(config=cfg, spec=spec, logger=logger)

    @property
    def is_loaded(self) -> bool:
        return self._worker.is_loaded

    @property
    def owns_process(self) -> bool:
        return bool(self._worker is not None and self._worker.alive)

    @property
    def is_healthy(self) -> bool:
        return self._worker.is_healthy

    def load(self):
        return self._worker.load(timeout=load_seconds(self.cfg))

    def unload(self, *, force: bool = False):
        self._worker.close(kill=force)

    def capabilities(self):
        return capabilities_for(self.public_id, self.cfg)

    def metadata(self):
        runtime = self._worker.last_metadata if self.is_loaded else {}
        return {
            **runtime,
            **self.capabilities().as_dict(),
            "loaded": self.is_loaded,
            "available": available(self.settings),
            "process_isolated": True,
            "process_alive": self._worker.alive,
            "release_guarantee": "worker_exit",
            "worker_pid": self._worker.pid,
            "worker_last_exit_reason": self._worker.last_exit_reason,
        }

    def get_voices(self):
        return []

    def _read_reference(self, prompt_audio_path, prompt_audio_id, prompt_text, cancel_check):
        if not prompt_audio_path or not prompt_text:
            raise HTTPException(status_code=400, detail="CosyVoice 3 需要参考录音和对应的朗读文本")
        if cancel_check is not None and cancel_check():
            raise HTTPException(status_code=499, detail="请求已取消")
        # A profile may be replaced while this request is waiting for the model.
        try:
            limit = self.cfg.voice_upload_max_bytes
            with Path(prompt_audio_path).open("rb") as handle:
                reference = handle.read(limit + 1)
            if len(reference) > limit:
                raise HTTPException(status_code=413, detail="参考录音超过大小限制")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=409, detail="参考录音已更改，请重试") from exc
        if prompt_audio_id and hashlib.sha256(reference).hexdigest() != prompt_audio_id.rsplit(":", 1)[-1]:
            raise HTTPException(status_code=409, detail="参考录音已更改，请重试")

        validate_clone_reference(BytesIO(reference), max_seconds=reference_limit(self.cfg, self.public_id))
        return reference

    def synthesize_array(
        self, text, voice="", speed=1.0, *, prompt_audio_path=None, prompt_audio_id="",
        prompt_text="", cosyvoice3_seed=COSYVOICE3_SEED, cancel_check=None, deadline=None,
    ):
        reference = self._read_reference(prompt_audio_path, prompt_audio_id, prompt_text, cancel_check)
        timeout = self.cfg.request_timeout_seconds if deadline is None else deadline - monotonic()
        if deadline is not None and timeout <= 0:
            raise TimeoutError("CosyVoice 3 synthesis timed out")
        try:
            return self._worker.request(
                "synthesize_array",
                {"text": text, "speed": speed, "reference": reference, "prompt_text": prompt_text, "seed": cosyvoice3_seed},
                timeout=timeout, cancel_check=cancel_check,
            )
        except OfflineCommandCancelled as exc:
            raise HTTPException(status_code=499, detail="请求已取消") from exc

    def synthesize(
        self, text, voice="", speed=1.0, *, prompt_audio_path=None, prompt_audio_id="",
        prompt_text="", cosyvoice3_seed=COSYVOICE3_SEED, cancel_check=None, deadline=None,
    ) -> bytes:
        audio = self.synthesize_array(
            text, voice, speed, prompt_audio_path=prompt_audio_path, prompt_audio_id=prompt_audio_id,
            prompt_text=prompt_text, cosyvoice3_seed=cosyvoice3_seed, cancel_check=cancel_check, deadline=deadline,
        )
        return encode_audio_segment(audio, "wav", self.sample_rate)

    def synthesize_stream(
        self, text, voice="", speed=1.0, fmt="pcm_s16le", *, prompt_audio_path=None,
        prompt_audio_id="", prompt_text="", cosyvoice3_seed=COSYVOICE3_SEED, cancel_check=None,
    ):
        reference = self._read_reference(prompt_audio_path, prompt_audio_id, prompt_text, cancel_check)
        yield from self._worker.stream(
            {"text": text, "speed": speed, "reference": reference, "prompt_text": prompt_text,
             "fmt": fmt, "seed": cosyvoice3_seed},
            timeout=self.cfg.request_timeout_seconds, cancel_check=cancel_check,
        )
