"""Read the current staged manifest without discovering obsolete attempts."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def is_invalidated_artifact(path: str | Path) -> bool:
    """Reject archived paths, including aliases pointing into the archive."""
    candidate = Path(path)
    return "_invalidated" in candidate.parts or "_invalidated" in candidate.resolve().parts


def _load_plan(root_dir: Path) -> dict[str, Any]:
    plan_path = root_dir / "plan_final.json"
    if not plan_path.exists() or plan_path.is_symlink() or not plan_path.is_file():
        return {}
    try:
        data = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def allowed_run_roots(root: str | Path, plan: dict[str, Any] | None = None) -> list[Path]:
    """Return current run root plus same-session sibling run dirs declared in plan_final.json."""
    root_dir = Path(root).resolve()
    allowed = [root_dir]
    session_root = root_dir.parent
    plan_doc = plan if isinstance(plan, dict) else _load_plan(root_dir)
    raw_sources: list[Any] = [plan_doc.get("seed_from_run_dir")]
    for step in plan_doc.get("steps") or []:
        if not isinstance(step, dict):
            continue
        raw_sources.append(step.get("reused_from_run_dir"))
        for key in ("tool_receipts", "invocations"):
            mapping = step.get(key)
            if isinstance(mapping, dict):
                for rec in mapping.values():
                    if isinstance(rec, dict):
                        raw_sources.append(rec.get("reused_from_run_dir"))
    for raw in raw_sources:
        if not raw or not isinstance(raw, (str, Path)):
            continue
        try:
            raw_path = Path(raw)
            if raw_path.is_symlink():
                continue
            candidate = raw_path.resolve()
        except (OSError, TypeError, ValueError):
            continue
        if (
            candidate != root_dir
            and candidate.is_dir()
            and candidate.parent == session_root
            and not is_invalidated_artifact(candidate)
            and candidate not in allowed
        ):
            allowed.append(candidate)
    return allowed


def _owning_root(target: Path, roots: list[Path]) -> Path | None:
    for base in roots:
        if target.is_relative_to(base):
            rel = target.relative_to(base)
            if "_invalidated" in rel.parts:
                return None
            return base
    return None


def relative_to_allowed_root(
    root: str | Path,
    path: str | Path,
    *,
    plan: dict[str, Any] | None = None,
    allowed_roots: list[Path] | None = None,
) -> tuple[Path, Path]:
    """Return (owning_allowed_root, relative_path) or raise ValueError."""
    raw = Path(path)
    if raw.is_symlink():
        raise ValueError(f"产物路径不能为软链接: {raw.name}")
    target = raw.resolve()
    roots = allowed_roots if allowed_roots is not None else allowed_run_roots(root, plan)
    owner = _owning_root(target, roots)
    if owner is None or is_invalidated_artifact(target):
        raise ValueError(f"产物路径不在允许的同会话运行目录内: {target.name}")
    return owner, target.relative_to(owner)


def encode_run_source_path(
    root: str | Path,
    path: str | Path,
    *,
    plan: dict[str, Any] | None = None,
    allowed_roots: list[Path] | None = None,
) -> dict[str, str]:
    """Encode a table source relative to its owning run; add source_run only for sibling reuse."""
    root_dir = Path(root).resolve()
    owner, rel = relative_to_allowed_root(root_dir, path, plan=plan, allowed_roots=allowed_roots)
    encoded = {"relative_path": rel.as_posix()}
    if owner != root_dir:
        encoded["source_run"] = owner.name
    return encoded


def resolve_run_source_path(
    root: str | Path,
    source: dict[str, Any] | str,
    *,
    plan: dict[str, Any] | None = None,
    allowed_roots: list[Path] | None = None,
) -> Path:
    """Resolve a current-run or declared sibling-run source record safely."""
    root_dir = Path(root).resolve()
    if isinstance(source, str):
        source_run = ""
        rel_raw = source
    elif isinstance(source, dict):
        source_run = str(source.get("source_run") or "").strip()
        rel_raw = source.get("relative_path")
    else:
        raise ValueError("无效的产物来源记录")
    if not isinstance(rel_raw, str) or not rel_raw.strip():
        raise ValueError("产物来源缺少相对路径")
    rel = Path(rel_raw)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"产物来源相对路径非法: {rel_raw}")
    if source_run:
        if any(sep in source_run for sep in ("/", "\\")) or source_run in {".", ".."}:
            raise ValueError(f"产物来源运行标识非法: {source_run}")
        roots = allowed_roots if allowed_roots is not None else allowed_run_roots(root_dir, plan)
        base = next((r for r in roots if r != root_dir and r.name == source_run and r.parent == root_dir.parent), None)
        if base is None:
            raise ValueError(f"产物来源运行未在本运行计划中声明: {source_run}")
    else:
        base = root_dir
    candidate = base / rel
    if candidate.is_symlink() or is_invalidated_artifact(candidate):
        raise ValueError(f"产物来源已失效或为软链接: {rel_raw}")
    resolved = candidate.resolve()
    if resolved != candidate or not resolved.is_relative_to(base):
        raise ValueError(f"产物来源路径越界: {rel_raw}")
    return resolved


def current_artifact_paths(root: str | Path, *, plan: dict[str, Any] | None = None) -> set[Path]:
    """B files explicitly published in this run (including declared same-session reused runs)."""
    root = Path(root).resolve()
    manifest = root / "artifact_manifest.json"
    if not manifest.exists() and not manifest.is_symlink():
        return set()
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("产物清单路径异常")
    document = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("artifacts"), list):
        raise ValueError("产物清单缺少 artifacts 列表")
    roots = allowed_run_roots(root, plan)
    paths: set[Path] = set()

    def include(value, directory):
        if not isinstance(value, str) or not value:
            raise ValueError("产物路径为空或格式不正确")
        path = (root / value)
        if path.is_symlink():
            return
        resolved = path.resolve()
        if (resolved.is_relative_to(directory) and resolved == (root / value).resolve()
                and _owning_root(resolved, roots) is not None
                and not is_invalidated_artifact(resolved)
                and resolved.is_file()):
            paths.add(resolved)

    for record in document["artifacts"]:
        if not isinstance(record, dict) or not isinstance(record.get("files", []), list):
            raise ValueError("步骤产物记录格式错误")
        if not isinstance(record.get("output_dir"), str) or not record["output_dir"]:
            raise ValueError("步骤缺少输出目录")
        raw_dir = root / record["output_dir"]
        if raw_dir.is_symlink():
            continue
        directory = raw_dir.resolve()
        if _owning_root(directory, roots) is None or is_invalidated_artifact(directory):
            continue
        for value in record.get("files", []):
            include(value, directory)
        if record.get("method_audit_path"):
            include(record["method_audit_path"], directory)
        if not isinstance(record.get("feature_views", []), list):
            raise ValueError("步骤产物用途记录格式错误")
        for view in record.get("feature_views", []):
            if not isinstance(view, dict):
                raise ValueError("产物用途记录格式错误")
            for key in ("path", "measurement_state_path", "processing_audit_path",
                        "feature_ids_path", "provenance_path"):
                if view.get(key):
                    include(view[key], directory)
    return paths


def current_artifact_filter(root: str | Path):
    root = Path(root).resolve()
    roots = allowed_run_roots(root)
    paths = current_artifact_paths(root)

    def current(path):
        raw = Path(path)
        candidate = raw if raw.is_absolute() else (root / raw)
        if candidate.is_symlink():
            return False
        resolved = candidate.resolve()
        return (_owning_root(resolved, roots) is not None
                and not is_invalidated_artifact(resolved)
                and resolved in paths and resolved.is_file())

    return current
