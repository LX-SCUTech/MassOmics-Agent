"""Deterministic rendering for artifact-bound MassOmics PlotSpecs."""

from __future__ import annotations

import json
import math
import os
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.artifact_manifest import ArtifactManifest
from src.massomics_adapter import adapt_plot_specs


def _inside(path: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.realpath(path), os.path.realpath(parent)]) == os.path.realpath(parent)
    except ValueError:
        return False


def _source_record(manifest: ArtifactManifest, logical_name: str) -> dict[str, Any]:
    records = {
        item["logical_name"]: item for item in manifest.to_dict().get("artifacts", [])
    }
    try:
        return records[logical_name]
    except KeyError as exc:
        raise ValueError(f"未找到逻辑产物: {logical_name}") from exc


def _load_source_table(
    spec: dict[str, Any], manifest: ArtifactManifest, run_dir: str
) -> tuple[pd.DataFrame, str]:
    record = _source_record(manifest, spec["source_artifact"])
    required_columns = set(spec["field_mapping"].values())
    if spec.get("sort_by"):
        required_columns.add(spec["sort_by"])
    source_file = spec.get("source_file") or ""
    candidates: list[tuple[pd.DataFrame, str]] = []
    for raw_path in record.get("files") or []:
        path = os.path.realpath(raw_path)
        if not _inside(path, run_dir):
            raise ValueError(f"PlotSpec 数据文件不在当前运行目录内: {path}")
        if not os.path.isfile(path) or os.path.splitext(path)[1].lower() != ".csv":
            continue
        if source_file and os.path.basename(path) != source_file:
            continue
        frame = pd.read_csv(path)
        if required_columns.issubset(frame.columns):
            candidates.append((frame, path))
    if not candidates:
        available = sorted({
            column
            for raw_path in record.get("files") or []
            if _inside(raw_path, run_dir) and os.path.isfile(raw_path)
            and os.path.splitext(raw_path)[1].lower() == ".csv"
            for column in pd.read_csv(raw_path, nrows=0).columns
        })
        missing = sorted(required_columns - set(available))
        raise ValueError(
            f"逻辑产物 {spec['source_artifact']} 的 CSV 缺少字段: {missing}"
        )
    if len(candidates) > 1:
        names = [os.path.basename(path) for _, path in candidates]
        raise ValueError(f"逻辑产物无法唯一匹配 PlotSpec 数据表: {names}")
    return candidates[0]


def _numeric(frame: pd.DataFrame, column: str) -> pd.Series:
    values = pd.to_numeric(frame[column], errors="coerce")
    if not values.notna().any():
        raise ValueError(f"作图字段没有可用数值: {column}")
    return values


def _transform(values: pd.Series, expression: str) -> pd.Series:
    sign = -1.0 if "=-log10" in expression else 1.0
    return sign * np.log10(values.where(values > 0))


def _apply_axis_transform(values: pd.Series, axis: str, transforms: list[str]) -> pd.Series:
    expression = next((item for item in transforms if item.startswith(f"{axis}=")), "")
    return _transform(values, expression) if expression else values


def _threshold(thresholds: dict[str, float], names: list[str]) -> float | None:
    for name in names:
        if name in thresholds:
            return thresholds[name]
    return None


def _render_xy(ax, spec: dict[str, Any], frame: pd.DataFrame) -> dict[str, Any]:
    if spec.get("sort_by"):
        frame = frame.sort_values(
            spec["sort_by"], ascending=spec.get("sort_order", "asc") == "asc"
        )
    if spec.get("limit") is not None:
        frame = frame.head(spec["limit"])
    mapping = spec["field_mapping"]
    raw_y = _numeric(frame, mapping["y"])
    y = _apply_axis_transform(raw_y, "y", spec["transforms"])
    if spec["chart_type"] == "bar":
        valid = y.notna() & np.isfinite(y)
        row_limit = int(spec.get("limit") or 50)
        derived: dict[str, Any] = {"plotted_point_count": int(min(valid.sum(), row_limit))}
        labels = frame.loc[valid, mapping["x"]].astype(str).head(row_limit)
        values = y.loc[valid].head(row_limit)
        ax.bar(labels, values, color="#3274A1")
        ax.tick_params(axis="x", rotation=45)
        ax.set_xlabel(mapping["x"])
        ax.set_ylabel(mapping["y"])
        return derived

    raw_x = _numeric(frame, mapping["x"])
    x = _apply_axis_transform(raw_x, "x", spec["transforms"])
    valid = x.notna() & y.notna() & np.isfinite(x) & np.isfinite(y)
    derived = {"plotted_point_count": int(valid.sum())}
    if spec["chart_type"] == "volcano":
        p_limit = _threshold(spec["thresholds"], [mapping["y"], "adjusted_p", "p_value", "p"])
        fc_limit = _threshold(spec["thresholds"], ["abs_log2_fc", "abs_x"])
        significant = pd.Series(False, index=frame.index)
        if p_limit is not None:
            significant |= raw_y <= p_limit
        if p_limit is not None and fc_limit is not None:
            significant = (raw_y <= p_limit) & (raw_x.abs() >= fc_limit)
        colors = np.where(significant.loc[valid], "#C43C39", "#6B7280")
        ax.scatter(x.loc[valid], y.loc[valid], c=colors, alpha=0.78, s=28, edgecolors="none")
        if p_limit is not None and "y=-log10(y)" in spec["transforms"] and p_limit > 0:
            ax.axhline(-math.log10(p_limit), color="#444444", linestyle="--", linewidth=1)
        if fc_limit is not None:
            ax.axvline(fc_limit, color="#444444", linestyle="--", linewidth=1)
            ax.axvline(-fc_limit, color="#444444", linestyle="--", linewidth=1)
        derived["significant_count"] = int((significant & valid).sum())
    else:
        ax.scatter(x.loc[valid], y.loc[valid], color="#3274A1", alpha=0.78, s=28, edgecolors="none")
    ax.set_xlabel(mapping["x"])
    ax.set_ylabel(mapping["y"])
    return derived


