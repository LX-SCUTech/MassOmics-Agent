"""03 differential：差异特征筛选（FDR + FC 规则），与 step9 谱图提取职责分开。

一次运行 = 一个显式比较（``contrast_id``）。本模块：

1. 读入特征×样本矩阵（`feature_table` 或带 schema 的 `quantitative_matrix`）与
   metadata 角色，**只**使用 ``Role == "sample"`` 且属于该比较的样本；
2. 调用 step8 既有计算 :func:`~src.tools.step8_statistical_analysis._ropls_differential_stats`
   得到统计量、原始 p、BH-FDR（来自既有 ``_bh_fdr``）与效应量，再用既有
   :func:`~src.tools.step8_statistical_analysis._significance` 生成筛选标签。
   本模块不实现 t/Mann-Whitney/ANOVA 或 FDR 算法；
3. 写全量统计表（**所有**可统计特征，含未入选者作背景）、筛选子集、上下调子集
   和带显式比较/FC/FDR/阈值的方法审计。

显式契约（任一缺失即报错，不做隐式默认）：

- ``contrast_id``：比较身份，例如 ``"Treatment_vs_Control"``；
- ``fc_definition``：两组可使用 ``"log2_mean_ratio"`` 或 ``"difference_of_transformed_means"``；
  后者须在 ``contrast`` 说明变换尺度。多组必须使用 ``"not_applicable"`` 并关闭 FC 阈值；
- ``fdr_method``：``"benjamini_hochberg"``（既有 BH 实现）或 ``"none"``
  （``use_fdr=False`` 时仅允许用原始 p 阈值）；
- ``pvalue_threshold`` / ``padj_threshold`` / ``log2fc_threshold`` 与
  ``use_fc_threshold`` 必须显式给出。

step9（差异谱图提取）只把筛选结果按 feature_id 映射到 MGF，不执行筛选；本模块
不读 MGF，也不生成任何谱图。

状态语义
--------
``significant`` 是真实的显式规则结果。``not_significant`` 表示该特征已进入检验但
未达阈值。``untestable`` 表示上游单变量后端没有返回可用统计（例如某组样本不足），
必须与“不显著”区分：这类特征仍保留在全量背景中，但**从不**算作入选。全部特征
未入选时仍写合法零命中表（仅表头 + 全量背景）。
"""
from __future__ import annotations

import json
import os
from typing import Any

import numpy as np
import pandas as pd

FC_DEFINITIONS = ("log2_mean_ratio", "difference_of_transformed_means", "not_applicable")
FDR_METHODS = {"benjamini_hochberg": "BH (existing step8 _bh_fdr; equivalent to R p.adjust(method='fdr'))",
               "none": "no multiplicity correction; raw p threshold only"}
TEST_METHODS = ("welch_t", "mannwhitney_u", "one_way_anova")
SELECTION_RULES = ("statistics", "statistics_and_vip")
STATUS_COLUMNS = ("significant", "not_significant", "untestable")
AUDIT_FILE = "differential_selection_audit.json"
STATISTICS_FILE = "differential_selection_statistics.csv"
SELECTED_FILE = "differential_selection_selected.csv"
UP_FILE = "differential_selection_up.csv"
DOWN_FILE = "differential_selection_down.csv"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_fc_contract(test_method, fc_definition, use_fc_threshold, group_count=0):
    if test_method == "one_way_anova" or group_count >= 3:
        _require(fc_definition == "not_applicable" and use_fc_threshold is False,
                 "Multi-group comparisons require fc_definition='not_applicable' and use_fc_threshold=false")
    elif fc_definition == "not_applicable":
        _require(use_fc_threshold is False, "fc_definition='not_applicable' requires use_fc_threshold=false")


