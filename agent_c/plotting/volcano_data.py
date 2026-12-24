"""Shared volcano data and significance semantics for every C renderer."""
from __future__ import annotations

import csv
import json
import logging
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Existing web and historical callers still import this entry point here.
from agent_c.plotting.heatmap_data import load_heatmap_frame as load_heatmap_frame
from agent_c.quality_gates.collision_detection import segment_intersects_rect

_LOGGER = logging.getLogger(__name__)

# Agent B 的差异统计表随工具命名（mixOmics / metaX / sklearn / SIMCA …），
# 列名大小写与用词不完全一致；渲染器只认右侧规范列名，读入时显式映射。
_VOLCANO_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "log2FC": ("log2FC", "log2fc", "log2FoldChange"),
    "pvalue": ("pvalue", "p_value", "PValue", "t.test_p.value"),
    "padj": ("padj", "FDR", "qvalue", "t.test_p.value_BHcorrect"),
    "Significant": ("Significant", "significant"),
    # 原生差异表用大写 VIP；统一成规范小写列名，供联合筛选与 tooltip 共用。
    "vip": ("vip", "VIP", "Vip"),
}


# 特征 ID 候选列：渲染器只在 tooltip / 文字标注中使用，不参与筛选。
_LABEL_COLUMN_CANDIDATES = ("Feature", "feature_id", "ID", "name", "metabolite", "feature")
# 生产者显式命名的联合筛选列（VIP ∩ 单变量显著）；未声明时不得自行发明。
_SELECTION_COLUMN_CANDIDATES = ("selected", "Selected", "joint_selected", "is_selected", "selected_joint")
_EFFECT_FIELD_KEYS = ("effect_field", "x_field", "effect_column", "x_column")
_TRUE_FLAGS = frozenset({"true", "1", "yes", "y"})
_FALSE_FLAGS = frozenset({"false", "0", "no", "n"})
_MISSING_NUMBERS = ("", "NA", "NaN", "nan", "N/A", "NULL", "null", "None", "<NA>")


def read_volcano_frame(path) -> pd.DataFrame:
    """读取火山图源表并保留特征 ID 的原始字符串（前导零不能丢）。"""
    sep = "\t" if Path(path).suffix.lower() == ".tsv" else ","
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        columns = next(csv.reader(handle, delimiter=sep), [])
    if len(columns) != len(set(columns)):
        raise ValueError("火山图源表存在重复列名")
    # Only identifiers retain literal NA and leading zeros. Numeric NA stays missing.
    identities = {key: str for key in columns if key in (*_LABEL_COLUMN_CANDIDATES, "contrast_id")}
    missing = {key: list(_MISSING_NUMBERS) for key in columns if key not in identities}
    return pd.read_csv(path, sep=sep, dtype=identities, keep_default_na=False, na_values=missing)


def feature_label_column(frame: pd.DataFrame) -> str | None:
    """返回特征 ID 列名；缺失时不标注，不编造标签。"""
    return next((column for column in _LABEL_COLUMN_CANDIDATES if column in frame.columns), None)


def audited_use_fdr(audit: dict[str, Any] | None) -> bool | None:
    """生产者审计声明的 FDR 口径；未声明返回 None。"""
    statistics = (audit or {}).get("differential_statistics") or {}
    value = statistics.get("use_fdr")
    return value if isinstance(value, bool) else None


def normalize_volcano_columns(
    frame: pd.DataFrame, *, prefer_adjusted: bool = False, explicit_y: str | None = None
) -> pd.DataFrame:
    """保留源表，在副本中统一列名并按本次统计依据生成默认纵坐标。

    ``prefer_adjusted`` 由生产者审计的 ``use_fdr`` 决定：为真时默认纵轴用
    ``-log10(padj)``，否则用 ``-log10(pvalue)``；某一列缺失时才退回另一列。

    ``explicit_y`` 是调用方 ``field_mapping.y``：一旦用户显式指定纵轴来源就完全尊重，
    保留其提供的原生 ``neglog10p``/``pvalue`` 原值，且不再二次取对数。

    生产者原生表可能自带一列由原始 p 值换算的 ``neglog10p``；在审计声明 FDR 且未
    显式映射纵轴时，必须按 ``padj`` 重算默认纵轴，否则会把 FDR 分析画成原始 p 轴。
    """
    out = frame.copy()
    if "contrast_id" in frame and frame["contrast_id"].nunique(dropna=False) > 1:
        raise ValueError("火山图包含多个比较")
    for canonical, candidates in _VOLCANO_COLUMN_ALIASES.items():
        present = [key for key in candidates if key in frame]
        if not present:
            continue
        source = frame[present[0]]
        if canonical not in out:
            out[canonical] = source
        for other in present[1:]:
            if canonical == "Significant":
                same = _boolean_flags(source, canonical).equals(_boolean_flags(frame[other], other))
            else:
                same = np.allclose(pd.to_numeric(source), pd.to_numeric(frame[other]),
                                   rtol=1e-6, atol=0, equal_nan=True)
            if not same:
                raise ValueError(f"火山图 {canonical} 列冲突")
    if "neglog10p" in out and "pvalue" in out and (
            explicit_y == "neglog10p" or (not prefer_adjusted and not explicit_y)):
        raw = _probability(out["pvalue"])
        native = pd.to_numeric(out["neglog10p"], errors="raise")
        both = raw.gt(0) & native.notna()
        if not np.allclose(native[both], -np.log10(raw[both]), rtol=1e-5, atol=1e-6):
            raise ValueError("火山图原始 pvalue 与 neglog10p 不一致")
    if explicit_y:
        # 用户显式指定纵轴来源：保留原值，不再按审计口径重写（避免 double log）。
        return out
    order = ("padj", "pvalue") if prefer_adjusted else ("pvalue", "padj")
    source = next((column for column in order if column in out.columns), None)
    if source is None:
        # 只有原生 neglog10p 等已变换列时保持原样，交由 prepare 按原口径处理。
        return out
    if not prefer_adjusted and "neglog10p" in out.columns and source != "pvalue":
        return out
    pvalues = _probability(out[source]).clip(lower=1e-300)
    out["neglog10p"] = -np.log10(pvalues)
    out.attrs["generated_ordinate"] = {"source_field": source, "transform": "-log10"}
    return out


