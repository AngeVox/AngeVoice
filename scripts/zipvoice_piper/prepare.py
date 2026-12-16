"""Stage pinned source inputs only. No upstream Python setup scripts are executed."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import tarfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
CODES = "https://codeload.github.com/"
LOCK = {
    "piper-source.tgz": (
        CODES + "easyaspi314/piper-phonemize-fix/tar.gz/527bb500f6b5039cca8710174702c703b1a04718",
        "de324b0eace698f576bfeece56ae99564b75e9c7289e045f60044d522e653ce5"),
    "espeak-source.tgz": (
        CODES + "rhasspy/espeak-ng/tar.gz/0f65aa301e0d6bae5e172cc74197d32a6182200f",
        "37ebbabb010200be8ec26c61b770e93f964f4503a329d7d74c239a1a40051e43"),
    "sonic-source.tgz": (
        CODES + "waywardgeek/sonic/tar.gz/fbf75c3d6d846bad3bb3d456cbc5d07d9fd8c104",
        "715827b5a39b79e56e44397d7b845910df996d4cca74777b3b61629b1ddc98c1"),
    "pybind11-3.0.1-py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/cd/8a/37362fc2b949d5f733a8b0f2ff51ba423914cabefe69f1d1b6aab710f5fe/"
        "pybind11-3.0.1-py3-none-any.whl",
        "aa8f0aa6e0a94d3b64adfc38f560f33f15e589be2175e103c0a33c6bce55ee89"),
}


def verify_cache(cache: Path, offline: bool) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in LOCK.items():
        path = cache / name
        if path.is_symlink():
            raise ValueError(f"Not an ordinary build input: {name}")
        if path.exists() or offline:
            data = path.read_bytes()
        else:
            with urlopen(url, timeout=60) as response:
                data = response.read(20 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"ZipVoice phoneme input hash mismatch: {name}")
        if not path.exists():
            path.write_bytes(data)


def subset(archive: Path, dest: Path, names: tuple[str, ...]) -> None:
    with tarfile.open(archive) as source:
        root = source.getmembers()[0].name.rstrip("/")
        for name in names:
            item = source.getmember(f"{root}/{name}")
            if not item.isfile():
                raise ValueError(name)
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(item) as stream:
                path.write_bytes(stream.read())


def prepare(cache: Path, dest: Path) -> None:
    dest.mkdir()
    for name in ("prepare.py", "build.sh", "bindings.cpp", "adapter.py", "install.py", "NOTICE.md"):
        shutil.copyfile(HERE / name, dest / name)
    # Include all eSpeak dictionary, phoneme and data sources, not just headers.
    shutil.copyfile(cache / "espeak-source.tgz", dest / "espeak-source.tgz")
    subset(cache / "piper-source.tgz", dest / "piper",
           ("LICENSE.md", "licenses/uni-algo/LICENSE.md", "src/phonemize.cpp",
            "src/phonemize.hpp", "src/shared.cpp", "src/shared.hpp", "src/uni_algo.h"))
    subset(cache / "sonic-source.tgz", dest / "sonic", ("LICENSE", "sonic.h", "sonic.c"))
    wheel = next(name for name in LOCK if name.endswith(".whl"))
    with zipfile.ZipFile(cache / wheel) as source:
        for name in source.namelist():
            if name.startswith("pybind11/include/") and not name.endswith("/"):
                source.extract(name, dest)
        license_name, = (n for n in source.namelist() if n.endswith(".dist-info/licenses/LICENSE"))
        (dest / "pybind11/LICENSE").write_bytes(source.read(license_name))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    verify_cache(args.cache, args.offline)
    prepare(args.cache, args.dest)
