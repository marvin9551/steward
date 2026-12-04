from __future__ import annotations

import json
import socket
import tempfile
import unittest
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, patch

import httpx

from steward.config import Config, apply_stored, persist_stored
from steward.core.runner import Runner
from steward.policy.permissions import ALLOW, ASK, DENY, decide
from steward.providers.base import ProviderResult
from steward.scheduler.store import TaskStore
from steward.session.store import SessionStore
from steward.tools import execute, schemas
from steward.tools.base import ToolContext
from steward.tools.settings import tool_settings, validate_settings
from tests.test_runner import FakeProvider, tool_call


class BuiltinToolCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = Config(workspace=self.root / "workspace", data_dir=self.root / "data").prepare()
        self.ctx = ToolContext(workspace=self.config.workspace, config=self.config)
        self.store = SessionStore(self.config.db_path)
        self.addCleanup(self.store.close)

    def file(self, name: str, content: str) -> Path:
        path = self.config.workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path


class TestWorkspaceSearch(BuiltinToolCase):
    async def test_content_name_glob_and_case(self) -> None:
        self.file("notes/README.md", "first\nHello 世界\nlast")
        self.file("notes/other.txt", "hello")
        result = await execute("search_files", {"query": "HELLO", "glob": "*.md"}, self.ctx)
        self.assertIn("notes/README.md:2: Hello 世界", result)
        self.assertNotIn("other.txt", result)
        result = await execute("search_files", {"query": "readme", "mode": "name"}, self.ctx)
        self.assertEqual(result, "notes/README.md")
        result = await execute("search_files", {"query": "HELLO", "case_sensitive": True}, self.ctx)
        self.assertIn("no matches", result)

    async def test_escape_symlink_binary_dependencies_and_hidden(self) -> None:
        outside = self.root / "private.txt"
        outside.write_text("secret-needle")
        (self.config.workspace / "link.txt").symlink_to(outside)
        self.file(".env", "secret-needle")
        self.file("node_modules/pkg/index.js", "secret-needle")
        self.file("binary", "secret-needle\x00")
        result = await execute("search_files", {"query": "secret-needle"}, self.ctx)
        self.assertIn("no matches", result)
        result = await execute("search_files", {"query": "secret-needle", "path": ".."}, self.ctx)
        self.assertIn("outside the workspace", result)

    async def test_limits_and_invalid_arguments(self) -> None:
        self.file("large.txt", "needle\n" * 30)
        result = await execute("search_files", {"query": "needle", "limit": 2}, self.ctx)
        self.assertIn("limit reached", result)
        self.assertNotIn("large.txt:3:", result)
        for args in (
            {"query": "x", "limit": True},
            {"query": "x", "include_hidden": "false"},
            {"query": ""},
            {"query": "x", "mode": "shell"},
        ):
            self.assertTrue((await execute("search_files", args, self.ctx)).startswith("ERROR:"))


