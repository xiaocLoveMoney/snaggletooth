"""OpenAI 兼容客户端与 JSON 提取测试。"""

from __future__ import annotations

import json

import pytest

from ubot.solver.llm import LlmError, extract_json


def test_extract_json_plain() -> None:
    assert extract_json('{"answers": []}') == {"answers": []}


def test_extract_json_with_fence_and_text() -> None:
    text = 'Here is result:\n```json\n{"answer":"A","confidence":0.9}\n```\nThanks'
    assert extract_json(text)["answer"] == "A"


def test_extract_json_embedded_object() -> None:
    text = 'prefix {"a": 1, "b": [2, 3]} suffix'
    assert extract_json(text) == {"a": 1, "b": [2, 3]}


def test_extract_json_invalid_raises() -> None:
    with pytest.raises(LlmError):
        extract_json("not json at all")


def test_json_roundtrip() -> None:
    payload = {"answers": [{"question_index": 1, "answer": "B", "confidence": 0.95}]}
    assert json.loads(json.dumps(payload)) == payload
