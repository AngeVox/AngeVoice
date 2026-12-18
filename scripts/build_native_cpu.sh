#!/usr/bin/env bash
# Run in native Linux target-architecture builder (amd64 Jammy / arm64 Bookworm).
set -euo pipefail
[[ $# == 3 || ( $# == 4 && $1 == amd64 && $4 == --with-avx2 ) ]] || {
  echo 'usage: build_native_cpu.sh amd64|arm64 SOURCES NEW_DEST [--with-avx2 (amd64 only)]' >&2
  exit 2
}
case "$1:$(uname -m)" in
  amd64:x86_64) arch_flags=(-DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_F16C=OFF -DGGML_SSE42=OFF -DGGML_BMI2=OFF -DGGML_FMA=OFF);;
  arm64:aarch64) arch_flags=();;
  *) echo 'CPU artifact must be built for the requested architecture' >&2; exit 2;;
esac
sources=$(realpath -e "$2")
mkdir -- "$3"
out=$(realpath -e "$3")
jobs=${JOBS:-2}
[[ $jobs =~ ^[1-9][0-9]*$ ]]
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
# Never inherit host-only ISA flags from a builder's shell.
unset CFLAGS CXXFLAGS CPPFLAGS
build_one() {
  local model="$1" suffix="$2" family="$1"
  local flags=("${arch_flags[@]}")
  if [[ $suffix == -avx2 ]]; then
    flags=(-DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_F16C=ON -DGGML_SSE42=ON -DGGML_BMI2=OFF -DGGML_FMA=ON)
  fi
  [[ $model != ming-omni ]] || family=ming_omni_tts
  local node="$scratch/$model$suffix" target="$out/$model"
  local lib="$target/libaudiocpp$suffix.so"
  cmake -S "$sources/$model" -B "$node" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DAUDIOCPP_MODEL_SET=custom "-DAUDIOCPP_MODELS=$family" \
    -DAUDIOCPP_BUILD_C_API=ON -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=OFF -DAUDIOCPP_BUILD_SERVER_FRONTENDS=OFF \
    -DENGINE_ENABLE_CUDA=OFF -DENGINE_ENABLE_NATIVE_CPU=OFF -DGGML_NATIVE=OFF \
    -DGGML_VULKAN=OFF -DGGML_BLAS=OFF "${flags[@]}"
  if grep -Eq -- '-m(arch|cpu|tune)=native' "$node/compile_commands.json"; then
    echo "Host-specific CPU flags in $model" >&2; exit 2
  fi
  if [[ $suffix == -avx2 ]]; then
    for flag in -mavx -mavx2 -mfma -mf16c -msse4.2; do
      grep -Fq -- "$flag " "$node/compile_commands.json" || { echo "Missing $flag in $model" >&2; exit 2; }
    done
  fi
  cmake --build "$node" --target audiocpp --parallel "$jobs"
  cp -L -- "$node/bin/libaudiocpp.so" "$lib"
  readelf -Wd "$lib" > "$target/dynamic$suffix.txt"
  readelf -V "$lib" > "$target/version-info$suffix.txt"
  ldd -r "$lib" > "$target/ldd$suffix.txt" 2>&1
  if grep -E 'not found|undefined symbol' "$target/ldd$suffix.txt"; then exit 2; fi
  if grep -E 'NEEDED.*(cuda|nvidia|cufft|cublas|ggml|nccl)' "$target/dynamic$suffix.txt"; then exit 2; fi
}
for model in cosyvoice3 ming-omni; do
  mkdir -- "$out/$model"
  build_one "$model" ""
  if [[ ${4:-} == --with-avx2 ]]; then build_one "$model" -avx2; fi
done
