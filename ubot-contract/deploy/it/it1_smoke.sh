#!/usr/bin/env bash
# IT-1 冒烟：ubot 单测 / lint / build 全绿。
set -euo pipefail
source "$(dirname "$0")/common.sh"
run_ubot_tests
echo "IT-1 PASS"
