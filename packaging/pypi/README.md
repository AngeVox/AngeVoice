# AngeVoice · Python 3.12

AngeVoice is a self-hosted text-to-speech service with a browser studio and an HTTP API.
**For an ordinary NAS setup, use the [Docker or fnOS instructions](https://github.com/angevox/AngeVoice#readme).**
Those packages include runtime components that a Python wheel does not.

## Python distribution

This is a build profile, not a PyPI release. Use a fresh CPython 3.12 environment. Install the wheel or source distribution with its
dependencies, not with `--no-deps`. Run `angevoice --version`, then `angevoice serve --help`.
Weights and voice assets are downloaded or supplied separately. Running the command
line alone does not verify synthesis.
For offline English or mixed-language Kokoro input, prepare the English language model
once while online: `python -m spacy download en_core_web_sm`. On Linux x86-64,
the default PyPI PyTorch dependency can download several GB of CUDA libraries
even on a CPU host. For a NAS or a limited connection, prefer the CPU Docker image.

- The base package targets Kokoro. Unlike the Git/Docker profile described in the repository
  notices, this build uses the PyPI releases of Kokoro 0.9.4 and Misaki 0.9.4 with Chinese support.
- The `tn`, `moss` and `zipvoice` extras install Python dependencies. For MOSS and ZipVoice
  supply the corresponding upstream runtime trees separately (`MOSS_TTS_NANO_PATH` and
  `ZIPVOICE_REPO_PATH`). The ZipVoice license file is included, but not its inference source.
- The ZipVoice extra depends on the independent
  [piper-phonemize-fix 1.2.2](https://pypi.org/project/piper-phonemize-fix/1.2.2/)
  rather than Git/Docker's Piper 1.3.0 wheels. Do not install both in one environment:
  they provide the same `piper_phonemize` module. Wheel availability varies by platform.
- CosyVoice 3 and Ming-Omni require matching audio.cpp libraries and GGUF weights.
  Ming-Omni also needs the matching `ming_omni_tts.json`.
  The wheel does not supply them, system media libraries or GPU drivers. Prefer the
  corresponding Docker image if you want a ready-made runtime.

## Maintaining this profile

From the source checkout, use a clean output directory and run:

```sh
python -m pip install build twine tomli-w
python scripts/build_pypi_dist.py --outdir dist
python -m twine check --strict dist/*
python scripts/check_pypi_dist.py dist
```

The builder stages a disposable copy; the normal Git/Docker manifest is not rewritten.
Check both the base install and the optional dependencies on Linux and Windows before
publishing. See the [manual verification workflow](https://github.com/angevox/AngeVoice/blob/main/.github/workflows/pypi.yml).
