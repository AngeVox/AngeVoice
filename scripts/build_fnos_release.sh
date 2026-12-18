#!/usr/bin/env bash
# 从单一 Compose 文件构建 AngeVoice fnOS/FPK 包，并校验 profile 路由。
# 包版本来自 pyproject.toml；运行镜像固定使用同版本标签。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG="$ROOT/packaging/fnos/AngeVoice"
SIGN=false
if [[ "${1:-}" == "--sign" ]]; then
  SIGN=true
  shift
fi
IMAGE_LOCK=""
if [[ "${1:-}" == "--image-lock" ]]; then
  IMAGE_LOCK="${2:?--image-lock requires a reviewed release-images.json}"
  shift 2
fi
if [[ "$#" -gt 1 || "${1:-}" == -* ]]; then
  echo "用法: $0 [--sign] [--image-lock release-images.json] [OUTPUT.fpk]" >&2
  exit 2
fi
if [[ "$SIGN" == true ]] && ! command -v fnpack >/dev/null; then
  echo "签名打包需要支持签名的 fnpack" >&2
  exit 1
fi
VERSION="$(ROOT_PATH="$ROOT" python3 - <<'PYV'
import os
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 使用现有开发依赖。
    import tomli as tomllib
from pathlib import Path
root = Path(os.environ['ROOT_PATH'])
print(tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version'])
PYV
)"
RELEASE_TAG="${GITHUB_REF_NAME:-v${VERSION}}"
if [[ "$RELEASE_TAG" =~ ^v[0-9]+[.][0-9]+[.][0-9]+([-.].*)?$ ]]; then
  if [[ "$SIGN" == true && "$RELEASE_TAG" != "v$VERSION" ]]; then
    echo "签名包版本 v$VERSION 与镜像标签 $RELEASE_TAG 不一致" >&2
    exit 1
  fi
  IMAGE_TAG="$RELEASE_TAG"
else
  IMAGE_TAG="v${VERSION}"
fi
if [[ "$SIGN" == true && ! -f "$IMAGE_LOCK" ]]; then
  echo "签名前必须使用 --image-lock 指定已核验的 release-images.json。" >&2
  exit 1
fi
OUT="${1:-$ROOT/dist/AngeVoice_v${VERSION}.fpk}"
OUT_DIR="$(dirname -- "$OUT")"
OUT_NAME="$(basename -- "$OUT")"
mkdir -p "$OUT_DIR"
[[ -f "$PKG/manifest" && -f "$PKG/LICENSE" && -f "$PKG/NOTICE" && -f "$PKG/app/docker/docker-compose.yaml" && -f "$PKG/app/docker/angevoice.env" ]] || {
  echo "fnOS 打包目录不完整" >&2
  exit 1
}
PYTHONPATH="$ROOT/scripts" python3 - "$PKG" <<'PYVALIDATE'
from configparser import ConfigParser
from validate_fnos_package_images import extract_image_references
import json, re, sys
from pathlib import Path
p = Path(sys.argv[1])
localized_files = [p / 'manifest', *(p / 'wizard' / name for name in ('install', 'config', 'upgrade', 'uninstall'))]
references = set()
for path in localized_files:
    references.update(re.findall(r'\$\{(\w+\.\w+)\}', path.read_text(encoding='utf-8')))
assert {'app.desc', 'app.changelog'} <= references
for locale in ('zh-CN', 'en-US'):
    catalog = ConfigParser(interpolation=None)
    catalog.optionxform = str
    with (p / 'i18n' / locale).open(encoding='utf-8') as source:
        catalog.read_file(source)
    entries = {f'{section}.{key}' for section in catalog.sections()
               for key, value in catalog[section].items() if value.strip('" ')}
    assert entries == references, (locale, sorted(references - entries), sorted(entries - references))
for name in ('install', 'config', 'upgrade', 'uninstall'):
    data = json.loads((p / 'wizard' / name).read_text(encoding='utf-8'))
    text = json.dumps(data, ensure_ascii=False)
    if name in {'install', 'config', 'upgrade'}:
        assert 'COMPOSE_PROFILES' in text
        assert 'wizard_run_mode' not in text
        assert 'wizard_container_runtime' not in text
