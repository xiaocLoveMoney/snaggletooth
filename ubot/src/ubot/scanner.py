"""U 校园作业/测试列表扫描与进入。"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from bs4 import BeautifulSoup, Tag
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ubot.models import TaskKind, TaskSummary

LOGGER = logging.getLogger(__name__)
TABLE_SELECTOR = "table.learning_diag_detail_table"
ROW_SELECTOR = "tbody tr"
MIN_CELLS = 7
EXAM_LOAD_TIMEOUT_MS = 20_000
ROW_WAIT_TIMEOUT_MS = 10_000
EMPTY_LIST_TEXT = "暂无"
ROWS_PRESENT_SCRIPT = (
    "() => document.querySelectorAll('table.learning_diag_detail_table tbody tr').length > 0"
    f" || document.body.innerText.includes('{EMPTY_LIST_TEXT}')"
)
EXAM_URL_PATTERN = r"enter_exercise_exam"
CHK_PATTERN = re.compile(r"chk\('([^']*)'\s*,\s*'([^']*)'")
EXAMDETAIL_PATTERN = re.compile(r"examDetail\('([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'")
ID_HASH_LENGTH = 10
COL_TITLE = 1
COL_START = 2
COL_DUE = 3
COL_DURATION = 4
COL_STATUS = 5
COL_OPERATION = 6
COL_SCORE = 7


def _task_id(kind: TaskKind, exercise_id: str, title: str) -> str:
    if exercise_id:
        return f"{kind.value}-{exercise_id}"
    digest = hashlib.sha1(f"{kind.value}:{title}".encode()).hexdigest()[:ID_HASH_LENGTH]
    return f"{kind.value}-{digest}"


def _cell_text(cells: list[Tag], index: int) -> str:
    if index >= len(cells):
        return ""
    return cells[index].get_text(" ", strip=True)


def parse_index_html(html: str, index_url: str, kind: TaskKind) -> list[TaskSummary]:
    """解析作业/测试列表页 HTML。"""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one(TABLE_SELECTOR)
    rows = table.select(ROW_SELECTOR) if table else soup.select(f"{TABLE_SELECTOR} {ROW_SELECTOR}")
    tasks: list[TaskSummary] = []
    for row in rows:
        cells = row.find_all("td")
        if len(cells) < MIN_CELLS:
            continue
        title = cells[COL_TITLE].get("title") or _cell_text(cells, COL_TITLE)
        title = str(title).strip()
        if not title:
            continue
        links = row.find_all("a")
        enter_expr = ""
        analysis_expr = ""
        for link in links:
            onclick = str(link.get("onclick") or "")
            if "chk(" in onclick and not enter_expr:
                enter_expr = onclick
            if "examDetail(" in onclick and not analysis_expr:
                analysis_expr = onclick
        chk_match = CHK_PATTERN.search(enter_expr)
        exercise_id = chk_match.group(1) if chk_match else ""
        class_id = chk_match.group(2) if chk_match else ""
        analysis_match = EXAMDETAIL_PATTERN.search(analysis_expr)
        if not exercise_id and analysis_match:
            exercise_id = analysis_match.group(4)
            class_id = analysis_match.group(2)
        tasks.append(
            TaskSummary(
                task_id=_task_id(kind, exercise_id, title),
                title=title,
                kind=kind,
                exercise_id=exercise_id,
                class_id=class_id,
                status=_cell_text(cells, COL_STATUS),
                start_at=_cell_text(cells, COL_START),
                due_at=_cell_text(cells, COL_DUE),
                duration_text=_cell_text(cells, COL_DURATION),
                operation=_cell_text(cells, COL_OPERATION),
                score=_cell_text(cells, COL_SCORE),
                enter_expr=enter_expr,
                analysis_expr=analysis_expr,
                index_url=index_url,
            )
        )
    return tasks


def scan_tasks(page: Any, index_url: str, kind: TaskKind) -> list[TaskSummary]:
    """打开列表页并解析任务。"""
    page.goto(index_url, wait_until="domcontentloaded", timeout=30_000)
    page.wait_for_selector(TABLE_SELECTOR, timeout=10_000)
    try:
        page.wait_for_function(ROWS_PRESENT_SCRIPT, timeout=ROW_WAIT_TIMEOUT_MS)
    except PlaywrightTimeoutError:
        # 列表为空或加载较慢时继续按当前 DOM 解析，结果由调用方判定。
        LOGGER.warning("等待作业/测试列表行超时: %s", index_url)
    return parse_index_html(page.content(), index_url, kind)


def enter_task(page: Any, task: TaskSummary) -> Any:
    """从列表页点击“开始测试/开始作业”进入作答页。"""
    if not task.exercise_id:
        raise ValueError(f"任务 {task.task_id} 没有 exerciseId，无法进入")
    selector = f"a[onclick*=\"chk('{task.exercise_id}'\"]"
    link = page.locator(selector).first
    if link.count() == 0:
        raise ValueError(f"列表中找不到任务 {task.title} 的开始入口")
    LOGGER.info("进入任务 %s (%s)", task.title, task.exercise_id)
    link.click()
    _handle_pc_switch_dialog(page)
    page.wait_for_url(re.compile(EXAM_URL_PATTERN), timeout=EXAM_LOAD_TIMEOUT_MS)
    page.wait_for_selector(".itest-ques-set", timeout=30_000)
    return page


def _handle_pc_switch_dialog(page: Any) -> None:
    """旧版移动端提示“切换到PC端”时点确认。"""
    dialog = page.locator(".layui-layer")
    try:
        dialog.wait_for(state="visible", timeout=1500)
    except Exception:
        return
    text = dialog.inner_text()
    if "切换到PC端" in text:
        dialog.locator(".layui-layer-btn0").click()
