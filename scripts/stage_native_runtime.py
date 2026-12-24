"""Pin a trusted audio.cpp bundle, or stage one pinned variant into a Docker image.

Run --write-manifest on the build host only. Review and pin the printed digest
outside the bundle; never derive the expected digest inside the consuming build.
Integrity checks do not replace ABI, CPU portability or target-device audio tests.
"""
import argparse
import hashlib
import json
import mmap
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

SPEC = "model_specs/ming_omni_tts.json"
PINS = {
    "cosyvoice3-v1.patch": "d4919d497635fce6099667cfe25fb6ae3a1bec81dc82260647b06fa6e489aa76",
    "cosyvoice3.diff": "6be02ff138af90b679020dd295a8e9a258da4a4eb7925966d96131df2e078653",
    "ming-omni-v1.patch": "7e11f8209dbfa1fbda05863a50df2837833732d12688d52245b976aa199a50d1",
    "ming-render-units-v2.patch": "a216e8fc990778eb9fadb11e6ed7daff57184f6794c61d19e13692fa59ee79d1",
    "ming-omni.diff": "89b4b9864bafccd60255d9aba834afebdfaed10f6b1da907a2b02d8058bbff99",
    "cosyvoice3": "12fdf0fc1ddaf6960a3b31b05ea1d53fca610b36",
    "ming-omni": "2b19fdec9a1507610fa423ecc88bb49a52a1a07d",
    "audio.cpp.patch": "1a952fc2b36d364b11c4ec654c7f11f149fd75d73f90628163c18384b1e72ff9",
    "ming-scene-v1.patch": "592fe08cd15ecb382fa16a6e747835c379cd946720da7aadc26afaa95441c809",
    "ming-sound-v1.patch": "5ee405ef2da5f777baf311970fbadeb5ee532a8420379f2287395a59d8b9a42e",
    "ming-music-v1.patch": "c5f8ff3db2b08e47be4d9a3f580fb34893d2bd97c0afc6309e570661207218ce",
    "ming-upstream-spec": "f80da8e47772faa90e503958f7e83eb1a1454b68c524fc12535d7e2bb3fe0265",
    SPEC: "47dfb8b341ecb48fc72bd7782cdaf078411108266b82113a24089e6bcc8b528d",
}
MODELS = {"cosyvoice3": b"cosyvoice3", "ming-omni": b"ming_omni_tts"}
MACHINES = {"amd64": 62, "arm64": 183}
CUDA_PROFILES = {"gpu": "cu126", "legacy-gpu": "cu118"}
CUDA = tuple(CUDA_PROFILES.values())
CUDA_DEPS = {
    "cu118": {"libcuda.so.1", "libcudart.so.11.0", "libcublas.so.11", "libcufft.so.10"},
    "cu126": {"libcuda.so.1", "libcudart.so.12", "libcublas.so.12", "libcufft.so.11"},
}
LIB = "libaudiocpp.so"
AVX2_LIB = "libaudiocpp-avx2.so"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular(root, name):
    path = root / name
    require(path.is_file() and path.resolve() == root.resolve() / name,
            f"Missing or linked bundle file: {name}")
    return path


def check_elf(path, arch):
    with path.open("rb") as stream:
        header = stream.read(64)
    require(len(header) == 64 and header[:7] == b"\x7fELF\x02\x01\x01"
            and int.from_bytes(header[16:18], "little") == 3
            and int.from_bytes(header[18:20], "little") == MACHINES[arch],
            f"Expected {arch} ELF64 shared object: {path}")


