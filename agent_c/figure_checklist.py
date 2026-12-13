"""Agent C Phase 1：对照方案 Figure 蓝图输出缺数据 checklist。"""
from __future__ import annotations

from typing import Any


def observed_anova_volcano_evidence(data_dir, config=None):
    """Prove an omnibus ANOVA has no binary effect; never invent a contrast."""
    import hashlib
    import json
    from pathlib import Path

    import numpy as np
    import pandas as pd

    config = config or {}
    if any(config.get(key) for key in ("effect_field", "x_field", "effect_column", "x_column", "field_mapping")):
        return None
    root = Path(data_dir).resolve()
    audit_path = root / "method_audit.json"
    table_path = root / "differential_feature_table.csv"
    try:
        audit = json.loads(audit_path.read_text())
        details = audit.get("differential_statistics") or {}
        groups = audit.get("levels_y")
        counts = audit.get("counts") or {}
        if (audit.get("function") != "run_ropls_plsda"
                or details.get("effective_test_method") != "one_way_anova"
                or not isinstance(groups, list) or len(set(groups)) < 3
                or counts.get("n_groups") != len(groups)
                or details.get("group1") is not None or details.get("group2") is not None):
            return None
        table = pd.read_csv(table_path, dtype={"feature_id": str})
        if (not len(table) or len(table) != counts.get("n_features")
                or not {"feature_id", "log2fc", "pvalue", "padj"} <= set(table)
                or table.feature_id.isna().any() or not table.feature_id.is_unique):
            return None
        # Only genuine omitted effects qualify. Corrupt strings/infinities and
        # finite effects remain failures or render normally.
        if not table.log2fc.isna().all():
            return None
        for column in ("pvalue", "padj"):
            values = pd.to_numeric(table[column], errors="coerce")
            if not np.isfinite(values).all() or not values.between(0, 1).all():
                return None
        return {"kind": "omnibus_anova_without_binary_effect", "groups": groups,
                "n_features": len(table), "producer_dir": str(root),
                "audit_source": str(audit_path), "statistics_source": str(table_path),
                "audit_sha256": hashlib.sha256(audit_path.read_bytes()).hexdigest(),
                "statistics_sha256": hashlib.sha256(table_path.read_bytes()).hexdigest()}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def is_observed_score_inapplicable(figure: dict[str, Any]) -> bool:
    """Validate source-proven score/omnibus inapplicability, retaining legacy API."""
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
    if figure.get("plot_type") == "volcano":
        evidence = observed_anova_volcano_evidence(figure.get("data_dir") or "",
                                                  figure.get("plot_config_hint"))
        return evidence is not None and evidence == figure.get("semantic_audit")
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


