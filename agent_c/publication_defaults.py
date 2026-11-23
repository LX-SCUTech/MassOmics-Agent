"""Deterministic C-side presentation defaults; explicit plan choices always win."""

from __future__ import annotations

from copy import deepcopy


def publication_config(plot_type: str, hint: dict | None = None) -> dict:
    defaults = {}
    if plot_type in {"pca", "plsda", "oplsda"}:
        defaults = {
            "publication_style": True,
            # Descriptive bivariate-t group ellipse from R ggplot2::stat_ellipse;
            # no global Gaussian contour by default. Explicit "hull" hints win.
            "score_region": {"global": "none", "groups": "ellipse_t", "level": 0.95, "padding_points": 5},
            "show_sample_labels": True,
            "sample_label_mode": "auto",
            "score_aspect": 1.5,
            "figure_size": [7.1, 4.0],
            "font_size": {"title": 11, "axis": 9, "legend": 8, "label": 8},
            "marks": {"size": 34, "opacity": 0.95},
            "legend_title": "Group" if plot_type == "pca" else "Analysis group",
        }
    elif plot_type == "annotated_heatmap":
        defaults = {
            "annotation_scope": "all_selected",
            "row_label": "feature_id",
            "display_top_n": 30,
            "page_size": 35,
            "sample_group_bar": True,
        }
    elif plot_type in {"annotated_network", "chemical_class_bar"}:
        defaults = {"publication_style": True, "classification_level": "category"}
        if plot_type == "annotated_network":
            defaults.update(
                focus_metric="auto",
                focus_top_n=8,
                max_structures=4,
                show_class_distribution=False,
                figure_size=[7.2, 5.5],
                require_structures=False,
            )
    merged = deepcopy(defaults)
    for key, value in (hint or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(deepcopy(value))
        else:
            merged[key] = deepcopy(value)
    if plot_type in {"pca", "plsda", "oplsda"} and "show_sample_labels" in (hint or {}) and "sample_label_mode" not in (hint or {}):
        # A user's explicit boolean retains its meaning over the automatic default.
        merged["sample_label_mode"] = "all" if hint["show_sample_labels"] else "none"
    if merged.get("color_type") == "quantitative" and "publication_style" not in (hint or {}):
        # The categorical publication panel has no continuous-color legend contract.
        merged["publication_style"] = False
    if plot_type in {"pca", "plsda"} and not any(
        key in (hint or {}) for key in ("score_style", "publication_style", "score_region")
    ):
        # New score figures use the Web-selectable layout; explicitly requested
        # scientific publication regions retain their existing rendering path.
        merged["score_style"] = "simca"
    return merged


def publication_plan(parsed: dict) -> dict:
    plan = deepcopy(parsed)
    for figure in plan.get("required_visualization", []):
        kind = figure.get("plot_type", "")
        if kind in {"pca", "plsda", "oplsda", "annotated_heatmap", "annotated_network", "chemical_class_bar"}:
            figure["plot_config_hint"] = publication_config(kind, figure.get("plot_config_hint"))
    return plan