def check_sources(cosy, ming, patch):
    require(digest(patch) == PINS["audio.cpp.patch"], "Unexpected Ming patch")
    require(digest(ming / SPEC) == PINS[SPEC], "Unexpected Ming source spec")
    for model, path in (("cosyvoice3", cosy), ("ming-omni", ming)):
        git = ["git", "-C", str(path)]
        head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        require(head == PINS[model], f"Wrong audio.cpp revision for {model}")
        diff = [*git, "-c", "diff.suppressBlankEmpty=false", "diff", "--no-ext-diff", "--no-textconv",
                "--no-color", "--abbrev=7", "--src-prefix=a/", "--dst-prefix=b/"]
        original = subprocess.check_output([*diff, "--cached", "HEAD", "--"])
        expected = patch.read_bytes() if model == "ming-omni" else b""
        require(original == expected, f"Unexpected source changes for {model}")
        name = f"{model}-v1.patch"
        extension = regular(Path(__file__).resolve().parent / "native-progress", name)
        require(digest(extension) == PINS[name], f"Unexpected progress patch for {model}")
        if model == "ming-omni":
            units = regular(extension.parent, "ming-render-units-v2.patch")
            require(digest(units) == PINS[units.name], "Unexpected Ming progress units patch")
            scene = regular(Path(__file__).resolve().parent / "native-scene", "ming-omni-v1.patch")
            require(digest(scene) == PINS["ming-scene-v1.patch"], "Unexpected Ming scene patch")
            sound = regular(scene.parent, "ming-sound-v1.patch")
            require(digest(sound) == PINS["ming-sound-v1.patch"], "Unexpected Ming sound patch")
            music = regular(scene.parent, "ming-music-v1.patch")
            require(digest(music) == PINS["ming-music-v1.patch"], "Unexpected Ming music patch")
        combined = subprocess.check_output([*diff, "HEAD", "--"])
        require(hashlib.sha256(combined).hexdigest() == PINS[f"{model}.diff"],
                f"Unexpected patched source changes for {model}")
        extra = subprocess.check_output([*git, "ls-files", "--others"], text=True).splitlines()
        allowed = {SPEC} if model == "ming-omni" else set()
        require(set(extra) <= allowed, f"Unexpected untracked inputs for {model}")


def check_build(path, model, backend):
    # Inspect rather than loading foreign-architecture or GPU libraries on the producer.
    info = subprocess.check_output(["readelf", "-Wd", "--dyn-syms", str(path.resolve())], text=True)
    symbols = set(re.findall(r"\bFUNC\s+GLOBAL\s+DEFAULT\s+\d+\s+(audiocpp_\w+)", info))
    require({"audiocpp_abi_version", "audiocpp_session_run", "audiocpp_angevoice_session_run_v1"} <= symbols,
            f"Missing audio.cpp C API: {path}")
    if model == "ming-omni":
        require("audiocpp_angevoice_ming_scene_speaker_only_v1" in symbols, f"Missing Ming scene C API: {path}")
        require("audiocpp_angevoice_ming_sound_sampling_v1" in symbols, f"Missing Ming sound sampler: {path}")
        require("audiocpp_angevoice_ming_music_budget_v1" in symbols, f"Missing Ming music budget: {path}")
        require("audiocpp_angevoice_session_run_v2" in symbols, f"Missing Ming progress units API: {path}")
    with path.open("rb") as src, mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_READ) as data:
        require(data.find(MODELS[model] + b"\0") >= 0, f"Missing {model} marker: {path}")
    needed = set(re.findall(r"NEEDED.*?\[(.*?)\]", info))
    gpu = {name for name in needed if name.startswith(("libcu", "libnccl", "libnv"))}
    required = set() if backend == "cpu" else CUDA_DEPS[backend]
    optional = {"cu118": {"libcublasLt.so.11"}, "cu126": {"libcublasLt.so.12"}}
    require(needed and required <= gpu <= required | optional.get(backend, set()),
            f"Unexpected native dependencies for {backend}: {sorted(needed)}")


def _layout(variant, accelerated):
    files = {model: f"{model}/{LIB}" for model in MODELS}
    if accelerated:
        require(variant == "cpu-amd64", "AVX2 libraries require cpu-amd64")
        files.update({f"{model}-avx2": f"{model}/{AVX2_LIB}" for model in MODELS})
    return files


def verify_variant(root, variant):
    backend, arch = variant.split("-")
    hashes = {}
    extras = (root / variant / model / AVX2_LIB for model in MODELS)
    accelerated = any(path.exists() or path.is_symlink() for path in extras)
    layout = _layout(variant, accelerated)
    for key, name in layout.items():
        model = name.split("/")[0]
        path = regular(root, f"{variant}/{name}")
        check_elf(path, arch)
        check_build(path, model, backend)
        hashes[key] = digest(path)
    require(len(set(hashes.values())) == len(layout), "Separate per-model builds required")
    if backend != "cpu":
        from check_native_cuda import EVIDENCE, check_pair

        for model in MODELS:
            for name in EVIDENCE | {"SHA256SUMS"}:
                regular(root, f"{variant}/{model}/{name}")
            identity = (root / variant / model / "candidate.txt").read_text().split()
            require(identity == [backend, model], f"Wrong CUDA candidate: {variant}/{model}")
        check_pair([root / variant / model for model in MODELS])
    return hashes


