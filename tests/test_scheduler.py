from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from steward.cli import main
from steward.config import Config
from steward.providers.base import ProviderError, ProviderResult, TextCallback
from steward.scheduler.cron import next_run, parse_cron
from steward.scheduler.engine import SchedulerEngine
from steward.scheduler.store import TaskStore
from steward.session.store import SessionStore
from steward.web.service import WebService


class TestCron(unittest.TestCase):
    def test_steps_ranges_lists_and_strictly_future_time(self) -> None:
        cron = parse_cron("*/15 9-17 * * 1,3,5")
        self.assertEqual(next_run(cron, datetime(2026, 12, 2, 9, 0)), datetime(2026, 12, 2, 9, 15))
        self.assertEqual(next_run(cron, datetime(2026, 12, 2, 17, 59)), datetime(2026, 12, 4, 9, 0))

    def test_restricted_calendar_fields_use_or(self) -> None:
        cron = parse_cron("0 9 1 * 1")
        self.assertTrue(cron.matches(datetime(2026, 12, 1, 9)))
        self.assertTrue(cron.matches(datetime(2026, 12, 7, 9)))
        self.assertFalse(cron.matches(datetime(2026, 12, 2, 9)))

    def test_sunday_alias(self) -> None:
        for weekday in ("0", "7", "0-7"):
            self.assertTrue(parse_cron(f"0 9 * * {weekday}").matches(datetime(2026, 12, 6, 9)))

    def test_invalid_expressions_are_rejected(self) -> None:
        for expr in ("* * * *", "0, 9 * * *", "0 9 * * ,1", "*/0 * * * *",
                     "0-99/2 * * * *", "-1/2 * * * *", "9-1/2 * * * *", "60 * * * *"):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                parse_cron(expr)

    def test_leap_day_across_non_leap_century(self) -> None:
        self.assertEqual(
            next_run(parse_cron("0 0 29 2 *"), datetime(2096, 3, 1)),
            datetime(2104, 2, 29),
        )

    def test_impossible_date_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            next_run(parse_cron("0 0 31 2 *"), datetime(2026, 12, 1))


class ScriptedProvider:
    def __init__(self) -> None:
        self.results: list[ProviderResult] = [ProviderResult(text="done")]
        self.configs: list[Config] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.error = False

    async def __call__(
        self, config: Config, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
        *, session_id: str = "", on_text: TextCallback = None, on_reasoning: TextCallback = None,
    ) -> ProviderResult:
        self.configs.append(config)
        await self.gate.wait()
        if self.error:
            raise ProviderError("provider unavailable")
        return self.results.pop(0)


