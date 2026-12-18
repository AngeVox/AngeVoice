#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

REPO_RAW="https://raw.githubusercontent.com/angevox/AngeVoice/main/xiaozhi"

XIAOZHI_DIR=""
COMPOSE_FILE=""
SERVER="xiaozhi-esp32-server"
DATABASE_SERVICE="xiaozhi-esp32-server-db"
ADAPTERS_ONLY=false
ANGEVOICE_HTTP=""
ANGEVOICE_WS=""
MODE=""
MODEL=""
API_KEY="${ANGEVOICE_ACCESS_KEY:-}"
unset ANGEVOICE_ACCESS_KEY
PROMPT_AUDIO=""
PROMPT_TEXT=""

PATCH_COMPOSE="ask"
WRITE_CONFIG="ask"
IMPORT_MANAGER_PRESETS="ask"
SET_MANAGER_DEFAULT="ask"
RESTART="ask"

YES="false"
DRY_RUN="false"

log() { printf '\033[1;32m[AngeVoice-xiaozhi]\033[0m %s\n' "$*"; }
err() { printf '\033[1;31m[ERROR]\033[0m %s\n' "$*" >&2; }

die() { err "$*"; exit 1; }

usage() {
  cat <<'USAGE'
AngeVoice 小智后端适配器安装脚本

交互式安装：
  bash <(curl -fsSL https://raw.githubusercontent.com/angevox/AngeVoice/main/xiaozhi/scripts/install-xiaozhi-adapter.sh)

常用参数：
  --xiaozhi-dir DIR       小智 compose 文件所在目录
  --compose-file FILE     目录中有多份 Compose 时选择其中一个文件名
  --angevoice-url URL     AngeVoice HTTP 地址
  --angevoice-ws URL      AngeVoice WebSocket 地址
  --mode MODE             kokoro|kokoro-stream|moss|moss-stream|moss-clone|moss-clone-stream|zipvoice|zipvoice-stream
  --model MODEL           kokoro|moss|zipvoice；旧 moss-nano-cpu / moss-nano-cuda 仍兼容
  --api-key KEY           兼容旧参数；建议改用环境变量 ANGEVOICE_ACCESS_KEY
  --prompt-audio FILE     MOSS/ZipVoice 克隆参考音频，会复制为 data/angevoice_prompts/reference.wav
  --prompt-text TEXT      ZipVoice 参考音频实际朗读文本

安装控制：
  --adapters-only         只安装适配器，不 patch compose，不写配置，不导入智控台，不重启
  --patch-compose         加入只读挂载和 host.docker.internal
  --write-config          新增本地条目并选用它，保留已有同名配置
  --import-manager        只补充当前项目缺少的智控台预设
  --set-default           同时切换智控台默认 TTS，须配合 --import-manager
  --restart               重建当前项目的小智 server 并验证挂载与连接
  --no-compose            不修改 compose 文件
  --no-config             不写入 data/.config.yaml
  --no-manager            不导入智控台数据库预设
  --no-default            不把 AngeVoice 设置为智控台默认 TTS
  --no-restart            不重启 xiaozhi-esp32-server 容器
  --yes, -y               非交互；默认只下载适配器，不自动改配置、导入或重建
  --dry-run               只显示将要执行的操作

兼容 compose 文件名：
  docker-compose_all.yml / docker-compose.yml / compose.yml

示例：
  bash install-xiaozhi-adapter.sh --xiaozhi-dir /vol3/1000/docker/xiaozhi-server
  bash install-xiaozhi-adapter.sh --mode moss-clone-stream --model moss --prompt-audio ./reference.wav
  bash install-xiaozhi-adapter.sh --mode zipvoice-stream --model zipvoice --prompt-audio ./reference.wav --prompt-text "参考音频实际朗读文本"
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --xiaozhi-dir) XIAOZHI_DIR="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    --angevoice-url) ANGEVOICE_HTTP="${2%/}"; shift 2 ;;
    --angevoice-ws) ANGEVOICE_WS="$2"; shift 2 ;;
    --mode) MODE="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --api-key) API_KEY="$2"; shift 2 ;;
    --prompt-audio) PROMPT_AUDIO="$2"; shift 2 ;;
    --prompt-text) PROMPT_TEXT="$2"; shift 2 ;;
    --adapters-only) ADAPTERS_ONLY=true; shift ;;
    --patch-compose) PATCH_COMPOSE=true; shift ;;
    --write-config) WRITE_CONFIG=true; shift ;;
    --import-manager) IMPORT_MANAGER_PRESETS=true; shift ;;
    --set-default) SET_MANAGER_DEFAULT=true; shift ;;
    --restart) RESTART=true; shift ;;
    --no-compose) PATCH_COMPOSE="false"; shift ;;
    --no-config) WRITE_CONFIG="false"; shift ;;
    --no-manager) IMPORT_MANAGER_PRESETS="false"; shift ;;
    --no-default) SET_MANAGER_DEFAULT="false"; shift ;;
    --no-restart) RESTART="false"; shift ;;
    --yes|-y) YES="true"; shift ;;
    --dry-run) DRY_RUN="true"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) err "未知参数: $1"; usage; exit 1 ;;
  esac
