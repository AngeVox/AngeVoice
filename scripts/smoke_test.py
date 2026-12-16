#!/usr/bin/env python3
"""API模式不加载权重；默认合成模式必须取得可解析音频，失败非零退出。"""

from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
import wave

from smoke_audio import DURATIONS, MIN_LONG_RATIO, SignalError, check_signal


def request(base, path, key, payload=None, raw=None, authenticated=True, *, receipt=None, timeout=300):
    """不把凭据或服务端异常正文写进日志。"""
    headers = {}
    if key and authenticated:
        headers["Authorization"] = "Bearer " + key
    body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else raw
    if body is not None:
        headers["Content-Type"] = "application/json"
    if receipt is not None:
        headers["X-Client-Request-ID"] = uuid4().hex
        receipt.update(_request_id=headers["X-Client-Request-ID"], stage="http_headers")
        start = time.monotonic()
    req = Request(base.rstrip("/") + path, data=body, headers=headers)
    try:
        response = urlopen(req, timeout=timeout)
    except HTTPError as exc:
        response = exc
    with response:
        if receipt is not None:
            receipt.update(stage="http_body", status=response.status, headers_s=round(time.monotonic() - start, 3),
                           provider=response.headers.get("X-AngeVoice-Provider"),
                           provider_source=response.headers.get("X-AngeVoice-Provider-Source"),
                           fallback={"true": True, "false": False}.get(response.headers.get("X-AngeVoice-Fallback")))
        return response.status, response.read(), response.headers.get("Content-Type", "")


def expect_json(response, allowed=(200,)):
    status, body, _ = response
    if status not in allowed:
        raise ValueError(f"HTTP状态不符合预期：{status}")
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("响应不是JSON对象")
    return data


def check_api(base, key):
    health = expect_json(request(base, "/health", key))
    if health.get("status") not in {"ok", "idle"}:
        raise ValueError("服务未就绪")
    expect_json(request(base, "/stats", key))
    cases = 2
    if key:
        expect_json(request(base, "/stats", key, authenticated=False), (401,))
        cases += 1
    for path in ("/api/tts", "/v1/audio/speech"):
        for raw in (b"{", b'{"text":"\xff"}', b"[" * 20000 + b"0" + b"]" * 20000):
            expect_json(request(base, path, key, raw=raw), (400,))
            cases += 1
    expect_json(request(base, "/api/tts", key, payload={
        "text": "输入边界检查", "text_normalization": [],
    }), (400,))
    return cases + 1


def save_audio(response, destination, pcm=False, *, analyze=None):
    status, body, content_type = response
    if status != 200:
        raise ValueError(f"合成HTTP失败：{status}")
    if "json" in content_type.lower():
        raise ValueError("合成返回JSON而非音频")
    metrics = None
    if pcm:
        if not body or len(body) % 2:
            raise ValueError("PCM数据为空或长度非法")
    else:
        with wave.open(io.BytesIO(body), "rb") as audio:
            frames = audio.getnframes()
            if frames <= 0 or audio.getframerate() <= 0:
                raise ValueError("WAV没有有效音频帧")
            data = audio.readframes(frames)
            if len(data) != frames * audio.getnchannels() * audio.getsampwidth():
                raise ValueError("WAV数据被截断")
            if analyze:
                metrics = analyze(data, audio.getframerate(), audio.getnchannels(), audio.getsampwidth())
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(body)
    return metrics


CI_PROMPTS = {
    "short": "你好，欢迎使用语音合成。",
    "long": "清晨的小雨停了，窗外传来鸟叫声。我们沿着河边慢慢散步，准备去车站迎接远方的朋友。",
}


def check_quality(base, key, voice, output):
    from functools import partial

    metrics = {}
    for name, text in CI_PROMPTS.items():
        low, high = DURATIONS[name]
        response = request(base, "/v1/audio/speech", key, payload={
            "model": "kokoro", "input": text, "voice": voice, "response_format": "wav", "speed": 1.0,
        })
        metrics[name] = save_audio(response, output / f"{name}.wav",
                                   analyze=partial(check_signal, min_seconds=low, max_seconds=high))
    if metrics["long"]["seconds"] < MIN_LONG_RATIO * metrics["short"]["seconds"]:
        raise SignalError("long prompt too short relative to the short prompt")
    return metrics


def check_synthesis(base, key, voice, output):
    text = "你好世界，这是服务版冒烟测试。"

    def synth(name, value, path="/v1/audio/speech", pcm=False):
        field = "text" if path == "/api/tts" else "input"
        save_audio(request(base, path, key, payload={
            "model": "kokoro", field: value, "voice": voice,
            "response_format": "pcm" if pcm else "wav",
        }), output / name, pcm)

    synth("openai_1.wav", text)
    synth("openai_2_cached.wav", text)
    synth("legacy_post.wav", "这是旧版接口测试。", "/api/tts")
    synth("openai_pcm.raw", "这是PCM格式测试。", pcm=True)
    for invalid in ({"response_format": "invalid"}, {"speed": 5}):
        expect_json(request(base, "/v1/audio/speech", key, payload={
            "input": text, "voice": voice, **invalid,
        }), (400, 422))
    synth("long_text.wav", "第一段测试文本用于检查清晰发音和分段稳定性。" * 12)
    with ThreadPoolExecutor(max_workers=5) as executor:
        list(executor.map(lambda i: synth(f"concurrent_{i}.wav", f"并发稳定性测试第{i}条。"), range(1, 6)))
    expect_json(request(base, "/requests", key))
    expect_json(request(base, "/stats", key))
    return 14


def main():
    mode = os.environ.get("SMOKE_MODE", "synthesis")
    if mode not in {"api", "quality", "synthesis"}:
        raise ValueError("SMOKE_MODE只接受api、quality或synthesis")
    base = os.environ.get("BASE_URL", "http://127.0.0.1:8101")
    key = os.environ.get("API_KEY", "")
    cases = check_api(base, key)
    voice = os.environ.get("VOICE", "zm_010")
    output = Path(os.environ.get("OUT_DIR", "./smoke_outputs"))
    report = {"mode": mode, "model_inference_checked": mode != "api"}
    if mode == "synthesis":
        cases += check_synthesis(base, key, voice, output)
    elif mode == "quality":
        report["audio"] = check_quality(base, key, voice, output)
        cases += len(report["audio"])
    print(json.dumps({**report, "cases": cases}))


if __name__ == "__main__":
    try:
        main()
    except SignalError as exc:
        print(f"Audio quality check failed: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # 异常正文可能含URL/凭据；仅报告类型，失败通过退出码传递。
        print(f"Smoke检查失败：{type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
