"""配置加载与校验测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ubot.config import ConfigError, _parse_config, load_config


def test_default_config() -> None:
    config = _parse_config({})
    assert config.browser.debug_port == 9222
    assert config.policy.max_concurrency == 1
    assert config.ai.model
    assert "api_key" not in config.sanitized_dict()["ai"]


def test_load_yaml(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "browser:\n  debug_port: 9333\n  visible: false\n"
        "ai:\n  model: test-model\n"
        "policy:\n  exam_require_confirm: true\n",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.browser.debug_port == 9333
    assert config.browser.visible is False
    assert config.ai.model == "test-model"


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "missing.yaml")
    assert config.browser.debug_port == 9222


def test_unknown_section_rejected() -> None:
    with pytest.raises(ConfigError):
        _parse_config({"unknown": {}})


def test_unknown_browser_key_rejected() -> None:
    with pytest.raises(ConfigError):
        _parse_config({"browser": {"nope": 1}})


def test_port_and_concurrency_validation() -> None:
    with pytest.raises(ConfigError):
        _parse_config({"browser": {"debug_port": 80}})
    with pytest.raises(ConfigError):
        _parse_config({"policy": {"max_concurrency": 2}})
    with pytest.raises(ConfigError):
        _parse_config({"ai": {"temperature": 5}})


def test_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    config = _parse_config({})
    monkeypatch.delenv(config.ai.api_key_env, raising=False)
    with pytest.raises(ConfigError):
        config.ai.resolve_api_key()
    monkeypatch.setenv(config.ai.api_key_env, "sk-test")
    assert config.ai.resolve_api_key() == "sk-test"


def test_bad_yaml_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("browser: [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