done

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || {
    err "缺少命令: $1"
    exit 1
  }
}

need_cmd curl
need_cmd python3

is_interactive() {
  [[ -t 0 && "$YES" != "true" ]]
}

ask_line() {
  local prompt="$1"
  local default="${2:-}"
  local value=""

  if is_interactive; then
    if [[ -n "$default" ]]; then
      printf "%s [%s]: " "$prompt" "$default" >&2
    else
      printf "%s: " "$prompt" >&2
    fi
    IFS= read -r value || true
    printf "%s" "${value:-$default}"
  else
    printf "%s" "$default"
  fi
}

ask_yes_no() {
  local prompt="$1"
  local default="${2:-N}"
  local value=""
  local suffix="y/N"

  [[ "$default" =~ ^[Yy]$ ]] && suffix="Y/n"

  if is_interactive; then
    printf "%s [%s]: " "$prompt" "$suffix" >&2
    IFS= read -r value || true
    value="${value:-$default}"
  else
    value="$default"
  fi

  [[ "$value" =~ ^[Yy]$ ]]
}

choose_project() {
  local dir="${XIAOZHI_DIR:-$PWD}" file
  local -a files=()
  if [[ -z "$XIAOZHI_DIR" ]] && is_interactive; then
    dir="$(ask_line '小智 Compose 文件所在目录' "$dir")"
  fi
  cd -P -- "$dir" || die "无法进入指定目录: $dir"
  XIAOZHI_DIR="$PWD"
  for file in docker-compose_all.yml docker-compose.yml compose.yml docker-compose.yaml compose.yaml; do
    if [[ -f "$file" && ! -L "$file" && ( -z "$COMPOSE_FILE" || "$file" == "$COMPOSE_FILE" ) ]]; then
      files+=("$file")
    fi
  done
  if (( ${#files[@]} > 1 )) && is_interactive; then
    COMPOSE_FILE="$(ask_line "请选择实际使用的文件名 (${files[*]})")"
    for file in "${files[@]}"; do
      if [[ "$COMPOSE_FILE" == "$file" ]]; then return 0; fi
    done
  fi
  (( ${#files[@]} == 1 )) || die "无法唯一确定小智项目，请用 --xiaozhi-dir 和 --compose-file 指定实际使用的目录和文件名。"
  COMPOSE_FILE="${files[0]}"
}

resolve_urls() {
  local port=8101 ports
  if [[ -z "$ANGEVOICE_HTTP" ]]; then
    if command -v docker >/dev/null 2>&1; then
      ports="$(docker ps --filter name=angevoice --format '{{.Ports}}' 2>/dev/null || true)"
      if [[ "$ports" != *$'\n'* && "$ports" =~ :(810[012])-\> ]]; then port="${BASH_REMATCH[1]}"; fi
    fi
    ANGEVOICE_HTTP="$(ask_line 'AngeVoice HTTP 地址' "http://host.docker.internal:$port")"
  fi
  ANGEVOICE_HTTP="${ANGEVOICE_HTTP%/}"
  if [[ -z "$ANGEVOICE_WS" ]]; then
    ANGEVOICE_WS="$(ask_line 'AngeVoice WS 地址' "ws${ANGEVOICE_HTTP#http}/ws/v1/tts")"
  fi
  python3 - "$ANGEVOICE_HTTP" "$ANGEVOICE_WS" <<'PY'
import sys
from urllib.parse import urlsplit

for value, schemes in zip(sys.argv[1:], (("http", "https"), ("ws", "wss"))):
    try:
        url = urlsplit(value)
        if (url.scheme in schemes and url.hostname and url.username is None
                and not url.query and not url.fragment and url.port != 0):
            continue
    except ValueError:
        pass
    raise SystemExit("请填写有效的服务地址，不要在地址中填写账号、密钥或查询参数。")
PY
}

choose_mode() {
  [[ -n "$MODE" ]] && return 0

  if is_interactive; then
    echo >&2
    echo "请选择接入模式：" >&2
    echo "  1) Kokoro 流式，日常推荐" >&2
    echo "  2) Kokoro 非流式，最快跑通" >&2
    echo "  3) MOSS 预设音色流式" >&2
    echo "  4) MOSS 预设音色非流式" >&2
    echo "  5) MOSS 克隆流式，高级玩法" >&2
    echo "  6) MOSS 克隆非流式" >&2
    echo "  7) ZipVoice 克隆流式，需要参考音频和参考文本" >&2
    echo "  8) ZipVoice 克隆非流式，需要参考音频和参考文本" >&2

    local choice
    choice="$(ask_line "输入编号" "1")"

    case "$choice" in
      1) MODE="kokoro-stream" ;;
      2) MODE="kokoro" ;;
      3) MODE="moss-stream" ;;
      4) MODE="moss" ;;
      5) MODE="moss-clone-stream" ;;
      6) MODE="moss-clone" ;;
      7) MODE="zipvoice-stream" ;;
      8) MODE="zipvoice" ;;
      *) die "请输入 1 至 8 之间的编号。" ;;
    esac
  else
    MODE="kokoro-stream"
  fi

  return 0
}

