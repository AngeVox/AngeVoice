"""Sentence-by-sentence streaming for engines that render one segment at a time."""

from __future__ import annotations

import base64
import logging
from collections.abc import Callable, Iterator

from ..audio import encode_audio_segment
from ..text_segmenter import segment_text_natural
from ..validation import no_synthesizable_text_frame

logger = logging.getLogger(__name__)


def iter_segmented_clone(
    text: str,
    fmt: str,
    *,
    config,
    model_id: str,
    sample_rate: int,
    render: Callable[[str], tuple],
    cancel_check: Callable[[], bool] | None = None,
    preserve_pinyin: bool = False,
    voice_clone: bool = True,
) -> Iterator[dict]:
    if fmt not in {"pcm_s16le", "wav"}:
        yield {"type": "error", "message": f"不支持的流式音频格式：{fmt}"}
        return
    segments = segment_text_natural(
        text,
        max_text_length=int(getattr(config, "max_text_length", 5000) or 5000),
        segment_length=int(getattr(config, "segment_length", 120) or 120),
        single_newline_policy="preserve",
        flush_sentence_boundaries=True,
        preserve_pinyin=preserve_pinyin,
    )
    if not segments:
        yield {"type": "error", "message": "文本清理后为空"}
        return
    yield {
        "type": "started",
        "segments": len(segments),
        "sample_rate": sample_rate,
        "channels": 1,
        "format": fmt,
        "dtype": "s16le" if fmt == "pcm_s16le" else "wav",
        "stream_mode": "segmented",
        "model": model_id,
        "voice_clone": voice_clone,
        "recommended_prebuffer_seconds": float(getattr(config, "stream_prebuffer_seconds", 0.25)),
    }
    audio_chunks = 0
    for index, segment in enumerate(segments):
        if cancel_check is not None and cancel_check():
            yield {"type": "cancelled"}
            return
        try:
            samples, rate = render(segment)
            payload = encode_audio_segment(samples, fmt, int(rate))
        except ZeroDivisionError:
            logger.warning("%s 流式片段无可合成 token", model_id, extra={"segment_index": index})
            yield no_synthesizable_text_frame()
            break
        except Exception:
            logger.exception("%s 流式片段合成失败", model_id, extra={"segment_index": index})
            yield {
                "type": "segment_error", "index": index, "model": model_id,
                "message": "当前片段合成失败，请检查文本和参考音频",
            }
            break
        if cancel_check is not None and cancel_check():
            yield {"type": "cancelled"}
            return
        yield {
            "type": "audio",
            "index": audio_chunks,
            "segment_index": index,
            "data": base64.b64encode(payload).decode("ascii"),
            "format": fmt,
            "sample_rate": int(rate),
            "channels": 1,
        }
        audio_chunks += 1
    yield {
        "type": "done",
        "total_segments": len(segments),
        "total_audio_chunks": audio_chunks,
        "stream_mode": "segmented",
    }
