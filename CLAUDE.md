# CLAUDE.md

## 这是什么

`ubot` 是 U 校园旧版（`u.unipus.cn` / `uexercise.unipus.cn`）本地 Chrome 自动化工具。仓库采用单模块 + 契约目录布局：

| 目录 | 技术栈 | 说明 |
|---|---|---|
| `ubot-contract/` | JSON Schema + Markdown | 题目/答案/任务 Schema、旧版 DOM/API 契约 |
| `ubot/` | Python 3.12 + Playwright | CLI、浏览器、解析、求解、提交、自学 |
| `docs/` | Markdown | 01 总纲 / 02 架构 / 03 业务语义 / 04 详细设计 / 05 计划 / 06 联调 |

`ubot/contract` 指向 `../ubot-contract`。

## 常用命令

```bash
cd ubot
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
make test
make lint
make build
.venv/bin/python -m ubot doctor
.venv/bin/python -m ubot --help
```

## 架构大图与铁律

- **UI 优先**：走旧版页面真实点击/输入事件，保证 `keyup`、`submitUserAnswer`、缓存与提交逻辑自然触发；不凭空拼接口。
- **契约先行**：题型归一化字段以 `ubot-contract/question.schema.json` 为准，业务语义以 `docs/03-业务语义.md` 为准。
- **提交纪律**：作业交卷后不可修改，测试首次成绩生效；测试必须终端确认（Ruling-5）。
- **单线程、可恢复**：`policy.max_concurrency` 只允许 1（Ruling-6）；答案/缓存落 SQLite。
- **凭据不入库**：API key 用 `python -m ubot set-key` 写入 `~/.config/ubot/config.yaml` 的 `ai.api_key`（文件权限 600），环境变量仅兜底，日志脱敏（Ruling-2）。

## 当前完成度

- 脚手架初始化（2026-12-20）：单模块 `ubot` 可跑，`make test` 30 项单测通过。
- 已实现：专用 Chrome/CDP 启动、列表解析、旧版答题页解析（单选/复选/阅读/15选10/翻译/听力音频/看图选项）、OpenAI 兼容客户端、文本题求解与缓存、Whisper 转写桥、TTS/fake-mic 辅助、答题卡校验、提交弹窗处理、CLI（login/scan/solve/resume/study/config/doctor）。
- 待真实页面抓包后细化：到实际自学课程页核对播放/心跳/下一节选择器；口语录制控件选择器；看图题在实际页面上的图片 URL 形态；真实登录后的端到端验收。

## 开发文档

先读 `docs/README.md`；最小阅读集：`docs/01`、`docs/02`、`docs/03`、`docs/04-详细设计-ubot.md`、`ubot/任务与边界.md`。
