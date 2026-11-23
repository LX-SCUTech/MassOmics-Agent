"""写报告前收集可追溯事实。数字和分组只来自已有文件，不重新计算。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from web_frontend.backend.agent_c.report_audit import (
    collect_recorded_context,
    design_audit,
    design_fact_text,
)


def _fact(
    name: str,
    value: Any,
    *,
    source: str,
    filter_text: str,
    comparison: str,
    status: str,
    notes: str = "",
) -> dict[str, Any]:
    return {
        "name": name,
        "value": value,
        "source": source,
        "filter": filter_text,
        "comparison": comparison,
        "status": status,
        "notes": notes,
    }


def _figure_input_file(results_dir: Path, fig: dict[str, Any]) -> str:
    for key in ("input_file", "data_file"):
        if fig.get(key):
            return str(fig[key])
    try:
        from web_frontend.backend.agent_c.figure_data_narrative import (
            find_plot_data_file,
            resolve_figure_plot_type,
        )
        from web_frontend.backend.plot_edit_registry import get_plot_spec

        plot_type = resolve_figure_plot_type(fig)
        spec = get_plot_spec(plot_type) if plot_type else None
        if not spec or not spec.data_files:
            return ""
        hit = find_plot_data_file(results_dir, spec.data_files[0])
        if hit is None:
            return spec.data_files[0]
        try:
            return str(hit.resolve().relative_to(results_dir.resolve())).replace("\\", "/")
        except ValueError:
            return hit.name
    except Exception:
        return ""


def _sig_filter(kv: dict[str, str]) -> tuple[str, str]:
    if not kv:
        return "摘要未写", "unverified"
    if str(kv.get("use_fdr")).lower() == "true" and kv.get("padj_threshold"):
        return f"padj<{kv['padj_threshold']}", "verified"
    if kv.get("pvalue_threshold"):
        return f"p<{kv['pvalue_threshold']}", "verified"
    return "摘要未写", "unverified"


def collect_report_facts(
    *,
    results_dir: str | Path,
    metadata_csv: str | Path | None,
    figures: list[dict[str, Any]],
    incomplete_figures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the fact store. Does not write the file and does not call a model."""
    audit = design_audit(results_dir=results_dir, metadata_csv=metadata_csv)
    kv = audit.get("kv") or {}
    source = audit.get("summary_path") or ""
    supervised = audit.get("supervised_groups") or []
    comparison = "、".join(supervised)
    sig_filter, sig_status = _sig_filter(kv)
    stats: list[dict[str, Any]] = []
    if kv.get("n_features"):
        stats.append(_fact(
            "total_features", kv["n_features"], source=source, filter_text="n_features",
            comparison=comparison, status="verified" if source else "unverified",
        ))
    if kv.get("vip_only features"):
        stats.append(_fact(
            "vip_only", kv["vip_only features"], source=source,
            filter_text=kv.get("vip_only_rule") or "摘要未写",
            comparison=comparison,
            status="verified" if kv.get("vip_only_rule") else "unverified",
        ))
    if kv.get("significant features"):
        stats.append(_fact(
            "significant_features", kv["significant features"], source=source,
            filter_text=sig_filter, comparison=comparison, status=sig_status,
        ))
    if kv.get("selected features"):
        stats.append(_fact(
            "final_selected_features", kv["selected features"], source=source,
            filter_text=kv.get("selection_rule") or "摘要未写",
            comparison=comparison,
            status="verified" if kv.get("selection_rule") else "unverified",
        ))
    completed = []
    for fig in figures:
        if fig.get("status") not in {"rendered", "copied_existing"} or not fig.get("png"):
            continue
        rel = str(fig.get("rel") or "")
        png = fig.get("png")
        if not rel and png:
            try:
                rel = str(Path(str(png)).resolve().relative_to(Path(results_dir).resolve())).replace("\\", "/")
            except ValueError:
                rel = Path(str(png)).name
        completed.append({
            "figure_id": fig.get("figure_id") or "",
            "plot_type": fig.get("plot_type") or "",
            "rel": rel,
            "status": "completed",
            "source": fig.get("source") or "",
            "comparison": comparison,
            "caption": str(fig.get("caption") or ""),
            "input_file": _figure_input_file(Path(results_dir), fig),
        })
    incomplete = []
    for fig in incomplete_figures or []:
        incomplete.append({
            "plan_figure_id": fig.get("plan_figure_id") or fig.get("figure_id") or "",
            "plot_type": fig.get("plot_type") or "",
            "status": "failed",
            "reason": fig.get("missing_reason") or "结果文件缺失",
        })
    recorded = collect_recorded_context(results_dir, kv=kv, figures=figures)
    return {
        "experiment": {
            "metadata_groups": [
                {"name": name, "n": n} for name, n in audit.get("metadata_groups") or []
            ],
            "supervised_groups": supervised,
            "original_groups": audit.get("original_groups") or [],
            "supervised_scope": kv.get("supervised_scope") or "",
            "comparison": comparison,
            "grouping_conflict": bool(audit.get("mismatch")),
        },
        "statistics": stats,
        "figures": completed,
        "incomplete_figures": incomplete,
        "design_fact": design_fact_text(audit),
        "summary_path": source,
        "roles": recorded.get("roles") or {},
        "recorded_methods": recorded.get("recorded_methods") or [],
        "validation": recorded.get("validation") or {},
        "quality": recorded.get("quality") or {},
        "boundaries": recorded.get("boundaries") or {},
        "score_variance": recorded.get("score_variance") or {},
    }


def write_report_facts(facts: dict[str, Any], output_dir: str | Path) -> Path:
    path = Path(output_dir) / "report_facts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
    facts["path"] = str(path)
    return path