selected_manager_id() {
  case "$MODE:$MODEL" in
    kokoro:*) echo "TTS_AngeVoiceKokoro" ;;
    kokoro-stream:*) echo "TTS_AngeVoiceKokoroStream" ;;
    moss:*) echo "TTS_AngeVoiceMoss" ;;
    moss-stream:*) echo "TTS_AngeVoiceMossStream" ;;
    moss-clone:*) echo "TTS_AngeVoiceMossClone" ;;
    moss-clone-stream:*) echo "TTS_AngeVoiceMossCloneStream" ;;
    zipvoice:*|zipvoice-clone:*) echo "TTS_AngeVoiceZipVoiceClone" ;;
    zipvoice-stream:*|zipvoice-clone-stream:*) echo "TTS_AngeVoiceZipVoiceCloneStream" ;;
    *) die "不支持的模式: $MODE" ;;
  esac
}

# Local YAML and the manager import share exactly one preset definition.
render_presets() {
  ANGEVOICE_HTTP="$ANGEVOICE_HTTP" ANGEVOICE_WS="$ANGEVOICE_WS" API_KEY="$API_KEY" \
  PROMPT_TEXT="$PROMPT_TEXT" SELECTED_ID="$SELECTED_ID" MAKE_DEFAULT="$SET_MANAGER_DEFAULT" \
  python3 - "$1" <<'PY'
import json
import os
import sys

http = os.environ["ANGEVOICE_HTTP"]
ws = os.environ["ANGEVOICE_WS"]
api_key = os.environ["API_KEY"]
zipvoice_prompt_text = os.environ["PROMPT_TEXT"]
selected_id = os.environ["SELECTED_ID"]
make_default = os.environ["MAKE_DEFAULT"] == "true"
doc = "https://github.com/angevox/AngeVoice/tree/main/xiaozhi"

def q(value):
    # No client string escapes, even for multiline text or NO_BACKSLASH_ESCAPES.
    return "CONVERT(X'" + value.encode("utf-8").hex() + "' USING utf8mb4)"

def j(value):
    return q(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

def provider_fields(kind: str):
    common = [
        {"key": "api_url", "label": "AngeVoice接口地址", "type": "string"},
        {"key": "api_key", "label": "API Key，可留空", "type": "string"},
        {"key": "model", "label": "模型：kokoro / moss / zipvoice", "type": "string"},
        {"key": "voice", "label": "音色，ZipVoice 临时克隆留空", "type": "string"},
        {"key": "speed", "label": "语速", "type": "number"},
        {"key": "output_dir", "label": "输出目录", "type": "string"},
        {"key": "tts_timeout", "label": "超时时间秒", "type": "number"},
    ]
    if kind == "stream":
        return [
            {"key": "api_url", "label": "WebSocket地址", "type": "string"},
            {"key": "http_url", "label": "HTTP地址", "type": "string"},
            {"key": "api_key", "label": "API Key，可留空", "type": "string"},
            {"key": "model", "label": "模型", "type": "string"},
            {"key": "voice", "label": "音色，ZipVoice 临时克隆留空", "type": "string"},
            {"key": "format", "label": "音频格式，推荐pcm_s16le", "type": "string"},
            {"key": "speed", "label": "语速", "type": "number"},
            {"key": "prompt_audio_path", "label": "克隆参考音频容器路径，可留空", "type": "string"},
            {"key": "prompt_audio_filename", "label": "参考音频文件名", "type": "string"},
            {"key": "prompt_text", "label": "ZipVoice参考音频实际朗读文本", "type": "string"},
            {"key": "output_dir", "label": "输出目录", "type": "string"},
            {"key": "tts_timeout", "label": "超时时间秒", "type": "number"},
        ]
    if kind == "clone":
        return common + [
            {"key": "prompt_audio_path", "label": "克隆参考音频容器路径", "type": "string"},
            {"key": "prompt_audio_filename", "label": "参考音频文件名", "type": "string"},
            {"key": "prompt_text", "label": "ZipVoice参考音频实际朗读文本", "type": "string"},
            {"key": "response_format", "label": "返回格式，推荐wav", "type": "string"},
        ]
    return common + [{"key": "response_format", "label": "返回格式，推荐wav", "type": "string"}]

providers = [
    ("SYSTEM_TTS_AngeVoice", "TTS", "angevoice", "AngeVoice非流式", provider_fields("normal"), 910),
    ("SYSTEM_TTS_AngeVoiceStream", "TTS", "angevoice_stream", "AngeVoice流式", provider_fields("stream"), 911),
    ("SYSTEM_TTS_AngeVoiceClone", "TTS", "angevoice_clone", "AngeVoice克隆非流式", provider_fields("clone"), 912),
]

prompt_path = "/opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav"

def cfg(t, model, voice="zm_010", fmt="wav", timeout=120, prompt=False, prompt_text=False):
    d = {
        "type": t,
        "api_url": http if t in {"angevoice", "angevoice_clone"} else ws,
        "http_url": http,
        "api_key": api_key,
        "model": model,
        "voice": voice,
        "format": fmt,
        "response_format": "wav",
        "speed": 1.0,
        "output_dir": "tmp/",
        "tts_timeout": timeout,
    }
    if prompt:
        d["prompt_audio_path"] = prompt_path
        d["prompt_audio_filename"] = "reference.wav"
    if prompt_text:
        d["prompt_text"] = zipvoice_prompt_text
    return d

configs = [
    ("TTS_AngeVoiceKokoro", "TTS", "AngeVoiceKokoro", "AngeVoice Kokoro 非流式", cfg("angevoice", "kokoro", "zm_010", "wav", 120), 910),
    ("TTS_AngeVoiceKokoroStream", "TTS", "AngeVoiceKokoroStream", "AngeVoice Kokoro 流式", cfg("angevoice_stream", "kokoro", "zm_010", "pcm_s16le", 180), 911),
    ("TTS_AngeVoiceMoss", "TTS", "AngeVoiceMoss", "AngeVoice MOSS 非流式", cfg("angevoice", "moss", "Junhao", "wav", 180), 920),
    ("TTS_AngeVoiceMossStream", "TTS", "AngeVoiceMossStream", "AngeVoice MOSS 流式", cfg("angevoice_stream", "moss", "Junhao", "pcm_s16le", 240), 921),
    ("TTS_AngeVoiceMossClone", "TTS", "AngeVoiceMossClone", "AngeVoice MOSS 克隆非流式", cfg("angevoice_clone", "moss", "Junhao", "wav", 300, True), 930),
    ("TTS_AngeVoiceMossCloneStream", "TTS", "AngeVoiceMossCloneStream", "AngeVoice MOSS 克隆流式", cfg("angevoice_stream", "moss", "Junhao", "pcm_s16le", 300, True), 931),
    ("TTS_AngeVoiceZipVoiceClone", "TTS", "AngeVoiceZipVoiceClone", "AngeVoice ZipVoice 克隆非流式", cfg("angevoice_clone", "zipvoice", "", "wav", 360, True, True), 940),
    ("TTS_AngeVoiceZipVoiceCloneStream", "TTS", "AngeVoiceZipVoiceCloneStream", "AngeVoice ZipVoice 克隆流式", cfg("angevoice_stream", "zipvoice", "", "pcm_s16le", 360, True, True), 941),
]

if sys.argv[1] == "local":
    print(json.dumps(next(row[4] for row in configs if row[0] == selected_id)))
    sys.exit()

# Acquire metadata locks before verifying both tables support rollback.
lines = [
    "SET NAMES utf8mb4;",
    "SET SESSION sql_mode = CONCAT_WS(',', NULLIF(@@sql_mode,''), 'STRICT_ALL_TABLES');",
    "START TRANSACTION;",
    "SELECT COUNT(*) INTO @providers FROM ai_model_provider WHERE model_type='TTS' FOR UPDATE;",
    "SELECT COUNT(*) INTO @configs FROM ai_model_config WHERE model_type='TTS' FOR UPDATE;",
    "SET @ok = (SELECT COUNT(*)=2 FROM information_schema.tables WHERE table_schema=DATABASE() "
    "AND table_name IN ('ai_model_provider','ai_model_config') AND engine='InnoDB');",
]

def add_missing(table, code_field, columns, rows):
    expected = []
    for row_id, model_type, code, name, value, sort in rows:
        rid, key = q(row_id), q(code)
        expected.append(f"({rid},{key})")
        data = j(value)
        if table == "ai_model_config":
            data = f"0,1,{data},{q(doc)},{q('AngeVoice 小智适配配置')}"
        lines.append(
            f"INSERT INTO {table} (id,model_type,{code_field},{columns},sort,creator,create_date,updater,update_date) "
            f"SELECT {rid},{q(model_type)},{key},{q(name)},{data},{sort},1,NOW(),1,NOW() "
            f"FROM {table} AS old WHERE old.id={rid} OR (old.model_type='TTS' AND old.{code_field}={key}) "
            "HAVING COUNT(*)=0 AND @ok=1;"
        )
    # An existing ID assigned to a different provider/model is not ours to update.
    lines.append(
        f"SET @ok = @ok AND (SELECT COUNT(*)={len(rows)} FROM {table} WHERE model_type='TTS' "
        f"AND (id,{code_field}) IN ({','.join(expected)}));"
    )

add_missing("ai_model_provider", "provider_code", "name,fields", providers)
add_missing("ai_model_config", "model_code", "model_name,is_default,is_enabled,config_json,doc_link,remark", configs)
if make_default:
    target = q(selected_id)
    lines += [
        "SET @ok = @ok AND EXISTS(SELECT 1 FROM ai_model_config WHERE model_type='TTS' "
        f"AND id={target} AND is_enabled=1);",
        f"UPDATE ai_model_config SET is_default=(id={target}) WHERE @ok=1 AND model_type='TTS' "
        f"AND (is_default=1 OR id={target});",
        f"SET @ok = @ok AND (SELECT COUNT(*)=1 AND MAX(id)={target} FROM ai_model_config "
        "WHERE model_type='TTS' AND is_default=1);",
    ]
lines += [
    "SET @decision = IF(@ok, 'COMMIT', 'ROLLBACK');",
    "PREPARE finish_import FROM @decision;",
    "EXECUTE finish_import;",
    "DEALLOCATE PREPARE finish_import;",
    "SELECT CONCAT('AngeVoice:', @decision);",
]
print("\n".join(lines))
PY
}

# Round-trip YAML preserves comments, quotes, unrelated modules and custom voices.
edit_yaml() {
  PRESET="$LOCAL_JSON" python3 - "$1" "$COMPOSE_FILE" "$SERVER" "$PATCH_COMPOSE" "$WRITE_CONFIG" "${SELECTED_ID#TTS_}" <<'PY'
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit

try:
    from ruamel.yaml import YAML
    from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Quoted
except ImportError:
    raise SystemExit("读取配置需要 ruamel.yaml；请先在虚拟环境中执行 python3 -m pip install ruamel.yaml==0.18.16，或只运行 --adapters-only。")

action, compose, server, mount, local, name = sys.argv[1:]
config_path = Path("data/.config.yaml")
pending = {}

def yaml():
    parser = YAML(typ="rt")
    parser.preserve_quotes = True
    parser.allow_duplicate_keys = False
    parser.indent(mapping=2, sequence=4, offset=2)
    return parser

def load(path):
    if path.is_symlink():
        raise SystemExit(f"{path} 是符号链接，请手动配置。")
    raw = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        data = yaml().load(raw)
    except Exception:
        raise SystemExit(f"{path} 中有重复键或格式错误，请先合并重复项、检查缩进，原文件未改动。") from None
    if data is None and all(not s.strip() or s.lstrip().startswith("#") for s in raw.splitlines()):
        return {}
    if not isinstance(data, dict):
        raise SystemExit(f"{path} 顶层应为映射，请手动检查。")
    return data

def put(path, data):
    buf = io.StringIO()
    yaml().dump(data, buf)
    if yaml().load(buf.getvalue()) != data:
        raise SystemExit(f"{path} 不能无损写入，请手动配置。")
    pending[path] = buf.getvalue().encode("utf-8")

def mapping(data, key):
    section = data.setdefault(key, {})
    if (not isinstance(section, dict) or getattr(getattr(section, "anchor", None), "value", None)
            or getattr(section, "merge", None)):
        raise SystemExit(f"无法单独修改 {key}，请检查映射格式或共享锚点。")
    return section

def add_local(data):
    selected = mapping(data, "selected_module")
    entries = mapping(data, "TTS")
    if name in entries:
        if not isinstance(entries[name], dict):
            raise SystemExit(f"已有 {name} 条目不是有效配置，请手动核对。")
        if action == "write":
            print(f"已保留原有 {name} 条目（包括地址、密钥和音色），如需修改请编辑该条目。")
        if selected.get("TTS") == name:
            return
    else:
        preset = json.loads(os.environ["PRESET"])
        # Xiaozhi also uses YAML 1.1 readers: quote values like 'yes' or '0123'.
        entries[name] = {k: Quoted(v) if isinstance(v, str) else v for k, v in preset.items()}
    selected["TTS"] = name
    put(config_path, data)

def add_mounts(path):
    data = load(path)
    services = mapping(data, "services")
    if server not in services:
        raise SystemExit(f"{path} 缺少 {server} 服务，请参照示例手动添加挂载。")
    service = mapping(services, server)
    hosts = service.setdefault("extra_hosts", [])
    volumes = service.setdefault("volumes", [])
    if (not isinstance(hosts, (list, dict)) or not isinstance(volumes, list)
            or any(getattr(getattr(x, "anchor", None), "value", None) for x in (hosts, volumes))):
        raise SystemExit("请检查小智服务的 extra_hosts / volumes 格式或共享锚点。")
    changed = False
    host = "host.docker.internal"
    if isinstance(hosts, dict):
        if host not in hosts:
            hosts[host] = "host-gateway"
            changed = True
    elif not any(str(entry).startswith((host + ":", host + "=")) for entry in hosts):
        hosts.append(host + ":host-gateway")
        changed = True
    mounts = {f"angevoice-adapter/{n}.py": f"core/providers/tts/{n}.py"
              for n in ("angevoice", "angevoice_stream", "angevoice_clone")}
    mounts["data/angevoice_prompts"] = "data/angevoice_prompts"
    for rel, dest in mounts.items():
        target = f"/opt/{server}/{dest}"
        for entry in volumes:
            if isinstance(entry, dict):
                src, dst = entry.get("source"), entry.get("target")
            else:
                parts = str(entry).split(":")
                src, dst = (parts[0], parts[1]) if len(parts) > 1 else (None, parts[0])
            if dst == target:
                if not src or Path(src).resolve() != Path(rel).resolve():
                    raise SystemExit(f"已有其他挂载使用 {target}，请手动核对。")
                break
        else:
            volumes.append(f"./{rel}:{target}:ro")
            changed = True
    if changed:
        put(path, data)

def replace(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.stat() if path.exists() else None
    if old:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".angevoice.", suffix=".bak", delete=False) as backup:
            backup.write(path.read_bytes())
            print(f"已备份: {backup.name}")
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(payload)
            if old:
                os.fchown(temp.fileno(), old.st_uid, old.st_gid)
                os.fchmod(temp.fileno(), old.st_mode & (0o640 if path == config_path else 0o777))
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(f"已更新: {path}")

data = load(config_path)
api = data.get("manager-api")
host = ""
if api is not None:
    try:
        raw_url = api.get("url") or ""
        host = urlsplit(raw_url).hostname or ""
        if raw_url and not host:
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        raise SystemExit("请核对 manager-api.url。") from None
if action == "detect":
    print(host)
    sys.exit()
if local == "true":
    if host:
        raise SystemExit("当前项目使用智控台，请勿同时写入本地 TTS；请改用 --import-manager 或手动配置。")
    add_local(data)
if mount == "true":
    add_mounts(Path(compose))
if action == "write":
    for path, payload in pending.items():
        replace(path, payload)
PY
}

# Never guess by container name. Compose projects can share names across directories.
compose() {
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" "$@"
}

project_container() {
  local service="$1" id labels
  id="$(compose ps -q "$service")" || die "无法查询当前 Compose 项目的 $service。"
  [[ "$id" =~ ^[0-9a-f]{12,64}$ ]] || die "当前项目必须恰好有一个运行中的 $service；未改用其他同名容器。"
  labels="$(docker inspect --format '{{json .Config.Labels}}' "$id")" || die "无法核实 $service 的项目标签。"
  LABELS="$labels" python3 - "$service" "$COMPOSE_FILE" "$PROJECT" <<'PY' || return 1
import json
import os
from pathlib import Path
import sys

service, compose, expected = sys.argv[1:]
labels = json.loads(os.environ["LABELS"]) or {}
def label(key):
    return labels.get("com.docker.compose." + key, "")

project = label("project")
directory = label("project.working_dir")
files = label("project.config_files")
if (not project or (expected and project != expected) or label("service") != service
        or not directory or Path(directory).resolve() != Path.cwd()
        or not files or Path(files).resolve() != Path(compose).resolve()):
    raise SystemExit(f"{service} 与当前项目、目录或 Compose 文件不一致，请手动核对。")
print(project)
PY
  printf '%s\n' "$id"
}

prepare_containers() {
  need_cmd docker
  if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
    PROJECT="$(compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')" \
      || die "无法确定实际 Compose 项目名，请核对启动参数和 Compose 版本。"
    [[ -n "$PROJECT" ]] || die "Compose 项目名不能为空。"
  else
    need_cmd docker-compose
    COMPOSE=(docker-compose)
  fi
  local info
  info="$(project_container "$SERVER")"
  PROJECT="${info%%$'\n'*}"
  SERVER_ID="${info##*$'\n'}"
  if [[ "$IMPORT_MANAGER_PRESETS" == true ]]; then
    info="$(project_container "$DATABASE_SERVICE")"
    DB_ID="${info##*$'\n'}"
    log "目标项目: $PROJECT，数据库服务: $DATABASE_SERVICE (${DB_ID:0:12})"
  fi
}

import_manager_presets() {
  local result
  # Keep credentials inside the DB container; no SQL file or mysql -p argument.
  if ! result="$(render_presets sql | docker exec -i "$DB_ID" sh -ec '
    test -n "$MYSQL_ROOT_PASSWORD" && test -n "$MYSQL_DATABASE" || exit 1
    export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"
    exec mysql --no-defaults --skip-reconnect --batch --raw --skip-column-names \
      --default-character-set=utf8mb4 --user=root --database="$MYSQL_DATABASE"
  ' 2>/dev/null)"; then
    die "智控台导入未确认，请检查数据库服务、MYSQL_ROOT_PASSWORD、MYSQL_DATABASE 和表结构。请先在智控台核实当前状态。"
  fi
  case "$result" in
    AngeVoice:COMMIT) log "已核实智控台 3 个接口、8 个预设，已有密钥、音色和启用状态保持不变。" ;;
    AngeVoice:ROLLBACK) die "智控台导入已回滚。请检查 InnoDB 表、预设 ID 冲突及所选默认模型是否已启用。" ;;
    *) die "未收到智控台提交确认，请先检查实际预设和默认模型。" ;;
  esac
  if [[ "$SET_MANAGER_DEFAULT" == true ]]; then
    log "智控台默认 TTS 已设为 $SELECTED_ID。"
  else
    log "未变更智控台默认 TTS。"
  fi
}

