# 04 · 详细设计 · ubot

> 负责人:@xiaoc。职责一句话:本机 Chrome 控制 + U 校园旧版题型解析/求解/填写/提交/自学。契约:`ubot-contract/*.schema.json`、`uadapter-contract.md`。

## 1. 目录结构

```text
ubot/
├── contract -> ../ubot-contract
├── 任务与边界.md
├── README.md
├── Makefile                 # run / test / build / lint
├── Dockerfile               # 本地 CLI 镜像（无服务端口）
├── pyproject.toml
├── etc/ubot.example.yaml
├── scripts/whisper_transcribe.py
├── src/ubot/
│   ├── cli.py               # argparse 子命令
│   ├── config.py            # YAML 配置 + api_key/密钥文件解析
│   ├── models.py            # Question/AnswerDraft/TaskSummary
│   ├── logging_utils.py     # 脱敏日志
│   ├── state.py             # SQLite 任务/答案/缓存
│   ├── browser.py           # 专用 Chrome 启动 + CDP
│   ├── scanner.py           # 列表页解析 + 进入任务
│   ├── uadapter.py          # 答题页解析/填写/答题卡/提交
│   ├── workflow.py          # 解析→求解→填写→校验→提交
│   ├── study.py             # 自学媒体/下一节
│   └── solver/
│       ├── llm.py           # OpenAI 兼容 /chat/completions
│       ├── text_solver.py   # 选择/阅读/15选10/翻译
│       ├── listening.py     # 音频下载 + Whisper 转写缓存
│       ├── vision_solver.py # 看图题可选视觉模型
│       └── speaking.py      # TTS + fake-mic 参数 + 录制辅助
└── tests/                   # pytest 30 项 + fixtures
```

## 2. 模块划分与依赖方向

`cli → workflow → {scanner, uadapter, solver, state}`；`solver/* → {config, models, state}`；
`uadapter → {models}`；`browser/scanner` 不依赖 solver。禁止 solver 反向 import workflow。

## 3. 关键不变式（评审钉死，违背即返工）

1. **真实事件填写**：选择题用 Playwright click；文本题 `fill` 后必须 `dispatch_event("keyup")`，避免答案不保存（Ruling-4）。
2. **答题卡校验**：提交前 `read_answer_card()` 必须 `unanswered=0` 且 `answered=total`；否则抛 `FillError`。
3. **测试提交确认**：`should_require_confirmation(TaskKind.EXAM, config)` 默认 True；任何 `needs_review` 题阻止提交。
4. **单线程**：配置校验拒绝 `max_concurrency != 1`；运行时不并发开多个答题 tab。
5. **缓存不可绕过校验**：15选10 重复字母/非法字母必须标记 `needs_review`；选项答案必须转换为 `Option.value`。
6. **凭据脱敏**：日志不得出现 API key、Cookie、完整手机号/身份证、URL 里的 `sign`/`token`/`openId`。
7. **Chrome 不被脚本杀掉**：`ChromeSession.close()` 只断开 Playwright，保留专用 Chrome 供人工接管。

## 4. 与其它模块的握手

| 对方 | 方向 | 协议/形式 | 契约文件 |
|---|---|---|---|
| 本机 Chrome | ubot → Chrome | CDP HTTP `127.0.0.1:9222` + Playwright | `uadapter-contract.md` |
| U 校园页面 | ubot → 页面 | 导航/点击/输入/DOM 读取；`page.request` 复用 Cookie 下载音频图片 | `uadapter-contract.md` |
| LLM 服务 | ubot → HTTP API | OpenAI 兼容 `POST /chat/completions` + Bearer 环境变量 | `answer.schema.json` |
| Whisper venv | ubot → 子进程 | `python whisper_transcribe.py <audio> --model ... --lang ...` stdout 文本 | `question.schema.json` |

## 5. 配置与启动

- 配置：`~/.config/ubot/config.yaml`（示例 `etc/ubot.example.yaml`）；`UBOT_CONFIG` 覆盖路径。
- 关键项：`browser.user_data_dir/debug_port`、`ai.base_url/model/vision_model/api_key_env`、`policy.*`、`study.*`。
- 凭据：优先 `ai.api_key`（`~/.config/ubot/config.yaml`，权限 600），其次 `ai.api_key_file`（默认 `~/.config/ubot/api_key`，权限 600），最后 `ai.api_key_env`（默认 `UBOT_API_KEY`）兜底；用 `ubot set-key` 写入。
- CLI 子命令：`login`、`scan`、`solve`（`--current-url/--task-id/--title/--dry-run/--no-submit/--yes`）、`resume`、`study`、`config`、`doctor`。
- 开发验证：`make test`（30 passed）、`make lint`、`make build`。

## 6. 测试策略

- `test_uadapter_parse.py`：夹具覆盖单选/复选/阅读/15选10/翻译/听力/看图解析。
- `test_text_solver.py`：模型 JSON 映射、置信度复核、15选10 唯一性、缓存命中。
- `test_scanner.py`：列表页 `chk`/`examDetail`/状态/成绩解析。
- `test_config.py` / `test_state.py` / `test_workflow.py` / `test_llm.py`：配置校验、脱敏、状态库、提交策略、JSON 提取。
- 真实联调（待登录态）：见 `06-联调与测试方案.md`。

## 7. 接口待补 / 契约缺口

- 自学课程页面实际播放器/心跳/下一节选择器需抓包校准。
- 口语题实际录制控件与上传成功判定。
- 看图题真实图片 URL 形式（可能是背景图/CSS sprite）。
- 多选题（checkbox 允许多选）区分规则。
