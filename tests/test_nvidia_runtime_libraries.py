"""Linux loader setup must survive changing Python installation prefixes."""

import importlib.util
from pathlib import Path


def test_nvidia_libraries_are_discovered_from_the_active_python_layout(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/configure_nvidia_runtime.py"
    spec = importlib.util.spec_from_file_location("configure_nvidia_runtime", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for prefix in (tmp_path / "opt/python/lib/python3.12/site-packages", tmp_path / "venv/lib/python3.13/site-packages"):
        expected = [prefix / "nvidia/cublas/lib", prefix / "nvidia/cudnn/lib"]
        for directory in expected:
            directory.mkdir(parents=True)
        (prefix / "nvidia/metadata_only").mkdir()
        assert module.library_directories(prefix) == [path.resolve() for path in expected]
    assert module.library_directories(tmp_path / "missing") == []
