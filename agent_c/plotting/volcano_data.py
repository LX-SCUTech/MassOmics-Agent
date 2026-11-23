"""Shared volcano data and significance semantics for every C renderer."""
from __future__ import annotations

import logging
from copy import deepcopy
import re
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_LOGGER = logging.getLogger(__name__)

# Agent B 的差异统计表随工具命名（mixOmics / metaX / sklearn / SIMCA …），
# 列名大小写与用词不完全一致；渲染器只认右侧规范列名，读入时显式映射。
_VOLCANO_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "log2FC": ("log2FC", "log2fc", "log2FoldChange"),
    "pvalue": ("pvalue", "p_value", "PValue"),
    "padj": ("padj", "FDR", "qvalue"),
    "Significant": ("Significant", "significant"),
    # 原生差异表用大写 VIP；统一成规范小写列名，供联合筛选与 tooltip 共用。
    "vip": ("vip", "VIP", "Vip"),
}


# 特征 ID 候选列：渲染器只在 tooltip / 文字标注中使用，不参与筛选。
_LABEL_COLUMN_CANDIDATES = ("Feature", "feature_id", "name", "metabolite", "feature")
# 生产者显式命名的联合筛选列（VIP ∩ 单变量显著）；未声明时不得自行发明。
_SELECTION_COLUMN_CANDIDATES = ("selected", "Selected", "joint_selected", "is_selected", "selected_joint")
_EFFECT_FIELD_KEYS = ("effect_field", "x_field", "effect_column", "x_column")
_TRUE_FLAGS = frozenset({"true", "1", "yes", "y"})
_FALSE_FLAGS = frozenset({"false", "0", "no", "n", ""})

# 火山图显著性标注的默认条数（Vega 与 matplotlib 共用同一上限）。
DEFAULT_VOLCANO_LABEL_TOP_N = 15


def read_volcano_frame(path) -> pd.DataFrame:
    """读取火山图源表并保留特征 ID 的原始字符串（前导零不能丢）。"""
    columns = list(pd.read_csv(path, nrows=0).columns)
    id_columns = {str(column): str for column in columns if str(column) in _LABEL_COLUMN_CANDIDATES}
    return pd.read_csv(path, dtype=id_columns) if id_columns else pd.read_csv(path)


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
    """把 B 侧变体列名归一到渲染器约定列名（只补列，不覆盖已有同名列，不改数值）。

    ``prefer_adjusted`` 由生产者审计的 ``use_fdr`` 决定：为真时默认纵轴用
    ``-log10(padj)``，否则用 ``-log10(pvalue)``；某一列缺失时才退回另一列。

    ``explicit_y`` 是调用方 ``field_mapping.y``：一旦用户显式指定纵轴来源就完全尊重，
    保留其提供的原生 ``neglog10p``/``pvalue`` 原值，且不再二次取对数。

    生产者原生表可能自带一列由原始 p 值换算的 ``neglog10p``；在审计声明 FDR 且未
    显式映射纵轴时，必须按 ``padj`` 重算默认纵轴，否则会把 FDR 分析画成原始 p 轴。
    """
    out = frame.copy()
    for canonical, candidates in _VOLCANO_COLUMN_ALIASES.items():
        if canonical in out.columns:
            continue
        for name in candidates:
            if name in out.columns:
                out[canonical] = out[name]
                break
    if explicit_y:
        # 用户显式指定纵轴来源：保留原值，不再按审计口径重写（避免 double log）。
        return out
    order = ("padj", "pvalue") if prefer_adjusted else ("pvalue", "padj")
    source = next((column for column in order if column in out.columns), None)
    if source is None:
        # 只有原生 neglog10p 等已变换列时保持原样，交由 prepare 按原口径处理。
        return out
    if not prefer_adjusted and "neglog10p" in out.columns:
        # 未审计 FDR 时生产者提供的原生 -log10(p) 就是真实纵轴，不覆盖。
        return out
    pvalues = pd.to_numeric(out[source], errors="coerce").clip(lower=1e-300)
    out["neglog10p"] = -np.log10(pvalues)
    out.attrs["generated_ordinate"] = {"source_field": source, "transform": "-log10"}
    return out


