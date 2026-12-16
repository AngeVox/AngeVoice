#!/usr/bin/env bash
# Network/registry checks for scripts/install.sh.

_check_url() {
  local url="$1"
  curl -fsSL --connect-timeout 5 --max-time 8 "$url" >/dev/null 2>&1
}

_check_url_allow_http_error() {
  local url="$1" code
  code="$(curl -k -sS -o /dev/null -w '%{http_code}' --connect-timeout 5 --max-time 8 "$url" 2>/dev/null || true)"
  [[ "$code" =~ ^(200|301|302|401)$ ]]
}

_detect_registry_mirrors() {
  local file="${1:-/etc/docker/daemon.json}"
  REGISTRY_MIRRORS=""
  if [[ -r "$file" ]] && command -v python3 >/dev/null 2>&1; then
    REGISTRY_MIRRORS="$(python3 - "$file" <<'PY'
import json, sys
try:
    with open(sys.argv[1]) as config:
        mirrors = json.load(config).get("registry-mirrors", [])
    if isinstance(mirrors, list):
        print(" ".join(v for v in mirrors if isinstance(v, str) and v.startswith(("https://", "http://"))))
except (OSError, ValueError, AttributeError):
    pass
PY
)" || REGISTRY_MIRRORS=""
  elif [[ -z "${1:-}" ]]; then
    REGISTRY_MIRRORS="$(docker info --format '{{range .RegistryConfig.Mirrors}}{{println .}}{{end}}' 2>/dev/null)" || REGISTRY_MIRRORS=""
  fi
}

check_network() {
  GITHUB_OK="no"
  GHCR_OK="no"
  DOCKERHUB_OK="no"
  _check_url https://github.com && GITHUB_OK="yes"
  _check_url_allow_http_error https://ghcr.io/v2/ && GHCR_OK="yes"
  _check_url_allow_http_error https://registry-1.docker.io/v2/ && DOCKERHUB_OK="yes"
  _detect_registry_mirrors
  log "网络检测：GitHub=${GITHUB_OK} GHCR=${GHCR_OK} DockerHub=${DOCKERHUB_OK}"
  if [[ -n "$REGISTRY_MIRRORS" ]]; then
    log "检测到 Docker registry mirror。"
  fi
  if [[ "$GITHUB_OK" != "yes" ]]; then
    warn "访问 GitHub 较差：建议使用代理、镜像源或手动上传源码包。"
  fi
  if [[ "$DOCKERHUB_OK" != "yes" && -z "$REGISTRY_MIRRORS" ]]; then
    warn "访问 Docker Hub 较差且未检测到 registry mirror；已固定摘要且存在对应缓存时可离线安装。"
  elif [[ "$DOCKERHUB_OK" != "yes" ]]; then
    warn "访问 Docker Hub 较差，但检测到 registry mirror；将尝试通过镜像加速拉取默认镜像。"
  fi
}
