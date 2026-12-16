#!/bin/bash
# Build in an empty directory, without a network. The sources stay read-only.
set -euo pipefail
umask 022
export LC_ALL=C.UTF-8 TZ=UTC SOURCE_DATE_EPOCH=1771286400
src=$(cd "$(dirname "$0")" && pwd)
out="$PWD/out"
pkg="$out/piper_phonemize"
mkdir "$out" build
mkdir "$pkg" "$out/licenses" build/espeak
cc=${CC:-gcc-12}
cxx=${CXX:-g++-12}
python=${TARGET_PYTHON:-python3}
readelf=${READELF:-readelf}
arch=$("$cc" -dumpmachine)
case "$arch" in aarch64-linux-gnu|x86_64-linux-gnu) ;; *) exit 2 ;; esac
ext=$("$python" -c 'import sysconfig;print(sysconfig.get_config_var("EXT_SUFFIX"))')
pydir=$("$python" -c 'import sysconfig;print(sysconfig.get_path("include"))')
[[ "$ext" == ".cpython-312-$arch.so" && -f "$pydir/Python.h" ]]
tar --no-same-owner -xzf "$src/espeak-source.tgz" --strip-components=1 -C build/espeak
# Avoid a SONAME collision with Kokoro's separate eSpeak NG implementation.
echo 'cmake_language(DEFER CALL set_target_properties espeak-ng PROPERTIES OUTPUT_NAME angevoice-piper-espeak)' > build/soname.cmake
export CC="$cc" CXX="$cxx"
cmake -S build/espeak -B build/engine -G Ninja \
  -DCMAKE_PROJECT_INCLUDE="$PWD/build/soname.cmake" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_INSTALL_LIBDIR=lib \
  -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=ON \
  -DUSE_ASYNC=OFF -DUSE_MBROLA=OFF -DUSE_LIBSONIC=OFF -DUSE_LIBPCAUDIO=OFF \
  -DUSE_KLATT=OFF -DUSE_SPEECHPLAYER=OFF -DEXTRA_cmn=ON -DEXTRA_ru=ON \
  -DCMAKE_C_FLAGS="-D_FILE_OFFSET_BITS=64 -ffile-prefix-map=$PWD=." \
  -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_SOURCE_DIR_SONIC-GIT="$src/sonic"
cmake --build build/engine --parallel 2

# No Tashkeel, no model, no ONNX headers or second ONNX library. Keep the IPA algorithm intact.
grep -Fxq '#include <onnxruntime_cxx_api.h>' "$src/piper/src/phonemize.cpp"
sed 's/^#include <onnxruntime_cxx_api.h>$/#include <stdexcept>/' "$src/piper/src/phonemize.cpp" > build/phonemize.cpp
lib=libangevoice-piper-espeak.so.1
cp -L "build/engine/src/libespeak-ng/$lib" "$pkg/$lib"
cp -a build/engine/espeak-ng-data "$pkg/"
cp "$src/adapter.py" "$pkg/__init__.py"
"$cxx" -shared -std=c++17 -O3 -DNDEBUG -D_FILE_OFFSET_BITS=64 -fPIC -fvisibility=hidden \
  "-ffile-prefix-map=$src=source" "-ffile-prefix-map=$pydir=python" "-ffile-prefix-map=$PWD=." \
  -I"$pydir" -I"$src/pybind11/include" -I"$src/piper/src" -Ibuild/espeak/src/include \
  "$src/bindings.cpp" build/phonemize.cpp "$src/piper/src/shared.cpp" "$pkg/$lib" \
  -Wl,-rpath,'$ORIGIN' -Wl,-z,relro,-z,now -s -o "$pkg/_zipvoice$ext"
"$readelf" -d "$pkg/_zipvoice$ext" >build/dynamic.txt
grep -Fq "[$lib]" build/dynamic.txt
grep -Fq '[$ORIGIN]' build/dynamic.txt
if grep -Eq 'libonnxruntime|libespeak-ng\.so|libpiper_phonemize' build/dynamic.txt; then exit 1; fi

cp build/espeak/COPYING* "$out/licenses/"
cp "$src/piper/LICENSE.md" "$out/licenses/Piper-MIT.md"
cp "$src/piper/licenses/uni-algo/LICENSE.md" "$out/licenses/uni-algo.md"
cp "$src/pybind11/LICENSE" "$out/licenses/pybind11-LICENSE"
cp "$src/sonic/LICENSE" "$out/licenses/Sonic-LICENSE"
cp "$src/NOTICE.md" "$out/licenses/"
chmod -R a+rX "$pkg" "$out/licenses"
tar --sort=name --mtime=@1771286400 --numeric-owner --owner=0 --group=0 --format=gnu \
  --mode='u+rw,go+r,go-w,a+X' -C "$src" -cf - . | gzip -n -6 > "$out/source.tar.gz"
{
  echo "$arch $ext"
  "$cc" --version | head -1
  "$cxx" --version | head -1
  cmake --version | head -1
  ninja --version
  "$python" -V
} > "$out/toolchain.txt"
(cd "$out"; find piper_phonemize licenses source.tar.gz toolchain.txt -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