def resolve_volcano_path(data_dir):
    """按别名解析火山图源表（volcano_results.csv / differential_feature_table.csv）。"""
    from pathlib import Path

    from agent_c.plotting.plot_edit_registry import resolve_plot_data_file

    path = resolve_plot_data_file(Path(data_dir), "volcano_results.csv")
    if path is None:
        raise ValueError("缺少 volcano_results.csv / differential_feature_table.csv")
    return path


def load_volcano_frame(data_dir, config: dict[str, Any]):
    """解析 + 列名归一 + 显著性校验，供语义与 matplotlib 两条链路共用。"""
    frame = read_volcano_frame(resolve_volcano_path(data_dir))
    attach_statistics_audit(frame, data_dir)
    prefer_adjusted = audited_use_fdr(frame.attrs.get("statistics_audit")) is True
    explicit_y = (config.get("field_mapping") or {}).get("y")
    prepared, y_title, p_cut, fc_cut = prepare_volcano_frame(
        normalize_volcano_columns(frame, prefer_adjusted=prefer_adjusted, explicit_y=explicit_y),
        config,
    )
    # Direct annotation consumers use the same observed viewport/font geometry
    # as the renderer, rather than renormalizing only the labelled subset.
    prepared.attrs["label_layout_config"] = compact_volcano_config(prepared, config, p_cut, fc_cut)
    return prepared, y_title, p_cut, fc_cut


def attach_statistics_audit(frame: pd.DataFrame, data_dir) -> None:
    """Bind display semantics to the statistics producer, without changing measurements."""
    path = Path(data_dir) / "method_audit.json"
    if path.is_file():
        audit = json.loads(path.read_text(encoding="utf-8"))
        frame.attrs["statistics_audit"] = audit
        declared = _declared_effect_label((audit.get("differential_statistics") or {}))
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
    column = declared if isinstance(declared, str) and declared in frame.columns else None
    if column is None:
        column = next((name for name in _SELECTION_COLUMN_CANDIDATES if name in frame.columns), None)
    if column is None:
        return None
    return _boolean_flags(frame[column], column)


def _audited_vip_threshold(statistics: dict[str, Any]) -> float | None:
    selection = statistics.get("selection") if isinstance(statistics.get("selection"), dict) else {}
    for container in (statistics, selection):
        for key in ("vip_threshold", "vip_cutoff"):
            value = (container or {}).get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
    return None


def _audited_vip_operator(statistics: dict[str, Any]) -> str:
    """审计声明的 VIP 比较符；未声明时沿用 mixOmics 默认的闭区间 ``>=``。"""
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
    return ">="


def _vip_column(frame: pd.DataFrame) -> str | None:
    """大小写不敏感地定位 VIP 列（原生表用 ``VIP``，规范化后为 ``vip``）。"""
    return next((column for column in frame.columns if str(column).strip().casefold() == "vip"), None)


def attach_statistics_audit(frame: pd.DataFrame, data_dir) -> None:
    """Bind display semantics to the statistics producer, without changing measurements."""
    path = Path(data_dir) / "method_audit.json"
    if path.is_file():
        audit = json.loads(path.read_text(encoding="utf-8"))
        frame.attrs["statistics_audit"] = audit
        frame.attrs["effect_label"] = (audit.get("differential_statistics") or {}).get(
            "effect_label", "log2 Fold Change")


