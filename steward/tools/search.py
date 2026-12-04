"""Bounded filename and literal text search inside the workspace."""

from __future__ import annotations

import fnmatch
import os
import time
from pathlib import Path

from steward.tools.base import ToolContext, tool
from steward.tools.fs import relative_path, resolve_path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}
MAX_FILE_BYTES = 1_000_000
MAX_SCAN_BYTES = 20_000_000


@tool(
    "search_files",
    "Search workspace filenames or literal text content. Returns relative paths and line numbers. "
    "Skips binary files, symlinks and dependency directories. Searches are bounded; narrow path/glob if truncated.",
    {
        "type": "object",
        "properties": {
            "query": {"type": "string", "minLength": 1},
            "path": {"type": "string", "default": "."},
            "mode": {"type": "string", "enum": ["content", "name"], "default": "content"},
            "glob": {"type": "string", "default": "*"},
            "case_sensitive": {"type": "boolean", "default": False},
            "include_hidden": {"type": "boolean", "default": False},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
)
def search_files(
    ctx: ToolContext,
    query: str,
    path: str = ".",
    mode: str = "content",
    glob: str = "*",
    case_sensitive: bool = False,
    include_hidden: bool = False,
    limit: int = 50,
) -> str:
    if not query or mode not in ("content", "name"):
        raise ValueError("query must not be empty; mode must be content or name")
    root = resolve_path(ctx, path, write=False)
    if not root.is_dir():
        raise ValueError("path must be a directory")
    needle = query if case_sensitive else query.casefold()
    limit = max(1, min(limit, 200))
    results: list[str] = []
    scanned = total_bytes = skipped = 0
    started = time.monotonic()
    limited = False
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in SKIP_DIRS
            and (include_hidden or not d.startswith("."))
            and not (parent / d).is_symlink()
        )
        for filename in sorted(files):
            scanned += 1
            if scanned > 5000 or total_bytes >= MAX_SCAN_BYTES or time.monotonic() - started > 5:
                limited = True
                break
            if not include_hidden and filename.startswith("."):
                continue
            candidate = parent / filename
            if candidate.is_symlink():
                continue
            relative = relative_path(ctx, candidate)
            if not (fnmatch.fnmatchcase(filename, glob) or fnmatch.fnmatchcase(relative, glob)):
                continue
            if mode == "name":
                haystack = relative if case_sensitive else relative.casefold()
                if needle in haystack:
                    results.append(relative)
            else:
                try:
                    target = resolve_path(ctx, relative, write=False)
                    with target.open("rb") as handle:
                        raw = handle.read(MAX_FILE_BYTES + 1)
                    total_bytes += len(raw)
                    if len(raw) > MAX_FILE_BYTES or b"\x00" in raw:
                        skipped += 1
                        continue
                    text = raw.decode("utf-8")
                except (OSError, UnicodeError):
                    skipped += 1
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    if needle in (line if case_sensitive else line.casefold()):
                        results.append(f"{relative}:{number}: {line[:500]}")
                        if len(results) >= limit:
                            break
            if len(results) >= limit:
                limited = True
                break
        if limited:
            break
    body = "\n".join(results) or "(no matches)"
    if limited:
        body += "\n[Search limit reached; narrow the query, path or glob.]"
    if skipped:
        body += f"\n[Skipped {skipped} binary, oversized or unreadable files.]"
    return body
