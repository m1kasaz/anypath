#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if [[ "${1:-}" == "--bg" ]]; then
  nohup "$DIR/.venv/bin/python" -m macos.app >/tmp/anypath.log 2>&1 &
  echo "AnyPath 已在后台启动 (PID: $!)，日志: /tmp/anypath.log"
else
  exec "$DIR/.venv/bin/python" -m macos.app
fi