server_networks() {
  docker inspect --format '{{range $net, $_ := .NetworkSettings.Networks}}{{println $net}}{{end}}' "$SERVER_ID"
}

recreate_server() {
  local networks current net info
  networks="$(server_networks)"
  compose up -d --no-deps --force-recreate "$SERVER" || die "重建小智 server 失败，请核对 Compose 配置和服务日志。"
  info="$(project_container "$SERVER")"
  SERVER_ID="${info##*$'\n'}"
  current="$(server_networks)"
  # Restore only the server's own previous networks, never another service's.
  while IFS= read -r net; do
    [[ -n "$net" && "$net" != host && "$net" != none ]] || continue
    if ! grep -Fxq -- "$net" <<< "$current"; then
      docker network connect -- "$net" "$SERVER_ID" || die "未能恢复小智 server 原有网络: $net"
    fi
  done <<< "$networks"
  log "已重建当前项目的小智 server；正在检查适配器和连接。"
}

verify_server() {
  local result
  result="$(docker exec -i "$SERVER_ID" python - "$ANGEVOICE_HTTP/health" "$MANAGER_HOST" <<'PY'
import json
from pathlib import Path
import socket
import sys
import urllib.request

from core.providers.tts import angevoice, angevoice_stream, angevoice_clone

for module in (angevoice, angevoice_stream, angevoice_clone):
    path = Path("/opt/xiaozhi-esp32-server/core/providers/tts") / (module.__name__.split(".")[-1] + ".py")
    if not path.is_file() or not path.samefile(module.__file__):
        raise SystemExit("适配器文件路径与实际加载位置不符。")
if sys.argv[2]:
    socket.getaddrinfo(sys.argv[2], None)
with urllib.request.urlopen(sys.argv[1], timeout=8) as response:
    health = json.load(response)
    if response.status != 200 or health.get("name") != "AngeVoice" or health.get("healthy") is not True:
        raise SystemExit("AngeVoice /health 未返回健康状态。")
print("AngeVoice:CHECKED")
PY
)" || die "容器验证失败，请检查小智挂载、智控台域名及 AngeVoice 地址和服务状态。"
  [[ "${result##*$'\n'}" == AngeVoice:CHECKED ]] || die "容器没有返回完整的检查结果，请核实 Docker 执行权限和适配器。"
  log "容器已加载适配器，可访问 AngeVoice /health。还需让小智实际说一句话，确认密钥和音色。"
}

