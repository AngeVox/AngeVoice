#!/usr/bin/env bash
# Docker/profile helpers for scripts/install.sh.

check_docker() {
  need_cmd docker || fail "未检测到 docker，请先安装 Docker Engine。"
  docker compose version >/dev/null 2>&1 || fail "未检测到 docker compose，请安装 Docker Compose 插件。"
}

has_nvidia_gpu() {
  command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1
}

detect_gpu_name() {
  if has_nvidia_gpu; then
    nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n1 || true
  fi
}

recommend_profile() {
  if [[ "$PROFILE" != "auto" ]]; then
    echo "$PROFILE"; return
  fi
  if ! has_nvidia_gpu; then
    echo "cpu"; return
  fi
  # GPU 镜像仅有 amd64。按目标 Docker Engine 判断，不用 CLI 所在主机的 uname。
  local arch
  arch="$(docker info --format '{{.Architecture}}' 2>/dev/null)" || arch=""
  case "${arch,,}" in
    amd64|x86_64) ;;
    *) echo "cpu"; return ;;
  esac
  # 支持该平台且检测到 NVIDIA GPU，才推荐通用 gpu 画像。
  # legacy-gpu 是 CUDA 11.8 兼容画像，仅在 gpu 画像无法启动或运行不稳定时再尝试。
  echo "gpu"
}

is_legacy_gpu_candidate() {
  local name
  name="$(detect_gpu_name | tr '[:upper:]' '[:lower:]')"
  case "$name" in
    *p4*|*p40*|*v100*|*1080*|*1070*|*1060*) return 0 ;;
    *) return 1 ;;
  esac
}


compose_dir_for_profile() {
  case "$1" in
    cpu) echo "docker/cpu" ;;
    gpu) echo "docker/gpu" ;;
    legacy-gpu) echo "docker/legacy-gpu" ;;
    *) fail "未知画像：$1" ;;
  esac
}

profile_for_container_name() {
  case "$1" in
    angevoice-cpu) echo "cpu" ;;
    angevoice-gpu) echo "gpu" ;;
    angevoice-legacy-gpu) echo "legacy-gpu" ;;
    *) echo "" ;;
  esac
}

port_for_profile() {
  case "$1" in
    cpu) echo "8100" ;;
    gpu) echo "8101" ;;
    legacy-gpu) echo "8102" ;;
    *) echo "8000" ;;
  esac
}

# Resolve the published version through the registry. Never build an image under
# the release tag. Offline use requires an actual registry digest and a complete
# native runtime, not just a local image whose mutable name matches.
prepare_profile_image() {
  local profile="$1" ref inspection first tag repo digest expected=""
  ref="$(docker compose config --images)" || {
    local status=$?
    warn "无法解析 Compose 配置，旧服务未停止。请核对上方报错和本地覆盖文件。CPU 模板建议用 Compose 2.24.1 或更新版，两种 GPU 模板建议用 2.33.0 或更新版。" >&2
    return "$status"
  }
  repo="maxblack777/angevoice-$profile"
  tag="${ref#"$repo:"}"
  if [[ "$tag" == *@* ]]; then
    expected="${tag#*@}"
    [[ "$expected" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "正式镜像摘要格式无效。"
    tag="${tag%%@*}"
  fi
  [[ "${ref%%@*}" == "$repo:$tag" && "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+([-.][a-zA-Z0-9.-]+)?$ ]] \
    || fail "安装器仅接受当前画像的正式版本镜像。"
  if [[ -n "$expected" ]] && docker image inspect --format '{{.Id}}' "$repo@$expected" >/dev/null 2>&1; then
    log "已找到与发布清单匹配的本地摘要，正在检查运行库。"
  elif ! docker compose pull; then
    fail "无法取得正式镜像。离线安装请使用带摘要的发行包和预先缓存的对应镜像，旧服务未停止。"
  fi
  inspection="$(docker image inspect --format '{{.Id}}{{println}}{{range .RepoDigests}}{{println .}}{{end}}' "$ref")" \
    || fail "正式镜像不可用，已保留现有安装。"
  first="${inspection%%$'\n'*}"
  [[ "$first" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "无法锁定镜像 ID。"
  RELEASE_IMAGE=""
  while read -r digest; do
    if [[ "$digest" =~ ^$repo@sha256:[a-f0-9]{64}$ && ( -z "$expected" || "$digest" == "$repo@$expected" ) ]]; then
      RELEASE_IMAGE="$digest"
      break
    fi
  done <<< "$inspection"
  [[ -n "$RELEASE_IMAGE" ]] || fail "缓存没有对应仓库摘要，不接受同名本地构建。"
  [[ "$(docker image inspect --format '{{.Id}}' "$RELEASE_IMAGE")" == "$first" ]] \
    || fail "镜像摘要与本机版本不一致。"
  docker run -i --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --pull never --entrypoint python3 "$first" -B - "$profile" "$tag" \
    < "$RELEASE_ROOT/scripts/install/lib/verify_image.py" \
    || fail "正式镜像缺少配套运行库、版本不符或校验失败；已保留现有安装。"
  RELEASE_REF="$ref"
}

start_profile() {
  local profile="$1" override="$TX/verified.yml" file
  local -a files=(-f docker-compose.yml)
  [[ "$(docker compose config --images)" == "$RELEASE_REF" ]] || fail "启动前镜像配置发生变化。"
  for file in docker-compose.override.yml docker-compose.override.yaml; do
    if [[ -f "$file" ]]; then files+=(-f "$file"); break; fi
  done
  if need_cmd python3; then
    python3 "$RELEASE_ROOT/scripts/install/lib/cpu_quota.py" "$profile" "$RELEASE_IMAGE" "$TX/$profile.json" \
      > "$override" || fail "无法计算 CPU 上限；请检查 Docker 资源配置和 ANGEVOICE_CPU_LIMIT_PERCENT。"
  else
    # First installs have historically supported hosts without Python.
    warn "主机缺少 Python 3，无法自动设置 Docker 硬上限；仍使用应用自身 CPU 目标。"
    printf 'services:\n  angevoice-%s:\n    image: "%s"\n' "$profile" "$RELEASE_IMAGE" > "$override"
  fi
  docker compose "${files[@]}" -f "$override" up -d --force-recreate --no-build --pull never --wait --wait-timeout 600 "angevoice-$profile"
}
