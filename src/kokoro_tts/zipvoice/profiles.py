"""Compatibility wrapper for existing ZipVoice voice profiles."""

from pathlib import Path

from ..reference_profiles import ReferenceVoiceProfileStore, VOICE_ID_RE


class ZipVoiceProfileStore(ReferenceVoiceProfileStore):
    def __init__(self, cfg):
        root = Path(getattr(cfg, "zipvoice_profiles_dir", "/app/prompts/zipvoice"))
        super().__init__(root, engine="zipvoice", label="ZipVoice", legacy_layout=True)


__all__ = ["ZipVoiceProfileStore", "VOICE_ID_RE"]
