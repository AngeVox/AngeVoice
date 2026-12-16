"""Explicit preparation of pinned, optional native-model checkpoints."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from urllib.parse import quote

from filelock import FileLock, Timeout

from ..model_sources import model_download_order, resolve_model_source

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HubLocation:
    repo_id: str
    revision: str
    filename: str



@dataclass(frozen=True)
class HubCheckpoint:
    size: int
    sha256: str
    locations: Mapping[str, HubLocation]

def checkpoint_download_links(checkpoint: HubCheckpoint) -> dict[str, str]:
    """Direct links to the same artifacts downloaded by the preparation CLI."""
    endpoints = {
        "huggingface": "https://huggingface.co/",
        "modelscope": "https://modelscope.cn/models/",
    }
    return {
        source: f'{endpoints[source]}{quote(location.repo_id, safe="/")}/resolve/'
                f'{quote(location.revision, safe="")}/{quote(location.filename, safe="/")}'
        for source, location in checkpoint.locations.items() if source in endpoints
    }


class WeightPreparationError(RuntimeError):
    """A checkpoint could not be prepared without changing the existing file."""


def _matches(path: Path, checkpoint: HubCheckpoint) -> bool:
    if path.is_symlink() or not path.is_file() or path.stat().st_size != checkpoint.size:
        return False
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest() == checkpoint.sha256


def _existing_matches(path: Path, checkpoint: HubCheckpoint) -> bool:
    if _matches(path, checkpoint):
        return True
    if path.exists() or path.is_symlink():
        raise WeightPreparationError(f"目标路径已有文件或目录，无法通过权重校验。请保留原文件并使用另一个目标路径：{path}")
    return False


def _fetch_checkpoint(source: str, location: HubLocation, *, staging: Path, candidate: Path) -> None:
    if source == "modelscope":
        from modelscope.hub.file_download import model_file_download
        from requests.cookies import RequestsCookieJar

        # The deployed SDK accepts branch and tag names. The checkpoint digest still
        # pins the bytes accepted from that branch. This SDK also has no force-download
        # flag, so remove an invalid complete file and keep unfinished data for retry.
        candidate.unlink(missing_ok=True)
        model_file_download(
            model_id=location.repo_id,
            file_path=location.filename,
            revision=location.revision,
            local_dir=str(staging),
            cookies=RequestsCookieJar(),
        )
    else:
        from huggingface_hub import hf_hub_download

        hf_hub_download(
            repo_id=location.repo_id,
            revision=location.revision,
            filename=location.filename,
            endpoint="https://huggingface.co",
            token=False,
            local_dir=staging,
            force_download=candidate.exists(),
        )


def _staged_candidate(staging: Path, location: HubLocation) -> Path:
    candidate = staging / location.filename
    if staging.is_symlink() or candidate.is_symlink() or not candidate.resolve().is_relative_to(staging.resolve()):
        raise WeightPreparationError(f"权重暂存路径必须位于下载目录内：{staging}")
    return candidate


def _stage_checkpoint(destination: Path, checkpoint: HubCheckpoint, config) -> Path:
    staging = destination.with_name(f".{destination.name}.{checkpoint.sha256[:12]}.download")
    if staging.is_symlink():
        raise WeightPreparationError(f"下载暂存目录不能是符号链接：{staging}")

    # Keep provider caches independent. Preserve the existing Hugging Face staging path
    # for installations that are resuming a transfer from the first CLI implementation.
    directories = {"huggingface": staging, "modelscope": staging / "modelscope"}
    candidates = {
        source: _staged_candidate(directories[source], location)
        for source, location in checkpoint.locations.items()
    }
    for candidate in candidates.values():
        if _matches(candidate, checkpoint):
            return candidate

    failures = []
    primary = resolve_model_source(
        config, artifact_urls=checkpoint_download_links(checkpoint), artifact_size=checkpoint.size,
    )
    for source in model_download_order(primary):
        if source not in checkpoint.locations:
            continue
        location = checkpoint.locations[source]
        directory = directories[source]
        candidate = candidates[source]
        logger.info("开始下载权重（%s）", source)
        try:
            directory.mkdir(parents=True, exist_ok=True)
            _fetch_checkpoint(source, location, staging=directory, candidate=candidate)
            _staged_candidate(directory, location)
            if not _matches(candidate, checkpoint):
                raise WeightPreparationError("文件大小或 SHA-256 不匹配")
        except Exception as exc:
            reason = str(exc) if isinstance(exc, WeightPreparationError) else type(exc).__name__
            logger.warning("权重下载未完成（%s，%s）", source, reason)
            failures.append(f"{source}（{reason}）")
        else:
            logger.info("权重已通过校验（%s）", source)
            return candidate

    raise WeightPreparationError(f"可用下载源均未完成：{'、'.join(failures)}。可使用同一目标路径重试。")


def prepare_weights(
    checkpoint: HubCheckpoint, destination: Path, *, config,
) -> Path:
    """Publish verified bytes without exposing partial files or replacing an existing destination."""
    destination = destination.expanduser().absolute()
    destination = destination.parent.resolve() / destination.name
    try:
        if _existing_matches(destination, checkpoint):
            return destination
        if config.model_source == "offline":
            raise WeightPreparationError("当前使用离线模式。请先将已校验的权重复制到目标路径。")
        destination.parent.mkdir(parents=True, exist_ok=True)
        lock_path = destination.with_name(f".{destination.name}.angevoice.lock")
        if lock_path.is_symlink():
            raise WeightPreparationError(f"下载锁不能是符号链接：{lock_path}")
        with FileLock(lock_path, timeout=0):
            if _existing_matches(destination, checkpoint):
                return destination
            candidate = _stage_checkpoint(destination, checkpoint, config)
            try:
                os.link(candidate, destination)
            except FileExistsError:
                if _existing_matches(destination, checkpoint):
                    return destination
                raise
            except OSError as exc:
                raise WeightPreparationError(f"无法原子安装权重。已校验的文件仍在暂存路径：{candidate}") from exc
            # The destination owns the verified bytes. Keep only Hub metadata.
            try:
                candidate.unlink()
            except OSError:
                pass
    except Timeout as exc:
        raise WeightPreparationError("同一个目标正在准备，请等待当前操作结束。") from exc
    except OSError as exc:
        raise WeightPreparationError(f"无法在目标目录准备权重（{type(exc).__name__}）：{destination}") from exc
    return destination
