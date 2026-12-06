#!/usr/bin/env bash
# Docker/profile helpers for scripts/install.sh.

check_docker() {
  need_cmd docker || fail "未检测到 docker，请先安装 Docker Engine。"
  docker compose version >/dev/null 2>&1 || fail "未检测到 docker compose v2，请安装 Docker Compose 插件。"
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
  # 默认只要检测到 NVIDIA GPU，就优先推荐通用 gpu 画像。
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

running_profiles_to_replace() {
  local target="$1" inventory container_id name profile compose_dir details owner
  inventory="$(docker ps -a --no-trunc --filter name=angevoice- --format '{{.ID}} {{.Names}}')" || return 1
  while read -r container_id name; do
    profile="$(profile_for_container_name "$name")"
    [[ -n "$profile" ]] || continue
    compose_dir="$(compose_dir_for_profile "$profile")"
    details="$(docker inspect --type container --format \
      '{{.State.Running}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$container_id")" || return 1
    owner="${details#*|}"
    if [[ ! "$owner" -ef "$INSTALL_DIR/$compose_dir" ]]; then
      if [[ "$profile" == "$target" ]]; then
        fail "同名容器 $name 不属于本安装目录，请核对后再启动。"
      fi
      continue
    fi
    if [[ "${details%%|*}" == "true" ]]; then
      printf '%s %s\n' "$profile" "$container_id"
    fi
  done <<< "$inventory"
}

prepare_profile_image() {
  if [[ "$DOCKERHUB_OK" == "yes" || -n "$REGISTRY_MIRRORS" ]]; then
    if docker compose pull; then
      return 0
    fi
    warn "镜像拉取失败，将尝试本地构建。"
  else
    warn "Docker Hub 不可达且未检测到 registry mirror，跳过 pull，直接本地构建。"
  fi
  docker compose build
}

restore_previous_profiles() {
  local attempted="$1" profile="$2"
  shift 2
  warn "画像切换失败，正在恢复原容器。"
  if [[ "$attempted" == "true" ]] && ! docker compose stop "angevoice-$profile"; then
    warn "无法停止新画像，未恢复旧容器，请先检查容器状态。"
    return 1
  fi
  if ! docker start "$@"; then
    warn "原容器未能全部恢复，请检查容器状态。"
    return 1
  fi
  log "已重新启动原容器。"
}

restore_profile_image() (
  local profile="$1" image="$2" override file
  local -a files=(-f docker-compose.yml)
  for file in docker-compose.override.yml docker-compose.override.yaml; do
    if [[ -f "$file" ]]; then
      files+=(-f "$file")
      break
    fi
  done
  override="$(mktemp)" || exit 1
  trap 'rm -f -- "$override"' EXIT
  printf 'services:\n  angevoice-%s:\n    image: "%s"\n' "$profile" "$image" > "$override" || exit 1
  warn "更新失败，正在用更新前的镜像恢复 $profile。"
  docker compose "${files[@]}" -f "$override" up -d --no-build --pull never --wait --wait-timeout 600 "angevoice-$profile"
)

restore_installation() {
  local attempted="$1" profile="$2" previous_image="$3"
  shift 3
  if [[ "$attempted" == true && -n "$previous_image" ]]; then
    if restore_profile_image "$profile" "$previous_image"; then
      if (($#)); then docker start "$@"; fi
      return
    fi
    warn "旧镜像未能恢复，请检查容器和最近的配置变更。"
  fi
  if (($#)); then restore_previous_profiles "$attempted" "$profile" "$@"; fi
}

run_compose() (
  local profile="$1" compose_dir inventory owned_profile container_id lock_fd attempted=false previous_image=""
  local -a previous=() start_args=(up -d --no-build --pull never --wait --wait-timeout 600)
  compose_dir="$(compose_dir_for_profile "$profile")" || exit 1
  log "推荐/选择画像：$profile"
  log "启动目录：$INSTALL_DIR/$compose_dir"
  cd "$INSTALL_DIR/$compose_dir" || exit 1
  need_cmd flock || fail "安装和切换画像需要 flock，请安装 util-linux。"
  exec {lock_fd}<"$INSTALL_DIR"
  flock -n "$lock_fd" || fail "此安装目录已有安装或切换正在进行，请稍后重试。"
  inventory="$(running_profiles_to_replace "$profile")" || exit 1
  while read -r owned_profile container_id; do
    [[ -n "$container_id" ]] || continue
    if [[ "$owned_profile" == "$profile" ]]; then
      previous_image="$(docker inspect --type container --format '{{.Image}}' "$container_id")" || exit 1
      [[ "$previous_image" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "无法确认当前画像的镜像 ID，已保留现有安装。"
    else
      previous+=("$container_id")
    fi
  done <<< "$inventory"
  if ! docker compose up --help | grep -F -- '--wait-timeout' >/dev/null; then
    fail "安装和更新需要支持 --wait-timeout 的 Docker Compose，请先升级 Compose。"
  fi
  prepare_profile_image || exit $?

  trap 'restore_installation "$attempted" "$profile" "$previous_image" "${previous[@]}"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  if ((${#previous[@]})); then docker stop "${previous[@]}" || exit 1; fi
  attempted="true"
  docker compose "${start_args[@]}" || exit 1
  trap - EXIT INT TERM
)
