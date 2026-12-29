"""Bind five-model HTTP/WS reports to a local digest-pinned container, never a supplied URL."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

if __package__:
    from .release_oci import bind_oci
    from .release_images import DIGEST, SHA, TARGETS, canonical, require, validate_lock
else:
    from release_oci import bind_oci
    from release_images import DIGEST, SHA, TARGETS, canonical, require, validate_lock

MODELS = ("kokoro", "moss", "zipvoice", "cosyvoice3", "ming-omni")
CASES = {(m, c) for m in MODELS for c in ("short", "long", "ws")}
NATIVE = {"cosyvoice3", "ming-omni"}
# Check the worker against release requirements, independently of container settings.
CUDA_MODELS = {"cpu": (), "gpu": MODELS, "legacy-gpu": MODELS}


# Slow ARM inference needs longer than the default 300s first-audio window.
# Retain the original streaming limits for every other release case.
ARM_WS_IDLE = 600
ARM_DEFAULT_WS_IDLE = 120
ARM_MING_CLIENT_TIMEOUTS = {"short": 600, "long": 1800, "ws": 600}


def release_deadlines(profile, arch, model, case):
    slow_arm = (profile, arch) == ("cpu", "arm64")
    ming = slow_arm and model == "ming-omni"
    client = ARM_MING_CLIENT_TIMEOUTS[case] if ming else 300
    idle = (ARM_WS_IDLE if ming else ARM_DEFAULT_WS_IDLE) if slow_arm and case == "ws" else None
    return client, idle


def configured_budgets(cid):
    names = ("request_timeout_seconds", "websocket_stream_idle_timeout_seconds",
             "engine_process_stream_idle_timeout_seconds", "synthesis_idle_timeout_seconds")
    code = ("import json; from kokoro_tts.config import load_config; c=load_config(); "
            f"print(json.dumps({{n:getattr(c,n) for n in {names!r}}}))")
    raw = subprocess.check_output(["docker", "exec", cid, "python3", "-IB", "-c", code], timeout=30)
    return json.loads(raw)


def check_arm_budgets(budgets):
    expected = {"request_timeout_seconds": 0, "synthesis_idle_timeout_seconds": 600,
                "websocket_stream_idle_timeout_seconds": ARM_WS_IDLE,
                "engine_process_stream_idle_timeout_seconds": ARM_WS_IDLE}
    require(isinstance(budgets, dict) and budgets.keys() == expected.keys()
            and all(type(budgets[k]) in (float, int) and budgets[k] == v for k, v in expected.items()),
            "ARM CPU requires both streaming idle settings at 600s, with unchanged HTTP limits")


def check_arm_case(row):
    client, idle = release_deadlines("cpu", "arm64", row["model"], row["case"])
    label = f"cpu/arm64/{row['model']}/{row['case']}"
    require(type(row.get("client_timeout_s")) is int and row["client_timeout_s"] == client,
            f"{label}: wrong client timeout")
    if idle is None:
        return

    def within(key, limit):
        value = row.get(key)
        return type(value) in (float, int) and math.isfinite(value) and 0 <= value <= limit

    elapsed = row.get("elapsed_s")
    require(type(row.get("stream_idle_timeout_s")) is int and row["stream_idle_timeout_s"] == idle
            and within("first_chunk_s", client) and within("done_gap_s", idle)
            and within("ws_total_s", client)
            and type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0
            and elapsed + 0.001 >= row["ws_total_s"]
            and type(row.get("chunks")) is int and row["chunks"] >= 1
            and (row["chunks"] == 1 or within("max_chunk_gap_s", idle)),
            f"{label}: invalid streaming deadlines")
    gaps = row["chunks"] - 1
    require(gaps > 0 or "max_chunk_gap_s" not in row or within("max_chunk_gap_s", 0),
            f"{label}: unexpected interval for a single PCM chunk")
    longest = row["max_chunk_gap_s"] if gaps else 0
    endpoints = row["first_chunk_s"] + row["done_gap_s"]
    # All intervals come from the same clock, rounded to milliseconds.
    # At least one gap reached the recorded maximum, and none exceeds it.
    require(endpoints + longest <= row["ws_total_s"] + 0.002
            and row["ws_total_s"] <= endpoints + gaps * longest + (gaps + 3) * 0.0005 + 0.000001,
            f"{label}: inconsistent streaming timings")


def check_worker_provider(profile, row):
    model = row["model"]
    label = f"{profile}/{model}/{row['case']}"
    actual = row.get("provider")
    require(row.get("provider_source") == "worker" and actual not in (None, "", "unknown"),
            f"{label}: actual worker provider required")
    cuda = model in CUDA_MODELS[profile]
    # ZipVoice's worker reports the backend, not the requested device name.
    if model == "zipvoice":
        expected = "cuda_pytorch" if cuda else "cpu_onnx_int8"
    else:
        expected = "cuda" if cuda else "cpu"
    require(actual == expected, f"{label}: expected worker provider {expected}, got {actual!r}")
    require(row.get("fallback") is False, f"{label}: worker must explicitly report fallback=false")


def check_rows(profile, gate, rows, *, arch=None):
    require(profile in CUDA_MODELS, "Unknown release provider profile")
    require(gate["passed"] is True and gate["stream"] is True and gate["cache_enabled"] is False
            and gate["failed"] == 0 and gate["completed"] == len(rows) == len(CASES),
            "Real, uncached five-model audio and WebSocket results required")
    require({(r["model"], r["case"]) for r in rows} == CASES, "Missing or repeated audio probe")
    for r in rows:
        require("error" not in r and r["review"] == [] and re.fullmatch(SHA, r["sha256"]), "Invalid audio report")
        check_render(profile, r)
        if (profile, arch) == ("cpu", "arm64"):
            check_arm_case(r)


def check_render(profile, r):
    check_worker_provider(profile, r)
    if r["case"] == "ws" and r["model"] in NATIVE and (profile != "cpu" or r["model"] == "ming-omni"):
        mode = "native" if profile != "cpu" and r["model"] == "ming-omni" else "segmented"
        chunks = r.get("chunks")
        require(r.get("stream_mode") == mode == r.get("declared_stream") and r.get("stream_fallback") is False
                and type(chunks) is int and chunks >= (2 if mode == "native" else 1),
                f"{profile}/{r['model']}/ws: Invalid {mode} stream result")


def validate_reports(lock, reports):
    pending = {(p, arch) for p, arches in TARGETS.items() for arch in arches}
    for report in reports:
        profile, arch = key = report["profile"], report["arch"]
        require(key in pending, "Unexpected or duplicate hardware report")
        pending.remove(key)
        require(report["set_sha256"] == sha256(canonical(lock)).hexdigest()
                and report["digest"] == lock["images"][profile], "Report was produced for a different image set")
        if "oci" in report:
            receipt = report["oci"]
            require(isinstance(receipt, dict) and receipt.keys() == {"manifest", "config"}
                    and all(re.fullmatch(DIGEST, d) for d in receipt.values()),
                    "Incomplete OCI identity")
        if (profile, arch) == ("cpu", "arm64"):
            check_arm_budgets(report.get("service_budgets"))
        check_rows(profile, report["gate"], report["rows"], arch=arch)
    require(not pending, f"Missing hardware reports: {sorted(pending)}")


def check_native_provenance(provenance, expected_hash, profile, arch):
    backend = {"cpu": "cpu", "gpu": "cu126", "legacy-gpu": "cu118"}[profile]
    require(provenance.get("manifest_sha256") == expected_hash, "Different native bundle")
    require(provenance.get("variant") == f"{backend}-{arch}", "Wrong native variant")


def inspect_target(lock, profile, container, oci_blobs=None):
    template = ('{{.Id}}|{{.Image}}|{{.State.StartedAt}}|{{.State.Running}}|{{.Config.Image}}|'
                '{{json .NetworkSettings.Ports}}|{{range .Mounts}}{{.Destination}};{{end}}')
    raw = subprocess.check_output(["docker", "inspect", "--type", "container", "--format", template, container],
                                  text=True).strip()
    cid, image, started, running, ref, ports, mounts = raw.split("|", 6)
    repo = "maxblack777/angevoice-" + profile
    digest = lock["images"][profile]
    require(running == "true", "Expected a running container")
    if oci_blobs is None:
        require(ref in (f"{repo}@{digest}", f"{repo}:{lock['tag']}@{digest}"),
                "Start a local container pinned to the approved digest")
    else:
        require(ref == image and re.fullmatch(DIGEST, image), "Start the loaded OCI image by full config ID")
    allowed = {"/app/" + p for p in ("models", "prompts", "outputs", "config", "credentials", "logs")}
    require(set(mounts.split(";")) - {""} <= allowed, "Do not substitute runtime or UI mounts")
    binding, = json.loads(ports)["8000/tcp"]
    require(binding["HostIp"] == "127.0.0.1" and binding["HostPort"].isdigit(), "Use one loopback-only port")
    fmt = '{{.Os}}|{{.Architecture}}|{{index .Config.Labels "org.opencontainers.image.revision"}}|{{json .RepoDigests}}'
    info = subprocess.check_output(["docker", "image", "inspect", "--format", fmt, image], text=True).strip()
    system, arch, revision, digests = info.split("|", 3)
    require(system == "linux" and arch == {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
            and arch in TARGETS[profile] and revision == lock["revision"], "Wrong platform or revision")
    receipt = {}
    if oci_blobs is None:
        require(f"{repo}@{digest}" in json.loads(digests), "Wrong registry digest")
    else:
        require(set(json.loads(ports)) == {"8000/tcp"}, "Unexpected OCI port")
        receipt = bind_oci(oci_blobs, lock, profile, arch, image, cid)
    provenance = subprocess.check_output(["docker", "exec", cid, "cat", "/opt/angevoice/native/provenance.json"])
    check_native_provenance(json.loads(provenance), lock["native_sha256"], profile, arch)
    return cid, image, started, receipt, arch, "http://127.0.0.1:" + binding["HostPort"]


def probe(lock, profile, container, out, oci_blobs=None):
    before = inspect_target(lock, profile, container, oci_blobs)
    # Reuse the installer check on the actual mounted bytes, not just the manifest label.
    verifier = Path(__file__).parent / "install/lib/verify_image.py"
    subprocess.run(["docker", "exec", "-i", before[0], "python3", "-IB", "-", profile, lock["tag"]],
                   input=verifier.read_bytes(), check=True, timeout=120)
    service_budgets = None
    if (profile, before[-2]) == ("cpu", "arm64"):
        service_budgets = configured_budgets(before[0])
        check_arm_budgets(service_budgets)
    script = Path(__file__).with_name("speech_matrix.py")
    subprocess.run([sys.executable, str(script), "--gate", "--models", ",".join(MODELS), "--stream",
                    "--release-profile", profile, "--release-arch", before[-2]],
                   env={**os.environ, "BASE_URL": before[-1], "OUT_DIR": str(out),
                        "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}, check=True)
    require(inspect_target(lock, profile, container, oci_blobs) == before, "Container changed during audio testing")
    if service_budgets is not None:
        require(configured_budgets(before[0]) == service_budgets, "ARM CPU limits changed during testing")
    gate = json.loads((out / "gate.json").read_bytes())
    rows = [json.loads(line) for line in (out / "metrics.jsonl").read_text().splitlines()]
    check_rows(profile, gate, rows, arch=before[-2])
    if profile in ("gpu", "legacy-gpu"):
        from check_native_cuda import check_audio
        check_audio(out)
    for row in rows:
        wav = out / f"{row['model']}-{row['case']}.wav"
        require(sha256(wav.read_bytes()).hexdigest() == row["sha256"], "Audio checksum mismatch")
    public = ("model", "case", "review", "sha256", "provider_source", "provider", "fallback", "stream_mode",
              "declared_stream", "stream_fallback", "chunks", "client_timeout_s", "elapsed_s", "seconds",
              "first_chunk_s", "max_chunk_gap_s", "done_gap_s", "ws_total_s", "stream_idle_timeout_s")
    report = {"profile": profile, "arch": before[-2], "digest": lock["images"][profile],
              "set_sha256": sha256(canonical(lock)).hexdigest(), "gate": gate,
              "rows": [{k: r[k] for k in public if k in r} for r in rows]}
    if service_budgets is not None:
        report["service_budgets"] = service_budgets
    if oci_blobs is not None:
        report["oci"] = before[3]
    (out / "evidence.json").write_bytes(canonical(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lock", type=Path)
    parser.add_argument("--profile", choices=TARGETS)
    parser.add_argument("--container")
    parser.add_argument("--oci-blobs", type=Path, help="Strict local OCI mode: absolute blobs/sha256 metadata directory")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--combine", type=Path, nargs=4)
    args = parser.parse_args()
    lock = json.loads(args.lock.read_bytes())
    validate_lock(lock, lock["tag"])
    if args.oci_blobs is not None and (args.combine or not args.oci_blobs.is_absolute()):
        parser.error("--oci-blobs requires a probe and an absolute metadata directory")
    if args.combine:
        reports = [json.loads(p.read_bytes()) for p in args.combine]
        validate_reports(lock, reports)
        args.out.write_bytes(canonical(reports))
        print("Reviewed report SHA-256:", sha256(canonical(reports)).hexdigest())
    elif args.profile and args.container:
        probe(lock, args.profile, args.container, args.out, args.oci_blobs)
    else:
        parser.error("Provide --profile and --container, or --combine with the four reports")


if __name__ == "__main__":
    main()
