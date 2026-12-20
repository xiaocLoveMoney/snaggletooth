"""听力资源下载与本地 Whisper 转写。"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from ubot.config import AudioConfig
from ubot.models import Question
from ubot.state import StateStore

LOGGER = logging.getLogger(__name__)
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac", ".mp4", ".webm"}
DEFAULT_EXTENSION = ".mp3"
TRANSCRIBE_TIMEOUT_SECONDS = 1800
CACHE_KEY_PREFIX = "transcript:"
DOWNLOAD_TIMEOUT_SECONDS = 60
OK_STATUS = 200


class ListeningError(RuntimeError):
    """音频下载或转写失败。"""


class WhisperTranscriber:
    """调用独立 venv 里的 mlx_whisper 脚本。"""

    def __init__(self, config: AudioConfig, script_path: Path, state: StateStore | None = None) -> None:
        self.config = config
        self.script_path = script_path
        self.state = state

    def transcribe(self, audio_path: Path) -> str:
        """转写单个音频；按内容哈希缓存。"""
        data = audio_path.read_bytes()
        if not data:
            raise ListeningError(f"音频文件为空: {audio_path}")
        digest = hashlib.sha256(data + self.config.whisper_model.encode()).hexdigest()
        cache_key = f"{CACHE_KEY_PREFIX}{digest}"
        if self.state is not None:
            cached = self.state.cache_get(cache_key)
            if cached is not None:
                return cached
        python_path = Path(self.config.whisper_python).expanduser()
        if not python_path.exists():
            raise ListeningError(
                f"Whisper Python 不存在: {python_path}; 请按 listening-homework 技能创建 venv 或改 audio.whisper_python"
            )
        if not self.script_path.exists():
            raise ListeningError(f"Whisper 桥接脚本不存在: {self.script_path}")
        command = [
            str(python_path),
            str(self.script_path),
            str(audio_path),
            "--model",
            self.config.whisper_model,
            "--lang",
            self.config.language,
        ]
        LOGGER.info("本地 Whisper 转写: %s", audio_path.name)
        try:
            completed = subprocess.run(  # noqa: S603 - 参数为本地受控路径
                command,
                capture_output=True,
                text=True,
                timeout=TRANSCRIBE_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ListeningError(f"Whisper 执行失败: {exc}") from exc
        if completed.returncode != 0:
            message = (completed.stderr or completed.stdout).strip()[:500]
            raise ListeningError(f"Whisper 转写失败: {message}")
        text = completed.stdout.strip()
        if not text:
            raise ListeningError(f"Whisper 返回空转写: {audio_path}")
        if self.state is not None:
            self.state.cache_set(cache_key, text)
        return text


def _extension_for_url(url: str) -> str:
    suffix = Path(unquote(urlparse(url).path)).suffix.lower()
    if suffix in AUDIO_EXTENSIONS:
        return suffix
    guessed = mimetypes.guess_extension(suffix) if suffix else None
    if guessed in AUDIO_EXTENSIONS:
        return guessed
    return DEFAULT_EXTENSION


def download_audio(page: Any, url: str, cache_dir: Path) -> Path:
    """复用页面登录态下载音频并缓存到磁盘。"""
    if not url.startswith(("http://", "https://")):
        raise ListeningError(f"不支持的音频 URL: {url}")
    digest = hashlib.sha256(url.encode()).hexdigest()[:32]
    target = cache_dir / "audio" / f"{digest}{_extension_for_url(url)}"
    if target.exists() and target.stat().st_size > 0:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    request = getattr(page, "request", None)
    try:
        if request is not None:
            response = request.get(url, timeout=DOWNLOAD_TIMEOUT_SECONDS * 1000)
            status = response.status
            body = response.body()
        else:
            import httpx

            response = httpx.get(url, timeout=DOWNLOAD_TIMEOUT_SECONDS)
            status = response.status_code
            body = response.content
    except Exception as exc:
        raise ListeningError(f"下载音频失败: {url}: {exc}") from exc
    if status != OK_STATUS:
        raise ListeningError(f"下载音频失败 HTTP {status}: {url}")
    if not body:
        raise ListeningError(f"下载音频为空: {url}")
    target.write_bytes(body)
    return target


def attach_transcripts(
    page: Any,
    questions: list[Question],
    transcriber: WhisperTranscriber,
    cache_dir: Path,
) -> dict[int, str]:
    """给听力题填充 transcript；失败的题由调用方标记复核。"""
    url_to_text: dict[str, str] = {}
    results: dict[int, str] = {}
    for question in questions:
        if not question.audio_urls:
            continue
        texts: list[str] = []
        for url in question.audio_urls:
            if url not in url_to_text:
                audio_path = download_audio(page, url, cache_dir)
                url_to_text[url] = transcriber.transcribe(audio_path)
            texts.append(url_to_text[url])
        transcript = " ".join(texts).strip()
        question.transcript = transcript
        results[question.question_index] = transcript
    return results
