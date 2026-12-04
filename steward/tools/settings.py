"""Built-in tool catalog and persisted settings validation."""

from __future__ import annotations

from typing import Any

from steward.config import Config
from steward.tools.base import REGISTRY, available

CATALOG = {
    "list_dir": ("查看目录", "列出工作目录内的文件和文件夹", "文件"),
    "read_file": ("读取文件", "按行读取工作目录内的文本文件", "文件"),
    "search_files": ("搜索文件", "按文件名或文本内容搜索，返回路径和行号", "文件"),
    "write_file": ("写入文件", "创建或覆盖工作目录内的文件", "文件"),
    "edit_file": ("编辑文件", "精确替换文件中的指定内容", "文件"),
    "run_shell": ("执行命令", "在服务器工作目录内执行 Shell 命令", "执行"),
    "fetch_url": ("读取网页", "读取公开网页、文本或 JSON，不执行网页脚本", "联网"),
    "web_search": ("联网搜索", "通过 Brave Search 获取标题、摘要和来源链接", "联网"),
    "scheduled_tasks": ("定时任务", "查询、创建、修改、启停、删除和立即执行任务", "任务"),
}


def tool_settings(config: Config) -> dict[str, Any]:
    return {
        "tools": [
            {
                "name": name,
                "title": title,
                "description": description,
                "category": category,
                "policy": config.tool_policies.get(name, "default"),
                "available": available(name, config),
            }
            for name, (title, description, category) in CATALOG.items()
            if name in REGISTRY
        ],
        "search_api_key_set": bool(config.search_api_key),
        "search_key_locked": "search_api_key" in config.env_overrides,
    }


def validate_settings(policies: dict[str, str], search_api_key: str | None, config: Config) -> dict[str, Any]:
    for name, policy in policies.items():
        if name not in REGISTRY:
            raise ValueError(f"unknown tool: {name}")
        if policy not in ("default", "ask", "disabled"):
            raise ValueError(f"invalid policy for {name}")
    updates: dict[str, Any] = {"tool_policies": {**config.tool_policies, **policies}}
    if search_api_key is not None:
        if "search_api_key" in config.env_overrides:
            raise ValueError("search_api_key is managed by STEWARD_SEARCH_API_KEY")
        updates["search_api_key"] = search_api_key.strip()
    return updates
