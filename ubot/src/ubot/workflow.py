"""主业务流程：解析 → 求解 → 填写 → 校验 → 提交。"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ubot.config import AppConfig
from ubot.models import AnswerDraft, AnswerKind, Question, QuestionType, TaskKind, TaskSummary
from ubot.solver.listening import ListeningError, WhisperTranscriber, attach_transcripts
from ubot.solver.llm import OpenAiCompatibleClient
from ubot.solver.speaking import SpeakingError, record_speaking_answer
from ubot.solver.text_solver import ChatModel, solve_text_questions
from ubot.solver.vision_solver import VisionSolver
from ubot.state import StateStore
from ubot.uadapter import (
    FillError,
    fill_answers,
    parse_exam_page,
    read_answer_card,
    submit_paper,
)

LOGGER = logging.getLogger(__name__)
AUDIO_QUESTION_TYPES = {
    QuestionType.LISTENING_CHOICE,
    QuestionType.LISTENING_IMAGE,
    QuestionType.LISTENING_BLANK,
}
DEFAULT_CONFIRM_ANSWER = "n"


class WorkflowError(RuntimeError):
    """流程无法继续。"""


def _script_path(name: str) -> Path:
    return Path(__file__).resolve().parents[2] / "scripts" / name


def read_countdown(page: Any) -> str:
    """读取页面倒计时文本。"""
    locator = page.locator("#daojishi")
    if locator.count() > 0:
        return locator.first.inner_text().strip()
    return ""


def default_llm_factory(config: AppConfig) -> ChatModel:
    """默认创建 OpenAI 兼容客户端。"""
    return OpenAiCompatibleClient(config.ai)


def solve_questions_with_context(
    questions: list[Question],
    config: AppConfig,
    state: StateStore | None,
    *,
    page: Any | None = None,
    llm: ChatModel | None = None,
    task_id: str = "",
) -> dict[int, AnswerDraft]:
    """补齐听力转写、看图视觉结果与文本题答案。"""
    if not questions:
        raise WorkflowError("页面未解析到任何题目")
    answers: dict[int, AnswerDraft] = {}
    audio_questions = [item for item in questions if item.audio_urls and item.question_type in AUDIO_QUESTION_TYPES]
    if audio_questions:
        if page is None:
            for item in audio_questions:
                answers[item.question_index] = _review_answer(item.question_index, "没有页面上下文，无法下载听力音频")
        else:
            transcriber = WhisperTranscriber(config.audio, _script_path("whisper_transcribe.py"), state)
            try:
                attach_transcripts(page, audio_questions, transcriber, config.cache_dir)
            except ListeningError as exc:
                LOGGER.warning("听力题处理失败: %s", exc)
                for item in audio_questions:
                    answers[item.question_index] = _review_answer(item.question_index, f"听力处理失败: {exc}")

    vision_candidates = [
        item
        for item in questions
        if item.question_type == QuestionType.LISTENING_IMAGE and item.question_index not in answers
    ]
    if vision_candidates:
        external_llm = llm
        owned_llm: OpenAiCompatibleClient | None = None
        if external_llm is None:
            owned_llm = OpenAiCompatibleClient(config.ai)
            external_llm = owned_llm
        try:
            vision_solver = VisionSolver(config, external_llm)
            for item in vision_candidates:
                if page is None:
                    answers[item.question_index] = _review_answer(
                        item.question_index, "没有页面上下文，无法下载看图题图片"
                    )
                    continue
                answers[item.question_index] = vision_solver.solve(page, item, config.cache_dir)
        finally:
            if owned_llm is not None:
                owned_llm.close()

    text_questions = [item for item in questions if item.question_index not in answers]
    speaking_questions = [item for item in text_questions if item.question_type == QuestionType.SPEAKING]
    for item in speaking_questions:
        answers[item.question_index] = _review_answer(
            item.question_index,
            "口语题需按页面录制控件适配后处理（当前保留 TTS/fake-mic 辅助模块）",
        )
    remaining = [
        item
        for item in text_questions
        if item.question_type != QuestionType.SPEAKING and item.question_type != QuestionType.UNKNOWN
    ]
    for item in text_questions:
        if item.question_type == QuestionType.UNKNOWN:
            answers[item.question_index] = _review_answer(item.question_index, "未识别题型，需人工复核")
    if remaining:
        owned = False
        model_client = llm
        if model_client is None:
            client = OpenAiCompatibleClient(config.ai)
            model_client = client
            owned = True
        try:
            solved = solve_text_questions(remaining, model_client, config, state)
            answers.update(solved)
        finally:
            if owned:
                client.close()  # type: ignore[possibly-undefined]
    for item in questions:
        answers.setdefault(item.question_index, _review_answer(item.question_index, "未生成答案"))
    if state is not None and task_id:
        for item in sorted(answers.values(), key=lambda ans: ans.question_index):
            state.save_answer(task_id, item)
    return answers


def _review_answer(q_index: int, reason: str) -> AnswerDraft:
    return AnswerDraft(
        question_index=q_index,
        kind=AnswerKind.REVIEW,
        value="",
        confidence=0.0,
        evidence=reason,
        needs_review=True,
    )


def format_answers(questions: list[Question], answers: dict[int, AnswerDraft]) -> str:
    """把题目、答案、置信度与依据排成可读文本。"""
    by_index = {item.question_index: item for item in questions}
    lines: list[str] = []
    for q_index in sorted(answers):
        answer = answers[q_index]
        question = by_index.get(q_index)
        kind = question.question_type.value if question else "unknown"
        mark = " [需复核]" if answer.needs_review else ""
        value = answer.value or "-"
        if answer.kind == AnswerKind.CHOICE and question is not None:
            option = next((opt for opt in question.options if opt.value == answer.value), None)
            if option is not None:
                value = f"{option.label} ({option.text})"
        lines.append(f"{q_index}. [{kind}] {value} conf={answer.confidence:.2f}{mark} | {answer.evidence}")
    return "\n".join(lines)


def should_require_confirmation(kind: TaskKind, config: AppConfig) -> bool:
    """判断该任务提交前是否要终端确认，见 Ruling-5。"""
    if kind == TaskKind.EXAM:
        return config.policy.exam_require_confirm
    return not config.policy.homework_auto_submit


def run_solve_flow(
    page: Any,
    task: TaskSummary,
    config: AppConfig,
    state: StateStore,
    *,
    llm: ChatModel | None = None,
    dry_run: bool = False,
    no_submit: bool = False,
    yes: bool = False,
    input_func: Callable[[str], str] = input,
) -> dict[str, Any]:
    """执行一份作业/测试的完整流程，返回过程摘要。"""
    state.record_attempt(task.task_id, "started", {"title": task.title, "kind": task.kind.value})
    questions = parse_exam_page(page)
    LOGGER.info("解析到 %s 题，开始求解", len(questions))
    answers = solve_questions_with_context(
        questions,
        config,
        state,
        page=page,
        llm=llm,
        task_id=task.task_id,
    )
    report = {"task_id": task.task_id, "questions": len(questions), "answers": answers, "submitted": False}
    if dry_run:
        return report
    review_indexes = sorted(index for index, answer in answers.items() if answer.needs_review)
    fillable = {index: answer for index, answer in answers.items() if not answer.needs_review}
    if fillable:
        fill_answers(page, questions, fillable)
    card = read_answer_card(page)
    report["card"] = card.__dict__
    if review_indexes:
        LOGGER.warning("以下题目需要人工复核，未提交: %s", review_indexes)
        report["review_indexes"] = review_indexes
        return report
    if not card.complete:
        raise FillError(f"答题卡未完成: {card}")
    if no_submit:
        LOGGER.info("已填写并校验 %s 题；按参数要求不提交", card.answered)
        return report
    if should_require_confirmation(task.kind, config) and not yes:
        countdown = read_countdown(page)
        prompt = (
            f"任务 {task.title} 已填完 {card.answered}/{card.total} 题，余时 {countdown or '未知'}；输入 y 确认提交: "
        )
        if input_func(prompt).strip().lower() not in {"y", "yes"}:
            LOGGER.warning("用户取消提交，页面保持已填写状态")
            return report
    submit_paper(page)
    state.record_attempt(task.task_id, "submitted", {"title": task.title})
    report["submitted"] = True
    return report


def answer_speaking_question(page: Any, answer_text: str, wav_path: Path, voice: str | None = None) -> bool:
    """口语题按页面录制控件提交 TTS 音频（需实际页面适配）。"""
    from ubot.config import DEFAULT_TTS_VOICE

    try:
        return record_speaking_answer(page, answer_text, wav_path, voice or DEFAULT_TTS_VOICE)
    except SpeakingError as exc:
        LOGGER.warning("口语录制失败: %s", exc)
        return False


def elapsed_ms(start: float) -> int:
    """耗时毫秒，用于报告。"""
    return int((time.monotonic() - start) * 1000)
