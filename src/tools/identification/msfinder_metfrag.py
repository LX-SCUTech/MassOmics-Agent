"""MS-FINDER and MetFrag entries for module 04 — declared **non-executable**.

Neither platform has any implementation, adapter, resource or verified project
output format in this repository:

* **MS-FINDER** is Windows-only; the producer records it as restricted
  (``ms_finder`` in ``src.tools.identification._de_novo._RESTRICTED_TOOLS``,
  "功能由 SIRIUS 承担"). There is no Linux executable and no plugin invocation.
* **MetFrag** has no source file, entry point, CLI adapter or result importer in the
  workspace (searched ``src/``, ``tests/`` and the plan records). No verified
  project format for a MetFrag result exists, so no result-import adapter was
  written.

Both functions therefore raise :class:`UnsupportedPlatformError` with the specific
reason; they never run software, never write a result table and never fall back to
another identifier. ``executable`` is ``False`` for both, and the 04 registry keeps
them out of ``SUPPORTED_CONSENSUS_TOOLS`` (they cannot produce candidates).
"""

from __future__ import annotations

from src.tools.identification._de_novo import _RESTRICTED_TOOLS

PLATFORMS = ("ms_finder", "metfrag")

#: Non-executable by design; consumed by ``registry`` and the README.
executable = {platform: False for platform in PLATFORMS}

_NOT_IMPLEMENTED = {
    # Reason text is taken from the producer registry (single source of truth).
    "ms_finder": _RESTRICTED_TOOLS["ms_finder"]["reason"],
    "metfrag": (
        "MetFrag 在本仓库没有任何实现（无源码、入口、CLI 适配或结果导入适配），"
        "也没有经核验的项目内结果格式；因此不提供可执行入口，也不提供结果导入，"
        "不以其它方法替代。"
    ),
}


class UnsupportedPlatformError(RuntimeError):
    """Raised for a platform that has no executable implementation in this project."""

    def __init__(self, platform: str, reason: str) -> None:
        super().__init__(f"[不可执行] {platform}: {reason}")
        self.platform = platform
        self.reason = reason


def _reject(platform: str) -> None:
    raise UnsupportedPlatformError(platform, _NOT_IMPLEMENTED[platform])


def ms_finder(input_dir: str, output_dir: str) -> None:
    """MS-FINDER is Windows-only and has no implementation here; always raises."""
    _reject("ms_finder")


def metfrag(input_dir: str, output_dir: str) -> None:
    """MetFrag has no implementation in this repository; always raises."""
    _reject("metfrag")
