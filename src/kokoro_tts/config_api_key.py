"""API key generation and persistence helpers."""

from __future__ import annotations

import logging
import os
import secrets
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from .config_ids import PLACEHOLDER_API_KEYS

try:
    import fcntl
except ImportError:  # pragma: no cover - Docker/fnOS runtime is POSIX.
    fcntl = None

logger = logging.getLogger(__name__)

AUTO_API_KEY_SENTINELS = {"auto", "generate", "generated", "random"}
_API_KEY_FILE_LOCK = threading.RLock()


class ApiKeyStoreError(RuntimeError):
    """A credential file was expected but cannot be safely used."""


def _key_path(config) -> Path:
    return Path(getattr(config, "api_key_file", "") or "/app/credentials/.angevoice-api-key").expanduser()


def _lock_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".lock")


def _path_present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _validate_secret(raw: str) -> str:
    key = raw.strip()
    if not key or not key.isprintable() or key.lower() in AUTO_API_KEY_SENTINELS | PLACEHOLDER_API_KEYS:
        raise ApiKeyStoreError("API credential storage is unavailable")
    return key


def _read_secret(path: Path) -> str | None:
    try:
        try:
            return _validate_secret(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            # A broken symlink/visible record is not a fresh, empty store.
            if _path_present(path):
                raise ApiKeyStoreError("API credential storage is unavailable") from None
            return None
    except (OSError, UnicodeError) as exc:
        raise ApiKeyStoreError("API credential storage is unavailable") from exc


def generate_api_key() -> str:
    """Generate a URL-safe API key suitable for Bearer auth."""
    return "av_" + secrets.token_urlsafe(32)


@contextmanager
def _credential_lock(path: Path):
    """Serialize rotations across threads and POSIX worker processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = _lock_path(path)
    with _API_KEY_FILE_LOCK:
        with lock_path.open("a+", encoding="utf-8") as lock_handle:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


def _write_secret_unlocked(path: Path, value: str) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(value + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temp_name, 0o600)
        except OSError:
            pass
        os.replace(temp_name, path)
        try:
            path.chmod(0o600)
        except OSError:
            pass
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def read_persisted_api_key(config) -> str | None:
    """Return None only for a genuinely uninitialized credential store."""
    path = _key_path(config)
    with _API_KEY_FILE_LOCK:
        try:
            key = _read_secret(path)
            if key is not None:
                # Runtime state belongs to the credential store, not the public config schema.
                config._api_key_file_required = True
                return key
            # A previous write leaves a lock file. It guards a cold restart
            # against falling back to the environment if only the key is lost.
            if getattr(config, "_api_key_file_required", False) or _path_present(_lock_path(path)):
                raise ApiKeyStoreError("API credential storage is unavailable")
            return None
        except (OSError, ApiKeyStoreError) as exc:
            config._api_key_file_required = True
            raise ApiKeyStoreError("API credential storage is unavailable") from exc


def effective_api_key(config) -> str:
    """Accept the durable value, or the startup value on a fresh manual setup."""
    key = read_persisted_api_key(config)
    if key is not None:
        return key
    if getattr(config, "api_key_auto_generated", False):
        raise ApiKeyStoreError("API credential storage is unavailable")
    return str(getattr(config, "api_key", "") or "")


def api_key_required(config) -> bool:
    try:
        return bool(effective_api_key(config))
    except ApiKeyStoreError:
        # An unavailable credential does not make a protected catalog public.
        return True


def persist_api_key(config, value: str) -> str:
    path = _key_path(config)
    key = _validate_secret(value)
    config.api_key_file = path
    with _credential_lock(path):
        _write_secret_unlocked(path, key)
        config._api_key_file_required = True
    return key


def rotate_api_key(config) -> str:
    """Generate and atomically persist a new key for all application workers."""
    with _API_KEY_FILE_LOCK:
        key = persist_api_key(config, generate_api_key())
        config.api_key = key
        config.api_key_auto_generated = True
        return key


def load_or_generate_api_key(config) -> str:
    """Load, or initialize a fresh persistent store; never replace a damaged one."""
    key_file = _key_path(config)
    config.api_key_file = key_file
    legacy_file = Path(getattr(config, "output_dir", "/app/outputs")) / ".angevoice-api-key"
    try:
        existing = read_persisted_api_key(config)
        if existing is not None:
            return existing
        with _credential_lock(key_file):
            # Another process may have initialized the store while we waited.
            existing = _read_secret(key_file)
            if existing is not None:
                return existing
            legacy = _read_secret(legacy_file) if legacy_file != key_file else None
            key = legacy or generate_api_key()
            _write_secret_unlocked(key_file, key)
            config._api_key_file_required = True
        logger.info("AngeVoice API key persisted; use the Security page to manage it")
        return key
    except (OSError, ApiKeyStoreError):
        config._api_key_file_required = True
        logger.warning("API credential storage is unavailable; restore it or rotate the key in the admin console")
        return ""
