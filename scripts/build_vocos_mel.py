"""Build the Docker-only Mel inference subset of MIT Vocos. Never upload this wheel."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen

URL = ("https://files.pythonhosted.org/packages/db/48/"
       "1e4d3a4a97292e47ebaa18e3eae6ecb2f57bde47693ccab0e7acb23f9ffe/vocos-0.1.0.tar.gz")
SHA256 = "b488224dbe398ff7d4790a027ad659478b4bc02e465db992c62c12b32ca043d8"
LICENSE_SHA256 = "8f36ba0c214d4f487ffd7ee0b8528da9b67b459bef2d115de9cd001316589f46"
VERSION = "0.1.0+angevoice.mel.1"
MODULES = ("__init__", "feature_extractors", "heads", "models", "modules", "pretrained", "spectral_ops")


def mel_source(name: str, text: str) -> str:
    """Keep the 24 kHz model's feature extractor, backbone, head and inference methods."""
    if name == "__init__":
        text = text.replace('__version__ = "0.1.0"', f'__version__ = "{VERSION}"')
    elif name == "feature_extractors":
        text = text[:text.index("class EncodecFeatures(")]
        text = text.replace("from encodec import EncodecModel\n", "").replace("from typing import List\n\n", "")
    elif name == "pretrained":
        text = text.replace("import FeatureExtractor, EncodecFeatures", "import FeatureExtractor")
        text = text[:text.index("        if isinstance(model.feature_extractor, EncodecFeatures):")] + text[
            text.index("        model.load_state_dict(state_dict)"):]
        text = text[:text.index("    @torch.inference_mode()\n    def codes_to_features(")]
    if "encodec" in text.lower():
        raise ValueError(f"Unexpected EnCodec reference in {name}")
    return text.rstrip() + "\n"


def stage(data: bytes, root: Path) -> None:
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Vocos source hash mismatch")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        def read(path: str) -> bytes:
            member = archive.getmember("vocos-0.1.0/" + path)
            if not member.isfile():
                raise ValueError(f"Not a regular Vocos source file: {path}")
            with archive.extractfile(member) as stream:
                return stream.read()

        (root / "LICENSE").write_bytes(read("LICENSE"))
        requirements = read("vocos.egg-info/requires.txt").decode().split("\n\n", 1)[0].splitlines()
        requirements.remove("encodec==0.1.1")
        package = root / "vocos"
        package.mkdir()
        for name in MODULES:
            text = read(f"vocos/{name}.py").decode()
            (package / f"{name}.py").write_text(mel_source(name, text), encoding="utf-8")

    (root / "NOTICE").write_text(
        f"AngeVoice Docker-only derivative of Vocos 0.1.0 (MIT).\n{URL}\nSHA-256: {SHA256}\n"
        "AngeVoice selected the Mel inference modules, removed training and EnCodec support, "
        "and changed the version and metadata. Not an upstream release.\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(f"""[project]
name = "vocos"
version = "{VERSION}"
description = "Vocos Mel inference for AngeVoice Docker images (unofficial)"
authors = [{{name = "Hubert Siuzdak"}}]
license = "MIT"
license-files = ["LICENSE", "NOTICE"]
dependencies = {json.dumps(requirements)}
""", encoding="utf-8")


def build(out: Path, source: Path | None) -> None:
    if source:
        data = source.read_bytes()
    else:
        with urlopen(URL, timeout=60) as response:
            data = response.read(1024 * 1024)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Expected an empty Vocos output directory")
    with tempfile.TemporaryDirectory(prefix="vocos-mel-") as tmp:
        stage(data, Path(tmp))
        # The pinned setuptools backend creates METADATA and RECORD. Do not run upstream setup.py.
        subprocess.run([sys.executable, "-I", "-c",
                        "import sys, setuptools.build_meta as b; b.build_wheel(sys.argv[1])", str(out.resolve())],
                       cwd=tmp, env={**os.environ, "SOURCE_DATE_EPOCH": "1704067200"}, check=True)


def verify() -> None:
    from importlib.metadata import distribution, distributions
    from importlib.util import find_spec
    if find_spec("encodec") or any((d.name or "").lower() == "encodec" for d in distributions()):
        raise ValueError("Unexpected EnCodec installation")
    from vocos import __version__, Vocos
    from vocos.feature_extractors import MelSpectrogramFeatures
    from vocos.heads import ISTFTHead
    from vocos.models import VocosBackbone

    dist = distribution("vocos")
    if dist.version != VERSION or __version__ != VERSION:
        raise ValueError("Expected the Docker-only Vocos Mel wheel")
    license_file, = [p for p in dist.files or () if p.name == "LICENSE"]
    if hashlib.sha256(license_file.read_binary()).hexdigest() != LICENSE_SHA256:
        raise ValueError("Unexpected Vocos MIT license")
    notice, = [p for p in dist.files or () if p.name == "NOTICE"]
    if SHA256 not in notice.read_text(encoding="utf-8") or dist.metadata.get("License-Expression") != "MIT":
        raise ValueError("Vocos modification notice or license metadata missing")
    print("Vocos Mel:", VERSION, Vocos, MelSpectrogramFeatures, VocosBackbone, ISTFTHead)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--build", type=Path, metavar="OUTPUT")
    actions.add_argument("--verify", action="store_true")
    parser.add_argument("--source", type=Path, help="Use a local copy of the pinned Vocos sdist")
    args = parser.parse_args()
    if args.verify:
        verify()
    else:
        os.umask(0o022)  # Normalize wheel member permissions even on private build hosts.
        build(args.build, args.source)
