"""Synthetic, offline release fixtures; no credentials, image publication or model inference."""
from hashlib import sha256
import json
import sys
from types import SimpleNamespace

import pytest

from scripts import release_images as release
from scripts.release_audio import CASES, check_native_provenance, check_rows


# Actual worker names, independent of the gate's policy and of requested device names.
WORKERS = {
    "cpu": {"kokoro": "cpu", "moss": "cpu", "zipvoice": "cpu_onnx_int8", "cosyvoice3": "cpu", "ming-omni": "cpu"},
    "gpu": {"kokoro": "cuda", "moss": "cuda", "zipvoice": "cuda_pytorch", "cosyvoice3": "cuda", "ming-omni": "cuda"},
    "legacy-gpu": {"kokoro": "cuda", "moss": "cuda", "zipvoice": "cuda_pytorch",
                   "cosyvoice3": "cuda", "ming-omni": "cuda"},
}


def test_candidate_source_and_latest_guard():
    from scripts.verify_prebuilt import verify_candidate

    lock, _ = fixtures()
    run = {"path": ".github/workflows/container.yml", "conclusion": "success",
           "status": "completed", "head_sha": lock["revision"], "event": "push"}
    verify_candidate(lock, run, ["v2.7.2", "v2.7.3", "v2.8.0-rc1"])
    verify_candidate({**lock, "tag": "v2.7.3-r1"}, run, ["v2.7.3"])
    with pytest.raises(ValueError, match="newer"):
        verify_candidate(lock, run, ["v2.7.3-r1"])
    with pytest.raises(ValueError, match="newer"):
        verify_candidate({**lock, "tag": "v2.7.3-r2"}, run, ["v2.7.3-r10"])
    for change in ({"head_sha": "b" * 40}, {"path": ".github/workflows/ci.yml"},
                   {"event": "pull_request"}, {"conclusion": "failure"}, {"status": "in_progress"}):
        with pytest.raises(ValueError):
            verify_candidate(lock, {**run, **change}, [])
    with pytest.raises(ValueError, match="newer"):
        verify_candidate(lock, run, ["v2.7.10"])
    with pytest.raises(ValueError, match="stable"):
        verify_candidate({**lock, "tag": "v2.7.4-rc1"}, run, [])


def fixtures():
    lock = {"tag": "v2.7.3", "revision": "a" * 40, "native_sha256": "b" * 64,
            "images": {p: "sha256:" + str(n) * 64 for n, p in enumerate(release.TARGETS, 1)}}
    reports = []
    for profile, arches in release.TARGETS.items():
        for arch in arches:
            rows = []
            for model, case in sorted(CASES):
                mode = "native" if profile in ("gpu", "legacy-gpu") and model == "ming-omni" else "segmented"
                rows.append(dict(model=model, case=case, sha256="c" * 64, review=[], provider_source="worker",
                                 provider=WORKERS[profile][model], fallback=False, chunks=2,
                                 declared_stream=mode, stream_mode=mode, stream_fallback=False))
            report = dict(profile=profile, arch=arch, digest=lock["images"][profile],
                          set_sha256=sha256(release.canonical(lock)).hexdigest(), rows=rows,
                          gate=dict(passed=True, cache_enabled=False, stream=True, failed=0, completed=15))
            if arch == "arm64":
                report["service_budgets"] = dict(request_timeout_seconds=0, synthesis_idle_timeout_seconds=600,
                                                 websocket_stream_idle_timeout_seconds=600,
                                                 engine_process_stream_idle_timeout_seconds=600)
                for row in rows:
                    ming = row["model"] == "ming-omni"
                    row["client_timeout_s"] = {"short": 600, "long": 1800, "ws": 600}[row["case"]] if ming else 300
                    if row["case"] == "ws":
                        first = 388.773 if ming else 1.0
                        row.update(stream_idle_timeout_s=600 if ming else 120, first_chunk_s=first,
                                   max_chunk_gap_s=0.3, done_gap_s=0.1,
                                   ws_total_s=round(first + 0.4, 3), elapsed_s=round(first + 0.5, 3))
            reports.append(report)
    return lock, reports