configure_actions() {
  if [[ "$ADAPTERS_ONLY" == true ]]; then
    [[ "$PATCH_COMPOSE $WRITE_CONFIG $IMPORT_MANAGER_PRESETS $SET_MANAGER_DEFAULT $RESTART" != *true* && -z "$PROMPT_AUDIO" ]] \
      || die "--adapters-only 不能同时修改配置、导入预设、复制录音或重建服务。"
    PATCH_COMPOSE=false WRITE_CONFIG=false IMPORT_MANAGER_PRESETS=false SET_MANAGER_DEFAULT=false RESTART=false
    return
  fi
  if [[ "$PATCH_COMPOSE" == ask ]]; then
    if ask_yes_no "是否修改 $COMPOSE_FILE，挂载适配器并加入宿主机地址"; then PATCH_COMPOSE=true; else PATCH_COMPOSE=false; fi
  fi
  if [[ "$RESTART" == ask ]]; then
    if ask_yes_no "是否重建当前项目的小智 server 并验证连接"; then RESTART=true; else RESTART=false; fi
  fi
  if [[ -f data/.config.yaml && ( "$RESTART" == true || "$WRITE_CONFIG" == true || "$PATCH_COMPOSE" == true ) ]] \
      || { is_interactive && [[ "$WRITE_CONFIG" == ask && -f data/.config.yaml ]]; }; then
    MANAGER_HOST="$(edit_yaml detect)"
  fi
  if [[ "$IMPORT_MANAGER_PRESETS" == ask ]]; then
    if [[ "$WRITE_CONFIG" != true ]] && ask_yes_no "是否向当前项目的智控台数据库补充缺少的 AngeVoice 预设（保留已有设置）"; then
      IMPORT_MANAGER_PRESETS=true
    else
      IMPORT_MANAGER_PRESETS=false
    fi
  fi
  if [[ "$SET_MANAGER_DEFAULT" == ask ]]; then
    if [[ "$IMPORT_MANAGER_PRESETS" == true ]] && ask_yes_no "是否将智控台默认 TTS 切换为 $SELECTED_ID"; then
      SET_MANAGER_DEFAULT=true
    else
      SET_MANAGER_DEFAULT=false
    fi
  fi
  [[ "$SET_MANAGER_DEFAULT" != true || "$IMPORT_MANAGER_PRESETS" == true ]] || die "--set-default 需要配合 --import-manager。"
  if [[ "$WRITE_CONFIG" == ask ]]; then
    if [[ -z "$MANAGER_HOST" && "$IMPORT_MANAGER_PRESETS" != true ]] && ask_yes_no "是否在 data/.config.yaml 新增并选用 ${SELECTED_ID#TTS_}（保留同名条目）"; then
      WRITE_CONFIG=true
    else
      WRITE_CONFIG=false
    fi
  fi
  [[ "$WRITE_CONFIG" != true || "$IMPORT_MANAGER_PRESETS" != true ]] || die "请在本地配置与智控台之间选择一种。"
}

