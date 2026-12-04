"""Tool contract.

A tool is three things: a name, a JSON schema the model reads, and a function.
Registration is a decorator; execution is one function that enforces timeout,
argument errors and output truncation in a single place.

Why the schema is a dict and not a pydantic model: the model sees the JSON
Schema verbatim, so writing it explicitly keeps the contract visible and avoids
a library that hides which fields are required.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from steward.config import Config

MAX_TOOL_TIMEOUT = 300

F = TypeVar("F", bound=Callable[..., Any])


@dataclass
class ToolContext:
    """Everything a tool needs that the model must not control."""

    workspace: Path
    max_output: int = 20_000
    config: Config | None = None
    run_task: Callable[[str], str] | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., Any]


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict[str, Any]) -> Callable[[F], F]:
    def decorator(fn: F) -> F:
        REGISTRY[name] = Tool(name=name, description=description, parameters=parameters, fn=fn)
        return fn

    return decorator


def schemas(config: Config | None = None) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": item.name,
                "description": item.description,
                "parameters": item.parameters,
            },
        }
        for item in REGISTRY.values()
        if available(item.name, config)
    ]


def available(name: str, config: Config | None) -> bool:
    if name not in REGISTRY:
        return False
    if config is None:
        return True
    return config.tool_policies.get(name) != "disabled" and (name != "web_search" or bool(config.search_api_key))


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    tail = limit - head
    return (
        text[:head]
        + f"\n...[truncated {len(text) - limit} chars]...\n"
        + text[-tail:]
    )


def validate_arguments(item: Tool, args: dict[str, Any]) -> None:
    """Validate the flat primitive arguments used by the built-in tools."""
    properties: dict[str, Any] = item.parameters.get("properties", {})
    required: list[str] = item.parameters.get("required", [])
    for key in required:
        if key not in args:
            raise ValueError(f"missing required argument: {key}")
    types: dict[str, tuple[type, ...]] = {
        "string": (str,), "integer": (int,), "number": (int, float), "boolean": (bool,),
    }
    for key, value in args.items():
        if key not in properties:
            raise ValueError(f"unknown argument: {key}")
        spec: dict[str, Any] = properties[key]
        kind: str = spec.get("type", "")
        if kind in types and (not isinstance(value, types[kind]) or kind in ("integer", "number") and isinstance(value, bool)):
            raise ValueError(f"{key} must be {kind}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"invalid {key}")
        if isinstance(value, str) and len(value) < spec.get("minLength", 0):
            raise ValueError(f"{key} must not be empty")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in spec and value < spec["minimum"] or "maximum" in spec and value > spec["maximum"]:
                raise ValueError(f"{key} is out of range")


async def execute(
    name: str,
    args: dict[str, Any],
    ctx: ToolContext,
    timeout: float = 120,
) -> str:
    """Run one tool call and always return a string for the model.

    Errors become tool results, not exceptions: the model can read "no such
    file" and adapt, while an exception would abort the whole turn.
    """
    item = REGISTRY.get(name)
    if item is None:
        return f"ERROR: unknown tool {name!r}. Available: {', '.join(REGISTRY)}"
    if not available(name, ctx.config):
        return f"ERROR: tool {name} is disabled or not configured"

    timeout = min(float(timeout), MAX_TOOL_TIMEOUT)
    try:
        validate_arguments(item, args)
        if inspect.iscoroutinefunction(item.fn):
            coro = item.fn(ctx, **args)
        else:
            coro = asyncio.to_thread(item.fn, ctx, **args)
        output = await asyncio.wait_for(coro, timeout=timeout)
    except asyncio.TimeoutError:
        return f"ERROR: {name} timed out after {timeout:g}s"
    except TypeError as exc:
        return f"ERROR: bad arguments for {name}: {exc}"
    except Exception as exc:  # noqa: BLE001 - the model gets the message
        return f"ERROR: {type(exc).__name__}: {exc}"

    return truncate(str(output), ctx.max_output)