@pytest.mark.parametrize("fault", ["missing-arm", "wrong-digest", "unsigned", "repeated-audio",
                                  "unknown-worker", "cpu-fallback", "silent-zip-cpu",
                                  "missing-platform", "version-conflict", "arm-config", None])
def test_promotion_checks_entire_matrix_before_first_write(monkeypatch, tmp_path, fault):
    lock, reports = fixtures()
    gpu = next(r for r in reports if r["profile"] == "gpu")
    if fault == "missing-arm":
        reports.pop(1)
    elif fault == "wrong-digest":
        gpu["digest"] = lock["images"]["cpu"]
    elif fault == "repeated-audio":
        gpu["rows"][1] = gpu["rows"][0]
    elif fault == "arm-config":
        next(r for r in reports if r["arch"] == "arm64")["service_budgets"]["engine_process_stream_idle_timeout_seconds"] = 120
    elif fault == "unknown-worker":
        gpu["rows"][0]["provider_source"] = "requested"
    elif fault == "cpu-fallback":
        gpu["rows"][0].update(provider="cpu", fallback=True)
    elif fault == "silent-zip-cpu":
        row = next(r for r in gpu["rows"] if r["model"] == "zipvoice" and r["case"] == "long")
        row.update(provider="cpu_onnx_int8", fallback=False)

    path = tmp_path / "lock.json"
    path.write_bytes(release.canonical(lock))
    expected = sha256(release.canonical(reports)).hexdigest()
    for key, value in dict(GITHUB_SHA=lock["revision"], GITHUB_REF_NAME=lock["tag"], GITHUB_REPOSITORY_OWNER="Example",
                           NATIVE_SHA=lock["native_sha256"], AUDIO_REPORTS=json.dumps(reports),
                           APPROVED_AUDIO_SHA=expected if fault != "unsigned" else "").items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["release_images.py", "promote", str(path)])
    writes = []

    def registry(cmd, **kwargs):
        assert cmd[:3] == ["docker", "buildx", "imagetools"]
        ref = cmd[-1]
        if cmd[3] == "create":
            assert ref.split("@")[1] in lock["images"].values()
            writes.append(cmd[-2])
            return SimpleNamespace(returncode=0)
        assert cmd[3] == "inspect"
        profile = ref.split("angevoice-")[-1].split("@")[0].split(":")[0]
        repository = ref.partition("@")[0].partition(":")[0]
        final = repository == "ghcr.io/example/angevoice-legacy-gpu"
        if ref.endswith(lock["tag"]) and ref not in writes:
            if fault == "version-conflict" and final:
                return SimpleNamespace(returncode=0, stdout='{"digest":"different"}')
            return SimpleNamespace(returncode=1, stderr="ERROR: registry image: not found")
        arches = [] if final and fault == "missing-platform" else release.TARGETS[profile]
        children = [{"platform": {"os": "linux", "architecture": arch}, "digest": "sha256:" + "a"*64}
                    for arch in arches]
        data = {"digest": lock["images"][profile], "manifests": children}
        return SimpleNamespace(returncode=0, stdout=json.dumps(data))

    monkeypatch.setattr(release.subprocess, "run", registry)
    if fault:
        with pytest.raises(ValueError):
            release.main()
        assert writes == []
    else:
        release.main()
        assert len(set(writes)) == 12
        assert all(ref.endswith(lock["tag"]) for ref in writes[:6])
        assert all(ref.endswith(":latest") for ref in writes[6:])
        release.main()  # Replays never overwrite a different versioned image.
        assert len(writes) == 18 and all(ref.endswith(":latest") for ref in writes[12:])


