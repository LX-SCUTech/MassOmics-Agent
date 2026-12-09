"""M8 工具注册表：只读查询已注册 MCP 工具的名/参数签名/默认值/类别。

供 M3（工具名解析/存在性校验）、M11（LLM 兜底）使用。数据源：
- 工具名 + 参数签名 + 默认值：从 FastMCP ToolManager 实际注册表读取（唯一权威来源）；
- 类别：优先从 `tool_catalog.json` 的 stage 定义读取，未登记的旧兼容入口沿用 prompt 映射。
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.runtime_identity import RuntimeCapabilityError, assert_runtime_unchanged

# 保证可从仓库根 import src（独立入口与测试均从仓库根运行）
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _load_registered_tools() -> dict[str, dict[str, Any]]:
    """从 FastMCP ToolManager 读取实际注册工具及其参数 schema（懒加载，避免 import 副作用）。"""
    # 延迟 import，避免在非 MCP 环境（如纯 CLI）下意外触发 FastMCP 初始化
    from src.mcp_server.server import mcp

    tools = mcp._tool_manager._tools
    out: dict[str, dict[str, Any]] = {}
    for name, tool in tools.items():
        params = dict(tool.parameters or {})
        properties = params.get("properties", {})
        out[name] = {
            "name": name,
            "description": tool.description,
            "params": properties,
            "required": list(params.get("required", [])),
        }
    return out


_registry_cache: dict[str, dict[str, Any]] | None = None
_category_cache: dict[str, str] | None = None
_catalog_snapshots: dict[str, tuple[str, dict[str, Any]]] = {}


def _get_category_map() -> dict[str, str]:
    global _category_cache
    if _category_cache is None:
        prompt_path = Path(__file__).with_name("prompt.py")
        module = ast.parse(prompt_path.read_text(encoding="utf-8"), filename=str(prompt_path))
        for node in module.body:
            if not isinstance(node, ast.Assign):
                continue
            if any(isinstance(target, ast.Name) and target.id == "_LEGACY_TOOL_CATEGORY_MAP"
                   for target in node.targets):
                value = ast.literal_eval(node.value)
                if not isinstance(value, dict):
                    raise ValueError("_LEGACY_TOOL_CATEGORY_MAP must be a dictionary literal")
                _category_cache = {str(name): str(category) for name, category in value.items()}
                break
        else:
            raise ValueError(f"_LEGACY_TOOL_CATEGORY_MAP not found in {prompt_path}")
        from src.tool_catalog import load_tool_catalog

        catalog = load_tool_catalog()
        stages = catalog["stages"]
        for entry in catalog["tools"]:
            if entry["support_status"] != "supported":
                continue
            category = stages[entry["stage"]]["mcp_category"]
            for name in entry["mcp_tools"]:
                _category_cache[name] = category
    return _category_cache


def get_tool_registry() -> dict[str, dict[str, Any]]:
    """返回 {tool_name: {"name", "description", "category", "params", "defaults"}}。

    `params`：参数名 → schema 子 dict（含 type/description 等）；
    `defaults`：参数名 → 默认值（无默认的参数缺省）。
    """
    global _registry_cache
    assert_runtime_unchanged()
    if _registry_cache is None:
        loaded_registry = {}
        categories = _get_category_map()
        for name, info in _load_registered_tools().items():
            defaults = {
                pname: pdef.get("default")
                for pname, pdef in info["params"].items()
                if "default" in pdef
            }
            loaded_registry[name] = {
                "name": name,
                "description": info["description"],
                "category": categories.get(name, "unknown"),
                "params": info["params"],
                "required": info["required"],
                "defaults": defaults,
            }
        assert_runtime_unchanged()
        _registry_cache = loaded_registry
    return _registry_cache


def get_runtime_catalog(path: str | Path) -> dict[str, Any]:
    """Read one protected catalog snapshot, shared by planning and preflight."""
    assert_runtime_unchanged()
    get_tool_registry()
    key = str(Path(path).resolve())
    try:
        raw = Path(key).read_bytes()
    except OSError as exc:
        raise RuntimeCapabilityError(f"工具目录不可读: {key}: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    cached = _catalog_snapshots.get(key)
    if cached is not None:
        if cached[0] != digest:
            raise RuntimeCapabilityError(f"运行期间工具目录发生变化，请重启运行进程: {key}")
        return deepcopy(cached[1])
    try:
        catalog = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise RuntimeCapabilityError(f"工具目录无法解析: {key}: {exc}") from exc
    if not isinstance(catalog, dict) or not isinstance(catalog.get("tools"), list):
        raise RuntimeCapabilityError(f"工具目录结构无效: {key}")
    assert_runtime_unchanged()
    _catalog_snapshots[key] = (digest, catalog)
    return deepcopy(catalog)


async def assert_session_registry(session) -> None:
    """Check the actual child server before any expensive analysis is called."""
    expected = get_tool_registry()
    actual = {}
    page = await session.list_tools()
    seen_cursors = set()
    while True:
        for tool in page.tools:
            if tool.name in actual:
                raise RuntimeCapabilityError(f"MCP 注册表重复工具: {tool.name}")
            actual[tool.name] = tool.inputSchema
        cursor = page.nextCursor
        if not cursor:
            break
        if cursor in seen_cursors:
            raise RuntimeCapabilityError("MCP 工具列表分页游标重复")
        seen_cursors.add(cursor)
        page = await session.list_tools(cursor=cursor)
    changed = sorted(set(expected) ^ set(actual))
    for name in set(expected) & set(actual):
        schema = actual[name]
        if (schema.get("properties", {}) != expected[name].get("params", {})
                or set(schema.get("required", [])) != set(expected[name].get("required", []))):
            changed.append(name)
    assert_runtime_unchanged()
    if changed:
        raise RuntimeCapabilityError(
            "MCP 子进程工具签名与规划注册表不一致，请重启并核对运行环境: "
            + ", ".join(sorted(changed))
        )


def get_tool_names() -> list[str]:
    return sorted(get_tool_registry().keys())


def is_registered(tool_name: str) -> bool:
    return tool_name in get_tool_registry()


def get_tool_category(tool_name: str) -> str:
    info = get_tool_registry().get(tool_name)
    if info is None:
        return "unknown"
    return info["category"]


def reset_cache() -> None:
    """测试用：清空注册表缓存，便于重新加载。"""
    global _registry_cache, _category_cache
    _registry_cache = None
    _category_cache = None
    _catalog_snapshots.clear()
