"""OpenAI 兼容 Chat Completions 客户端。"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any
from urllib.parse import urljoin

import httpx

from ubot.config import AiConfig

LOGGER = logging.getLogger(__name__)
JSON_FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRIES = 2
RETRY_BACKOFF_SECONDS = 1.5
SUCCESS_STATUS = 200


class LlmError(RuntimeError):
    """模型调用或响应解析失败。"""


def extract_json(text: str) -> Any:
    """从模型文本中提取 JSON，兼容 ```json 围栏与前后说明。"""
    stripped = text.strip()
    fence = JSON_FENCE_PATTERN.search(stripped)
    if fence:
        stripped = fence.group(1).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        for index, char in enumerate(stripped):
            if char not in "[{":
                continue
            try:
                value, _ = decoder.raw_decode(stripped[index:])
                return value
            except json.JSONDecodeError:
                continue
    raise LlmError("模型返回内容不是有效 JSON")


class OpenAiCompatibleClient:
    """最小可用的 OpenAI 兼容客户端（/chat/completions）。"""

    def __init__(self, config: AiConfig, http_client: httpx.Client | None = None) -> None:
        self.config = config
        self._api_key = config.resolve_api_key()
        self._client = http_client or httpx.Client(timeout=config.timeout_seconds)
        self._owns_client = http_client is None

    def close(self) -> None:
        """关闭内部 HTTP 客户端。"""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> OpenAiCompatibleClient:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    @property
    def endpoint(self) -> str:
        """Chat Completions 完整 URL。"""
        return urljoin(self.config.base_url.rstrip("/") + "/", "chat/completions")

    def chat(
        self,
        system: str,
        user_content: str | list[dict[str, Any]],
        *,
        model: str | None = None,
    ) -> str:
        """发送一次对话并返回 assistant 文本。"""
        payload: dict[str, Any] = {
            "model": model or self.config.model,
            "temperature": self.config.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        last_error = ""
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = self._client.post(self.endpoint, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                last_error = f"HTTP 请求失败: {exc}"
            else:
                if response.status_code == SUCCESS_STATUS:
                    try:
                        data = response.json()
                        content = data["choices"][0]["message"]["content"]
                    except (ValueError, KeyError, IndexError, TypeError) as exc:
                        raise LlmError(f"模型响应结构异常: {exc}") from exc
                    if not isinstance(content, str) or not content.strip():
                        raise LlmError("模型返回空内容")
                    return content
                last_error = f"模型接口返回 {response.status_code}: {response.text[:300]}"
                if response.status_code not in RETRY_STATUS_CODES:
                    raise LlmError(last_error)
            if attempt < MAX_RETRIES:
                LOGGER.warning("模型请求失败，%s 秒后重试: %s", RETRY_BACKOFF_SECONDS, last_error)
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
        raise LlmError(last_error)

    def chat_json(
        self,
        system: str,
        user_content: str | list[dict[str, Any]],
        *,
        model: str | None = None,
    ) -> Any:
        """发送对话并把返回解析成 JSON。"""
        content = self.chat(system, user_content, model=model)
        return extract_json(content)
