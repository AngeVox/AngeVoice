"""Run the same listening corpus on an isolated AngeVoice server; --gate enforces release checks."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import time

from smoke_audio import DURATIONS, MIN_LONG_RATIO, measure_signal, signal_flags
from smoke_test import CI_PROMPTS, expect_json, request, save_audio
from speech_lifecycle import PUBLIC_ERROR_CODES, settle


CORPUS = {
    "greeting": "你好。",
    **CI_PROMPTS,
    "reading": "2026年，银行行长在重庆参加了会议，全程时长两小时。",
    "mixed": "请打开 Studio，选择音色后下载 WAV 文件。",
}


# Independent release baselines: (sample rate, channels), always PCM16.
FORMATS = {
    "kokoro": (24000, 1), "moss": (48000, 2), "zipvoice": (24000, 1),
    "cosyvoice3": (24000, 1), "ming-omni": (44100, 1),
}


def gate_probes(models, stream):
    voice = os.getenv("SHARED_SMOKE_VOICE", "").strip()
    if not voice and any(model != "kokoro" for model in models):
        raise SystemExit("Set SHARED_SMOKE_VOICE to an authorized shared voice ID")
    for model in models:
        params = {"voice": "zm_010" if model == "kokoro" else "profile:shared:" + voice}
        if model == "ming-omni":
            params["engine_params"] = {"omni_mode": "speech", "omni_seed": 42}
        for name, text in CI_PROMPTS.items():
            yield model, name, text, params
        if stream:
            yield model, "ws", CI_PROMPTS["short"], params


def settings():
    models = {
        "kokoro": {"voice": "zm_010"},
        "moss": {"voice": "Junhao"},
        "zipvoice": {"voice": os.getenv("ZIPVOICE_SMOKE_VOICE", "").strip()},
        "cosyvoice3": {"voice": os.getenv("COSYVOICE3_SMOKE_VOICE", "").strip()},
    }
    for model, params in models.items():
        if params.get("voice") == "":
            raise SystemExit(f"Set {model.upper()}_SMOKE_VOICE to a saved voice ID")
    return models


def analyze(data, rate, channels, width):
    return {"rate": rate, "pcm_bytes": len(data), "seconds": len(data) / (rate * channels * width),
            "channels": measure_signal(data, rate, channels, width)}


def _runtime(base, key, model):
    models = expect_json(request(base, "/v1/models", key))["models"]
    return next((m for m in models if m["id"] == model), {})


def _render(base, key, model, params, text, stream, timeout, result, stream_idle_timeout=None):
    if stream:
        from speech_stream import request_stream

        wav, meta = request_stream(base, key, model, params, text, trace=result, timeout=timeout,
                                   idle_timeout=stream_idle_timeout)
        result.update(meta)
        return 200, wav, "audio/wav"
    extra = {"timeout": timeout} if timeout != 300 else {}
    return request(base, "/v1/audio/speech", key, receipt=result, payload={
        "model": model, "input": text, "response_format": "wav", **params,
    }, **extra)


def _safe_receipt(result):
    # Do not let arbitrary response headers or JSON strings into local reports.
    if result.get("provider") not in ("cpu", "cpu_onnx_int8", "cuda", "cuda_pytorch", "mps"):
        result.pop("provider", None)
    if result.get("provider_source") != "worker":
        result.pop("provider_source", None)
    if not isinstance(result.get("fallback"), bool):
        result.pop("fallback", None)


def run_case(base, key, model, params, text, path, *, stream=False, observe=False, diagnostic=False, timeout=300,
             stream_idle_timeout=None):
    result = {"client_timeout_s": timeout}
    if stream_idle_timeout is not None:
        result["stream_idle_timeout_s"] = stream_idle_timeout
    if observe:
        before = _runtime(base, key, model)
        loaded = before.get("loaded")
        result["initial_state"] = ("warm" if loaded else "cold") if isinstance(loaded, bool) else "unknown"
        if diagnostic and before.get("active_count") != 0:
            return {**result, "error": "not_idle", "admission_clear": False, "attempted": False}
    start = time.monotonic()
    try:
        response = _render(base, key, model, params, text, stream, timeout, result, stream_idle_timeout)
        if not stream:
            result["status"] = response[0]
        if response[0] != 200:
            result["error"] = "HTTP"
            try:
                error = json.loads(response[1])
            except (ValueError, UnicodeError, RecursionError):
                error = None
            detail = error.get("detail") if isinstance(error, dict) else None
            if isinstance(detail, dict) and detail.get("code") in PUBLIC_ERROR_CODES:
                result["http_code"] = detail["code"]
    except Exception as exc:
        result["error"] = type(exc).__name__
        if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
            result["client_timeout"] = True
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    rid = result.pop("_request_id", None)
    _safe_receipt(result)
    interrupted = "error" in result and (result["error"] != "HTTP" or result.get("status") in (499, 504))
    if diagnostic or (observe and interrupted):
        settle(base, key, model, rid, stream, result)
        if not result["admission_clear"]:
            result.setdefault("error", "release_unconfirmed")
    if "error" in result:
        return result
    try:
        result["stage"] = "validate_audio"
        result.update(save_audio(response, path, analyze=analyze))
        result["sha256"] = sha256(response[1]).hexdigest()
        if any(not ch["active_ratio"] for ch in result["channels"]):
            result["error"] = "inactive_channel"
        # Catalog is context only. Never infer a per-render provider from it.
        result["stage"] = "catalog"
        runtime = _runtime(base, key, model)
        if not runtime:
            return {**result, "error": "missing_model"}
        declared = runtime.get("stream_mode")
        result["declared_stream"] = declared if declared in ("native", "segmented", "non_streaming") else None
        result["stage"] = "complete"
    except Exception as exc:
        result["error"] = type(exc).__name__
    return result


def review_flags(name, result):
    flags = []
    if name == "greeting" and result.get("seconds", 0) > 3:
        flags.append("long_greeting")
    return flags + signal_flags(result.get("channels", []))


def gate_flags(model, name, result, short):
    if "seconds" not in result:
        return []
    flags = review_flags(name, result)
    if (result.get("provider_source") != "worker" or result.get("provider") in {None, "", "unknown"}
            or not isinstance(result.get("fallback"), bool)):
        flags.append("missing_worker_evidence")
    if (result["rate"], len(result["channels"])) != FORMATS[model]:
        flags.append("wrong_format")
    if name != "document":  # Only the fixed prompts have calibrated lengths.
        low, high = DURATIONS["short" if name == "ws" else name]
        if not low <= result["seconds"] <= high:
            flags.append("duration")
    if name == "short":
        short[model] = result["seconds"]
    elif name == "long" and result["seconds"] < MIN_LONG_RATIO * short.get(model, 0):
        flags.append("shortened_long")
    if any(ch["tail_silence_s"] > 1 for ch in result["channels"]):
        flags.append("silent_tail")
    return flags


def probes():
    for model, params in settings().items():
        for name, text in CORPUS.items():
            yield model, name, text, params


def _document_probe(parser, args):
    if args.first_timeout is not None or not args.text_file or not 1 <= args.client_timeout <= 7200:
        parser.error("document requires --text-file and a client timeout of 1..7200s, without --first-timeout")
    try:
        text = args.text_file.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        parser.error("cannot read UTF-8 diagnostic text")
    if not text:
        parser.error("empty diagnostic text")
    model, _, _, params = next(gate_probes(args.models, False))
    return [(model, "document", text, params)]


def parse_plan(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gate", action="store_true", help="require uncached fixed-corpus synthesis")
    parser.add_argument("--models", help="comma-separated required model IDs: " + ",".join(FORMATS))
    parser.add_argument("--stream", action="store_true", help="also require a complete PCM WebSocket probe")
    parser.add_argument("--release-profile", choices=("cpu", "gpu", "legacy-gpu"),
                        help="check worker and stream after each gate case and stop on failure")
    parser.add_argument("--release-arch", choices=("amd64", "arm64"),
                        help="actual native architecture of the release candidate")
    parser.add_argument("--diagnose", choices=("short", "long", "ws", "document"),
                        help="repeat a fixed case or read one document, never produce gate evidence")
    parser.add_argument("--text-file", type=Path, help="UTF-8 input for --diagnose document")
    parser.add_argument("--client-timeout", type=int, help="document HTTP socket timeout in seconds (1..7200)")
    parser.add_argument("--first-timeout", type=int, help="diagnostic first attempt only (1..300 seconds)")
    args = parser.parse_args(argv)
    if args.diagnose != "document" and (args.text_file is not None or args.client_timeout is not None):
        parser.error("--text-file and --client-timeout require --diagnose document")
    if args.client_timeout is None:
        args.client_timeout = 300
    if args.release_profile and not args.gate:
        parser.error("--release-profile requires --gate")
    if args.release_arch and not args.release_profile:
        parser.error("--release-arch requires --release-profile")
    if args.first_timeout is not None and (not args.diagnose or not 1 <= args.first_timeout <= 300):
        parser.error("--first-timeout requires --diagnose and a value in 1..300")
    if args.diagnose:
        if args.gate or args.stream or args.models not in FORMATS:
            parser.error("--diagnose requires exactly one --models ID and forbids --gate/--stream")
        args.models = [args.models]
        if args.diagnose == "document":
            return args, _document_probe(parser, args)
        case = next(c for c in gate_probes(args.models, True) if c[1] == args.diagnose)
        cases = [case, case]
    elif args.gate:
        targets = [m.strip() for m in (args.models or "").split(",")]
        if set(targets) - FORMATS.keys() or len(targets) != len(set(targets)):
            parser.error("--gate requires an explicit --models list of unique supported IDs")
        args.models = targets
        cases = list(gate_probes(targets, args.stream))
    elif args.models is not None or args.stream:
        parser.error("--models and --stream require --gate")
    else:
        cases = list(probes())
    return args, cases


def preflight(base, key):
    try:
        stats = expect_json(request(base, "/stats", key))
    except Exception as exc:
        return type(exc).__name__
    return None if stats.get("cache_enabled") is False else "disable_synthesis_cache"


def failure_summary(row):
    """Return only public error codes, fixed states and numeric timings."""
    fields = ("status", "client_timeout_s", "elapsed_s", "seconds", "first_chunk_s", "chunks")
    details = {key: row[key] for key in fields if type(row.get(key)) in (int, float)}
    for key in ("http_code", "ws_code"):
        value = row.get(key)
        if isinstance(value, str) and value in PUBLIC_ERROR_CODES:
            details[key] = value
    if row.get("initial_state") in ("cold", "warm"):
        details["initial_state"] = row["initial_state"]
    return details


def main(argv=None):
    args, cases = parse_plan(argv)
    base = os.getenv("BASE_URL", "http://127.0.0.1:8101")
    key = os.getenv("API_KEY", "")
    output = Path(os.getenv("OUT_DIR", "./speech_matrix"))
    output.mkdir(parents=True, exist_ok=False)
    failed = completed = 0
    short = {}
    observe = bool(args.gate or args.diagnose)
    if observe:
        summary = {"passed": False, "models": args.models, "stream": args.stream, "completed": 0}
        error = preflight(base, key)
        if error:
            print("preflight:", error)
            if args.gate:
                (output / "gate.json").write_text(json.dumps({**summary, "error": error}), encoding="utf-8")
            return 1
    with (output / "metrics.jsonl").open("x", encoding="utf-8") as report:
        blocked = False
        for attempt, (model, name, text, params) in enumerate(cases, start=1):
            suffix = f"-{attempt}" if args.diagnose else ""
            path = output / f"{model}-{name}{suffix}.wav"
            if blocked:
                result = {"error": "previous_release_unconfirmed", "attempted": False}
            else:
                try:
                    timeout = args.first_timeout if attempt == 1 and args.first_timeout else args.client_timeout
                    idle = None
                    if args.release_profile:
                        from release_audio import release_deadlines

                        timeout, idle = release_deadlines(args.release_profile, args.release_arch, model, name)
                    result = run_case(base, key, model, params, text, path, stream=name == "ws",
                                      observe=observe, diagnostic=bool(args.diagnose), timeout=timeout,
                                      stream_idle_timeout=idle)
                except Exception as exc:
                    # Never log server responses, credentials or private voice IDs.
                    result = {"error": type(exc).__name__, "stage": "observation", "attempted": False,
                              "admission_clear": not observe}
                blocked = result.get("admission_clear") is False
            if args.diagnose:
                result.update(diagnostic=True, attempt=attempt)
            flags = gate_flags(model, name, result, short) if observe else review_flags(name, result)
            if observe and flags:
                result.setdefault("error", "quality")
            row = {"corpus": 1, "model": model, "case": name, "review": flags, **result}
            if args.release_profile and "error" not in row:
                from release_audio import check_arm_case, check_render
                try:
                    check_render(args.release_profile, row)
                    if (args.release_profile, args.release_arch) == ("cpu", "arm64"):
                        check_arm_case(row)
                except (ValueError, KeyError, TypeError):
                    row["error"] = "unexpected_worker_or_stream"
            print(json.dumps(row), file=report, flush=True)
            completed += int(result.get("attempted", True))
            failed += int("error" in row)
            print(model, name, row.get("error", "review" if flags else "ok"), flush=True)
            if "error" in row:
                print(failure_summary(row), flush=True)
            if args.release_profile and failed:
                break
    if args.gate:
        summary.update(passed=not failed, cache_enabled=False, completed=completed, failed=failed)
        (output / "gate.json").write_text(json.dumps(summary), encoding="utf-8")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
