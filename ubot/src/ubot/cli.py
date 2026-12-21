"""U 校园自动化 CLI。"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from ubot.browser import BrowserError, ChromeSession
from ubot.config import AppConfig, ConfigError, default_config_path, load_config, save_api_key_to_config
from ubot.logging_utils import configure_logging
from ubot.models import TaskKind, TaskSummary
from ubot.scanner import enter_task, scan_tasks
from ubot.state import StateStore
from ubot.study import run_study
from ubot.uadapter import FillError, parse_exam_page
from ubot.workflow import WorkflowError, format_answers, run_solve_flow

LOGGER = logging.getLogger(__name__)
EXAM_URL_MARKER = "enter_exercise_exam"
DEFAULT_HOMEWORK_TYPE = 1
DEFAULT_EXAM_TYPE = 2
STUDY_SPA_MARKER = "ucontent.unipus.cn/_pc_default/pc.html"
MOOCS_HOST_MARKER = "moocs.unipus.cn"
COURSE_START_TEXT = "开始学习"
COURSE_CONTINUE_TEXT = "继续学习"
COURSE_REACTIVATE_TEXT = "重新激活"
COURSE_ENTER_SELECTOR = (
    ".cc_course_intro_btn_goon:visible, "
    f"a:has-text('{COURSE_START_TEXT}'):visible, "
    f"a:has-text('{COURSE_CONTINUE_TEXT}'):visible"
)
COURSE_REACTIVATE_SELECTOR = f".cc_course_intro_btn_activate:visible, text='{COURSE_REACTIVATE_TEXT}'"
COURSE_ENGAGE_TIMEOUT_MS = 30_000
COURSE_PAGE_SETTLE_MS = 2500


def _out(text: str = "") -> None:
    sys.stdout.write(text + "\n")


def _parse_kind(value: str) -> TaskKind:
    try:
        return TaskKind(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("只能是 exam 或 homework") from exc


def _exit_on_error(exc: Exception) -> int:
    LOGGER.error("%s", exc)
    return 1


def _open_session(config: AppConfig) -> ChromeSession:
    return ChromeSession(config.browser)


def cmd_login(args: argparse.Namespace, config: AppConfig) -> int:
    with _open_session(config) as session:
        page = session.new_page(config.web.login_url or config.web.base_url)
        _out(f"专用 Chrome profile: {config.browser.resolved_user_data_dir}")
        _out(f"调试端口: {config.browser.debug_port}")
        _out("请在该 Chrome 窗口登录 U 校园（验证码/扫码由你手动完成）。")
        if not args.no_wait and sys.stdin.isatty():
            input("登录完成后按 Enter 继续...")
        _out(f"当前页面: {page.title()} | {page.url}")
    return 0


def _format_tasks(tasks: list[TaskSummary]) -> str:
    lines = ["序号  任务ID                  类型      状态      成绩  标题"]
    for index, task in enumerate(tasks, start=1):
        lines.append(
            f"{index:<4}  {task.task_id:<22}  {task.kind.value:<8}  {task.status:<8}  "
            f"{task.score or '-':<4}  {task.title}"
        )
    return "\n".join(lines)


def cmd_scan(args: argparse.Namespace, config: AppConfig, state: StateStore) -> int:
    kind = _parse_kind(args.kind)
    index_url = args.url or config.web.default_index_url
    if not index_url:
        default_type = DEFAULT_HOMEWORK_TYPE if kind == TaskKind.HOMEWORK else DEFAULT_EXAM_TYPE
        index_url = f"{config.web.base_url.rstrip('/')}/user/student/homework/index?type={default_type}"
    with _open_session(config) as session:
        page = session.new_page()
        try:
            tasks = scan_tasks(page, index_url, kind)
        finally:
            page.close()
    state.upsert_tasks(tasks)
    if args.json:
        _out(json.dumps([task.to_dict() for task in tasks], ensure_ascii=False, indent=2))
    else:
        _out(_format_tasks(tasks))
    return 0


def _resolve_task(
    args: argparse.Namespace,
    config: AppConfig,
    state: StateStore,
    page: Any,
) -> TaskSummary:
    kind = _parse_kind(args.kind)
    if args.task_id:
        existing = state.get_task(args.task_id)
        if existing is not None:
            return existing
    index_url = args.index_url or config.web.default_index_url
    if not index_url:
        raise WorkflowError("缺少列表页 URL：请传 --index-url 或在配置里设置 web.default_index_url")
    tasks = scan_tasks(page, index_url, kind)
    state.upsert_tasks(tasks)
    if args.task_id:
        match = next((item for item in tasks if item.task_id == args.task_id), None)
        if match is None:
            raise WorkflowError(f"列表中找不到任务 {args.task_id}")
        return match
    if args.exercise_id:
        match = next((item for item in tasks if item.exercise_id == str(args.exercise_id)), None)
        if match is None:
            raise WorkflowError(f"列表中找不到 exerciseId={args.exercise_id}")
        return match
    if args.title:
        match = next((item for item in tasks if args.title in item.title), None)
        if match is None:
            raise WorkflowError(f"列表中找不到标题包含 {args.title!r} 的任务")
        return match
    raise WorkflowError("请指定 --task-id、--exercise-id 或 --title")


def _execute_on_page(
    page: Any,
    task: TaskSummary,
    args: argparse.Namespace,
    config: AppConfig,
    state: StateStore,
) -> int:
    questions_preview = parse_exam_page(page)
    _out(f"任务: {task.title} | 题目: {len(questions_preview)} 题 | 倒计时: {_preview_timer(page)}")
    report = run_solve_flow(
        page,
        task,
        config,
        state,
        dry_run=args.dry_run,
        no_submit=args.no_submit,
        yes=args.yes,
    )
    questions = parse_exam_page(page)
    _out(format_answers(questions, report["answers"]))
    if args.dry_run:
        _out("dry-run 完成：未填写页面，未提交。")
    elif report.get("submitted"):
        _out("提交成功。")
    elif report.get("review_indexes"):
        _out(f"存在需复核题，未提交: {report['review_indexes']}")
    else:
        _out("已完成填写/校验，但未提交。")
    return 0


def _preview_timer(page: Any) -> str:
    locator = page.locator("#daojishi")
    try:
        if locator.count() > 0:
            return locator.first.inner_text().strip()
    except Exception:
        return ""
    return ""


def cmd_solve(args: argparse.Namespace, config: AppConfig, state: StateStore) -> int:
    kind = _parse_kind(args.kind)
    with _open_session(config) as session:
        if args.current_url:
            page = session.find_page(EXAM_URL_MARKER)
            if page is None:
                raise WorkflowError("当前 Chrome 没有作答页（URL 含 enter_exercise_exam）")
            task = TaskSummary(
                task_id=args.task_id or "current-tab",
                title=args.title or "current-exam",
                kind=kind,
                index_url="",
            )
            return _execute_on_page(page, task, args, config, state)
        page = session.new_page()
        task = _resolve_task(args, config, state, page)
        enter_task(page, task)
        return _execute_on_page(page, task, args, config, state)


def cmd_resume(args: argparse.Namespace, config: AppConfig, state: StateStore) -> int:
    task_id = args.task_id or state.latest_started_task_id()
    if not task_id:
        raise WorkflowError("没有可恢复的任务记录")
    task = state.get_task(task_id)
    if task is None:
        raise WorkflowError(f"状态库里找不到任务 {task_id}")
    with _open_session(config) as session:
        page = session.new_page()
        if not task.index_url:
            raise WorkflowError(f"任务 {task_id} 缺少列表页 URL，无法恢复")
        scan_tasks(page, task.index_url, task.kind)
        enter_task(page, task)
        return _execute_on_page(page, task, args, config, state)


def _open_study_page(session: ChromeSession, args: argparse.Namespace, url: str) -> Any:
    if args.current:
        marker = args.url or STUDY_SPA_MARKER
        page = session.find_page(marker)
        if page is None:
            raise WorkflowError("当前 Chrome 没有打开的自学学习页")
        return page
    if args.course_url:
        page = session.new_page(args.course_url)
        page.wait_for_timeout(COURSE_PAGE_SETTLE_MS)
        start_link = page.locator(COURSE_ENTER_SELECTOR).first
        if start_link.count() == 0:
            if page.locator(COURSE_REACTIVATE_SELECTOR).count() > 0:
                raise WorkflowError("课程已过期，请先在课程页手动重新激活后再刷")
            raise WorkflowError("课程页没有『开始学习/继续学习』入口")
        start_link.click()
        page.wait_for_url(re.compile(r"pc\.html"), timeout=COURSE_ENGAGE_TIMEOUT_MS)
        page.wait_for_timeout(COURSE_PAGE_SETTLE_MS)
        return page
    page = session.new_page(url)
    if MOOCS_HOST_MARKER in url:
        page.wait_for_timeout(COURSE_PAGE_SETTLE_MS)
        if "暂无课程" in page.inner_text("body"):
            page.close()
            raise WorkflowError("UMOOCs 当前账号没有在学课程")
    return page


def cmd_study(args: argparse.Namespace, config: AppConfig, state: StateStore) -> int:
    url = args.url or config.web.base_url
    with _open_session(config) as session:
        page = _open_study_page(session, args, url)
        report = run_study(
            page,
            config,
            state,
            max_items=args.max_items,
            dwell_seconds=args.dwell_seconds,
            playback_rate=args.rate,
            dry_run=args.dry_run,
        )
    _out(yaml.safe_dump(report.to_dict(), allow_unicode=True, sort_keys=False).strip())
    return 0


def cmd_config(args: argparse.Namespace, config: AppConfig) -> int:
    _out(yaml.safe_dump(config.sanitized_dict(), allow_unicode=True, sort_keys=False).strip())
    return 0


def cmd_set_key(args: argparse.Namespace, config: AppConfig) -> int:
    value = getpass.getpass("请输入 API key（输入不回显）: ").strip()
    if not value:
        _out("未输入内容，已取消。")
        return 1
    confirm = getpass.getpass("请再次输入确认: ").strip()
    if value != confirm:
        _out("两次输入不一致，未保存。")
        return 1
    if args.storage == "file":
        path = config.ai.store_file_api_key(value)
        _out(f"API key 已保存到本地密钥文件 {path}（权限 600）。")
        return 0
    config_path = args.config if args.config is not None else default_config_path()
    path = save_api_key_to_config(config_path, value)
    _out(f"API key 已写入配置文件 {path} 的 ai.api_key 字段（权限 600）。")
    return 0


def cmd_doctor(args: argparse.Namespace, config: AppConfig) -> int:
    checks: list[tuple[str, bool, str]] = []
    chrome_path = Path(config.browser.chrome_path).expanduser()
    checks.append(("Chrome", chrome_path.exists(), str(chrome_path)))
    try:
        import playwright  # noqa: F401

        playwright_ok = True
    except ImportError:
        playwright_ok = False
    checks.append(("Playwright", playwright_ok, "python -m pip install -e .[dev]"))
    try:
        api_key_source = config.ai.api_key_source()
    except ConfigError as exc:
        api_key_source = ""
        api_key_detail = str(exc)
    else:
        api_key_detail = api_key_source or "运行 python -m ubot set-key 配置"
    checks.append(("官方 API Key", bool(api_key_source), api_key_detail))
    whisper_python = Path(config.audio.whisper_python).expanduser()
    checks.append(("Whisper Python", whisper_python.exists(), str(whisper_python)))
    failed = False
    for name, ok, detail in checks:
        mark = "OK" if ok else "MISSING"
        if not ok:
            failed = True
        _out(f"[{mark}] {name}: {detail}")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ubot", description="U 校园旧版自动化助手")
    parser.add_argument("--config", type=Path, default=None, help="配置文件路径")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    login = sub.add_parser("login", help="打开专用 Chrome 并手动登录")
    login.add_argument("--no-wait", action="store_true")

    scan = sub.add_parser("scan", help="扫描作业/测试列表")
    scan.add_argument("--kind", choices=["exam", "homework"], default="exam")
    scan.add_argument("--url", default="", help="列表页完整 URL")
    scan.add_argument("--json", action="store_true")

    solve = sub.add_parser("solve", help="解析/求解/填写/提交")
    solve.add_argument("--current-url", action="store_true", help="附着当前已打开的作答页")
    solve.add_argument("--task-id", default=None)
    solve.add_argument("--exercise-id", default=None)
    solve.add_argument("--title", default=None)
    solve.add_argument("--index-url", default="")
    solve.add_argument("--kind", choices=["exam", "homework"], default="exam")
    solve.add_argument("--dry-run", action="store_true")
    solve.add_argument("--no-submit", action="store_true")
    solve.add_argument("--yes", action="store_true", help="跳过提交前终端确认")

    resume = sub.add_parser("resume", help="恢复最近一次 started 任务")
    resume.add_argument("--task-id", default=None)
    resume.add_argument("--dry-run", action="store_true")
    resume.add_argument("--no-submit", action="store_true")
    resume.add_argument("--yes", action="store_true")

    study = sub.add_parser("study", help="自学课程刷时长")
    study.add_argument("--url", default="")
    study.add_argument("--course-url", default="", help="课程目录页 URL（自动点击『开始学习』）")
    study.add_argument("--current", action="store_true", help="附着当前已打开的 ucontent 学习页")
    study.add_argument("--max-items", type=int, default=None)
    study.add_argument("--dwell-seconds", type=int, default=None)
    study.add_argument("--rate", type=float, default=None)
    study.add_argument("--dry-run", action="store_true")

    set_key = sub.add_parser("set-key", help="保存 API key 到配置文件或本地 600 密钥文件")
    set_key.add_argument("--storage", choices=["config", "file"], default="config")

    sub.add_parser("config", help="打印脱敏配置")
    sub.add_parser("doctor", help="环境自检")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        _out(f"配置错误: {exc}")
        return 2
    configure_logging(config.log_dir, verbose=args.verbose)
    handlers: dict[str, Any] = {
        "login": lambda: cmd_login(args, config),
        "scan": lambda: _with_state(config, lambda state: cmd_scan(args, config, state)),
        "solve": lambda: _with_state(config, lambda state: cmd_solve(args, config, state)),
        "resume": lambda: _with_state(config, lambda state: cmd_resume(args, config, state)),
        "study": lambda: _with_state(config, lambda state: cmd_study(args, config, state)),
        "config": lambda: cmd_config(args, config),
        "set-key": lambda: cmd_set_key(args, config),
        "doctor": lambda: cmd_doctor(args, config),
    }
    try:
        return int(handlers[args.command]())
    except (BrowserError, ConfigError, FillError, WorkflowError, ValueError) as exc:
        return _exit_on_error(exc)


def _with_state(config: AppConfig, callback: Any) -> int:
    with StateStore(config.db_path) as state:
        return int(callback(state))


if __name__ == "__main__":
    raise SystemExit(main())
