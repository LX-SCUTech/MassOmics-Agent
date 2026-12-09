"""Reject interface changes in an already loaded analysis process."""

from __future__ import annotations

import hashlib
from pathlib import Path


class RuntimeCapabilityError(RuntimeError):
    """Loaded capabilities no longer describe the current interface sources."""


_ROOT = Path(__file__).resolve().parent
_REGISTRATIONS_DIR = _ROOT / "mcp_server" / "registrations"
_MODULE_SOURCE_DIRS = tuple(
    _ROOT / "tools" / name
    for name in (
        "ms_preprocessing", "pre_statistics", "statistics", "identification",
        "pathway_enrichment", "shared",
    )
)

#: 固定的接口源文件（顺序无关，阅读用；实际集合是确定性的排序集合）。
_FIXED_SOURCE_PATHS = (
    Path(__file__).resolve(),
    _ROOT / "mcp_server" / "server.py",
    _ROOT / "prompt.py",
    _ROOT / "tool_catalog.json",
    _ROOT / "tool_capabilities.py",
    _ROOT / "tool_catalog.py",
    _ROOT / "tool_registry.py",
    _ROOT / "metadata_roles.py",
    _ROOT / "module_handoff.py",
)

#: 已迁移模块方法的实现文件（新注册直接调用这些文件中的真实函数）。
#: 只列真实存在的方法文件，不扫描 tests、输出目录、模型数据或 __pycache__。
_MODULE_METHOD_PATHS = (
    _ROOT / "tools" / "pre_statistics" / "__init__.py",
    _ROOT / "tools" / "pre_statistics" / "_pipeline.py",
    _ROOT / "tools" / "pre_statistics" / "qc_pipeline.py",
    _ROOT / "tools" / "pre_statistics" / "batch_pipeline.py",
    _ROOT / "tools" / "statistics" / "univariate" / "two_group.py",
    _ROOT / "tools" / "statistics" / "univariate" / "multi_group.py",
    _ROOT / "tools" / "statistics" / "unsupervised" / "pca.py",
    _ROOT / "tools" / "statistics" / "unsupervised" / "hca.py",
    _ROOT / "tools" / "statistics" / "differential" / "feature_selection.py",
    _ROOT / "tools" / "statistics" / "validation" / "permutation_design.py",
    _ROOT / "tools" / "statistics" / "validation" / "plsda_fold.py",
    _ROOT / "tools" / "statistics" / "longitudinal" / "two_factor_anova.py",
    _ROOT / "tools" / "statistics" / "longitudinal" / "mixed_effects.py",
    _ROOT / "tools" / "statistics" / "visualization" / "plots.py",
    _ROOT / "tools" / "identification" / "__init__.py",
    _ROOT / "tools" / "identification" / "registry.py",
    _ROOT / "tools" / "identification" / "consensus.py",
    _ROOT / "tools" / "pathway_enrichment" / "__init__.py",
    _ROOT / "tools" / "pathway_enrichment" / "ora.py",
    _ROOT / "tools" / "pathway_enrichment" / "gsea.py",
    _ROOT / "tools" / "pathway_enrichment" / "mummichog.py",
    _ROOT / "tools" / "pathway_enrichment" / "chemrich.py",
)


def registration_source_paths() -> tuple[Path, ...]:
    """注册文件集合：``registrations/`` 下的 ``*.py``，按文件名确定性排序。

    新增/移除注册文件会改变集合，从而改变 ``_SOURCE_BASELINE`` 的键集合，
    ``assert_runtime_unchanged`` 会把它识别为接口变化并拒绝在新旧接口间混用。
    目录不存在时返回空元组（旧布局仍可加载）。
    """
    if not _REGISTRATIONS_DIR.is_dir():
        return ()
    return tuple(sorted(
        (path for path in _REGISTRATIONS_DIR.glob("*.py") if path.is_file()),
        key=lambda path: path.name,
    ))


def _source_paths() -> tuple[Path, ...]:
    """全部受保护路径，去重并排序（顺序确定性，不依赖文件系统枚举顺序）。"""
    paths = {path.resolve() for path in (*_FIXED_SOURCE_PATHS, *_MODULE_METHOD_PATHS)}
    paths.update(path.resolve() for path in registration_source_paths())
    paths.update(
        path.resolve()
        for directory in _MODULE_SOURCE_DIRS
        for path in directory.rglob("*.py")
        if path.is_file() and "__pycache__" not in path.parts
    )
    return tuple(sorted(paths, key=str))


_SOURCE_PATHS = _source_paths()


def _source_fingerprints(paths: tuple[Path, ...] | None = None) -> dict[str, str]:
    selected = _source_paths() if paths is None else paths
    return {
        str(path): (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "<missing>"
        )
        for path in selected
    }


# Both the server and registry import this before loading tool definitions.
# Clearing the registry cache must not accept new files into an old process.
_SOURCE_BASELINE = _source_fingerprints()


def protected_paths() -> tuple[str, ...]:
    """基线时实际受保护的源文件路径（确定性排序）；供测试与运行审计核对。"""
    return tuple(_SOURCE_BASELINE)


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
