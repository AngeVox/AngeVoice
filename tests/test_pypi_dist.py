from __future__ import annotations

from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

import pytest


CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_pypi_dist.py"


@pytest.mark.parametrize(
    ("wheel_requirement", "sdist_requirement", "requires_python", "tag", "error"),
    [
        ("piper-phonemize==1.3.0", None, "==3.12.*", "v2.7.1", None),
        ("piper-phonemize @ https://example.org/piper.whl", None, "==3.12.*", "v2.7.1", "direct URL"),
        ("piper-phonemize==1.3.0+private", None, "==3.12.*", "v2.7.1", "private local version"),
        ("piper-phonemize==1.3.0", "piper-phonemize==1.1.0", "==3.12.*", "v2.7.1", "requirements differ"),
        ("piper-phonemize==1.3.0", None, "==3.12.*", "v2.7.2", "release ref must be v2.7.1"),
        ("piper-phonemize==1.3.0", None, ">=3.11,<3.14", "v2.7.1", "Requires-Python: ==3.12.*"),
    ],
)
def test_check_built_pypi_metadata(tmp_path, wheel_requirement, sdist_requirement, requires_python, tag, error):
    def metadata(requirement):
        return ("Metadata-Version: 2.4\nName: angevoice\nVersion: 2.7.1\n"
                f"Requires-Python: {requires_python}\nProvides-Extra: zipvoice\n"
                f"Requires-Dist: {requirement} ; extra == 'zipvoice'\n").encode()

    with zipfile.ZipFile(tmp_path / "angevoice-2.7.1-py3-none-any.whl", "w") as archive:
        archive.writestr("angevoice-2.7.1.dist-info/METADATA", metadata(wheel_requirement))
    with tarfile.open(tmp_path / "angevoice-2.7.1.tar.gz", "w:gz") as archive:
        source_metadata = metadata(sdist_requirement or wheel_requirement)
        member = tarfile.TarInfo("angevoice-2.7.1/PKG-INFO")
        member.size = len(source_metadata)
        archive.addfile(member, BytesIO(source_metadata))

    result = subprocess.run([sys.executable, str(CHECK), str(tmp_path), "--tag", tag],
                            capture_output=True, text=True, check=False)
    if error:
        assert result.returncode == 1
        assert error in result.stderr
    else:
        assert result.returncode == 0, result.stderr
