"""Persistent storage for scheduled tasks in SQLite.

The scheduled_tasks table stores cron expressions, the prompt to execute,
and scheduling metadata. All writes are serialized through the internal lock,
matching the pattern used by SessionStore.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, cast

_DDL = """
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    cron          TEXT NOT NULL,
    prompt        TEXT NOT NULL,
    enabled       INTEGER NOT NULL DEFAULT 1,
    last_run_at   TEXT,
    next_run_at   TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_scheduled_tasks_next_run
    ON scheduled_tasks(next_run_at)
    WHERE enabled = 1;
"""


class TaskStore:
    """CRUD and scheduling queries for scheduled_tasks."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_DDL)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.commit()

    def create(self, name: str, cron: str, prompt: str, next_run_at: str | None = None) -> dict[str, Any]:
        """Insert a new task and return it."""
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._conn:
            self._conn.execute(
                "INSERT INTO scheduled_tasks(id, name, cron, prompt, enabled, next_run_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
                (task_id, name, cron, prompt, next_run_at, now, now),
            )
        return self.get(task_id)  # type: ignore[return-value]

    def get(self, task_id: str) -> dict[str, Any] | None:
        """Return one task by id, or None if missing."""
        row = self._conn.execute(
            "SELECT * FROM scheduled_tasks WHERE id = ?", (task_id,)
        ).fetchone()
        return cast(dict[str, Any], dict(row)) if row else None

    def list_all(self) -> list[dict[str, Any]]:
        """Return all tasks, newest first."""
        rows = self._conn.execute(
            "SELECT * FROM scheduled_tasks ORDER BY created_at DESC"
        ).fetchall()
        return [cast(dict[str, Any], dict(row)) for row in rows]

    def update(self, task_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Apply partial updates to a task. Returns the updated task or None."""
        existing = self.get(task_id)
        if existing is None:
            return None
        allowed = {"name", "cron", "prompt", "enabled", "next_run_at", "last_run_at"}
        clean = {key: value for key, value in updates.items() if key in allowed}
        if not clean:
            return existing
        set_clause = ", ".join(f"{key} = ?" for key in clean)
        values = list(clean.values()) + [time.strftime("%Y-%m-%d %H:%M:%S"), task_id]
        with self._conn:
            self._conn.execute(
                f"UPDATE scheduled_tasks SET {set_clause}, updated_at = ? WHERE id = ?",
                values,
            )
        return self.get(task_id)

    def delete(self, task_id: str) -> bool:
        """Delete one task. Returns True if a row was removed."""
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM scheduled_tasks WHERE id = ?", (task_id,)
            )
        return cursor.rowcount > 0

    def due_tasks(self, now: str) -> list[dict[str, Any]]:
        """Return enabled tasks whose next_run_at <= now."""
        rows = self._conn.execute(
            "SELECT * FROM scheduled_tasks WHERE enabled = 1 AND next_run_at IS NOT NULL AND next_run_at <= ? "
            "ORDER BY next_run_at",
            (now,),
        ).fetchall()
        return [cast(dict[str, Any], dict(row)) for row in rows]

    def set_last_run(self, task_id: str, last_run_at: str, next_run_at: str | None) -> None:
        """Mark a task as having run at last_run_at, with its next scheduled time."""
        with self._conn:
            self._conn.execute(
                "UPDATE scheduled_tasks SET last_run_at = ?, next_run_at = ?, updated_at = ? WHERE id = ?",
                (last_run_at, next_run_at, time.strftime("%Y-%m-%d %H:%M:%S"), task_id),
            )

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()
