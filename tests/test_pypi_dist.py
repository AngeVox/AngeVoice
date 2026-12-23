from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tomllib
import zipfile

from packaging.requirements import Requirement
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


def test_public_profile_preserves_index_dependencies_and_rejects_new_direct_urls():
    manifest = (CHECK.parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    build = runpy.run_path(str(CHECK.with_name("build_pypi_dist.py")))["public_profile"]
    original = tomllib.loads(manifest)["project"]
    public = build(manifest)["project"]
    assert public["requires-python"] == "==3.12.*"
    assert public["scripts"] == original["scripts"]
    assert public["optional-dependencies"].keys() == original["optional-dependencies"].keys()
    groups = {"base": original["dependencies"], **original["optional-dependencies"]}
    result = {"base": public["dependencies"], **public["optional-dependencies"]}
    for group, values in groups.items():
        assert {v for v in values if not Requirement(v).url} <= set(result[group])
        assert not any(Requirement(v).url for v in result[group])
    assert {"kokoro==0.9.4", "misaki[zh]==0.9.4"} <= set(result["base"])
    assert result["zipvoice"].count("piper-phonemize-fix==1.2.2") == 1
    with pytest.raises(ValueError, match="No reviewed PyPI alternative"):
        build(manifest.replace("kokoro @ ", "new-provider @ ", 1))


@pytest.mark.parametrize(("encoding", "expected"), [("cp1252", "Preferred source"), ("utf-8", "优先模型源")])
def test_prepare_weights_help_on_redirected_stdout(encoding, expected):
    env = dict(os.environ, PYTHONPATH=str(CHECK.parents[1] / "src"), PYTHONIOENCODING=f"{encoding}:strict")
    result = subprocess.run(
        [sys.executable, "-m", "kokoro_tts.cli", "prepare-weights", "--help"],
        env=env, capture_output=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    help_text = result.stdout.decode(encoding)
    assert "--source" in help_text and expected in help_text
