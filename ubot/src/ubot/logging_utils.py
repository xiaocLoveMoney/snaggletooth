"""日志初始化与脱敏。"""

from __future__ import annotations

import logging
import re
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Final

LOG_FORMAT: Final = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LOG_DATE_FORMAT: Final = "%Y-%m-%d %H:%M:%S"
LOG_BACKUP_DAYS: Final = 30
LOG_FILE_NAME: Final = "ubot.log"
PHONE_PATTERN: Final = re.compile(r"(?<!\d)(1\d{2})\d{4}(\d{4})(?!\d)")
ID_PATTERN: Final = re.compile(r"(?<!\d)(\d{6})\d{8}(\d{4})(?!\d)")
SECRET_QUERY_PATTERN: Final = re.compile(r"((?:sign|token|openId|password)=)[^&\s]+", re.IGNORECASE)


def redact_text(text: str) -> str:
    """日志脱敏：手机号、身份证、查询参数里的 token/sign。"""
    text = SECRET_QUERY_PATTERN.sub(r"\1***", text)
    text = PHONE_PATTERN.sub(r"\1****\2", text)
    text = ID_PATTERN.sub(r"\1********\2", text)
    return text


class RedactFilter(logging.Filter):
    """在输出前对整条日志脱敏。"""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact_text(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging(log_dir: Path, verbose: bool = False) -> None:
    """配置控制台 + 按天滚动文件日志（保留 30 天）。"""
    log_dir.mkdir(parents=True, exist_ok=True)
    level = logging.DEBUG if verbose else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
    redact_filter = RedactFilter()

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redact_filter)
    root.addHandler(stream_handler)

    file_handler = TimedRotatingFileHandler(
        log_dir / LOG_FILE_NAME,
        when="midnight",
        backupCount=LOG_BACKUP_DAYS,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redact_filter)
    root.addHandler(file_handler)