def prepare_volcano_frame(
    frame: pd.DataFrame, config: dict[str, Any],
) -> tuple[pd.DataFrame, str, float | None, float | None]:
    """Return finite data, ordinate label and only geometrically valid reference lines."""
    from agent_c.plotting.plot_theme import resolve_volcano_thresholds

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
    if log_transform:
        if y_field in {"pvalue", "padj"}:
            raw = pd.to_numeric(frame[y_field], errors="coerce")
            y = -np.log10(raw.where(raw.between(0, 1)).clip(lower=1e-300))
        elif y_field == "neglog10p":
            # 归一化阶段已按审计口径对源字段取 -log10，这里直接使用。
            y = pd.to_numeric(frame[y_field], errors="coerce")
        else:
            raise ValueError("-log10 transform requires pvalue or padj")
    else:
        y = pd.to_numeric(frame[y_field], errors="coerce")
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
    thresholds = resolve_volcano_thresholds(config)
    if "use_fdr" in statistics:
        key = "padj" if statistics["use_fdr"] else "p"
        threshold_key = "padj_threshold" if statistics["use_fdr"] else "pvalue_threshold"
        if threshold_key not in statistics or "log2fc_threshold" not in statistics:
            raise ValueError("Audited statistics lack effective significance thresholds")
        thresholds = {key: statistics[threshold_key], "log2fc": statistics["log2fc_threshold"]}
    if "p" in thresholds and "padj" in thresholds:
        raise ValueError("Specify either p or padj significance, not both")
    key = "padj" if "padj" in thresholds else "p"
    column = "padj" if key == "padj" else "pvalue"
    cutoff = float(thresholds[key])
    fc_cut = float(thresholds["log2fc"])
    if not 0 < cutoff <= 1 or not np.isfinite(fc_cut) or fc_cut < 0:
        raise ValueError("Invalid volcano significance or fold-change threshold")
    if column in frame:
        probabilities = pd.to_numeric(frame[column], errors="coerce")
        significant = probabilities.between(0, 1) & probabilities.lt(cutoff)
    elif key == "p" and "neglog10p" in frame and not config.get("field_mapping"):
        # Legacy CSVs sometimes only contain the already transformed raw p value.
        significant = pd.to_numeric(frame["neglog10p"], errors="coerce").gt(-np.log10(cutoff))
    else:
        raise ValueError(f"volcano_results.csv 缺少请求的显著性列: {column}")
    out = frame.copy()
    ordinate = (frame.attrs.get("generated_ordinate") or {}) if y_field == "neglog10p" else {
        "source_field": y_field, "transform": "-log10" if log_transform else "identity"}
    out.attrs["rendered_axes"] = {
        "x": {"source_field": x_field, "transform": "identity"},
        "y": {"encoding_field": y_field, "source_field": ordinate.get("source_field"),
              "transform": ordinate.get("transform") or "as_provided"},
    }
    out.attrs["effect_label"] = resolve_effect_label(str(x_field), statistics)
    ordinate = generated if y_field == "neglog10p" else {
        "source_field": y_field, "transform": "-log10" if log_transform else "identity"}
    out.attrs["rendered_axes"] = {
        "x": {"source_field": x_field, "transform": "identity", "label": out.attrs["effect_label"]},
        "y": {"encoding_field": y_field, "source_field": ordinate.get("source_field"),
              "transform": ordinate.get("transform") or "as_provided"},
    }
    out["_x"] = pd.to_numeric(frame[x_field], errors="coerce")
    out["_y"] = y
    if statistics.get("use_fc_threshold") is False:
        fc_cut = None
    else:
        significant &= out["_x"].abs().ge(fc_cut)
    if statistics and "Significant" in frame:
        # The producer's audited selection is authoritative; C does not select again.
        flags = frame["Significant"].astype(str).str.lower()
        if not flags.isin({"true", "false", "1", "0"}).all():
            raise ValueError("Audited significance column contains invalid flags")
        significant = flags.isin({"true", "1"})
    out["_significant"] = significant.astype(bool)
    out["_status"] = np.where(significant & out["_x"].gt(0), "Upregulated",
                              np.where(significant & out["_x"].lt(0), "Downregulated", "Not significant"))
    # 联合筛选（VIP ∩ 显著）只做展示区分：单变量显著性才是权威，FDR-only 命中不能被隐藏。
    selected = _producer_joint_selection(frame, statistics)
    vip_column = _vip_column(frame)
    if selected is None and vip_column is not None:
        vip_threshold = _audited_vip_threshold(statistics)
        if vip_threshold is not None:
            vip = pd.to_numeric(frame[vip_column], errors="coerce")
            if _audited_vip_operator(statistics) == ">":
                selected = significant & vip.gt(vip_threshold)
            else:
                selected = significant & vip.ge(vip_threshold)
    if selected is not None:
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
    return out.loc[finite], y_label, line_cutoff, fc_cut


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
        return DEFAULT_VOLCANO_LABEL_TOP_N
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
    """Liang-Barsky clipping: does the leader segment cross a placed label box?"""
    left, right = cx - half_w, cx + half_w
    bottom, top = cy - half_h, cy + half_h
    dx, dy = x2 - x1, y2 - y1
    p = (-dx, dx, -dy, dy)
    q = (x1 - left, right - x1, y1 - bottom, top - y1)
    lower, upper = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-12:
            if qi < 0:
                return False
            continue
        t = qi / pi
        if pi < 0:
            lower = max(lower, t)
        else:
            upper = min(upper, t)
        if lower > upper:
            return False
    return upper >= 0 and lower <= 1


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
    width, height = config["figure_size"]
    area = float(width) * float(height)
    fonts = config.setdefault("font_size", {})
    for key, value in {"title": 14, "axis": 11, "legend": 10, "label": 9}.items():
        fonts.setdefault(key, value)
    marks = config.setdefault("marks", {})
    marks.setdefault("size", 36)
    marks.setdefault("top_n", min(12, max(4, int(area / 3.6))))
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
        significant = frame.get("_status", pd.Series(index=frame.index, dtype=object)).astype(str).ne("Not significant")
    label_column = feature_label_column(frame)
    if label_column is None:
        return []
    subset = frame.loc[significant].copy()
    subset = subset.loc[subset[label_column].notna()]
    subset["_text"] = subset[label_column].astype(str).str.strip()
    subset = subset.loc[subset["_text"].ne("")]
    if subset.empty:
        return []
    subset = subset.sort_values(["_y", "_x", "_text"], ascending=[False, False, True], kind="mergesort")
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
    statistics = (frame.attrs.get("statistics_audit") or {}).get("differential_statistics") or {}
    axis_y = (frame.attrs.get("rendered_axes") or {}).get("y") or {}
    probability_field = "padj" if statistics.get("use_fdr") else "pvalue"
    probability_cutoff = statistics.get("padj_threshold" if probability_field == "padj" else "pvalue_threshold")
    threshold_y = None
    if (axis_y.get("source_field") == probability_field and axis_y.get("transform") == "-log10"
            and isinstance(probability_cutoff, (int, float)) and 0 < probability_cutoff <= 1):
        threshold_y = (-np.log10(probability_cutoff) - y_min) / y_span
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