def resolve_volcano_path(data_dir):
    """按别名解析火山图源表（volcano_results.csv / differential_feature_table.csv）。"""
    from agent_c.plotting.plot_edit_registry import resolve_plot_data_file

    path = resolve_plot_data_file(Path(data_dir), "volcano_results.csv")
    if path is None:
        raise ValueError("缺少 volcano_results.csv / differential_feature_table.csv")
    return path


def load_volcano_frame(data_dir, config: dict[str, Any]):
    """解析 + 列名归一 + 显著性校验，供语义与 matplotlib 两条链路共用。"""
    return load_volcano_file(resolve_volcano_path(data_dir), config)


def load_volcano_file(path: str | Path, config: dict[str, Any]):
    """保留调用方明确绑定的源表，只读取同目录统计审计。"""
    frame = read_volcano_frame(path)
    attach_statistics_audit(frame, Path(path).parent)
    prepared, y_title, p_cut, fc_cut = prepare_volcano_data(frame, config)
    # Direct annotation consumers use the same observed viewport/font geometry
    # as the renderer, rather than renormalizing only the labelled subset.
    prepared.attrs["label_layout_config"] = compact_volcano_config(prepared, config, p_cut, fc_cut)
    return prepared, y_title, p_cut, fc_cut


def _probability(series):
    values = pd.to_numeric(series, errors="raise")
    if not values.dropna().between(0, 1).all():
        raise ValueError(f"无效的概率列 {series.name}")
    return values


def unclassified_label(language):
    return "未进行显著性分类" if language == "zh" else "Significance not classified"


def table_use_fdr(frame):
    if "fdr_method" not in frame:
        return None
    methods = set(frame["fdr_method"].fillna("").astype(str).str.strip().str.lower())
    if len(methods) > 1:
        raise ValueError("统计表中的校正方式不一致")
    return {"benjamini_hochberg": True, "none": False}.get(next(iter(methods), None))


def prepare_volcano_data(frame, config):
    """Explicitly supplied table and evidence only. Never search for adjacent files here."""
    # The requested-plot reader keeps CSV cells as text. Apply the same missing
    # markers to numeric columns only, preserving literal identifiers such as NA.
    numeric = {name for key in ("log2FC", "pvalue", "padj", "vip") for name in _VOLCANO_COLUMN_ALIASES[key]}
    numeric.update(("effect_size", "fc", "neglog10p", "group2_mean_minus_group1_mean"))
    text_columns = [k for k in numeric.intersection(frame.columns) if not pd.api.types.is_numeric_dtype(frame[k])]
    if text_columns:
        frame = frame.copy()
        for key in text_columns:
            frame[key] = frame[key].mask(frame[key].isin(_MISSING_NUMBERS))
    audit = frame.attrs.get("statistics_audit") or {}
    stats = audit.get("differential_statistics") or {}
    audited = audited_use_fdr(audit)
    method = table_use_fdr(frame)
    if method is not None:
        if "use_fdr" in stats and audited is not method:
            raise ValueError("统计表和记录中的校正方式冲突")
        audited = method
    if audited is not None and "use_fdr" not in stats:
        frame = frame.copy()
        frame.attrs["statistics_audit"] = {**audit, "differential_statistics": {**stats, "use_fdr": audited}}
    adjusted = audited is True
    explicit_y = (config.get("field_mapping") or {}).get("y")
    data = normalize_volcano_columns(frame, prefer_adjusted=adjusted, explicit_y=explicit_y)
    if not explicit_y:
        if adjusted and "padj" not in data:
            raise ValueError("火山图缺少校正概率列 padj")
        if audited is False and "pvalue" not in data and "neglog10p" not in frame:
            raise ValueError("火山图缺少原始概率列 pvalue")
    return prepare_volcano_frame(data, config)


def bind_volcano_basis(frame, table, basis):
    """Use the same registered comparison for automatic and requested plots."""
    if not basis:
        return
    if basis["owner"] != table["owner"] or basis["table"] != table["id"]:
        raise ValueError("统计表与显著性依据来自不同调用")
    if basis.get("contrast_id") and "contrast_id" in frame and not (
            frame["contrast_id"].astype(str) == str(basis["contrast_id"])).all():
        raise ValueError("统计表与显著性依据来自不同比较")
    stats = {k: basis[k] for k in ("use_fdr", "use_fc_threshold", "effect_field", "effect_label",
                                  "selection_field", "vip_threshold", "vip_operator")
             if basis.get(k) is not None}
    if not stats.get("effect_label") and basis.get("fc_definition") == "difference_of_transformed_means":
        stats["effect_label"] = "Difference of transformed means"
    for key, value in basis["thresholds"].items():
        stats["log2fc_threshold" if key == "abs_log2fc" else key + "_threshold"] = value
    counts = {k: basis[k] for k in ("n_features", "n_significant", "n_selected") if basis.get(k) is not None}
    frame.attrs["statistics_audit"] = {"differential_statistics": stats, "counts": counts}


