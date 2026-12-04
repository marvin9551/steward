"""Model access to the same scheduled tasks the web UI manages."""

from __future__ import annotations

import json
from typing import Any

from steward.tools.base import ToolContext, tool


@tool(
    "scheduled_tasks",
    "List, create, update, delete or run scheduled tasks. Cron uses the server's local timezone "
    "(minute hour day month weekday). Query IDs with list before changing existing tasks. "
    "Mutations require permission; unattended tasks cannot request interactive approval. "
    "Tasks execute only while steward web is running; run requires an active scheduler.",
    {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "create", "update", "delete", "run"],
                "default": "list",
            },
            "task_id": {"type": "string"},
            "name": {"type": "string"},
            "cron": {"type": "string"},
            "prompt": {"type": "string"},
            "enabled": {"type": "boolean"},
        },
        "additionalProperties": False,
    },
)
async def scheduled_tasks(
    ctx: ToolContext,
    action: str = "list",
    task_id: str = "",
    name: str | None = None,
    cron: str | None = None,
    prompt: str | None = None,
    enabled: bool | None = None,
) -> str:
    # Import at call time: the scheduler engine also imports Runner and tools.
    from steward.scheduler.actions import create_task, update_task
    from steward.scheduler.store import TaskStore

    if ctx.config is None:
        return "ERROR: scheduled task storage is unavailable"
    if action not in ("list", "create", "update", "delete", "run"):
        raise ValueError("unknown scheduled task action")
    if action in ("update", "delete", "run") and not task_id:
        raise ValueError("task_id is required")
    if action == "run":
        if ctx.run_task is None:
            return "ERROR: immediate execution requires an interactive steward web session"
        try:
            return json.dumps({"session_id": ctx.run_task(task_id), "ok": True})
        except KeyError:
            return f"ERROR: no such task: {task_id}"
    store = TaskStore(ctx.config.db_path)
    try:
        result: object
        if action == "list":
            result = {"tasks": [{**row, "enabled": bool(row["enabled"])} for row in store.list_all()]}
        elif action == "create":
            if name is None or cron is None or prompt is None:
                raise ValueError("name, cron and prompt are required")
            result = create_task(store, name, cron, prompt)
            if enabled is not None:
                result = update_task(store, str(result["id"]), {"enabled": enabled})
        elif action == "update":
            updates: dict[str, Any] = {
                key: value
                for key, value in {"name": name, "cron": cron, "prompt": prompt, "enabled": enabled}.items()
                if value is not None
            }
            if not updates:
                raise ValueError("provide at least one field to update")
            result = update_task(store, task_id, updates)
            if result is None:
                return f"ERROR: no such task: {task_id}"
        else:
            if not store.delete(task_id):
                return f"ERROR: no such task: {task_id}"
            result = {"deleted": True}
        return json.dumps(result, ensure_ascii=False)
    finally:
        store.close()
