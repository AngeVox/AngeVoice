"""Persistent reference audio and transcripts for cloning engines."""

from __future__ import annotations

from contextlib import suppress
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from filelock import FileLock

VOICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_DIGEST_RE = re.compile(r"[a-f0-9]{64}")
_NEW_PROFILE_PREFIX = ".angevoice-profile-new-"


class ReferenceAudioChanged(ValueError):
    """The recording does not match the revision of the stored transcript."""


def _atomic_write(path: Path, content: bytes) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".profile-", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def _write_profile(path: Path, payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    _atomic_write(path, raw.encode("utf-8"))


def _sync_directory(folder: Path) -> None:
    # Windows has no O_DIRECTORY; replacement remains atomic on the same volume.
    if hasattr(os, "O_DIRECTORY"):
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class ReferenceVoiceProfileStore:
    def __init__(self, root, *, engine: str, label: str, legacy_layout: bool = False):
        self.root = Path(root).expanduser()
        self.engine = engine
        self.label = label
        self.legacy_layout = legacy_layout

    def _lock(self) -> FileLock:
        self.root.mkdir(parents=True, exist_ok=True)
        return FileLock(self.root / ".profiles.lock")

    def _audio_path(self, folder: Path, profile: dict) -> Path:
        if self.legacy_layout and "reference_audio_storage" not in profile:
            return folder / "reference.wav"
        if self.legacy_layout and profile.get("reference_audio_storage") != "sha256":
            raise ValueError("Unknown reference audio storage format")
        digest = profile.get("reference_audio_sha256", "")
        if not _DIGEST_RE.fullmatch(str(digest)):
            raise ValueError("Invalid reference audio digest")
        return folder / f"{digest}.wav"

    @staticmethod
    def validate_voice_id(voice_id: str) -> str:
        value = str(voice_id or "").strip()
        if not VOICE_ID_RE.fullmatch(value):
            raise ValueError("voice_id 只能包含字母、数字、_ 或 -，长度 1-64")
        return value

    def _dir(self, voice_id: str) -> Path:
        return self.root / self.validate_voice_id(voice_id)

    def load(self, voice_id: str) -> dict[str, Any] | None:
        path = self._dir(voice_id) / "profile.json"
        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except FileNotFoundError:
            return None
        audio = self._audio_path(path.parent, data)
        if not audio.is_file():
            return None
        # Old profiles need a stable edit token without a migration or a write on read.
        if "edit_version" not in data:
            data["edit_version"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        data["reference_audio_path"] = str(audio)
        return data

    def load_snapshot(self, voice_id: str, *, max_bytes: int) -> tuple[dict[str, Any], bytes] | None:
        """Read the metadata and bounded recording from the same committed revision."""
        with self._lock():
            profile = self.load(voice_id)
            if profile is None:
                return None
            try:
                with Path(profile["reference_audio_path"]).open("rb") as handle:
                    content = handle.read(max_bytes + 1)
            except OSError as exc:
                raise ReferenceAudioChanged from exc
            if len(content) > max_bytes or hashlib.sha256(content).hexdigest() != profile.get("reference_audio_sha256"):
                raise ReferenceAudioChanged
            return profile, content

    def list(self) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        profiles: list[dict[str, Any]] = []
        for item in sorted(self.root.iterdir()):
            if not item.is_dir():
                continue
            try:
                profile = self.load(item.name)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if profile:
                profile.pop("reference_audio_path", None)
                profiles.append(profile)
        return profiles

    def _prepare_save_locked(
        self, folder: Path, voice_id: str, *, create_only: bool, replace_version: str | None,
    ) -> dict[str, Any] | None:
        if create_only:
            if replace_version is not None:
                raise ValueError("新建音色时不能指定替换版本")
            if folder.exists():
                raise FileExistsError("此音色 ID 已存在，换一个 ID 即可")
            return None

        # A stale replacement must never recreate a deleted voice.
        previous = self.load(voice_id)
        if not replace_version or not previous or previous["edit_version"] != replace_version:
            raise FileExistsError("音色已更改或删除，请刷新列表后重新确认")
        return previous

    def save(self, *, voice_id: str, prompt_text: str, audio_bytes: bytes, name: str = "", filename: str = "reference.wav", description: str = "", tags: list[str] | None = None,
             create_only: bool = True, duration_seconds: float | None = None,
             replace_version: str | None = None) -> dict[str, Any]:
        voice_id = self.validate_voice_id(voice_id)
        prompt_text = str(prompt_text or "").strip()
        if not prompt_text:
            raise ValueError(f"保存 {self.label} 音色必须填写参考文本")
        if not audio_bytes:
            raise ValueError("参考音频不能为空")
        with self._lock():
            folder = self._dir(voice_id)
            previous = self._prepare_save_locked(folder, voice_id, create_only=create_only, replace_version=replace_version)
            if previous is not None:
                name = previous.get("name", voice_id)
                description = previous.get("description", "")
                tags = previous.get("tags", [])
            audio_digest = hashlib.sha256(audio_bytes).hexdigest()
            revision = hashlib.sha256((voice_id + "\n" + prompt_text + "\n" + audio_digest).encode("utf-8")).hexdigest()[:16]
            payload = {
                "voice_id": voice_id,
                "name": str(name or voice_id).strip() or voice_id,
                "engine": self.engine,
                "prompt_text": prompt_text,
                "original_filename": str(filename or "reference.wav"),
                "description": str(description or "").strip(),
                "tags": [str(item).strip() for item in (tags or []) if str(item).strip()][:20],
                "reference_audio_sha256": audio_digest,
                "revision": revision,
                "edit_version": secrets.token_hex(16),
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            if duration_seconds is not None:
                payload["duration_seconds"] = round(duration_seconds, 3)
            if self._needs_versioned_path(previous, audio_digest):
                payload["reference_audio_storage"] = "sha256"
            if create_only:
                self._publish_new_profile(folder, payload, audio_bytes)
            else:
                self._replace_profile(folder, payload, audio_bytes)
            return payload

    def _needs_versioned_path(self, previous: dict | None, digest: str) -> bool:
        # Unchanged ZipVoice audio remains readable by older versions. Only an
        # actual replacement needs migration; the old WAV is never overwritten.
        return self.legacy_layout and previous is not None and (
            previous.get("reference_audio_storage") == "sha256"
            or previous.get("reference_audio_sha256") != digest
        )

    def _publish_new_profile(self, folder: Path, payload: dict, audio_bytes: bytes) -> None:
        # An interrupted first save must not leave a folder blocking retry.
        self._clear_abandoned_creates()
        with tempfile.TemporaryDirectory(dir=self.root, prefix=_NEW_PROFILE_PREFIX) as stage:
            staged = Path(stage)
            self._commit_profile(staged, payload, audio_bytes)
            _sync_directory(staged)
            os.replace(staged, folder)
        with suppress(OSError):
            _sync_directory(self.root)

    def _replace_profile(self, folder: Path, payload: dict, audio_bytes: bytes) -> None:
        audio = self._commit_profile(folder, payload, audio_bytes)
        try:
            _sync_directory(folder)
        except OSError:
            # Keep the previous recording when durability is unconfirmed.
            return
        self._prune_old_audio(folder, audio)

    def _commit_profile(self, folder: Path, payload: dict, audio_bytes: bytes) -> Path:
        audio = self._audio_path(folder, payload)
        existed = audio.exists()
        try:
            if not existed:
                _atomic_write(audio, audio_bytes)
                _sync_directory(folder)
            elif not self._matches_digest(audio, payload["reference_audio_sha256"]):
                raise ReferenceAudioChanged("已保存的参考音频无法校验，请重新创建音色")
            _write_profile(folder / "profile.json", payload)
        except Exception:
            # Failed replacement must leave the previous revision usable.
            if not existed:
                with suppress(OSError):
                    audio.unlink(missing_ok=True)
            raise
        return audio

    def _clear_abandoned_creates(self) -> None:
        # All writers own the root lock, so no staging directory is active.
        for item in self.root.glob(f"{_NEW_PROFILE_PREFIX}*"):
            if item.is_dir() and not item.is_symlink():
                with suppress(OSError):
                    shutil.rmtree(item)

    @staticmethod
    def _matches_digest(path: Path, digest: str) -> bool:
        with path.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest() == digest

    def _prune_old_audio(self, folder: Path, current_audio: Path) -> None:
        with suppress(OSError):
            for previous in folder.glob("*.wav"):
                if previous != current_audio and (_DIGEST_RE.fullmatch(previous.stem) or
                        (self.legacy_layout and previous.name == "reference.wav")):
                    with suppress(OSError):
                        previous.unlink()
            for temporary in folder.glob(".profile-*.tmp"):
                with suppress(OSError):
                    temporary.unlink()

    def delete(self, voice_id: str) -> bool:
        with self._lock():
            folder = self._dir(voice_id)
            if not folder.exists():
                return False
            shutil.rmtree(folder)
            return True

    def update_metadata(self, voice_id: str, *, name: str | None = None, description: str | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        with self._lock():
            folder = self._dir(voice_id)
            path = folder / "profile.json"
            profile = self.load(voice_id)
            if not profile:
                raise FileNotFoundError(f"Voice profile not found: {voice_id}")
            profile.pop("reference_audio_path", None)
            if name is not None:
                profile["name"] = str(name or voice_id).strip() or voice_id
            if description is not None:
                profile["description"] = str(description or "").strip()
            if tags is not None:
                profile["tags"] = [str(item).strip() for item in tags if str(item).strip()][:20]
            # The synthesis revision only covers the audio and transcript, not metadata.
            profile["edit_version"] = secrets.token_hex(16)
            profile["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            _write_profile(path, profile)
            return profile

    def verify(self, voice_id: str | None = None) -> dict[str, Any]:
        targets = [self._dir(voice_id)] if voice_id else sorted(self.root.iterdir()) if self.root.exists() else []
        results: list[dict[str, Any]] = []
        for folder in targets:
            if not folder.is_dir() or folder.name.startswith(_NEW_PROFILE_PREFIX):
                continue
            item = {"voice_id": folder.name, "ready": False, "issues": []}
            try:
                profile = self.load(folder.name)
            except Exception as exc:
                profile = None
                item["issues"].append(f"profile.json unreadable: {exc}")
            if profile is None:
                item["issues"].append("profile or reference audio missing")
            else:
                audio_path = Path(profile["reference_audio_path"])
                try:
                    with audio_path.open("rb") as handle:
                        digest = hashlib.file_digest(handle, "sha256").hexdigest()
                    if digest != str(profile.get("reference_audio_sha256", "")):
                        item["issues"].append("reference_audio_sha256 mismatch")
                except OSError:
                    item["issues"].append("reference audio unavailable")
                if not str(profile.get("prompt_text", "")).strip():
                    item["issues"].append("prompt_text missing")
            item["ready"] = not item["issues"]
            results.append(item)
        return {"engine": self.engine, "root": str(self.root), "ready": all(item["ready"] for item in results), "profiles": results}