def volcano_projection(frame, config):
    """Keep original fields for tooltips. The host owns coordinates, classes and line positions."""
    out, y_label, p_cut, _ = prepare_volcano_data(frame, config)
    classified = out.attrs["classification"] != "unclassified"
    counts = out["_status"].value_counts()
    audit = dict(classification=out.attrs["classification"], points=len(out),
                 thresholds=out.attrs["producer_thresholds"],
                 up=int(counts.get("Upregulated", 0)) if classified else None,
                 down=int(counts.get("Downregulated", 0)) if classified else None,
                 significant=out.attrs["coverage"]["total_significant"],
                 **out.attrs["coverage"],
                 x_label=out.attrs["effect_label"], y_label=y_label,
                 x_lines=out.attrs["rendered_axes"]["x"]["reference_values"],
                 y_lines=[float(-np.log10(max(p_cut, 1e-300)))] if p_cut is not None else [])
    out["_status"] = out["_status"].fillna("Unclassified")
    return out, audit


def attach_statistics_audit(frame: pd.DataFrame, data_dir) -> None:
    """Bind display semantics to the statistics producer, without changing measurements."""
    path = Path(data_dir) / "method_audit.json"
    if path.is_symlink():
        raise ValueError("统计审计不能是符号链接")
    if path.is_file():
        audit = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(audit, dict) or not isinstance(audit.get("counts", {}), dict):
            raise ValueError(f"统计审计格式错误：{path}")
        counts = audit.get("counts", {})
        stats = audit.get("differential_statistics", {})
        nested = counts.get("differential_statistics", {})
        if not isinstance(stats, dict) or not isinstance(nested, dict):
            raise ValueError(f"统计审计格式错误：{path}")
        if any(stats[k] != nested[k] for k in stats.keys() & nested.keys()):
            raise ValueError("统计记录中的筛选依据冲突")
        stats = {**nested, **stats}
        ids = {str(obj["contrast_id"]) for obj in (audit, counts, stats) if obj.get("contrast_id")}
        if len(ids) > 1 or (ids and "contrast_id" in frame and not frame["contrast_id"].astype(str).isin(ids).all()):
            raise ValueError("统计表与统计记录来自不同比较")
        frame.attrs["statistics_audit"] = {**audit, "differential_statistics": stats}
        declared = _declared_effect_label(stats)
        if declared:
            frame.attrs["effect_label"] = declared


def _declared_effect_field(statistics: dict[str, Any]) -> str | None:
    for key in _EFFECT_FIELD_KEYS:
        value = statistics.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _declared_effect_label(statistics: dict[str, Any]) -> str | None:
    for key in ("effect_label", "x_label", "effect"):
        value = statistics.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def resolve_effect_label(x_field: str, statistics: dict[str, Any]) -> str:
    """效应量横轴标签：优先生产者元数据，其次真实字段名，绝不把 legacy x 冒充 log2FC。"""
    declared = _declared_effect_label(statistics)
    if declared:
        return declared
    if str(x_field).casefold() in {"log2fc", "log2_fold_change"}:
        return "log2 Fold Change"
    return str(x_field)


def _boolean_flags(series: pd.Series, label: str) -> pd.Series:
    text = series.fillna("").astype(str).str.strip().str.casefold()
    if not text.isin(_TRUE_FLAGS | _FALSE_FLAGS).all():
        raise ValueError(f"{label} contains flags that are not booleans")
    return text.isin(_TRUE_FLAGS)


def _producer_joint_selection(frame: pd.DataFrame, statistics: dict[str, Any]) -> pd.Series | None:
    """生产者显式声明的联合筛选标志；只做展示，不改变单变量显著性。"""
    declared = statistics.get("selection_field")
    if "selection_field" in statistics:
        if not isinstance(declared, str) or declared not in frame or declared.startswith("_"):
            return None
        return _boolean_flags(frame[declared], declared)
    columns = [name for name in _SELECTION_COLUMN_CANDIDATES if name in frame]
    if not columns:
        return None
    flags = _boolean_flags(frame[columns[0]], columns[0])
    if any(not flags.equals(_boolean_flags(frame[key], key)) for key in columns[1:]):
        raise ValueError("联合筛选标记冲突")
    return flags


def _audited_vip_threshold(statistics: dict[str, Any]) -> float | None:
    selection = statistics.get("selection") if isinstance(statistics.get("selection"), dict) else {}
    for container in (statistics, selection):
        for key in ("vip_threshold", "vip_cutoff"):
            value = (container or {}).get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value) if np.isfinite(value) else None
    return None


def _audited_vip_operator(statistics: dict[str, Any]) -> str | None:
    """Missing comparison semantics cannot establish joint selection."""
    selection = statistics.get("selection") if isinstance(statistics.get("selection"), dict) else {}
    for container in (statistics, selection):
        for key in ("vip_operator", "vip_comparison", "vip_rule", "vip_op",
                    "vip_comparator", "selection_operator"):
            value = (container or {}).get(key)
            if not isinstance(value, str):
                continue
            text = value.strip()
            if text in {">", "gt", "strict", "greater", "greater_than"}:
                return ">"
            if text in {">=", "ge", "gte", "at_least", "greater_or_equal"}:
                return ">="
    return None


