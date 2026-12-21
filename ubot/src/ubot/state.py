"""SQLite 状态与缓存。"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from ubot.models import AnswerDraft, TaskSummary

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
    task_id TEXT NOT NULL,
    question_index INTEGER NOT NULL,
    answer_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (task_id, question_index)
);
CREATE TABLE IF NOT EXISTS cache (
    cache_key TEXT PRIMARY KEY,
    cache_value TEXT NOT NULL,
    updated_at REAL NOT NULL
);
"""


class StateStore:
    """任务、作答记录与转写缓存的状态库。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.db_path)
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    def __enter__(self) -> StateStore:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def close(self) -> None:
        """关闭连接。"""
        self.connection.close()

    def upsert_tasks(self, tasks: list[TaskSummary]) -> None:
        """保存扫描到的任务列表。"""
        now = time.time()
        with self.connection:
            for task in tasks:
                self.connection.execute(
                    """
                    INSERT INTO tasks(task_id, kind, title, status, payload_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        kind=excluded.kind,
                        title=excluded.title,
                        status=excluded.status,
                        payload_json=excluded.payload_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        task.task_id,
                        task.kind.value,
                        task.title,
                        task.status,
                        json.dumps(task.to_dict(), ensure_ascii=False),
                        now,
                    ),
                )
        self.connection.commit()

    def list_tasks(self) -> list[TaskSummary]:
        """读取全部任务，新的在前。"""
        rows = self.connection.execute("SELECT payload_json FROM tasks ORDER BY updated_at DESC").fetchall()
        return [TaskSummary.from_dict(json.loads(row[0])) for row in rows]

    def get_task(self, task_id: str) -> TaskSummary | None:
        """按 ID 查任务。"""
        row = self.connection.execute("SELECT payload_json FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if not row:
            return None
        return TaskSummary.from_dict(json.loads(row[0]))

    def record_attempt(self, task_id: str, status: str, payload: dict[str, object]) -> None:
        """记录一次进入/提交尝试。"""
        with self.connection:
            self.connection.execute(
                "INSERT INTO attempts(task_id, status, payload_json, updated_at) VALUES (?, ?, ?, ?)",
                (task_id, status, json.dumps(payload, ensure_ascii=False), time.time()),
            )
        self.connection.commit()

    def latest_started_task_id(self) -> str | None:
        """最近一次开始但未标记提交的任务 ID。"""
        row = self.connection.execute(
            "SELECT task_id FROM attempts WHERE status = 'started' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return str(row[0]) if row else None

    def save_answer(self, task_id: str, answer: AnswerDraft) -> None:
        """保存单题答案。"""
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO answers(task_id, question_index, answer_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(task_id, question_index) DO UPDATE SET
                    answer_json=excluded.answer_json,
                    updated_at=excluded.updated_at
                """,
                (task_id, answer.question_index, json.dumps(answer.to_dict(), ensure_ascii=False), time.time()),
            )
        self.connection.commit()

    def get_answers(self, task_id: str) -> list[AnswerDraft]:
        """读取某任务全部答案。"""
        rows = self.connection.execute(
            "SELECT answer_json FROM answers WHERE task_id = ? ORDER BY question_index",
            (task_id,),
        ).fetchall()
        return [AnswerDraft.from_dict(json.loads(row[0])) for row in rows]

    def cache_get(self, key: str) -> str | None:
        """读取缓存。"""
        row = self.connection.execute("SELECT cache_value FROM cache WHERE cache_key = ?", (key,)).fetchone()
        return str(row[0]) if row else None

    def cache_set(self, key: str, value: str) -> None:
        """写缓存。"""
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO cache(cache_key, cache_value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    cache_value=excluded.cache_value,
                    updated_at=excluded.updated_at
                """,
                (key, value, time.time()),
            )
        self.connection.commit()