def _validate_request(*, contrast_id: Any, fc_definition: Any, fdr_method: Any,
                      contrast: Any, use_fdr: Any, use_fc_threshold: Any,
                      pvalue_threshold: float, padj_threshold: float,
                      log2fc_threshold: float, test_method: str,
                      selection_rule: str, vip_threshold: float, vip_strict: bool) -> None:
    _require(isinstance(contrast_id, str) and contrast_id.strip(),
             "contrast_id must be an explicit non-empty identifier")
    _require(fc_definition in FC_DEFINITIONS,
             f"fc_definition must be one of {FC_DEFINITIONS}; got {fc_definition!r}")
    _require(fdr_method in FDR_METHODS,
             f"fdr_method must be one of {tuple(FDR_METHODS)}; got {fdr_method!r}")
    _require(isinstance(contrast, str) and contrast.strip(),
             "contrast must be an explicit string naming the two (or more) group levels")
    _require(fdr_method == "benjamini_hochberg" if use_fdr else fdr_method == "none",
             "use_fdr and fdr_method disagree: use_fdr=True requires fdr_method='benjamini_hochberg', "
             "use_fdr=False requires fdr_method='none'")
    _require(isinstance(use_fc_threshold, bool),
             "use_fc_threshold must be an explicit True/False")
    _require(test_method in TEST_METHODS,
             f"test_method must be one of {TEST_METHODS}; got {test_method!r}")
    validate_fc_contract(test_method, fc_definition, use_fc_threshold)
    _require(selection_rule in SELECTION_RULES,
             f"selection_rule must be one of {SELECTION_RULES}; got {selection_rule!r}")
    for name, value in (("pvalue_threshold", pvalue_threshold),
                        ("padj_threshold", padj_threshold)):
        _require(isinstance(value, (int, float)) and 0 < float(value) <= 1,
                 f"{name} must be an explicit threshold in (0, 1]")
    _require(isinstance(log2fc_threshold, (int, float)) and float(log2fc_threshold) >= 0,
             "log2fc_threshold must be an explicit non-negative threshold")
    _require(isinstance(vip_threshold, (int, float)), "vip_threshold must be numeric")
    _require(isinstance(vip_strict, bool), "vip_strict must be a bool")


def _comparison_samples(role_frame: pd.DataFrame, sample_cols: list[str],
                        comparison_groups: list[str] | None,
                        test_method: str, fc_definition: str, use_fc_threshold: bool) -> tuple[list[str], list[str]]:
    """返回（比较样本列, 该比较的分析组，按字母序）。QC/blank 永不进入比较。"""
    bio = role_frame.loc[role_frame["Role"] == "sample"]
    if comparison_groups is not None:
        _require(isinstance(comparison_groups, (list, tuple)) and len(comparison_groups) >= 2,
                 "comparison_groups must list at least two biological groups")
        missing = [g for g in comparison_groups if g not in set(bio["Group"])]
        _require(not missing, f"comparison_groups not present among Role=='sample' metadata: {missing}")
        bio = bio.loc[bio["Group"].isin(comparison_groups)]
    levels = sorted(bio["Group"].unique().tolist())
    validate_fc_contract(test_method, fc_definition, use_fc_threshold, len(levels))
    _require(len(levels) >= 2, "the declared comparison has fewer than two biological groups")
    if len(levels) == 2:
        _require(test_method != "one_way_anova", "one_way_anova requires >=3 comparison groups")
    else:
        _require(test_method == "one_way_anova",
                 "comparisons with >=3 groups require test_method='one_way_anova'")
    selected = set(bio["Sample"])
    columns = [c for c in sample_cols if c in selected]
    _require(bool(columns), "no feature-table sample column matches the declared comparison")
    return columns, levels


def selection_status(pvalue, significant) -> np.ndarray:
    """逐特征状态：``untestable``（无可用统计）/ ``significant`` / ``not_significant``。

    未检验不是“不显著”：它不进入 BH 家族，也永远不进入入选集合。
    """
    pvalue = np.asarray(pvalue, dtype=float)
    significant = np.asarray(significant, dtype=bool)
    return np.where(~np.isfinite(pvalue), "untestable",
                    np.where(significant, "significant", "not_significant"))


