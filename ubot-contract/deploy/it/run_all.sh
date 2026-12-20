#!/usr/bin/env bash
# 逐条跑 IT 用例，单败不断整轮，结尾打印 PASS/FAIL/SKIP 表。
set -uo pipefail
cd "$(dirname "$0")"
bash ../reset_db.sh || { echo "reset_db 失败"; exit 1; }
declare -A RESULT
run_case() {
  local id="$1" script="$2"
  if [ ! -f "$script" ]; then RESULT[$id]=SKIP; return; fi
  if bash "$script"; then RESULT[$id]=PASS; else RESULT[$id]=FAIL; fi
}
run_case IT-1 it1_smoke.sh

echo; printf '%-8s %s\n' 用例 结果
fail=0
for k in "${!RESULT[@]}"; do
  printf '%-8s %s\n' "$k" "${RESULT[$k]}"
  [ "${RESULT[$k]}" = FAIL ] && fail=1
done | sort
exit $fail
