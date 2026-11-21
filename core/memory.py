"""SQLite による会話履歴とユーザー設定の保存。

接続を作成したスレッド (メインスレッド) からのみ利用すること。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from core.gemini_client import ChatTurn

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('user', 'model')),
    text TEXT NOT NULL,
    expression TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Memory:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path))
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # --- 会話履歴 ---
    def add_message(self, role: str, text: str, expression: str | None = None) -> None:
        self._conn.execute(
            "INSERT INTO messages (role, text, expression) VALUES (?, ?, ?)",
            (role, text, expression),
        )
        self._conn.commit()

    def recent_turns(self, limit: int) -> list[ChatTurn]:
        if limit <= 0:
            return []
        rows = self._conn.execute(
            "SELECT role, text FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [ChatTurn(role=r, text=t) for r, t in reversed(rows)]

    def count_messages(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]

    def clear_history(self) -> None:
        self._conn.execute("DELETE FROM messages")
        self._conn.commit()

    # --- 設定 ---
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._conn.commit()
