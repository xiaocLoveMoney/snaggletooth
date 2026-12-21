#!/usr/bin/env bash
# IT 联调脚本公共 helper（ubot 为本地 CLI，无服务端口轮询）。
set -uo pipefail
IT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$IT_DIR/../../.." && pwd)"

run_ubot_tests() {
  (cd "$REPO_ROOT/ubot" && make test && make lint && make build)
}
