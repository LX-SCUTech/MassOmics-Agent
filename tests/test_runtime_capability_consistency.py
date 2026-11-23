"""A run must keep one catalog and MCP capability identity throughout planning."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from src import tool_registry


@pytest.fixture
def runtime_registry(monkeypatch):
    registry = {
        "preprocess_feature_matrix": {
            "params": {"input_file": {"type": "string"}},
            "required": ["input_file"],
        },
        "assess_quality": {
            "params": {"threshold": {"type": "number", "default": 0.8}},
            "required": [],
        },
    }
    monkeypatch.setattr(tool_registry, "_catalog_snapshots", {}, raising=False)
    monkeypatch.setattr(tool_registry, "get_tool_registry", lambda: deepcopy(registry))
    return registry


def test_catalog_change_requires_restart_instead_of_mixing_versions(tmp_path, runtime_registry):
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps({"stages": {"preprocessing": {}}, "tools": []}))
    tool_registry.get_runtime_catalog(catalog_path)
    catalog_path.write_text(json.dumps({"stages": {"statistics": {}}, "tools": []}))

    with pytest.raises(tool_registry.RuntimeCapabilityError, match="重启|restart"):
        tool_registry.get_runtime_catalog(catalog_path)


def test_catalog_return_values_cannot_mutate_the_run_snapshot(tmp_path, runtime_registry):
    catalog = {"stages": {"preprocessing": {"tools": ["preprocess_feature_matrix"]}},
               "tools": []}
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog))
    returned = tool_registry.get_runtime_catalog(catalog_path)
    returned["stages"]["preprocessing"]["tools"].append("invented_tool")

    assert tool_registry.get_runtime_catalog(catalog_path) == catalog


def test_runtime_source_change_requires_restart(monkeypatch):
    from src import runtime_identity

    changed = dict(runtime_identity._SOURCE_BASELINE)
    changed["changed-source.py"] = "new-content-hash"
    monkeypatch.setattr(runtime_identity, "_source_fingerprints", lambda: changed)

    with pytest.raises(tool_registry.RuntimeCapabilityError, match="重启|restart"):
        tool_registry.assert_runtime_unchanged()


def test_reset_cache_cannot_accept_source_changes(monkeypatch):
    from src import runtime_identity

    changed = dict(runtime_identity._SOURCE_BASELINE)
    changed["changed-source.py"] = "new-content-hash"
    monkeypatch.setattr(runtime_identity, "_source_fingerprints", lambda: changed)
    monkeypatch.setattr(tool_registry, "_registry_cache", None)
    monkeypatch.setattr(tool_registry, "_category_cache", None)
    monkeypatch.setattr(tool_registry, "_catalog_snapshots", {})

    tool_registry.reset_cache()

    with pytest.raises(tool_registry.RuntimeCapabilityError, match="重启|restart"):
        tool_registry.get_tool_registry()


def test_source_change_during_registry_load_does_not_cache_partial_registry(monkeypatch):
    from src import runtime_identity

    changed = dict(runtime_identity._SOURCE_BASELINE)
    changed["changed-source.py"] = "new-content-hash"
    monkeypatch.setattr(tool_registry, "_registry_cache", None)
    monkeypatch.setattr(tool_registry, "_get_category_map", lambda: {})

    def load_while_sources_change():
        monkeypatch.setattr(runtime_identity, "_source_fingerprints", lambda: changed)
        return {"example": {"description": "example", "params": {}, "required": []}}

    monkeypatch.setattr(tool_registry, "_load_registered_tools", load_while_sources_change)
    with pytest.raises(tool_registry.RuntimeCapabilityError, match="重启|restart"):
        tool_registry.get_tool_registry()
    assert tool_registry._registry_cache is None


@pytest.mark.integration
def test_real_stdio_server_exposes_the_same_tool_signatures():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def check_server():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "src.mcp_server.server"],
            cwd=str(Path(__file__).resolve().parents[1]),
            env={"PYTHON_DOTENV_DISABLED": "1"},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await tool_registry.assert_session_registry(session)

    asyncio.run(asyncio.wait_for(check_server(), timeout=90))


class PagedSession:
    def __init__(self, tools):
        self.tools = tools
        self.cursors = []

    async def list_tools(self, **kwargs):
        self.cursors.append(kwargs)
        if not kwargs:
            return SimpleNamespace(tools=self.tools[:1], nextCursor="page-2")
        assert kwargs == {"cursor": "page-2"}
        return SimpleNamespace(tools=self.tools[1:], nextCursor=None)


def session_tools(registry):
    return [
        SimpleNamespace(
            name=name,
            inputSchema={"type": "object", "properties": deepcopy(info["params"]),
                         "required": list(info["required"])},
        )
        for name, info in registry.items()
    ]


def test_session_with_same_signatures_reads_all_pages(runtime_registry):
    session = PagedSession(session_tools(runtime_registry))

    asyncio.run(tool_registry.assert_session_registry(session))

    assert session.cursors == [{}, {"cursor": "page-2"}]


@pytest.mark.parametrize("change", ["missing_tool", "extra_tool", "properties", "required"])
def test_session_capability_drift_is_rejected(runtime_registry, change):
    tools = session_tools(runtime_registry)
    if change == "missing_tool":
        tools.pop()
        expected_name = "assess_quality"
    elif change == "extra_tool":
        tools.append(SimpleNamespace(name="unexpected_tool", inputSchema={"properties": {}}))
        expected_name = "unexpected_tool"
    else:
        if change == "properties":
            tools[0].inputSchema["properties"]["input_file"]["type"] = "integer"
        else:
            tools[0].inputSchema["required"] = []
        expected_name = "preprocess_feature_matrix"

    with pytest.raises(tool_registry.RuntimeCapabilityError, match=expected_name):
        asyncio.run(tool_registry.assert_session_registry(PagedSession(tools)))
