"""Reject interface changes in an already loaded analysis process."""

from __future__ import annotations

import hashlib
from pathlib import Path


class RuntimeCapabilityError(RuntimeError):
    """Loaded capabilities no longer describe the current interface sources."""


_ROOT = Path(__file__).resolve().parent
_SOURCE_PATHS = (
    Path(__file__).resolve(),
    _ROOT / "mcp_server" / "server.py",
    _ROOT / "prompt.py",
    _ROOT / "tool_catalog.json",
    _ROOT / "tool_capabilities.py",
    _ROOT / "tool_catalog.py",
    _ROOT / "tool_registry.py",
    _ROOT / "metadata_roles.py",
)


def _source_fingerprints() -> dict[str, str]:
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in _SOURCE_PATHS}


# Both the server and registry import this before loading tool definitions.
# Clearing the registry cache must not accept new files into an old process.
_SOURCE_BASELINE = _source_fingerprints()


def assert_runtime_unchanged() -> None:
    try:
        current = _source_fingerprints()
    except OSError as exc:
        raise RuntimeCapabilityError(f"工具接口源文件不可读，请重启运行进程: {exc}") from exc
    changed = sorted(path for path in current.keys() | _SOURCE_BASELINE.keys()
                     if current.get(path) != _SOURCE_BASELINE.get(path))
    if changed:
        raise RuntimeCapabilityError(
            "运行期间工具接口版本发生变化，禁止混用已加载代码与新文件；请重启运行进程: "
            + ", ".join(changed)
        )