def _vip_column(frame: pd.DataFrame) -> str | None:
    """大小写不敏感地定位 VIP 列（原生表用 ``VIP``，规范化后为 ``vip``）。"""
    return next((column for column in frame.columns if str(column).strip().casefold() == "vip"), None)


def prepare_volcano_frame(
    frame: pd.DataFrame, config: dict[str, Any],
) -> tuple[pd.DataFrame, str, float | None, float | None]:
    """Return finite data, ordinate label and only geometrically valid reference lines."""
    statistics = (frame.attrs.get("statistics_audit") or {}).get("differential_statistics") or {}
    mapping = config.get("field_mapping") or {}
    declared_field = _declared_effect_field(statistics)
    x_field = mapping.get("x")
    if not x_field:
        x_field = declared_field if declared_field in frame.columns else "log2FC"
    y_field = mapping.get("y") or "neglog10p"
    if x_field not in frame or y_field not in frame:
        raise ValueError(f"volcano_results.csv 缺少请求的列: {x_field} / {y_field}")
    transforms = config.get("transforms") or []
    if any(t != "y=-log10(y)" for t in transforms) or len(transforms) > 1:
        raise ValueError("Unsupported volcano transform; only y=-log10(y) is supported")
    log_transform = "y=-log10(y)" in transforms
    generated = frame.attrs.get("generated_ordinate") or {}
    generated_source = generated.get("source_field")
    if y_field in {"pvalue", "padj"}:
        _probability(frame[y_field])
    if log_transform:
        if y_field in {"pvalue", "padj"}:
            raw = pd.to_numeric(frame[y_field], errors="raise")
            y = -np.log10(raw.where(raw.between(0, 1)).clip(lower=1e-300))
        elif y_field == "neglog10p":
            # 归一化阶段已按审计口径对源字段取 -log10，这里直接使用。
            y = pd.to_numeric(frame[y_field], errors="raise")
        else:
            raise ValueError("-log10 transform requires pvalue or padj")
    else:
        y = pd.to_numeric(frame[y_field], errors="raise")
    if y_field == "neglog10p" and (y.dropna() < 0).any():
        raise ValueError("无效的负对数概率")
    if y_field == "padj" or (y_field == "neglog10p" and generated_source == "padj"):
        adjusted_ordinate = True
    elif y_field in {"pvalue", "neglog10p"}:
        adjusted_ordinate = False
    else:
        adjusted_ordinate = None
    if log_transform or y_field == "neglog10p":
        y_label = "-log10(FDR)" if adjusted_ordinate else "-log10(p-value)"
    else:
        y_label = y_field
    # Only producer data may classify points. Historical plot thresholds are not evidence.
    thresholds = {}
    if statistics:
        use_fdr = audited_use_fdr(frame.attrs["statistics_audit"])
        if "use_fdr" in statistics and use_fdr is None:
            raise ValueError("无效统计审计字段 use_fdr")
        if use_fdr is not None:
            field = "padj_threshold" if use_fdr else "pvalue_threshold"
            if statistics.get(field) is not None:
                thresholds["padj" if use_fdr else "p"] = statistics[field]
        use_fc = statistics.get("use_fc_threshold")
        if use_fc is not None and not isinstance(use_fc, bool):
            raise ValueError("无效统计审计字段 use_fc_threshold")
        if use_fc is not False and statistics.get("log2fc_threshold") is not None:
            thresholds["log2fc"] = statistics["log2fc_threshold"]
        elif use_fc is True and "Significant" not in frame:
            # A partial rule cannot establish significance.
            thresholds.clear()
    if any(type(value) not in (float, int) for value in thresholds.values()):
        raise ValueError("无效的统计阈值")
    if "p" in thresholds and "padj" in thresholds:
        raise ValueError("Specify either p or padj significance, not both")
    key = "padj" if "padj" in thresholds else "p"
    column = "padj" if key == "padj" else "pvalue"
    cutoff = float(thresholds[key]) if key in thresholds else None
    fc_cut = float(thresholds["log2fc"]) if "log2fc" in thresholds else None
    if cutoff is not None and not 0 < cutoff <= 1:
        raise ValueError("Invalid volcano significance threshold")
    if fc_cut is not None and (not np.isfinite(fc_cut) or fc_cut < 0):
        raise ValueError("Invalid volcano fold-change threshold")
    classified = "Significant" in frame or cutoff is not None
    if "Significant" in frame:
        significant = _boolean_flags(frame["Significant"], "Significant")
    elif cutoff is None:
        significant = pd.Series(False, index=frame.index)
    elif column in frame:
        probabilities = _probability(frame[column])
        significant = probabilities.between(0, 1) & probabilities.lt(cutoff)
    elif key == "p" and "neglog10p" in frame and generated_source is None:
        significant = pd.to_numeric(frame["neglog10p"], errors="raise").gt(-np.log10(cutoff))
    else:
        raise ValueError(f"火山图缺少请求的显著性列: {column}")
    out = frame.drop(columns=["_selected"], errors="ignore").copy()
    out.attrs["producer_thresholds"] = thresholds
    out.attrs["effect_label"] = resolve_effect_label(str(x_field), statistics)
    ordinate = generated if y_field == "neglog10p" else {
        "source_field": y_field, "transform": "-log10" if log_transform else "identity"}
    out.attrs["rendered_axes"] = {
        "x": {"source_field": x_field, "transform": "identity", "label": out.attrs["effect_label"]},
        "y": {"encoding_field": y_field, "source_field": ordinate.get("source_field", y_field),
              "transform": ordinate.get("transform") or "as_provided"},
    }
    out["_x"] = pd.to_numeric(frame[x_field], errors="raise")
    out["_y"] = y
    if np.isinf(out[["_x", "_y"]].to_numpy(dtype=float)).any():
        raise ValueError("火山图坐标包含无穷值")
    effect_field = declared_field or "log2FC"
    if effect_field in _VOLCANO_COLUMN_ALIASES["log2FC"] and "log2FC" in frame:
        effect_field = x_field if x_field in _VOLCANO_COLUMN_ALIASES["log2FC"] else "log2FC"
    if classified and fc_cut is not None and "Significant" not in frame:
        if effect_field not in frame:
            raise ValueError(f"缺少统计效应量列：{effect_field}")
        significant &= pd.to_numeric(frame[effect_field], errors="raise").abs().ge(fc_cut)
    if x_field != effect_field:
        fc_cut = None
        out.attrs["effect_label"] = resolve_effect_label(str(x_field), {})
        out.attrs["rendered_axes"]["x"]["label"] = out.attrs["effect_label"]
    out.attrs["classification"] = ("flag" if "Significant" in frame else
                                   "threshold" if classified else "unclassified")
    # Nullable values distinguish unknown significance from an observed zero-hit result.
    out["_significant"] = pd.Series(pd.NA, index=frame.index, dtype="boolean")
    out["_status"] = pd.Series(pd.NA, index=frame.index, dtype="string")
    counts = (frame.attrs.get("statistics_audit") or {}).get("counts", {})
    if not isinstance(counts, dict):
        raise ValueError("统计摘要格式错误")
    if classified:
        effect = (pd.to_numeric(frame[effect_field], errors="raise") if effect_field in frame
                  else pd.Series(np.nan, index=frame.index))
        effect = effect.where(np.isfinite(effect))
        out["_significant"] = significant.astype(bool)
        out["_status"] = np.select(
            [significant & effect.gt(0), significant & effect.lt(0), significant],
            ["Upregulated", "Downregulated", "Significant"], default="Not significant")
        # A producer's selected subset may simply repeat significant when VIP was not used.
        vip_column = _vip_column(frame)
        selected = _producer_joint_selection(frame, statistics)
        vip_threshold = _audited_vip_threshold(statistics)
        operator = _audited_vip_operator(statistics)
        if (selected is None and "selection_field" not in statistics and vip_column is not None
                and vip_threshold is not None and operator is not None):
            vip = pd.to_numeric(frame[vip_column], errors="raise")
            selected = significant & np.isfinite(vip) & (
                vip.gt(vip_threshold) if operator == ">" else vip.ge(vip_threshold))
        if selected is not None and (vip_column is not None or statistics.get("selection_field")):
            if (selected & ~significant).any():
                raise ValueError("联合筛选标记与显著性冲突")
            if "n_selected" in counts and (type(counts["n_selected"]) is not int
                                           or counts["n_selected"] != int(selected.sum())):
                raise ValueError("联合筛选数量和统计摘要冲突")
            out["_selected"] = selected.astype(bool)
    # A padj cutoff cannot be drawn as a horizontal line on an unadjusted-p axis.
    # Legacy CSVs may ship a native -log10(raw p) column without declaring its source;
    # that is only trusted for a raw-p cutoff, never for an FDR cutoff.
    if generated_source is not None:
        same_scale = (log_transform and y_field == column) or (
            y_field == "neglog10p" and generated_source == column)
    else:
        same_scale = (log_transform and y_field == column) or (
            y_field == "neglog10p" and column == "pvalue")
    line_cutoff = cutoff if same_scale else None
    # Apply display overrides only after the classification and joint selection are final.
    references = config.get("reference_lines", {})
    if not isinstance(references, dict) or set(references) - {"p", "padj", "log2fc"}:
        raise ValueError("火山图参考线需要指定 p、padj 或 log2FC")
    metric = None
    if (log_transform or y_field == "neglog10p") and adjusted_ordinate is not None:
        metric = "padj" if adjusted_ordinate else "p"
    supports_fc = (x_field == effect_field and x_field.lower() in {"log2fc", "log2foldchange"}
                   and "difference of transformed means" not in out.attrs["effect_label"].lower())
    out.attrs["supports_log2fc_reference"] = supports_fc
    for name, value in references.items():
        if type(value) not in (float, int) or not np.isfinite(value):
            raise ValueError("火山图参考线需要有限数值")
        if name == "log2fc":
            if not supports_fc:
                raise ValueError("当前横轴不是 log2FC，无法添加 log2FC 参考线")
            if value <= 0:
                raise ValueError("对称参考线需要正数，零线已保留")
            fc_cut = float(value)
        else:
            if name != metric:
                raise ValueError("参考线与当前纵轴不一致，请核对原始 P 值和校正 P 值")
            if not 0 < value <= 1:
                raise ValueError("概率参考线应大于 0 且不超过 1")
            line_cutoff = float(value)
    out.attrs["reference_metric"] = metric
    out.attrs["reference_lines"] = {
        **({metric: line_cutoff} if line_cutoff is not None and metric else {}),
        **({"log2fc": fc_cut} if fc_cut is not None and fc_cut > 0 else {}),
    }
    # Vertical rules the renderers actually draw: the zero line always exists,
    # while ±FC lines exist only when the FC threshold is enabled. Label
    # placement consumes exactly this list instead of re-deriving FC lines.
    reference_x = [0.0]
    if fc_cut is not None and np.isfinite(fc_cut) and fc_cut > 0:
        reference_x = [-float(fc_cut), 0.0, float(fc_cut)]
    out.attrs["rendered_axes"]["x"]["reference_values"] = reference_x
    finite = np.isfinite(out["_x"]) & np.isfinite(out["_y"])
    if not finite.any():
        # 明确失败而不是画一张空图：多组设计下 B 不算 log2FC，火山图横轴无真实数据。
        raise ValueError(
            f"火山图无可绘制数据点：{x_field} 有效值 "
            f"{int(np.isfinite(out['_x']).sum())}/{len(out)}，{y_field} 有效值 "
            f"{int(np.isfinite(out['_y']).sum())}/{len(out)}；"
            "无效应量（如 log2FC）时不能绘制火山图"
        )
    total = int(significant.sum()) if classified else None
    for key, expected in (("n_features", len(frame)), ("n_features_total", len(frame)), ("n_significant", total)):
        if expected is not None and key in counts and (type(counts[key]) is not int or counts[key] != expected):
            raise ValueError("统计摘要和火山图数据冲突")
    if classified and "Significant" not in frame and column in frame and frame.loc[finite, column].isna().any():
        raise ValueError(f"有效坐标缺少分类依据 {column}")
    missing_x, missing_y = out["_x"].isna(), out["_y"].isna()
    shown = int(significant[finite].sum()) if classified else None
    out.attrs["coverage"] = dict(
        total_points=len(frame), displayed_points=int(finite.sum()), omitted_points=int((~finite).sum()),
        total_significant=total, displayed_significant=shown,
        omitted_significant=total - shown if classified else None,
        omitted_reasons={"missing_x": int((missing_x & ~missing_y).sum()),
                         "missing_y": int((missing_y & ~missing_x).sum()),
                         "missing_both": int((missing_x & missing_y).sum())},
    )
    if "_selected" in out:
        out.attrs["coverage"].update(total_selected=int(out["_selected"].sum()),
                                     displayed_selected=int(out.loc[finite, "_selected"].sum()))
    if not finite.all():
        _LOGGER.warning("火山图有缺失坐标，已记录全表及显示数量 %s", out.attrs["coverage"])
    return out.loc[finite].copy(), y_label, line_cutoff, fc_cut


