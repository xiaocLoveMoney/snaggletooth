"""口语题：TTS 生成音频 + Chrome 假麦克风参数 + 页面录制辅助。"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)
SAY_BINARY = "say"
AFCONVERT_BINARY = "afconvert"
DEFAULT_VOICE = "Tingting"
TTS_TIMEOUT_SECONDS = 120
RECORDING_WAIT_SECONDS = 3
UPLOAD_WAIT_MS = 30_000
START_RECORD_SELECTORS = (
    "button:has-text('录音')",
    "button:has-text('开始录音')",
    "button:has-text('开始作答')",
    "[class*='record'] button",
    "[class*='record']",
)
STOP_RECORD_SELECTORS = (
    "button:has-text('停止')",
    "button:has-text('结束录音')",
    "button:has-text('完成')",
    "[class*='stop-record']",
)


class SpeakingError(RuntimeError):
    """口语题录制/TTS 失败。"""


def generate_tts_audio(text: str, output_wav: Path, voice: str = DEFAULT_VOICE) -> Path:
    """用 macOS say + afconvert 生成 16kHz PCM wav。"""
    if not text.strip():
        raise SpeakingError("口语文本为空")
    say_path = shutil.which(SAY_BINARY)
    convert_path = shutil.which(AFCONVERT_BINARY)
    if not say_path or not convert_path:
        raise SpeakingError("缺少 macOS say/afconvert，无法生成口语音频")
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    temp_aiff = output_wav.with_suffix(".aiff")
    try:
        say_result = subprocess.run(  # noqa: S603 - 固定系统工具
            [say_path, "-v", voice, "-o", str(temp_aiff), text],
            capture_output=True,
            text=True,
            timeout=TTS_TIMEOUT_SECONDS,
            check=False,
        )
        if say_result.returncode != 0:
            raise SpeakingError(f"say 失败: {say_result.stderr.strip()[:300]}")
        convert_result = subprocess.run(  # noqa: S603 - 固定系统工具
            [convert_path, "-f", "WAVE", "-d", "LEI16@16000", str(temp_aiff), str(output_wav)],
            capture_output=True,
            text=True,
            timeout=TTS_TIMEOUT_SECONDS,
            check=False,
        )
        if convert_result.returncode != 0:
            raise SpeakingError(f"afconvert 失败: {convert_result.stderr.strip()[:300]}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SpeakingError(f"生成 TTS 音频失败: {exc}") from exc
    finally:
        temp_aiff.unlink(missing_ok=True)
    if not output_wav.exists() or output_wav.stat().st_size == 0:
        raise SpeakingError(f"TTS 输出为空: {output_wav}")
    return output_wav


def build_fake_media_args(audio_wav: Path) -> tuple[str, ...]:
    """Chrome 启动参数：假录音设备，用指定 wav 作为麦克风输入。"""
    return (
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={audio_wav.expanduser().resolve()}",
    )


def _first_visible(page: Any, selectors: tuple[str, ...]) -> Any | None:
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if locator.count() > 0 and locator.is_visible():
                return locator
        except Exception:
            continue
    return None


def record_speaking_answer(page: Any, answer_text: str, wav_path: Path, voice: str = DEFAULT_VOICE) -> bool:
    """口语录制通用尝试：生成 TTS -> 点击开始/停止 -> 等待上传。

    旧版 U 校园的口语题型差异较大，入口选择器需按实际页面调整；
    找不到控件时返回 False，交给调用方标记人工处理。
    """
    generate_tts_audio(answer_text, wav_path, voice=voice)
    start = _first_visible(page, START_RECORD_SELECTORS)
    if start is None:
        LOGGER.warning("未找到口语开始录音控件，需按实际页面适配")
        return False
    start.click()
    page.wait_for_timeout(RECORDING_WAIT_SECONDS * 1000)
    stop = _first_visible(page, STOP_RECORD_SELECTORS)
    if stop is None:
        LOGGER.warning("未找到口语停止录音控件，需按实际页面适配")
        return False
    stop.click()
    page.wait_for_timeout(RECORDING_WAIT_SECONDS * 1000)
    return True
