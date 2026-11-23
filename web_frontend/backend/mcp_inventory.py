"""Read-only inventory of the MCP server used by Agent B."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from agent_c.compat.platform_utils import mcp_stdio_parameters
from web_frontend.backend.agent_backends import (
    agent_b_backend,
    massomics_b_root,
    massomics_root,
)
from web_frontend.backend.constants import ALLOWED_TOOL_NAMES
from web_frontend.backend.mcp_presentation import tool_presentation


_PROBE_TIMEOUT_SECONDS = 20


class InventoryProbeError(Exception):
    def __init__(self, connected: bool):
        self.connected = connected
        super().__init__("MCP 工具发现失败" if connected else "MCP 连接失败")


def _server_parameters() -> tuple[StdioServerParameters, str, str]:
    backend = agent_b_backend()
    if backend == "local":
        params = mcp_stdio_parameters(agent_label="web-mcp-inventory")
        return StdioServerParameters(**params), "local", "MOA_tools"

    b_root = massomics_b_root()
    required = (
        "src/executor.py",
        "src/massomics_adapter.py",
        "src/mcp_server/server.py",
        "src/tool_catalog.json",
    )
    if not all((b_root / item).is_file() for item in required):
        raise RuntimeError("Agent B 工作区不可用")

    a_root = massomics_root()
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(b_root), str(a_root), env.get("PYTHONPATH", "")) if part
    )
    env["MASSOMICS_B_ROOT"] = str(b_root)
    env["WEB_MASSOMICS_B_ROOT"] = str(b_root)
    env["WEB_MASSOMICS_ROOT"] = str(a_root)
    py_bin = str(Path(sys.executable).resolve().parent)
    env["PATH"] = py_bin + os.pathsep + env.get("PATH", "")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "src.mcp_server.server"],
        env=env,
        cwd=str(b_root),
    )
    return params, "massomics", "MOA_tools"


def _agent_b_tool_names(backend: str) -> set[str]:
    if backend == "local":
        return set(ALLOWED_TOOL_NAMES)

    catalog_path = massomics_b_root() / "src" / "tool_catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict) or not isinstance(catalog.get("tools"), list):
        raise RuntimeError("Agent B 工具目录结构无效")
    return {
        str(tool_name)
        for entry in catalog["tools"]
        if isinstance(entry, dict) and entry.get("support_status") == "supported"
        for tool_name in entry.get("mcp_tools") or []
        if str(tool_name).strip()
    }


async def _read_tools(params: StdioServerParameters) -> list[Any]:
    found: list[Any] = []
    connected = False
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                connected = True
                cursor = None
                seen_cursors: set[str] = set()
                seen_names: set[str] = set()
                while True:
                    page = await session.list_tools(cursor=cursor)
                    for tool in page.tools:
                        if not tool.name or tool.name in seen_names:
                            raise ValueError("Invalid or duplicate tool name")
                        seen_names.add(tool.name)
                        found.append(tool)
                    cursor = page.nextCursor
                    if not cursor:
                        break
                    if cursor in seen_cursors:
                        raise ValueError("Repeated tool cursor")
                    seen_cursors.add(cursor)
    except Exception as exc:
        raise InventoryProbeError(connected) from exc
    return found


async def get_mcp_inventory() -> dict[str, Any]:
    observed_at = datetime.now(timezone.utc).isoformat()
    backend = agent_b_backend()
    server: dict[str, Any] = {
        "id": f"agent-b-{backend}",
        "name": "MOA_tools",
        "backend": backend,
        "connection": "unknown",
        "discovery": "unknown",
        "observed_at": observed_at,
        "connection_scope": "本次只读探测；探测结束后 MCP 子进程已关闭",
        "tool_count": None,
    }
    try:
        params, resolved_backend, server_name = _server_parameters()
        tools = await asyncio.wait_for(_read_tools(params), timeout=_PROBE_TIMEOUT_SECONDS)
    except Exception as exc:
        server["connection"] = "connected" if isinstance(exc, InventoryProbeError) and exc.connected else "failed"
        server["discovery"] = "failed"
        server["error"] = "连接或读取 MCP 工具列表失败"
        return {"servers": [server], "total": None, "observed_at": observed_at}

    server.update(
        name=server_name,
        backend=resolved_backend,
        connection="connected",
        discovery="complete",
        tool_count=len(tools),
    )
    try:
        allowed_names = _agent_b_tool_names(resolved_backend)
    except Exception:
        allowed_names = None
        server["agent_registry"] = "unknown"
        server["agent_registry_error"] = "无法读取 Agent B 工具范围"
    else:
        server["agent_registry"] = "available"

    normalized = []
    catalog_root = massomics_b_root() if resolved_backend == "massomics" else Path(__file__).resolve().parents[2]
    try:
        catalog = json.loads((catalog_root / "src/tool_catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        catalog = {}
    for tool in tools:
        name = str(getattr(tool, "name", "") or "")
        discovered = bool(name)
        allowed = name in allowed_names if allowed_names is not None else None
        if not discovered or allowed is False:
            callability = "blocked"
            callability_reason = "该工具未包含在 Web Agent B MCP 白名单中"
        elif allowed is None:
            callability = "unknown"
            callability_reason = "Agent B 工具范围读取失败，无法判断当前是否可调用"
        else:
            callability = "eligible"
            callability_reason = "Server 已发现该工具且 Agent B 工具范围允许；实际执行结果仍需以任务调用为准"
        loaded = "not_loaded" if allowed is False else "unknown"
        normalized.append(
            {
                "name": name,
                "description": str(getattr(tool, "description", "") or ""),
                "input_schema": getattr(tool, "inputSchema", {}) or {},
                "presentation": tool_presentation(
                    name, str(getattr(tool, "description", "") or ""),
                    getattr(tool, "inputSchema", {}) or {}, catalog,
                ),
                "discovered_registered": discovered,
                "agent_b_allowed": allowed,
                "agent_b_loaded": loaded,
                "agent_b_loaded_reason": (
                    "该工具不在 Agent B 工具范围内"
                    if loaded == "not_loaded"
                    else "系统未记录活动 Agent 实例的实时工具装载状态"
                ),
                "callability": callability,
                "callability_reason": callability_reason,
            }
        )
    from web_frontend.backend.mcp_capabilities import remember_inventory

    discovered_server = {**server, "tools": normalized}
    return {
        "snapshot_id": remember_inventory(params, discovered_server),
        "servers": [discovered_server],
        "total": len(normalized),
        "observed_at": observed_at,
    }
