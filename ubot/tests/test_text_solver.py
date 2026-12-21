"""文本题求解与缓存/约束测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ubot.config import AppConfig, _parse_config
from ubot.models import AnswerKind, Option, Question, QuestionType
from ubot.solver.text_solver import solve_text_questions
from ubot.state import StateStore


class FakeLlm:
    """按 task 返回预设 JSON，并记录调用次数。"""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = responses
        self.calls = 0

    def chat_json(self, system: str, user_content: str | list[dict[str, Any]], *, model: str | None = None) -> Any:
        assert system
        assert model is None or isinstance(model, str)
        response = self.responses[self.calls]
        self.calls += 1
        return response


def _config() -> AppConfig:
    return _parse_config({})


def _question(q_index: int, q_type: QuestionType, **kwargs: Any) -> Question:
    options = kwargs.pop("options", [])
    return Question(question_index=q_index, question_type=q_type, options=options, **kwargs)


def _opt(value: str, label: str, text: str) -> Option:
    return Option(value=value, label=label, text=text)


def test_choice_answer_maps_label_to_value_and_confidence() -> None:
    q1 = _question(1, QuestionType.SINGLE_CHOICE, stem="pick", options=[_opt("0", "A", "no"), _opt("1", "B", "yes")])
    q2 = _question(2, QuestionType.SINGLE_CHOICE, stem="pick2", options=[_opt("0", "A", "x"), _opt("1", "B", "y")])
    fake = FakeLlm(
        [
            {
                "answers": [
                    {"question_index": 1, "answer": "B", "confidence": 0.9, "evidence": "fits"},
                    {"question_index": 2, "answer": "A", "confidence": 0.2, "evidence": "unsure"},
                ]
            }
        ]
    )
    answers = solve_text_questions([q1, q2], fake, _config())
    assert answers[1].kind == AnswerKind.CHOICE
    assert answers[1].value == "1"
    assert not answers[1].needs_review
    assert answers[2].value == "0"
    assert answers[2].needs_review


def test_cloze_duplicate_letters_marked_review() -> None:
    q31 = _question(31, QuestionType.BANKED_CLOZE, word_bank={"A": "alpha", "K": "kilo"}, passage="p")
    q32 = _question(32, QuestionType.BANKED_CLOZE, word_bank={"A": "alpha", "K": "kilo"}, passage="p")
    fake = FakeLlm(
        [
            {
                "answers": [
                    {"question_index": 31, "letter": "K", "confidence": 0.9, "evidence": "e1"},
                    {"question_index": 32, "letter": "K", "confidence": 0.9, "evidence": "e2"},
                ]
            }
        ]
    )
    answers = solve_text_questions([q31, q32], fake, _config())
    assert answers[31].value == "K"
    assert answers[31].needs_review
    assert answers[32].needs_review


def test_cloze_invalid_letter_marked_review() -> None:
    q31 = _question(31, QuestionType.BANKED_CLOZE, word_bank={"A": "alpha"}, passage="p")
    fake = FakeLlm([{"answers": [{"question_index": 31, "letter": "Z", "confidence": 0.9}]}])
    answers = solve_text_questions([q31], fake, _config())
    assert answers[31].needs_review
    assert answers[31].kind == AnswerKind.REVIEW


def test_translation_answers() -> None:
    q41 = _question(41, QuestionType.TRANSLATION, stem="Dishonesty is so widespread that 41)(社会的康宁处于危险之中).")
    fake = FakeLlm(
        [
            {
                "answers": [
                    {
                        "question_index": 41,
                        "translation": "the well-being of society is at stake",
                        "confidence": 0.88,
                        "evidence": "at stake",
                    }
                ]
            }
        ]
    )
    answers = solve_text_questions([q41], fake, _config())
    assert answers[41].kind == AnswerKind.TEXT
    assert answers[41].value == "the well-being of society is at stake"
    assert not answers[41].needs_review


def test_cache_prevents_duplicate_llm_calls(tmp_path: Path) -> None:
    q1 = _question(1, QuestionType.SINGLE_CHOICE, stem="pick", options=[_opt("0", "A", "no"), _opt("1", "B", "yes")])
    fake = FakeLlm([{"answers": [{"question_index": 1, "answer": "B", "confidence": 0.9, "evidence": "e"}]}])
    with StateStore(tmp_path / "state.sqlite") as state:
        first = solve_text_questions([q1], fake, _config(), state)
        second = solve_text_questions([q1], fake, _config(), state)
    assert fake.calls == 1
    assert first[1].value == second[1].value == "1"
