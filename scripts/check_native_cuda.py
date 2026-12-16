"""Gates for optional native CUDA builds. Evidence must be from a fresh isolated run."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

# Independent release contract. Two equally narrow test builds must still fail.
TARGETS = {profile: "50 52 60 61 70 75 80 86 89 90".split() for profile in ("cu118", "cu126")}
COMPILERS = {"cu118": "11.8.89", "cu126": "12.6.85"}
EVIDENCE = {"libaudiocpp.so", "candidate.txt", "targets.txt", "compiler.txt", "dynamic.txt",
            "cuda-commands.txt", "cubins.txt"}
STREAMS = {"cosyvoice3": "segmented", "ming-omni": "native"}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def check_cubins(targets, listing):
    # cuobjdump may report a numeric SM for an architecture-specific build.
    # The separate NVCC commands gate must prove the 'a' suffix at compile time.
    counts = Counter(re.findall(r"\.sm_(\d+)a?\.cubin\b", listing))
    expected = {sm.rstrip("a") for sm in targets}
    require(expected and counts.keys() == expected and len(set(counts.values())) == 1,
            f"Missing, unexpected or uneven CUDA images: {dict(counts)} vs {targets}")
    return dict(counts)


def verify_hashes(path):
    missing = EVIDENCE.copy()
    for line in (path / "SHA256SUMS").read_text().splitlines():
        digest, sep, name = line.partition("  ")
        require(sep and name in missing, f"{path}: unexpected or repeated evidence name")
        missing.remove(name)
        with (path / name).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        require(actual == digest, f"{path}: SHA-256 mismatch: {name}")
    require(not missing, f"{path}: evidence missing: {sorted(missing)}")


def check_pair(paths):
    profiles, models = set(), set()
    for path in paths:
        verify_hashes(path)
        profile, model = (path / "candidate.txt").read_text().split()
        targets = (path / "targets.txt").read_text().split()
        require(targets == TARGETS.get(profile), f"{path}: wrong release targets for {profile}")
        require(f"V{COMPILERS[profile]}" in (path / "compiler.txt").read_text(),
                f"{path}: compiler does not match {profile}")
        commands = (path / "cuda-commands.txt").read_text().splitlines()
        require(commands and all(set(re.findall(r"\bsm_(\d+a?)\b", cmd)) == set(targets)
                                 for cmd in commands), f"{path}: incomplete NVCC commands")
        profiles.add(profile)
        models.add(model)
        require((path / "libaudiocpp.so").stat().st_size > 0, f"{path}: no library")
        counts = check_cubins(targets, (path / "cubins.txt").read_text())
        print(profile, model, counts)
    require(len(profiles) == 1 and models == STREAMS.keys(),
            "Expected one matching pair of CosyVoice 3 and Ming-Omni libraries")


def check_audio(path):
    gate = json.loads((path / "gate.json").read_text())
    rows = [json.loads(line) for line in (path / "metrics.jsonl").read_text().splitlines()]
    require(gate["passed"] is True and gate["cache_enabled"] is False and gate["stream"] is True
            and gate["failed"] == 0 and gate["completed"] == len(rows), "Audio gate incomplete")
    pending = {(model, case) for model in STREAMS for case in ("short", "long", "ws")}
    for row in rows:
        model, case = row["model"], row["case"]
        if model not in STREAMS:
            continue
        key = model, case
        require(key in pending and not row.get("error"), f"{key}: duplicate or failed probe")
        pending.remove(key)
        require(row.get("provider_source") == "worker" and row.get("provider") == "cuda"
                and row.get("fallback") is False,
                f"{key}: CUDA not confirmed")
        if case == "ws":
            expected = STREAMS[model]
            require(row.get("stream_mode") == row.get("declared_stream") == expected
                    and row.get("stream_fallback") is False
                    and row.get("chunks", 0) >= (2 if expected == "native" else 1),
                    f"{key}: expected {expected} without fallback")
    require(not pending, f"Missing audio probes: {sorted(pending)}")
    print("Both models: CUDA, no fallback, short/long/WebSocket probes passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--pair", nargs=2, type=Path, metavar=("COSY_DIR", "MING_DIR"))
    actions.add_argument("--audio", type=Path, metavar="SPEECH_MATRIX_DIR")
    args = parser.parse_args()
    if args.audio:
        check_audio(args.audio)
    else:
        check_pair(args.pair)
