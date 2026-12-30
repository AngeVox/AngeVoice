"""Validate fnOS administrator credentials, then run the official image entry point."""
import os
from pathlib import Path
import secrets
import sys
from types import SimpleNamespace

import tempfile


def enter_package_account():
    """Use the owner of fnOS-managed bind mounts before importing the service."""
    mounts = [Path("/app") / name for name in
              ("credentials", "config", "models", "prompts", "outputs", "logs")]
    owner = mounts[0].stat()
    uid, gid = owner.st_uid, owner.st_gid
    if not uid or not gid or any(d.is_symlink() or not d.is_dir() or
                                 d.stat().st_uid != uid for d in mounts):
        raise SystemExit("Check ownership of the six AngeVoice data directories in fnOS.")
    if os.getuid() == 0:
        groups = {dev.stat().st_gid for dev in Path("/dev").glob("nvidia*")
                  if dev.is_char_device() and not dev.is_symlink()}
        os.setgroups(sorted(groups - {0}))
        os.setgid(gid)
        os.setuid(uid)
    if os.getuid() != uid or os.getgid() != gid or any(
            not os.access(d, os.R_OK | os.W_OK | os.X_OK) for d in mounts):
        raise SystemExit("The fnOS package user needs writable AngeVoice data directories.")
    os.umask(0o077)
    os.environ["HOME"] = tempfile.mkdtemp(prefix="angevoice-", dir="/tmp")


def main():
    enter_package_account()
    from kokoro_tts.admin_credentials import AdminCredentialStore

    path = Path("/app/credentials/admin-credentials.json")
    if path.is_symlink() or path.parent.is_symlink():
        raise SystemExit("Refusing a symlinked administrator credential file or directory.")
    if path.exists() and not path.is_file():
        raise SystemExit("Administrator credential path is not a regular file.")
    state = AdminCredentialStore(SimpleNamespace(admin_credentials_file=path)).status()["state"]
    if state == "unavailable":
        raise SystemExit("Cannot read saved administrator credentials. Check the original data and permissions.")
    if state == "configured":
        # Persisted credentials are authoritative. Never leave a known fallback
        # behind, even if the credential file is later unmounted or removed.
        os.environ["ANGEVOICE_ADMIN_PASSWORD"] = secrets.token_urlsafe(48)
    elif not os.environ.get("ANGEVOICE_ADMIN_PASSWORD"):
        raise SystemExit("No saved administrator credentials. Enter the original installation password.")
    os.execv("/entrypoint.sh", ["/entrypoint.sh", *sys.argv[1:]])


if __name__ == "__main__":
    main()
