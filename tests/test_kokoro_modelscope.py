"""Regression tests for the exact ModelScope path used on first launch."""
import hashlib
import io
import logging
from urllib.error import HTTPError

import pytest

from kokoro_tts import kokoro_modelscope as ms, model_sources
from kokoro_tts.kokoro_assets import KokoroAssetIntegrityError, managed_kokoro_manifest


def test_pinned_snapshot_uses_commit_and_only_verified_files(monkeypatch, tmp_path):
    provider = managed_kokoro_manifest()["providers"]["modelscope"]
    base = "https://modelscope.cn/models/{repo}/resolve/{revision}/".format(**provider)
    files = {"config.json": b"config", "voices/zm_010.pt": b"voice", "kokoro-v1_1-zh.pth": b"weight"}
    assets = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    monkeypatch.setattr(ms, "managed_kokoro_manifest", lambda: {"providers": {"modelscope": provider}, "assets": assets})
    monkeypatch.setattr("kokoro_tts.kokoro_assets.managed_kokoro_manifest", ms.managed_kokoro_manifest)
    calls = []

    def get(url, timeout):
        assert url.startswith(base) and timeout > 0
        key = url.removeprefix(base)
        calls.append(key)
        return io.BytesIO(files[key])

    monkeypatch.setattr(ms, "urlopen", get)
    for _ in range(2):
        assert model_sources._modelscope_snapshot_download(
            provider["repo"], tmp_path, revision=provider["revision"], logger=logging.getLogger()
        ) == tmp_path
    assert sorted(calls) == sorted(files)
    assert calls[-1] == "config.json"
    assert all((tmp_path / k).read_bytes() == data for k, data in files.items())


def test_corrupt_response_never_becomes_ready(tmp_path, monkeypatch):
    monkeypatch.setattr(ms, "urlopen", lambda *a, **k: io.BytesIO(b"wrong"))
    with pytest.raises(KokoroAssetIntegrityError, match="hash mismatch"):
        ms.download_snapshot(tmp_path)
    assert not [x for x in tmp_path.rglob("*") if x.is_file()]


def test_retry_transient_not_missing(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ms, "sleep", lambda _: None)

    def error(url, timeout):
        calls.append(url)
        raise HTTPError(url, 503 if len(calls) == 1 else 404, "test", {}, None)

    monkeypatch.setattr(ms, "urlopen", error)
    with pytest.raises(HTTPError, match="404"):
        ms._fetch("https://example.invalid/", tmp_path / "config.json", "config.json")
    assert len(calls) == 2
    assert not list(tmp_path.iterdir())
