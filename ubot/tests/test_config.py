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


def test_api_key_resolution_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key_file = tmp_path / "api_key"
    config = _parse_config(
        {
            "ai": {
                "keychain_service": "",
                "api_key_file": str(key_file),
                "api_key_env": "UBOT_TEST_API_KEY",
            }
        }
    )
    monkeypatch.delenv("UBOT_TEST_API_KEY", raising=False)
    with pytest.raises(ConfigError):
        config.ai.resolve_api_key()
    monkeypatch.setenv("UBOT_TEST_API_KEY", "sk-env")
    assert config.ai.resolve_api_key() == "sk-env"
    key_file.write_text("sk-file\n", encoding="utf-8")
    key_file.chmod(0o600)
    assert config.ai.resolve_api_key() == "sk-file"
    assert config.ai.api_key_source().startswith("本地密钥文件")
    from ubot.config import AiConfig

    monkeypatch.setattr(AiConfig, "read_keychain_api_key", lambda self: "sk-keychain")
    assert config.ai.resolve_api_key() == "sk-keychain"
    assert config.ai.api_key_source() == "macOS 钥匙串"


def test_api_key_file_permissions_enforced(tmp_path: Path) -> None:
    key_file = tmp_path / "api_key"
    key_file.write_text("sk-file\n", encoding="utf-8")
    key_file.chmod(0o644)
    config = _parse_config({"ai": {"keychain_service": "", "api_key_file": str(key_file)}})
    with pytest.raises(ConfigError, match="权限过宽"):
        config.ai.read_file_api_key()


def test_store_api_key_file(tmp_path: Path) -> None:
    key_file = tmp_path / "secrets" / "api_key"
    config = _parse_config({"ai": {"keychain_service": "", "api_key_file": str(key_file)}})
    storage = config.ai.store_api_key("sk-stored", storage="file")
    assert storage == "file"
    assert key_file.stat().st_mode & 0o777 == 0o600
    assert key_file.parent.stat().st_mode & 0o777 == 0o700
    assert config.ai.resolve_api_key() == "sk-stored"
    assert "sk-stored" not in str(config.sanitized_dict())


def test_bad_yaml_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("browser: [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
