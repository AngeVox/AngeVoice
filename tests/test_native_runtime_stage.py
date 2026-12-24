"""Native bundle contract; fixture headers exercise packaging, not synthesis."""
import hashlib
import json
from pathlib import Path
import struct

import pytest


@pytest.fixture
def native(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import stage_native_runtime as runtime

    spec = tmp_path / runtime.SPEC
    spec.parent.mkdir()
    spec.write_bytes(b"{}")
    monkeypatch.setitem(runtime.PINS, runtime.SPEC, runtime.digest(spec))
    return runtime


def bundle(native, root, variant="cpu-amd64", machine=62):
    hashes = {}
    for model in native.MODELS:
        path = root / variant / model / native.LIB
        path.parent.mkdir(parents=True)
        header = struct.pack("<16sHH44x", b"\x7fELF\x02\x01\x01", 3, machine)
        path.write_bytes(header + model.encode())
        hashes[model] = native.digest(path)
    data = {"schema": 1, "sources": native.PINS, "variants": {variant: hashes}}
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(data))
    return native.digest(manifest)


@pytest.mark.parametrize(("profile", "arch", "cuda", "variant", "machine"), [
    ("cpu", "amd64", None, "cpu-amd64", 62),
    ("cpu", "arm64", None, "cpu-arm64", 183),
    ("gpu", "amd64", "cu126", "cu126-amd64", 62),
    ("legacy-gpu", "amd64", "cu118", "cu118-amd64", 62),
])
def test_stage_only_pinned_runtime_files(native, tmp_path, profile, arch, cuda, variant, machine):
    pin = bundle(native, tmp_path, variant, machine)
    (tmp_path / variant / "cosyvoice3" / "model.gguf").write_bytes(b"not for the image")
    dest = tmp_path / "image"
    native.stage(tmp_path, dest, pin, profile, arch, cuda)
    assert {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()} == {
        "cosyvoice3/libaudiocpp.so", "ming-omni/libaudiocpp.so", native.SPEC, "provenance.json",
    }
    assert json.loads((dest / "provenance.json").read_text())["variant"] == variant
    assert (dest / "ming-omni" / native.LIB).read_bytes().endswith(b"ming-omni")


def test_no_profile_fallback_or_implicit_manifest_pin(native, tmp_path):
    pin = bundle(native, tmp_path)
    for profile, arch, cuda in (("gpu", "amd64", None), ("gpu", "amd64", "cu126"),
                                ("cpu", "arm64", None), ("legacy-gpu", "arm64", None),
                                ("legacy-gpu", "amd64", "cu129")):
        with pytest.raises(ValueError):
            native.stage(tmp_path, tmp_path / "out", pin, profile, arch, cuda)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        native.stage(tmp_path, tmp_path / "out", "0" * 64, "cpu", "amd64")


def test_rejects_wrong_arch_and_tampering_without_partial_output(native, tmp_path):
    dest = tmp_path / "out"
    pin = bundle(native, tmp_path, machine=183)
    with pytest.raises(ValueError, match="amd64 ELF64"):
        native.stage(tmp_path, dest, pin, "cpu", "amd64")
    assert not dest.exists()
    root = tmp_path / "amd64"
    (root / "model_specs").mkdir(parents=True)
    (root / native.SPEC).write_bytes(b"{}")
    pin = bundle(native, root)
    for name in ("cpu-amd64/ming-omni/libaudiocpp.so", native.SPEC):
        path = root / name
        original = path.read_bytes()
        path.write_bytes(b"tampered")
        with pytest.raises(ValueError, match="SHA-256"):
            native.stage(root, dest, pin, "cpu", "amd64")
        assert not dest.exists()
        path.write_bytes(original)


def test_producer_requires_patched_checkout_and_two_distinct_builds(native, tmp_path, monkeypatch):
    patch = tmp_path / "audio.cpp.patch"
    patch.write_bytes(b"expected patch")
    monkeypatch.setitem(native.PINS, patch.name, native.digest(patch))
    cosy = tmp_path / "cosy"
    monkeypatch.setattr(native.subprocess, "check_output", lambda argv, **kw: (
        native.PINS["cosyvoice3" if argv[2] == str(cosy) else "ming-omni"]
        if "rev-parse" in argv else b""
    ))
    with pytest.raises(ValueError, match="patched source changes for cosyvoice3"):
        native.check_sources(cosy, tmp_path, patch)
    # Model the expected first checkout and keep testing the original Ming patch check.
    monkeypatch.setitem(native.PINS, "cosyvoice3.diff", hashlib.sha256(b"").hexdigest())
    with pytest.raises(ValueError, match="source changes for ming-omni"):
        native.check_sources(cosy, tmp_path, patch)
    bundle(native, tmp_path)
    first, second = (tmp_path / "cpu-amd64" / m / native.LIB for m in native.MODELS)
    second.write_bytes(first.read_bytes())
    monkeypatch.setattr(native, "check_build", lambda *args: None)
    with pytest.raises(ValueError, match="Separate"):
        native.verify_variant(tmp_path, "cpu-amd64")


