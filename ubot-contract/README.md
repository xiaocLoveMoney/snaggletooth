# ubot-contract · U 校园旧版自动化契约

> 跨模块唯一接口真相；业务语义权威在 `docs/03-业务语义.md`。本目录不放实现代码。

| 文件 | 内容 |
|---|---|
| `question.schema.json` | 归一化题目 `Question` 字段、题型枚举、选项/词库/音频/图片字段 |
| `answer.schema.json` | 答题结果 `AnswerDraft` 字段、答案类型枚举、置信度/复核标记 |
| `task.schema.json` | 作业/测试列表行 `TaskSummary` 字段与状态取值 |
| `uadapter-contract.md` | 旧版 U 校园 DOM 选择器、事件、音频列表、提交弹窗与 API 约束 |

## 版本纪律

- 破坏性字段变更升 minor，兼容新增字段升 patch；所有变更同步 `ubot/src/ubot/models.py` 与测试夹具。
- 本目录 `deploy/` 为脚手架约定占位：本项目是本地 CLI，无数据库/中间件/常驻服务端口。
