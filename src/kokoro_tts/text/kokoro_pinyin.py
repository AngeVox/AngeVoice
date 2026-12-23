"""Kokoro Mandarin phoneme generation and its 510-symbol window."""

from .protection import PINYIN_TAG_RE

_MAX_PHONEMES = 510
_PHONE_PAUSES = frozenset(",.!?;:，。！？；：、…—")
_PHONE_BREAKS = frozenset(" /12345")


def pinyin_to_kokoro_phones(syllable: str) -> str:
    from misaki.zh_frontend import ZH_MAP
    from pypinyin.contrib.tone_convert import to_finals_tone3, to_initials

    tone = syllable[-1]
    initial = to_initials(syllable, strict=True)
    final = to_finals_tone3(syllable, strict=True, neutral_tone_with_five=True)
    if final and final[-1] == tone:
        final = final[:-1]
    elif syllable[:-1] in {"m", "n"}:
        initial, final = "", syllable[:-1]
    else:
        raise ValueError(f"无效的拼音标记 <{syllable}>。请使用带声调数字的拼音，如 <chang2>。")

    # Match the Mandarin frontend's treatment of zi/ci/si and zhi/chi/shi/ri.
    if final == "i":
        if initial in {"z", "c", "s"}:
            final = "ii"
        elif initial in {"zh", "ch", "sh", "r"}:
            final = "iii"
    try:
        return (ZH_MAP[initial] if initial else "") + ZH_MAP[final] + ZH_MAP[tone]
    except KeyError as exc:
        raise ValueError(f"无效的拼音标记 <{syllable}>。请使用带声调数字的拼音，如 <chang2>。") from exc


def synthesize_annotated_text(pipeline, text: str, *, voice: str, speed):
    parts = []
    cursor = 0
    for match in PINYIN_TAG_RE.finditer(text):
        parts.append(_context_phones(pipeline, text[cursor:match.start()]))
        parts.append(pinyin_to_kokoro_phones(match[0][1:-1]))
        cursor = match.end()
    parts.append(_context_phones(pipeline, text[cursor:]))
    yield from _synthesize_phones(pipeline, "".join(parts).strip(), voice=voice, speed=speed)


def synthesize_plain_text(pipeline, text: str, *, voice: str, speed):
    if not callable(getattr(pipeline, "g2p", None)) or not callable(getattr(pipeline, "generate_from_tokens", None)):
        # A pipeline without the phoneme interface must still be fully consumed.
        yield from pipeline(text, voice=voice, speed=speed)
        return
    phones, _ = pipeline.g2p(text.strip())
    # Match the Mandarin text path for an ordinary segment: pass the original
    # phoneme string, including its whitespace, to the shared upstream infer.
    yield from _synthesize_phones(pipeline, phones, voice=voice, speed=speed)


def _synthesize_phones(pipeline, phones: str, *, voice: str, speed):
    # The text pipeline can silently truncate phonemes even when the source
    # sentence is under its character limit. Use the checked raw-phone API.
    while len(phones) > _MAX_PHONEMES:
        end = next(
            (index for breaks in (_PHONE_PAUSES, _PHONE_BREAKS)
             for index in range(_MAX_PHONEMES, _MAX_PHONEMES // 2, -1)
             if phones[index - 1] in breaks),
            _MAX_PHONEMES,
        )
        yield from pipeline.generate_from_tokens(phones[:end], voice=voice, speed=speed)
        phones = phones[end:]
    if phones:
        yield from pipeline.generate_from_tokens(phones, voice=voice, speed=speed)


def _context_phones(pipeline, text: str) -> str:
    if not text.strip():
        return " " if text else ""
    left = " " if text[0].isspace() else ""
    right = " " if text[-1].isspace() else ""
    return left + pipeline.g2p(text.strip())[0] + right
