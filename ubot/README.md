# ubot · U 校园旧版自动化模块

## 职责

本机专用 Chrome + Playwright 控制，完成 U 校园旧版作业/测试扫描、题目解析、答案求解、页面填写/校验/提交，以及自学课程刷时长。

## 本地启动

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
make test       # 30 个单测
make lint
make build
cp etc/ubot.example.yaml ~/.config/ubot/config.yaml
.venv/bin/python -m ubot set-key   # 写入 ~/.config/ubot/config.yaml 的 ai.api_key
.venv/bin/python -m ubot doctor
.venv/bin/python -m ubot login
```

## 验证命令

```bash
make test      # pytest -q
make lint      # ruff check
make build     # compileall
```

## 依赖契约

- `contract -> ../ubot-contract`：题目/答案/任务字段见 `contract/*.schema.json`
- 业务语义：`docs/03-业务语义.md`
- 详细设计：`docs/04-详细设计-ubot.md`