# 标注锚点的候选偏移（归一化坐标，屏幕方向一致）；按顺序贪心选第一个不碰撞的位置。
_LABEL_OFFSET_CANDIDATES = (
    (0.020, 0.045), (-0.020, 0.045), (0.020, -0.045), (-0.020, -0.045),
    (0.000, 0.055), (0.000, -0.055), (0.038, 0.000), (-0.038, 0.000),
    (0.026, 0.095), (-0.026, 0.095), (0.026, -0.095), (-0.026, -0.095),
)

# 局部候选全部碰撞时的兜底网格步长（归一化坐标）：在单位画布内确定性地找空位，
# 保证先钳位、后判碰撞，不会因为钳位把标注推进已占用区域。
_LABEL_GRID_STEP = 0.02


def _label_candidate_positions(norm_x: float, norm_y: float):
    """按距离由近到远给出候选标注中心：先局部偏移，再覆盖画布的兜底网格。

    延迟生成：只有局部偏移全部碰撞时才构建并排序兜底网格，避免无谓开销。
    """
    for dx, dy in _LABEL_OFFSET_CANDIDATES:
        yield norm_x + dx, norm_y + dy
    step = _LABEL_GRID_STEP
    slots = [
        (i * step, j * step)
        for i in range(int(round(1.0 / step)) + 1)
        for j in range(int(round(1.0 / step)) + 1)
    ]
    slots.sort(key=lambda slot: ((slot[0] - norm_x) ** 2 + (slot[1] - norm_y) ** 2, slot[0], slot[1]))
    yield from slots


