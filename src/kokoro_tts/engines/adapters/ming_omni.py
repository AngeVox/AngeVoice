"""Experimental offline speech/clone/music through the existing process worker."""
from contextlib import closing
from functools import partial
from io import BytesIO
from time import monotonic
import base64
import json
import logging

from fastapi import HTTPException

from ...audio import encode_audio_segment
from ...resources.cpu_budget import inference_threads
from ...contracts.errors import EngineError
from ...prompt_audio import read_clone_reference
from ...native_seed import MING_OMNI_SEED
from ...workers.phase_timings import phase_span
from ...workers.process_worker import EngineProcessClient, OfflineCommandCancelled
from ...workers.spec import EngineWorkerSpec
from ...workers.watchdog import load_seconds
from ...reference_limits import reference_limit
from ..ming_asset_prompts import asset_controls, music_patch_budget, music_seconds, render_asset_prompt
from ..ming_omni_assets import native_stream_enabled
from ..audiocpp_assets import verify_weights
from ..audiocpp import AudioCppModel, FloatPCM, mono_pcm_samples
from ..capabilities import capabilities_for
from ..segmented_stream import iter_segmented_clone

MODEL_ID = "ming-omni"
SAMPLE_RATE = 44100
logger = logging.getLogger(__name__)


def _protect_offline_peaks(samples):
    """Leave in-range audio untouched. Scale the entire render before PCM16 clipping."""
    if not samples.size:
        return samples
    peak = max(abs(float(samples.min())), abs(float(samples.max())))
    if peak <= 1.0:
        return samples
    return samples * (10 ** (-1 / 20) / peak)


