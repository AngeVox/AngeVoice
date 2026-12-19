"""Check Ming clone reproducibility on a provisioned runtime, bypassing the HTTP cache."""
import argparse
from pathlib import Path

import numpy as np

from kokoro_tts.config import TTSConfig
from kokoro_tts.engines.adapters.ming_omni import _Worker
from kokoro_tts.engines.ming_omni_assets import MingOmniSettings


def check(worker, audio, transcript):
    def render(seed, *, scene=False):
        samples = worker.synthesize_array(
            text="大家好，欢迎回来。", style="", seed=seed,
            mode="speech_sound" if scene else "speech",
            reference=audio, transcript=transcript, background="Birds chirping" if scene else "",
        )
        if not np.isfinite(samples).all() or not np.any(samples):
            raise ValueError("Invalid Ming audio")
        return samples.copy()

    def compare(expected, actual, stage):
        if not np.array_equal(expected, actual):
            raise RuntimeError(f"Clone output changed after {stage}")

    first = render(42)
    compare(first, render(42), "reference cache hit")
    other = render(1234)
    if np.array_equal(first, other):
        raise RuntimeError("Changing the seed had no effect")
    worker.model.get_session(task="tts", provider=worker.settings.provider, threads=worker.threads)
    compare(other, render(1234), "session recreation")
    render(42, scene=True)
    compare(first, render(42), "speaker-only scene")
    print(f"Clone cache checks passed on {worker.session.actual_provider}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Short test WAV")
    parser.add_argument("transcript", type=Path, help="Matching UTF-8 transcript file")
    args = parser.parse_args()
    worker = _Worker(MingOmniSettings.from_env(), TTSConfig())
    worker.load_reference()
    try:
        check(worker, args.reference.read_bytes(), args.transcript.read_text(encoding="utf-8-sig").strip())
    finally:
        worker.unload()
