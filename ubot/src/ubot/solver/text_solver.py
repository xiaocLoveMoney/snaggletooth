"""文本/选择题/阅读理解/选词填空/半句翻译求解。"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Protocol

from ubot.config import AppConfig, PolicyConfig
from ubot.models import AnswerDraft, AnswerKind, Question, QuestionType
from ubot.state import StateStore

LOGGER = logging.getLogger(__name__)
CHOICE_TYPES = {
    QuestionType.SINGLE_CHOICE,
    QuestionType.MULTI_CHOICE,
    QuestionType.READING,
    QuestionType.LISTENING_CHOICE,
    QuestionType.LISTENING_IMAGE,
}
TEXT_TYPES = {QuestionType.TRANSLATION, QuestionType.LISTENING_BLANK}
READING_TYPES = {QuestionType.READING}
CHOICE_BATCH_SIZE = 10
CLOZE_BATCH_LIMIT = 10
LETTER_VALUES = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SYSTEM_PROMPT = (
    "You are a careful exam assistant. Solve the user's questions accurately. "
    "Return ONLY a valid JSON object, no markdown fences, no extra explanation. "
    "For every answer include confidence between 0 and 1 and a short evidence quote or reason."
)


class ChatModel(Protocol):
    """Text solver 只需要 chat_json。"""

    def chat_json(
        self,
        system: str,
        user_content: str | list[dict[str, Any]],
        *,
        model: str | None = None,
    ) -> Any: ...


def _cache_key(prefix: str, payload: str) -> str:
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


def _load_cache(state: StateStore | None, key: str) -> Any | None:
    if state is None:
        return None
    raw = state.cache_get(key)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _store_cache(state: StateStore | None, key: str, value: Any) -> None:
    if state is None:
        return
    state.cache_set(key, json.dumps(value, ensure_ascii=False))


def _confidence(value: Any, default: float = 0.7) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, number))


def _review(q_index: int, evidence: str, confidence: float = 0.0) -> AnswerDraft:
    return AnswerDraft(
        question_index=q_index,
        kind=AnswerKind.REVIEW,
        value="",
        confidence=confidence,
        evidence=evidence,
        needs_review=True,
    )


def _question_payload(question: Question, include_passage: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "question_index": question.question_index,
        "type": question.question_type.value,
        "section": question.section_title,
        "stem": question.stem,
        "options": [{"label": item.label, "text": item.text, "value": item.value} for item in question.options],
    }
    if include_passage and question.passage:
        data["passage"] = question.passage
    if question.transcript:
        data["listening_transcript"] = question.transcript
    return data


def _solve_choice_batch(
    questions: list[Question],
    llm: ChatModel,
    config: AppConfig,
    state: StateStore | None,
) -> dict[int, AnswerDraft]:
    payload = [_question_payload(item) for item in questions]
    request = {
        "task": "choice",
        "instructions": (
            "For each question choose the single best option. "
            'Return {"answers":[{"question_index":int,"answer":"A|B|C|D","confidence":0..1,'
            '"evidence":"short reason/quote"}]}. Answer must be one option label.'
        ),
        "questions": payload,
    }
    user_text = json.dumps(request, ensure_ascii=False)
    key = _cache_key(f"choice:{config.ai.model}", user_text)
    cached = _load_cache(state, key)
    if cached is None:
        cached = llm.chat_json(SYSTEM_PROMPT, user_text)
        _store_cache(state, key, cached)
    return _parse_choice_response(questions, cached, config.policy)


def _parse_choice_response(
    questions: list[Question],
    response: Any,
    policy: PolicyConfig,
) -> dict[int, AnswerDraft]:
    results: dict[int, AnswerDraft] = {}
    items = response.get("answers", []) if isinstance(response, dict) else []
    by_index = {item.question_index: item for item in questions}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            q_index = int(item.get("question_index"))
        except (TypeError, ValueError):
            continue
        question = by_index.get(q_index)
        if question is None:
            continue
        raw_answer = str(item.get("answer", "")).strip()
        raw_label = raw_answer[:1].upper() if raw_answer else ""
        option = next((opt for opt in question.options if opt.label.upper() == raw_label), None)
        if option is None:
            option = next((opt for opt in question.options if opt.value == raw_answer), None)
        confidence = _confidence(item.get("confidence"))
        evidence = str(item.get("evidence", "")).strip()
        if option is None:
            results[q_index] = _review(q_index, f"模型答案无法匹配选项: {raw_answer}", confidence)
            continue
        needs_review = confidence < policy.min_confidence
        results[q_index] = AnswerDraft(
            question_index=q_index,
            kind=AnswerKind.CHOICE,
            value=option.value,
            confidence=confidence,
            evidence=evidence,
            needs_review=needs_review,
        )
    for q_index in by_index:
        if q_index not in results:
            results[q_index] = _review(q_index, "模型未返回该题答案")
    return results


def _chunk_questions(questions: list[Question]) -> list[list[Question]]:
    batches: list[list[Question]] = []
    reading_grouped: dict[int, list[Question]] = {}
    others: list[Question] = []
    for item in questions:
        if item.question_type in READING_TYPES:
            reading_grouped.setdefault(item.group_index, []).append(item)
        else:
            others.append(item)
    for item in others:
        if (
            len(batches) == 0
            or len(batches[-1]) >= CHOICE_BATCH_SIZE
            or any(q.question_type in READING_TYPES for q in batches[-1])
        ):
            batches.append([])
        batches[-1].append(item)
    for group in reading_grouped.values():
        batches.append(sorted(group, key=lambda q: q.question_index))
    return [sorted(batch, key=lambda q: q.question_index) for batch in batches if batch]


def _solve_cloze(
    questions: list[Question],
    llm: ChatModel,
    config: AppConfig,
    state: StateStore | None,
) -> dict[int, AnswerDraft]:
    if not questions:
        return {}
    first = questions[0]
    word_bank = first.word_bank
    request = {
        "task": "banked_cloze_15x10",
        "instructions": (
            "Fill each blank in the passage with ONE letter from word_bank. "
            "Each word can be used only once. Return "
            '{"answers":[{"question_index":int,"letter":"A-O","confidence":0..1,"evidence":"short reason"}]}.'
        ),
        "word_bank": word_bank,
        "passage": first.passage or first.stem,
        "blanks": [item.question_index for item in questions],
    }
    user_text = json.dumps(request, ensure_ascii=False)
    key = _cache_key(f"cloze:{config.ai.model}", user_text)
    cached = _load_cache(state, key)
    if cached is None:
        cached = llm.chat_json(SYSTEM_PROMPT, user_text)
        _store_cache(state, key, cached)
    return _parse_cloze_response(questions, cached, config.policy)


def _parse_cloze_response(
    questions: list[Question],
    response: Any,
    policy: PolicyConfig,
) -> dict[int, AnswerDraft]:
    results: dict[int, AnswerDraft] = {}
    by_index = {item.question_index: item for item in questions}
    word_bank = questions[0].word_bank if questions else {}
    used_letters: dict[str, list[int]] = {}
    items = response.get("answers", []) if isinstance(response, dict) else []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            q_index = int(item.get("question_index"))
        except (TypeError, ValueError):
            continue
        if q_index not in by_index:
            continue
        letter = str(item.get("letter", "")).strip().upper()[:1]
        confidence = _confidence(item.get("confidence"))
        evidence = str(item.get("evidence", "")).strip()
        if letter not in word_bank:
            results[q_index] = _review(q_index, f"字母 {letter!r} 不在词库内", confidence)
            continue
        used_letters.setdefault(letter, []).append(q_index)
        results[q_index] = AnswerDraft(
            question_index=q_index,
            kind=AnswerKind.CLOZE,
            value=letter,
            confidence=confidence,
            evidence=f"{letter}) {word_bank[letter]}; {evidence}".strip("; "),
            needs_review=confidence < policy.min_confidence,
        )
    for q_index in by_index:
        if q_index not in results:
            results[q_index] = _review(q_index, "模型未返回该空答案")
    for letter, indexes in used_letters.items():
        if len(indexes) <= 1:
            continue
        for q_index in indexes:
            existing = results[q_index]
            results[q_index] = AnswerDraft(
                question_index=q_index,
                kind=existing.kind,
                value=existing.value,
                confidence=existing.confidence,
                evidence=f"词库字母 {letter} 被重复使用: {indexes}; {existing.evidence}".strip(),
                needs_review=True,
            )
    return results


def _solve_translations(
    questions: list[Question],
    llm: ChatModel,
    config: AppConfig,
    state: StateStore | None,
) -> dict[int, AnswerDraft]:
    if not questions:
        return {}
    payload = [
        {
            "question_index": item.question_index,
            "sentence_with_blank": item.stem,
            "passage": item.passage,
        }
        for item in questions
    ]
    request = {
        "task": "translate_blank_chinese_to_english",
        "instructions": (
            "Each item is an English sentence with a Chinese hint in parentheses that belongs to the blank. "
            "Translate only the Chinese hint into natural English that fits the sentence grammar. "
            "Do not repeat surrounding sentence unless needed. Return "
            '{"answers":[{"question_index":int,"translation":"English phrase","confidence":0..1,'
            '"evidence":"brief grammar reason"}]}.'
        ),
        "questions": payload,
    }
    user_text = json.dumps(request, ensure_ascii=False)
    key = _cache_key(f"translation:{config.ai.model}", user_text)
    cached = _load_cache(state, key)
    if cached is None:
        cached = llm.chat_json(SYSTEM_PROMPT, user_text)
        _store_cache(state, key, cached)
    results: dict[int, AnswerDraft] = {}
    items = cached.get("answers", []) if isinstance(cached, dict) else []
    by_index = {item.question_index: item for item in questions}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            q_index = int(item.get("question_index"))
        except (TypeError, ValueError):
            continue
        if q_index not in by_index:
            continue
        translation = str(item.get("translation", "")).strip()
        confidence = _confidence(item.get("confidence"))
        evidence = str(item.get("evidence", "")).strip()
        if not translation:
            results[q_index] = _review(q_index, "模型返回空翻译", confidence)
            continue
        results[q_index] = AnswerDraft(
            question_index=q_index,
            kind=AnswerKind.TEXT,
            value=translation,
            confidence=confidence,
            evidence=evidence,
            needs_review=confidence < config.policy.min_confidence,
        )
    for q_index in by_index:
        if q_index not in results:
            results[q_index] = _review(q_index, "模型未返回该题翻译")
    return results


def solve_text_questions(
    questions: list[Question],
    llm: ChatModel,
    config: AppConfig,
    state: StateStore | None = None,
) -> dict[int, AnswerDraft]:
    """按题型分批调用模型并校验结果。"""
    results: dict[int, AnswerDraft] = {}
    choice_questions = [item for item in questions if item.question_type in CHOICE_TYPES and item.options]
    for batch in _chunk_questions(choice_questions):
        LOGGER.info("调用模型解选择题: %s 题", len(batch))
        results.update(_solve_choice_batch(batch, llm, config, state))
    cloze_questions = [item for item in questions if item.question_type == QuestionType.BANKED_CLOZE]
    if cloze_questions:
        LOGGER.info("调用模型解 15 选 10: %s 空", len(cloze_questions))
        results.update(_solve_cloze(cloze_questions[:CLOZE_BATCH_LIMIT], llm, config, state))
    translation_questions = [
        item
        for item in questions
        if item.question_type in TEXT_TYPES and not item.options and item.question_type != QuestionType.BANKED_CLOZE
    ]
    if translation_questions:
        LOGGER.info("调用模型解翻译题: %s 题", len(translation_questions))
        results.update(_solve_translations(translation_questions, llm, config, state))
    for item in questions:
        if item.question_index not in results:
            results[item.question_index] = _review(
                item.question_index,
                f"题型 {item.question_type.value} 暂不支持自动作答",
            )
    return results


__all__ = ["ChatModel", "solve_text_questions"]
