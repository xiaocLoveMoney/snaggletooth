#!/usr/bin/env bash
# 本项目无数据库；占位脚本，保持联调流程幂等。
set -euo pipefail
echo "reset_db: ubot 使用本地 SQLite（~/.local/share/ubot/ubot.sqlite），无数据库可重置"
