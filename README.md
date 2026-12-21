# ubot · U 校园旧版自动化助手

通过本机专用 Chrome + Playwright（CDP）复用登录态，自动解析并完成 U 校园旧版作业/测试文本题，补齐听力转写、看图与口语辅助链路，并支持自学课程刷时长。

> 改代码前先读 `CLAUDE.md` 与 `docs/`（索引 `docs/README.md`）；进入模块先读 `ubot/任务与边界.md`。

## 目录与分工

| 目录 | 技术栈 | 负责人 | 说明 |
|---|---|---|---|
| `ubot-contract/` | JSON Schema + Markdown | `@xiaoc` | 跨模块唯一接口真相：题目/答案/任务 Schema、旧版 DOM/API 契约 |
| `ubot/` | Python 3.12 + Playwright | `@xiaoc` | 浏览器控制、扫描、解析、求解、填写提交、自学刷时长 |
| `docs/` | Markdown | 全体 | 编号设计文档与任务/联调节奏 |
| `答案.md` | Markdown | 个人 | 已完成的 Unit 7 / Unit 5 答案与题型记录（参考样例） |

`ubot/contract` 是指向 `../ubot-contract` 的符号链接。

## 架构一眼看

```text
本机 Chrome（专用 profile，CDP 9222）
        │
        ▼
Playwright 会话 ──► 列表扫描 ──► 进入测试/作业
                                   │
                                   ▼
                    DOM 解析（ubot-contract/question.schema.json）
                                   │
             ┌─────────────────────┼──────────────────────┐
             ▼                     ▼                      ▼
       文本题 LLM           本地 Whisper 转写        可选视觉模型 / TTS
             └─────────────────────┼──────────────────────┘
                                   ▼
                     填答案（真实事件）→ 答题卡校验
                                   │
                   作业自动提交 / 测试终端确认后提交
```

## 本地从零跑通

```bash
cd ubot
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
make test
make lint
cp ../config.example.yaml ~/.config/ubot/config.yaml   # 按需修改
.venv/bin/python -m ubot set-key                        # 写入 ~/.config/ubot/config.yaml（不回显）
.venv/bin/python -m ubot doctor
.venv/bin/python -m ubot login                          # 手动登录一次
.venv/bin/python -m ubot scan --kind exam --url '<列表页 URL>'
```

## 常用业务命令

```bash
# 只求解并打印答案，不碰页面
python -m ubot solve --task-id <task-id> --dry-run

# 作业自动提交
python -m ubot solve --task-id <task-id>

# 测试：填完校验后终端等待输入 y 确认提交
python -m ubot solve --title "Quiz for Unit 7" --index-url '<列表页 URL>'

# 当前已打开的作答页（开发调试）
python -m ubot solve --current-url --dry-run

# 自学课程刷时长
python -m ubot study --url '<课程学习页 URL>'
```

## 纪律

1. 答案契约与业务语义变更先改 `docs/03-业务语义.md` 与 `ubot-contract/`，再改代码。
2. API key 存 `~/.config/ubot/config.yaml`（权限 600）或本地密钥文件，Cookie/手机号等敏感信息日志自动脱敏。
3. 单账号单线程；测试默认人工确认提交；低置信度题标记 `REVIEW` 不自动作答。
4. 仅用于本人账号与已授权课程，避免高频并发请求。
