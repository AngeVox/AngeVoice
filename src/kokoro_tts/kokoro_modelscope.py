"""Fetch only manifest-pinned Kokoro files from ModelScope's commit URL."""

from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import urlopen

from .kokoro_assets import (
    KokoroAssetIntegrityError,
    managed_kokoro_manifest,
    verify_managed_kokoro_asset_file,
)


def _fetch(url: str, target: Path, asset: str) -> None:
    if target.is_symlink() or target.parent.is_symlink():
        raise KokoroAssetIntegrityError(f"Unsafe Kokoro destination: {asset}")
    if target.exists():
        verify_managed_kokoro_asset_file(target, asset)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    limit = 384 * 1024**2 if asset.endswith(".pth") else 8 * 1024**2
    for attempt in range(3):
        stream = NamedTemporaryFile(dir=target.parent, delete=False)
        tmp = Path(stream.name)
        try:
            with stream, urlopen(url, timeout=45) as response:
                while block := response.read(1024**2):
                    if stream.tell() + len(block) > limit:
                        raise KokoroAssetIntegrityError(f"Oversized Kokoro asset: {asset}")
                    stream.write(block)
            verify_managed_kokoro_asset_file(tmp, asset)
            tmp.replace(target)
            return
        except (URLError, TimeoutError, ConnectionError, IncompleteRead) as exc:
            if attempt == 2 or (isinstance(exc, HTTPError) and exc.code < 500 and exc.code not in (408, 429)):
                raise
            sleep(2**attempt)
        finally:
            tmp.unlink(missing_ok=True)


def download_snapshot(target: Path) -> Path:
    # SDK 1.27 validates names against branches/tags, rejecting even valid Git SHAs.
    manifest = managed_kokoro_manifest()
    provider = manifest["providers"]["modelscope"]
    base = f"https://modelscope.cn/models/{provider['repo']}/resolve/{provider['revision']}/"

    def fetch(asset: str) -> None:
        _fetch(base + quote(asset), target / asset, asset)

    # A cold installation must not look ready after only a subset of voices.
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, (key for key in manifest["assets"] if key != "config.json")))
    fetch("config.json")
    return target
