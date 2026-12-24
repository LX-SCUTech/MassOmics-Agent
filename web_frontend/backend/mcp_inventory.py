"""Read-only inventory of the MCP server used by Agent B."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from src.platform_utils import mcp_stdio_parameters
from web_frontend.backend.agent_backends import (
    agent_b_backend,
    massomics_b_root,
    massomics_b_available,
)
from web_frontend.backend.mcp_presentation import tool_presentation


_PROBE_TIMEOUT_SECONDS = 90


class InventoryProbeError(Exception):
    def __init__(self, connected: bool):
        self.connected = connected
        super().__init__("MCP 工具发现失败" if connected else "MCP 连接失败")


def _server_parameters() -> tuple[StdioServerParameters, str, str]:
    if not massomics_b_available():
        raise RuntimeError("Agent B 工作区不可用")
    params = mcp_stdio_parameters(agent_label="web-mcp-inventory")
    return StdioServerParameters(**params, cwd=str(massomics_b_root())), agent_b_backend(), "MOA_tools"


def _agent_b_tool_names(catalog: dict[str, Any]) -> set[str]:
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
    from web_frontend.backend.mcp_capabilities import StaleInventory

    deadline = asyncio.get_running_loop().time() + _PROBE_TIMEOUT_SECONDS
    for attempt in range(2):
        try:
            return await _discover(deadline)
        except StaleInventory as exc:
            if attempt:
                return {"servers": [{"id": f"agent-b-{agent_b_backend()}", "connection": "unknown",
                                     "discovery": "stale", "error": str(exc)}],
                        "total": None, "observed_at": datetime.now(timezone.utc).isoformat()}


async def _discover(deadline: float) -> dict[str, Any]:
    from web_frontend.backend.mcp_capabilities import StaleInventory, _identity, remember_inventory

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
        identity = await asyncio.to_thread(_identity, params)
        remaining = deadline - asyncio.get_running_loop().time()
        tools = await asyncio.wait_for(_read_tools(params), timeout=remaining)
    except StaleInventory:
        raise
    except asyncio.TimeoutError:
        server.update(connection="failed", discovery="timeout", error="读取 MCP 工具列表超时，请重试")
        return {"servers": [server], "total": None, "observed_at": observed_at}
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
        from src.tool_catalog import read_disk_catalog
        catalog = read_disk_catalog(massomics_b_root() / "src/tool_catalog.json")
        allowed_names = _agent_b_tool_names(catalog)
    except Exception:
        catalog = {}
        allowed_names = None
        server["agent_registry"] = "unknown"
        server["agent_registry_error"] = "无法读取 Agent B 工具范围"
    else:
        server["agent_registry"] = "available"

    normalized = []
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
    if await asyncio.to_thread(_identity, _server_parameters()[0]) != identity:
        raise StaleInventory("工具发现期间运行环境发生变化，请刷新清单")

    discovered_server = {**server, "tools": normalized}
    return {
        "snapshot_id": remember_inventory(params, discovered_server, identity=identity),
        "servers": [discovered_server],
        "total": len(normalized),
        "observed_at": observed_at,
    }
