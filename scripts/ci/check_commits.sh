#!/usr/bin/env bash
# preflight:校验本次 push / MR 范围内的提交信息格式 `type(scope): 摘要` 与分支名 `<type>/<模块>-<主题>`。
# 纯 shell,不引入 commitlint —— 少一个 node 依赖,preflight 才能几秒跑完。
set -euo pipefail
TYPES='feat|fix|docs|chore|refactor|test|build|ci|merge'
range="${CI_MERGE_REQUEST_DIFF_BASE_SHA:-${CI_COMMIT_BEFORE_SHA:-}}"
if [ -z "$range" ] || [ "$range" = "0000000000000000000000000000000000000000" ]; then
  range="HEAD~1"
fi
bad=0
while IFS= read -r line; do
  [ -z "$line" ] && continue
  case "$line" in
    Merge\ *) continue ;;               # GitLab 自动生成的合并提交
  esac
  if ! printf '%s' "$line" | grep -qE "^($TYPES)(\([a-z0-9,-]+\))?: .+"; then
    echo "提交信息不合规: $line"; bad=1
  fi
done < <(git log --format=%s "$range..HEAD" 2>/dev/null || git log --format=%s -1)

branch="${CI_MERGE_REQUEST_SOURCE_BRANCH_NAME:-${CI_COMMIT_BRANCH:-}}"
if [ -n "$branch" ] && [ "$branch" != "main" ]; then
  if ! printf '%s' "$branch" | grep -qE '^(feat|fix|docs|chore|refactor)/[a-z0-9]+-[a-z0-9-]+$'; then
    echo "分支名不合规: $branch(应为 <type>/<模块>-<主题>)"; bad=1
  fi
fi
exit $bad