# 差异热图源文件（由 step8 `_write_mixomics_differential_table` 生产）：
# 行=联合筛选命中的 feature_id，列=生物样本，值=log2(x+1)。
DIFFERENTIAL_HEATMAP_SOURCE = "heatmap_differential_matrix.csv"
DIFFERENTIAL_HEATMAP_TRANSFORM = "log2(x+1)"
DIFFERENTIAL_SUMMARY_FILE = "statistical_analysis_mixomics_summary.txt"
DIFFERENTIAL_FULL_TABLE = "differential_feature_table.csv"
EMPTY_SELECTION_MESSAGE = "No features meet the configured selection criteria"

# 零命中「同源证据」必须带真实统计列，单列/残缺文件不能算合法证据。
_DIFFERENTIAL_FULL_COLUMNS = (
    "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
)
_DIFFERENTIAL_NATIVE_SUBSET_COLUMNS = (
    "Feature", "log2FC", "pvalue", "padj", "neglog10p", "Significant", "VIP", "mz", "rt",
)
_DIFFERENTIAL_MULTIGROUP_SUBSET = "statistical_analysis_mixomics_differential.csv"


def _parse_summary_fields(path) -> dict[str, str]:
    """把 producer summary 的 `key: value` 行解析成字典（同键首次出现为准）。"""
    fields: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = raw.partition(":")
        key = key.strip()
        if sep and key and key not in fields:
            fields[key] = value.strip()
    return fields