def _render_heatmap(ax, spec: dict[str, Any], frame: pd.DataFrame) -> dict[str, Any]:
    mapping = spec["field_mapping"]
    values = _numeric(frame, mapping["value"])
    prepared = frame.assign(__plot_value=values).dropna(subset=["__plot_value"])
    matrix = prepared.pivot_table(
        index=mapping["row"], columns=mapping["column"], values="__plot_value", aggfunc="mean"
    )
    if matrix.empty:
        raise ValueError("热图没有可绘制的数值矩阵")
    image = ax.imshow(matrix.to_numpy(), aspect="auto", cmap="viridis")
    ax.set_yticks(range(len(matrix.index)), labels=[str(item) for item in matrix.index])
    ax.set_xticks(range(len(matrix.columns)), labels=[str(item) for item in matrix.columns], rotation=45)
    ax.figure.colorbar(image, ax=ax, fraction=0.046, pad=0.04)
    return {"matrix_rows": len(matrix.index), "matrix_columns": len(matrix.columns)}


def render_plot_specs(
    specs: list[dict[str, Any]], *, manifest: ArtifactManifest, run_dir: str
) -> dict[str, Any]:
    """Render validated PlotSpecs and persist facts derived from their source tables."""
    normalized = adapt_plot_specs({"plot_specs": specs})
    visualization_dir = os.path.join(os.path.abspath(run_dir), "visualizations")
    os.makedirs(visualization_dir, exist_ok=True)
    facts: list[dict[str, Any]] = []
    for spec in normalized:
        frame, source_path = _load_source_table(spec, manifest, run_dir)
        figure, ax = plt.subplots(figsize=(8, 5.5), constrained_layout=True)
        try:
            if spec["chart_type"] == "heatmap":
                derived = _render_heatmap(ax, spec, frame)
            else:
                derived = _render_xy(ax, spec, frame)
            ax.set_title(spec["title"] or spec["plot_id"])
            output_path = os.path.join(visualization_dir, spec["output_file"])
            figure.savefig(output_path, dpi=160, facecolor="white")
        finally:
            plt.close(figure)
        manifest.publish(
            [spec["plot_id"]], producer_stage="visualization", tool_name="plot_spec_renderer",
            output_dir=visualization_dir, structured={"files_created": [output_path]},
        )
        facts.append({
            "plot_id": spec["plot_id"],
            "chart_type": spec["chart_type"],
            "source_artifact": spec["source_artifact"],
            "source_file": source_path,
            "source_row_count": int(len(frame)),
            "source_columns": list(frame.columns),
            "field_mapping": spec["field_mapping"],
            "transforms": spec["transforms"],
            "thresholds": spec["thresholds"],
            "sort_by": spec.get("sort_by", ""),
            "sort_order": spec.get("sort_order", "asc"),
            "limit": spec.get("limit"),
            "statistical_method": spec["statistical_method"],
            "derived_facts": derived,
            "output_file": output_path,
            "caption": spec["caption"],
            "evidence_refs": spec["evidence_refs"],
        })
    facts_path = os.path.join(visualization_dir, "plot_facts.json")
    with open(facts_path, "w", encoding="utf-8") as facts_file:
        json.dump({"schema_version": 1, "plots": facts}, facts_file, ensure_ascii=False, indent=2)
    return {"plots": facts, "plot_facts_path": facts_path}
