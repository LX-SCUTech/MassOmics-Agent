"""Shared source identity for planning, MCP, execution and Web discovery."""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from importlib.machinery import ModuleSpec
from importlib.util import resolve_name, spec_from_file_location
from pathlib import Path
from threading import RLock


class RuntimeCapabilityError(RuntimeError):
    """Loaded capabilities no longer describe the current interface sources."""


_ROOT = Path(__file__).resolve().parent
_REGISTRATIONS_DIR = _ROOT / "mcp_server" / "registrations"
_MODULE_SOURCE_DIRS = (_ROOT / "tools",)
_FIXED_SOURCE_PATHS = tuple(_ROOT / name for name in (
    "runtime_identity.py", "mcp_server/server.py", "mcp_server/__init__.py",
    "mcp_stdio_bootstrap.py", "platform_utils.py", "tool_catalog.json",
    "tool_catalog.py", "tool_registry.py", "tool_capabilities.py", "metadata_roles.py",
    "module_handoff.py", "table_contracts.py", "measurement_provenance.py",
    "quantitative_matrix.py", "result_tables.py", "annotation_contracts.py",
    "artifact_manifest.py", "type_planner.py", "acquisition_inputs.py",
    "executor.py", "massomics_adapter.py", "quality_engine.py", "tool_quality.py",
    "plan_validation.py", "plan_parser.py", "output_layout.py",
    "run_directories.py",
)) + (_ROOT.parent / "plan/runtime_capabilities.py",)


def registration_source_paths(directory: Path | None = None) -> tuple[Path, ...]:
    directory = directory or _REGISTRATIONS_DIR
    return tuple(sorted(path for path in directory.glob("*.py") if path.is_file()))


def _source_paths(project_root: Path | None = None) -> tuple[Path, ...]:
    """Use the same coverage for a live process and an independent Web probe."""
    def location(path):
        return project_root / path.relative_to(_ROOT.parent) if project_root is not None else path

    paths = {location(path) for path in _FIXED_SOURCE_PATHS}
    paths.update(registration_source_paths(location(_REGISTRATIONS_DIR)))
    paths.update(
        path for directory in _MODULE_SOURCE_DIRS for path in location(directory).rglob("*.py")
        if path.is_file() and not {"tests", "__pycache__"}.intersection(path.relative_to(location(directory)).parts)
    )
    return tuple(sorted(paths))


def _read_sources(paths):
    return {str(path): path.read_bytes() if path.is_file() else None for path in paths}


def _fingerprints(sources):
    return {path: hashlib.sha256(data).hexdigest() if data is not None else "<missing>"
            for path, data in sources.items()}


def _source_fingerprints(paths: tuple[Path, ...] | None = None) -> dict[str, str]:
    return _fingerprints(_read_sources(_source_paths() if paths is None else paths))


# Keep the exact bytes that were hashed. Never read code from a run directory.
_SOURCES = _read_sources(_source_paths())
_SOURCE_BASELINE = _fingerprints(_SOURCES)


def protected_paths() -> tuple[str, ...]:
    return tuple(_SOURCE_BASELINE)


def source_version(project_root: Path | None = None) -> str:
    """No argument identifies this process. Web always requests a fresh disk observation."""
    values = _SOURCE_BASELINE if project_root is None else _source_fingerprints(_source_paths(project_root))
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


class _PinnedImports:
    """Load late imports from memory with their original resource paths, bypassing .pyc."""

    def __init__(self):
        self.modules = {}
        for name, data in _SOURCES.items():
            path = Path(name)
            if data is None or path.suffix != ".py":
                continue
            parts = path.relative_to(_ROOT.parent).with_suffix("").parts
            module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
            self.modules[module] = name

    def find_spec(self, fullname, path=None, target=None):
        name = self.modules.get(fullname)
        if name is not None:
            package = Path(name).name == "__init__.py"
            return spec_from_file_location(fullname, name, loader=self,
                                           submodule_search_locations=[] if package else None)
        if fullname.startswith(("src.tools.", "src.mcp_server.registrations.")) or fullname == "src.tools":
            # Namespace packages have no __init__.py. Never load a newly added
            # implementation from disk into the original process.
            if not any(name.startswith(fullname + ".") for name in self.modules):
                raise ModuleNotFoundError(f"启动版本未包含模块 {fullname}", name=fullname)
            spec = ModuleSpec(fullname, loader=None, is_package=True)
            spec.submodule_search_locations = [str(_ROOT.parent.joinpath(*fullname.split(".")))]
            return spec
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        name = self.modules[module.__name__]
        exec(compile(_SOURCES[name], name, "exec", dont_inherit=True), module.__dict__)


_FINDER = _PinnedImports()
_LOCK = RLock()
_ACTIVE = 0
_PINNED = ContextVar("moa_runtime_pinned", default=False)
_REPORTED = set()


@contextmanager
def pinned_runtime():
    """One loaded version per process, including nested and overlapping requests."""
    global _ACTIVE
    with _LOCK:
        # A concurrent request must pass its own entry check.
        assert_runtime_unchanged()
        if not _ACTIVE:
            sys.meta_path.insert(0, _FINDER)
            _REPORTED.clear()
        _ACTIVE += 1
        token = _PINNED.set(True)
    try:
        yield
    finally:
        _PINNED.reset(token)
        with _LOCK:
            _ACTIVE -= 1
            if not _ACTIVE and _FINDER in sys.meta_path:
                sys.meta_path.remove(_FINDER)