def summarize_selection(feature_ids, status, selected) -> dict[str, Any]:
    """由状态生成审计计数，并列出未检验特征（背景仍保留）。"""
    feature_ids = [str(value) for value in feature_ids]
    status = np.asarray(status)
    selected = np.asarray(selected, dtype=bool)
    return {
        "n_significant": int(np.count_nonzero(status == "significant")),
        "n_not_significant": int(np.count_nonzero(status == "not_significant")),
        "n_untestable": int(np.count_nonzero(status == "untestable")),
        "untestable_feature_ids": [f for f, s in zip(feature_ids, status) if s == "untestable"],
        "n_selected": int(np.count_nonzero(selected)),
        "selected_features_are_testable": bool(np.all(status[selected] == "significant")),
        "all_features_retained_in_background": True,
    }


def _ordered_subset(frame: pd.DataFrame) -> pd.DataFrame:
    """确定顺序：padj 升序、|fc| 降序、feature_id（同型重复运行得到相同顺序）。"""
    if frame.empty:
        return frame.reset_index(drop=True)
    out = frame.assign(_absfc=np.abs(pd.to_numeric(frame["fc"], errors="coerce")))
    out = out.sort_values(["padj", "_absfc", "feature_id"], ascending=[True, False, True],
                          na_position="last")
    return out.drop(columns=["_absfc"]).reset_index(drop=True)


def _vip_evidence(input_dir, vip_input_dir, upstream, *, feature_ids, sample_ids,
                  levels, contrast_id):
    """Read actual model VIPs, keeping the matrix and model as separate inputs."""
    from pathlib import Path
    from src.measurement_provenance import load_feature_views
    from src.annotation_contracts import normalize_annotations
    from src.table_contracts import read_table

    if vip_input_dir:
        root = Path(vip_input_dir)
        views = [v for v in load_feature_views(root) if v.get("kind") == "statistics_input"]
        _require(len(views) == 1, "vip_input_dir requires one real statistics_input view")
        view = views[0]
        namespaces = {v.get("feature_namespace") for v in upstream if v.get("feature_namespace")}
        _require(len(namespaces) == 1 and view.get("feature_namespace") in namespaces,
                 "VIP and differential matrix feature_namespace mismatch or unavailable")
        _require(set(sample_ids) <= set(view.get("sample_ids") or []),
                 "VIP model sample identities do not cover the declared comparison")
        audit_path = root / "statistics_supervised_adapter.json"
        _require(audit_path.is_file(), "VIP input requires a completed supervised adapter audit")
        adapter = json.loads(audit_path.read_text(encoding="utf-8"))
        _require(adapter.get("status") == "ok" and adapter.get("contrast_id") == contrast_id,
                 "VIP model contrast_id mismatch or model execution is incomplete")
        method_path = root / "method_audit.json"
        _require(method_path.is_file(), "VIP input requires the actual model method_audit.json")
        method = json.loads(method_path.read_text(encoding="utf-8"))
        declared_groups = [method[key] for key in ("levels_y", "model_group_order", "comparison_groups")
                           if method.get(key) is not None]
        _require(bool(declared_groups) and all(set(groups) == set(levels) for groups in declared_groups),
                 "VIP model groups differ from the differential comparison")
        # Use all fitted VIPs; a thresholded subset cannot support a lower downstream cutoff.
        path = root / "statistical_analysis_simca_result.csv"
        _require(path.is_file(), "VIP input requires the model's full VIP statistics table")
        table = normalize_annotations(read_table(path))
        _require(set(table.feature_id) == set(view.get("feature_ids") or []),
                 "VIP table feature identities differ from its actual model input view")
        _require(set(table.feature_id) <= set(feature_ids), "VIP features are outside the differential matrix")
    else:
        candidates = [v for v in upstream if v.get("kind") == "vip_selected"]
        _require(len(candidates) == 1 and candidates[0].get("path")
                 and os.path.isfile(candidates[0]["path"]),
                 "selection_rule='statistics_and_vip' requires a real upstream vip_selected view "
                 "or explicit vip_input_dir; no VIP-based rule is executed without VIP")
        path = Path(candidates[0]["path"])
        table = normalize_annotations(read_table(path))
    vip_columns = [name for name in table if str(name).casefold() == "vip"]
    _require(len(vip_columns) == 1, "upstream VIP table requires one vip column")
    _require(not table.feature_id.duplicated().any(), "upstream VIP feature ids are duplicated")
    mapping = dict(zip(table.feature_id.astype(str), pd.to_numeric(table[vip_columns[0]], errors="raise")))
    return np.array([mapping.get(str(f), np.nan) for f in feature_ids], dtype=float), str(path)


