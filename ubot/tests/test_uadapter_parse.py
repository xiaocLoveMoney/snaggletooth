"""旧版答题页解析测试。"""

from __future__ import annotations

from pathlib import Path

from ubot.models import InputMode, QuestionType
from ubot.uadapter import parse_questions

FIXTURE = Path(__file__).parent / "fixtures" / "exam_page.html"


def _questions_by_index() -> dict[int, object]:
    html = FIXTURE.read_text(encoding="utf-8")
    questions = parse_questions(html)
    return {item.question_index: item for item in questions}


def test_parse_all_question_types() -> None:
    questions = _questions_by_index()
    assert 1 in questions
    assert questions[1].question_type == QuestionType.SINGLE_CHOICE
    assert questions[1].input_mode == InputMode.RADIO
    assert [opt.label for opt in questions[1].options] == ["A", "B", "C", "D"]
    assert questions[1].options[1].text == "not to mention"
    assert "not to mention" in questions[1].options[1].text
    assert "marriages" in questions[1].stem
    assert questions[2].input_mode == InputMode.CHECKBOX
    assert questions[2].question_type == QuestionType.SINGLE_CHOICE


def test_parse_reading_group_keeps_passage_and_questions() -> None:
    questions = _questions_by_index()
    for q_index in (21, 22):
        assert q_index in questions
        item = questions[q_index]
        assert item.question_type == QuestionType.READING
        assert "icebergs" in item.passage
        assert len(item.options) == 4
    assert "Which statement about icebergs" in questions[21].stem
    assert "Which is a difficulty" in questions[22].stem


def test_parse_cloze_word_bank_and_blanks() -> None:
    questions = _questions_by_index()
    assert [questions[i].question_type for i in (31, 32, 33)] == [QuestionType.BANKED_CLOZE] * 3
    assert questions[31].word_bank["A"] == "threatening"
    assert questions[31].word_bank["K"] == "extensive"
    assert len(questions[31].word_bank) == 15
    assert questions[31].input_mode == InputMode.TEXT
    assert "Industrial Age" in questions[31].passage


def test_parse_listening_and_image_options() -> None:
    questions = _questions_by_index()
    listening = questions[61]
    assert listening.question_type == QuestionType.LISTENING_CHOICE
    assert len(listening.audio_urls) == 2
    assert listening.audio_urls[0].endswith("unit7.mp3?token=1")
    image = questions[62]
    assert image.question_type == QuestionType.LISTENING_IMAGE
    assert image.options[0].image_url.endswith("/img/option-a.png")
    assert len(image.image_urls) == 4


def test_parse_translation_question() -> None:
    questions = _questions_by_index()
    item = questions[41]
    assert item.question_type == QuestionType.TRANSLATION
    assert item.input_mode == InputMode.TEXT
    assert "Dishonesty is so widespread" in item.stem
    assert "社会的康宁处于危险之中" in item.stem