def _summary_int(fields: dict[str, str], key: str, name: str) -> int:
    """读取精确非负整数计数字段；`0.5`/`1e0`/负数等一律拒绝，不做取整掩盖。"""
    raw = fields.get(key)
    if raw is None:
        raise ValueError(f"{name} 为空但统计摘要缺少 {key}，无法确认是合法零命中")
    text = raw.strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError(f"统计摘要 {key}={raw!r} 不是精确非负整数，无法确认 {name} 的零命中")
    return int(text)


def _require_columns(frame: pd.DataFrame, required, label: str, name: str) -> None:
    """拒绝单列/残缺文件：必须带真实 feature 与统计列。"""
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(f"{label} 缺少必要列 {missing}，无法确认 {name} 的零命中")


def _first_header_field(path) -> str | None:
    """读 CSV 首行第一个字段（header-only 文件也能识别索引列名）。"""
    try:
        with open(path, encoding="utf-8") as handle:
            header = handle.readline().strip()
    except OSError:
        return None
    if not header:
        return None
    return header.split(",")[0].strip().strip('"') or None


def _validate_differential_heatmap_schema(frame: pd.DataFrame, name: str, path) -> None:
    """差异矩阵 schema：索引名 feature_id、至少一个生物样本列、特征 ID 唯一。"""
    header_name = _first_header_field(path)
    if header_name != "feature_id" and frame.index.name != "feature_id":
        raise ValueError(
            f"{name} 索引名必须是 feature_id，实际 {frame.index.name or header_name!r}"
        )
    if len(frame.columns) == 0:
        raise ValueError(f"{name} 缺少生物样本列")
    if frame.index.astype(str).duplicated().any():
        raise ValueError(f"{name} feature_id 重复，无法作为差异热图矩阵")


def _empty_differential_evidence(root, name: str) -> dict[str, Any]:
    """校验「真零命中」证据，返回空面板渲染所需的元数据。

    只有同一 producer 落盘、且摘要 / 筛选子集 / 全量统计表三方一致的零命中才允许空矩阵；
    缺摘要、字段不符、子集非空、全量表为空或缺表一律判为不可信并报错。
    """
    audit_path = root / "method_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.is_file() else {}
    quantitative = audit.get("input_type") == "quantitative_matrix"
    counts = audit.get("counts") or {}
    if audit.get("backend") == "R/ropls" and "n_selected" in counts:
        selected = counts["n_selected"]
        expected = counts.get("n_features")
        if type(selected) is not int or selected != 0 or type(expected) is not int or expected <= 0:
            raise ValueError("Audited ropls counts do not establish a valid empty selection")
        full = pd.read_csv(root / DIFFERENTIAL_FULL_TABLE)
        subset_name = "statistical_analysis_simca_differential.csv"
        subset = pd.read_csv(root / subset_name)
        required = [c for c in _DIFFERENTIAL_FULL_COLUMNS if not quantitative or c not in {"mz", "rt_med"}]
        _require_columns(full, required, "ropls full statistics", name)
        _require_columns(subset, required, "ropls selected statistics", name)
        ids = full["feature_id"].astype(str)
        if (len(full) != expected or not subset.empty or ids.duplicated().any()
                or full["feature_id"].isna().any() or ids.str.strip().eq("").any()):
            raise ValueError("ropls audit, full statistics and selected subset disagree")
        return {"source_file": name, "message": EMPTY_SELECTION_MESSAGE,
                "selected_count": 0, "subset_file": subset_name,
                "threshold_text": "Audited joint selection; no features selected",
                "evidence_source": "method_audit.json counts + full/subset/matrix"}
    summary_path = root / DIFFERENTIAL_SUMMARY_FILE
    if not summary_path.is_file() and audit.get("backend") == "R/ropls":
        summary_path = root / "statistical_analysis_simca_summary.txt"
    if not summary_path.is_file():
        raise ValueError(
            f"{name} 为空且缺少同源 {DIFFERENTIAL_SUMMARY_FILE}；空差异矩阵不能当作合法零命中"
        )
    fields = _parse_summary_fields(summary_path)
    if fields.get("heatmap_matrix_file") != name:
        raise ValueError(
            f"{name} 与统计摘要 heatmap_matrix_file={fields.get('heatmap_matrix_file')!r} 不一致；"
            "无法确认同源零命中"
        )
    for key in ("selected features", "heatmap_matrix_features"):
        if _summary_int(fields, key, name) != 0:
            raise ValueError(f"统计摘要 {key}={fields.get(key)!r} 非 0，与空 {name} 不一致")
    subset_name = fields.get("subset_file")
    if not subset_name or Path(subset_name).name != subset_name or "\\" in subset_name:
        raise ValueError(f"统计摘要缺少合法 subset_file，无法确认 {name} 的零命中来源")
    subset_path = root / subset_name
    if not subset_path.is_file():
        raise ValueError(f"统计摘要指向的筛选子集 {subset_name} 缺失，无法确认 {name} 的零命中")
    subset = pd.read_csv(subset_path)
    if subset_name == _DIFFERENTIAL_MULTIGROUP_SUBSET:
        required = [c for c in _DIFFERENTIAL_FULL_COLUMNS if not quantitative or c not in {"mz", "rt_med"}]
        _require_columns(subset, required, f"筛选子集 {subset_name}", name)
    else:
        required = [c for c in _DIFFERENTIAL_NATIVE_SUBSET_COLUMNS if not quantitative or c not in {"mz", "rt"}]
        _require_columns(subset, required, f"筛选子集 {subset_name}", name)
    if len(subset) != 0:
        raise ValueError(f"筛选子集 {subset_name} 非空，与空 {name} 不一致")
    full_path = root / DIFFERENTIAL_FULL_TABLE
    if not full_path.is_file():
        raise ValueError(f"{name} 为空但缺少全量统计表 {DIFFERENTIAL_FULL_TABLE}，无法确认零命中")
    full = pd.read_csv(full_path)
    required = [c for c in _DIFFERENTIAL_FULL_COLUMNS if not quantitative or c not in {"mz", "rt_med"}]
    _require_columns(full, required, f"全量统计表 {DIFFERENTIAL_FULL_TABLE}", name)
    if full.empty:
        raise ValueError(
            f"全量统计表 {DIFFERENTIAL_FULL_TABLE} 为空，不能把 {name} 的空表当作合法零命中"
        )
    return {
        "source_file": name,
        "message": EMPTY_SELECTION_MESSAGE,
        "selected_count": 0,
        "subset_file": subset_name,
        "threshold_text": fields.get("selection_rule"),
    }


