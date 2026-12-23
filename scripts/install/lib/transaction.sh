#!/usr/bin/env bash
# The launcher holds the directory lock from before fetch until all recovery is done.

snapshot_installation() {
  local target="$1" profile id running policy
  while read -r profile id running policy; do
    [[ -n "$id" ]] || continue
    if [[ "$profile" == "$target" || ( "$running" == true && -n "$PENDING_REVISION" ) ]]; then
      need_cmd python3 || fail "更新已有服务需要 Python 3 保存配套配置，旧服务未停止。"
      (cd "$INSTALL_DIR/docker/$profile" && python3 "$RELEASE_ROOT/scripts/install/lib/snapshot.py" \
        "$profile" "$id" "$TX/$profile.json") || fail "无法保存旧画像配置，旧服务未停止。"
    fi
  done <<< "$OWNED"
}

snapshot_settings() {
  local file
  for file in config/runtime-config.json docker/angevoice.local.env; do
    [[ ! -L "$INSTALL_DIR/$file" ]] || fail "配置文件是符号链接，请先手工备份。"
    if [[ -e "$INSTALL_DIR/$file" ]]; then
      [[ -f "$INSTALL_DIR/$file" ]] || fail "配置文件类型异常。"
      cp -p -- "$INSTALL_DIR/$file" "$TX/${file##*/}"
    fi
  done
  settings_saved=true
}

restore_settings() {
  local file
  for file in config/runtime-config.json docker/angevoice.local.env; do
    if [[ -f "$TX/${file##*/}" ]]; then
      cp -p -- "$TX/${file##*/}" "$INSTALL_DIR/$file" || return 1
    elif [[ -f "$INSTALL_DIR/$file" ]]; then
      # Preserve a newly written config for diagnosis, without activating it.
      mv -n -- "$INSTALL_DIR/$file" "$INSTALL_DIR/$file.failed-${TX##*/}" || return 1
    fi
  done
}

restore_profile() {
  local profile="$1" running="$2"
  local -a mode=(--no-start)
  if [[ "$running" == true ]]; then mode=(-d --wait --wait-timeout 600); fi
  docker compose --project-directory "$INSTALL_DIR/docker/$profile" -f "$TX/$profile.json" \
    up --no-build --pull never "${mode[@]}" "angevoice-$profile"
}

restore_installation() {
  local target="$1" current profile id running policy
  warn "更新失败，正在恢复原画像、设置和启动策略。"
  if [[ "$attempted" == true ]]; then
    current="$(owned_instances "$target")" || return 1
    while read -r profile id running policy; do
      [[ "$profile" == "$target" ]] || continue
      docker update --restart=no "$id" || return 1
      if [[ "$running" == true ]]; then docker stop "$id" || return 1; fi
    done <<< "$current"
  fi
  if [[ "$settings_saved" == true ]]; then restore_settings || return 1; fi
  # Restore the live service before touching any previously stopped target.
  # An inactive snapshot failure must not strand a healthy previous service.
  local failed=0 phase
  for phase in true false; do
    while read -r profile id running policy; do
      [[ -n "$id" && "$running" == "$phase" ]] || continue
      if [[ -f "$TX/$profile.json" && ( "$attempted" == true || "$advanced" == true ) ]]; then
        restore_profile "$profile" "$running" || failed=1
      elif [[ "$running" == true ]]; then
        docker start "$id" || failed=1
      fi
    done <<< "$OWNED"
  done
  # Recreated snapshots already carry their old restart policy. Other IDs
  # were explicitly retired, so restore only the surviving matching instance.
  while read -r profile id policy; do
    [[ -n "$id" && ! -f "$TX/$profile.json" ]] || continue
    docker update --restart="$policy" "$id" || failed=1
  done < "$TX/retired"
  return "$failed"
}

finish_transaction() {
  local status="$?"
  trap - EXIT INT TERM
  if ! restore_installation "$1"; then
    # Preserve the private recovery snapshot on a failed restore only.
    : > "$TX/keep"
    warn "自动恢复未完成。请勿强启第二套服务；私有恢复资料保存在 $TX，请勿分享。"
  fi
  exit "$status"
}

run_compose() (
  local target="$1" profile id running policy settings_saved=false attempted=false advanced=false
  cd "$RELEASE_ROOT/docker/$target"
  if ! docker compose up --help | grep -F -- '--wait-timeout' >/dev/null; then
    fail "请升级 Docker Compose，安装需要 --wait-timeout。"
  fi
  prepare_profile_image "$target"
  snapshot_installation "$target"
  : > "$TX/retired"
  trap 'finish_transaction "$target"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  while read -r profile id running policy; do
    if [[ "$running" == true ]]; then docker stop "$id"; fi
  done <<< "$OWNED"
  snapshot_settings
  if [[ -n "$PENDING_REVISION" ]]; then activate_checkout; advanced=true; fi
  prepare_config
  prepare_model_dirs
  cd "$INSTALL_DIR/docker/$target"
  attempted=true
  start_profile "$target"
  while read -r profile id running policy; do
    [[ -n "$id" && "$profile" != "$target" && "$policy" != no ]] || continue
    printf '%s %s %s\n' "$profile" "$id" "$policy" >> "$TX/retired"
    docker update --restart=no "$id"
  done <<< "$OWNED"
  trap - EXIT INT TERM
)
