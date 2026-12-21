"""列表页解析测试。"""

from __future__ import annotations

from pathlib import Path

from ubot.models import TaskKind
from ubot.scanner import parse_index_html

FIXTURE = Path(__file__).parent / "fixtures" / "index.html"


def test_parse_index_rows() -> None:
    html = FIXTURE.read_text(encoding="utf-8")
    tasks = parse_index_html(html, "https://u.unipus.cn/index", TaskKind.EXAM)
    assert len(tasks) == 3
    first = tasks[0]
    assert first.title == "Quiz for Unit 7"
    assert first.status == "进行中"
    assert first.operation == "/"
    assert first.exercise_id == ""
    assert first.score == ""
    second = tasks[1]
    assert second.exercise_id == "4819197"
    assert second.class_id == "1073041"
    assert second.task_id == "exam-4819197"
    assert "chk('4819197'" in second.enter_expr
    third = tasks[2]
    assert third.exercise_id == "4815667"
    assert third.class_id == "1073041"
    assert third.score == "88"
    assert "examDetail(" in third.analysis_expr