@pytest.mark.parametrize("profile,model,case,change", [
    ("cpu", "kokoro", "short", dict(provider="cuda")),
    ("cpu", "moss", "long", dict(fallback=True)),
    ("cpu", "ming-omni", "ws", dict(stream_mode="native", declared_stream="native")),
    ("cpu", "ming-omni", "ws", dict(declared_stream="native")),
    ("cpu", "ming-omni", "ws", dict(stream_fallback=True)),
    ("cpu", "ming-omni", "ws", dict(chunks=0)),
    ("gpu", "moss", "ws", dict(provider="cpu", fallback=False)),
    ("gpu", "kokoro", "short", dict(provider=None, requested_provider="cuda")),
    ("gpu", "zipvoice", "ws", dict(provider="cuda")),
    ("gpu", "moss", "short", dict(provider_source="requested")),
    ("legacy-gpu", "kokoro", "long", dict(provider="cpu")),
    ("legacy-gpu", "moss", "short", dict(provider="cpu")),
    ("legacy-gpu", "zipvoice", "ws", dict(provider="cpu_onnx_int8")),
    ("legacy-gpu", "zipvoice", "short", dict(fallback=True)),
    ("legacy-gpu", "cosyvoice3", "short", dict(provider="cpu")),
    ("legacy-gpu", "ming-omni", "long", dict(provider="cpu")),
    ("legacy-gpu", "ming-omni", "ws", dict(chunks=1)),
    ("legacy-gpu", "ming-omni", "ws", dict(fallback=0)),
])
def test_release_requires_exact_per_render_worker(profile, model, case, change):
    _, reports = fixtures()
    report = next(r for r in reports if r["profile"] == profile)
    rows, gate = report["rows"], report["gate"]
    check_rows(profile, gate, rows)
    row = next(r for r in rows if (r["model"], r["case"]) == (model, case))
    row.update(change)
    with pytest.raises(ValueError, match=f"{profile}/{model}/{case}"):
        check_rows(profile, gate, rows)


def test_legacy_rejects_wrong_variant_from_same_bundle():
    pin = "a" * 64
    for variant in ("cpu-amd64", "cu126-amd64", "cu118-arm64"):
        with pytest.raises(ValueError, match="Wrong native variant"):
            check_native_provenance({"manifest_sha256": pin, "variant": variant}, pin, "legacy-gpu", "amd64")
    check_native_provenance({"manifest_sha256": pin, "variant": "cu118-amd64"}, pin, "legacy-gpu", "amd64")


@pytest.mark.parametrize("fault", [None, "GITHUB_REF", "GITHUB_REF_NAME", "GITHUB_SHA", "NATIVE_SHA",
                                  "APPROVED_IMAGE_SHA", "APPROVED_IMAGE_LOCK", "last-registry"])
