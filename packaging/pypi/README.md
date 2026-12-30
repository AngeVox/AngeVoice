# AngeVoice · Python 3.12

AngeVoice is a self-hosted text-to-speech service with a browser studio and an HTTP API.
**For an ordinary NAS setup, use the [Docker or fnOS instructions](https://github.com/angevox/AngeVoice#readme).**
Those packages include runtime components that a Python wheel does not.

## Python distribution

The Python package 2.7.3.post2 corresponds to [AngeVoice v2.7.3-r1](https://github.com/AngeVox/AngeVoice/releases/tag/v2.7.3-r1). Synthesis logs now show when audio starts, progress on longer requests and total processing time. Repeated CUDA architecture notices appear only once.

Use a fresh CPython 3.12 virtual environment.

```sh
python -m pip install "angevoice==2.7.3.post2"
export ANGEVOICE_MODELS_ROOT="$HOME/.angevoice/models"
angevoice serve --host 127.0.0.1 --port 8100
```

Set the model folder before starting in each new terminal. This lets a regular user download models into their home directory. In Windows PowerShell, replace the `export` line with `$env:ANGEVOICE_MODELS_ROOT = "$HOME/.angevoice/models"`.

Open `http://127.0.0.1:8100` on the same computer and try Kokoro. Download or
supply the model weights and voice files separately. If your network uses a SOCKS proxy,
install its HTTP client support with `python -m pip install "httpx[socks]"` before downloading.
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
- The Python `zipvoice` extra uses upstream Vocos. Vocos 0.1.0 also installs
  [EnCodec 0.1.1](https://pypi.org/project/encodec/0.1.1/), whose PyPI source
  archive specifies CC BY-NC 4.0. Check those terms before commercial use or
  redistribution. The Docker build uses only the Mel path and omits EnCodec.
- CosyVoice 3 and Ming-Omni require matching audio.cpp libraries and GGUF weights.
  Ming-Omni also needs the matching `ming_omni_tts.json`.
  The wheel does not supply them, system media libraries or GPU drivers. Prefer the
  corresponding Docker image if you want a ready-made runtime.
