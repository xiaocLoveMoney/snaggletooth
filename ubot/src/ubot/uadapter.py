"""旧版 U 校园答题页 DOM 适配：解析题目、填答案、校验答题卡、提交。"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ubot.models import AnswerDraft, AnswerKind, InputMode, Option, Question, QuestionType

LOGGER = logging.getLogger(__name__)
AUDIO_PATTERN = re.compile(r"https?://[^\s\"'<>]+?\.(?:mp3|m4a|aac|wav|ogg)(?:\?[^\s\"'<>]*)?", re.IGNORECASE)
IMAGE_CSS_PATTERN = re.compile(r"url\(['\"]?([^'\")]+)['\"]?\)")
LEADING_LABEL_PATTERN = re.compile(r"^[A-Z][\.\)、]\s*")
TEXT_INPUT_TYPES = {"text", "search"}
CHOICE_INPUT_TYPES = {"radio", "checkbox"}
SECTION_TITLE_PATTERN = re.compile(
    r"(单项选择|多项选择|阅读理解|选词填空（15选10）|选词填空\(15选10\)|半句翻译|口语|听力)"
)
QUESTION_NUMBER_PATTERN = re.compile(r"^\s*\d+\)\s*")
WORD_BANK_PATTERN = re.compile(r"^([A-Z])\)\s*(.+)$")
MAX_LAYER_POLL_SECONDS = 60.0
LAYER_POLL_INTERVAL_SECONDS = 0.25
LAYER_VISIBLE_TIMEOUT_SECONDS = 10.0
SUBMIT_REDIRECT_TIMEOUT_MS = 20_000


class FillError(RuntimeError):
    """填写/校验/提交失败。"""


@dataclass(frozen=True)
class AnswerCardStatus:
    """答题卡状态。"""

    total: int
    answered: int
    unanswered: int
    unanswered_indexes: list[int]

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.unanswered == 0 and self.answered == self.total


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _cleaned_text(element: Tag, remove_selectors: tuple[str, ...] = ()) -> str:
    fragment = BeautifulSoup(str(element), "html.parser")
    for selector in remove_selectors:
        for node in fragment.select(selector):
            node.decompose()
    for node in fragment.select("input[type='text']"):
        node.replace_with("____")
    text = _normalize(fragment.get_text(" ", strip=True))
    return QUESTION_NUMBER_PATTERN.sub("", text).strip()


def _common_ancestor(tags: list[Tag]) -> Tag | None:
    if not tags:
        return None
    chains = [list(reversed([tag, *tag.parents])) for tag in tags]
    common: Tag | None = None
    for layer in zip(*chains, strict=False):
        if len(set(layer)) == 1:
            common = layer[0]
        else:
            break
    return common


def _extract_audio_urls(container: Tag, base_url: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()

    def add(raw: str) -> None:
        raw = raw.strip()
        if not raw or raw in {"15", "question"}:
            return
        if raw.endswith((".mp3", ".m4a", ".aac", ".wav", ".ogg")) or ".mp3" in raw or ".m4a" in raw:
            absolute = urljoin(base_url, raw)
            if absolute not in seen:
                seen.add(absolute)
                urls.append(absolute)

    for span in container.select(".itest-hear-reslist span"):
        raw_text = span.get_text(strip=True)
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            for item in data:
                if isinstance(item, str):
                    add(item)
    for match in AUDIO_PATTERN.findall(str(container)):
        add(match)
    return urls


def _extract_section_title(group: Tag) -> str:
    parent = group.find_parent(class_=lambda value: bool(value and "itest-section" in str(value)))
    search_text = ""
    if parent is not None:
        search_text = str(parent)[:3000]
    else:
        search_text = str(group)[:1000]
    match = SECTION_TITLE_PATTERN.search(search_text)
    return match.group(1) if match else ""


def _find_image_url(element: Tag, base_url: str) -> str:
    image = element.find("img")
    if image is not None:
        src = str(image.get("src") or "").strip()
        if src:
            return urljoin(base_url, src)
    style = str(element.get("style") or "")
    match = IMAGE_CSS_PATTERN.search(style)
    if match:
        return urljoin(base_url, match.group(1))
    for child in element.find_all(style=True):
        match = IMAGE_CSS_PATTERN.search(str(child.get("style") or ""))
        if match:
            return urljoin(base_url, match.group(1))
    return ""


def _extract_options(inputs: list[Tag], base_url: str) -> tuple[list[Option], list[str]]:
    options: list[Option] = []
    image_urls: list[str] = []
    for position, input_tag in enumerate(inputs):
        value = str(input_tag.get("value", position))
        label = chr(ord("A") + position) if position < 26 else str(position)
        holder = input_tag.find_parent("label") or input_tag.find_parent(
            class_=lambda c: bool(c and "option" in str(c))
        )
        if holder is None:
            holder = input_tag
        raw_text = _normalize(holder.get_text(" ", strip=True))
        raw_text = LEADING_LABEL_PATTERN.sub("", raw_text).strip()
        image_url = _find_image_url(holder, base_url)
        if image_url and image_url not in image_urls:
            image_urls.append(image_url)
        if not raw_text and image_url:
            raw_text = "[image]"
        options.append(Option(value=value, label=label, text=raw_text, image_url=image_url))
    return options, image_urls


def _choice_stem(container: Tag, group: Tag) -> str:
    scope = _common_ancestor([container, group]) or container
    remove_selectors = (".option", ".nu", ".article", "script", "style", ".itest-hear-reslist")
    # 优先用选项所在的具体题目块，回退到整个题组。
    for candidate in (container, scope, group):
        if candidate is None:
            continue
        text = _cleaned_text(candidate, remove_selectors)
        if text and len(text) < 6000:
            return text
    return ""


def _parse_text_questions(
    group: Tag,
    text_inputs: list[Tag],
    audio_urls: list[str],
    section_title: str,
    group_index: int,
    base_url: str,
) -> list[Question]:
    questions: list[Question] = []
    for input_tag in text_inputs:
        raw_index = input_tag.get("qindex")
        if not raw_index or not str(raw_index).isdigit():
            continue
        q_index = int(str(raw_index))
        q_type = str(input_tag.get("qtype") or "")
        container = _common_ancestor([input_tag]) or group
        stem = ""
        for ancestor in (input_tag.parent, container, group):
            if ancestor is None:
                continue
            text = _cleaned_text(ancestor, (".nu", "script", "style"))
            if text:
                stem = text
                break
        kind = QuestionType.TRANSLATION
        if q_type == "113" or not audio_urls:
            kind = QuestionType.TRANSLATION
        elif audio_urls:
            kind = QuestionType.LISTENING_BLANK
        questions.append(
            Question(
                question_index=q_index,
                question_id=str(input_tag.get("qid") or ""),
                raw_type_code=q_type,
                question_type=kind,
                input_mode=InputMode.TEXT,
                stem=stem,
                audio_urls=list(audio_urls),
                section_title=section_title,
                group_index=group_index,
            )
        )
    return questions


def _parse_cloze(
    cloze: Tag,
    audio_urls: list[str],
    section_title: str,
    group_index: int,
) -> list[Question]:
    word_bank: dict[str, str] = {}
    for item in cloze.select(".xuanxian-list li, .xuanxian-list a"):
        text = _normalize(item.get_text(" ", strip=True))
        match = WORD_BANK_PATTERN.match(text)
        if match:
            word_bank[match.group(1)] = match.group(2).strip()
    passage_node = cloze.select_one(".xxcontent") or cloze
    passage = _cleaned_text(passage_node, (".xx", ".xuanxian-list", "script", "style"))
    questions: list[Question] = []
    for input_tag in cloze.select("input[type='text'][qindex]"):
        raw_index = input_tag.get("qindex")
        if not raw_index or not str(raw_index).isdigit():
            continue
        q_index = int(str(raw_index))
        questions.append(
            Question(
                question_index=q_index,
                question_id=str(input_tag.get("qid") or ""),
                raw_type_code=str(input_tag.get("qtype") or ""),
                question_type=QuestionType.BANKED_CLOZE,
                input_mode=InputMode.TEXT,
                stem=passage,
                passage=passage,
                word_bank=dict(word_bank),
                audio_urls=list(audio_urls),
                section_title=section_title,
                group_index=group_index,
            )
        )
    return questions


def _parse_reading(
    read: Tag,
    audio_urls: list[str],
    section_title: str,
    group_index: int,
    base_url: str,
) -> list[Question]:
    article = read.select_one(".article")
    passage = _cleaned_text(article) if article is not None else ""
    questions: list[Question] = []
    choice_inputs = [
        tag for tag in read.select("input[qindex]") if str(tag.get("type", "")).lower() in CHOICE_INPUT_TYPES
    ]
    grouped: dict[int, list[Tag]] = {}
    for input_tag in choice_inputs:
        raw_index = input_tag.get("qindex")
        if raw_index and str(raw_index).isdigit():
            grouped.setdefault(int(str(raw_index)), []).append(input_tag)
    for q_index, inputs in grouped.items():
        options, image_urls = _extract_options(inputs, base_url)
        container = _common_ancestor(inputs) or read
        stem = _cleaned_text(container, (".article", ".option", ".nu", "script", "style"))
        kind = QuestionType.READING
        if audio_urls and image_urls:
            kind = QuestionType.LISTENING_IMAGE
        elif audio_urls:
            kind = QuestionType.LISTENING_CHOICE
        input_mode = InputMode.CHECKBOX if str(inputs[0].get("type", "")).lower() == "checkbox" else InputMode.RADIO
        questions.append(
            Question(
                question_index=q_index,
                question_id=str(inputs[0].get("qid") or ""),
                raw_type_code=str(inputs[0].get("qtype") or ""),
                question_type=kind,
                input_mode=input_mode,
                stem=stem,
                passage=passage,
                options=options,
                audio_urls=list(audio_urls),
                image_urls=image_urls,
                section_title=section_title,
                group_index=group_index,
            )
        )
    return questions


def parse_questions(html: str, base_url: str = "https://uexercise.unipus.cn") -> list[Question]:
    """解析旧版答题页，支持单选/多选、阅读、15选10、翻译与听力音频。"""
    soup = BeautifulSoup(html, "html.parser")
    groups = soup.select(".itest-ques-set")
    if not groups:
        groups = soup.select(".itest-ques")
    questions: list[Question] = []
    seen_indexes: set[int] = set()
    for group_index, group in enumerate(groups):
        section_title = _extract_section_title(group)
        audio_urls = _extract_audio_urls(group, base_url)
        cloze = group.select_one(".itest-15xuan10")
        if cloze is not None:
            parsed = _parse_cloze(cloze, audio_urls, section_title, group_index)
            for item in parsed:
                if item.question_index not in seen_indexes:
                    questions.append(item)
                    seen_indexes.add(item.question_index)
            continue
        read = group.select_one(".itest-read")
        if read is not None:
            parsed = _parse_reading(read, audio_urls, section_title, group_index, base_url)
            for item in parsed:
                if item.question_index not in seen_indexes:
                    questions.append(item)
                    seen_indexes.add(item.question_index)
            continue
        inputs = group.select("input[qindex]")
        choice_inputs = [tag for tag in inputs if str(tag.get("type", "")).lower() in CHOICE_INPUT_TYPES]
        text_inputs = [tag for tag in inputs if str(tag.get("type", "")).lower() in TEXT_INPUT_TYPES]
        if choice_inputs:
            grouped: dict[int, list[Tag]] = {}
            for input_tag in choice_inputs:
                raw_index = input_tag.get("qindex")
                if raw_index and str(raw_index).isdigit():
                    grouped.setdefault(int(str(raw_index)), []).append(input_tag)
            for q_index, group_inputs in grouped.items():
                if q_index in seen_indexes:
                    continue
                options, image_urls = _extract_options(group_inputs, base_url)
                container = _common_ancestor(group_inputs) or group
                stem = _choice_stem(container, group)
                has_images = bool(image_urls)
                if audio_urls and has_images:
                    kind = QuestionType.LISTENING_IMAGE
                elif audio_urls:
                    kind = QuestionType.LISTENING_CHOICE
                else:
                    kind = QuestionType.SINGLE_CHOICE
                input_mode = (
                    InputMode.CHECKBOX
                    if str(group_inputs[0].get("type", "")).lower() == "checkbox"
                    else InputMode.RADIO
                )
                questions.append(
                    Question(
                        question_index=q_index,
                        question_id=str(group_inputs[0].get("qid") or ""),
                        raw_type_code=str(group_inputs[0].get("qtype") or ""),
                        question_type=kind,
                        input_mode=input_mode,
                        stem=stem,
                        options=options,
                        audio_urls=list(audio_urls),
                        image_urls=image_urls,
                        section_title=section_title,
                        group_index=group_index,
                    )
                )
                seen_indexes.add(q_index)
        if text_inputs:
            parsed = _parse_text_questions(group, text_inputs, audio_urls, section_title, group_index, base_url)
            for item in parsed:
                if item.question_index not in seen_indexes:
                    questions.append(item)
                    seen_indexes.add(item.question_index)
    questions.sort(key=lambda item: item.question_index)
    return questions


def parse_exam_page(page: Any, base_url: str = "https://uexercise.unipus.cn") -> list[Question]:
    """从 Playwright 页面读取 HTML 并解析题目。"""
    return parse_questions(page.content(), base_url=base_url)


def _input_locator(page: Any, q_index: int, value: str | None = None) -> Any:
    selector = f'input[qindex="{q_index}"]'
    if value is not None:
        selector = f'input[qindex="{q_index}"][value="{value}"]'
    return page.locator(selector)


def fill_answers(page: Any, questions: list[Question], answers: dict[int, AnswerDraft]) -> None:
    """按答案操作页面控件；真实点击/输入以触发旧版页面事件。"""
    by_index = {item.question_index: item for item in questions}
    for q_index in sorted(answers):
        answer = answers[q_index]
        question = by_index.get(q_index)
        if question is None:
            raise FillError(f"答案中的题号 {q_index} 不在题目列表内")
        if answer.needs_review or answer.kind == AnswerKind.REVIEW:
            raise FillError(f"第 {q_index} 题标记为人工复核，不能自动填写")
        if answer.kind == AnswerKind.CHOICE:
            _fill_choice(page, question, answer)
        elif answer.kind in {AnswerKind.CLOZE, AnswerKind.TEXT}:
            _fill_text(page, question, answer)
        else:
            raise FillError(f"第 {q_index} 题答案类型 {answer.kind} 暂不支持自动填写")


def _fill_choice(page: Any, question: Question, answer: AnswerDraft) -> None:
    q_index = question.question_index
    valid_values = {option.value for option in question.options}
    if answer.value not in valid_values:
        raise FillError(f"第 {q_index} 题答案 {answer.value} 不在选项值 {sorted(valid_values)} 内")
    target = _input_locator(page, q_index, answer.value)
    if target.count() == 0:
        raise FillError(f"第 {q_index} 题找不到选项 value={answer.value}")
    if question.input_mode == InputMode.CHECKBOX:
        checked = page.locator(f'input[qindex="{q_index}"]:checked')
        for index in range(checked.count()):
            item = checked.nth(index)
            if item.get_attribute("value") != answer.value:
                item.click()
        target = _input_locator(page, q_index, answer.value).first
        if not target.is_checked():
            target.click()
    else:
        if not target.first.is_checked():
            target.first.click()
    if not _input_locator(page, q_index, answer.value).first.is_checked():
        raise FillError(f"第 {q_index} 题选项点击后未选中")
    LOGGER.debug("已填写选择题 q=%s value=%s", q_index, answer.value)


def _fill_text(page: Any, question: Question, answer: AnswerDraft) -> None:
    q_index = question.question_index
    locator = page.locator(f'input.blankinput[qindex="{q_index}"]')
    if locator.count() == 0:
        locator = _input_locator(page, q_index)
    if locator.count() == 0:
        raise FillError(f"第 {q_index} 题找不到文本输入框")
    target = locator.first
    target.click()
    target.fill(answer.value)
    target.dispatch_event("keyup")
    page.wait_for_timeout(80)
    actual = target.input_value()
    if actual != answer.value:
        raise FillError(f"第 {q_index} 题输入后值不一致: {actual!r} != {answer.value!r}")
    LOGGER.debug("已填写文本题 q=%s value=%s", q_index, answer.value[:40])


def read_answer_card(page: Any) -> AnswerCardStatus:
    """读取答题卡 xn/nx 状态。"""
    payload = page.evaluate(
        """
        () => {
          let items = Array.from(document.querySelectorAll('#datika li'));
          if (!items.length) {
            items = Array.from(document.querySelectorAll('[id*=datika] li, [class*=datika] li'));
          }
          const unansweredIndexes = [];
          let answered = 0;
          let unanswered = 0;
          items.forEach((item, idx) => {
            const cls = item.className || '';
            if (cls.includes('nx')) {
              unanswered += 1;
              unansweredIndexes.push(idx + 1);
            } else if (cls.includes('xn')) {
              answered += 1;
            }
          });
          return {total: items.length, answered, unanswered, unansweredIndexes};
        }
        """
    )
    return AnswerCardStatus(
        total=int(payload["total"]),
        answered=int(payload["answered"]),
        unanswered=int(payload["unanswered"]),
        unanswered_indexes=[int(item) for item in payload["unansweredIndexes"]],
    )


def _layer_text(page: Any) -> str:
    layer = page.locator(".layui-layer").last
    if layer.count() == 0:
        return ""
    try:
        if layer.is_visible():
            return layer.inner_text()
    except Exception:
        return ""
    return ""


def _wait_layer_with_text(page: Any, keywords: tuple[str, ...], timeout_seconds: float) -> str:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        text = _layer_text(page)
        if text and any(keyword in text for keyword in keywords):
            return text
        page.wait_for_timeout(int(LAYER_POLL_INTERVAL_SECONDS * 1000))
    raise FillError(f"等待弹窗超时，目标文本: {keywords}")


def submit_paper(page: Any) -> None:
    """点击提交 → 处理确认弹窗 → 等待成功提示 → 等待返回列表。"""
    card = read_answer_card(page)
    if card.total > 0 and card.unanswered > 0:
        raise FillError(f"还有 {card.unanswered} 题未作答，禁止提交")
    submit_button = page.locator("#submit-answer")
    if submit_button.count() == 0:
        raise FillError("找不到提交按钮 #submit-answer")
    submit_button.click()
    text = _wait_layer_with_text(page, ("提交", "确认", "取消", "提示"), LAYER_VISIBLE_TIMEOUT_SECONDS)
    if "取消" in text or "确认" in text or "确定" in text:
        page.locator(".layui-layer").last.locator(".layui-layer-btn0").click()
    result_text = _wait_layer_with_text(page, ("成功", "失败", "错误"), MAX_LAYER_POLL_SECONDS)
    if "成功" not in result_text:
        raise FillError(f"提交失败: {result_text}")
    LOGGER.info("试卷提交成功")
    page.locator(".layui-layer").last.locator(".layui-layer-btn0").click()
    page.wait_for_url(re.compile(r"/homework/index"), timeout=SUBMIT_REDIRECT_TIMEOUT_MS)