def select_differential_features(
    input_dir: str,
    output_dir: str,
    *,
    metadata_csv: str,
    contrast_id: str,
    fc_definition: str,
    fdr_method: str,
    contrast: str,
    test_method: str,
    use_fdr: bool,
    use_fc_threshold: bool,
    pvalue_threshold: float,
    padj_threshold: float,
    log2fc_threshold: float,
    selection_rule: str = "statistics",
    comparison_groups: list[str] | None = None,
    vip_threshold: float = 1.0,
    vip_strict: bool = False,
    transform_method: str = "log2p1",
    intensity_scale: str = "unknown",
    input_type: str = "feature_table",
    matrix_schema: dict | None = None,
    vip_input_dir: str | None = None,
) -> dict[str, Any]:
    """按显式规则筛选差异特征，写出全量背景与筛选标签。

    ``selection_rule="statistics_and_vip"`` 可通过 ``vip_input_dir`` 读取独立
    监督模型的完整VIP表，校验namespace、样本、比较编号和分组；也兼容同目录
    feature view明确提供的 ``vip_selected``。缺少真实VIP时直接报错，
    绝不在缺少 VIP 时伪造 VIP 或不声不响地只执行统计规则。

    ``fc_definition="log2_mean_ratio"`` 需要线性强度源（``intensity_scale`` 或
    上游 view 声明线性），否则拒绝，避免把 log 空间均值差冒充几何均值比。
    """
    _validate_request(
        contrast_id=contrast_id, fc_definition=fc_definition, fdr_method=fdr_method,
        contrast=contrast, use_fdr=use_fdr, use_fc_threshold=use_fc_threshold,
        pvalue_threshold=pvalue_threshold, padj_threshold=padj_threshold,
        log2fc_threshold=log2fc_threshold, test_method=test_method,
        selection_rule=selection_rule, vip_threshold=vip_threshold, vip_strict=vip_strict)
    _require(not vip_input_dir or selection_rule == "statistics_and_vip",
             "vip_input_dir is only consumed by selection_rule='statistics_and_vip'")
    from src.measurement_provenance import load_feature_views
    from src.table_contracts import sample_name
    from src.tools import step8_statistical_analysis as s8

    os.makedirs(output_dir, exist_ok=True)
    _require(os.path.isfile(metadata_csv), f"metadata_csv not found: {metadata_csv}")
    audit: dict[str, Any] = {
        "contrast_id": str(contrast_id), "contrast": str(contrast),
        "input_dir": str(input_dir), "output_dir": str(output_dir),
        "metadata_csv": str(metadata_csv), "input_type": input_type,
        "fc_definition": fc_definition, "fdr_method": fdr_method,
        "fdr_method_implementation": FDR_METHODS[fdr_method],
        "test_method": test_method, "use_fdr": bool(use_fdr),
        "use_fc_threshold": bool(use_fc_threshold),
        "thresholds": {"pvalue": float(pvalue_threshold), "padj": float(padj_threshold),
                       "abs_log2fc": float(log2fc_threshold)},
        "selection_rule": selection_rule,
        "step9_spectrum_extraction_performed": False,
        "computes_own_statistics": False,
        "statistics_implementation": "src.tools.step8_statistical_analysis._ropls_differential_stats",
        "significance_implementation": "src.tools.step8_statistical_analysis._significance",
    }

    frame = s8._load_feature_table(input_dir, input_type, matrix_schema, metadata_csv)
    sample_cols = [str(c) for c in frame.attrs["sample_columns"]]
    roles, _ = s8._load_metadata_roles(metadata_csv)
    role_frame = roles.assign(Sample=roles["Sample"].map(sample_name))
    _require(not role_frame["Sample"].duplicated().any(), "metadata sample identities are duplicated")
    columns, levels = _comparison_samples(
        role_frame, sample_cols,
        list(comparison_groups) if comparison_groups else None,
        test_method, fc_definition, use_fc_threshold,
    )
    if len(levels) == 2:
        _require(levels[0] in contrast and levels[1] in contrast,
                 f"contrast must name both compared levels {levels}; got {contrast!r}")
    else:
        _require(all(level in contrast for level in levels),
                 f"contrast must name every compared level {levels}; got {contrast!r}")
    if fc_definition == "difference_of_transformed_means":
        _require("transform" in contrast or transform_method in contrast,
                 "fc_definition='difference_of_transformed_means' requires the contrast to "
                 "declare the transform scale of the effect size")

    raw = frame[columns].to_numpy(dtype=float)
    _require(np.isfinite(raw).all(),
             "input matrix contains missing/non-finite values; preprocess explicitly first")
    transform_history = f"{transform_method}"
    upstream = load_feature_views(input_dir)
    for view in upstream:
        declared = str(view.get("transform_method") or "")
        if declared and declared != transform_method:
            raise ValueError(
                f"upstream feature view declares transform_method={declared!r} but the request "
                f"says {transform_method!r}; convert once, never re-transform")
        if view.get("transform_history"):
            transform_history = str(view["transform_history"])
    _require(transform_method in {"log2p1", "log10", "none"},
             f"unsupported transform_method {transform_method!r}")
    transformed = s8._ropls_transform(raw, transform_method)
    groups = role_frame.set_index("Sample")["Group"].reindex(columns).to_numpy()

    vip = None
    vip_source = None
    if selection_rule == "statistics_and_vip":
        vip, vip_source = _vip_evidence(
            input_dir, vip_input_dir, upstream, feature_ids=frame.feature_id.astype(str).tolist(),
            sample_ids=columns, levels=levels, contrast_id=contrast_id)

    linear_scale = False
    zero_cells = int(np.count_nonzero(raw == 0))
    if fc_definition == "log2_mean_ratio":
        declared_scale = str(intensity_scale or "unknown").lower()
        if not any(t in declared_scale for t in ("linear", "raw intensity", "peak area")):
            raise ValueError(
                "fc_definition='log2_mean_ratio' requires a linear intensity source; pass "
                "intensity_scale='linear peak area' or declare it upstream (no implicit log2FC)")
        # A nonzero value in a real two-group comparison cannot yield a zero group mean, so the
        # existing ratio-consistency check in _ropls_differential_stats still guards every
        # feature; zero values themselves are neither imputed nor given a pseudocount.
        linear_scale = True
    effect_size_method = ("log2_mean_ratio" if fc_definition == "log2_mean_ratio"
                          else "legacy")

    stat, pvalue, padj, effect = s8._ropls_differential_stats(
        transformed, groups, test_method=test_method,
        raw=raw if linear_scale else None,
        effect_size_method=effect_size_method, linear_scale=linear_scale)
    if fc_definition == "not_applicable":
        effect = np.full_like(pvalue, np.nan, dtype=float)
    if fdr_method == "none":
        padj_filled = np.full_like(pvalue, np.nan)
    else:
        padj_filled = padj
    significant = s8._significance(
        pvalue, padj_filled, effect if use_fc_threshold else np.full_like(effect, np.nan),
        fdr_method == "benjamini_hochberg", pvalue_threshold, padj_threshold,
        log2fc_threshold)

    table = pd.DataFrame({
        "feature_id": frame["feature_id"].astype(str).to_numpy(),
        "statistic": stat, "pvalue": pvalue, "padj": padj_filled,
        "effect_size": effect,
    })
    for column in ("mz", "rt_med"):
        if column in frame.columns:
            table[column] = frame[column].to_numpy()
    table["fc"] = effect
    if fc_definition == "log2_mean_ratio":
        # Publish the proven log2 ratio under the visualization contract's name.
        # Transformed-mean differences and omnibus effects retain their own scale.
        table["log2fc"] = effect
    table["significant"] = significant
    if vip is not None:
        table["vip"] = vip
    row_status = selection_status(pvalue, significant)
    table["selection_status"] = row_status
    if vip is not None:
        vip_ok = (vip > vip_threshold) if vip_strict else (vip >= vip_threshold)
        table["selected"] = significant & np.isfinite(vip) & vip_ok
    else:
        table["selected"] = significant
    table["contrast_id"] = str(contrast_id)
    table["fc_definition"] = fc_definition
    table["fdr_method"] = fdr_method
    _require(bool(table["feature_id"].is_unique), "feature ids are not unique")
    namespaces = {str(v["feature_namespace"]) for v in upstream if v.get("feature_namespace")}
    if "feature_namespace" in frame:
        namespaces.update(frame.feature_namespace.dropna().astype(str))
    _require(len(namespaces) <= 1, "differential matrix has conflicting feature namespaces")
    namespace = next(iter(namespaces), None)
    if namespace:
        table["feature_namespace"] = namespace

    statistics_path = os.path.join(output_dir, STATISTICS_FILE)
    table.to_csv(statistics_path, index=False)            # full background, every candidate
    selected = _ordered_subset(table.loc[table["selected"]])
    selected_path = os.path.join(output_dir, SELECTED_FILE)
    selected.to_csv(selected_path, index=False)           # legal zero hits -> header only
    if namespace:
        from src.measurement_provenance import build_feature_view, write_feature_views
        write_feature_views(output_dir, [build_feature_view(
            view_id=f"{namespace}:{contrast_id}:statistics_full", path=statistics_path,
            kind="statistics_full", feature_ids=table.feature_id, namespace=namespace,
            sample_ids=columns, parent_view_ids=[v["view_id"] for v in upstream if v.get("view_id")],
            extra={"contrast_id": contrast_id}), build_feature_view(
            view_id=f"{namespace}:{contrast_id}:statistics_significant", path=selected_path,
            kind="statistics_significant", feature_ids=selected.feature_id, namespace=namespace,
            sample_ids=columns, extra={"contrast_id": contrast_id})])
        audit["feature_namespace"] = namespace
    up_path = os.path.join(output_dir, UP_FILE)
    down_path = os.path.join(output_dir, DOWN_FILE)
    if effect is not None and np.isfinite(effect).any():
        selected.loc[selected["fc"].to_numpy(dtype=float) > 0].to_csv(up_path, index=False)
        selected.loc[selected["fc"].to_numpy(dtype=float) < 0].to_csv(down_path, index=False)
    else:
        selected.iloc[0:0].to_csv(up_path, index=False)
        selected.iloc[0:0].to_csv(down_path, index=False)

    tested = table.loc[np.isfinite(pvalue)]
    audit.update({
        "status": "ok",
        "comparison_groups": levels,
        "comparison_samples": columns,
        "comparison_group_sizes": {level: int(np.count_nonzero(groups == level)) for level in levels},
        "group_order": levels,
        "effect_direction": (f"{levels[1]} minus {levels[0]}" if fc_definition != "not_applicable" else "not defined"),
        "transform_method": transform_method,
        "transform_history": transform_history,
        "n_zero_cells_in_used_samples": zero_cells,
        "zero_value_policy": "kept as measured; no pseudocount and no imputation",
        "multiplicity_family_size": int(len(tested)),
        "n_features_total": int(len(table)),
        "n_features_tested": int(len(tested)),
        **summarize_selection(table["feature_id"].tolist(), row_status,
                              table["selected"].to_numpy(dtype=bool)),
        "vip_source": vip_source,
        "vip_threshold": float(vip_threshold) if vip is not None else None,
        "vip_operator": (">" if vip_strict else ">=") if vip is not None else None,
        "outputs": {"statistics": statistics_path, "selected": selected_path,
                    "up": up_path, "down": down_path},
        "selection_rule_text": (
            "significant AND finite VIP comparison" if vip is not None else "significant"),
    })
    audit_path = os.path.join(output_dir, AUDIT_FILE)
    with open(audit_path, "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2, default=str)
    return audit


__all__ = ["AUDIT_FILE", "DOWN_FILE", "FC_DEFINITIONS", "FDR_METHODS", "SELECTED_FILE",
           "SELECTION_RULES", "STATISTICS_FILE", "TEST_METHODS", "UP_FILE",
           "select_differential_features", "selection_status", "summarize_selection"]
