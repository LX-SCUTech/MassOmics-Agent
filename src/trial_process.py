"""One isolated candidate process group; cancellation terminates its children."""
from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
from pathlib import Path


async def run_process_group(command: list[str], payload: bytes, *, cwd: str | None = None) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, start_new_session=True, cwd=cwd)
    try:
        stdout, stderr = await process.communicate(payload)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            # A descendant can keep stdout/stderr open after the leader exits.
            # Keep the TERM grace period short before killing the whole group.
            await asyncio.wait_for(process.wait(), 0.2)
        except asyncio.TimeoutError:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
        finally:
            # The parent can exit while a descendant ignores SIGTERM. Reap
            # the entire isolated group even when the parent already stopped.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        raise
    if process.returncode:
        raise RuntimeError(f"trial child exited {process.returncode}: {stderr.decode(errors='replace')[-4000:]}")
    return stdout


async def isolated_tool_call(name: str, parameters: dict) -> object:
    from src.tool_registry import assert_runtime_unchanged

    assert_runtime_unchanged()
    payload = json.dumps({"tool": name, "parameters": parameters}).encode()
    stdout = await run_process_group([sys.executable, "-m", "src.trial_process"], payload,
                                     cwd=str(Path(__file__).resolve().parents[1]))
    from types import SimpleNamespace
    return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=stdout.decode())])


def main() -> None:
    request = json.loads(sys.stdin.buffer.read())
    # Tool implementations print progress; reserve stdout for the result JSON.
    from contextlib import redirect_stdout
    with redirect_stdout(sys.stderr):
        from src.mcp_server.server import mcp
        tool = mcp._tool_manager._tools.get(request["tool"])
        if tool is None:
            raise ValueError("trial tool not in public MCP registry")
        result = asyncio.run(tool.run(request["parameters"]))
    if isinstance(result, str):
        print(result)
    else:
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