json.loads((p / 'config/resource').read_text(encoding='utf-8'))
json.loads((p / 'config/privilege').read_text(encoding='utf-8'))
compose = (p / 'app/docker/docker-compose.yaml').read_text(encoding='utf-8')
for profile, service, image in (
    ('cpu', 'angevoice-cpu', 'maxblack777/angevoice-cpu:'),
    ('gpu', 'angevoice-gpu', 'maxblack777/angevoice-gpu:'),
    ('legacy-gpu', 'angevoice-legacy-gpu', 'maxblack777/angevoice-legacy-gpu:'),
):
    assert f'  {service}:' in compose
    assert f'profiles: ["{profile}"]' in compose
    assert any(ref.startswith(image) for ref in extract_image_references(compose)), image
assert compose.count('profiles:') == 3
for item in ('${TRIM_PKGVAR:?Missing fnOS data directory}/credentials:/app/credentials', '${TRIM_PKGVAR:?Missing fnOS data directory}/config:/app/config', '${TRIM_PKGVAR:?Missing fnOS data directory}/prompts:/app/prompts'):
    assert compose.count(item) == 3, item
for item in ('KOKORO_PROCESS_ISOLATION_ENABLED: "true"', 'MOSS_PROCESS_ISOLATION_ENABLED: "true"', 'ZIPVOICE_PROCESS_ISOLATION_ENABLED: "true"', 'ANGEVOICE_STARTUP_PRELOAD_ENABLED: "false"'):
    assert compose.count(item) == 3, item
fnos_env = (p / 'app/docker/angevoice.env').read_text(encoding='utf-8')
for item in ('ANGEVOICE_FFMPEG_ENABLED=false', 'ANGEVOICE_FFMPEG_BINARY=ffmpeg', 'ANGEVOICE_FFMPEG_TIMEOUT_SECONDS=30', 'ANGEVOICE_AUDIO_MP3_BITRATE=192k', 'ANGEVOICE_AUDIO_OPUS_BITRATE=32k', 'ANGEVOICE_AUDIO_AAC_BITRATE=96k'):
    assert item in fnos_env, item
assert 'ANGEVOICE_DEPLOYMENT_PROFILE: "gpu"' in compose
assert 'MOSS_EXECUTION_PROVIDER: "cuda"' in compose
assert 'ZIPVOICE_EXECUTION_PROVIDER: "cuda"' in compose
assert 'NVIDIA_VISIBLE_DEVICES: "all"' in compose
assert 'wizard_http_port' in compose and 'wizard_admin_password' in compose
assert 'wizard_ffmpeg_enabled' in compose
for name in ('install', 'config', 'upgrade'):
    wizard = json.loads((p / 'wizard' / name).read_text(encoding='utf-8'))
    assert 'wizard_ffmpeg_enabled' in json.dumps(wizard, ensure_ascii=False)
validator = (p / 'cmd' / 'validate_setup').read_text(encoding='utf-8')
assert 'wizard_enabled_models' in validator and 'validate_setup()' in validator
for name in ('install_callback', 'config_callback', 'upgrade_callback'):
    callback = (p / 'cmd' / name).read_text(encoding='utf-8')
    assert '/validate_setup' in callback and 'COMPOSE_PROFILES' in callback
    assert 'wizard_run_mode' not in callback
PYVALIDATE
STAGE="$(mktemp -d -- "$OUT_DIR/.angevoice-fpk.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
mkdir -p "$STAGE/root"
cp -a "$PKG/app" "$STAGE/app"
IMAGE_TAG="$IMAGE_TAG" IMAGE_LOCK="$IMAGE_LOCK" PYTHONPATH="$ROOT/scripts" python3 - "$STAGE/app/docker/docker-compose.yaml" <<'PYCOMPOSE'
import json, os, sys
from pathlib import Path
from validate_fnos_package_images import normalize_fnos_image_tags
from release_images import validate_lock

compose = Path(sys.argv[1])
tag = os.environ["IMAGE_TAG"]
lock_path = os.environ.get("IMAGE_LOCK")
images = validate_lock(json.loads(Path(lock_path).read_bytes()), tag) if lock_path else None
text = normalize_fnos_image_tags(compose.read_text(encoding="utf-8"), tag, images)
compose.write_text(text, encoding="utf-8")
PYCOMPOSE
VERIFY=(--tag "$IMAGE_TAG")
if [[ -n "$IMAGE_LOCK" ]]; then VERIFY+=(--image-lock "$IMAGE_LOCK"); fi
if [[ "$SIGN" == true ]]; then
  # Confirm the tag actually serves all reviewed platforms and digests BEFORE fnpack sees any signing key.
  python3 "$ROOT/scripts/validate_fnos_package_images.py" "$STAGE/app/docker/docker-compose.yaml" "${VERIFY[@]}"
