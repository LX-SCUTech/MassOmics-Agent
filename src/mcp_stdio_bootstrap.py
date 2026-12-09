"""Start the local MCP server without mixing import logs into JSON-RPC."""
from __future__ import annotations

import argparse
import importlib
import logging
import sys
from contextlib import redirect_stdout
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MOA MCP stdio server")
    parser.add_argument("--label", default="")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    if args.verbose:
        logging.getLogger(__name__).warning("Starting MOA MCP server: %s", args.label or "default")
    with redirect_stdout(sys.stderr):
        server = importlib.import_module("src.mcp_server.server")
    server._run_stdio_server()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
