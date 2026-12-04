"""Shared task validation for HTTP and model tools."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from steward.scheduler.cron import next_run, parse_cron
from steward.scheduler.store import TaskStore


def create_task(store: TaskStore, name: str, cron: str, prompt: str) -> dict[str, Any]:
    name, cron, prompt = name.strip(), cron.strip(), prompt.strip()
    if not name or not prompt:
        raise ValueError("task name and prompt must not be empty")
    next_dt = next_run(parse_cron(cron), datetime.now())
    return store.create(name, cron, prompt, next_run_at=next_dt.strftime("%Y-%m-%d %H:%M:%S"))


def update_task(store: TaskStore, task_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
    task = store.get(task_id)
    if task is None:
        return None
    clean = dict(updates)
    for field in ("name", "cron", "prompt"):
        if field in clean:
            value = clean[field]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"task {field} must not be empty")
            clean[field] = value.strip()
    if "cron" in clean or clean.get("enabled"):
        next_dt = next_run(parse_cron(clean.get("cron", task["cron"])), datetime.now())
        clean["next_run_at"] = next_dt.strftime("%Y-%m-%d %H:%M:%S")
    if "enabled" in clean:
        if not isinstance(clean["enabled"], bool):
            raise ValueError("enabled must be a boolean")
        clean["enabled"] = int(clean["enabled"])
    return store.update(task_id, clean)
