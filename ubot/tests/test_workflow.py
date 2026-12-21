"""流程策略、TTS 参数与缓存辅助测试。"""

from __future__ import annotations

from pathlib import Path

from ubot.config import _parse_config
from ubot.models import AnswerDraft, AnswerKind, Option, Question, QuestionType, TaskKind
from ubot.solver.speaking import build_fake_media_args
from ubot.workflow import format_answers, should_require_confirmation


def test_confirmation_policy() -> None:
    config = _parse_config({})
    assert should_require_confirmation(TaskKind.EXAM, config) is True
    assert should_require_confirmation(TaskKind.HOMEWORK, config) is False


def test_confirmation_policy_override() -> None:
    config = _parse_config(
        {
            "policy": {
                "homework_auto_submit": False,
                "exam_require_confirm": False,
            }
        }
    )
    assert should_require_confirmation(TaskKind.EXAM, config) is False
    assert should_require_confirmation(TaskKind.HOMEWORK, config) is True


def test_format_answers_maps_option_label() -> None:
    question = Question(
        question_index=1,
        question_type=QuestionType.SINGLE_CHOICE,
        options=[Option(value="1", label="B", text="not to mention")],
    )
    answer = AnswerDraft(
        question_index=1, kind=AnswerKind.CHOICE, value="1", confidence=0.92, evidence="not to mention"
    )
    text = format_answers([question], {1: answer})
    assert "B (not to mention)" in text
    assert "conf=0.92" in text


def test_fake_media_args(tmp_path: Path) -> None:
    wav = tmp_path / "speak.wav"
    args = build_fake_media_args(wav)
    assert "--use-fake-ui-for-media-stream" in args
    assert "--use-fake-device-for-media-stream" in args
    assert any(item.startswith("--use-file-for-fake-audio-capture=") for item in args)
