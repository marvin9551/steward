"""The asyncio scheduler engine.

Runs as a background task, scanning for due tasks every 30 seconds. Each due
task is executed in its own Runner (bypassing the web single-turn slot) so
scheduled work does not block interactive chat. The engine tracks which tasks
are currently running to enforce the non-overlap rule from the roadmap.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

from steward.config import Config
from steward.core.events import AgentEvent, TextDelta
from steward.core.runner import Runner
from steward.providers.base import Provider
from steward.scheduler.cron import next_run, parse_cron
from steward.scheduler.store import TaskStore
from steward.session.store import SessionStore

logger = logging.getLogger(__name__)

SCAN_INTERVAL = 30.0


class SchedulerEngine:
    """Background scheduler that executes due tasks."""

    def __init__(
        self,
        config: Config,
        store: TaskStore,
        session_store: SessionStore,
        provider: Provider | None = None,
        on_event: Callable[[dict[str, Any]], object] | None = None,
        on_task_complete: Callable[[str, str, bool], Awaitable[None]] | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.session_store = session_store
        self._provider = provider
        self._on_event = on_event
        self._on_task_complete = on_task_complete
        self._task: asyncio.Task[None] | None = None
        self._running: dict[str, asyncio.Task[None]] = {}  # task_id -> asyncio task
        self._sessions: dict[str, str] = {}
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        """Start the background scheduler loop."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="steward-scheduler")
        logger.info("scheduler started")

    async def stop(self) -> None:
        """Stop the scheduler and wait for running tasks to finish."""
        self._stop_event.set()
        if self._task is not None:
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        running = list(self._running.values())
        if running:
            _, pending = await asyncio.wait(running, timeout=5.0)
            for task in pending:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)
        self._running.clear()
        self._sessions.clear()
        logger.info("scheduler stopped")

    async def _loop(self) -> None:
        """Main scheduler loop: scan for due tasks, execute them."""
        while not self._stop_event.is_set():
            try:
                await self._tick()
            except Exception as exc:  # noqa: BLE001
                logger.error("scheduler tick error: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=SCAN_INTERVAL)
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        """One scan: find due tasks and execute them."""
        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        due = self.store.due_tasks(now_str)
        for task in due:
            task_id = task["id"]
            if task_id in self._running and not self._running[task_id].done():
                # Non-overlap: skip if still running
                logger.debug("task %s still running, skipping", task_id)
                next_dt = next_run(parse_cron(task["cron"]), now)
                self.store.update(task_id, {"next_run_at": next_dt.strftime("%Y-%m-%d %H:%M:%S")})
                continue
            self.run_now(task_id)

    def run_now(self, task_id: str) -> str:
        """Reserve an execution slot before yielding, for both manual and cron runs."""
        if self._stop_event.is_set():
            raise ValueError("scheduler is stopping")
        if task_id in self._running:
            raise ValueError("task is already running")
        task = self.store.get(task_id)
        if task is None:
            raise KeyError(task_id)
        now = datetime.now()
        next_dt = next_run(parse_cron(task["cron"]), now)
        # Advance before execution so failures cannot create a retry storm.
        self.store.set_last_run(
            task_id, now.strftime("%Y-%m-%d %H:%M:%S"), next_dt.strftime("%Y-%m-%d %H:%M:%S")
        )
        session_id = SessionStore.new_session_id()
        self._sessions[task_id] = session_id
        self._running[task_id] = asyncio.create_task(
            self._execute_task(task), name=f"steward-exec-{task_id}"
        )
        return session_id

    async def _execute_task(self, task: dict[str, Any]) -> None:
        """Execute one scheduled task."""
        task_id = task["id"]
        task_name = task["name"]
        prompt = task["prompt"]
        try:
            session_id = self._sessions[task_id]
            # Unattended work must preserve permission and budget settings.
            config_copy = replace(self.config)
            runner = Runner(
                config_copy,
                self.session_store,
                on_event=lambda event: self._emit_event(task_id, event),
                provider=self._provider,
            )
            logger.info("executing task %s (%s): %s", task_id, task_name, prompt[:50])
            if self._on_event:
                self._on_event({"type": "task_start", "task_id": task_id, "task_name": task_name, "session_id": session_id, "text": prompt})

            result_text = await runner.run_turn(session_id, prompt)
            success = not result_text.startswith("(stopped")
            logger.info("task %s completed: %s", task_id, "ok" if success else "stopped")
            if self._on_event:
                self._on_event({
                    "type": "task_complete",
                    "task_id": task_id,
                    "task_name": task_name,
                    "session_id": session_id,
                    "text": result_text,
                    "ok": success,
                })
            if self._on_task_complete:
                await self._on_task_complete(task_id, session_id, success)

        except Exception as exc:  # noqa: BLE001
            logger.error("task %s execution error: %s", task_id, exc)
            if self._on_event:
                self._on_event({
                    "type": "task_error",
                    "task_id": task_id,
                    "task_name": task_name,
                    "error": str(exc),
                })
        finally:
            # Clean up from running dict
            self._running.pop(task_id, None)
            self._sessions.pop(task_id, None)

    def _emit_event(self, task_id: str, event: AgentEvent) -> None:
        """Forward runner events to the event sink."""
        if not self._on_event:
            return
        if isinstance(event, TextDelta):
            self._on_event({"type": "task_text", "task_id": task_id, "text": event.text})

    def running_tasks(self) -> list[str]:
        """Return ids of currently running tasks."""
        return [tid for tid, t in self._running.items() if not t.done()]