def _finish_music(samples, options):
    """Do not pad a natural finish. Fade only when cutting at the requested boundary."""
    limit = music_seconds(options) * SAMPLE_RATE
    if samples.size < limit:
        return samples
    import numpy as np

    result = samples[:limit].copy()
    fade = min(SAMPLE_RATE // 10, limit)
    result[-fade:] *= np.linspace(1, 0, fade, dtype=result.dtype)
    return result


class _Worker:
    def __init__(self, settings, config):
        self.settings = settings
        self.config = config
        self.threads = inference_threads(config, 3)
        self.model = self.session = None

    def load_reference(self):
        # Streaming negotiation stays in render so a pre-audio fallback remains possible.
        self.load(reference=True)

    def load(self, *, reference=False):
        issue = self.settings.issue()
        if issue:
            raise RuntimeError(issue)
        with phase_span(MODEL_ID, "weight_sha256"):
            verify_weights(self.settings.weights, self.settings.weights_checkpoint.sha256, model="Ming-Omni")
        with phase_span(MODEL_ID, "open_model"):
            model = AudioCppModel(self.settings.library, self.settings.weights, family="ming_omni_tts",
                                  model_spec=self.settings.spec)
        try:
            with phase_span(MODEL_ID, "get_session"):
                self.session = model.get_session(
                    task="clon" if reference else "tts", provider=self.settings.provider, threads=self.threads,
                )
        except BaseException:
            model.close()
            raise
        self.model = model

    def unload(self):
        if self.model is not None:
            self.model.close()
        self.model = self.session = None

    def metadata(self):
        if self.session is None:
            return {"loaded": False}
        return {"loaded": True, "actual_provider": self.session.actual_provider,
                "fallback": self.session.actual_provider != self.settings.provider,
                "synthesis_progress": getattr(self.session, "synthesis_progress", "opaque"),
                "device": self.session.device_name, "device_index": self.session.device_index}

    def _prepare(self, text, style, seed, mode, reference, transcript, background="", snr=10, asset_options=None):
        opts = {"seed": str(seed), "trim_silence": "false", "max_tokens": "200"}
        pcm = None
        if mode == "sound":
            opts.update(omni_audio_task="sound", raw_text="true", guidance_scale="4.5",
                        sigma="0.3", temperature="2.5")
        elif mode == "music":
            opts.update(omni_audio_task="music", raw_text="true", max_tokens=str(music_patch_budget(asset_options or {})))
        if mode in {"music", "sound"}:
            text = render_asset_prompt(text, mode, asset_options or {})
        if reference is not None:
            import soundfile as sf
            with sf.SoundFile(BytesIO(reference)) as fp:
                audio = fp.read(dtype="float32", always_2d=True)
                pcm = FloatPCM(audio.mean(axis=1).tobytes(), fp.samplerate, 1)
            if transcript:
                opts["reference_text"] = transcript
        if mode in {"speech_sound", "speech_music"}:
            bgm = {"Genre": None, "Mood": None, "Instrument": None, "Theme": None,
                   "ENV": None, "SNR": float(snr)}
            if mode == "speech_sound":
                bgm["ENV"] = background
            else:
                bgm["Genre"] = background
            caption = {"audio_sequence": [{"序号": 1, "说话人": "speaker_1", "BGM": bgm,
                "情感": None, "方言": None, "风格": style or None, "语速": None, "基频": None,
                "音量": None, "IP": None}]}
            opts.update(omni_caption_json=json.dumps(caption, ensure_ascii=False), raw_text="true")
            if pcm is None:
                opts["zero_speaker_embedding"] = "true"
            else:
                # Match the official scene recipe: use identity but not in-context reference history.
                opts.pop("reference_text", None)
                opts["omni_scene_speaker_only"] = "true"
        elif mode == "speech" and pcm is None:
            opts["omni_style"] = style or "自然清晰的成年普通话。"
        return text, opts, pcm

    def synthesize_array(self, *, text, style, seed, mode, reference, transcript, background="", snr=10,
                         asset_options=None):
        text, opts, pcm = self._prepare(text, style, seed, mode, reference, transcript, background, snr, asset_options)
        if "omni_scene_speaker_only" in opts and not self.model.runtime.supports_ming_scene_speaker_only():
            raise RuntimeError("参考音色场景合成需要更新 Ming-Omni 运行库及其模型配置。")
        self.session = self.model.get_session(task="clon" if pcm else "tts",
                                               provider=self.settings.provider, threads=self.threads)
        if mode == "music" and not self.model.runtime.supports_ming_music_budget():
            # Older external libraries reject the entire render if the patch budget is reached.
            opts["max_tokens"] = "400"
        result = self.session.render(text, options=opts, reference=pcm)
        samples = mono_pcm_samples(result, sample_rate=SAMPLE_RATE)
        if mode == "music":
            samples = _finish_music(samples, asset_options or {})
        return samples if mode == "speech" else _protect_offline_peaks(samples)


    def synthesize_stream_push(self, *, emit, cancel_check, text, style, seed, mode, reference, transcript,
                               fmt, delivery_mode="native", fallback_from="", background="", snr=10):
        if cancel_check and cancel_check():
            return
        text, opts, pcm = self._prepare(text, style, seed, mode, reference, transcript)
        if delivery_mode == "segmented":
            self.session = self.model.get_session(task="clon" if pcm else "tts", mode="offline",
                                                   provider=self.settings.provider, threads=self.threads)

            def render(segment):
                result = self.session.render(segment, options=opts, reference=pcm)
                return mono_pcm_samples(result, sample_rate=SAMPLE_RATE), SAMPLE_RATE

            for frame in iter_segmented_clone(text, fmt, config=self.config, model_id=MODEL_ID,
                    sample_rate=SAMPLE_RATE, render=render, cancel_check=cancel_check,
                    voice_clone=pcm is not None):
                if frame.get("type") == "started" and fallback_from:
                    frame["fallback_from"] = fallback_from
                emit(frame)
            return
        self.session = self.model.get_session(task="clon" if pcm else "tts", mode="streaming",
                                               provider=self.settings.provider, threads=self.threads)
        emit({"type": "started", "sample_rate": SAMPLE_RATE, "channels": 1,
              "format": fmt, "dtype": "s16le" if fmt == "pcm_s16le" else "wav",
              "segments": 1, "stream_mode": "native", "recommended_prebuffer_seconds": 0.5})
        index = 0

        def chunk(value):
            nonlocal index
            # The native callback is void: skip encoding on stop, but do not
            # pretend this has interrupted audio.cpp's synchronous render.
            if cancel_check and cancel_check():
                return
            samples = mono_pcm_samples(value, sample_rate=SAMPLE_RATE)
            data = encode_audio_segment(samples, fmt, SAMPLE_RATE)
            emit({"type": "audio", "index": index, "segment_index": 0,
                  "data": base64.b64encode(data).decode("ascii"), "format": fmt,
                  "sample_rate": SAMPLE_RATE, "channels": 1, "samples": len(samples)})
            index += 1

        if cancel_check and cancel_check():
            return
        self.session.render_stream(text, options=opts, on_pcm=chunk, reference=pcm)
        if cancel_check and cancel_check():
            return
        emit({"type": "done", "total_audio_chunks": index, "total_segments": 1, "stream_mode": "native"})


def _create_worker(_config, _provider, *, settings):
    return _Worker(settings, _config)


class MingOmniAdapter:
    public_id = MODEL_ID
    public_name = "Ming-Omni-TTS 0.5B"
    sample_rate = SAMPLE_RATE
    _process_isolated = True

    def __init__(self, cfg, settings):
        self.cfg = cfg
        self.settings = settings
        self.requested_provider = settings.provider
        factory = partial(_create_worker, settings=settings)
        spec = EngineWorkerSpec(MODEL_ID, factory, settings.provider)
        self._worker = EngineProcessClient(config=cfg, spec=spec, logger=logger)

    @property
    def is_loaded(self):
        return self._worker.is_loaded

    @property
    def owns_process(self):
        return self._worker.alive

    @property
    def is_healthy(self):
        return self._worker.is_healthy

    def load(self):
        return self._worker.load(timeout=load_seconds(self.cfg))

    def unload(self, *, force=False):
        self._worker.close(kill=force)

    def get_voices(self):
        return []

    def capabilities(self):
        return capabilities_for(MODEL_ID, self.cfg, ming_settings=self.settings)

    def metadata(self):
        return {**(self._worker.last_metadata if self.is_loaded else {}),
                **self.capabilities().as_dict(),
                "available": self.settings.issue() is None, "loaded": self.is_loaded,
                "process_isolated": True, "process_alive": self._worker.alive,
                "worker_pid": self._worker.pid, "release_guarantee": "worker_exit"}

    @staticmethod
    def _validate_scene(text, speed, omni_mode, background, prompt_audio_path, prompt_text, omni_style):
        modes = {"speech", "music", "sound", "speech_sound", "speech_music"}
        if float(speed) != 1 or omni_mode not in modes:
            raise HTTPException(status_code=400, detail="Ming-Omni 只支持默认语速与已列出的模式")
        mixed = omni_mode in {"speech_sound", "speech_music"}
        if mixed and (not background or len(background) > 160 or len(text) > 240):
            raise HTTPException(status_code=400, detail="场景混合需要背景描述（160 字内）与正文（240 字内）")
        if background and not mixed:
            raise HTTPException(status_code=400, detail="背景描述仅用于场景混合")
        if omni_mode in {"music", "sound"} and (prompt_audio_path or prompt_text or omni_style or len(text) > 240):
            raise HTTPException(status_code=400, detail="独立音乐或音效只接受 240 字以内的描述")

    def _request_payload(self, text, speed=1.0, *, prompt_audio_path=None, prompt_audio_id="",
                         prompt_text="", omni_mode="speech", omni_style="", omni_seed=MING_OMNI_SEED,
                         cancel_check=None, omni_background="", omni_snr_db=10):
        if cancel_check is not None and cancel_check():
            raise HTTPException(status_code=499, detail="请求已取消")
        background = omni_background.strip()
        self._validate_scene(text, speed, omni_mode, background, prompt_audio_path, prompt_text, omni_style)
        if prompt_audio_path and (omni_style or (omni_mode == "speech" and not prompt_text.strip())):
            raise HTTPException(status_code=400, detail="克隆需要参考文本，且参考录音不能与音色设计同时指定")
        if any(ch in background + omni_style for ch in ("<", ">", chr(0))):
            raise HTTPException(status_code=400, detail="描述不能包含模型控制字符")
        reference = read_clone_reference(
            prompt_audio_path, prompt_audio_id, max_bytes=self.cfg.voice_upload_max_bytes,
            max_seconds=reference_limit(self.cfg, MODEL_ID),
        ) if prompt_audio_path else None
        return {"text": text, "style": omni_style, "seed": omni_seed, "mode": omni_mode,
                "reference": reference, "transcript": prompt_text,
                "background": background, "snr": omni_snr_db}

    def synthesize_array(self, text, voice="", speed=1.0, *, prompt_audio_path=None, prompt_audio_id="",
                         prompt_text="", omni_mode="speech", omni_style="", omni_seed=MING_OMNI_SEED,
                         cancel_check=None, deadline=None, text_prepared=False,
                         omni_background="", omni_snr_db=10, **asset_options):
        payload = self._request_payload(text, speed, prompt_audio_path=prompt_audio_path,
            prompt_audio_id=prompt_audio_id, prompt_text=prompt_text, omni_mode=omni_mode,
            omni_style=omni_style, omni_seed=omni_seed, cancel_check=cancel_check,
            omni_background=omni_background, omni_snr_db=omni_snr_db)
        options = asset_controls(omni_mode, asset_options)
        if options:
            payload["asset_options"] = options
        timeout = self.cfg.request_timeout_seconds if deadline is None else deadline - monotonic()
        if deadline is not None and timeout <= 0:
            raise TimeoutError("Ming-Omni synthesis timed out")
        try:
            return self._worker.request("synthesize_array",
                payload, timeout=timeout, cancel_check=cancel_check)
        except OfflineCommandCancelled as exc:
            raise HTTPException(status_code=499, detail="请求已取消") from exc

    def synthesize(self, text, voice="", speed=1.0, *, prompt_audio_id="", deadline=None, **kwargs):
        samples = self.synthesize_array(text, voice, speed, prompt_audio_id=prompt_audio_id, deadline=deadline, **kwargs)
        return encode_audio_segment(samples, "wav", self.sample_rate)

    def synthesize_stream(self, text, voice="", speed=1.0, fmt="pcm_s16le", *, prompt_audio_path=None,
                          prompt_audio_id="", prompt_text="", omni_mode="speech", omni_style="",
                          omni_seed=MING_OMNI_SEED, cancel_check=None):
        if omni_mode != "speech" or fmt not in {"pcm_s16le", "wav"}:
            raise HTTPException(status_code=400, detail="流式仅支持语音 PCM 或 WAV，音乐请使用整段合成")
        payload = self._request_payload(text, speed, prompt_audio_path=prompt_audio_path,
            prompt_audio_id=prompt_audio_id, prompt_text=prompt_text, omni_mode=omni_mode,
            omni_style=omni_style, omni_seed=omni_seed, cancel_check=cancel_check)
        payload["fmt"] = fmt
        def cancelled():
            return cancel_check is not None and cancel_check()

        def segmented(fallback_from=""):
            return self._worker.stream({**payload, "delivery_mode": "segmented", "fallback_from": fallback_from},
                                       timeout=self.cfg.request_timeout_seconds, cancel_check=cancel_check)

        if not native_stream_enabled(self.settings):
            yield from segmented()
            return

        # Delay native metadata until the first real audio frame commits the mode.
        # A pre-audio failure may fall back once; retrying after output would replay speech.
        emitted_audio = False
        try:
            frames = self._worker.stream(payload, timeout=self.cfg.request_timeout_seconds,
                                         cancel_check=cancel_check, terminate_on_cancel=True)
            with closing(frames):
                for frame in self._native_frames(frames):
                    if cancelled():
                        return
                    if frame["type"] == "cancelled":
                        yield frame
                        return
                    if frame["type"] == "audio":
                        emitted_audio = True
                    yield frame
        except (EngineError, RuntimeError) as exc:
            if emitted_audio or getattr(exc, "code", "") == "worker_process_failed":
                raise
            if cancelled():
                return
            logger.info("Ming-Omni falling back before native audio", exc_info=True)
        if not emitted_audio and not cancelled():
            yield from segmented("native")

    @staticmethod
    def _native_frames(frames):
        started = None
        for frame in frames:
            kind = frame.get("type")
            if kind == "started":
                started = frame
            elif kind == "audio":
                if not frame.get("data"):
                    raise RuntimeError("Ming-Omni native stream returned empty PCM")
                if started is None:
                    raise RuntimeError("Ming-Omni native stream did not announce its audio format")
                yield started
                yield frame
                yield from frames
                return
            elif kind == "cancelled":
                yield frame
                return
            elif kind in {"error", "segment_error", "done"}:
                return