def checklist_from_jobs(
    jobs: list[dict[str, Any]],
    *,
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """从 match_figures 的 jobs 汇总就绪/缺失状态。"""
    ready: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    not_applicable: list[dict[str, Any]] = []
    for job in jobs:
        entry = {
            "figure_id": job.get("figure_id"),
            "plot_type": job.get("plot_type"),
            "source_step": job.get("source_step") or 0,
            "source_files": list(job.get("source_files") or []),
            "status": job.get("status"),
            "missing_reason": job.get("missing_reason") or "",
            "reference_panel": job.get("reference_panel") or "",
        }
        if is_observed_score_inapplicable(job):
            not_applicable.append(entry)
        elif job.get("status") in {"ready", "rendered", "copied_existing"} and not job.get("missing_reason"):
            ready.append(entry)
        else:
            missing.append(entry)
    repro = (plan or {}).get("reproduction_target") or {}
    return {
        "n_total": len(jobs),
        "n_ready": len(ready),
        "n_missing": len(missing),
        "n_not_applicable": len(not_applicable),
        "not_applicable": not_applicable,
        "ready": ready,
        "missing": missing,
        "reproduction_target": repro,
        "requirements": list((plan or {}).get("figure_requirements") or []),
        "completion_rate": round(len(ready) / (len(jobs) - len(not_applicable)), 3)
        if len(jobs) > len(not_applicable) else 0.0,
    }


def format_checklist_markdown(
    checklist: dict[str, Any],
    *,
    language: str = "zh",
) -> str:
    """生成用户可读的补齐指引（SSE / 报告）。"""
    zh = (language or "zh").lower().startswith("zh")
    lines: list[str] = []
    repro = checklist.get("reproduction_target") or {}
    if repro.get("short_title") or repro.get("recipe_id"):
        title = repro.get("short_title") or repro.get("recipe_id")
        lines.append(
            f"📋 **论文复现 Figure checklist** — {title}"
            + (f"（DOI `{repro.get('doi')}`）" if repro.get("doi") else "")
        )
    else:
        lines.append("📋 **Figure 数据 checklist**（对照 Agent A 蓝图）")
    n_ready = checklist.get("n_ready") or 0
    n_total = checklist.get("n_total") or 0
    lines.append(f"- 就绪：**{n_ready}/{n_total}** 张可出图")
    lines.append("")

    for item in checklist.get("not_applicable") or []:
        lines.append(f"- {'不适用' if zh else 'Not applicable'}：{item.get('figure_id')}；{item.get('missing_reason')}")

    for requirement in checklist.get("requirements") or []:
        if requirement.get("applicability") in {"blocked", "not_applicable"}:
            lines.append(f"- 参考表达适用性：{requirement.get('reference_panel') or requirement.get('name')}："
                         f"{requirement.get('applicability')}；{requirement.get('reason') or ''}")

    missing = checklist.get("missing") or []
    if not missing:
        rendered = all(item.get("status") in {"rendered", "copied_existing"} for item in checklist.get("ready", []))
        lines.append(("✅ 适用作图任务均已生成。" if rendered else "✅ 方案中的图均已有对应数据文件，可继续渲染。")
                     if zh else "All applicable figure jobs are accounted for.")
        return "\n".join(lines)

    lines.append("⚠️ **未完成图件及原因**：" if zh else "**Incomplete figures and reasons:**")
    for item in missing[:12]:
        fid = item.get("figure_id") or "Figure"
        pt = item.get("plot_type") or "?"
        step = item.get("source_step") or "?"
        sfiles = ", ".join(item.get("source_files") or []) or "（见 PlotSpec）"
        reason = item.get("missing_reason") or ""
        lines.append(f"- **{fid}** `{pt}`：Step {step} → 需要 `{sfiles}`")
        if reason:
            lines.append(f"  - {reason}")
    if len(missing) > 12:
        lines.append(f"- … 另有 {len(missing) - 12} 项")

    lines.append("")
    if zh:
        lines.append(
            "**建议操作**：\n"
            "1. 核对未完成图件的输入来源、必要字段和样本角色；\n"
            "2. 已有数据但渲染失败时修复绘图，不重复上游分析；\n"
            "3. 缺实测数据时保留限制，由分析智能体决定是否采用有依据的替代表达。"
        )
    return "\n".join(lines)


def merge_repro_and_plan_checklist(
    plan_checklist: dict[str, Any],
    repro_checklist: dict[str, Any] | None,
) -> dict[str, Any]:
    """合并 plan jobs checklist 与 repro recipe 文件级 checklist。"""
    if not repro_checklist:
        return plan_checklist
    merged = dict(plan_checklist)
    merged["repro_file_checklist"] = repro_checklist
    merged["n_repro_ready_figures"] = repro_checklist.get("n_ready_figures")
    merged["n_repro_total_figures"] = repro_checklist.get("n_total_figures")
    merged["repro_missing_files"] = repro_checklist.get("missing") or []
    return merged


__all__ = [
    "checklist_from_jobs",
    "format_checklist_markdown",
    "merge_repro_and_plan_checklist",
]
