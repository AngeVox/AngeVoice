"""Attach fixed phrase readings at the ZipVoice tokenizer entrance."""

from __future__ import annotations

from ..text.polyphone import apply_contextual_readings


def create_tokenizer(base_tokenizer, *, token_file):
    class PhraseTokenizer(base_tokenizer):
        def preprocess_text(self, text: str) -> str:
            return apply_contextual_readings(super().preprocess_text(text), model="zipvoice")

    return PhraseTokenizer(token_file=token_file)
