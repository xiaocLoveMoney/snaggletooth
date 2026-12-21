"""自学课程刷时长：播放媒体、等待完成、尝试进入下一节。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from ubot.config import AppConfig
from ubot.state import StateStore

LOGGER = logging.getLogger(__name__)
MEDIA_POLL_MS = 2000
MEDIA_FINISH_EPSILON_SECONDS = 0.8
MAX_IDLE_POLLS = 3
STUDY_CACHE_KEY = "study:last_run"
SPA_URL_MARKER = "ucontent.unipus.cn"
SPA_LOAD_TIMEOUT_MS = 15_000
SPA_SETTLE_MS = 1500
SPA_STOP_TIMEOUT_MS = 5000
SPA_DWELL_SLICE_MS = 5000
DIALOG_BUTTON_TEXTS = ("确定", "我知道了", "知道了")
CATALOG_ITEMS_SCRIPT = """
() => Array.from(document.querySelectorAll('li.group.courseware')).map((li, index) => {
  const link = li.querySelector('a[title]');
  return {
    index,
    title: link ? link.title.trim() : '',
    active: li.classList.contains('active'),
  };
})
"""
DISMISS_DIALOG_SCRIPT = """
() => {
  const texts = ['确定', '我知道了', '知道了'];
  const buttons = Array.from(document.querySelectorAll('button, .okButton, .layui-layer-btn0'));
  const target = buttons.find((el) => {
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0 && texts.includes((el.innerText || '').trim());
  });
  if (!target) return false;
  target.click();
  return true;
}
"""
CLICK_CATALOG_ITEM_SCRIPT = """
(index) => {
  const items = Array.from(document.querySelectorAll('li.group.courseware'));
  const li = items[index];
  const link = li && li.querySelector('a[title]');
  if (!link) return '';
  link.click();
  return link.title.trim();
}
"""
STOP_TIMELINE_SCRIPT = f"""
async () => {{
  if (!window.timeline || window.timeline.state !== 'STATE_START') return false;
  return await new Promise((resolve) => {{
    let done = false;
    const finish = () => {{
      if (done) return;
      done = true;
      resolve(true);
    }};
    setTimeout(finish, {SPA_STOP_TIMEOUT_MS});
    try {{
      window.timeline.stop(finish);
    }} catch (err) {{
      finish();
    }}
  }});
}}
"""


@dataclass(frozen=True)
class StudyReport:
    """一次自学任务的摘要。"""

    items_processed: int
    media_played: int
    elapsed_seconds: float
    stopped_reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "items_processed": self.items_processed,
            "media_played": self.media_played,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "stopped_reason": self.stopped_reason,
        }


def _media_snapshot(page: Any) -> list[dict[str, object]]:
    return list(
        page.evaluate(
            """
            () => Array.from(document.querySelectorAll('video, audio')).map((m, idx) => ({
              idx,
              duration: Number.isFinite(m.duration) ? m.duration : 0,
              currentTime: Number.isFinite(m.currentTime) ? m.currentTime : 0,
              paused: m.paused,
              ended: m.ended,
              readyState: m.readyState
            }))
            """
        )
    )


def _play_media(page: Any, playback_rate: float) -> int:
    return int(
        page.evaluate(
            """
            (rate) => {
              const medias = Array.from(document.querySelectorAll('video, audio'));
              let started = 0;
              medias.forEach((m) => {
                try {
                  m.muted = true;
                  m.playbackRate = rate;
                  const promise = m.play();
                  if (promise && promise.catch) promise.catch(() => {});
                  started += 1;
                } catch (e) {
                  // 单个媒体失败不影响其他媒体
                }
              });
              return started;
            }
            """,
            playback_rate,
        )
    )


def _wait_media_complete(page: Any, playback_rate: float) -> tuple[bool, int]:
    idle_polls = 0
    while idle_polls < MAX_IDLE_POLLS:
        snapshots = _media_snapshot(page)
        active = [item for item in snapshots if item["duration"] and not item["ended"]]
        if not active:
            return True, 0
        pending = [
            item
            for item in active
            if float(item["currentTime"]) + MEDIA_FINISH_EPSILON_SECONDS < float(item["duration"])
        ]
        if not pending:
            return True, 0
        playing = _play_media(page, playback_rate)
        if playing:
            idle_polls = 0
        else:
            idle_polls += 1
        page.wait_for_timeout(MEDIA_POLL_MS)
    return False, len(active)


def _click_next(page: Any, selectors: tuple[str, ...]) -> bool:
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if locator.count() == 0 or not locator.is_visible() or not locator.is_enabled():
                continue
            locator.click()
            return True
        except Exception as exc:
            LOGGER.debug("点击下一节选择器失败 %s: %s", selector, exc)
            continue
    return False


def _dismiss_dialogs(page: Any) -> bool:
    try:
        return bool(page.evaluate(DISMISS_DIALOG_SCRIPT))
    except Exception as exc:
        LOGGER.debug("关闭弹窗失败: %s", exc)
        return False


def _catalog_items(page: Any) -> list[dict[str, object]]:
    return list(page.evaluate(CATALOG_ITEMS_SCRIPT))


def _is_spa_courseware(page: Any) -> bool:
    if SPA_URL_MARKER not in page.url:
        return False
    try:
        return len(_catalog_items(page)) > 0
    except Exception:
        return False


def _click_catalog_item(page: Any, index: int) -> str:
    title = str(page.evaluate(CLICK_CATALOG_ITEM_SCRIPT, index) or "")
    if not title:
        return ""
    page.wait_for_timeout(SPA_SETTLE_MS)
    _dismiss_dialogs(page)
    page.wait_for_timeout(500)
    return title


def _stop_timeline(page: Any) -> bool:
    try:
        return bool(page.evaluate(STOP_TIMELINE_SCRIPT))
    except Exception as exc:
        LOGGER.debug("停止 timeline 失败: %s", exc)
        return False


def _run_spa_study(
    page: Any,
    state: StateStore,
    limit: int,
    dwell: int,
    dry_run: bool,
) -> StudyReport:
    started = time.monotonic()
    _dismiss_dialogs(page)
    items = _catalog_items(page)
    if not items:
        return StudyReport(0, 0, time.monotonic() - started, "no_catalog")
    active_indexes = [int(item["index"]) for item in items if item.get("active")]
    active_index = active_indexes[0] if active_indexes else -1
    timeline_state = page.evaluate("() => window.timeline ? window.timeline.state : ''")
    if active_index >= 0 and timeline_state == "STATE_START":
        start_index = active_index
    elif active_index >= 0:
        start_index = active_index + 1
    else:
        start_index = 0
    if start_index >= len(items):
        start_index = 0
    if dry_run:
        media_count = len(_media_snapshot(page))
        LOGGER.info("dry-run: 目录共 %s 项，当前索引 %s，起始索引 %s", len(items), active_index, start_index)
        return StudyReport(0, media_count, time.monotonic() - started, "dry_run")
    items_processed = 0
    media_played = 0
    stopped_reason = "max_items"
    end_index = min(len(items), start_index + limit)
    for index in range(start_index, end_index):
        if index == active_index and timeline_state == "STATE_START" and items_processed == 0:
            title = str(items[index]["title"])
        else:
            title = _click_catalog_item(page, index)
        if not title:
            stopped_reason = "no_catalog_item"
            break
        items_processed += 1
        LOGGER.info("自学 [%s/%s] %s", items_processed, end_index - start_index, title)
        if page.locator("video, audio").count() > 0:
            media_played += _play_media(page, 1.0)
            page.wait_for_timeout(SPA_SETTLE_MS)
        remaining_ms = max(0, int(dwell * 1000))
        while remaining_ms > 0:
            slice_ms = min(remaining_ms, SPA_DWELL_SLICE_MS)
            page.wait_for_timeout(slice_ms)
            remaining_ms -= slice_ms
            _dismiss_dialogs(page)
        state.cache_set(STUDY_CACHE_KEY, f"{time.time():.0f}|{items_processed}|{index}")
    _stop_timeline(page)
    elapsed = time.monotonic() - started
    return StudyReport(items_processed, media_played, elapsed, stopped_reason)


def run_study(
    page: Any,
    config: AppConfig,
    state: StateStore,
    *,
    max_items: int | None = None,
    dwell_seconds: int | None = None,
    playback_rate: float | None = None,
    dry_run: bool = False,
) -> StudyReport:
    """驱动当前自学页面；先播放媒体，否则停留等待，再尝试下一节。"""
    limit = max_items if max_items is not None else config.study.max_items
    dwell = dwell_seconds if dwell_seconds is not None else config.study.dwell_seconds
    rate = playback_rate if playback_rate is not None else config.study.playback_rate
    started = time.monotonic()
    if _is_spa_courseware(page):
        return _run_spa_study(page, state, limit, dwell, dry_run)
    items = 0
    media_played = 0
    stopped_reason = "max_items"
    if dry_run:
        snapshots = _media_snapshot(page)
        LOGGER.info("dry-run: 当前页面有 %s 个媒体元素", len(snapshots))
        return StudyReport(0, len(snapshots), time.monotonic() - started, "dry_run")
    while items < limit:
        LOGGER.info("自学处理第 %s 项: %s", items + 1, page.url)
        if page.locator("video, audio").count() > 0:
            media_played += _play_media(page, rate)
            completed, pending = _wait_media_complete(page, rate)
            if not completed:
                stopped_reason = f"media_timeout({pending})"
                break
        else:
            remaining_ms = int(dwell * 1000)
            while remaining_ms > 0:
                slice_ms = min(remaining_ms, 5000)
                page.wait_for_timeout(slice_ms)
                remaining_ms -= slice_ms
        items += 1
        if not _click_next(page, config.study.next_selectors):
            stopped_reason = "no_next"
            break
        page.wait_for_timeout(1000)
    else:
        stopped_reason = "max_items"
    elapsed = time.monotonic() - started
    state.cache_set(STUDY_CACHE_KEY, f"{time.time():.0f}|{items}|{stopped_reason}")
    return StudyReport(items, media_played, elapsed, stopped_reason)
