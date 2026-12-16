"""Select a verified CPU sidecar only on hosts with OS-enabled AVX2 + F16C + FMA."""
from hashlib import file_digest
import json
from pathlib import Path
import platform
import re
import sys

_FAMILIES = ("cosyvoice3", "ming-omni")
_FAST = "libaudiocpp-avx2.so"
_REQUIRED = {"SSE3", "SSSE3", "SSE41", "SSE42", "POPCNT", "AVX", "AVX2", "F16C", "FMA3"}


def _active_features():
    # NumPy 2 checks OSXSAVE and XCR0 (XMM + YMM) before exposing AVX.
    # No subprocess or executable-memory CPUID probe. A missing/internal API
    # change must cost only performance, never portability.
    from numpy._core._multiarray_umath import __cpu_features__
    return {name for name, active in __cpu_features__.items() if active is True}


def _matches(path: Path, expected: str) -> bool:
    # Do not cache by stat metadata: an equal-size rewrite within a filesystem
    # timestamp tick must not silently select a changed library.
    if path.resolve() != path or not path.is_file() or not path.stat().st_size:
        return False
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest() == expected


def _has_verified_sidecars(root: Path) -> bool:
    proof = root / "provenance.json"
    if proof.resolve() != proof:
        return False
    record = json.loads(proof.read_bytes())
    if record["variant"] != "cpu-amd64" or not re.fullmatch("[0-9a-f]{64}", record["manifest_sha256"]):
        return False
    files = record["files"]
    names = {f"{m}/{lib}" for m in _FAMILIES for lib in ("libaudiocpp.so", _FAST)}
    names.add("model_specs/ming_omni_tts.json")
    if set(files) != names or len(set(files.values())) != len(names):
        return False
    return all(_matches(root / name, files[name]) for name in names)


def cpu_library(root: Path, family: str) -> Path:
    baseline = root / family / "libaudiocpp.so"
    try:
        if family not in _FAMILIES or sys.platform != "linux" or platform.machine() != "x86_64":
            return baseline
        fast = root / family / _FAST
        if fast.is_file() and _REQUIRED <= _active_features() and _has_verified_sidecars(root):
            return fast
    except (ImportError, AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        pass
    return baseline
