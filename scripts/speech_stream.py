"""Collect the public JSON/PCM WebSocket protocol for the release matrix."""

import base64
from contextlib import suppress
import io
import json
import re
import time
import wave

from speech_lifecycle import PUBLIC_ERROR_CODES


def _observe(event, trace):
    """Keep opaque IDs only in memory for correlation, not in reports."""
    kind = event["type"]
    request_id = event.get("request_id")
    if request_id and trace.setdefault("_request_id", request_id) != request_id:
        raise ValueError("request changed")
    if kind in ("error", "segment_error", "cancelled"):
        trace["ws_event"] = kind
        code = event.get("code")
        if code in PUBLIC_ERROR_CODES:
            trace["ws_code"] = code
        elif re.fullmatch(r"流式合成等待音频超时（[0-9]+s）", str(event.get("message"))):
            trace["ws_code"] = "server_audio_timeout"
        elif event.get("message") == "WebSocket 请求超时":
            trace["ws_code"] = "server_timeout"
        raise ValueError("stream terminated")


def collect_stream(events, *, trace=None):
    """Accept a single started -> contiguous audio -> done sequence or fail closed."""
    trace = {} if trace is None else trace
    trace.update(stage="ws_wait_started", chunks=0, progress=0)
    start = time.monotonic()
    pcm = bytearray()
    started = None
    chunks = 0
    last_audio = None
    for event in events:
        _observe(event, trace)
        kind = event["type"]
        if kind == "progress":
            if started is None and event.get("stage") == "queued":
                trace["stage"] = "ws_queued"
            trace["progress"] += 1
            continue
        if kind == "started" and started is None:
            started = event
            mode = started.get("stream_mode")
            trace.update(stage="ws_wait_audio", started_s=round(time.monotonic() - start, 3),
                         stream_mode=mode if mode in ("native", "segmented") else None,
                         stream_fallback=bool(started.get("fallback_from")))
            continue
        if started is None:
            raise ValueError("missing started")
        if kind == "done":
            if not chunks or event["total_audio_chunks"] != chunks:
                raise ValueError("incomplete stream")
            now = time.monotonic()
            trace["done_gap_s"] = round(now - last_audio, 3)
            trace["ws_total_s"] = round(now - start, 3)
            break
        if kind != "audio" or event["index"] != chunks:
            raise ValueError("stream failed or skipped a chunk")
        piece = decode_chunk(event, started)
        pcm.extend(piece)
        now = time.monotonic()
        if last_audio is None:
            trace["first_chunk_s"] = round(now - start, 3)
        else:
            trace["max_chunk_gap_s"] = max(trace.get("max_chunk_gap_s", 0.0), round(now - last_audio, 3))
        last_audio = now
        chunks += 1
        trace.update(chunks=chunks, stage="ws_receiving")
        if len(pcm) > 8 * 1024 * 1024:
            raise ValueError("short probe too large")
    else:
        raise ValueError("missing done")

    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((started["channels"], 2, started["sample_rate"], 0, "NONE", ""))
        wav.writeframes(pcm)
    trace["stage"] = "ws_done"
    receipt = event.get("worker_runtime") or {}
    return output.getvalue(), {
        "chunks": chunks,
        "stream_mode": trace["stream_mode"],
        "stream_fallback": trace["stream_fallback"],
        "provider": receipt.get("provider"),
        "provider_source": receipt.get("provider_source"),
        "fallback": receipt.get("fallback"),
    }


def decode_chunk(event, started):
    if started["format"] != "pcm_s16le" or started["channels"] not in (1, 2):
        raise ValueError("invalid PCM format")
    for key in ("sample_rate", "channels", "format", "request_id"):
        if event.get(key) != started.get(key):
            raise ValueError("changed stream metadata")
    data = base64.b64decode(event["data"], validate=True)
    if not data or len(data) % (2 * started["channels"]):
        raise ValueError("partial PCM frame")
    return data


def request_stream(base, key, model, params, text, *, trace=None, timeout=300, idle_timeout=None):
    # Only the optional --stream probe needs the app's websockets dependency.
    from websockets.sync.client import connect

    trace = {} if trace is None else trace
    trace["stage"] = "ws_connect"
    url = base.rstrip("/").replace("http", "ws", 1) + "/ws/v1/tts"
    with connect(url, open_timeout=15, close_timeout=5, max_size=8 * 1024 * 1024) as ws:
        trace["stage"] = "ws_send"
        ws.send(json.dumps({"token": key, "model": model, "text": text,
                            "format": "pcm_s16le", "binary": False, **params}))
        deadline = time.monotonic() + timeout

        def events():
            audio_chunks = 0
            until = deadline
            while True:
                remaining = until - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                event = json.loads(ws.recv(timeout=remaining))
                if time.monotonic() >= until:
                    raise TimeoutError
                yield event
                # Only collect_stream accepting a real PCM frame counts as progress.
                # Metadata and waiting notices must not extend the deadline.
                if idle_timeout is not None and trace["chunks"] > audio_chunks:
                    audio_chunks = trace["chunks"]
                    until = min(deadline, time.monotonic() + idle_timeout)

        try:
            return collect_stream(events(), trace=trace)
        except TimeoutError:
            # Only on this socket. Sending cancel is not a terminal receipt.
            with suppress(Exception):
                ws.send('{"type":"cancel"}')
                trace["cancel_sent"] = True
            raise
