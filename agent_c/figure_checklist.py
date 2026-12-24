"""旧报告使用的得分图和丰度图适用性判断。"""
from __future__ import annotations

from typing import Any


def is_observed_score_inapplicable(figure: dict[str, Any]) -> bool:
    """Validate legacy score and feature-abundance omissions."""
    import hashlib
    from pathlib import Path

    if figure.get("status") != "not_applicable" or not figure.get("missing_reason"):
        return False
    if figure.get("plot_type") == "feature_abundance":
        import pandas as pd
        from agent_c.feature_abundance import significant_feature_ids

        audit = figure.get("semantic_audit") or {}
        source = Path(str(audit.get("selection_file") or "")).resolve()
        try:
            if source != (Path(figure["data_dir"]) / "differential_feature_table.csv").resolve():
                return False
            if hashlib.sha256(source.read_bytes()).hexdigest() != audit.get("statistics_sha256"):
                return False
            return not significant_feature_ids(pd.read_csv(source, dtype={"feature_id": str}),
                                               threshold=audit["padj_threshold"])
        except (OSError, ValueError, TypeError, KeyError):
            return False
    if figure.get("plot_type") not in {"pca", "plsda"}:
        return False
    audit = figure.get("semantic_audit") or {}
    axes = audit.get("available_score_axes")
    if (audit.get("n_score_components") != 1 or not isinstance(axes, list)
            or len(axes) != 1 or not figure.get("missing_reason")):
        return False
    source = Path(str(audit.get("score_source") or ""))
    try:
        producer = figure.get("data_dir")
        if not producer or source.resolve() != (Path(producer) / f"{figure['plot_type']}_scores.csv").resolve():
            return False
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != audit.get("score_source_sha256"):
            return False
        from agent_c.plotting.plot_renderer import load_score_matrix

        scores, _, actual_axes = load_score_matrix(source)
        return scores.shape[1] == 1 and actual_axes == axes
    except (OSError, ValueError, TypeError):
        return False
