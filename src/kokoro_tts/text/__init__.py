"""Lightweight AngeVoice text frontend facade."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .frontend import normalize_for_model

__all__ = ["normalize_for_model"]


def __getattr__(name: str):
    if name == "normalize_for_model":
        # The frontend imports Chinese rules, which can load text.polyphone directly.
        from .frontend import normalize_for_model

        return normalize_for_model
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
