"""Stage only the upstream sources used by the release images."""

from __future__ import annotations

import argparse
import csv
from importlib.metadata import distribution
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile

# The ONNX runtime resolves presets from model metadata, not the upstream demo WAVs.
OPENMOSS_ONNX_FILES = (
    "LICENSE",
    "moss_tts_nano/__init__.py",
    "moss_tts_nano/defaults.py",
    "onnx_tts_runtime.py",
    "ort_cpu_runtime.py",
    "text_normalization_pipeline.py",
    "tts_robust_normalizer_single_script.py",
)


def stage_openmoss(repo: str, ref: str, dest: Path) -> None:
    """Copy the reviewed ONNX import closure without creating a working checkout."""
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("OpenMOSS runtime destination is not empty")
    with tempfile.TemporaryDirectory(prefix="angevoice-openmoss-") as tmp:
        def git(*args: str) -> bytes:
            return subprocess.check_output(["git", "-C", tmp, *args])

        git("init", "--bare", "--quiet")
        git("fetch", "--quiet", "--depth", "1", "--no-tags", "--", repo, ref)
        revision = git("rev-parse", "FETCH_HEAD^{commit}").decode().strip()
        if re.fullmatch(r"[0-9a-fA-F]{40}", ref) and revision != ref.lower():
            raise ValueError("OpenMOSS revision does not match the requested commit")
        files = OPENMOSS_ONNX_FILES
        # Apache-2.0 requires preserving an upstream NOTICE if one is supplied.
        if git("ls-tree", "--name-only", revision, "--", "NOTICE").strip():
            files += ("NOTICE",)
        for name in files:
            mode = git("ls-tree", revision, "--", name).split(b" ", 1)[0]
            if mode not in {b"100644", b"100755"}:
                raise ValueError(f"OpenMOSS runtime input is not a regular file: {name}")
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(git("show", f"{revision}:{name}"))
    print(f"OpenMOSS ONNX runtime source: {revision}")


def _excluded_misaki_file(value: str) -> bool:
    parts = PurePosixPath(value).parts
    return (
        parts[:2] == ("misaki", "vi_cleaner")
        or parts == ("misaki", "vi.py")
        or len(parts) == 3 and parts[:2] == ("misaki", "__pycache__") and parts[2].startswith("vi.")
    )


def prune_misaki() -> None:
    """Keep the supplied Japanese/Chinese/English implementation and its notices.

    Run in the same image layer as installation, so no exported layer contains
    the discarded Vietnamese implementation or any of its compiled files.
    """
    dist = distribution("misaki")
    if dist.version != "0.9.4" or not dist.files:
        raise ValueError("Recheck the Misaki package layout before using a different version")
    record_name, = [
        name for name in dist.files
        if name.name == "RECORD" and name.parent.name.endswith(".dist-info")
    ]
    record = Path(dist.locate_file(record_name))
    with record.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    discarded = {row[0] for row in rows if row and _excluded_misaki_file(row[0])}
    if not {"misaki/vi.py", "misaki/vi_cleaner/num2vi.py"} <= discarded:
        raise ValueError("Misaki no longer matches the reviewed package layout")
    package = Path(dist.locate_file("misaki"))
    (package / "vi.py").unlink()
    shutil.rmtree(package / "vi_cleaner")
    for path in (package / "__pycache__").glob("vi.*.pyc"):
        path.unlink()
    with record.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(row for row in rows if not (row and row[0] in discarded))


def verify_misaki() -> None:
    """Fail the final image build if a later dependency install restored the files."""
    dist = distribution("misaki")
    package = Path(dist.locate_file("misaki"))
    if (
        (package / "vi.py").exists()
        or (package / "vi_cleaner").exists()
        or any((package / "__pycache__").glob("vi.*.pyc"))
        or any(_excluded_misaki_file(str(name)) for name in dist.files or ())
    ):
        raise ValueError("The container still includes files excluded from the Misaki runtime")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    moss = sub.add_parser("stage-openmoss")
    moss.add_argument("repo")
    moss.add_argument("ref")
    moss.add_argument("dest", type=Path)
    sub.add_parser("prune-misaki")
    sub.add_parser("verify-misaki")
    args = parser.parse_args()
    if args.command == "stage-openmoss":
        stage_openmoss(args.repo, args.ref, args.dest)
    elif args.command == "prune-misaki":
        prune_misaki()
    else:
        verify_misaki()


if __name__ == "__main__":
    main()
