"""Web 端 MCP 白名单，以本仓库公开工具目录为权威来源。"""

from pathlib import Path

from src.tool_catalog import load_tool_catalog


_CATALOG_PATH = Path(__file__).resolve().parents[2] / "src" / "tool_catalog.json"
_CATALOG = load_tool_catalog(_CATALOG_PATH)

# Legacy local-only tools, when needed, must be declared separately and must not
# replace or filter out any tool published by the current MCP catalog.
ALLOWED_TOOL_NAMES = frozenset(
    str(name)
    for entry in _CATALOG["tools"]
    if entry.get("support_status") == "supported"
    for name in entry.get("mcp_tools", [])
    if str(name).strip()
)
