"""A 和 B 共用的公开工具注册信息。签名来自实际 MCP，类别来自已校验的模块定义。"""

from __future__ import annotations

import hashlib
import json
import warnings
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.runtime_identity import RuntimeCapabilityError, assert_runtime_unchanged, read_runtime_source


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
_catalog_snapshots: dict[str, tuple[str, dict[str, Any]]] = {}


def _get_category_map() -> dict[str, str]:
    from src.tool_catalog import CATALOG_ENTRIES, tool_category
    return {name: tool_category(entry) for entry in CATALOG_ENTRIES
            if entry["support_status"] == "supported" for name in entry["mcp_tools"]}


def check_registered_tools(catalog, registry):
    """Match each declaration to the actual interface, keeping unrelated entries available."""
    from src.tool_catalog import producer_parameter_contracts, tool_category

    usable = {}
    problems = []
    for entry in catalog.get("tools", []):
        if entry.get("support_status") != "supported":
            continue
        for mcp_tool in entry.get("mcp_tools") or []:
            before = len(problems)
            if mcp_tool not in registry:
                problems.append(f"{entry['stage']}/{entry['keyword']} -> {mcp_tool}")
                continue
            expected_category = tool_category(entry, catalog["modules"])
            if registry[mcp_tool].get("category") != expected_category:
                problems.append(
                    f"{mcp_tool} category={registry[mcp_tool].get('category')} expected={expected_category}"
                )
            registered_params = set(registry[mcp_tool].get("params", {}))
            managed = set(entry.get("output_filenames", {})) | set(entry.get("group_parameters", []))
            if managed - registered_params:
                problems.append(f"{mcp_tool} 工具目录与实际接口不一致: {sorted(managed - registered_params)}")
            unknown_resources = sorted(set(entry.get("resource_parameters") or []) - registered_params)
            if unknown_resources:
                problems.append(f"{mcp_tool} resource_parameters 包含未注册参数: {unknown_resources}")
            endpoints = [entry["primary_input"], *(entry.get("additional_inputs") or []), entry["primary_output"]]
            for endpoint in endpoints:
                outer, dot, inner = endpoint["parameter"].partition(".")
                valid = outer in registered_params
                if valid and dot:
                    try:
                        valid = outer == "parameters" and any(
                            inner in contract["parameters"]
                            for contract in producer_parameter_contracts(entry, include_reserved=True)
                        )
                    except (ImportError, AttributeError, TypeError, ValueError) as exc:
                        problems.append(f"{mcp_tool} 无法核实内层参数 {exc}")
                        valid = False
                if not valid:
                    problems.append(f"{mcp_tool} 缺少参数 {endpoint['parameter']}")
            declared_required = {
                endpoint["parameter"]
                for endpoint in endpoints
            } | {"metadata_csv"}
            if "required_parameters" in entry:
                declared_signature = set(entry["required_parameters"])
                required_signature = set(registry[mcp_tool].get("required", []))
                if declared_signature != required_signature:
                    problems.append(
                        f"{mcp_tool} catalog required_parameters 与 MCP 签名不一致: "
                        f"missing={sorted(required_signature - declared_signature)}, "
                        f"extra={sorted(declared_signature - required_signature)}"
                    )
                unknown_declared = sorted(declared_signature - registered_params)
                if unknown_declared:
                    problems.append(
                        f"{mcp_tool} catalog 声明了未注册参数: {unknown_declared}"
                    )
                declared_required |= declared_signature
            undeclared_required = [
                name
                for name in registry[mcp_tool].get("required", [])
                if name not in declared_required
                and "default" not in registry[mcp_tool].get("params", {}).get(name, {})
            ]
            if undeclared_required:
                problems.append(
                    f"{mcp_tool} 的必需参数未在工具目录声明: {undeclared_required}"
                )
            if len(problems) == before:
                usable[mcp_tool] = registry[mcp_tool]
    return usable, problems


def planning_entries():
    """Only offer entries whose interfaces passed the startup check."""
    from src.tool_catalog import CATALOG_ENTRIES

    registry = get_tool_registry()
    return [entry for entry in CATALOG_ENTRIES if entry["mcp_tools"][0] in registry]


def get_tool_registry() -> dict[str, dict[str, Any]]:
    """返回 {tool_name: {"name", "description", "category", "params", "defaults"}}。

    `params`：参数名 → schema 子 dict（含 type/description 等）；
    `defaults`：参数名 → 默认值（无默认的参数缺省）。
    """
    global _registry_cache
    assert_runtime_unchanged(observe_disk=False)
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
        assert_runtime_unchanged(observe_disk=False)
        from src.tool_catalog import load_tool_catalog

        usable, problems = check_registered_tools(load_tool_catalog(), loaded_registry)
        if not usable:
            raise RuntimeCapabilityError("没有可用的注册工具 " + "，".join(problems))
        for issue in problems:
            warnings.warn(f"停用接口不一致的工具 {issue}", RuntimeWarning)
        assert_runtime_unchanged(observe_disk=False)
        _registry_cache = usable
    return _registry_cache


def get_runtime_catalog(path: str | Path) -> dict[str, Any]:
    """Read one protected catalog snapshot, shared by planning and preflight."""
    assert_runtime_unchanged(observe_disk=False)
    registry = get_tool_registry()
    from src.tool_catalog import CATALOG_PATH, load_tool_catalog
    if Path(path).resolve() == CATALOG_PATH.resolve():
        catalog = load_tool_catalog()
        catalog["tools"] = [e for e in catalog["tools"] if e["mcp_tools"][0] in registry]
        return catalog
    key = str(Path(path).resolve())
    try:
        raw = read_runtime_source(Path(key))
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
    assert_runtime_unchanged(observe_disk=False)
    _catalog_snapshots[key] = (digest, catalog)
    return deepcopy(catalog)


async def assert_session_registry(session) -> None:
    """Check the actual child server before any expensive analysis is called."""
    # Compare every published interface, including ones excluded from planning.
    assert_runtime_unchanged(observe_disk=False)
    expected = _load_registered_tools()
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
    assert_runtime_unchanged(observe_disk=False)
    if changed:
        raise RuntimeCapabilityError(
            "MCP 子进程工具签名与规划注册表不一致，请重启并核对运行环境: "
            + ", ".join(sorted(changed))
        )
