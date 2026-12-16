#!/usr/bin/env bash
# AngeVoice 一键安装与管理脚本
# 自动检测 Docker、Compose、GPU、镜像网络，并推荐 CPU/GPU 画像；legacy-gpu 作为兼容。

set -euo pipefail

REPO_URL_DEFAULT="https://github.com/angevox/AngeVoice.git"
FALLBACK_INSTALL_DIR="/opt/angevoice"
SHORTCUT_NAME="AngeVoice"
PROFILE="auto"
REPO_URL="$REPO_URL_DEFAULT"
NON_INTERACTIVE="false"
INSTALL_DIR=""
UPDATE_EXISTING_REPO="false"
ACTION="auto"
GHCR_OK="unknown"
DOCKERHUB_OK="unknown"
GITHUB_OK="unknown"
REGISTRY_MIRRORS=""

SCRIPT_SOURCE="${BASH_SOURCE[0]:-$0}"
if [[ "$SCRIPT_SOURCE" == */* ]]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_SOURCE")" 2>/dev/null && pwd -P || pwd -P)"
else
  SCRIPT_DIR="$(pwd -P)"
fi
PWD_DIR="$(pwd -P)"

_bootstrap_is_project_root() {
  [[ -f "$1/docker/angevoice.env" && -d "$1/docker" && -d "$1/scripts/install/lib" ]]
}

clone_install_repo() {
  local target="$1" first_entry
  if [[ -e "$target" || -L "$target" ]]; then
    if [[ ! -d "$target" ]] || ! first_entry="$(find "$target" -mindepth 1 -maxdepth 1 -print -quit)" || [[ -n "$first_entry" ]]; then
      printf '[ERROR] 安装目录不是可用的空目录：%s。请指定已有 AngeVoice 源码目录或另选空目录。\n' "$target" >&2
      exit 1
    fi
  fi
  command -v git >/dev/null 2>&1 || {
    printf '[ERROR] 克隆 AngeVoice 仓库需要 git。\n' >&2
    exit 1
  }
  mkdir -p "$(dirname -- "$target")"
  git clone -- "$REPO_URL" "$target"
}
usage() {
  cat <<'USAGE'
用法：
  bash scripts/install.sh [选项]
  AngeVoice                 # 安装完成后可用的管理命令

选项：
  --dir PATH          指定安装目录；安装时若已有 Git 跟踪分支，尝试快进更新
  --repo URL          仓库地址，默认官方 GitHub
  --profile NAME      cpu | gpu | legacy-gpu | auto，默认 auto
  --yes               非交互模式，使用推荐配置
  --menu              显示管理菜单
  --status            显示当前容器和访问地址
  --restart           重启已安装画像
  --stop              停止容器但保留网络/配置
  --uninstall         停止并移除 AngeVoice 容器，不删除模型、输出和配置文件
  --reinstall         跳过管理菜单；在原源码目录内不加 --dir 时按当前版本重建
  -h, --help          查看帮助

安装和管理需要 flock。普通 Docker 模板建议使用 Compose 2.24.1（CPU）或 2.33.0（两种 GPU）及更新版本。
更新已有容器前请准备 Python 3，并备份数据、docker/angevoice.local.env 和各模式目录中的 .env 与覆盖文件。
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) INSTALL_DIR="$2"; UPDATE_EXISTING_REPO="true"; shift 2 ;;
    --repo) REPO_URL="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --yes) NON_INTERACTIVE="true"; shift ;;
    --menu) ACTION="menu"; shift ;;
    --status) ACTION="status"; shift ;;
    --restart) ACTION="restart"; shift ;;
    --stop) ACTION="stop"; shift ;;
    --uninstall) ACTION="uninstall"; shift ;;
    --reinstall) ACTION="install"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数：$1" >&2; usage; exit 2 ;;
  esac
done

# --dir is interpreted once, before any helper changes directory.
if [[ -n "$INSTALL_DIR" && "$INSTALL_DIR" != /* ]]; then INSTALL_DIR="$PWD_DIR/$INSTALL_DIR"; fi
INSTALL_LOCK=""
lock_install_dir() {
  [[ -z "$INSTALL_LOCK" ]] || return 0
  command -v flock >/dev/null 2>&1 || { echo "请先安装 util-linux（flock）。" >&2; exit 1; }
  mkdir -p -- "$INSTALL_DIR"
  INSTALL_DIR="$(cd -- "$INSTALL_DIR" && pwd -P)"
  exec {INSTALL_LOCK}<"$INSTALL_DIR"
  flock -n "$INSTALL_LOCK" || { echo "此安装目录已有管理操作，请稍后重试。" >&2; exit 1; }
}

INSTALL_LIB_DIR="${SCRIPT_DIR}/install/lib"
if [[ ! -f "${INSTALL_LIB_DIR}/common.sh" ]]; then
  if _bootstrap_is_project_root "$PWD_DIR"; then
    # 支持 bash <(curl ...install.sh) 在已克隆源码目录内执行。
    INSTALL_LIB_DIR="${PWD_DIR}/scripts/install/lib"
  elif [[ -n "$INSTALL_DIR" && -f "${INSTALL_DIR}/scripts/install/lib/common.sh" ]]; then
    INSTALL_LIB_DIR="${INSTALL_DIR}/scripts/install/lib"
  else
    INSTALL_DIR="${INSTALL_DIR:-$FALLBACK_INSTALL_DIR}"
    INSTALL_LIB_DIR="$INSTALL_DIR/scripts/install/lib"
    if [[ -f "$INSTALL_LIB_DIR/common.sh" ]]; then
      UPDATE_EXISTING_REPO="true"
    else
      case "$ACTION" in
        status|restart|stop|uninstall|menu)
          printf '[ERROR] 未找到 AngeVoice 安装目录：%s。请用 --dir 指定完整的源码目录。\n' "$INSTALL_DIR" >&2
          exit 1
          ;;
      esac
      lock_install_dir
      clone_install_repo "$INSTALL_DIR"
      UPDATE_EXISTING_REPO="false"
    fi
  fi
fi
for module in common.sh docker.sh network.sh; do
  if [[ -f "${INSTALL_LIB_DIR}/${module}" ]]; then
    # shellcheck source=/dev/null
    source "${INSTALL_LIB_DIR}/${module}"
  else
    printf '[0;31m[ERROR][0m 缺少安装脚本模块：%s
' "${INSTALL_LIB_DIR}/${module}" >&2
    exit 1
  fi
done
detect_install_dir() {
  if [[ -n "$INSTALL_DIR" ]]; then
    printf '%s\n' "$INSTALL_DIR"
    return
  fi
  if is_project_root "$PWD_DIR"; then
    printf '%s\n' "$PWD_DIR"
    return
  fi
  local script_root
  script_root="$(project_root_from_script)"
  if [[ -n "$script_root" ]] && is_project_root "$script_root"; then
    printf '%s\n' "$script_root"
    return
  fi
  printf '%s\n' "$FALLBACK_INSTALL_DIR"
}

# Never infer ownership from a globally visible container name alone.
owned_instances() {
  local target="${1:-}" inventory id name profile details owner running service policy
  inventory="$(docker ps -a --no-trunc --filter name=angevoice- --format '{{.ID}} {{.Names}}')" || return 1
  while read -r id name; do
    profile="$(profile_for_container_name "$name")"
    [[ -n "$profile" ]] || continue
    details="$(docker inspect --type container --format \
      '{{.State.Running}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.HostConfig.RestartPolicy.Name}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$id")" || return 1
    IFS='|' read -r running service policy owner <<< "$details"
    if [[ "$service" != "$name" || ! "$owner" -ef "$INSTALL_DIR/docker/$profile" ]]; then
      [[ "$profile" != "$target" ]] || fail "同名容器 $name 不属于本安装目录，已中止。"
      continue
    fi
    printf '%s %s %s %s\n' "$profile" "$id" "$running" "${policy:-no}"
  done <<< "$inventory"
}

running_angevoice_containers() {
  awk '$3 == "true" { print "angevoice-" $1 }' <<< "$OWNED"
}

detect_active_profile() {
  local profile
  profile="$(awk '$3 == "true" { print $1; exit }' <<< "$OWNED")"
  if [[ -z "$profile" ]]; then
    profile="$(awk 'NF && $4 != "no" { print $1; exit }' <<< "$OWNED")"
  fi
  if [[ -n "$profile" ]]; then echo "$profile"; else recommend_profile; fi
}

# Fetch under the installation lock. With an existing instance, check the incoming
# image before advancing the checkout (old releases may still bind the host UI).
prepare_checkout() {
  RELEASE_ROOT="$INSTALL_DIR"
  PENDING_REVISION=""
  if [[ -e "$INSTALL_DIR/.git" ]]; then
    if [[ "$UPDATE_EXISTING_REPO" == "true" ]] || ! is_project_root "$INSTALL_DIR"; then
      if git -C "$INSTALL_DIR" rev-parse --verify --quiet '@{upstream}' >/dev/null; then
        git -C "$INSTALL_DIR" fetch || fail "拉取更新失败，已保留现有安装。"
        local revision
        revision="$(git -C "$INSTALL_DIR" rev-parse --verify '@{upstream}')"
        if ! git -C "$INSTALL_DIR" merge-base --is-ancestor "$revision" HEAD; then
          git -C "$INSTALL_DIR" merge-base --is-ancestor HEAD "$revision" || fail "无法快速前进更新，请先处理分叉。"
          PENDING_REVISION="$revision"
          if [[ -n "$OWNED" ]]; then
            RELEASE_ROOT="$TX/incoming"
            mkdir "$RELEASE_ROOT"
            git -C "$INSTALL_DIR" archive "$revision" docker scripts/install/lib | tar -x -C "$RELEASE_ROOT"
          else
            activate_checkout
          fi
        fi
      else
        warn "当前检出未关联上游分支，将使用已检出的版本。"
      fi
    fi
  elif ! is_project_root "$INSTALL_DIR"; then
    clone_install_repo "$INSTALL_DIR"
  fi
  is_project_root "$RELEASE_ROOT" || fail "安装目录缺少配置：$RELEASE_ROOT"
}

activate_checkout() {
  if [[ -n "$PENDING_REVISION" ]]; then
    git -C "$INSTALL_DIR" merge --ff-only --no-autostash --no-overwrite-ignore "$PENDING_REVISION" \
      || fail "无法快速前进更新。请保留或迁移本地改动后重试。"
    PENDING_REVISION=""
  fi
}

install_shortcut() {
  local script_path target wrapper_dir
  script_path="$INSTALL_DIR/scripts/install.sh"
  [[ -f "$script_path" ]] || return 0
  if [[ -w "/usr/local/bin" || "$(id -u)" == "0" ]]; then
    target="/usr/local/bin/${SHORTCUT_NAME}"
  else
    wrapper_dir="$HOME/.local/bin"
    mkdir -p "$wrapper_dir"
    target="$wrapper_dir/${SHORTCUT_NAME}"
  fi
  printf '#!/usr/bin/env bash\nexec bash %q --dir %q --menu "$@"\n' "$script_path" "$INSTALL_DIR" > "$target"
  chmod +x "$target"
  log "管理命令已安装：$target"
  if [[ "$target" == "$HOME/.local/bin/${SHORTCUT_NAME}" ]]; then
    warn "如提示找不到 ${SHORTCUT_NAME}，请把 $HOME/.local/bin 加入 PATH。"
  fi
}


prepare_model_dirs() {
  cd "$INSTALL_DIR"
  mkdir -p \
    models/models--hexgrad--Kokoro-82M-v1.1-zh/voices \
    models/MOSS-TTS-Nano-100M-ONNX \
    models/MOSS-Audio-Tokenizer-Nano-ONNX \
    models/modelscope-cache \
    models/.hf \
    outputs

  # 旧版本把 HF 缓存和 MOSS 模型拆在 hf_cache / moss_models。若检测到旧目录，
  # 在新目录为空时做一次温和迁移，避免用户升级后重复下载大模型。
  if [[ -d hf_cache/hub/models--hexgrad--Kokoro-82M-v1.1-zh && ! -e models/models--hexgrad--Kokoro-82M-v1.1-zh/blobs ]]; then
    log "迁移旧 Hugging Face 缓存：hf_cache/hub/models--hexgrad--Kokoro-82M-v1.1-zh -> models/models--hexgrad--Kokoro-82M-v1.1-zh"
    cp -a hf_cache/hub/models--hexgrad--Kokoro-82M-v1.1-zh/. models/models--hexgrad--Kokoro-82M-v1.1-zh/ || warn "旧 HF 缓存迁移失败，可忽略并让服务重新下载。"
  fi
  if [[ -d moss_models && -z "$(find models/MOSS-TTS-Nano-100M-ONNX -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]]; then
    log "迁移旧 MOSS 模型目录：moss_models -> models/MOSS-TTS-Nano-100M-ONNX"
    cp -a moss_models/. models/MOSS-TTS-Nano-100M-ONNX/ || warn "旧 MOSS 模型迁移失败，可忽略并让服务重新下载。"
  fi
  if [[ -d moss_audio_tokenizer && -z "$(find models/MOSS-Audio-Tokenizer-Nano-ONNX -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]]; then
    log "迁移旧 MOSS Audio Tokenizer 目录：moss_audio_tokenizer -> models/MOSS-Audio-Tokenizer-Nano-ONNX"
    cp -a moss_audio_tokenizer/. models/MOSS-Audio-Tokenizer-Nano-ONNX/ || warn "旧 MOSS Audio Tokenizer 迁移失败，可忽略并让服务重新下载。"
  fi
}

prepare_config() {
  cd "$INSTALL_DIR"
  if [[ ! -f docker/angevoice.env ]]; then
    fail "缺少 docker/angevoice.env，请确认仓库完整。"
  fi
  log "默认配置文件：$INSTALL_DIR/docker/angevoice.env"
  if [[ "$NON_INTERACTIVE" != "true" ]]; then
    log "管理后台默认已启用。未设置初始凭据时，首次登录为 admin / admin123，请立即修改。后台已保存的账号密码优先。"
    read -r -p "是否在首次启动前预设自定义管理员账号密码？[y/N]: " ans
    if [[ "$ans" =~ ^[Yy]$ ]]; then
      read -r -p "后台用户名（支持中文）[admin]: " admin_user
      admin_user="${admin_user:-admin}"
      read -r -s -p "后台密码: " admin_pass; echo
      [[ -n "$admin_pass" ]] || fail "后台密码不能为空。"
      local local_admin_env="docker/angevoice.local.env"
      [[ -f "$local_admin_env" ]] || cp docker/angevoice.local.env.example "$local_admin_env"
      chmod 600 "$local_admin_env" 2>/dev/null || true
      set_env_value "$local_admin_env" KOKORO_ADMIN_ENABLED true
      set_env_value "$local_admin_env" ANGEVOICE_ADMIN_USERNAME "$admin_user"
      set_env_value "$local_admin_env" ANGEVOICE_ADMIN_PASSWORD "$admin_pass"
      log "自定义管理员凭据已写入本地覆盖文件 $local_admin_env（已忽略版本控制）；后台持久化改密后可删除其中密码行。"
    fi
  fi
}

choose_action_menu() {
  echo ""
  echo "AngeVoice 管理菜单"
  echo "  1) 安装/更新并启动"
  echo "  2) 重启当前画像"
  echo "  3) 停止容器（保留配置/数据）"
  echo "  4) 一键卸载（移除容器，保留配置/数据）"
  echo "  5) 查看状态和访问地址"
  echo "  6) 退出"
  read -r -p "输入 [1/2/3/4/5/6，默认 5]: " action_choice
  case "${action_choice:-5}" in
    1) ACTION="install" ;;
    2) ACTION="restart" ;;
    3) ACTION="stop" ;;
    4) ACTION="uninstall" ;;
    5) ACTION="status" ;;
    6) exit 0 ;;
    *) ACTION="status" ;;
  esac
}

choose_action_if_running() {
  if [[ "$ACTION" == "menu" ]]; then
    choose_action_menu
    return
  fi
  if [[ "$ACTION" != "auto" || "$NON_INTERACTIVE" == "true" ]]; then
    return
  fi
  local running
  running="$(running_angevoice_containers)"
  if [[ -z "$running" ]]; then
    return
  fi
  echo "检测到正在运行的 AngeVoice 容器："
  echo "$running" | sed 's/^/  - /'
  choose_action_menu
}

manage_instances() {
  local action="$1" profile id running policy active
  active="$(detect_active_profile)"
  [[ -n "$OWNED" ]] || fail "此目录没有已安装的 AngeVoice 容器。"
  while read -r profile id running policy; do
    case "$action" in
      restart)
        if [[ "$profile" == "$active" && "$policy" != no ]]; then
          docker restart "$id"
          print_access_info "$profile"
          return
        fi ;;
      stop) if [[ "$running" == true ]]; then docker stop "$id"; fi ;;
      uninstall)
        if [[ "$running" == true ]]; then docker stop "$id"; fi
        docker rm "$id" ;;
    esac
  done <<< "$OWNED"
  [[ "$action" != restart ]] || fail "没有可重启的当前画像，请先安装。"
  log "操作完成：已保留模型、输出、配置与网络。"
}

print_api_key_hint() {
  local key_file="$INSTALL_DIR/credentials/.angevoice-api-key"
  if [[ -f "$key_file" ]]; then
    log "API Key 已自动生成：$key_file"
  else
    log "API Key 将在服务首次启动后自动生成：$key_file"
  fi
  log "查看 API Key：cat '$key_file'"
  log "在工作台点「输入访问密钥」并粘贴密钥。也可用自己的管理员账号登录后台查看或更换密钥；若仍在使用默认密码，请立即修改。"
}

print_access_info() {
  local profile="$1" port ip
  port="$(port_for_profile "$profile")"
  ip="$(detect_host_ip)"
  log "访问：http://${ip}:${port}"
  log "管理后台：http://${ip}:${port}/admin"
  log "API 文档：http://${ip}:${port}/api-docs"
  log "配置文件：$INSTALL_DIR/docker/angevoice.env"
  print_api_key_hint
  log "管理命令：${SHORTCUT_NAME}"
}
print_status() {
  local profile
  profile="$(detect_active_profile)"
  log "项目目录：$INSTALL_DIR"
  log "当前/推荐画像：$profile"
  echo "容器状态："
  local id running policy name
  while read -r name id running policy; do
    [[ -n "$id" ]] || continue
    docker ps -a --filter "id=$id" --format '  {{.Names}}  {{.Status}}  {{.Ports}}'
  done <<< "$OWNED"
  print_access_info "$profile"
}

main() {
  INSTALL_DIR="$(detect_install_dir)"
  case "$ACTION" in
    status|restart|stop|uninstall|menu)
      is_project_root "$INSTALL_DIR" || fail "未找到完整安装目录：$INSTALL_DIR" ;;
  esac
  unset COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_PROFILES
  check_docker
  lock_install_dir
  OWNED="$(owned_instances)"
  choose_action_if_running
  case "$ACTION" in
    status) print_status; return ;;
    restart|stop|uninstall) manage_instances "$ACTION"; return ;;
  esac

  TX="$(mktemp -d)"
  trap 'if [[ ! -f "$TX/keep" ]]; then rm -rf -- "$TX"; fi' EXIT
  prepare_checkout
  # A downloaded launcher may have found older helper modules in the checkout.
  for module in common.sh network.sh docker.sh transaction.sh; do
    [[ -f "$RELEASE_ROOT/scripts/install/lib/$module" ]] || fail "请使用完整的新版安装目录。"
    source "$RELEASE_ROOT/scripts/install/lib/$module"
  done
  check_network
  local profile
  profile="$(recommend_profile)"
  if [[ "$NON_INTERACTIVE" != "true" ]]; then
    local gpu_name
    gpu_name="$(detect_gpu_name || true)"
    if [[ -n "$gpu_name" ]]; then
      log "检测到 NVIDIA GPU：$gpu_name"
      if is_legacy_gpu_candidate; then
        warn "默认推荐通用 gpu 画像；legacy-gpu 仅作为 gpu 无法启动/不稳定时的兼容模式。"
      fi
    else
      log "未检测到 NVIDIA GPU。"
    fi
    read -r -p "使用画像 [$profile]，可输入 cpu/gpu/legacy-gpu 覆盖: " chosen
    profile="${chosen:-$profile}"
  fi
  compose_dir_for_profile "$profile" >/dev/null
  OWNED="$(owned_instances "$profile")"
  run_compose "$profile"
  install_shortcut
  log "安装完成。"
  print_access_info "$profile"
}

main