prepare_prompt() {
  local dest=data/angevoice_prompts/reference.wav
  if [[ "$MODE" == moss-clone* || "$MODE" == zipvoice* ]]; then
    if [[ -z "$PROMPT_AUDIO" && ! -f "$dest" ]]; then
      PROMPT_AUDIO="$(ask_line '克隆参考 WAV 文件路径（如稍后自行配置，可留空）')"
    fi
    if [[ "$MODE" == zipvoice* && -z "$PROMPT_TEXT" ]]; then
      PROMPT_TEXT="$(ask_line 'ZipVoice 参考音频实际朗读文本')"
    fi
    if [[ "$WRITE_CONFIG" == true || "$SET_MANAGER_DEFAULT" == true ]]; then
      [[ -n "$PROMPT_AUDIO" || -s "$dest" ]] || die "请先提供克隆录音，或先不切换默认音色。"
      [[ "$MODE" != zipvoice* || -n "${PROMPT_TEXT//[[:space:]]/}" ]] || die "ZipVoice 临时克隆需要 --prompt-text 录音原文。"
    fi
  fi
  if [[ -n "$PROMPT_AUDIO" ]]; then
    [[ -f "$PROMPT_AUDIO" && -s "$PROMPT_AUDIO" ]] || die "找不到有效的参考音频: $PROMPT_AUDIO"
    if [[ -e "$dest" ]]; then
      cmp -s -- "$PROMPT_AUDIO" "$dest" || die "已有不同的 reference.wav，未覆盖。请先备份，再手动替换并同步录音原文。"
      PROMPT_AUDIO=""
    fi
  fi
}

