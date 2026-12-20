PY := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)
RUFF := $(shell if [ -x .venv/bin/ruff ]; then echo .venv/bin/ruff; else echo ruff; fi)

.PHONY: run test build lint

run:
	$(PY) -m ubot --help

test:
	$(PY) -m pytest -q

build:
	$(PY) -m compileall -q src scripts

lint:
	@if command -v $(RUFF) >/dev/null 2>&1 || [ -x .venv/bin/ruff ]; then $(RUFF) check src tests scripts; else echo "lint: ruff 未安装, 跳过"; fi