def load_heatmap_frame(data_dir, config):
    """Honor the requested feature selection without escaping the producer directory.

    仅差异热图源 ``heatmap_differential_matrix.csv`` 允许在同源证据成立时为空（真零命中）；
    其他热图源为空、或差异源缺证据/证据不一致，仍按错误处理，不静默出图。
    """
    root = Path(data_dir).resolve()
    name = str(config.get("source_file") or "heatmap_top_vip_matrix.csv")
    if Path(name).name != name or "\\" in name or not (root / name).resolve().is_relative_to(root):
        raise ValueError("Heatmap source_file must be a filename within data_dir")
    path = root / name
    # feature_id 可能是带前导零的数字串（"001" ≠ 1）：按字符串读索引，不做数值推断。
    first_field = _first_header_field(path)
    dtype = {first_field: str} if first_field == "feature_id" else None
    frame = pd.read_csv(path, index_col=0, dtype=dtype)
    audit_path = root / "method_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.is_file() else {}
    import hashlib
    frame.attrs.update({"producer_dir": str(root), "source_path": str(path),
                        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "producer_transform": audit.get("transform_method", "unknown")})
    transform = audit.get("transform_method")
    value_label = {"log2p1": "log2(x+1)", "log10": "log10(x)",
                   "none": "Input measurement scale"}.get(transform)
    if value_label:
        frame.attrs["value_label"] = value_label
    if name == DIFFERENTIAL_HEATMAP_SOURCE:
        _validate_differential_heatmap_schema(frame, name, path)
        if frame.empty:
            frame.attrs["empty_differential_evidence"] = _empty_differential_evidence(root, name)
        else:
            frame.attrs.setdefault("value_label", DIFFERENTIAL_HEATMAP_TRANSFORM)
        return frame
    if frame.empty:
        raise ValueError(f"{name} has no selected features")
    return frame
