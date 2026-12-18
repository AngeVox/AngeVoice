import csv
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
STAGER = ROOT / "scripts" / "stage_runtime_sources.py"


def _write(root, name, text="fixture"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_openmoss_stage_only_copies_onnx_runtime_and_attribution(tmp_path):
    source = tmp_path / "upstream"
    source.mkdir()
    expected = {
        "LICENSE", "NOTICE", "moss_tts_nano/__init__.py", "moss_tts_nano/defaults.py",
        "onnx_tts_runtime.py", "ort_cpu_runtime.py", "text_normalization_pipeline.py",
        "tts_robust_normalizer_single_script.py",
    }
    for name in expected | {
        "assets/audio/demo.wav", "assets/videos/video.mp4",
        "finetuning/datasets/sample.jsonl", "moss_tts_nano_runtime.py",
    }:
        _write(source, name)
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
         "commit", "-qm", "fixture"],
        cwd=source, check=True,
    )
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    target = tmp_path / "runtime"
    args = [sys.executable, str(STAGER), "stage-openmoss", source.as_uri(), revision, str(target)]
    result = subprocess.run(args, check=True, capture_output=True, text=True)
    assert revision in result.stdout
    assert {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()} == expected
    with pytest.raises(subprocess.CalledProcessError):
        subprocess.run(args, check=True, capture_output=True, text=True)


def test_prune_misaki_keeps_runtime_and_license_and_repairs_record(tmp_path, monkeypatch):
    dist_info = "misaki-0.9.4.dist-info"
    retain = {
        "misaki/__init__.py", "misaki/en.py", "misaki/espeak.py", "misaki/zh.py",
        "misaki/__pycache__/zh.cpython-312.pyc", f"{dist_info}/licenses/LICENSE",
        f"{dist_info}/METADATA", f"{dist_info}/RECORD",
    }
    excluded = {"misaki/vi.py", "misaki/__pycache__/vi.cpython-312.pyc",
                "misaki/vi_cleaner/num2vi.py", "misaki/vi_cleaner/__pycache__/num2vi.cpython-312.pyc"}
    for name in retain | excluded:
        _write(tmp_path, name)
    _write(tmp_path, f"{dist_info}/METADATA", "Name: misaki\nVersion: 0.9.4\n")
    record = tmp_path / dist_info / "RECORD"
    with record.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows((name, "", "") for name in sorted(retain | excluded))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    args = [sys.executable, str(STAGER)]
    with pytest.raises(subprocess.CalledProcessError):
        subprocess.run([*args, "verify-misaki"], check=True, capture_output=True)
    subprocess.run([*args, "prune-misaki"], check=True)
    subprocess.run([*args, "verify-misaki"], check=True)
    assert {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()} == retain
    with record.open(encoding="utf-8", newline="") as stream:
        assert {row[0] for row in csv.reader(stream)} == retain


def test_vendored_zipvoice_excludes_unused_eval_training_and_export_sources():
    vendor = ROOT / "vendor" / "ZipVoice"
    package = vendor / "zipvoice"
    assert (vendor / "LICENSE.tacotron").is_file()
    assert not (package / "eval").exists() or not list((package / "eval").rglob("*.py"))
    assert not (package / "dataset").exists() or not list((package / "dataset").rglob("*.py"))
    assert not list((package / "bin").glob("*train*.py"))
    assert not list((package / "bin").glob("*export*.py"))
    assert (package / "bin/infer_zipvoice.py").is_file()
    assert (package / "bin/infer_zipvoice_onnx.py").is_file()
    assert (package / "models/zipvoice_distill.py").is_file()
