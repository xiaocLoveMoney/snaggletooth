"""状态库与日志脱敏测试。"""

from __future__ import annotations

from pathlib import Path

from ubot.logging_utils import redact_text
from ubot.models import AnswerDraft, AnswerKind, TaskKind, TaskSummary
from ubot.state import StateStore


def test_state_roundtrip(tmp_path: Path) -> None:
    with StateStore(tmp_path / "state.sqlite") as store:
        task = TaskSummary(task_id="exam-1", title="Quiz", kind=TaskKind.EXAM, status="未提交")
        store.upsert_tasks([task])
        assert store.get_task("exam-1") == task
        assert store.list_tasks() == [task]
        answer = AnswerDraft(question_index=1, kind=AnswerKind.CHOICE, value="1", confidence=0.9, evidence="ok")
        store.save_answer("exam-1", answer)
        assert store.get_answers("exam-1") == [answer]
        store.record_attempt("exam-1", "started", {"title": "Quiz"})
        assert store.latest_started_task_id() == "exam-1"
        store.record_attempt("exam-1", "submitted", {"title": "Quiz"})
        assert store.latest_started_task_id() == "exam-1"
        store.cache_set("k", "v")
        assert store.cache_get("k") == "v"


def test_redact_text_masks_sensitive_values() -> None:
    raw = "电话 13812345678，身份证 320102199001011234，链接 https://x?sign=abc123&openId=user1"
    masked = redact_text(raw)
    assert "13812345678" not in masked
    assert "138****5678" in masked
    assert "320102199001011234" not in masked
    assert "sign=***" in masked
    assert "openId=***" in masked