def read_runtime_source(path: Path) -> bytes:
    key = str(path.absolute())
    if _PINNED.get() and key in _SOURCES:
        if _SOURCES[key] is None:
            raise RuntimeCapabilityError(f"启动时缺少工具文件，无法使用运行后新增的版本 {key}")
        return _SOURCES[key]
    return path.read_bytes()


def assert_runtime_unchanged(*, observe_disk: bool = True) -> None:
    pinned = _PINNED.get()
    if pinned:
        if not sys.meta_path or sys.meta_path[0] is not _FINDER:
            raise RuntimeCapabilityError("工具代码版本无法固定，请核对环境后续跑")
        if not observe_disk:
            return
    try:
        current = _source_fingerprints()
    except OSError as exc:
        if pinned:
            logging.getLogger(__name__).warning("暂时无法复核磁盘源码，继续使用已固定的启动版本 %s", exc)
            return
        raise RuntimeCapabilityError(f"工具接口源文件不可读，请重启运行进程: {exc}") from exc
    changed = sorted(path for path in current.keys() | _SOURCE_BASELINE.keys()
                     if current.get(path) != _SOURCE_BASELINE.get(path))
    if not changed:
        return
    if pinned:
        with _LOCK:
            fresh = sorted(set(changed) - _REPORTED)
            _REPORTED.update(fresh)
        if fresh:
            logging.getLogger(__name__).warning("文件已变化，本次仍使用启动时版本 %s", ", ".join(fresh))
        return
    raise RuntimeCapabilityError(
        "运行期间工具接口版本发生变化，禁止混用已加载代码与新文件；请重启运行进程: "
        + ", ".join(changed)
    )


def verify_server_version(initialized) -> None:
    """A matching parameter list alone cannot prove that tool implementations agree."""
    if getattr(initialized, "instructions", None) != f"MOA runtime {source_version()}":
        raise RuntimeCapabilityError("B 与工具进程的启动版本不同，已保留进度，请核对版本后续跑")


@lru_cache(maxsize=None)
def _implementation_digest(name):
    """Ignore comments and source locations when comparing a completed producer."""
    source = _SOURCES[name]
    try:
        normalized = ast.dump(ast.parse(source, filename=name)).encode()
    except (SyntaxError, ValueError):
        # An unused optional script must not prevent saving a successful result.
        normalized = source
    return hashlib.sha256(normalized).hexdigest()


@lru_cache(maxsize=256)
def _tool_imports(module: str, source: bytes, tool: str = "") -> set[str]:
    """Follow imports, including the module literals used by lazy compatibility exports."""
    package = module if _FINDER.modules[module].endswith("__init__.py") else module.rpartition(".")[0]
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        # The digest still covers the full file, even for an unused optional branch.
        return set()
    result = set()
    pending = [tree]
    while pending:
        node = pending.pop()
        if tool and isinstance(node, ast.AsyncFunctionDef) and node.name.endswith("_tool"):
            # Registration files contain several independent wrappers.
            if node.name != tool + "_tool":
                continue
        pending.extend(ast.iter_child_nodes(node))
        if isinstance(node, ast.ImportFrom):
            parent = resolve_name("." * node.level + (node.module or ""), package)
            result.add(parent)
            result.update(f"{parent}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            result.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            result.add(node.value)
    return {name for name in result if name.startswith("src.tools.") and name in _FINDER.modules}


@lru_cache(maxsize=None)
def producer_version(tool: str) -> str:
    """Compare the producer and shared handoff code, not every tool in its group."""
    from src.tool_catalog import CATALOG_ENTRIES
    entry = next((row for row in CATALOG_ENTRIES if tool in row["mcp_tools"]), None)
    if entry is None:
        raise RuntimeCapabilityError(f"执行记录的工具未注册 {tool}")
    method = entry["module_methods"][tool]
    producer = method["file"].removesuffix(".py").replace("/", ".")
    group = entry["module"].partition("_")[2]
    registration = (producer if producer.startswith("src.mcp_server.") else
                    f"src.mcp_server.registrations.{group}")
    pending = {producer, registration}
    for route in entry.get("dispatch", {}).get("routes", []):
        pending.add(route["implementation"]["module"])
    parts = {}
    while pending:
        module = pending.pop()
        if module in parts:
            continue
        name = _FINDER.modules.get(module)
        if name is None:
            raise RuntimeCapabilityError(f"无法核对 {tool} 的实现文件 {module}")
        parts[module] = _implementation_digest(name)
        pending.update(_tool_imports(module, _SOURCES[name], tool if module == registration else ""))
        package = module.rpartition(".")[0]
        if package in _FINDER.modules and package.startswith("src.tools."):
            pending.add(package)
    for module in ("module_handoff", "metadata_roles", "table_contracts", "quantitative_matrix",
                   "annotation_contracts", "result_tables", "measurement_provenance", "tool_capabilities",
                   "mcp_server.registrations._result", "mcp_server.registrations._legacy_result"):
        name = _FINDER.modules.get(f"src.{module}")
        if name:
            parts[module] = _implementation_digest(name)
    return hashlib.sha256(json.dumps([entry, parts], sort_keys=True).encode()).hexdigest()
