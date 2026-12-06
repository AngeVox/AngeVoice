"""Check the actual AngeVoice distribution metadata before a PyPI upload."""

from __future__ import annotations

import argparse
from collections import Counter
from email.parser import BytesParser
from pathlib import Path
import tarfile
import zipfile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename
from packaging.version import Version


def _read_metadata(wheel: Path, sdist: Path):
    with zipfile.ZipFile(wheel) as archive:
        member, = (name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        wheel_metadata = BytesParser().parsebytes(archive.read(member))
    with tarfile.open(sdist, "r:gz") as archive:
        member, = (item for item in archive if item.isfile() and item.name.count("/") == 1
                   and item.name.endswith("/PKG-INFO"))
        with archive.extractfile(member) as source:
            sdist_metadata = BytesParser().parse(source)
    return wheel_metadata, sdist_metadata


def check_distributions(directory: Path, *, tag: str | None = None) -> tuple[str, ...]:
    wheels = list(directory.glob("*.whl"))
    sdists = list(directory.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise ValueError("Expected one wheel and one .tar.gz source distribution")
    wheel, sdist = wheels[0], sdists[0]
    metadata = _read_metadata(wheel, sdist)
    artifacts = [parse_wheel_filename(wheel.name)[:2], parse_sdist_filename(sdist.name)]
    for archive, (name, version), entry in zip((wheel, sdist), artifacts, metadata, strict=True):
        if name != "angevoice" or canonicalize_name(entry.get("Name", "")) != name:
            raise ValueError(f"{archive.name}: expected the angevoice distribution")
        if Version(entry["Version"]) != version or version.local:
            raise ValueError(f"{archive.name}: expected a matching version without a local suffix")
        if tag is not None and tag != f"v{version}":
            raise ValueError(f"{archive.name}: release ref must be v{version}")
    if artifacts[0] != artifacts[1]:
        raise ValueError("Wheel and sdist versions differ")

    requirements = [
        {Requirement(value) for value in entry.get_all("Requires-Dist", [])}
        for entry in metadata
    ]
    if requirements[0] != requirements[1]:
        raise ValueError("Wheel and sdist requirements differ")
    for field in ("Requires-Python", "Provides-Extra"):
        if sorted(metadata[0].get_all(field, [])) != sorted(metadata[1].get_all(field, [])):
            raise ValueError(f"Wheel and sdist {field} values differ")

    direct = Counter(canonicalize_name(item.name) for item in requirements[0] if item.url)
    if direct:
        details = ", ".join(f"{name} ({count})" for name, count in sorted(direct.items()))
        raise ValueError(f"PyPI does not accept direct URL requirements: {details}")
    if metadata[0].get_all("Requires-Python", []) != ["==3.12.*"]:
        raise ValueError("Public AngeVoice distributions require Requires-Python: ==3.12.*")
    if tag is not None:
        private = sorted({
            canonicalize_name(requirement.name)
            for requirement in requirements[0]
            if any(pin.operator in {"==", "==="} and "+" in pin.version for pin in requirement.specifier)
        })
        if private:
            raise ValueError("Release pins a private local version for: " + ", ".join(private))
    return wheel.name, sdist.name


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag", help="Expected Git tag, including its leading v")
    args = parser.parse_args()
    try:
        filenames = check_distributions(args.directory, tag=args.tag)
    except (OSError, TypeError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
        parser.exit(1, f"PyPI preflight failed: {error}\n")
    print("Validated PyPI metadata for " + ", ".join(filenames))


if __name__ == "__main__":
    main()
