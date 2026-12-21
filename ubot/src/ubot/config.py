"""全局配置加载与校验。

配置只放非敏感项；API key 优先 macOS 钥匙串或权限 600 的本地文件，环境变量仅兜底。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]
LOCAL_STATE_DIR = PROJECT_ROOT / ".ubot"
DEFAULT_CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DEFAULT_USER_DATA_DIR = str(LOCAL_STATE_DIR / "chrome-profile")
DEFAULT_DATA_DIR = str(LOCAL_STATE_DIR / "data")
DEFAULT_DEBUG_PORT = 9222
MIN_DEBUG_PORT = 1024
MAX_DEBUG_PORT = 65535
DEFAULT_AI_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_API_KEY_ENV = "UBOT_API_KEY"
DEFAULT_API_KEY_FILE = str(LOCAL_STATE_DIR / "api_key")
KEY_FILE_MODE = 0o600
INSECURE_MODE_MASK = 0o077
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT_SECONDS = 90
DEFAULT_MIN_CONFIDENCE = 0.6
DEFAULT_WHISPER_PYTHON = "~/.local/share/listening-homework/venv/bin/python"
DEFAULT_WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"
DEFAULT_TTS_VOICE = "Tingting"
DEFAULT_STUDY_DWELL_SECONDS = 30
DEFAULT_STUDY_POLL_SECONDS = 2
DEFAULT_STUDY_MAX_ITEMS = 50
DEFAULT_STUDY_PLAYBACK_RATE = 1.0
CONFIG_ENV = "UBOT_CONFIG"
DEFAULT_CONFIG_PATH = str(PROJECT_ROOT / "config.yaml")


class ConfigError(ValueError):
    """配置不合法。"""


@dataclass(frozen=True)
class BrowserConfig:
    """Chrome/CDP 配置。"""

    chrome_path: str = DEFAULT_CHROME_PATH
    user_data_dir: str = DEFAULT_USER_DATA_DIR
    debug_port: int = DEFAULT_DEBUG_PORT
    visible: bool = True
    extra_args: tuple[str, ...] = ()

    @property
    def resolved_user_data_dir(self) -> Path:
        """展开 ~ 后的配置目录。"""
        return Path(self.user_data_dir).expanduser()


@dataclass(frozen=True)
class AiConfig:
    """OpenAI 兼容接口配置。"""

    base_url: str = DEFAULT_AI_BASE_URL
    api_key: str = ""
    api_key_env: str = DEFAULT_API_KEY_ENV
    api_key_file: str = DEFAULT_API_KEY_FILE
    model: str = DEFAULT_MODEL
    vision_model: str = ""
    temperature: float = 0.1
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS

    @property
    def resolved_api_key_file(self) -> Path:
        """展开 ~ 后的本地密钥文件路径。"""
        return Path(self.api_key_file).expanduser()

    def read_file_api_key(self) -> str | None:
        """从本地密钥文件读取 API key；权限过宽或属主不符时报错。"""
        path = self.resolved_api_key_file
        try:
            path.stat()
        except FileNotFoundError:
            return None
        _ensure_private_file(path, "密钥文件")
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ConfigError(f"读取密钥文件 {path} 失败: {exc}") from exc
        return value or None

    def resolve_api_key(self) -> str:
        """按 配置文件 ai.api_key → 本地密钥文件 → 环境变量的顺序解析 API key。

        缺失或文件权限不安全时抛出 ConfigError。
        """
        config_value = self.api_key.strip()
        if config_value:
            return config_value
        file_value = self.read_file_api_key()
        if file_value:
            return file_value
        env_value = os.environ.get(self.api_key_env, "").strip()
        if env_value:
            return env_value
        raise ConfigError(
            f"未找到 API key：请运行 `python -m ubot set-key` 写入配置文件 {default_config_path()} 的 ai.api_key 字段"
        )

    def api_key_source(self) -> str:
        """返回当前 API key 来源，不暴露密钥本身；未配置时返回空串。"""
        if self.api_key.strip():
            return "配置文件 ai.api_key"
        if self.read_file_api_key():
            return f"本地密钥文件 {self.resolved_api_key_file}"
        if os.environ.get(self.api_key_env, "").strip():
            return f"环境变量 {self.api_key_env}"
        return ""

    def store_file_api_key(self, api_key: str) -> Path:
        """保存 API key 到权限为 600 的本地密钥文件。"""
        normalized = api_key.strip()
        if not normalized:
            raise ConfigError("API key 不能为空")
        path = self.resolved_api_key_file
        _atomic_write_private(path, normalized + "\n")
        return path


@dataclass(frozen=True)
class AudioConfig:
    """Whisper 与 TTS 配置。"""

    whisper_python: str = DEFAULT_WHISPER_PYTHON
    whisper_model: str = DEFAULT_WHISPER_MODEL
    language: str = "en"
    tts_voice: str = DEFAULT_TTS_VOICE


@dataclass(frozen=True)
class PolicyConfig:
    """提交与人工确认策略，见 Ruling-5。"""

    homework_auto_submit: bool = True
    exam_require_confirm: bool = True
    min_confidence: float = DEFAULT_MIN_CONFIDENCE
    max_concurrency: int = 1


@dataclass(frozen=True)
class WebConfig:
    """U 校园页面入口。"""

    base_url: str = "https://u.unipus.cn"
    default_index_url: str = ""
    login_url: str = "https://u.unipus.cn/"


@dataclass(frozen=True)
class StudyConfig:
    """自学课程刷时长配置。"""

    dwell_seconds: int = DEFAULT_STUDY_DWELL_SECONDS
    poll_seconds: int = DEFAULT_STUDY_POLL_SECONDS
    max_items: int = DEFAULT_STUDY_MAX_ITEMS
    playback_rate: float = DEFAULT_STUDY_PLAYBACK_RATE
    next_selectors: tuple[str, ...] = (
        ".next",
        ".btn-next",
        "[class*='next']",
        "text=下一节",
        "text=下一页",
        "text=Next",
    )


@dataclass(frozen=True)
class AppConfig:
    """应用总配置。"""

    data_dir: str = DEFAULT_DATA_DIR
    browser: BrowserConfig = field(default_factory=BrowserConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    web: WebConfig = field(default_factory=WebConfig)
    study: StudyConfig = field(default_factory=StudyConfig)

    @property
    def data_path(self) -> Path:
        """数据目录绝对路径。"""
        return Path(self.data_dir).expanduser()

    @property
    def db_path(self) -> Path:
        """SQLite 状态库路径。"""
        return self.data_path / "ubot.sqlite"

    @property
    def cache_dir(self) -> Path:
        """缓存目录。"""
        return self.data_path / "cache"

    @property
    def log_dir(self) -> Path:
        """日志目录。"""
        return self.data_path / "logs"

    def sanitized_dict(self) -> dict[str, Any]:
        """可打印配置（不含任何密钥值）。"""
        data = asdict(self)
        data["ai"].pop("api_key", None)
        return data


def _ensure_private_file(path: Path, label: str) -> None:
    stat_result = path.stat()
    if stat_result.st_uid != os.getuid():
        raise ConfigError(f"{label} {path} 属主不是当前用户")
    if stat_result.st_mode & INSECURE_MODE_MASK:
        raise ConfigError(f"{label} {path} 权限过宽，请执行 chmod 600 {path}")


def _atomic_write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, KEY_FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            descriptor = -1
        os.replace(temp_name, path)
        path.chmod(KEY_FILE_MODE)
    except OSError as exc:
        raise ConfigError(f"写入 {path} 失败: {exc}") from exc
    finally:
        if descriptor != -1:
            os.close(descriptor)
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"配置节 {name} 必须是映射")
    return value


def _filter_fields(cls: type[Any], raw: dict[str, Any]) -> dict[str, Any]:
    names = {item.name for item in fields(cls)}
    unknown = set(raw) - names
    if unknown:
        raise ConfigError(f"{cls.__name__} 存在未知配置项: {', '.join(sorted(unknown))}")
    return {key: raw[key] for key in raw}


def _as_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
    raise ConfigError(f"{name} 必须是布尔值")


def _as_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name} 必须是整数")
    return value


def _as_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{name} 必须是数值")
    return float(value)


def _as_str_tuple(value: Any, name: str) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    raise ConfigError(f"{name} 必须是字符串或字符串列表")


def _build_browser(raw: dict[str, Any]) -> BrowserConfig:
    data = _filter_fields(BrowserConfig, raw)
    if "extra_args" in data:
        data["extra_args"] = _as_str_tuple(data["extra_args"], "browser.extra_args")
    if "visible" in data:
        data["visible"] = _as_bool(data["visible"], "browser.visible")
    config = BrowserConfig(**data)
    if not MIN_DEBUG_PORT <= config.debug_port <= MAX_DEBUG_PORT:
        raise ConfigError(f"browser.debug_port 必须在 {MIN_DEBUG_PORT}-{MAX_DEBUG_PORT} 之间")
    if not config.chrome_path:
        raise ConfigError("browser.chrome_path 不能为空")
    if not config.user_data_dir:
        raise ConfigError("browser.user_data_dir 不能为空")
    return config


def _build_ai(raw: dict[str, Any]) -> AiConfig:
    data = _filter_fields(AiConfig, raw)
    if "api_key" in data and not isinstance(data["api_key"], str):
        raise ConfigError("ai.api_key 必须是字符串")
    if "temperature" in data:
        data["temperature"] = _as_float(data["temperature"], "ai.temperature")
    if "timeout_seconds" in data:
        data["timeout_seconds"] = _as_int(data["timeout_seconds"], "ai.timeout_seconds")
    config = AiConfig(**data)
    if not 0 <= config.temperature <= 2:
        raise ConfigError("ai.temperature 必须在 0-2 之间")
    if config.timeout_seconds <= 0:
        raise ConfigError("ai.timeout_seconds 必须大于 0")
    if not config.base_url.startswith(("http://", "https://")):
        raise ConfigError("ai.base_url 必须以 http:// 或 https:// 开头")
    if not config.model:
        raise ConfigError("ai.model 不能为空")
    return config


def _build_audio(raw: dict[str, Any]) -> AudioConfig:
    data = _filter_fields(AudioConfig, raw)
    config = AudioConfig(**data)
    if not config.whisper_python:
        raise ConfigError("audio.whisper_python 不能为空")
    if not config.whisper_model:
        raise ConfigError("audio.whisper_model 不能为空")
    return config


def _build_policy(raw: dict[str, Any]) -> PolicyConfig:
    data = _filter_fields(PolicyConfig, raw)
    for key in ("homework_auto_submit", "exam_require_confirm"):
        if key in data:
            data[key] = _as_bool(data[key], f"policy.{key}")
    if "min_confidence" in data:
        data["min_confidence"] = _as_float(data["min_confidence"], "policy.min_confidence")
    if "max_concurrency" in data:
        data["max_concurrency"] = _as_int(data["max_concurrency"], "policy.max_concurrency")
    config = PolicyConfig(**data)
    if not 0 <= config.min_confidence <= 1:
        raise ConfigError("policy.min_confidence 必须在 0-1 之间")
    if config.max_concurrency != 1:
        raise ConfigError("policy.max_concurrency 仅支持 1（单账号单线程，见 Ruling-6）")
    return config


def _build_web(raw: dict[str, Any]) -> WebConfig:
    data = _filter_fields(WebConfig, raw)
    return WebConfig(**data)


def _build_study(raw: dict[str, Any]) -> StudyConfig:
    data = _filter_fields(StudyConfig, raw)
    for key in ("dwell_seconds", "poll_seconds", "max_items"):
        if key in data:
            data[key] = _as_int(data[key], f"study.{key}")
    if "playback_rate" in data:
        data["playback_rate"] = _as_float(data["playback_rate"], "study.playback_rate")
    if "next_selectors" in data:
        data["next_selectors"] = _as_str_tuple(data["next_selectors"], "study.next_selectors")
    config = StudyConfig(**data)
    if config.dwell_seconds < 0 or config.poll_seconds <= 0 or config.max_items <= 0:
        raise ConfigError("study 的 dwell_seconds/poll_seconds/max_items 不合法")
    if not 0.5 <= config.playback_rate <= 4:
        raise ConfigError("study.playback_rate 必须在 0.5-4 之间")
    return config


def _parse_config(data: dict[str, Any]) -> AppConfig:
    if not isinstance(data, dict):
        raise ConfigError("配置文件顶层必须是映射")
    allowed = {"data_dir", "browser", "ai", "audio", "policy", "web", "study"}
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"存在未知配置节: {', '.join(sorted(unknown))}")
    data_dir = data.get("data_dir", DEFAULT_DATA_DIR)
    if not isinstance(data_dir, str) or not data_dir:
        raise ConfigError("data_dir 必须是非空字符串")
    return AppConfig(
        data_dir=data_dir,
        browser=_build_browser(_section(data, "browser")),
        ai=_build_ai(_section(data, "ai")),
        audio=_build_audio(_section(data, "audio")),
        policy=_build_policy(_section(data, "policy")),
        web=_build_web(_section(data, "web")),
        study=_build_study(_section(data, "study")),
    )


def default_config_path() -> Path:
    """默认配置路径，可用 UBOT_CONFIG 覆盖。"""
    env_path = os.environ.get(CONFIG_ENV, "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path(DEFAULT_CONFIG_PATH).expanduser()


def load_config(path: Path | None = None) -> AppConfig:
    """从 YAML 读取配置；文件不存在时返回默认配置。"""
    config_path = path.expanduser() if path else default_config_path()
    if not config_path.exists():
        return _parse_config({})
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败: {config_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("配置文件顶层必须是映射")
    ai_raw = raw.get("ai")
    if isinstance(ai_raw, dict) and str(ai_raw.get("api_key") or "").strip():
        _ensure_private_file(config_path, "配置文件")
    return _parse_config(raw)


def save_api_key_to_config(config_path: Path, api_key: str) -> Path:
    """把 API key 写入 YAML 配置的 ai.api_key 字段，并强制文件权限为 600。"""
    normalized = api_key.strip()
    if not normalized:
        raise ConfigError("API key 不能为空")
    path = config_path.expanduser()
    raw: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"YAML 解析失败: {path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ConfigError("配置文件顶层必须是映射")
        raw = loaded
    ai_raw = raw.get("ai")
    if ai_raw is None:
        ai_raw = {}
        raw["ai"] = ai_raw
    if not isinstance(ai_raw, dict):
        raise ConfigError("配置节 ai 必须是映射")
    ai_raw["api_key"] = normalized
    _parse_config(raw)
    _atomic_write_private(path, yaml.safe_dump(raw, allow_unicode=True, sort_keys=False))
    return path
