"""Prompt controls for standalone Ming audio, separate from narration and scene captions."""

SOUND_ENGLISH = "omni_sound_english"
MUSIC_FIELDS = (
    ("omni_music_genre", "Genre", "曲风"),
    ("omni_music_mood", "Mood", "氛围"),
    ("omni_music_instrument", "Instrument", "乐器"),
    ("omni_music_theme", "Theme", "主题"),
)
MUSIC_DURATION = "omni_music_duration_seconds"
DEFAULT_MUSIC_SECONDS = 30
# Ming-Omni 0.5B: four DiT frames x four codec hops of 882 samples at 44.1 kHz.
_MUSIC_PATCH_MS = 320
MUSIC_KEYS = frozenset(key for key, _, _ in MUSIC_FIELDS) | {MUSIC_DURATION}


ASSET_KEYS = MUSIC_KEYS | {SOUND_ENGLISH}


def asset_controls(mode, values):
    """Select only explicitly supplied controls; do not guess a language or translate."""
    options = {k: v for k, v in values.items() if k in ASSET_KEYS and v != ""}
    for key, value in options.items():
        expected_mode = "sound" if key == SOUND_ENGLISH else "music"
        if mode != expected_mode:
            raise ValueError(f"{key} 仅适用于 {expected_mode} 模式")
        if key != MUSIC_DURATION and any(ch in "<>" or ord(ch) < 32 for ch in value):
            raise ValueError("音效或音乐描述不能包含控制字符或尖括号")
    return options


def music_seconds(options):
    return int(options.get(MUSIC_DURATION, DEFAULT_MUSIC_SECONDS))


def music_patch_budget(options):
    return (music_seconds(options) * 1000 + _MUSIC_PATCH_MS - 1) // _MUSIC_PATCH_MS


def render_asset_prompt(text, mode, options):
    """Keep the one-text recipe byte-for-byte; opt-in music uses the official field order."""
    if mode == "sound":
        return options.get(SOUND_ENGLISH, text)
    if not options:
        return (f"Genre: {text}. Mood: Follow the description. Instrument: Follow the description. "
                f"Theme: Instrumental only. Duration: {DEFAULT_MUSIC_SECONDS}s.")
    fields = [(label, options.get(key, text if label == "Genre" else ""))
              for key, label, _ in MUSIC_FIELDS]
    fields.append(("Duration", f"{music_seconds(options)}s"))
    return " " + " ".join(
        f"{label}: {value}" + ("." if value and not value.endswith((".", "。", "!", "！", "?", "？")) else "")
        for label, value in fields
    )