fi
APP_MD5=""
if [[ "$SIGN" == false ]]; then
  tar --sort=name --mtime='@0' --owner=0 --group=0 --numeric-owner -czf "$STAGE/root/app.tgz" -C "$STAGE/app" .
  APP_MD5="$(md5sum "$STAGE/root/app.tgz" | awk '{print $1}')"
fi
python3 - "$PKG/manifest" "$STAGE/root/manifest" "$VERSION" "$APP_MD5" <<'PYMANIFEST'
from pathlib import Path
import re, sys
src, out, version, checksum = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
text = src.read_text(encoding='utf-8')
text = re.sub(r'^version\s*=.*$', f'version                       = {version}', text, flags=re.M)
# fnpack adds the payload checksum when it creates app.tgz.
checksum_line = f'checksum                   = {checksum}' if checksum else ''
text = re.sub(r'^checksum[ \t]*=.*$', checksum_line, text, flags=re.M)
out.write_text(text, encoding='utf-8')
PYMANIFEST
for item in ICON.PNG ICON_256.PNG cmd config i18n wizard; do
  cp -a "$PKG/$item" "$STAGE/root/"
done
# 兼容已有的 Windows 检出目录，仅处理暂存副本。
for hook in "$STAGE/root/cmd/"*; do
  sed -i 's/\r$//' "$hook"
  chmod 755 "$hook"
  bash -n "$hook"
done
# fnpack 只保留包根的标准文件，完整许可文件放在应用载荷内。
LICENSE_DIR="$STAGE/root"
if [[ "$SIGN" == true ]]; then
  LICENSE_DIR="$STAGE/app/licenses"
  cp "$ROOT/LICENSE" "$STAGE/root/LICENSE"
fi
python3 - "$ROOT" "$LICENSE_DIR" <<'PYLICENSES'
import shutil, sys
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 使用现有开发依赖。
    import tomli as tomllib
from pathlib import Path
root, target = map(Path, sys.argv[1:])
project = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))['project']
for pattern in project['license-files']:
    files = sorted(path for path in root.glob(pattern) if path.is_file())
    if not files:
        raise SystemExit(f'license file pattern has no matches: {pattern}')
    for source in files:
        destination = target / source.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
PYLICENSES
mkdir "$STAGE/result"
CANDIDATE="$STAGE/result/$OUT_NAME"
if [[ "$SIGN" == true ]]; then
  mv "$STAGE/app" "$STAGE/root/app"
  (cd "$STAGE/root" && fnpack build)
  mv "$STAGE/root/AngeVoice.fpk" "$CANDIDATE"
else
  tar --sort=name --mtime='@0' --owner=0 --group=0 --numeric-owner -czf "$CANDIDATE" -C "$STAGE/root" .
fi
tar -tzf "$CANDIDATE" > "$CANDIDATE.contents.txt"
if [[ "$SIGN" == true ]]; then
  for entry in META-INF/{signature.json,checksums.json,developer.crt}; do
    if ! grep -Fxq -e "$entry" -e "./$entry" "$CANDIDATE.contents.txt"; then
      echo "fnpack 产物缺少签名文件：$entry" >&2
      exit 1
    fi
  done
fi
for entry in i18n/{zh-CN,en-US}; do
  if ! grep -Fxq -e "$entry" -e "./$entry" "$CANDIDATE.contents.txt"; then
    echo "FPK 缺少安装语言文件：$entry" >&2
    exit 1
  fi
done
python3 "$ROOT/scripts/validate_fnos_package_images.py" "$CANDIDATE" --no-remote "${VERIFY[@]}" >/dev/null
(cd "$STAGE/result" && sha256sum -- "$OUT_NAME" > "$OUT_NAME.sha256")
mv -fT -- "$CANDIDATE" "$OUT"
mv -fT -- "$CANDIDATE.contents.txt" "$OUT.contents.txt"
mv -fT -- "$CANDIDATE.sha256" "$OUT.sha256"
echo "已构建 AngeVoice v${VERSION} fnOS/FPK 包：$OUT"
echo "打包约束：单一 Compose 文件 + COMPOSE_PROFILES 路由 cpu/gpu/legacy-gpu 服务，镜像固定到 ${IMAGE_TAG} 标签。"