def test_prebuilt_release_has_no_unapproved_fallback(monkeypatch, tmp_path, capsys, fault):
    from scripts import verify_prebuilt as prebuilt
    from scripts.release_images import image_version
    from pathlib import Path

    lock, _ = fixtures()
    lock["tag"] = tag = "v" + image_version(Path(__file__).resolve().parents[1])
    data = release.canonical(lock)
    env = dict(GITHUB_REF="refs/tags/" + tag, GITHUB_REF_NAME=tag, GITHUB_SHA=lock["revision"],
               GITHUB_REPOSITORY_OWNER="Example", NATIVE_SHA=lock["native_sha256"],
               APPROVED_IMAGE_SHA=sha256(data).hexdigest(), APPROVED_IMAGE_LOCK=data.decode())
    for key, value in env.items():
        monkeypatch.setenv(key, "" if key == fault else value)
    path = tmp_path / "approved.json"
    seen = []

    def check(ref, profile, digest):
        seen.append(ref)
        if fault == "last-registry" and len(seen) == 6:
            raise ValueError("Wrong target")
        assert ref.endswith("@" + digest) and digest == lock["images"][profile]

    monkeypatch.setattr(prebuilt, "verify_remote", check)
    monkeypatch.setattr(sys, "argv", ["verify_prebuilt.py", "--stage", str(path)])
    if fault:
        with pytest.raises(ValueError):
            prebuilt.main()
        assert not path.exists() and len(seen) == (6 if fault == "last-registry" else 0)
        return
    prebuilt.main()
    assert path.read_bytes() == data and len(set(seen)) == 6
    monkeypatch.setattr(sys, "argv", ["verify_prebuilt.py", "--cpu"])
    prebuilt.main()
    assert capsys.readouterr().out.strip() == "maxblack777/angevoice-cpu@" + lock["images"]["cpu"]
    monkeypatch.setattr(sys, "argv", ["verify_prebuilt.py", "--check", str(path)])
    monkeypatch.setenv("CANDIDATE_RUN", "123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "Example/AngeVoice")

    def api(cmd, **kwargs):
        assert cmd[:2] == ["gh", "api"]
        if cmd[2] == "repos/Example/AngeVoice/actions/runs/123":
            return json.dumps({"path": ".github/workflows/container.yml", "event": "workflow_dispatch",
                               "status": "completed", "conclusion": "success", "head_sha": lock["revision"]})
        assert cmd[2].startswith("repos/Example/AngeVoice/releases?") and "--paginate" in cmd
        return "v2.7.2"

    monkeypatch.setattr(prebuilt.subprocess, "check_output", api)
    prebuilt.main()
    path.write_bytes(data + b" ")
    with pytest.raises(ValueError, match="artifact differs"):
        prebuilt.main()


@pytest.mark.parametrize("mismatch", [False, True])
def test_main_collect_checks_both_registries_before_saving(tmp_path, monkeypatch, mismatch):
    from scripts.release_images import image_version
    from pathlib import Path

    lock, _ = fixtures()
    lock["tag"] = "v" + image_version(Path(__file__).resolve().parents[1])
    for profile, digest in lock["images"].items():
        (tmp_path / f"{profile}.txt").write_text(digest + "\n")
    for key, value in dict(GITHUB_REF="refs/heads/main", GITHUB_REF_NAME="main",
                           GITHUB_SHA=lock["revision"], GITHUB_REPOSITORY_OWNER="Example",
                           NATIVE_SHA=lock["native_sha256"]).items():
        monkeypatch.setenv(key, value)
    seen = []

    def inspect(ref):
        seen.append(ref)
        name, digest = ref.split("@")
        profile = name.split("angevoice-")[-1]
        return {"digest": "sha256:" + "0" * 64 if mismatch and len(seen) == 6 else digest,
                "manifests": [{"platform": {"os": "linux", "architecture": arch}, "digest": digest}
                              for arch in release.TARGETS[profile]]}

    output = tmp_path / "release-images.json"
    monkeypatch.setattr(release, "inspect_image", inspect)
    monkeypatch.setattr(sys, "argv", ["release_images.py", "collect", str(output), "--digests", str(tmp_path)])
    if mismatch:
        with pytest.raises(ValueError, match="Registry digest mismatch"):
            release.main()
        assert not output.exists()
    else:
        release.main()
        assert output.read_bytes() == release.canonical(lock)
    assert set(seen) == {f"{repo}@{digest}" for _, repo, digest in release.repositories("example", lock["images"])}


@pytest.mark.parametrize("bad", ["", "missing", "duplicate", "different"])
def test_native_index_is_digest_only_and_identical_in_both_registries(tmp_path, monkeypatch, bad):
    inputs = {"cpu-amd64": "a", "cpu-arm64": "b", "gpu-amd64": "c", "legacy-gpu-amd64": "d"}
    for name, char in inputs.items():
        if name == "cpu-arm64" and bad == "missing":
            continue
        if name == "cpu-arm64" and bad == "duplicate":
            char = "a"
        (tmp_path / f"{name}.txt").write_text("sha256:" + char * 64)
    pushed = []
    raw = b'{"manifests":[]}'

    def preview(cmd, **kwargs):
        assert "--dry-run" in cmd
        assert [ref.split("@")[-1] for ref in cmd[-2:]] == ["sha256:" + c * 64 for c in "ab"]
        return raw + (b" " if bad == "different" and pushed else b"") + b"\n"

    monkeypatch.setattr(release.subprocess, "check_output", preview)
    monkeypatch.setattr(release.subprocess, "run", lambda cmd, **kw: pushed.append(cmd[cmd.index("--tag") + 1]))
    monkeypatch.setattr(release, "verify_remote", lambda ref, profile, digest: pushed.index(ref))
    if bad:
        with pytest.raises((ValueError, FileNotFoundError)):
            release.assemble(tmp_path, "example")
        assert not (tmp_path / "cpu.txt").exists()
        return
    release.assemble(tmp_path, "example")
    digest = "sha256:" + sha256(raw).hexdigest()
    assert pushed == [f"{repo}/angevoice-cpu@{digest}" for repo in ("maxblack777", "ghcr.io/example")]
    assert (tmp_path / "cpu.txt").read_text().strip() == digest
    for profile in ("gpu", "legacy-gpu"):
        assert (tmp_path / f"{profile}.txt").read_text().strip() == (tmp_path / f"{profile}-amd64.txt").read_text()


@pytest.mark.parametrize("fault", [None, "missing_budgets", "misconfigured_ws", "wrong_http_idle",
                                  "other_first_cap", "other_idle_cap", "bad_pcm_gap", "bad_done_gap",
                                  "ming_default_client", "ming_missing_first_pcm", "wrong_ming_long_budget",
                                  "missing_ws_total", "bad_ws_total", "missing_elapsed", "impossible_ws_total",
                                  "underclaimed_ws_total", "excessive_ws_total", "short_elapsed", "bad_single_pcm_gap"])
def test_arm_slow_streaming_profile_is_bound_to_report(fault):
    from scripts.release_audio import validate_reports

    lock, reports = fixtures()
    arm = next(r for r in reports if r["arch"] == "arm64")
    def row(model, case):
        return next(r for r in arm["rows"] if (r["model"], r["case"]) == (model, case))
    if fault == "missing_budgets":
        arm.pop("service_budgets")
    elif fault == "misconfigured_ws":
        arm["service_budgets"]["websocket_stream_idle_timeout_seconds"] = 120
    elif fault == "wrong_http_idle":
        arm["service_budgets"]["synthesis_idle_timeout_seconds"] = 1200
    elif fault == "other_first_cap":
        row("moss", "ws").update(first_chunk_s=301)
    elif fault == "other_idle_cap":
        row("zipvoice", "ws").update(stream_idle_timeout_s=600)
    elif fault == "bad_pcm_gap":
        row("kokoro", "ws").update(max_chunk_gap_s=121)
    elif fault == "bad_done_gap":
        row("cosyvoice3", "ws").update(done_gap_s=121)
    elif fault == "ming_default_client":
        row("ming-omni", "ws").update(client_timeout_s=300)
    elif fault == "ming_missing_first_pcm":
        row("ming-omni", "ws").pop("first_chunk_s")
    elif fault == "wrong_ming_long_budget":
        row("ming-omni", "long").update(client_timeout_s=600)
    elif fault == "missing_ws_total":
        row("ming-omni", "ws").pop("ws_total_s")
    elif fault == "bad_ws_total":
        row("ming-omni", "ws").update(ws_total_s=float("nan"))
    elif fault == "missing_elapsed":
        row("ming-omni", "ws").pop("elapsed_s")
    elif fault == "impossible_ws_total":
        row("ming-omni", "ws").update(first_chunk_s=590, max_chunk_gap_s=100, done_gap_s=100,
                                      ws_total_s=790, elapsed_s=790)
    elif fault == "underclaimed_ws_total":
        row("ming-omni", "ws").update(first_chunk_s=590, max_chunk_gap_s=100, done_gap_s=100,
                                      ws_total_s=599, elapsed_s=790)
    elif fault == "excessive_ws_total":
        row("kokoro", "ws").update(ws_total_s=200, elapsed_s=201)
    elif fault == "short_elapsed":
        row("kokoro", "ws").update(elapsed_s=1.0)
    elif fault == "bad_single_pcm_gap":
        row("ming-omni", "ws").update(chunks=1, ws_total_s=388.873)
    if fault:
        with pytest.raises(ValueError):
            validate_reports(lock, reports)
    else:
        # Legacy x86/GPU report schema remains valid; ARM alone requires new evidence.
        validate_reports(lock, reports)
        # The observed Ming ARM stream has only one PCM chunk, so no inter-chunk gap.
        row("ming-omni", "ws").update(chunks=1, ws_total_s=388.873, elapsed_s=388.9)
        row("ming-omni", "ws").pop("max_chunk_gap_s")
        validate_reports(lock, reports)
