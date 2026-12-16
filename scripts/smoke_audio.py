"""PCM measurements shared by the corpus runner and Kokoro CI."""

from array import array
import sys
from statistics import pstdev


# Only calibrated for the fixed short/long Chinese probes.
DURATIONS = {"short": (1.2, 8), "long": (5, 25)}
MIN_LONG_RATIO = 1.8


class SignalError(ValueError):
    """A fixed probe returned audio outside its acceptance range."""


def check_signal(pcm, rate, channels, width, *, min_seconds, max_seconds):
    if (rate, channels, width) != (24000, 1, 2):
        raise SignalError("expected mono PCM16 at 24 kHz")
    seconds = len(pcm) / (width * rate)
    if not min_seconds <= seconds <= max_seconds:
        raise SignalError(f"unexpected duration {seconds:.2f}s")
    metrics, = measure_signal(pcm, rate, channels, width)
    flags = signal_flags([metrics])
    if flags:
        raise SignalError(f"{', '.join(flags)}: {metrics}")
    return {"seconds": round(seconds, 3), **metrics}


def signal_flags(channels):
    flags = []
    if any(ch["active_ratio"] < 0.25 for ch in channels):
        flags.append("low_activity")
    if any(ch["longest_silence_s"] > 1.5 for ch in channels):
        flags.append("long_silence")
    if any(ch["clip_ratio"] > 0.01 for ch in channels):
        flags.append("clipping")
    return flags


def measure_signal(pcm, rate, channels, width):
    if width != 2 or rate < 50 or channels < 1 or len(pcm) % (channels * width):
        raise SignalError("expected complete PCM16 frames")
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return [_channel(samples[i::channels], rate) for i in range(channels)]


def _channel(samples, rate):
    if len(samples) < rate // 50:
        raise SignalError("audio shorter than one analysis window")
    clipped = sum(abs(x) >= 32760 for x in samples) / len(samples)
    # Subtract the DC component within each 20 ms window.
    window = rate // 50
    frames = len(samples) // window
    active = silent = longest = 0
    for start in range(0, frames * window, window):
        if pstdev(samples[start:start + window]) >= 104:  # about -50 dBFS
            active += 1
            silent = 0
        else:
            silent += 1
            longest = max(longest, silent)
    return {"active_ratio": active / frames, "longest_silence_s": longest / 50,
            "tail_silence_s": silent / 50, "clip_ratio": clipped}