def volcano_label_top_n(plot_config: dict[str, Any] | None) -> int:
    """标注条数复用既有 ``marks.top_n``；未配置时用一致默认值。"""
    marks = (plot_config or {}).get("marks") if isinstance((plot_config or {}).get("marks"), dict) else {}
    value = (marks or {}).get("top_n")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        width, height = (plot_config or {}).get("figure_size", [6.0, 4.8])
        return min(12, max(4, int(float(width) * float(height) / 3.6)))
    return max(0, int(value))


def _rendered_x_reference_values(frame: pd.DataFrame) -> tuple[float, ...]:
    """仅返回渲染器真实绘制的竖直参考线。

    零线始终绘制；±FC 线由 ``prepare_volcano_frame`` 在 FC 阈值启用时显式声明。
    这里绝不根据配置推断 FC 线，避免关掉阈值后仍额外避让不存在的参考线。
    """
    axes_x = (frame.attrs.get("rendered_axes") or {}).get("x") or {}
    declared = axes_x.get("reference_values")
    values: list[float] = []
    if isinstance(declared, (list, tuple)):
        for value in declared:
            if isinstance(value, bool) or not isinstance(
                    value, (int, float, np.integer, np.floating)):
                continue
            numeric = float(value)
            if np.isfinite(numeric) and all(abs(numeric - seen) > 1e-12 for seen in values):
                values.append(numeric)
    if not any(abs(value) <= 1e-12 for value in values):
        values.append(0.0)
    return tuple(values)


def _normalized_span(values: Any) -> tuple[float, float]:
    finite = [float(value) for value in values if np.isfinite(float(value))]
    if not finite:
        return 0.0, 1.0
    lower, upper = min(finite), max(finite)
    return (lower, 1.0) if upper <= lower else (lower, upper - lower)


