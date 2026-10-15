#!/usr/bin/env bash
# 保留原入口及BASE_URL/VOICE/OUT_DIR；API_KEY只从环境传递，不打印。
# 默认验证真实合成；SMOKE_MODE=api只验证无需权重的输入/认证边界。
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/smoke_test.py"
