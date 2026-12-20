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
