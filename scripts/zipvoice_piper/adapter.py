# SPDX-License-Identifier: GPL-3.0-or-later
"""Only ZipVoice's phonemize_espeak API. Not the general-purpose Piper package."""
from pathlib import Path

from ._zipvoice import phonemize

_DATA = Path(__file__).resolve().parent / "espeak-ng-data"


def phonemize_espeak(text, voice, data_path=None):
    return phonemize(text, voice, str(_DATA if data_path is None else data_path))
