"""Measure one fixed Ming ARM CPU case twice. Never creates release evidence."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from release_audio import inspect_target
from release_images import require, validate_lock
from speech_matrix import gate_flags, gate_probes, preflight, run_case

# Investigation ceilings only. They do not change service or release deadlines.
# Measured ~85s overhead, ~32.3s per 0.32s patch; allow 20% on the fixed
# corpus' 8s/25s upper audio durations, rounding up to whole minutes.
CEILINGS = {"short": 1080, "long": 3240, "ws": 1080}
FIELDS = ("initial_state", "admission_clear", "status", "error", "http_code", "ws_code", "stage",
          "elapsed_s", "seconds", "client_timeout_s", "first_chunk_s", "max_chunk_gap_s",
          "chunks", "stream_mode", "stream_fallback", "provider", "provider_source", "fallback")


def memory_events(cid):
    raw = subprocess.check_output(["docker", "exec", cid, "cat", "/sys/fs/cgroup/memory.events"],
                                  text=True, timeout=15)
    values = dict(line.split() for line in raw.splitlines())
    # Refuse unknown counters instead of reporting an unsupported host as OOM-free.
    return tuple(int(values[k]) for k in ("oom", "oom_kill"))


def configured_budgets(cid):
    names = ("request_timeout_seconds", "websocket_stream_idle_timeout_seconds",
             "engine_process_stream_idle_timeout_seconds", "synthesis_idle_timeout_seconds")
    code = ("import json; from kokoro_tts.config import load_config; c=load_config(); "
            f"print(json.dumps({{n:getattr(c,n) for n in {names!r}}}))")
    raw = subprocess.check_output(["docker", "exec", cid, "python3", "-IB", "-c", code], timeout=30)
    return json.loads(raw)


def calibrate(lock, container, case, out):
    validate_lock(lock, lock["tag"])
    before = inspect_target(lock, "cpu", container)
    cid, arch, base = before[0], before[-2], before[-1]
    require(arch == "arm64", "Calibration requires a digest-pinned native ARM64 CPU candidate")
    verifier = Path(__file__).parent / "install/lib/verify_image.py"
    subprocess.run(["docker", "exec", "-i", cid, "python3", "-IB", "-", "cpu", lock["tag"]],
                   input=verifier.read_bytes(), check=True, timeout=120)
    key = os.environ["API_KEY"]
    require(preflight(base, key) is None, "Disable the synthesis cache before calibration")
    model, _, text, params = next(p for p in gate_probes(["ming-omni"], True) if p[1] == case)
    out.mkdir(parents=True, exist_ok=False)
    budgets = configured_budgets(cid)
    offline = case == "ws" and os.getenv("ARM_MING_SLOW_WS") == "1"
    if offline:
        require(all(budgets[k] == 600 for k in ("websocket_stream_idle_timeout_seconds",
                                                "engine_process_stream_idle_timeout_seconds")),
                "Slow-CPU WebSocket limits were not applied")
    require(budgets["request_timeout_seconds"] == 0, "Do not change the service-wide wall timeout")
    report = {"diagnostic": True, "ws_profile": "offline600" if offline else "default", "revision": lock["revision"], "digest": lock["images"]["cpu"],
              "service_budgets": budgets, "native_sha256": lock["native_sha256"], "reference_sha256": os.environ["CALIBRATION_REFERENCE_SHA256"],
              "arch": arch, "model": model, "case": case, "rows": []}
    for attempt in (1, 2):
        counters = memory_events(cid)
        raw = run_case(base, key, model, params, text, out / f"{case}-{attempt}.wav",
                       stream=case == "ws", observe=True, diagnostic=True, timeout=CEILINGS[case])
        row = {k: raw[k] for k in FIELDS if k in raw}
        flags = gate_flags(model, case, raw, {})
        if (raw.get("provider_source"), raw.get("provider"), raw.get("fallback")) != ("worker", "cpu", False):
            flags.append("wrong_worker")
        if case == "ws" and not (raw.get("stream_mode") == raw.get("declared_stream") == "native"
                                 and raw.get("stream_fallback") is False and raw.get("chunks", 0) >= 2):
            flags.append("native_stream_unconfirmed")
        try:
            require(inspect_target(lock, "cpu", container) == before, "Container changed")
            row["oom_delta"] = [end - start for start, end in zip(counters, memory_events(cid), strict=True)]
            if row["oom_delta"] != [0, 0]:
                flags.append("oom_event")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            flags.append("container_or_memory_unverified")
        row.update(attempt=attempt, review=flags)
        report["rows"].append(row)
        (out / "calibration.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if flags or raw.get("error") or not raw.get("admission_clear"):
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lock", type=Path)
    parser.add_argument("--container", required=True)
    parser.add_argument("--case", choices=CEILINGS, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(calibrate(json.loads(args.lock.read_bytes()), args.container, args.case, args.out))