def _overlaps(placed: list[tuple[float, float, float, float]], cx: float, cy: float,
              half_w: float, half_h: float) -> bool:
    return any(
        abs(cx - px) < (half_w + pw + 1e-4) and abs(cy - py) < (half_h + ph + 1e-4)
        for px, py, pw, ph in placed
    )


def _segment_hits_box(x1: float, y1: float, x2: float, y2: float,
                      cx: float, cy: float, half_w: float, half_h: float) -> bool:
    return segment_intersects_rect(((x1, y1), (x2, y2)),
                                   (cx - half_w, cy - half_h, cx + half_w, cy + half_h))


def _leader_endpoint(norm_x: float, norm_y: float, cx: float, cy: float,
                     half_w: float, half_h: float) -> tuple[float, float]:
    """Stop the vector leader outside its own padded text rectangle."""
    dx, dy = norm_x - cx, norm_y - cy
    fraction = min(
        (half_w + .004) / abs(dx) if abs(dx) > 1e-12 else float("inf"),
        (half_h + .004) / abs(dy) if abs(dy) > 1e-12 else float("inf"), 1.0,
    )
    return cx + fraction * dx, cy + fraction * dy


def _column_label_positions(anchors, sizes, obstacles, reference_x, threshold_y):
    """Recover a dense equal-effect column without dropping selected labels.

    Near-point greedy placement can form a barrier across later leaders. A
    distant text column with the same vertical order keeps straight leaders
    outside neighbouring labels. Accept it only after checking all final boxes
    and clipped segments, rather than relaxing collision checks. The text column
    must also stay clear of every rendered vertical rule (zero and enabled ±FC).
    """
    if not anchors or np.ptp([point[0] for point in anchors]) > 1e-12:
        return None
    half_w = max(size[0] for size in sizes)
    half_h = max(size[1] for size in sizes)
    low, high = half_h + .006, 1.0 - half_h - .006
    count = int((high - low) / (2 * half_h + .006)) + 1
    slots = [float(value) for value in np.linspace(high, low, count)
             if threshold_y is None or abs(value - threshold_y) >= half_h + .006]
    if len(slots) < len(anchors):
        return None
    selected = [slots[int(index)] for index in np.rint(np.linspace(0, len(slots) - 1, len(anchors)))]
    rails = [half_w + .012, .10, .20, .30, .70, .80, .90, 1.0 - half_w - .012]
    rails.sort(key=lambda value: (-abs(value - anchors[0][0]), value))
    for cx in rails:
        if (not half_w <= cx <= 1.0 - half_w
                or any(abs(cx - reference) < half_w + .006 for reference in reference_x)):
            continue
        boxes = [(cx, cy, width, height) for cy, (width, height) in zip(selected, sizes)]
        if any(_overlaps(obstacles, x, y, width, height) for x, y, width, height in boxes):
            continue
        endpoints = [_leader_endpoint(*point, *box) for point, box in zip(anchors, boxes)]
        if any(_segment_hits_box(*point, *endpoints[index], x, y, width + .002, height + .002)
               for index, point in enumerate(anchors)
               for other, (x, y, width, height) in enumerate(boxes) if other != index):
            continue
        return boxes
    return None


def compact_volcano_config(frame: pd.DataFrame, plot_config: dict[str, Any],
                           p_cut: float | None, fc_cut: float | None) -> dict[str, Any]:
    """Resolve display defaults from actual data; never change data or explicit bounds."""
    config = deepcopy(plot_config)
    config.setdefault("figure_size", [6.0, 4.8])
    fonts = config.setdefault("font_size", {})
    for key, value in {"title": 14, "axis": 11, "legend": 10, "label": 9}.items():
        fonts.setdefault(key, value)
    marks = config.setdefault("marks", {})
    marks.setdefault("size", 36)
    marks["top_n"] = volcano_label_top_n(config)
    axes = config.setdefault("axes", {})
    xs = [0.0, *frame["_x"].astype(float)]
    ys = list(frame["_y"].astype(float))
    if fc_cut is not None:
        xs.extend([-fc_cut, fc_cut])
    if p_cut is not None:
        ys.append(float(-np.log10(max(p_cut, 1e-300))))
    for axis, values in (("x", xs), ("y", ys)):
        lower, upper = min(values), max(values)
        span = max(upper - lower, abs(upper) * .1, 1e-6)
        lo = lower - span * .04
        hi = upper + span * (.10 if axis == "y" else .04)
        if axis == "y" and lower >= 0:
            lo = 0.0
        for suffix, value in (("min", lo), ("max", hi)):
            if axes.get(f"{axis}_{suffix}") is None:
                axes[f"{axis}_{suffix}"] = float(value)
    return config


