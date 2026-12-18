#!/usr/bin/env bash
# Shared helpers for scripts/install.sh modules.

log() { printf '\033[0;36m[AngeVoice]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
fail() { printf '\033[0;31m[ERROR]\033[0m %s\n' "$*" >&2; exit 1; }

need_cmd() { command -v "$1" >/dev/null 2>&1 || return 1; }

# Quote for Compose env_file. Keep credential values out of command arguments
# of external tools, and replace the three settings together or not at all.
compose_literal() {
  local value="$1"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  value="${value//\$/\$\$}"
  printf '"%s"' "$value"
}

write_admin_env() (
  local file="$1" user="$2" password="$3" source="$1" tmp
  [[ ! -L "$file" ]] || fail "请勿使用符号链接保存登录配置。"
  [[ -f "$source" ]] || source="$file.example"
  umask 077
  tmp="$(mktemp "$file.XXXXXX")" || exit 1
  trap 'rm -f -- "$tmp"' EXIT
  sed -E '/^[[:space:]]*(export[[:space:]]+)?(KOKORO_ADMIN_ENABLED|ANGEVOICE_ADMIN_USERNAME|ANGEVOICE_ADMIN_PASSWORD)[[:space:]]*=/d' \
    "$source" > "$tmp" || exit 1
  printf '\nKOKORO_ADMIN_ENABLED=true\nANGEVOICE_ADMIN_USERNAME=%s\nANGEVOICE_ADMIN_PASSWORD=%s\n' \
    "$(compose_literal "$user")" "$(compose_literal "$password")" >> "$tmp" || exit 1
  mv -f -- "$tmp" "$file"
)

is_project_root() {
  [[ -f "$1/docker/angevoice.env" && -d "$1/docker" && -d "$1/scripts" ]]
}

project_root_from_script() {
  local candidate
  candidate="$(cd "$SCRIPT_DIR/.." 2>/dev/null && pwd -P || true)"
  if [[ -n "$candidate" && -d "$candidate" ]]; then
    printf '%s\n' "$candidate"
  fi
}

detect_host_ip() {
  local ip=""
  if command -v ip >/dev/null 2>&1; then
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") {print $(i+1); exit}}')"
  fi
  if [[ -z "$ip" ]] && command -v hostname >/dev/null 2>&1; then
    ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  fi
  printf '%s\n' "${ip:-127.0.0.1}"
}
