import json
import unittest
from typing import Any
from unittest.mock import patch

import httpx

from steward.config import Config
from steward.providers.base import ProviderError
from steward.providers.endpoints import normalize_base_url
from steward.providers.openai_compat import StreamAccumulator, stream_chat


def chunk(**delta: Any) -> dict[str, Any]:
    return {"choices": [{"delta": delta}]}


class TestStreamAccumulator(unittest.TestCase):
    def test_text_chunks_accumulate(self) -> None:
        acc = StreamAccumulator()
        acc.feed(chunk(content="Hel"))
        acc.feed(chunk(content="lo"))
        result = acc.result()
        self.assertEqual(result.text, "Hello")
        self.assertEqual(result.tool_calls, [])

    def test_reasoning_is_kept_separate_from_text(self) -> None:
        acc = StreamAccumulator()
        acc.feed(chunk(reasoning_content="think "))
        acc.feed(chunk(reasoning_content="hard", content="answer"))
        result = acc.result()
        self.assertEqual(result.reasoning, "think hard")
        self.assertEqual(result.text, "answer")

    def test_tool_call_arguments_split_across_chunks(self) -> None:
        acc = StreamAccumulator()
        acc.feed({"choices": [{"delta": {"tool_calls": [{
            "index": 0,
            "id": "call_1",
            "function": {"name": "read_file", "arguments": '{"pa'},
        }]}}]})
        acc.feed({"choices": [{"delta": {"tool_calls": [{
            "index": 0,
            "function": {"arguments": 'th": "notes.txt"}'},
        }]}}]})
        result = acc.result()
        self.assertEqual(len(result.tool_calls), 1)
        call = result.tool_calls[0]
        self.assertEqual(call["id"], "call_1")
        self.assertEqual(call["name"], "read_file")
        self.assertEqual(json.loads(call["arguments"]), {"path": "notes.txt"})

    def test_parallel_tool_calls_are_ordered_by_index(self) -> None:
        acc = StreamAccumulator()
        for index, name in ((1, "b"), (0, "a")):
            acc.feed({"choices": [{"delta": {"tool_calls": [{
                "index": index,
                "id": f"call_{name}",
                "function": {"name": name, "arguments": "{}"},
            }]}}]})
        self.assertEqual([c["name"] for c in acc.result().tool_calls], ["a", "b"])

    def test_usage_chunk_without_choices(self) -> None:
        acc = StreamAccumulator()
        acc.feed({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3}})
        self.assertEqual(acc.result().usage["prompt_tokens"], 10)

    def test_stream_error_is_not_silently_accepted(self) -> None:
        with self.assertRaisesRegex(ProviderError, "model unavailable"):
            StreamAccumulator().feed({"error": {"message": "model unavailable"}})


class TestCompatibleEndpoints(unittest.TestCase):
    def test_preserves_gateway_prefix_and_accepts_full_urls(self) -> None:
        for suffix in ("", "/", "/chat/completions", "/chat/completions/", "/models"):
            self.assertEqual(
                normalize_base_url(" https://gateway.test/custom/v1" + suffix + " "),
                "https://gateway.test/custom/v1",
            )
        self.assertEqual(normalize_base_url("http://localhost:11434/v1"), "http://localhost:11434/v1")
        self.assertEqual(normalize_base_url("https://gateway.test"), "https://gateway.test")

    def test_rejects_invalid_base_urls(self) -> None:
        for value in ("", "ftp://example.test", "https://", "https://example.test/v1?key=x", "https://example.test/#x"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_base_url(value)


class TestCompatibleHttp(unittest.IsolatedAsyncioTestCase):
    async def test_custom_gateway_receives_chat_tools_and_bearer_key(self) -> None:
        requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(
                ': keepalive\n\ndata: {"choices":[{"delta":{"content":"hello"}}]}\n\n'
                'data: {"choices":[],"usage":{"completion_tokens":1}}\n\ndata: [DONE]\n\n'
            ))

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        config = Config(base_url="https://gateway.test/prefix/v1/chat/completions", api_key="test-key", model="custom-model")
        tools: list[dict[str, Any]] = [{"type": "function", "function": {"name": "list_dir"}}]
        deltas: list[str] = []
        with patch("steward.providers.openai_compat.httpx.AsyncClient", return_value=client):
            result = await stream_chat(config, [{"role": "user", "content": "hi"}], tools, on_text=deltas.append)
        self.assertEqual(str(requests[0].url), "https://gateway.test/prefix/v1/chat/completions")
        self.assertEqual(requests[0].headers["authorization"], "Bearer test-key")
        payload = json.loads(requests[0].content)
        self.assertEqual(payload["model"], "custom-model")
        self.assertEqual(payload["tools"], tools)
        self.assertTrue(payload["stream"])
        self.assertNotIn("stream_options", payload)
        self.assertEqual(result.text, "hello")
        self.assertEqual(deltas, ["hello"])
        self.assertEqual(result.usage["completion_tokens"], 1)

    async def test_gateway_json_completion_includes_tools_and_callbacks(self) -> None:
        def handle(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "hello", "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "list_dir", "arguments": "{}"},
                }]}}], "usage": {"completion_tokens": 2},
            })

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        deltas: list[str] = []
        with patch("steward.providers.openai_compat.httpx.AsyncClient", return_value=client):
            result = await stream_chat(Config(api_key="test-key"), [], [], on_text=deltas.append)
        self.assertEqual(result.text, "hello")
        self.assertEqual(deltas, ["hello"])
        self.assertEqual(result.tool_calls[0]["name"], "list_dir")
        self.assertEqual(result.usage["completion_tokens"], 2)

    async def test_gateway_error_returned_with_http_200_is_reported(self) -> None:
        for content_type, body in (
            ("application/json", '{"error":{"message":"bad model"}}'),
            ("text/event-stream", 'data: {"error":{"message":"bad model"}}\n\n'),
        ):
            def handle(_request: httpx.Request, content_type: str = content_type, body: str = body) -> httpx.Response:
                return httpx.Response(200, headers={"content-type": content_type}, text=body)

            client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
            with patch("steward.providers.openai_compat.httpx.AsyncClient", return_value=client):
                with self.assertRaisesRegex(ProviderError, "bad model"):
                    await stream_chat(Config(api_key="test-key"), [], [])


if __name__ == "__main__":
    unittest.main()
