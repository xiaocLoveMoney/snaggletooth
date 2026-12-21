"""领域模型：题目、答案、任务。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum


class TaskKind(StrEnum):
    """作业/测试类型。"""

    HOMEWORK = "homework"
    EXAM = "exam"


class QuestionType(StrEnum):
    """归一化题型；与 ubot-contract/question.schema.json 对齐。"""

    SINGLE_CHOICE = "single_choice"
    MULTI_CHOICE = "multi_choice"
    READING = "reading"
    BANKED_CLOZE = "banked_cloze"
    TRANSLATION = "translation"
    LISTENING_CHOICE = "listening_choice"
    LISTENING_IMAGE = "listening_image"
    LISTENING_BLANK = "listening_blank"
    SPEAKING = "speaking"
    UNKNOWN = "unknown"


class InputMode(StrEnum):
    """页面输入控件形态。"""

    RADIO = "radio"
    CHECKBOX = "checkbox"
    TEXT = "text"
    NONE = "none"


class AnswerKind(StrEnum):
    """答案在页面上的填写方式。"""

    CHOICE = "choice"
    CLOZE = "cloze"
    TEXT = "text"
    AUDIO = "audio"
    REVIEW = "review"


@dataclass
class Option:
    """单个选项；value 是旧版页面 input 的 value（0..3）。"""

    value: str
    label: str
    text: str
    image_url: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class Question:
    """一道题（15 选 10 的每个空也视作一道题）。"""

    question_index: int
    question_id: str = ""
    raw_type_code: str = ""
    question_type: QuestionType = QuestionType.UNKNOWN
    input_mode: InputMode = InputMode.NONE
    stem: str = ""
    options: list[Option] = field(default_factory=list)
    passage: str = ""
    word_bank: dict[str, str] = field(default_factory=dict)
    audio_urls: list[str] = field(default_factory=list)
    image_urls: list[str] = field(default_factory=list)
    section_title: str = ""
    group_index: int = 0
    transcript: str = ""

    def context_text(self) -> str:
        """拼出给模型阅读的完整文本。"""
        parts = [self.section_title, self.passage, self.transcript, self.stem]
        if self.word_bank:
            parts.append("WORDS: " + "; ".join(f"{key}) {value}" for key, value in sorted(self.word_bank.items())))
        if self.options:
            parts.append("OPTIONS: " + " | ".join(f"{item.label}. {item.text}" for item in self.options))
        return "\n".join(part for part in parts if part)

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["question_type"] = self.question_type.value
        data["input_mode"] = self.input_mode.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Question:
        """从状态库反序列化。"""
        options = [Option(**item) for item in data.get("options", [])]  # type: ignore[arg-type]
        return cls(
            question_index=int(data["question_index"]),  # type: ignore[arg-type]
            question_id=str(data.get("question_id", "")),
            raw_type_code=str(data.get("raw_type_code", "")),
            question_type=QuestionType(str(data.get("question_type", QuestionType.UNKNOWN.value))),
            input_mode=InputMode(str(data.get("input_mode", InputMode.NONE.value))),
            stem=str(data.get("stem", "")),
            options=options,
            passage=str(data.get("passage", "")),
            word_bank={str(k): str(v) for k, v in dict(data.get("word_bank", {})).items()},  # type: ignore[arg-type]
            audio_urls=[str(item) for item in data.get("audio_urls", [])],  # type: ignore[arg-type]
            image_urls=[str(item) for item in data.get("image_urls", [])],  # type: ignore[arg-type]
            section_title=str(data.get("section_title", "")),
            group_index=int(data.get("group_index", 0)),  # type: ignore[arg-type]
            transcript=str(data.get("transcript", "")),
        )


@dataclass
class AnswerDraft:
    """一题的作答结果与置信信息。"""

    question_index: int
    kind: AnswerKind
    value: str
    confidence: float = 0.0
    evidence: str = ""
    needs_review: bool = False

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["kind"] = self.kind.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> AnswerDraft:
        return cls(
            question_index=int(data["question_index"]),  # type: ignore[arg-type]
            kind=AnswerKind(str(data.get("kind", AnswerKind.REVIEW.value))),
            value=str(data.get("value", "")),
            confidence=float(data.get("confidence", 0.0)),  # type: ignore[arg-type]
            evidence=str(data.get("evidence", "")),
            needs_review=bool(data.get("needs_review", False)),
        )


@dataclass
class TaskSummary:
    """测试/作业列表的一行。"""

    task_id: str
    title: str
    kind: TaskKind
    exercise_id: str = ""
    class_id: str = ""
    status: str = ""
    start_at: str = ""
    due_at: str = ""
    duration_text: str = ""
    operation: str = ""
    score: str = ""
    enter_expr: str = ""
    analysis_expr: str = ""
    index_url: str = ""

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["kind"] = self.kind.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> TaskSummary:
        return cls(
            task_id=str(data["task_id"]),
            title=str(data.get("title", "")),
            kind=TaskKind(str(data.get("kind", TaskKind.EXAM.value))),
            exercise_id=str(data.get("exercise_id", "")),
            class_id=str(data.get("class_id", "")),
            status=str(data.get("status", "")),
            start_at=str(data.get("start_at", "")),
            due_at=str(data.get("due_at", "")),
            duration_text=str(data.get("duration_text", "")),
            operation=str(data.get("operation", "")),
            score=str(data.get("score", "")),
            enter_expr=str(data.get("enter_expr", "")),
            analysis_expr=str(data.get("analysis_expr", "")),
            index_url=str(data.get("index_url", "")),
        )
