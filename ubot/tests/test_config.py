"""配置加载与校验测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ubot.config import ConfigError, _parse_config, load_config, save_api_key_to_config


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
                "api_key": "sk-config",
                "api_key_file": str(key_file),
                "api_key_env": "UBOT_TEST_API_KEY",
            }
        }
    )
    monkeypatch.setenv("UBOT_TEST_API_KEY", "sk-env")
    assert config.ai.resolve_api_key() == "sk-config"
    assert config.ai.api_key_source() == "配置文件 ai.api_key"
    config_without_inline = _parse_config(
        {"ai": {"api_key": "", "api_key_file": str(key_file), "api_key_env": "UBOT_TEST_API_KEY"}}
    )
    assert config_without_inline.ai.resolve_api_key() == "sk-env"
    key_file.write_text("sk-file\n", encoding="utf-8")
    key_file.chmod(0o600)
    assert config_without_inline.ai.resolve_api_key() == "sk-file"
    assert config_without_inline.ai.api_key_source().startswith("本地密钥文件")
    monkeypatch.delenv("UBOT_TEST_API_KEY", raising=False)
    key_file.unlink()
    with pytest.raises(ConfigError):
        config_without_inline.ai.resolve_api_key()


def test_api_key_file_permissions_enforced(tmp_path: Path) -> None:
    key_file = tmp_path / "api_key"
    key_file.write_text("sk-file\n", encoding="utf-8")
    key_file.chmod(0o644)
    config = _parse_config({"ai": {"api_key_file": str(key_file)}})
    with pytest.raises(ConfigError, match="权限过宽"):
        config.ai.read_file_api_key()


def test_store_api_key_file(tmp_path: Path) -> None:
    key_file = tmp_path / "secrets" / "api_key"
    config = _parse_config({"ai": {"api_key_file": str(key_file)}})
    path = config.ai.store_file_api_key("sk-stored")
    assert path == key_file
    assert key_file.stat().st_mode & 0o777 == 0o600
    assert config.ai.resolve_api_key() == "sk-stored"
    assert "sk-stored" not in str(config.sanitized_dict())


def test_save_api_key_to_config(tmp_path: Path) -> None:
    config_path = tmp_path / "ubot" / "config.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("ai:\n  model: test-model\n", encoding="utf-8")
    save_api_key_to_config(config_path, "sk-saved")
    assert config_path.stat().st_mode & 0o777 == 0o600
    saved = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert saved["ai"]["api_key"] == "sk-saved"
    assert saved["ai"]["model"] == "test-model"
    loaded = load_config(config_path)
    assert loaded.ai.resolve_api_key() == "sk-saved"
    assert "sk-saved" not in str(loaded.sanitized_dict())
    config_path.chmod(0o644)
    with pytest.raises(ConfigError, match="权限过宽"):
        load_config(config_path)


def test_bad_yaml_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("browser: [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
