# ruff: noqa: E402
"""单一 FastMCP 服务、stdio 启动、转换前置步骤与五模块注册装配。"""

import sys as _sys

from mcp.server.fastmcp import FastMCP

from src.runtime_identity import assert_runtime_unchanged, source_version
from src.mcp_server.registrations import register_all as _register_module_tools

mcp = FastMCP("MOA_tools", instructions=f"MOA runtime {source_version()}")
# 公开入口包括两个转换前置工具和新版五模块。
REGISTERED_TOOL_GROUPS = _register_module_tools(mcp)


def _run_stdio_server():
    import builtins
    import os

    assert_runtime_unchanged()
    print_original = builtins.print
    stdout_original = _sys.stdout
    protocol_fd = os.dup(1)
    protocol_stream = os.fdopen(
        os.dup(protocol_fd), "w", buffering=1,
        encoding=getattr(stdout_original, "encoding", None) or "utf-8",
        errors="replace",
    )

    def print_to_stderr(*args, **kwargs):
        kwargs.setdefault("file", _sys.stderr)
        kwargs.setdefault("flush", True)
        print_original(*args, **kwargs)

    builtins.print = print_to_stderr
    try:
        # Keep MCP's Python stream on the original protocol pipe while fd 1
        # itself points to stderr, so native writes and child processes cannot
        # inject logs into JSON-RPC.
        _sys.stdout = protocol_stream
        os.dup2(2, 1)
        mcp.run(transport="stdio")
    finally:
        builtins.print = print_original
        _sys.stdout = stdout_original
        os.dup2(protocol_fd, 1)
        protocol_stream.close()
        os.close(protocol_fd)


if __name__ == "__main__":
    _run_stdio_server()
