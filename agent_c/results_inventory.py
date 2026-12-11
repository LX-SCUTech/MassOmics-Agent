"""清点 Agent B 的结果目录，标出可出图的数据文件。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_c.compat.active_artifacts import is_invalidated_artifact
from agent_c.compat.run_status import execution_context

from agent_c.b_handoff import RESULTS_LEAF
from agent_c.contract import CONTRACT_VERSION, STANDARD_RESULT_FILES
from agent_c.plotting.plot_edit_registry import (
    PLOT_SPECS,
    plot_data_files_ready,
    resolve_plot_data_file,
)

_SKIP_DIRS = {
    "edited_plots",
    "merged_figures",
    "agent_c_output",
    "_abc_handoff",
    "_handoff_input",
    "__pycache__",
    ".git",
    "phase_attempts",
    "invalidated",
    "_invalidated",
}


def _rel(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path)


def _dir_sort_key(path: Path) -> tuple[int, int, str]:
    """优先扫描 B 的 ``<工具>/结果/``，再扫旧布局与其它子目录。"""
    prefer_result = 0 if path.name == RESULTS_LEAF else 1
    return (prefer_result, len(path.parts), str(path))


def find_metadata_csv(results_dir: Path, extra: str | Path | None = None) -> Path | None:
    if extra:
        p = Path(extra)
        if p.is_file() and not is_invalidated_artifact(p):
            return p
    for name in ("metadata.csv", "sample_metadata.csv"):
        direct = results_dir / name
        if direct.is_file() and not is_invalidated_artifact(direct):
            return direct
        parent = results_dir.parent / name
        if parent.is_file() and not is_invalidated_artifact(parent):
            return parent
    for hit in results_dir.rglob("metadata.csv"):
        if (hit.is_file() and not is_invalidated_artifact(hit)
                and not any(part in _SKIP_DIRS for part in hit.parts)):
            return hit
    return None


def inventory_results(
    results_dir: str | Path,
    *,
    metadata_csv: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(results_dir)
    manifest: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "results_dir": str(root.resolve()) if root.exists() else str(root),
        "exists": root.is_dir(),
        "files": [],
        "plottable": [],
        "standard_files": {},
        "metadata_csv": None,
        "result_summary": "",
        "warnings": [],
    }
    if not root.is_dir():
        manifest["warnings"].append(f"结果目录不存在: {root}")
        return manifest

    artifact_path = root / "artifact_manifest.json"
    if artifact_path.is_file():
        manifest["artifact_manifest"] = json.loads(artifact_path.read_text(encoding="utf-8"))
        _hydrate_compact_feature_views(manifest["artifact_manifest"], root)
    files: list[dict[str, Any]] = []
    from src.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(root)
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(root)
    for path in sorted(root.rglob("*")):
        if not path.is_file() or not is_current(path):
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        files.append(
            {
                "rel": _rel(root, path),
                "name": path.name,
                "suffix": path.suffix.lower(),
                "size": path.stat().st_size,
            }
        )
    manifest["files"] = files
    manifest.update(execution_context(root))
    if manifest["upstream_execution"] in {"failed", "aborted"}:
        manifest["warnings"].append(f"Upstream execution: {manifest['upstream_execution']}")

    names = {f["name"] for f in files}
    for logical, aliases in STANDARD_RESULT_FILES.items():
        hit = next((a for a in aliases if a in names and (
            logical != "oplsda_permutation.csv" or any(
                f["name"] == a and resolve_plot_data_file((root / f["rel"]).parent, a)
                for f in files))), None)
        manifest["standard_files"][logical] = hit
    if not manifest["standard_files"].get("embeddings.csv"):
        score = next((f for f in files if f["name"] == "scores.csv" and
                      resolve_plot_data_file((root / f["rel"]).parent, "pca_scores.csv")), None)
        if score:
            manifest["standard_files"]["embeddings.csv"] = score["name"]

    summary_path = None
    for cand in (root / "result_summary.md", root / "result_summary.txt"):
        if cand.is_file():
            summary_path = cand
            break
    if summary_path:
        try:
            manifest["result_summary"] = summary_path.read_text(encoding="utf-8")[:8000]
        except OSError:
            pass

    meta = find_metadata_csv(root, metadata_csv)
    manifest["metadata_csv"] = str(meta) if meta else None

    plottable: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    dirs = {root}
    for path in root.rglob("*"):
        if path.is_dir() and is_current(path) and not any(part in _SKIP_DIRS for part in path.parts):
            dirs.add(path)
    for data_dir in sorted(dirs, key=_dir_sort_key):
        for spec in PLOT_SPECS:
            if not plot_data_files_ready(data_dir, spec.data_files):
                continue
            key = (spec.plot_type, str(data_dir))
            if key in seen:
                continue
            seen.add(key)
            resolved = {
                name: str(resolve_plot_data_file(data_dir, name) or "")
                for name in spec.data_files
            }
            existing_png = data_dir / f"{spec.stem_prefix}.png"
            plottable.append(
                {
                    "plot_type": spec.plot_type,
                    "stem": spec.stem_prefix,
                    "title": spec.default_title,
                    "data_dir": str(data_dir),
                    "data_files": resolved,
                    "existing_png": str(existing_png) if existing_png.is_file() else None,
                }
            )
    manifest["plottable"] = plottable
    if not plottable:
        manifest["warnings"].append(
            "未找到可渲染的语义数据文件"
            "（如 pca_scores.csv / volcano_results.csv / feature_table.csv）"
        )
    return manifest


def _hydrate_compact_feature_views(manifest: dict[str, Any], root: Path) -> None:
    """Expand referenced compact views for existing consumers; keep v1-v3 inline support."""
    views = manifest.get("feature_views")
    if not isinstance(views, list):
        return
    expanded = []
    for view in views:
        if not isinstance(view, dict) or "feature_ids" in view:
            expanded.append(view)
            continue
        raw_path = view.get("provenance_path")
        source = Path(str(raw_path)) if raw_path else None
        if source and not source.is_absolute():
            source = root / source
        if source and source.is_file():
            try:
                payload = json.loads(source.read_text(encoding="utf-8"))
                candidates = payload.get("views", []) if isinstance(payload, dict) else []
                match = next((item for item in candidates if item.get("view_id") == view.get("view_id")), None)
                if isinstance(match, dict):
                    expanded.append(match)
                    continue
            except (OSError, ValueError, AttributeError):
                pass
        expanded_view = dict(view)
        for key in ("feature_ids_path", "measurement_state_path", "processing_audit_path"):
            value = expanded_view.get(key)
            if value and not Path(str(value)).is_absolute():
                expanded_view[key] = str((root / str(value)).resolve())
        expanded.append(expanded_view)
    manifest["feature_views"] = expanded
