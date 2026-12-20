"""听力看图题视觉模型求解。"""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
from pathlib import Path
from typing import Any

from ubot.config import AppConfig
from ubot.models import AnswerDraft, AnswerKind, Question
from ubot.solver.listening import ListeningError
from ubot.solver.text_solver import ChatModel

LOGGER = logging.getLogger(__name__)
VISION_SYSTEM_PROMPT = (
    "You are a careful exam assistant solving a multiple-choice question with image options. "
    "Use the listening transcript and the option images. Return ONLY valid JSON."
)
MAX_OPTION_IMAGES = 8


class VisionSolver:
    """可选视觉模型：未配置时返回复核标记，不硬猜。"""

    def __init__(self, config: AppConfig, llm: ChatModel | None) -> None:
        self.config = config
        self.llm = llm

    def solve(self, page: Any, question: Question, cache_dir: Path) -> AnswerDraft:
        """用图文多模态选择答案。"""
        if not self.config.ai.vision_model or self.llm is None:
            return AnswerDraft(
                question_index=question.question_index,
                kind=AnswerKind.REVIEW,
                value="",
                confidence=0.0,
                evidence="未配置 ai.vision_model 或模型客户端，看图题需人工复核",
                needs_review=True,
            )
        images = [opt.image_url for opt in question.options if opt.image_url]
        if not images:
            images = list(question.image_urls)
        if not images:
            return AnswerDraft(
                question_index=question.question_index,
                kind=AnswerKind.REVIEW,
                value="",
                confidence=0.0,
                evidence="看图题未找到选项图片",
                needs_review=True,
            )
        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": json.dumps(
                    {
                        "task": "listening_image_choice",
                        "instructions": (
                            "Choose the best option based on transcript and picture options. "
                            'Return ONLY JSON {"answer":"A|B|C|D","confidence":0..1,"evidence":"..."}.'
                        ),
                        "question_index": question.question_index,
                        "stem": question.stem,
                        "transcript": question.transcript,
                        "options": [
                            {"label": opt.label, "text": opt.text, "image_url": opt.image_url}
                            for opt in question.options
                        ],
                    },
                    ensure_ascii=False,
                ),
            }
        ]
        for option in question.options[:MAX_OPTION_IMAGES]:
            if not option.image_url:
                continue
            try:
                data_url = _image_to_data_url(page, option.image_url, cache_dir)
            except ListeningError as exc:
                LOGGER.warning("下载选项图片失败 %s: %s", option.image_url, exc)
                continue
            content.append({"type": "text", "text": f"Option {option.label}:"})
            content.append({"type": "image_url", "image_url": {"url": data_url}})
        try:
            response = self.llm.chat_json(VISION_SYSTEM_PROMPT, content, model=self.config.ai.vision_model)
        except Exception as exc:
            LOGGER.warning("视觉模型调用失败 q=%s: %s", question.question_index, exc)
            return AnswerDraft(
                question_index=question.question_index,
                kind=AnswerKind.REVIEW,
                value="",
                confidence=0.0,
                evidence=f"视觉模型调用失败: {exc}",
                needs_review=True,
            )
        raw = str(response.get("answer", "")).strip().upper()[:1] if isinstance(response, dict) else ""
        option = next((opt for opt in question.options if opt.label.upper() == raw), None)
        confidence = float(response.get("confidence", 0.0)) if isinstance(response, dict) else 0.0
        if option is None:
            return AnswerDraft(
                question_index=question.question_index,
                kind=AnswerKind.REVIEW,
                value="",
                confidence=confidence,
                evidence=f"视觉模型答案无法匹配选项: {raw}",
                needs_review=True,
            )
        needs_review = confidence < self.config.policy.min_confidence
        return AnswerDraft(
            question_index=question.question_index,
            kind=AnswerKind.CHOICE,
            value=option.value,
            confidence=confidence,
            evidence=str(response.get("evidence", "")),
            needs_review=needs_review,
        )


def _image_to_data_url(page: Any, url: str, cache_dir: Path) -> str:
    if url.startswith("data:image/"):
        return url
    if not url.startswith(("http://", "https://")):
        raise ListeningError(f"不支持的图片 URL: {url}")
    image_dir = cache_dir / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(url.split("?", 1)[0]).suffix.lower() or ".png"
    if suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}:
        suffix = ".png"
    import hashlib

    target = image_dir / f"{hashlib.sha256(url.encode()).hexdigest()[:32]}{suffix}"
    if not target.exists():
        request = getattr(page, "request", None)
        if request is not None:
            response = request.get(url)
            if response.status != 200:
                raise ListeningError(f"图片下载 HTTP {response.status}: {url}")
            target.write_bytes(response.body())
        else:
            import httpx

            response = httpx.get(url, timeout=30)
            if response.status_code != 200:
                raise ListeningError(f"图片下载 HTTP {response.status_code}: {url}")
            target.write_bytes(response.content)
    mime = mimetypes.guess_type(target.name)[0] or "image/png"
    encoded = base64.b64encode(target.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"
