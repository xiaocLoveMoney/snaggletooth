"""本机 Chrome 启动与 CDP 附加。"""

from __future__ import annotations

import logging
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ubot.config import BrowserConfig

LOGGER = logging.getLogger(__name__)
CDP_PROBE_TIMEOUT_SECONDS = 0.6
CDP_START_TIMEOUT_SECONDS = 25.0
POLL_INTERVAL_SECONDS = 0.25
NAVIGATION_TIMEOUT_MS = 30_000
CDP_PATH = "/json/version"


class BrowserError(RuntimeError):
    """Chrome 启动/连接失败。"""


def cdp_ready(port: int) -> bool:
    """探测本机调试端口是否已就绪。"""
    url = f"http://127.0.0.1:{port}{CDP_PATH}"
    try:
        with urllib.request.urlopen(url, timeout=CDP_PROBE_TIMEOUT_SECONDS) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def wait_for_cdp(port: int, timeout_seconds: float = CDP_START_TIMEOUT_SECONDS) -> bool:
    """等待 Chrome 调试端口可用。"""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if cdp_ready(port):
            return True
        time.sleep(POLL_INTERVAL_SECONDS)
    return False


class ChromeSession:
    """连接到专用 Chrome 配置目录的 Playwright 会话。

    会话退出只断开 CDP 连接，不杀掉 Chrome，方便保留登录态与人工接管。
    """

    def __init__(self, config: BrowserConfig, extra_args: tuple[str, ...] = ()) -> None:
        self.config = config
        self.extra_args = extra_args
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None

    def start(self) -> ChromeSession:
        """确保 Chrome 已启动并连接。"""
        if not cdp_ready(self.config.debug_port):
            self._launch_chrome()
        if not wait_for_cdp(self.config.debug_port):
            raise BrowserError(f"Chrome 调试端口 {self.config.debug_port} 未就绪；请手动启动专用 Chrome 后重试")
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{self.config.debug_port}")
        except Exception as exc:
            self._playwright.stop()
            self._playwright = None
            raise BrowserError(f"连接 Chrome CDP 失败: {exc}") from exc
        contexts = self._browser.contexts
        self._context = contexts[0] if contexts else self._browser.new_context()
        return self

    def _launch_chrome(self) -> None:
        chrome_path = Path(self.config.chrome_path).expanduser()
        if not chrome_path.exists():
            raise BrowserError(f"找不到 Chrome 可执行文件: {chrome_path}")
        user_data_dir = self.config.resolved_user_data_dir
        user_data_dir.mkdir(parents=True, exist_ok=True)
        command = [
            str(chrome_path),
            f"--remote-debugging-port={self.config.debug_port}",
            f"--user-data-dir={user_data_dir}",
            "--remote-allow-origins=*",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if not self.config.visible:
            command.append("--headless=new")
        command.extend(self.extra_args)
        command.append("about:blank")
        LOGGER.info("启动 Chrome profile=%s port=%s", user_data_dir, self.config.debug_port)
        try:
            subprocess.Popen(  # noqa: S603 - 固定可执行文件与受控参数
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            raise BrowserError(f"启动 Chrome 失败: {exc}") from exc

    @property
    def context(self) -> Any:
        """Playwright BrowserContext。"""
        if self._context is None:
            raise BrowserError("ChromeSession 尚未 start()")
        return self._context

    def new_page(self, url: str | None = None) -> Any:
        """新建标签页，可选直接打开 URL。"""
        page = self.context.new_page()
        if url:
            page.goto(url, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS)
        return page

    def find_page(self, url_substring: str) -> Any | None:
        """按 URL 子串查找现有标签页。"""
        for page in self.context.pages:
            if url_substring in page.url:
                return page
        return None

    def close(self) -> None:
        """断开 Playwright，不关闭 Chrome。"""
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None
            self._browser = None
            self._context = None

    def __enter__(self) -> ChromeSession:
        return self.start()

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