def test_cuda_producer_refuses_unverified_candidate(native, tmp_path, monkeypatch):
    bundle(native, tmp_path, variant="cu126-amd64")
    monkeypatch.setattr(native, "check_build", lambda *args: None)
    with pytest.raises(ValueError, match="Missing or linked bundle file"):
        native.verify_variant(tmp_path, "cu126-amd64")


@pytest.mark.parametrize("profile,cuda", [
    ("legacy-gpu", None), ("gpu", "cu118"), ("legacy-gpu", "cu126"), ("cpu", "cu118"),
])
def test_stage_rejects_cross_toolkit_even_if_present(native, tmp_path, profile, cuda):
    pin = bundle(native, tmp_path, variant=f"{cuda or 'cpu'}-amd64")
    with pytest.raises(ValueError, match="Wrong CUDA profile"):
        native.stage(tmp_path, tmp_path / "image", pin, profile, "amd64", cuda)


@pytest.mark.parametrize("backend", ["cu118", "cu126"])
def test_native_elf_must_match_one_toolkit(native, tmp_path, monkeypatch, backend):
    lib = tmp_path / native.LIB
    lib.write_bytes(b"cosyvoice3\0")
    symbols = "FUNC GLOBAL DEFAULT 1 audiocpp_abi_version\nFUNC GLOBAL DEFAULT 2 audiocpp_session_run\n"
    deps = set(native.CUDA_DEPS[backend])
    monkeypatch.setattr(native.subprocess, "check_output", lambda *a, **kw:
                        symbols + "".join(f"NEEDED [{name}]\n" for name in deps))
    with pytest.raises(ValueError, match="Missing audio.cpp C API"):
        native.check_build(lib, "cosyvoice3", backend)
    symbols += "FUNC GLOBAL DEFAULT 3 audiocpp_angevoice_session_run_v1\n"
    native.check_build(lib, "cosyvoice3", backend)
    deps.add("libcudart.so.12" if backend == "cu118" else "libcudart.so.11.0")
    with pytest.raises(ValueError, match="Unexpected native dependencies"):
        native.check_build(lib, "cosyvoice3", backend)


def test_optional_avx2_pair_is_pinned_and_never_partially_staged(native, tmp_path, monkeypatch):
    root = tmp_path / "cpu-amd64"
    bundle(native, tmp_path)
    manifest = tmp_path / "manifest.json"
    data = json.loads(manifest.read_bytes())
    monkeypatch.setattr(native, "check_build", lambda *args: None)  # fixture ELF headers only
    for model in native.MODELS:
        fast = root / model / "libaudiocpp-avx2.so"
        fast.write_bytes((root / model / native.LIB).read_bytes() + b"avx2")
        if model == "cosyvoice3":
            with pytest.raises(ValueError, match="Missing or linked"):
                native.verify_variant(tmp_path, "cpu-amd64")
    hashes = native.verify_variant(tmp_path, "cpu-amd64")
    data["variants"]["cpu-amd64"] = hashes
    manifest.write_text(json.dumps(data))
    pin = native.digest(manifest)
    dest = tmp_path / "image"
    native.stage(tmp_path, dest, pin, "cpu", "amd64")
    files = json.loads((dest / "provenance.json").read_bytes())["files"]
    for model in native.MODELS:
        name = f"{model}/libaudiocpp-avx2.so"
        assert files[name] == hashes[model + "-avx2"] == native.digest(dest / name)
    fast.write_bytes(b"modified")
    with pytest.raises(ValueError, match="SHA-256"):
        native.stage(tmp_path, tmp_path / "broken", pin, "cpu", "amd64")
    assert not (tmp_path / "broken").exists()
    hashes.pop("ming-omni-avx2")
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Separate"):
        native.stage(tmp_path, tmp_path / "partial", native.digest(manifest), "cpu", "amd64")


def test_rejects_ming_binary_with_only_progress_symbol(native, tmp_path, monkeypatch):
    lib = tmp_path / native.LIB
    lib.write_bytes(b"ming_omni_tts\0")
    info = "".join(f"FUNC GLOBAL DEFAULT 1 audiocpp_{symbol}\n" for symbol in
                   ("abi_version", "session_run", "angevoice_session_run_v1"))
    info += "NEEDED [libc.so.6]\n"
    monkeypatch.setattr(native.subprocess, "check_output", lambda *a, **kw: info)
    with pytest.raises(ValueError, match="Missing Ming scene C API"):
        native.check_build(lib, "ming-omni", "cpu")
    info += "FUNC GLOBAL DEFAULT 1 audiocpp_angevoice_ming_scene_speaker_only_v1\n"
    with pytest.raises(ValueError, match="Missing Ming sound sampler"):
        native.check_build(lib, "ming-omni", "cpu")
    info += "FUNC GLOBAL DEFAULT 1 audiocpp_angevoice_ming_sound_sampling_v1\n"
    with pytest.raises(ValueError, match="Missing Ming music budget"):
        native.check_build(lib, "ming-omni", "cpu")
    info += "FUNC GLOBAL DEFAULT 1 audiocpp_angevoice_ming_music_budget_v1\n"
    with pytest.raises(ValueError, match="Missing Ming progress units API"):
        native.check_build(lib, "ming-omni", "cpu")
    info += "FUNC GLOBAL DEFAULT 1 audiocpp_angevoice_session_run_v2\n"
    native.check_build(lib, "ming-omni", "cpu")