install_files() {
  local adapter
  STAGE="$(mktemp -d ./.angevoice-install.XXXXXXXX)"
  trap 'rm -rf -- "$STAGE"' EXIT
  for adapter in angevoice angevoice_stream angevoice_clone; do
    curl -fsSL "$REPO_RAW/adapters/$adapter.py" -o "$STAGE/$adapter.py"
    [[ -s "$STAGE/$adapter.py" ]] || die "下载的适配器为空: $adapter"
    python3 -m py_compile "$STAGE/$adapter.py"
    chmod 644 "$STAGE/$adapter.py"
  done
  mkdir -p -m 755 angevoice-adapter
  mv -f -- "$STAGE"/*.py angevoice-adapter/
  log "适配器已保存到 $XIAOZHI_DIR/angevoice-adapter。"
  if [[ "$PATCH_COMPOSE" == true || -n "$PROMPT_AUDIO" ]]; then
    (umask 022; mkdir -p data/angevoice_prompts)
  fi
  if [[ -n "$PROMPT_AUDIO" ]]; then
    cp -- "$PROMPT_AUDIO" data/angevoice_prompts/reference.wav
    log "参考音频已复制到 data/angevoice_prompts/reference.wav。"
  fi
}

if [[ -n "$PROMPT_AUDIO" && "$PROMPT_AUDIO" != /* ]]; then PROMPT_AUDIO="$PWD/$PROMPT_AUDIO"; fi
choose_project
choose_mode
case "$MODE" in
  kokoro|kokoro-stream|moss|moss-stream|moss-clone|moss-clone-stream|zipvoice|zipvoice-stream|zipvoice-clone|zipvoice-clone-stream) ;;
  *) die "不支持的 mode: $MODE" ;;
esac
if [[ "$MODEL" == moss-nano-cpu || "$MODEL" == moss-nano-cuda ]]; then MODEL=moss; fi
MODEL="${MODEL:-${MODE%%-*}}"
[[ "$MODEL" == "${MODE%%-*}" ]] || die "模型 $MODEL 与模式 $MODE 不一致。"
SELECTED_ID="$(selected_manager_id)"
MANAGER_HOST="" LOCAL_JSON="" PROJECT="${COMPOSE_PROJECT_NAME:-}"
log "小智目录: $XIAOZHI_DIR  Compose 文件: $COMPOSE_FILE  模式: $MODE"
configure_actions
if [[ "$ADAPTERS_ONLY" != true ]]; then prepare_prompt; fi
if [[ "$WRITE_CONFIG" == true || "$IMPORT_MANAGER_PRESETS" == true || "$RESTART" == true ]]; then
  resolve_urls
  log "AngeVoice 地址: $ANGEVOICE_HTTP  $ANGEVOICE_WS"
fi
if [[ "$WRITE_CONFIG" == true ]]; then LOCAL_JSON="$(render_presets local)"; fi
for dir in angevoice-adapter data data/angevoice_prompts data/angevoice_prompts/reference.wav; do
  [[ ! -L "$dir" ]] || die "$dir 是符号链接，请手动配置。"
done
if [[ "$PATCH_COMPOSE" == true || "$WRITE_CONFIG" == true ]]; then edit_yaml check; fi
if [[ "$DRY_RUN" == true ]]; then
  log "[dry-run] 计划下载三个适配器。修改 Compose=$PATCH_COMPOSE 写本地配置=$WRITE_CONFIG 导入智控台=$IMPORT_MANAGER_PRESETS 切换默认=$SET_MANAGER_DEFAULT 重建并验证=$RESTART"
  if [[ -n "$PROMPT_AUDIO" ]]; then log "[dry-run] 计划复制参考音频。"; fi
  exit 0
fi

if [[ "$RESTART" == true || "$IMPORT_MANAGER_PRESETS" == true ]]; then prepare_containers; fi
install_files
if [[ "$PATCH_COMPOSE" == true || "$WRITE_CONFIG" == true ]]; then edit_yaml write; fi
if [[ "$RESTART" == true ]]; then
  recreate_server
  verify_server
else
  log "未重建或验证小智服务；新增或更换挂载后请手动重建 server。"
fi
if [[ "$IMPORT_MANAGER_PRESETS" == true ]]; then
  import_manager_presets
else
  log "未导入智控台预设，未切换智控台默认 TTS。"
fi
