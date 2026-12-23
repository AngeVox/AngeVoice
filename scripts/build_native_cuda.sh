#!/usr/bin/env bash
# Isolated audio.cpp build; never install, package or publish from here.
set -euo pipefail
die() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 5 ]] || die "usage: bash $0 {configure|build} {cu118|cu126} {cosyvoice3|ming-omni} SOURCE NEW_OUT"
case $1 in configure|build) ;; *) die "Use configure or build";; esac
targets='50 52 60 61 70 75 80 86 89 90'
case $2 in
  cu118) compiler=11.8.89; runtime=11.0; blas=11; fft=10 ;;
  cu126) compiler=12.6.85; runtime=12; blas=12; fft=11 ;;
  *) die "Unknown toolkit profile: $2" ;;
esac
case $3 in
  cosyvoice3) model=cosyvoice3; cmake_sha=8a6b51e1969adc3aad6cdbadd93e34d600576821ea0014d48e5c555ff076eacc ;;
  ming-omni) model=ming_omni_tts; cmake_sha=bf0f04da194ac758f1f54ccf20e68ea4830ec4bff491bb043851e17d132117f2 ;;
  *) die "Unknown model: $3" ;;
esac
src=$(realpath -e "$4")
mkdir -- "$5"  # Never reuse a CMake cache or overwrite another build.
out=$(realpath -e "$5")
cd "$out"
[[ $(uname -sm) == 'Linux x86_64' ]] || die "Linux x86_64 required"
# Check high-risk build inputs; use the pinned source and patch in the release guide.
(
  cd "$src"
  printf '%s  CMakeLists.txt\n' "$cmake_sha" | sha256sum -c -
  echo 'beed94905b0953e584cfd95c753ee266fe8dcf61078560879afc8f206f93b988  external/ggml/src/ggml-cuda/CMakeLists.txt' | sha256sum -c -
  if [[ $model == ming_omni_tts ]]; then
    echo '47dfb8b341ecb48fc72bd7782cdaf078411108266b82113a24089e6bcc8b528d  model_specs/ming_omni_tts.json' | sha256sum -c -
  fi
)
nvcc --version > compiler.txt
grep -Fq "V$compiler" compiler.txt || die "Expected NVCC $compiler"
nvcc --list-gpu-code > nvcc-targets.txt
cmake --version >> compiler.txt
c++ --version >> compiler.txt
archs=''
for sm in $targets; do
  # Some nvcc versions list only unsuffixed codes; the compile flags are checked separately.
  grep -Exq "sm_${sm%a}a?" nvcc-targets.txt || die "NVCC does not list sm_$sm"
  archs="${archs:+$archs;}$sm-real"
done
printf '%s\n' "$targets" > targets.txt
printf '%s\n' "$2 $3" > candidate.txt
# Keep upstream sources intact for both toolkits. GGML's default logger prints
# DEBUG to stderr. The global audio.cpp callback would also enable prompt traces.
[[ "$out/" != "$src/"* ]] || die "Build outside the source tree"
mkdir source
tar -C "$src" --exclude=.git -cf - . | tar -C source -xf -
src="$out/source"
cuda_src="$src/external/ggml/src/ggml-cuda/ggml-cuda.cu"
warmup='GGML_LOG_DEBUG("%s: CUDA graph warmup complete\n", __func__);'
[[ $(grep -Fc "$warmup" "$cuda_src") == 1 ]] || die "Unexpected CUDA graph warmup logging"
line=$(grep -nF "$warmup" "$cuda_src" | cut -d: -f1)
[[ $(sed -n "${line}p" "$cuda_src" | sed 's/^[[:space:]]*//') == "$warmup" ]] || die "Unexpected CUDA log statement"
sed -i "${line}d" "$cuda_src"
if [[ $2 == cu118 ]]; then
  # The pinned projects set a 12.0 configure floor.
  sed -i 's/find_package(CUDAToolkit 12.0 REQUIRED)/find_package(CUDAToolkit 11.8 REQUIRED)/' "$src/CMakeLists.txt"
  grep -Fq 'find_package(CUDAToolkit 11.8 REQUIRED)' "$src/CMakeLists.txt" || die "Unexpected toolkit check"
fi
cmake -S "$src" -B obj -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_CUDA_ARCHITECTURES="$archs" \
  -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS="$model" \
  -DAUDIOCPP_BUILD_C_API=ON -DAUDIOCPP_BUILD_SERVER_FRONTENDS=OFF \
  -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=OFF -DENGINE_ENABLE_CUDA=ON \
  -DENGINE_ENABLE_NATIVE_CPU=OFF -DGGML_CUDA_NCCL=OFF \
  -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_BMI2=OFF -DGGML_FMA=OFF \
  -DGGML_F16C=OFF -DGGML_SSE42=OFF 2>&1 | tee configure.log
grep -Fq "CUDA compiler identification is NVIDIA $compiler" configure.log || die "CMake picked another nvcc"
if grep -Eq -- '-m(arch|tune|cpu)=native' obj/compile_commands.json; then die "Host-specific CPU flags"; fi
grep -E '"command": .*nvcc .*\.cu( |")' obj/compile_commands.json > cuda-commands.txt
# CMake 3.31 quotes CUDA arguments in its JSON; retain the original evidence.
tr -d '\134\042' < cuda-commands.txt > cuda-flags.txt
for sm in $targets; do
  count=$(grep -Ec "arch=compute_$sm,code=(\\[sm_$sm\\]|sm_$sm) " cuda-flags.txt || true)
  [[ $count -gt 0 && $count == "$(wc -l < cuda-commands.txt)" ]] || die "Incomplete NVCC flags for sm_$sm"
done
if [[ $1 == configure ]]; then echo 'Configuration only; not a built library.'; exit 0; fi
jobs=${JOBS:-1}
[[ $jobs =~ ^[1-9][0-9]*$ ]] || die "JOBS must be a positive integer"
cmake --build obj --target audiocpp --parallel "$jobs" 2>&1 | tee build.log
cp -L obj/bin/libaudiocpp.so libaudiocpp.so
readelf -d libaudiocpp.so > dynamic.txt
for soname in libcuda.so.1 "libcudart.so.$runtime" "libcublas.so.$blas" "libcufft.so.$fft"; do
  grep -Fq "[$soname]" dynamic.txt || die "Check missing dependency: $soname"
done
if grep -Fq 'libnccl.so' dynamic.txt; then die "Unexpected NCCL dependency"; fi
cuobjdump --list-elf libaudiocpp.so > cubins.txt
sha256sum libaudiocpp.so candidate.txt targets.txt compiler.txt dynamic.txt cuda-commands.txt cubins.txt > SHA256SUMS
echo 'Candidate only. Inspect cubins and run both models on the target before release.'
