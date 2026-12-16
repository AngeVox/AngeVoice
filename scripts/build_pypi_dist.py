"""Build the public Python 3.12 profile without changing the Git/Docker manifest."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
# Only these direct references have a reviewed alternative on the public index.
INDEX_PINS = {
    ("base", "kokoro"): "kokoro==0.9.4",
    ("base", "misaki"): "misaki[zh]==0.9.4",
    ("zipvoice", "piper-phonemize"): "piper-phonemize-fix==1.2.2",
}


def public_profile(manifest: str) -> dict:
    config = tomllib.loads(manifest)
    project = config["project"]
    project["requires-python"] = "==3.12.*"
    project["classifiers"] = [
        item for item in project["classifiers"]
        if not item.startswith("Programming Language :: Python :: 3.") or item.endswith(":: 3.12")
    ]
    seen = set()
    groups = [("base", project["dependencies"]), *project["optional-dependencies"].items()]
    for group, dependencies in groups:
        result = []
        for entry in dependencies:
            req = Requirement(entry)
            if not req.url:
                result.append(entry)
                continue
            key = group, canonicalize_name(req.name)
            if key not in INDEX_PINS:
                raise ValueError(f"No reviewed PyPI alternative for {key}")
            if key not in seen:
                # One portable requirement replaces the per-interpreter Piper wheel URLs.
                result.append(INDEX_PINS[key])
                seen.add(key)
        dependencies[:] = result
    if seen != INDEX_PINS.keys():
        raise ValueError(f"Review stale PyPI mappings: {INDEX_PINS.keys() - seen}")
    return config


def main() -> None:
    import tomli_w

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=ROOT / "dist")
    outdir = parser.parse_args().outdir.resolve()
    config = public_profile((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="angevoice-pypi-") as temp:
        stage = Path(temp)
        shutil.copytree(ROOT / "src", stage / "src",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"))
        for name in config["project"]["license-files"]:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, stage / name)
        shutil.copyfile(ROOT / "packaging/pypi/README.md", stage / "README.md")
        (stage / "pyproject.toml").write_bytes(tomli_w.dumps(config).encode())
        subprocess.run([sys.executable, "-m", "build", "--outdir", str(outdir), str(stage)], check=True)


if __name__ == "__main__":
    main()
