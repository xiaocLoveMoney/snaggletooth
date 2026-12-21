# U 校园旧版 DOM / 行为契约

> 来源：2026-12-20 本机登录态页面抓取（Quiz for Unit 7 / Unit 5 / 页面脚本 `answer-comm-ques-action.js`、`paper-answer-fltrp.js`）。
> 页面改版时先更新本文件，再改 `ubot/uadapter.py` 与夹具。

## 1. 列表页

- 表格：`table.learning_diag_detail_table tbody tr`，列顺序：序号、标题、开始、截止、测试时长、状态、操作、成绩。
- 开始入口：`a[onclick*="chk('<exerciseId>'"]`，完整 onclick：
  `chk('<exerciseId>','<classId>','https://uexercise.unipus.cn/uexercise/api/v1/enter_exercise_exam?...')`
- 入口逻辑（页面内联 JS `chk`）：
  1. `GET /user/student/homework/chk?homeworkId=&classId=` 获取 `sign`。
  2. `code==2` 时弹 layer：`你正在移动端作答此份测试，是否切换到PC端继续作答。`，点“切换到PC端”后跳转。
  3. 正常跳转 `p + "&sign=" + data.rs.sign`。
- 测试分析入口：`a[onclick*="examDetail("]`，参数 `(school_id, class_id, stu_id, homework_id, forwardUrl)`。
- 状态列取值：`未提交`、`进行中`、`已结束`；提交成功后操作列为 `/`、状态显示 `进行中`（等待批阅/公布成绩）。

## 2. 作答页结构

- 顶栏倒计时：`#daojishi`；答题卡：`#datika ul.tihao li`，已答 class 含 `xn`，未答含 `nx`。
- 题组容器：`.itest-ques-set`（一份 45 题测试为 28 个 set：20 单选 set + 2 阅读 set + 1 选词 set + 5 翻译 set）。
- 所有输入控件带 `qindex`、`qid`、`qsubindex`、`qsubsubindex`、`qoo="[0,1,2,3]"`。
- 题型容器：
  - 单选/多选/翻译外框：`.itest-danxuan > .css-danxuan.row`。
  - 阅读：`.itest-read`，文章 `.article`，多个问题共用一个 set（每篇 5 个 qindex）。
  - 15选10：`.itest-15xuan10`，词库 `.xuanxian-list li` 文本形如 `A) threatening`，文章 `.xxcontent`，空为 `input.blankinput[qtype="309"][validaterole="1_[^A-Z]"]`（限 1 个大写字母）。
  - 半句翻译：`.itest-danxuan` 内 `input.blankinput[qtype="113"]`（自由文本）。
- 选项输入：
  - Unit 7 单选一栏实际为 `input[type=checkbox]`（每题仍需只选一个，不能同时勾多个）。
  - Unit 5 单选与阅读为 `input[type=radio]`。
  - 选项 `value` 为 `0..3` 对应 A..D；label 文本形如 `A. not to mention`。
- 听力资源：`.itest-hear-reslist span` 内嵌 JSON 字符串数组，如 `["正文音频","15","question","题干音频", ...]`；`"15"`、`"question"` 是分隔标记，不是 URL。

## 3. 事件与保存

- 页面脚本 `answer-comm-ques-action.js`：
  - `_parseUserSimpleAnswerClick` 给 `input[type=radio]` / `input[type=checkbox]` 绑 click → 调用 `ITest.Answer.submitUserAnswer`。
  - `input[type=text]` 绑 `keyup` → 提交答案；`init15xuan10Action` 也给 15选10 输入绑 `keyup`。
  - 校验事件：`div.itest-section input` 的 `keyup`/`blur` 会按 `validaterole` 截断/转大写。
- `paper-answer-fltrp.js`：
  - 每 60 秒自动 `paperSubmit(3)` 缓存（`act=cache`）。
  - 底部 `#submit-answer` 点击 → `paperSubmit(1)` → layer.confirm “您确定要提交吗? 交卷后无法返回继续答题或修改。” →
    POST `#submitAnswerForm[action]`（`act=save`）→ 成功弹 layer “试卷提交成功！” → `obj.msg` 为列表页 URL。
  - 失败弹窗含“试卷提交失败，请重新提交！”或“错误：...”。

## 4. 脚本侧的约束

- 填写文本：`locator.fill(value)` 后必须 `dispatch_event("keyup")`；否则不会触发保存。
- 选择题：必须真实 click；checkbox 组在点目标前先点掉已选中的其他项。
- 提交前必须确认 `#datika li.xn` 数 == `#datika li` 总数且 `nx == 0`。
- 测试有倒计时与“只记录第一次得分”风险，提交前必须人工确认（CLI 等待输入 y）。
- 不直接伪造 `sign` 或接口请求；登录态失效/验证码由用户手动处理。
