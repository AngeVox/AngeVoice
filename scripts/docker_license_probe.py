"""Read-only probe sent over stdin to Python in an isolated local release image."""
from __future__ import annotations

import hashlib
import importlib.metadata as metadata
import importlib.util
import json
from pathlib import Path
import platform
import re
import subprocess


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read(*args):
    return subprocess.check_output(args, stderr=subprocess.STDOUT, text=True, timeout=30).strip()


def python_components():
    packages, detail = {}, {}
    for dist in metadata.distributions():
        name = re.sub(r"[-_.]+", "-", dist.name.lower())
        packages[name] = dist.version
        if name not in {"en-core-web-sm", "encodec", "vocos", "piper-phonemize", "espeakng-loader",
                        "phonemizer-fork", "certifi", "torchcodec"} and not name.startswith("nvidia-"):
            continue
        # Never include the URL (can contain tokens, private repositories or local paths).
        origin = json.loads(dist.read_text("direct_url.json") or "{}")
        files = {}
        for item in dist.files or ():
            if ".." in item.parts or item.is_absolute():
                continue
            if (item.name in {"METADATA", "direct_url.json"} or
                    re.match(r"(license|copying|notice|eula)", item.name, re.I) or
                    name in {"encodec", "vocos", "phonemizer-fork", "espeakng-loader", "piper-phonemize"}
                    and (item.suffix == ".py" or ".so" in item.name or "espeak-ng-data" in item.parts)):
                files[str(item)] = digest(Path(dist.locate_file(item)))
        detail[name] = {
            "version": dist.version, "file_sha256": files,
            "license": (dist.metadata.get("License-Expression") or dist.metadata.get("License") or "")[:120],
            "requires_encodec": [s for s in dist.requires or () if s.lower().startswith("encodec")],
            "archive_sha256": origin.get("archive_info", {}).get("hashes", {}).get("sha256"),
            "commit": origin.get("vcs_info", {}).get("commit_id"),
        }
    return packages, detail


def private_piper():
    root = Path("/opt/angevoice/zipvoice-piper")
    if not root.is_dir():
        return {}
    spec = importlib.util.find_spec("piper_phonemize")
    if not spec or Path(spec.origin).resolve() != root / "piper_phonemize/__init__.py":
        raise ValueError("The fixed-source Piper module is shadowed")
    subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=root, check=True, timeout=45)
    return {name: digest(root / name) for name in ("SHA256SUMS", "source.tar.gz")}


def inventory():
    fmt = r"${db:Status-Status}\t${Package}\t${Version}\t${Architecture}\t${source:Package}\t${source:Version}\n"
    dpkg = [line.split("\t")[1:] for line in read("dpkg-query", "-W", "-f", fmt).splitlines()
            if line.startswith("installed\t")]
    ff = [row for row in dpkg if row[3] == "ffmpeg"]
    versions = {row[4] for row in ff}
    if len(versions) != 1 or "ffmpeg" not in {row[0] for row in ff}:
        raise ValueError("Missing or mixed FFmpeg sources")
    binaries = read("dpkg-query", "-L", *(row[0] for row in ff)).splitlines()
    notices = {Path("/app") / p for p in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md",
                                          "licenses/runtime/espeak-ng-COPYING",
                                          "licenses/runtime/espeakng-loader-MIT")}
    notices.update((Path("/app/ACKNOWLEDGEMENTS.md"), Path("/app/licenses/MOSS-TTS-Nano-LICENSE")))
    notices.update(Path("/opt/ZipVoice") / name for name in ("LICENSE", "LICENSE.tacotron", "NOTICE"))
    notices.update(Path("/opt/angevoice/native-licenses").rglob("*"))
    notices.update(Path("/").glob("*LICENSE*"))
    notices.update(Path("/usr/local").glob("cuda*/EULA*"))
    for name, *_ in dpkg:
        if re.match(r"(cuda|libcu|libnccl|nvidia|libnv|ffmpeg)", name):
            notices.add(Path("/usr/share/doc") / name / "copyright")
    provenance = Path("/opt/angevoice/native/provenance.json")
    native = json.loads(provenance.read_bytes()) if provenance.is_file() else {}
    packages, detail = python_components()
    return {
        "os": platform.freedesktop_os_release().get("PRETTY_NAME"), "arch": read("dpkg", "--print-architecture"),
        "private_piper": private_piper(),
        "encodec_module": importlib.util.find_spec("encodec") is not None,
        "native": {k: native.get(k) for k in ("variant", "manifest_sha256")},
        "dpkg": dpkg, "python": packages, "components": detail,
        "notice_sha256": {str(p): digest(p) for p in notices if p.is_file()},
        "ffmpeg": {
            "packages": ff, "source_version": versions.pop(),
            "binary_sha256": {str(p): digest(p) for p in map(Path, binaries)
                              if (p.name == "ffmpeg" or ".so." in p.name) and p.is_file() and not p.is_symlink()},
            "build": read("/usr/bin/ffmpeg", "-hide_banner", "-buildconf"),
            "license": read("/usr/bin/ffmpeg", "-hide_banner", "-L"),
            "copyright": Path("/usr/share/doc/ffmpeg/copyright").read_text(encoding="utf-8"),
        },
    }


if __name__ == "__main__":
    print(json.dumps(inventory(), sort_keys=True))