def write_manifest(root, cosy, ming, patch):
    check_sources(cosy, ming, patch)
    require(digest(regular(root, SPEC)) == PINS[SPEC], "Unexpected bundled Ming spec")
    names = ("cpu-amd64", "cpu-arm64", *(f"{backend}-amd64" for backend in CUDA))
    variants = {v: verify_variant(root, v) for v in names if (root / v).exists()}
    require(variants, "No supported native variants in bundle")
    manifest = root / "manifest.json"
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump({"schema": 1, "sources": PINS, "variants": variants},
                  stream, sort_keys=True, indent=2)
        stream.write("\n")
    print(f"{digest(manifest)}  {manifest}")


def select(profile, arch, cuda):
    require(arch in MACHINES and (profile == "cpu" or arch == "amd64"),
            f"Unsupported native platform: {profile}/{arch}")
    if profile in CUDA_PROFILES:
        require(cuda and CUDA_PROFILES.get(profile) == cuda, f"Wrong CUDA profile for {profile}: {cuda}")
        return f"{cuda}-{arch}"
    require(profile == "cpu" and cuda is None, f"Wrong CUDA profile for {profile}: {cuda}")
    return f"cpu-{arch}"


def stage(root, dest, expected, profile, arch, cuda=None):
    variant = select(profile, arch, cuda)
    raw = regular(root, "manifest.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, "Native manifest SHA-256 mismatch")
    manifest = json.loads(raw)
    require(manifest["schema"] == 1 and manifest["sources"] == PINS, "Wrong native sources")
    require(variant in manifest["variants"], f"Missing {variant}; no implicit fallback")
    hashes = manifest["variants"][variant]
    require(isinstance(hashes, dict), "Invalid native variant manifest")
    layout = _layout(variant, any(key.endswith("-avx2") for key in hashes))
    require(set(hashes) == layout.keys() and len(set(hashes.values())) == len(layout),
            "Separate per-model builds required")
    dest.parent.mkdir(parents=True, exist_ok=True)
    require(not dest.is_symlink() and (not dest.exists() or not any(dest.iterdir())),
            f"Expected absent or empty destination: {dest}")
    with TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp)
        files = {name: hashes[key] for key, name in layout.items()}
        files[SPEC] = PINS[SPEC]
        for name, sha in files.items():
            src = regular(root, name if name == SPEC else f"{variant}/{name}")
            target = out / name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(src, target)
            require(digest(target) == sha, f"Native SHA-256 mismatch: {name}")
            if name != SPEC:
                check_elf(target, arch)
            target.chmod(0o644)
            target.parent.chmod(0o755)
        evidence = {"manifest_sha256": expected, "variant": variant, "files": files}
        (out / "provenance.json").write_text(json.dumps(evidence, sort_keys=True) + "\n")
        (out / "provenance.json").chmod(0o644)
        out.chmod(0o755)
        out.replace(dest)
    print(f"Staged {variant} for {profile}: {dest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument("--cosy-source", type=Path)
    parser.add_argument("--ming-source", type=Path)
    parser.add_argument("--ming-patch", type=Path)
    parser.add_argument("--dest", type=Path)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--profile", choices=("cpu", "gpu", "legacy-gpu"))
    parser.add_argument("--arch", choices=MACHINES)
    parser.add_argument("--cuda-profile", choices=CUDA)
    args = parser.parse_args()
    sources = (args.cosy_source, args.ming_source, args.ming_patch)
    target = (args.dest, args.manifest_sha256, args.profile, args.arch)
    if args.write_manifest:
        if not all(sources) or any(target) or args.cuda_profile:
            parser.error("Use --write-manifest with --cosy-source, --ming-source and --ming-patch only")
        write_manifest(args.bundle, *sources)
    else:
        if any(sources) or not all(target):
            parser.error("Staging requires --dest, --manifest-sha256, --profile and --arch")
        stage(args.bundle, *target, args.cuda_profile)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Native runtime: {exc}") from exc
