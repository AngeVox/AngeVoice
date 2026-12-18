# ZipVoice private phoneme adapter (Linux images, unofficial)

2026-12-16: AngeVoice built only the eSpeak phonemization interface used by ZipVoice.
This is not a general-purpose Piper wheel or an upstream release. This adapter
ships no Tashkeel model, ONNX headers or ONNX library.
The separate ONNX runtime used to run speech models is outside this adapter.

* Piper source subset: easyaspi314/piper-phonemize-fix, MIT (Michael Hansen),
  including uni-algo (Public Domain/MIT notice). The build replaces one unused
  ONNX header with a standard C++ header; phonemization logic is unchanged.
* eSpeak NG (rhasspy fork), its compiled dictionaries, and this adapter:
  GPL-3.0-or-later. A private SONAME avoids the Kokoro library's name.
  See COPYING, COPYING.UCD, COPYING.BSD2 and COPYING.APACHE for applicable terms.
* pybind11 headers: BSD-style license; Sonic: Apache-2.0 build input only,
  disabled at link time. See the individual notices in this directory.

Matching source, data inputs and build scripts are in the adjacent
`source.tar.gz`, including all URLs, revisions and input hashes in `prepare.py`.
Keep that archive, notices and SHA256SUMS with the binaries. Rebuild offline
as a normal user in an empty Bookworm directory with CPython 3.12 headers,
gcc-12, g++-12, CMake 3.25+, Ninja, GNU tar and gzip:

```sh
mkdir source
tar -xzf /opt/angevoice/zipvoice-piper/source.tar.gz -C source
bash source/build.sh
(cd out && sha256sum -c SHA256SUMS)
```

The output includes the module and data. Use `python3 source/install.py install out`
in a fresh, writable CPython 3.12 environment; do not move the output directory
after installation. This creates a package link, not a package-index upload.
