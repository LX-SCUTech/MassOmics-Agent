# ruff: noqa: E402
"""单一 FastMCP 服务、stdio 启动、转换前置步骤与五模块注册装配。

旧工具函数和实现符号继续从本模块导出；定义由各职责注册模块持有。
"""

import sys as _sys

from mcp.server.fastmcp import FastMCP

from src.runtime_identity import assert_runtime_unchanged
from src.mcp_server.registrations import register_all as _register_module_tools
from src.mcp_server.registrations._legacy_result import _format_tool_result
from src.mcp_server.registrations.compatibility import *  # noqa: F403
from src.mcp_server.registrations.ms_preprocessing import *  # noqa: F403

mcp = FastMCP("MOA_tools")
REGISTERED_TOOL_GROUPS = _register_module_tools(mcp)
# 公开入口包括两个转换前置工具和新版五模块；旧 Python 导出继续保留。
REGISTERED_MODULE_TOOLS = dict(REGISTERED_TOOL_GROUPS)


def _run_stdio_server():
    import builtins

    assert_runtime_unchanged()
    print_original = builtins.print

    def print_to_stderr(*args, **kwargs):
        kwargs.setdefault("file", _sys.stderr)
        kwargs.setdefault("flush", True)
        print_original(*args, **kwargs)

    builtins.print = print_to_stderr
    try:
        mcp.run(transport="stdio")
    finally:
        builtins.print = print_original


if __name__ == "__main__":
    _run_stdio_server()