def significant_label_rows(frame: pd.DataFrame, top_n: int,
                           plot_config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """确定性的显著特征标注锚点，供 Vega 与 matplotlib 共用。

    只标注生产者判定为单变量显著的特征；位置用一次贪心的候选偏移搜索做基础避让，
    相同输入必得相同结果，因此两条渲染链路的标注内容与位置完全一致。
    """
    if not top_n or top_n <= 0:
        return []
    if plot_config is None:
        plot_config = frame.attrs.get("label_layout_config")
    if "_significant" in frame.columns:
        significant = frame["_significant"].fillna(False).astype(bool)
    else:
        significant = frame.get("_status", pd.Series(index=frame.index, dtype=object)).isin(["Upregulated", "Downregulated", "Significant"])
    label_column = feature_label_column(frame)
    if label_column is None:
        return []
    subset = frame.loc[significant].copy()
    subset = subset.loc[subset[label_column].notna()]
    subset["_text"] = subset[label_column].astype(str).str.strip()
    subset = subset.loc[subset["_text"].ne("")]
    if subset.empty:
        return []
    axis_y = (frame.attrs.get("rendered_axes") or {}).get("y") or {}
    raw_probability = axis_y.get("source_field") in {"pvalue", "padj"} and axis_y.get("transform") == "identity"
    subset = subset.sort_values(["_y", "_x", "_text"], ascending=[raw_probability, False, True], kind="mergesort")
    subset = subset.head(int(top_n))
    xs = subset["_x"].to_numpy(dtype=float)
    ys = subset["_y"].to_numpy(dtype=float)
    x_min, x_span = _normalized_span(xs)
    y_min, y_span = _normalized_span(ys)
    if plot_config is not None:
        axes = plot_config["axes"]
        x_min, x_span = axes["x_min"], axes["x_max"] - axes["x_min"]
        y_min, y_span = axes["y_min"], axes["y_max"] - axes["y_min"]
    obstacles = [((float(x) - x_min) / x_span, (float(y) - y_min) / y_span, .012, .015)
                 for x, y in zip(frame["_x"], frame["_y"])]
    reference_x = tuple((value - x_min) / x_span for value in _rendered_x_reference_values(frame))
    probability_cutoff = frame.attrs.get("reference_lines", {}).get(frame.attrs.get("reference_metric"))
    threshold_y = None
    if probability_cutoff is not None:
        threshold_y = (-np.log10(max(probability_cutoff, 1e-300)) - y_min) / y_span
    placed: list[tuple[float, float, float, float]] = []
    leaders: list[tuple[float, float, float, float]] = []
    rows: list[dict[str, Any]] = []
    anchors = []
    sizes = []
    omitted = []
    for index, (_, row) in enumerate(subset.iterrows()):
        text = str(row["_text"])
        norm_x = (xs[index] - x_min) / x_span
        norm_y = (ys[index] - y_min) / y_span
        half_w = min(0.30, 0.006 * len(text) + 0.012)
        half_h = 0.030
        if plot_config is not None:
            width, height = plot_config["figure_size"]
            fontsize = plot_config["font_size"]["label"]
            # Estimate text in final display pixels rather than data units.
            half_w = min(.48, (len(text) * fontsize * .56 + 8) / (2 * width * 90))
            half_h = (fontsize + 6) / (2 * height * 90)
        anchors.append((norm_x, norm_y))
        sizes.append((half_w, half_h))
        chosen: tuple[float, float] | None = None
        # 先钳位到画布内、再判碰撞：钳位后的位置才与最终渲染一致，
        # 避免“未钳位时不碰撞、钳位后压到已放置标注”的隐性重叠。
        for candidate_x, candidate_y in _label_candidate_positions(norm_x, norm_y):
            cx = min(max(candidate_x, half_w), 1.0 - half_w)
            cy = min(max(candidate_y, half_h), 1.0 - half_h)
            on_reference = (any(abs(cx - reference) < half_w + .006 for reference in reference_x)
                            or (threshold_y is not None and abs(cy - threshold_y) < half_h + .006))
            crosses_label = any(
                _segment_hits_box(norm_x, norm_y, cx, cy, px, py, pw + .004, ph + .004)
                for px, py, pw, ph in placed
            )
            crossed_by_leader = any(
                _segment_hits_box(ax, ay, bx, by, cx, cy, half_w + .004, half_h + .004)
                for ax, ay, bx, by in leaders
            )
            if (not on_reference and not crosses_label and not crossed_by_leader
                    and not _overlaps(placed + obstacles, cx, cy, half_w, half_h)):
                chosen = (cx, cy)
                break
        if chosen is None:
            omitted.append((text, norm_x, norm_y))
            continue
        cx, cy = chosen
        # End a leader outside its own padded text rectangle. Drawing to the
        # text centre crosses the glyph box in vector exports even when a PNG
        # background happens to cover that part of the line.
        leader_x, leader_y = _leader_endpoint(norm_x, norm_y, cx, cy, half_w, half_h)
        leaders.append((norm_x, norm_y, leader_x, leader_y))
        placed.append((cx, cy, half_w, half_h))
        rows.append({
            "text": text,
            "x": float(xs[index]),
            "y": float(ys[index]),
            "label_x": float(x_min + cx * x_span),
            "label_y": float(y_min + cy * y_span),
            "leader_x": float(x_min + leader_x * x_span),
            "leader_y": float(y_min + leader_y * y_span),
        })
    if omitted:
        recovered = _column_label_positions(anchors, sizes, obstacles, reference_x, threshold_y)
        if recovered is not None:
            rows = []
            for (_, row), point, box in zip(subset.iterrows(), anchors, recovered):
                cx, cy, half_w, half_h = box
                leader_x, leader_y = _leader_endpoint(*point, *box)
                rows.append({"text": str(row["_text"]), "x": float(row["_x"]), "y": float(row["_y"]),
                    "label_x": float(x_min + cx * x_span), "label_y": float(y_min + cy * y_span),
                    "leader_x": float(x_min + leader_x * x_span), "leader_y": float(y_min + leader_y * y_span)})
        else:
            for text, norm_x, norm_y in omitted:
                _LOGGER.warning("volcano label omitted: no non-overlapping slot for feature %r "
                                "(anchor %.4f, %.4f)", text, norm_x, norm_y)
    return rows
