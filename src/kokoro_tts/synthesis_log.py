"""Bounded synthesis telemetry. Never forward text, voice data or exception bodies."""
from hashlib import sha256
import logging
import re
import time

log = logging.getLogger("kokoro_tts.synthesis")


def lifecycle(request_id, status, fields):
    token = sha256(str(request_id).encode("utf-8", "replace")).hexdigest()[:10]
    if status == "queued":
        model = str(fields.get("model") or "default")
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,48}", model):
            model = "unknown"
        log.info("合成排队 id=%s model=%s chars=%s transport=%s", token, model,
                 fields.get("chars", 0), "WS" if fields.get("websocket") else "HTTP")
    elif status in ("done", "cancelled", "error", "timeout"):
        level = logging.WARNING if status in ("error", "timeout") else logging.INFO
        details = " ".join(f"{k}={fields[k]}" for k in
                           ("elapsed_seconds", "cache_hit", "bytes", "status_code")
                           if isinstance(fields.get(k), (int, float)))
        log.log(level, "合成结束 id=%s status=%s %s", token, status, details)


class WorkerProgress:
    """Report actual received units, or waiting time when no signal is available."""

    def __init__(self, model, streaming):
        self.model = model
        self.streaming = streaming
        self.started = time.perf_counter()
        self.next_at = self.started + 30
        self.frames = 0

    def poll(self, *, audio=False, sequence=0):
        now = time.perf_counter()
        if audio:
            self.frames += 1
        if now < self.next_at and not (audio and self.frames == 1):
            return
        self.next_at = now + 30
        if self.streaming:
            state = f"音频块={self.frames}" if self.frames else "等待首音"
        else:
            state = f"进度回执={sequence}" if sequence else "等待推理结果"
        log.info("合成进行中 model=%s elapsed=%.1fs %s", self.model, now - self.started, state)