class TestScheduler(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.config = Config(workspace=root / "workspace", data_dir=root / "data", max_steps=2).prepare()
        self.store = TaskStore(self.config.db_path)
        self.sessions = SessionStore(self.config.db_path)
        self.addCleanup(self.store.close)
        self.addCleanup(self.sessions.close)
        self.provider = ScriptedProvider()
        self.events: list[dict[str, Any]] = []
        self.engine = SchedulerEngine(
            self.config, self.store, self.sessions, provider=self.provider, on_event=self.events.append,
        )
        self.addAsyncCleanup(self.engine.stop)
        self.task = self.store.create("summary", "* * * * *", "summarize", "2000-01-01 00:00:00")

    async def test_execution_is_persisted_and_settings_are_preserved(self) -> None:
        session = self.engine.run_now(self.task["id"])
        self.assertEqual(self.engine.running_tasks(), [self.task["id"]])
        await self.engine.stop()
        self.assertEqual(self.engine.running_tasks(), [])
        self.assertEqual(self.sessions.messages(session)[-1]["content"], "done")
        self.assertEqual(self.provider.configs[0], self.config)
        self.assertIsNot(self.provider.configs[0], self.config)
        self.assertTrue(self.events[-1]["ok"])

    async def test_manual_execution_cannot_overlap(self) -> None:
        self.provider.gate.clear()
        self.engine.run_now(self.task["id"])
        with self.assertRaisesRegex(ValueError, "already running"):
            self.engine.run_now(self.task["id"])
        self.provider.gate.set()
        await self.engine.stop()
        self.assertEqual(len(self.provider.configs), 1)

    async def test_automatic_scan_starts_due_task(self) -> None:
        await self.engine._tick()  # pyright: ignore[reportPrivateUsage] - scheduler scan seam
        self.assertEqual(self.engine.running_tasks(), [self.task["id"]])
        await self.engine.stop()
        self.assertEqual(self.events[-1]["type"], "task_complete")

    async def test_overlapping_cron_occurrence_is_skipped(self) -> None:
        self.provider.gate.clear()
        self.engine.run_now(self.task["id"])
        self.store.update(self.task["id"], {"next_run_at": "2000-01-01 00:00:00"})
        await self.engine._tick()  # pyright: ignore[reportPrivateUsage] - scheduler scan seam
        updated = self.store.get(self.task["id"])
        assert updated is not None
        self.assertGreater(updated["next_run_at"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.provider.gate.set()
        await self.engine.stop()
        self.assertEqual(len(self.provider.configs), 1)

    async def test_failure_advances_schedule(self) -> None:
        self.provider.error = True
        self.engine.run_now(self.task["id"])
        with self.assertLogs("steward.scheduler.engine", level="ERROR"):
            await self.engine.stop()
        updated = self.store.get(self.task["id"])
        assert updated is not None
        self.assertGreater(updated["next_run_at"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.assertEqual(self.events[-1]["type"], "task_error")

    async def test_unattended_writes_require_configured_permission(self) -> None:
        for permission in ("read-only", "workspace-write"):
            with self.subTest(permission=permission):
                self.config.permission = permission
                self.provider.results = [ProviderResult(tool_calls=[{
                    "id": "write", "name": "write_file",
                    "arguments": json.dumps({"path": "blocked.txt", "content": "blocked"}),
                }]), ProviderResult(text="done")]
                session = self.engine.run_now(self.task["id"])
                # Let the execution finish without stopping the reusable engine.
                while self.engine.running_tasks():
                    await asyncio.sleep(0)
                self.assertFalse((self.config.workspace / "blocked.txt").exists())
                self.assertTrue(self.sessions.messages(session)[2]["content"].startswith("ERROR:"))

    async def test_step_budget_is_reported_as_unsuccessful(self) -> None:
        self.config.max_steps = 1
        self.provider.results = [ProviderResult(tool_calls=[{
            "id": "list", "name": "list_dir", "arguments": "{}",
        }])]
        self.engine.run_now(self.task["id"])
        await self.engine.stop()
        self.assertFalse(self.events[-1]["ok"])

    async def test_store_survives_reopening(self) -> None:
        other = TaskStore(self.config.db_path)
        try:
            self.assertEqual(other.get(self.task["id"]), self.task)
            self.assertEqual(len(other.due_tasks("2026-12-01 00:00:00")), 1)
            other.update(self.task["id"], {"enabled": 0})
            self.assertEqual(self.store.due_tasks("2026-12-01 00:00:00"), [])
            self.assertTrue(other.delete(self.task["id"]))
            self.assertIsNone(self.store.get(self.task["id"]))
        finally:
            other.close()


class TestScheduledTaskService(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        config = Config(workspace=root / "workspace", data_dir=root / "data").prepare()
        self.service = WebService(config, provider=ScriptedProvider())
        self.addAsyncCleanup(self.service.close)

    async def test_blank_fields_cannot_be_created_or_saved(self) -> None:
        for name, prompt in ((" ", "prompt"), ("name", " ")):
            with self.assertRaises(ValueError):
                self.service.create_scheduled_task(name, "* * * * *", prompt)
        task = self.service.create_scheduled_task("name", "* * * * *", "prompt")
        for field in ("name", "cron", "prompt"):
            with self.assertRaises(ValueError):
                self.service.update_scheduled_task(task["id"], {field: " "})

    async def test_schedule_changes_and_reenable_use_current_time(self) -> None:
        task = self.service.create_scheduled_task("name", "* * * * *", "prompt")
        self.service.task_store.set_last_run(task["id"], "2000-01-01 00:00:00", "2000-01-02 00:00:00")
        for updates in ({"cron": "0 9 * * *"}, {"enabled": True}):
            updated = self.service.update_scheduled_task(task["id"], updates)
            assert updated is not None
            self.assertGreater(datetime.strptime(updated["next_run_at"], "%Y-%m-%d %H:%M:%S"), datetime.now())

    async def test_manual_trigger_returns_before_provider_finishes(self) -> None:
        task = self.service.create_scheduled_task("name", "* * * * *", "prompt")
        result = await self.service.run_scheduled_task_now(task["id"])
        self.assertTrue(result["ok"])
        self.assertEqual(self.service.scheduled_tasks()["running"], [task["id"]])
        with self.assertRaises(ValueError):
            await self.service.run_scheduled_task_now(task["id"])


class TestWebCommand(unittest.TestCase):
    def test_web_command_dispatches_to_server(self) -> None:
        with patch("steward.cli.load", return_value=Config()), patch("steward.cli._cmd_web", return_value=0) as serve:
            self.assertEqual(main(["web", "--no-open", "--port", "9000"]), 0)
            serve.assert_called_once()
