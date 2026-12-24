#!/usr/bin/env bash
# Reproducible source preparation; downloads small build inputs, never checkpoints.
set -euo pipefail
root=${1:?usage: prepare_native_sources.sh NEW_DIR}
mkdir -- "$root"
root=$(realpath -e "$root")
url=https://github.com/0xShug0/audio.cpp.git
model=https://huggingface.co/AngeVox/Ming-Omni-TTS-0.5B-GGUF/resolve/be586c09a7d2612a1242f53304ffd649a3a48014
fetch() {
  local path="$root/$1" pin="$2"
  git init --quiet "$path"
  git -C "$path" fetch --no-tags --depth 1 "$url" "$pin"
  git -C "$path" checkout -q --detach FETCH_HEAD
  [[ $(git -C "$path" rev-parse HEAD) == "$pin" ]]
}
fetch cosyvoice3 12fdf0fc1ddaf6960a3b31b05ea1d53fca610b36
fetch ming-omni 2b19fdec9a1507610fa423ecc88bb49a52a1a07d
mkdir "$root/model_specs"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' "$model/audio.cpp.patch" -o "$root/audio.cpp.patch"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' "$model/model_specs/ming_omni_tts.json" -o "$root/model_specs/ming_omni_tts.json"
(
  cd "$root"
  echo '1a952fc2b36d364b11c4ec654c7f11f149fd75d73f90628163c18384b1e72ff9  audio.cpp.patch' | sha256sum -c -
  echo 'f80da8e47772faa90e503958f7e83eb1a1454b68c524fc12535d7e2bb3fe0265  model_specs/ming_omni_tts.json' | sha256sum -c -
)
git -C "$root/ming-omni" apply --check "$root/audio.cpp.patch"
# Keep the original Ming patch separately verifiable from the local extension.
git -C "$root/ming-omni" apply --index "$root/audio.cpp.patch"
cp -- "$root/model_specs/ming_omni_tts.json" "$root/ming-omni/model_specs/"

progress_dir=$(realpath -e "$(dirname -- "$0")/native-progress")
(
  cd "$progress_dir"
  echo 'd4919d497635fce6099667cfe25fb6ae3a1bec81dc82260647b06fa6e489aa76  cosyvoice3-v1.patch' | sha256sum -c -
  echo '7e11f8209dbfa1fbda05863a50df2837833732d12688d52245b976aa199a50d1  ming-omni-v1.patch' | sha256sum -c -
)
for family in cosyvoice3 ming-omni; do
  git -C "$root/$family" apply --check "$progress_dir/$family-v1.patch"
  git -C "$root/$family" apply "$progress_dir/$family-v1.patch"
done

scene_dir=$(realpath -e "$(dirname -- "$0")/native-scene")
(cd "$scene_dir" && echo '592fe08cd15ecb382fa16a6e747835c379cd946720da7aadc26afaa95441c809  ming-omni-v1.patch' | sha256sum -c -)
git -C "$root/ming-omni" apply --check "$scene_dir/ming-omni-v1.patch"
git -C "$root/ming-omni" apply "$scene_dir/ming-omni-v1.patch"
(cd "$scene_dir" && echo '5ee405ef2da5f777baf311970fbadeb5ee532a8420379f2287395a59d8b9a42e  ming-sound-v1.patch' | sha256sum -c -)
git -C "$root/ming-omni" apply --check "$scene_dir/ming-sound-v1.patch"
git -C "$root/ming-omni" apply "$scene_dir/ming-sound-v1.patch"
(cd "$scene_dir" && echo 'c5f8ff3db2b08e47be4d9a3f580fb34893d2bd97c0afc6309e570661207218ce  ming-music-v1.patch' | sha256sum -c -)
git -C "$root/ming-omni" apply --check "$scene_dir/ming-music-v1.patch"
git -C "$root/ming-omni" apply "$scene_dir/ming-music-v1.patch"
(cd "$progress_dir" && echo 'a216e8fc990778eb9fadb11e6ed7daff57184f6794c61d19e13692fa59ee79d1  ming-render-units-v2.patch' | sha256sum -c -)
git -C "$root/ming-omni" apply --check "$progress_dir/ming-render-units-v2.patch"
git -C "$root/ming-omni" apply "$progress_dir/ming-render-units-v2.patch"
# Copy the prepared spec, not the downloaded upstream version, into the bundle.
cp -- "$root/ming-omni/model_specs/ming_omni_tts.json" "$root/model_specs/"
(cd "$root" && echo '47dfb8b341ecb48fc72bd7782cdaf078411108266b82113a24089e6bcc8b528d  model_specs/ming_omni_tts.json' | sha256sum -c -)