class TestPublicWebTools(BuiltinToolCase):
    async def test_html_extraction_keeps_text_and_source(self) -> None:
        body = b"<html><title>Example</title><script>leak()</script><style>bad{}</style><p>Hello &amp; world</p><p>Next</p></html>"
        with patch(
            "steward.tools.web._download",
            new=AsyncMock(return_value=("https://example.com/final", "text/html", body, "utf-8")),
        ):
            result = await execute("fetch_url", {"url": "https://example.com"}, self.ctx)
        self.assertIn("Source: https://example.com/final", result)
        self.assertIn("Hello & world", result)
        self.assertIn("Next", result)
        self.assertNotIn("leak()", result)
        self.assertNotIn("bad{}", result)

    async def test_non_http_and_private_addresses_are_refused(self) -> None:
        for url in ("file:///etc/passwd", "ftp://example.com", "http://user:pass@example.com"):
            self.assertTrue((await execute("fetch_url", {"url": url}, self.ctx)).startswith("ERROR:"))
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"):
            with patch(
                "steward.tools.web.socket.getaddrinfo",
                return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 80))],
            ):
                result = await execute("fetch_url", {"url": "http://internal.test"}, self.ctx)
            self.assertIn("only public", result)

    async def test_pins_dns_and_preserves_host_and_tls_name(self) -> None:
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, text="public content")

        client_type = httpx.AsyncClient

        def client(**kwargs: Any) -> httpx.AsyncClient:
            return client_type(transport=httpx.MockTransport(respond), **kwargs)

        with (
            patch("steward.tools.web._public_address", new=AsyncMock(return_value="93.184.216.34")),
            patch("steward.tools.web.httpx.AsyncClient", side_effect=client),
        ):
            result = await execute("fetch_url", {"url": "https://example.com/path?q=1"}, self.ctx)
        self.assertIn("public content", result)
        self.assertEqual(requests[0].url.host, "93.184.216.34")
        self.assertEqual(requests[0].headers["host"], "example.com")
        self.assertEqual(requests[0].extensions["sni_hostname"], "example.com")

    async def test_redirect_to_private_address_is_refused(self) -> None:
        client_type = httpx.AsyncClient

        def respond(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secrets"})

        def client(**kwargs: Any) -> httpx.AsyncClient:
            return client_type(transport=httpx.MockTransport(respond), **kwargs)

        def dns(host: str, port: int, *, type: int) -> list[tuple[int, int, int, str, tuple[str, int]]]:
            return [
                (socket.AF_INET, type, 6, "", ("127.0.0.1" if host == "127.0.0.1" else "93.184.216.34", port))
            ]

        with (
            patch("steward.tools.web.socket.getaddrinfo", side_effect=dns),
            patch("steward.tools.web.httpx.AsyncClient", side_effect=client),
        ):
            result = await execute("fetch_url", {"url": "https://example.com"}, self.ctx)
        self.assertIn("only public", result)

    async def test_rejects_binary_large_and_http_error_responses(self) -> None:
        client_type = httpx.AsyncClient
        for response in (
            httpx.Response(200, content=b"data", headers={"content-type": "image/png"}),
            httpx.Response(200, text="x" * 2_000_001),
            httpx.Response(503, text="unavailable"),
        ):

            def respond(request: httpx.Request, response: httpx.Response = response) -> httpx.Response:
                return response

            def client(respond: Any = respond, **kwargs: Any) -> httpx.AsyncClient:
                return client_type(transport=httpx.MockTransport(respond), **kwargs)

            with (
                patch("steward.tools.web._public_address", new=AsyncMock(return_value="93.184.216.34")),
                patch("steward.tools.web.httpx.AsyncClient", side_effect=client),
            ):
                result = await execute("fetch_url", {"url": "https://example.com"}, self.ctx)
            self.assertTrue(result.startswith("ERROR:"), result[:100])

    async def test_search_requires_key_and_returns_sources_without_key(self) -> None:
        result = await execute("web_search", {"query": "test"}, self.ctx)
        self.assertIn("not configured", result)
        self.config.search_api_key = "search-secret"
        body = json.dumps(
            {
                "web": {
                    "results": [
                        {"title": "Result", "url": "https://example.com", "description": "Some <b>facts</b>"}
                    ]
                }
            }
        ).encode()
        download = AsyncMock(return_value=("https://api.search.brave.com", "application/json", body, "utf-8"))
        with patch("steward.tools.web._download", new=download):
            result = await execute("web_search", {"query": "test", "count": 3}, self.ctx)
        self.assertIn("https://example.com", result)
        self.assertIn("Some facts", result)
        self.assertNotIn("search-secret", result)
        self.assertEqual(download.call_args.args[1]["X-Subscription-Token"], "search-secret")


class TestToolPolicies(BuiltinToolCase):
    async def test_disabled_tool_not_advertised_and_cannot_execute(self) -> None:
        self.config.tool_policies = {"write_file": "disabled"}
        names = [row["function"]["name"] for row in schemas(self.config)]
        self.assertNotIn("write_file", names)
        self.assertNotIn("web_search", names)
        provider = FakeProvider(
            [tool_call("write_file", {"path": "blocked", "content": "x"}), ProviderResult(text="done")]
        )
        await Runner(self.config, self.store, provider=provider).run_turn("s", "write")
        self.assertFalse((self.config.workspace / "blocked").exists())
        self.assertIn("disabled", str(self.store.messages("s")))

    async def test_explicit_confirmation_overrides_auto_approve_and_rechecks_disable(self) -> None:
        self.config.permission = "full"
        self.config.auto_approve = True
        self.config.tool_policies = {"write_file": "ask"}
        calls: list[str] = []

        async def approve(name: str, args: dict[str, Any]) -> bool:
            calls.append(name)
            self.config.tool_policies[name] = "disabled"
            return True

        provider = FakeProvider(
            [tool_call("write_file", {"path": "blocked", "content": "x"}), ProviderResult(text="done")]
        )
        await Runner(self.config, self.store, provider=provider, approver=approve).run_turn("s", "write")
        self.assertEqual(calls, ["write_file"])
        self.assertFalse((self.config.workspace / "blocked").exists())

    async def test_settings_roundtrip_and_key_redaction(self) -> None:
        updates = validate_settings(
            {"fetch_url": "disabled", "read_file": "ask"}, "search-secret", self.config
        )
        persist_stored(self.config, self.store, updates)
        fresh = Config()
        apply_stored(fresh, self.store)
        self.assertEqual(fresh.tool_policies["fetch_url"], "disabled")
        self.assertEqual(fresh.search_api_key, "search-secret")
        self.assertNotIn("search-secret", json.dumps(tool_settings(fresh)))
        for policies in ({"missing": "default"}, {"read_file": "allow-everything"}):
            with self.assertRaises(ValueError):
                validate_settings(policies, None, self.config)


class TestTaskTool(BuiltinToolCase):
    async def test_crud_uses_existing_database_and_validates_cron(self) -> None:
        result = await execute(
            "scheduled_tasks",
            {"action": "create", "name": "Daily", "cron": "0 9 * * *", "prompt": "Summarize logs"},
            self.ctx,
        )
        task = cast(dict[str, Any], json.loads(result))
        task_id = str(task["id"])
        tasks = TaskStore(self.config.db_path)
        self.addCleanup(tasks.close)
        self.assertEqual(tasks.get(task_id)["name"], "Daily")  # type: ignore[index]
        await execute("scheduled_tasks", {"action": "update", "task_id": task_id, "enabled": False}, self.ctx)
        self.assertIn('"enabled": false', await execute("scheduled_tasks", {}, self.ctx))
        result = await execute(
            "scheduled_tasks", {"action": "create", "name": "Bad", "cron": "bad", "prompt": "x"}, self.ctx
        )
        self.assertTrue(result.startswith("ERROR:"))
        await execute("scheduled_tasks", {"action": "delete", "task_id": task_id}, self.ctx)
        self.assertIsNone(tasks.get(task_id))

    async def test_permission_depends_on_task_action(self) -> None:
        self.assertEqual(decide("read-only", "scheduled_tasks", {"action": "list"}), ALLOW)
        self.assertEqual(decide("workspace-write", "scheduled_tasks", {"action": "create"}), ASK)
        for action in ("create", "update", "delete", "run"):
            self.assertEqual(decide("read-only", "scheduled_tasks", {"action": action}), DENY)
        self.config.permission = "read-only"
        self.config.auto_approve = True
        provider = FakeProvider(
            [
                tool_call(
                    "scheduled_tasks",
                    {"action": "create", "name": "Denied", "cron": "* * * * *", "prompt": "x"},
                ),
                ProviderResult(text="done"),
            ]
        )
        await Runner(self.config, self.store, provider=provider).run_turn("s", "create")
        self.assertIn("denied", str(self.store.messages("s")))
        self.assertEqual(json.loads(await execute("scheduled_tasks", {}, self.ctx))["tasks"], [])

    async def test_run_delegates_to_scheduler_and_unattended_requires_approval(self) -> None:
        result = await execute("scheduled_tasks", {"action": "run", "task_id": "task_a"}, self.ctx)
        self.assertIn("interactive", result)
        calls: list[str] = []

        def run(task_id: str) -> str:
            calls.append(task_id)
            return "task-session"

        self.ctx.run_task = run
        result = await execute("scheduled_tasks", {"action": "run", "task_id": "task_a"}, self.ctx)
        self.assertEqual(calls, ["task_a"])
        self.assertIn("task-session", result)
        provider = FakeProvider(
            [
                tool_call(
                    "scheduled_tasks",
                    {"action": "create", "name": "Denied", "cron": "* * * * *", "prompt": "x"},
                ),
                ProviderResult(text="done"),
            ]
        )
        await Runner(self.config, self.store, provider=provider).run_turn("s", "create")
        self.assertIn("no approver", str(self.store.messages("s")))
