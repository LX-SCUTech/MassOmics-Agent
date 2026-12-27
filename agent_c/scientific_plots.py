"""通用科研图型渲染器：HCA 树状图、注释热图、结构网络、化学类别柱图。

接口 ``render_scientific_plot(plot_type, data_dir, output_path, plot_config) -> dict``
读取每类独立视图目录中的 CSV, 输出 PNG/SVG 与渲染审计 JSON, 并返回可序列化的
``facts`` / ``limitations`` / ``semantic_audit``。渲染器不读取 run 根目录、不修改输入,
矩阵视为已处理的显示值(不做 log/z-score), 缺失 RDKit 或不可解析结构时如实记录限制。

``annotated_heatmap`` 的 P1 配置与输出:

* ``row_label=feature_id|annotated``: 仅 ID 标签或富标签。缺省时，任何新配置键
  （``annotation_scope``/``row_label``/``display_top_n``/``page_size``/``sample_group_bar``）
  存在则默认 ``feature_id``，否则保持历史富标签契约。
* ``display_top_n``: 主输出最多显示按 VIP 降序（feature_id 稳定并列）的前 N 行。
* ``page_size``: 完整选集按一次全局行聚类顺序分页，各页共用完整矩阵的色限。主输出
  取 Top-N（若给出 ``display_top_n``），否则取第一页；完整页集合始终覆盖全部选集。
* 未给出 ``display_top_n``/``page_size`` 时，超过 ``_DEFAULT_HEATMAP_PAGE_ROWS``（60）
  行的选集默认按该行数分页，避免把上千行挤压进单图导致标签不可读。仅改显示分页，
  不重选行、不按 VIP 截断、不改任何科研阈值；无 ``display_top_n`` 时主输出为第 1/N 页
  并在标题写出范围（给出 ``display_top_n`` 时主输出仍为 Top-N，页集合覆盖完整选集）。
  ``semantic_audit["pagination"]`` 记录 ``page_size_source``/``auto_page_applied``。
  显式 ``page_size``/``display_top_n`` 优先；``auto_page=False`` 保留旧的单图契约。
* ``sample_group_bar``: 顶部样本组色条；新配置缺省启用，旧配置缺省关闭。
* 紧凑 ID 页行数太少、竖直色标放不下旋转长标签时，色标自动改为热图下方的水平放置
  （完整 ``colorbar_label`` 作为水平标签保留），并按可用宽度/高度限制刻度密度；此几何
  记录在 ``sizing["colorbar_orientation"]``/``colorbar_tick_labels`` 与 ``layout`` 审计中。
* 分页输出通过兼容扩展字段暴露：``outputs["pages"]``（每页 ``page``/``n_rows``/
  ``feature_ids``/``title``/``sizing``/``outputs``/``layout_checks``）与
  ``semantic_audit["pagination"]``（含 ``total_selected_rows``、``global_row_order``、
  ``main_page_feature_ids``、``main_page_title``、``n_pages``、``shared_color_limits``、
  ``pages``）。主输出 ``outputs.png/svg/render_audit`` 语义不变。
* ``semantic_audit["title"]`` 记录主图标题（Top-N 时含 ``Top N of total``），
  ``semantic_audit["sizing"]`` 记录实际完成几何（``layout_mode``/``label_fontsize_pt``/
  ``heat_width_mm``/``label_width_mm``/``row_height_mm``/图幅英寸）。``layout`` 审计在
  组色条加入后量测，``layout["axes"]["sample_group_bar"]`` 与对应检查保留真实几何。

``annotated_network`` 的论文 Fig.4 式重构（完整网络 + 代表性结构 + 类别覆盖）:

* 完整网络始终绘制全部节点与边；``checks["all_nodes_drawn"]``、
  ``network["n_nodes"]``/``n_edges``/``node_ids`` 与 ``network_nodes.csv`` 一致，
  保留完整节点及连线，坐标缺失时重新计算布局并记录。
* ``focus_metric=auto|degree|annotation|vip`` 与 ``focus_top_n``（或显式 ``focus_nodes``
  列表）选出确定性重点节点。排序键逐字记录在 ``network["focus"]["sort_key"]``，完整
  排名表在 ``network["focus"]["records"]``。``auto`` 先注释后边度数；``degree`` 仅按
  边度数；``annotation`` 先注释后 VIP；``vip`` 需要真实 ``vip`` 列，缺失时报告实际可用数量。``focus_top_n=0`` 表示不设重点，但完整网络
  与结构仍按度数顺序取候选。
* 代表结构只取重点节点里能通过 RDKit 解析的真实 SMILES；缺 SMILES 或无法解析的节点
  只写入 limitation，不生成占位结构。结构条目保留 ``node_id``/``smiles``/
  ``compound_name``/``chemical_class``/``is_annotated``。图内解释性 ID 标签与 ``#n``
  编号只给真实节点。
* ``show_class_distribution``（默认开）在右侧面板绘制按唯一 feature 计数的类别分布，
  显式保留 ``Unknown``，并按声明的 ``classification_source`` 标出
  direct/inferred/unlabeled 证据分组（只是显示分组，不重新鉴定身份）。``class_panel_top_n``
  （默认 12）控制显示类别数，其余类别聚合为 ``Other``；实际显示与聚合写入
  ``network["class_distribution"]``。当 ``Unknown`` 计数大于任一命名类别的两倍时，
  ``Unknown`` 不再占用命名类别的共享 x 尺度，而是改为显式 off-scale 行 + 文字标注真实
  计数与占比（``unknown_scale_split``/``unknown_share``/``axis_max`` 记录该缩放决定，
  Unknown 真实计数仍保留在 ``displayed_classes``/``displayed_counts``）；紧凑版式过长
  类别标签在轴刻度上换行（至多两行）并对超长部分加省略号（``truncated_class_labels``
  记录映射，完整名称仍保留在审计中）。
* ``publication_style=True``（默认 False，旧 API 与旧测试完全不变）改用紧凑论文版式
  （默认 7.2x6.0 in，可被 ``figure_size`` 覆盖）：顶行最多 ``max_structures`` 个真实结构，
  标题固定为 ``#n feature_id``、字号 >=7pt；下方为 ``network_context``（全部节点与边，
  背景节点灰色）、``network_focus``（仅重点节点的真实诱导子图）与类别覆盖面板。
  结构编号在两种版式中都用 ``enumerate(structures, start=1)`` 一次性赋给
  ``structure["number"]``，图内 ``#n``、结构 CSV 与审计一一对应。
  重点放大排除的只是已画在上下文里的背景节点，其数量与 ID 写入
  ``network["publication_layout"]["counts"]``/``background_only_feature_ids``，重点节点与
  诱导边分别导出 ``<stem>.focus_nodes.csv``/``<stem>.focus_edges.csv``；``Unknown`` 计数
  始终保留。``network["publication_layout"]["enabled"]`` 区分两种版式。

``chemical_class_bar`` 在 ``chemical_class_counts.csv`` 上保持 source 一致着色，
并新增 ``classification_evidence`` 审计：按声明 source 把已命名类别分为
direct（如 library/ms2/database/external）与 inferred（如 heuristic/name/smiles/
ClassyFire）两组，source 无法归类的单独列 ``unlabeled``，``Unknown`` 类别独立计数，
因此覆盖图不把未验证身份混入已鉴定。
"""
from __future__ import annotations

import json
import math
import textwrap
import warnings
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

from agent_c.plotting import plot_language as pl  # noqa: E402

SCIENTIFIC_PLOT_TYPES = frozenset(
    {
        "feature_abundance",
        "hca_dendrogram",
        "annotated_heatmap",
        "annotated_network",
        "chemical_class_bar",
    }
)

_UNKNOWN_LABEL = "Unknown"

_LINKAGE_METHODS = frozenset({"single", "complete", "average", "weighted", "centroid", "median", "ward"})

# data_audit.json keys mapped to a reader-facing label; only method/transform/notes are surfaced.
_DATA_AUDIT_FACT_KEYS = (
    ("method", "data preparation method"),
    ("method_summary", "data preparation method"),
    ("analysis_method", "analysis method"),
    ("transformations", "data transformations"),
    ("transforms", "data transformations"),
    ("data_transform", "data transformation"),
    ("normalization", "normalization"),
    ("scale", "scaling"),
    ("expression", "expression handling"),
    ("notes", "processing notes"),
    ("summary", "processing summary"),
)


# --------------------------------------------------------------------------- generic helpers


def _read_csv(path: Path) -> pd.DataFrame:
    """读取视图 CSV；ID/标签列按字符串读入以保留前导零（如 '001'）。"""
    if not path.is_file():
        raise FileNotFoundError(f"Required input file not found: {path}")
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception as exc:  # EmptyDataError / ParserError / UnicodeDecodeError ...
        raise ValueError(f"Failed to parse CSV {path}: {exc}") from exc


def _require_columns(df: pd.DataFrame, columns: list[str], path: Path) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(
            f"{path.name} is missing required column(s) {missing}; observed columns: {list(df.columns)}"
        )


def _to_float(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _to_int(value: Any) -> int | None:
    out = _to_float(value)
    if out is None or out != int(out):
        return None
    return int(out)


def _shorten(text: Any, limit: int = 28) -> str:
    text = str(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _clean_text(value: Any, fallback: str = "") -> str:
    if value is None:
        return fallback
    if not isinstance(value, str) and pd.isna(value):
        return fallback
    text = str(value).strip()
    return text or fallback


def _localized_title(
    plot_type: str,
    cfg: dict[str, Any],
    default_key: str,
) -> tuple[str, dict[str, Any], str]:
    """Resolve the rendered title and keep the requested text for the audit."""
    language = pl.language_of(cfg)
    default = pl.text(default_key, language)
    requested = cfg.get("title_requested") or cfg.get("title")
    audit = pl.title_audit(plot_type, requested, language, default=default)
    return str(audit["rendered"]), audit, language


def _primary_png_path(output_path: str | Path) -> Path:
    path = Path(output_path)
    if path.suffix.lower() != ".png":
        path = path.with_suffix(".png")
    return path


def _render_audit_path(png_path: Path) -> Path:
    return png_path.with_name(f"{png_path.stem}.render_audit.json")


def _save_figure(fig: plt.Figure, png_path: Path) -> tuple[str, str, str]:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    # 投稿输出使用 600 dpi；超大面积图保留 200 dpi 并如实记录，避免内存峰值。
    area = float(fig.get_figwidth() * fig.get_figheight())
    dpi = 600 if area <= 150.0 else 200
    svg_path = png_path.with_suffix(".svg")
    pdf_path = png_path.with_suffix(".pdf")
    from fontTools.ttLib import TTFont
    from matplotlib import font_manager

    # CFF outlines (including Noto CJK TTC) must not be embedded as TrueType.
    # Matplotlib Type3 embeds vector glyph outlines; SVG keeps editable text.
    font_path = font_manager.findfont(font_manager.FontProperties())
    with TTFont(font_path, fontNumber=0, lazy=True) as font:
        pdf_fonttype = 3 if "CFF " in font or "CFF2" in font else 42
    with matplotlib.rc_context({"svg.fonttype": "none", "pdf.fonttype": pdf_fonttype,
                                "ps.fonttype": pdf_fonttype}):
        from agent_c.plotting.journal_export import export_matplotlib_figure

        report = export_matplotlib_figure(fig, png_path, dpi=dpi)
        if report.get("svg"):
            svg_path.write_bytes(Path(report["svg"]).read_bytes())
    plt.close(fig)
    return str(png_path), str(svg_path), str(pdf_path)


def _audit_pdf_quality(pdf_path: str | None) -> dict[str, Any]:
    """对最终 PDF 运行现有碰撞检测；缺 PDF/依赖时如实记 unverified，不伪装 PASS。"""
    if not pdf_path or not Path(pdf_path).is_file():
        return {"status": "unverified", "verdict": "NOT AUDITABLE",
                "reason": "final PDF not available", "fail_count": 0, "warn_count": 0}
    try:
        from agent_c.quality_gates.collision_detection import audit_pdf
    except ImportError as exc:  # pragma: no cover - dependency absence path
        return {"status": "unverified", "verdict": "NOT AUDITABLE",
                "reason": f"PyMuPDF unavailable: {exc}", "fail_count": 0, "warn_count": 0}
    try:
        result = audit_pdf(Path(pdf_path))
    except Exception as exc:
        return {"status": "unverified", "verdict": "NOT AUDITABLE",
                "reason": f"collision audit could not run: {exc}",
                "fail_count": 0, "warn_count": 0}
    summary = result.get("summary") or {}
    return {
        "status": "checked",
        "verdict": result.get("verdict", "UNKNOWN"),
        "auditable": bool(result.get("auditable")),
        "fail_count": int(summary.get("fail", 0)),
        "warn_count": int(summary.get("warn", 0)),
        "pdf": str(pdf_path),
        "detail": result,
    }


def _panel_alignment_audit(
    fig: plt.Figure,
    axes: list[Any],
    *,
    panel_ids: dict[Any, str] | None = None,
    exemptions: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """用现有 panel_alignment API 记录实际布局几何并给出对齐判定。"""
    try:
        from agent_c.quality_gates.panel_alignment import (
            audit_layout_manifest,
            matplotlib_layout_manifest,
        )
    except ImportError as exc:  # pragma: no cover - dependency absence path
        return None, {"applicable": True, "auditable": False, "verdict": "NOT AUDITABLE",
                      "reason": f"panel auditor unavailable: {exc}"}
    try:
        manifest = matplotlib_layout_manifest(
            fig,
            axes=axes,
            panel_ids=panel_ids,
            exemptions=exemptions or [],
        )
        report = audit_layout_manifest(manifest)
    except Exception as exc:
        return None, {"applicable": True, "auditable": False, "verdict": "NOT AUDITABLE",
                      "reason": f"panel audit could not run: {exc}"}
    report["axes_exempted"] = [str(axis.get_gid() or axis.get_label() or "?") for axis in axes
                               if axis.get_visible() is False]
    return manifest, report


def _finalize(
    plot_type: str,
    png_path: Path,
    svg_path: str,
    facts: list[str],
    limitations: list[str],
    semantic_audit: dict[str, Any],
    pdf_path: str | None = None,
) -> dict[str, Any]:
    audit_path = _render_audit_path(png_path)
    audit = _json_safe(semantic_audit)
    if not isinstance(audit, dict):
        audit = {"value": audit}
    outputs = audit.setdefault("outputs", {})
    if not isinstance(outputs, dict):
        outputs = {}
        audit["outputs"] = outputs
    outputs.update({"png": str(png_path), "svg": str(svg_path), "render_audit": str(audit_path)})
    if pdf_path:
        outputs["pdf"] = str(pdf_path)
    audit["svg_fonttype"] = "none"
    quality = _audit_pdf_quality(pdf_path)
    audit["quality"] = quality
    result = {
        "plot_type": plot_type,
        "output_path": str(png_path),
        "outputs": {
            "png": str(png_path),
            "svg": str(svg_path),
            "render_audit": str(audit_path),
        },
        "facts": [str(item) for item in facts],
        "limitations": [str(item) for item in limitations],
        "semantic_audit": audit,
        "quality": quality,
    }
    if pdf_path:
        result["outputs"]["pdf"] = str(pdf_path)
    _write_json(audit_path, result)
    return result


def _json_safe(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(key): _json_safe(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(value) for value in obj]
    if isinstance(obj, (set, frozenset)):
        return [_json_safe(value) for value in sorted(obj, key=str)]
    if hasattr(obj, "item"):
        try:
            return _json_safe(obj.item())
        except Exception:
            pass
    if hasattr(obj, "tolist"):
        try:
            return _json_safe(obj.tolist())
        except Exception:
            pass
    return str(obj)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(_json_safe(payload), handle, ensure_ascii=False, indent=2)




def _load_data_audit(data_dir: Path) -> tuple[dict[str, Any], str | None]:
    path = Path(data_dir) / "data_audit.json"
    if not path.is_file():
        return {}, f"data_audit.json not found in {Path(data_dir)}; upstream audit unavailable."
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception as exc:
        return {}, f"data_audit.json could not be parsed ({exc}); upstream audit unavailable."
    if not isinstance(payload, dict):
        return {"value": payload}, None
    return payload, None


def _format_audit_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        parts = [_format_audit_value(item) for item in value]
        return "; ".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = [f"{key}={_format_audit_value(val)}" for key, val in value.items()]
        return "; ".join(part for part in parts if part)
    text = str(value).strip()
    return text if len(text) <= 300 else text[:297] + "..."


def _merge_data_audit(
    data_audit: dict[str, Any],
    audit_limitation: str | None,
    facts: list[str],
    limitations: list[str],
) -> None:
    """从上游 data_audit.json 提取方法/变换/限制, 不向科研读者暴露文件实现细节。"""
    if data_audit:
        for key, label in _DATA_AUDIT_FACT_KEYS:
            value = data_audit.get(key)
            if value in (None, "", [], {}):
                continue
            text = _format_audit_value(value)
            if text:
                facts.append(f"Upstream {label}: {text}.")
        upstream_limits = data_audit.get("limitations")
        if isinstance(upstream_limits, list):
            for note in upstream_limits:
                limitations.append(f"upstream data preparation limitation: {note}")
    if audit_limitation:
        limitations.append(audit_limitation)


def _dedupe_or_reject(
    frame: pd.DataFrame,
    id_column: str,
    value_columns: list[str],
    label: str,
    limitations: list[str],
) -> pd.DataFrame:
    """重复 ID：完全相同则显式去重，值冲突则报错，不静默保留第一行。"""
    repeated = frame[id_column].duplicated(keep=False)
    if not repeated.any():
        return frame
    conflicts: list[str] = []
    for key, group in frame.loc[repeated].groupby(id_column, sort=False):
        if group[value_columns].drop_duplicates().shape[0] > 1:
            conflicts.append(str(key))
    if conflicts:
        raise ValueError(
            f"{label} has conflicting duplicate {id_column} row(s): {conflicts[:5]}."
        )
    deduped = frame.drop_duplicates(subset=[id_column], keep="first")
    limitations.append(
        f"{label} had {int(repeated.sum())} repeated {id_column} row(s) with identical values; "
        "de-duplicated explicitly."
    )
    return deduped


def _require_finite(series: pd.Series, label: str) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    if not np.isfinite(numeric.to_numpy(dtype=float)).all():
        bad = [str(idx) for idx in numeric.index[~np.isfinite(numeric.to_numpy(dtype=float))]][:5]
        raise ValueError(f"{label} contains non-numeric/non-finite value(s) at rows {bad}.")
    return numeric.astype(float)


def _color_map_for(
    labels: list[Any],
    palette: dict[str, str] | None = None,
    *,
    semantic_order: list[str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """按语义标签分配颜色：同一标签跨图同色，行序变化不改色，用户配色优先。"""
    from agent_c.plotting.plot_theme import semantic_color_map

    unique: list[str] = []
    for label in labels:
        text = str(label)
        if text not in unique:
            unique.append(text)
    colors = semantic_color_map(unique, palette=palette, semantic_order=semantic_order)
    return colors, unique


# Unknown-class tokens are normalized to the single displayed label so lowercase "unknown"
# or "unclassified" rows never masquerade as named chemistry.
_UNKNOWN_CLASS_TOKENS = frozenset(
    {"", "unknown", "unclassified", "unassigned", "none", "na", "n/a", "not classified", "no class"}
)
# Evidence grouping is a *display* split derived from the declared classification_source token.
# It never re-verifies an identity; it only keeps inferred/heuristic labels out of the
# "direct evidence" bucket. Tokens are documented in the render audit.
_DIRECT_EVIDENCE_TOKENS = (
    "external", "library", "database", "ms2", "ms1", "standard", "authentic", "measured",
    "user_provided",
)
_INFERRED_EVIDENCE_TOKENS = (
    "heuristic", "propagat", "inferred", "predict", "classyfire", "npclassifier",
    "smiles", "name", "network", "taxonomy", "rule",
)


def _normalize_class_label(value: Any) -> str:
    """把空/unknown/unclassified 等统一显示为 Unknown，其余保留原始类别文本。"""
    text = _clean_text(value, _UNKNOWN_LABEL)
    return _UNKNOWN_LABEL if text.strip().casefold() in _UNKNOWN_CLASS_TOKENS else text


def _source_evidence_group(source: Any) -> str:
    """按声明 source token 返回 direct/inferred/unlabeled/unknown；不重新鉴定身份。"""
    text = _clean_text(source, "").strip().casefold()
    if text in _UNKNOWN_CLASS_TOKENS:
        return "unknown"
    if any(token in text for token in _INFERRED_EVIDENCE_TOKENS):
        return "inferred"
    if any(token in text for token in _DIRECT_EVIDENCE_TOKENS):
        return "direct"
    return "unlabeled"


def _fallback_positions(node_ids: list[str]) -> dict[str, tuple[float, float]]:
    """为缺少坐标的节点生成确定性位置，不移动已有布局中的节点。"""
    total = len(node_ids)
    return {
        str(node_id): (
            float(math.cos(2.0 * math.pi * index / total)),
            float(math.sin(2.0 * math.pi * index / total)),
        )
        for index, node_id in enumerate(node_ids)
    }


def _empty_selection_result(
    plot_type: str,
    png_path: Path,
    title: str,
    message: str,
    data_audit: dict[str, Any],
) -> dict[str, Any]:
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.axis("off")
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.text(0.5, 0.5, message, ha="center", va="center", fontsize=12, color="#555555", wrap=True)
    png, svg, pdf = _save_figure(fig, png_path)
    semantic_audit = {
        "plot_type": plot_type,
        "input_files": [],
        "counts": {"rows": 0},
        "transformations": [],
        "checks": {"empty_selection": True},
        "data_audit": data_audit,
        "outputs": {"png": png, "svg": svg, "pdf": pdf},
    }
    facts = [f"No {plot_type} data rows were provided; empty-selection panel rendered."]
    limitations = [message]
    return _finalize(plot_type, png_path, svg, facts, limitations, semantic_audit, pdf)


# --------------------------------------------------------------------------- chemical_class_bar


def render_chemical_class_bar(
    data_dir: Path,
    output_path: Path,
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    cfg = dict(plot_config or {})
    root = Path(data_dir)
    png_path = _primary_png_path(output_path)
    plot_type = "chemical_class_bar"
    title, title_audit, language = _localized_title(
        plot_type, cfg, "chemical_class_default_title"
    )

    path = root / "chemical_class_counts.csv"
    frame = _read_csv(path)
    _require_columns(frame, ["chemical_class", "count", "classification_source"], path)
    data_audit, audit_limitation = _load_data_audit(root)
    if len(frame) == 0:
        return _empty_selection_result(
            plot_type,
            png_path,
            title,
            pl.text("no_chemical_class_rows", language),
            data_audit,
        )

    records: list[tuple[str, str, int]] = []
    for index, rec in enumerate(frame.to_dict("records")):
        class_name = _normalize_class_label(rec.get("chemical_class"))
        source_name = _clean_text(rec.get("classification_source"), _UNKNOWN_LABEL)
        count = _to_int(rec.get("count"))
        if count is None:
            raise ValueError(
                f"chemical_class_counts.csv row {index} has a non-integer/non-finite count: {rec.get('count')!r}."
            )
        if count < 0:
            raise ValueError(f"chemical_class_counts.csv row {index} has a negative count: {count}.")
        records.append((class_name, source_name, count))

    limitations: list[str] = []
    facts: list[str] = []

    aggregated: dict[tuple[str, str], int] = {}
    for class_name, source_name, count in records:
        key = (class_name, source_name)
        aggregated[key] = aggregated.get(key, 0) + count
    repeated_pairs = len(records) - len(aggregated)
    if repeated_pairs:
        limitations.append(
            f"{repeated_pairs} repeated (chemical_class, classification_source) row(s) were summed, "
            "not treated as independent observations."
        )

    class_totals: dict[str, int] = {}
    source_totals: dict[str, int] = {}
    class_sources: dict[str, list[str]] = {}
    evidence_counts = {"direct": 0, "inferred": 0, "unlabeled": 0, "unknown": 0}
    for (class_name, source_name), count in aggregated.items():
        class_totals[class_name] = class_totals.get(class_name, 0) + count
        source_totals[source_name] = source_totals.get(source_name, 0) + count
        class_sources.setdefault(class_name, [])
        if source_name not in class_sources[class_name]:
            class_sources[class_name].append(source_name)
        if class_name == _UNKNOWN_LABEL:
            evidence_counts["unknown"] += count
        else:
            group = _source_evidence_group(source_name)
            evidence_counts[group if group != "unknown" else "unlabeled"] += count

    classes = sorted(class_totals, key=lambda name: (-class_totals[name], name))
    class_colors, _ = _color_map_for(classes, cfg.get("palette") or {})
    source_order = sorted(source_totals)
    unknown_count = int(class_totals.get(_UNKNOWN_LABEL, 0))
    known = [name for name in classes if name != _UNKNOWN_LABEL]
    total = int(sum(class_totals.values()))
    classified_count = total - unknown_count
    fig, (ax, coverage_ax) = plt.subplots(
        1, 2, figsize=(max(9.0, min(19.0, 0.9 * len(known) + 6)), 5.0),
        gridspec_kw={"width_ratios": [3, 1], "wspace": 0.55},
    )
    y = np.arange(len(known))
    ax.barh(y, [class_totals[name] for name in known], color=[class_colors[name] for name in known])
    padding = max([class_totals[name] for name in known] or [1]) * 0.025
    for yi, name in zip(y, known):
        ax.text(class_totals[name] + padding, yi, str(class_totals[name]), ha="left", va="center", fontsize=8)
    ax.set_yticks(y)
    ax.set_yticklabels(known, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlim(0, max([class_totals[name] for name in known] or [1]) * 1.16)
    ax.set_xlabel(pl.text("classified_feature_count", language))
    ax.set_title(title)
    if not known:
        ax.text(
            0.5,
            0.5,
            pl.text("no_classified_features", language),
            transform=ax.transAxes,
            ha="center",
        )
    # 覆盖面板把"已命名但仅启发式推断"和"类别未知"分开，避免把未验证身份算作直接鉴定。
    evidence_order = ["direct", "inferred", "unlabeled", "unknown"]
    evidence_labels = {
        "direct": pl.text("direct_evidence", language),
        "inferred": pl.text("inferred_heuristic", language),
        "unlabeled": pl.text("source_unlabeled", language),
        "unknown": pl.text("unknown_class", language),
    }
    evidence_colors = {
        "direct": "#4477AA",
        "inferred": "#EE8866",
        "unlabeled": "#9A8FB8",
        "unknown": "#999999",
    }
    coverage_values = [int(evidence_counts[key]) for key in evidence_order]
    coverage_ax.bar(
        range(len(evidence_order)),
        coverage_values,
        color=[evidence_colors[key] for key in evidence_order],
    )
    coverage_ax.set_xticks(range(len(evidence_order)))
    coverage_ax.set_xticklabels(
        [evidence_labels[key].replace(" ", "\n").replace("/", "/\n")
         for key in evidence_order], rotation=0, ha="center", fontsize=7
    )
    coverage_ax.set_ylabel(pl.text("all_network_features", language))
    coverage_ax.set_title(
        pl.text("coverage_classified", language, classified=classified_count, total=total)
    )
    coverage_ax.set_ylim(0, max(coverage_values + [1]) * 1.18)
    for index, value in enumerate(coverage_values):
        coverage_ax.annotate(str(value), (index, value), xytext=(0, 4), textcoords="offset points",
                             ha="center", va="bottom", fontsize=8)
    if cfg.get("publication_style"):
        coverage_ax.clear()
        fig.set_size_inches(7.2, 4.2)
        fig.subplots_adjust(left=.32, right=.96, bottom=.18, top=.86, wspace=.7)
        ax.set_title(pl.text("chemical_categories", language), fontsize=10, loc="left", fontweight="bold")
        ax.set_title("", loc="center")
        ax.set_yticklabels(["\n".join(_wrap_text_to_width(name, 25)) for name in known], fontsize=8)
        ax.set_xlabel(pl.text("classified_features", language), fontsize=8)
        ax.tick_params(labelsize=8)
        ax.spines[["top", "right"]].set_visible(False)
        fig.set_size_inches(11.2, 5.6)
        coverage_ax.axis("off")
        coverage_ax.text(0, 1, pl.text("coverage", language), transform=coverage_ax.transAxes,
                         fontsize=10, fontweight="bold", va="top")
        coverage_ax.text(
            0,
            .83,
            pl.text("classified_ratio", language, classified=classified_count, total=total),
            transform=coverage_ax.transAxes,
            fontsize=11,
            va="top",
            color="#386A82",
        )
        coverage_ax.text(
            0,
            .61,
            pl.text(
                "unknown_coverage",
                language,
                count=unknown_count,
                share=f"{unknown_count / max(total, 1):.1%}",
            ),
            transform=coverage_ax.transAxes,
            fontsize=9,
            va="top",
            color="#626970",
        )
        coverage_ax.text(
            0,
            .38,
            pl.text(
                "category_evidence",
                language,
                direct=evidence_counts["direct"],
                inferred=evidence_counts["inferred"],
                unlabeled=evidence_counts["unlabeled"],
            ),
            transform=coverage_ax.transAxes,
            fontsize=8,
            va="top",
            linespacing=1.5,
        )
    layout_manifest, panel_report = _panel_alignment_audit(fig, [ax, coverage_ax])
    png, svg, pdf = _save_figure(fig, png_path)
    facts.extend([
        f"{len(classes)} chemical classes with {total} feature counts rendered.",
        f"Unknown class present: {unknown_count > 0} (total count {unknown_count}).",
        f"Classified coverage: {classified_count}/{total}; Unknown is shown separately in gray.",
        "Classification evidence grouping is a display label from classification_source, not a "
        f"re-identification: direct={evidence_counts['direct']}, "
        f"inferred/heuristic={evidence_counts['inferred']}, "
        f"source-unlabeled={evidence_counts['unlabeled']}, unknown-class={evidence_counts['unknown']}.",
        "Bars are colored by chemical_class; multiple classification sources are retained in the audit.",
    ])
    if not known:
        facts.append(f"All {total} counted features fall in the Unknown class; no feature was assigned a named class.")
    _merge_data_audit(data_audit, audit_limitation, facts, limitations)
    semantic_audit = {
        "plot_type": plot_type,
        "language": language,
        "title": title,
        "title_audit": title_audit,
        "input_files": ["chemical_class_counts.csv"],
        "counts": {
            "n_classes": len(classes),
            "total_count": total,
            "unknown_class_count": unknown_count,
            "classified_count": classified_count,
        },
        "class_counts": {name: int(class_totals[name]) for name in classes},
        "source_counts": {name: int(source_totals[name]) for name in source_order},
        "classification_sources": source_order,
        "class_sources": {name: class_sources[name] for name in classes},
        "classification_evidence": {
            "grouping_basis": "declared classification_source token match; display grouping only",
            "direct_tokens": list(_DIRECT_EVIDENCE_TOKENS),
            "inferred_tokens": list(_INFERRED_EVIDENCE_TOKENS),
            "counts": {key: int(evidence_counts[key]) for key in evidence_order},
            "classified": classified_count,
            "unknown_class": unknown_count,
            "total": total,
        },
        "color_encoding": "chemical_class",
        "palette": class_colors,
        "unknown_separated": True,
        "transformations": ["sorted by class total descending; repeated (class, source) rows summed"],
        "layout_manifest": layout_manifest,
        "panel_alignment": panel_report,
        "checks": {
            "includes_unknown": _UNKNOWN_LABEL in classes,
            "unknown_class_separated": unknown_count > 0,
            "class_colors_match_bars": True,
        },
        "data_audit": data_audit,
    }
    return _finalize(plot_type, png_path, svg, facts, limitations, semantic_audit, pdf)


# --------------------------------------------------------------------------- hca_dendrogram


def render_hca_dendrogram(
    data_dir: Path,
    output_path: Path,
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    cfg = dict(plot_config or {})
    root = Path(data_dir)
    png_path = _primary_png_path(output_path)
    plot_type = "hca_dendrogram"
    title, title_audit, language = _localized_title(plot_type, cfg, "hca_default_title")

    samples_path = root / "hca_samples.csv"
    linkage_path = root / "hca_linkage.csv"
    samples = _read_csv(samples_path)
    _require_columns(samples, ["Sample", "Group"], samples_path)
    linkage = _read_csv(linkage_path)
    _require_columns(linkage, ["left", "right", "distance", "count"], linkage_path)

    data_audit, audit_limitation = _load_data_audit(root)

    if len(linkage) != 0 and len(samples) == 0:
        raise ValueError("hca_linkage.csv contains merges while hca_samples.csv has no samples.")
    if len(samples) == 0:
        return _empty_selection_result(
            plot_type,
            png_path,
            title,
            pl.text("no_hca_samples", language),
            data_audit,
        )

    labels = [str(item) for item in samples["Sample"].tolist()]
    if len(set(labels)) != len(labels):
        raise ValueError("hca_samples.csv contains duplicate Sample labels; leaf/linkage mapping is ambiguous.")
    groups = [
        str(item).strip() or _UNKNOWN_LABEL
        for item in samples["Group"].astype("string").fillna(_UNKNOWN_LABEL).tolist()
    ]
    n_samples = len(labels)

    if n_samples == 1:
        if len(linkage) != 0:
            raise ValueError("hca_linkage.csv has merges for a single-sample dataset.")
        return _empty_selection_result(
            plot_type,
            png_path,
            title,
            pl.text("single_hca_sample", language),
            data_audit,
        )
    if len(linkage) != n_samples - 1:
        raise ValueError(
            f"hca_linkage.csv must contain N-1={n_samples - 1} merges for {n_samples} samples, "
            f"found {len(linkage)}."
        )

    z = np.zeros((n_samples - 1, 4), dtype=float)
    for i, rec in enumerate(linkage[["left", "right", "distance", "count"]].to_dict("records")):
        left = _to_float(rec["left"])
        right = _to_float(rec["right"])
        distance = _to_float(rec["distance"])
        cluster_count = _to_float(rec["count"])
        if left is None or right is None or left != int(left) or right != int(right):
            raise ValueError(f"hca_linkage.csv row {i} has non-integer child indices: {rec}.")
        li, ri = int(left), int(right)
        if li == ri:
            raise ValueError(f"hca_linkage.csv row {i} merges a cluster with itself (index {li}).")
        if not (0 <= li < n_samples + i) or not (0 <= ri < n_samples + i):
            raise ValueError(
                f"hca_linkage.csv row {i} references child index outside range for merge {i}: ({li}, {ri})."
            )
        if distance is None or distance < 0:
            raise ValueError(f"hca_linkage.csv row {i} has invalid distance: {rec['distance']!r}.")
        if cluster_count is None or cluster_count < 2:
            raise ValueError(f"hca_linkage.csv row {i} has invalid cluster count: {rec['count']!r}.")
        z[i] = [li, ri, distance, cluster_count]
    if abs(z[-1, 3] - n_samples) > 1e-6:
        raise ValueError(
            f"hca_linkage.csv root cluster count {z[-1, 3]:g} does not equal sample count {n_samples}."
        )

    try:
        from scipy.cluster.hierarchy import dendrogram
    except ImportError as exc:
        raise RuntimeError("scipy is required to render an hca_dendrogram from a linkage matrix.") from exc

    group_colors, group_order = _color_map_for(
        groups, cfg.get("palette") if isinstance(cfg.get("palette"), dict) else None
    )
    width = max(6.0, min(22.0, 0.5 * n_samples + 2.5))
    height = max(5.0, min(14.0, 3.5 + 0.06 * n_samples))
    fig, ax = plt.subplots(figsize=(width, height))
    ddata = dendrogram(
        z,
        labels=labels,
        ax=ax,
        leaf_rotation=90,
        leaf_font_size=9,
        color_threshold=0.0,
        above_threshold_color="#666666",
    )
    for tick, leaf_index in zip(ax.get_xticklabels(), ddata["leaves"]):
        tick.set_color(group_colors[groups[leaf_index]])
    ax.set_ylabel(pl.axis_text("Linkage distance", language))
    ax.set_title(title)
    if len(group_order) <= 12:
        handles = [Patch(facecolor=group_colors[g], label=g) for g in group_order]
        ax.legend(
            handles=handles,
            title=pl.text("group", language),
            loc="upper right",
            fontsize=8,
            frameon=False,
        )
    layout_manifest, panel_report = _panel_alignment_audit(fig, [ax])
    png, svg, pdf = _save_figure(fig, png_path)

    leaf_order = [labels[int(i)] for i in ddata["leaves"]]
    limitations: list[str] = []
    facts = [
        f"{n_samples} samples across {len(group_order)} group(s) rendered as a scipy linkage dendrogram.",
        f"{len(linkage)} linkage merges consumed from hca_linkage.csv (N-1 = {n_samples - 1} satisfied).",
        f"Linkage distance range: {float(z[:, 2].min()):.4g} to {float(z[:, 2].max()):.4g}.",
        f"Leaf order: {leaf_order}.",
    ]
    _merge_data_audit(data_audit, audit_limitation, facts, limitations)
    semantic_audit = {
        "plot_type": plot_type,
        "language": language,
        "title": title,
        "title_audit": title_audit,
        "input_files": ["hca_samples.csv", "hca_linkage.csv"],
        "counts": {"n_samples": n_samples, "n_merges": int(len(linkage)), "n_groups": len(group_order)},
        "groups": group_order,
        "leaf_order": leaf_order,
        "group_colors": group_colors,
        "linkage_distance_range": [float(z[:, 2].min()), float(z[:, 2].max())],
        "transformations": ["consumed the provided scipy linkage matrix as-is (no re-clustering)"],
        "layout_manifest": layout_manifest,
        "panel_alignment": panel_report,
        "checks": {
            "scipy_dendrogram": True,
            "n_merges_equals_n_minus_1": len(linkage) == n_samples - 1,
            "root_cluster_count": float(z[-1, 3]),
        },
        "data_audit": data_audit,
    }
    return _finalize(plot_type, png_path, svg, facts, limitations, semantic_audit, pdf)


# --------------------------------------------------------------------------- annotated_heatmap


_NEW_HEATMAP_KEYS = ("annotation_scope", "row_label", "display_top_n", "page_size", "sample_group_bar")

# A single heatmap figure becomes unreadable well before the renderer's 48-inch
# height cap: label row pitch is compressed and thousands of labels overlap. When
# a caller gives neither ``display_top_n`` nor ``page_size``, the complete
# selection is paged at this many rows per page instead of forced into one figure.
# Every selected row is still rendered, in the shared global row order and shared
# color limits; an explicit page_size/display_top_n or ``auto_page=False`` keeps
# the legacy single-figure contract. This is a readability default only and never
# reselects features, ranks by VIP, or changes any scientific threshold.
_DEFAULT_HEATMAP_PAGE_ROWS = 60


def _resolve_bool_flag(value: Any, default: bool = True) -> bool:
    """Parse a boolean config flag, accepting common string spellings."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().casefold() not in {"", "false", "0", "no", "off"}
    return bool(value)


def _build_feature_annotations(frame: pd.DataFrame) -> dict[str, dict[str, Any]]:
    annotations: dict[str, dict[str, Any]] = {}
    for rec in frame.to_dict("records"):
        feature_id = str(rec["feature_id"])
        name = _clean_text(rec.get("compound_name"), "")
        status = _clean_text(rec.get("annotation_status"), "").casefold()
        if status not in {"annotated", "unannotated"}:
            status = "annotated" if name and name != feature_id else "unknown"
        candidate_count = _to_int(rec.get("candidate_count"))
        if candidate_count is not None and candidate_count < 0:
            raise ValueError(f"Negative candidate_count for {feature_id}")
        annotations[feature_id] = {
            "feature_id": feature_id,
            "compound_name": _clean_text(rec.get("compound_name"), feature_id),
            "vip": _to_float(rec.get("VIP")),
            "annotation_source": _clean_text(rec.get("annotation_source"), ""),
            "candidate_count": candidate_count,
            "annotation_status": status,
            "is_annotated": status == "annotated",
        }
    return annotations


def _resolve_row_label_mode(cfg: dict[str, Any]) -> str:
    """row_label: 新显式配置默认仅显示 feature_id；旧配置保持富标签历史契约。"""
    value = cfg.get("row_label")
    if value is None or str(value).strip() == "":
        return "feature_id" if any(key in cfg for key in _NEW_HEATMAP_KEYS) else "annotated"
    mode = str(value).strip().casefold()
    if mode in {"feature_id", "id"}:
        return "feature_id"
    if mode in {"annotated", "rich", "name", "label"}:
        return "annotated"
    raise ValueError(f"Unsupported row_label {value!r}; allowed: feature_id, annotated.")


def _heatmap_row_label(feature_id: str, annotation: dict[str, Any] | None, mode: str = "annotated") -> str:
    if mode == "feature_id":
        return feature_id
    name = annotation["compound_name"] if annotation else feature_id
    vip = annotation["vip"] if annotation else None
    vip_text = f"{vip:.3f}" if vip is not None else "NA"
    label = f"{feature_id} | {name} (VIP={vip_text})"
    if annotation and (annotation["candidate_count"] or 0) > 1:
        label += f" [+{annotation['candidate_count'] - 1} cand.]"
    return label


def _wrap_text_to_width(text: str, width_chars: int) -> list[str]:
    """按字符宽度软换行，保留完整文本（超长单词也拆分而不丢弃内容）。"""
    if width_chars <= 0:
        return [text]
    lines = textwrap.wrap(text, width=width_chars, break_long_words=True, break_on_hyphens=True)
    return lines or [text]


def _add_group_legend_below_ticks(
    fig: plt.Figure,
    axis: plt.Axes,
    handles: list[Any],
    title: str,
    ncol: int,
    fontsize: int,
) -> tuple[Any, float | None]:
    """把 Group 图例放在 x 刻度标签下方，返回 (legend, 刻度标签底边 figure 分数)。"""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    fig_height = float(fig.bbox.height)
    tick_bottoms: list[float] = []
    for tick in axis.get_xticklabels():
        if not tick.get_text():
            continue
        tick_bottoms.append(float(tick.get_window_extent(renderer=renderer).y0) / fig_height)
    labels_bottom = min(tick_bottoms) if tick_bottoms else float(axis.get_position().y0)
    legend = fig.legend(
        handles=handles,
        title=title,
        loc="upper center",
        bbox_to_anchor=(0.5, labels_bottom - 0.02),
        ncol=ncol,
        fontsize=fontsize,
        frameon=False,
        borderaxespad=0.0,
    )
    fig.canvas.draw()
    return legend, labels_bottom


def _limit_colorbar_ticks(colorbar: Any, image: Any, max_ticks: int) -> None:
    """按可用空间把色标刻度限制为显式数值刻度，避免相邻刻度标签重叠。

    用显式 ``set_ticks`` 而非内部 locator 对象，跨 matplotlib 版本稳定；色限保持不变。
    """
    if max_ticks < 2:
        return
    low, high = (float(value) for value in image.get_clim())
    if not (math.isfinite(low) and math.isfinite(high)) or high <= low:
        return
    locator = MaxNLocator(nbins=max(1, max_ticks - 1))
    span = high - low
    tolerance = span * 1e-9
    ticks = [
        float(value)
        for value in locator.tick_values(low, high)
        if low - tolerance <= float(value) <= high + tolerance
    ]
    if len(ticks) < 2:
        return
    colorbar.set_ticks(ticks)


def _add_horizontal_heatmap_colorbar(
    fig: plt.Figure,
    image: Any,
    colorbar_label: str,
    heat_ax: plt.Axes,
    legend: Any,
    labels_bottom: float | None,
) -> tuple[plt.Axes, Any]:
    """在热图下方放置页内水平色标，避免小行数页竖直旋转长标签越界。

    色标放在 x 刻度标签与组图例之下，完整 ``colorbar_label`` 作为水平标签保留，
    不截断语义；刻度密度按实际色带宽度的可用空间限制，字号不低于 8pt。
    """
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    if labels_bottom is None:
        fig_height = float(fig.bbox.height)
        tick_bottoms = [
            float(tick.get_window_extent(renderer=renderer).y0) / fig_height
            for tick in heat_ax.get_xticklabels()
            if tick.get_text()
        ]
        labels_bottom = min(tick_bottoms) if tick_bottoms else float(heat_ax.get_position().y0)
    lowest = float(labels_bottom)
    if legend is not None:
        legend_bbox = legend.get_window_extent(renderer=renderer).transformed(fig.transFigure.inverted())
        lowest = min(lowest, float(legend_bbox.y0))

    fig_height_in = max(0.4, float(fig.get_figheight()))
    bar_height_frac = min(0.06, 0.10 / fig_height_in)
    gap_frac = 0.12 / fig_height_in
    heat_position = heat_ax.get_position()
    bar_top = lowest - gap_frac
    bar_bottom = bar_top - bar_height_frac
    colorbar_ax = fig.add_axes(
        [heat_position.x0, bar_bottom, heat_position.width, bar_height_frac]
    )
    colorbar_ax.set_gid("colorbar")
    colorbar = fig.colorbar(image, cax=colorbar_ax, orientation="horizontal")
    colorbar.set_label(colorbar_label, fontsize=8)
    bar_width_in = float(heat_position.width) * float(fig.get_figwidth())
    max_ticks = max(2, int(bar_width_in / 0.55) + 1)
    _limit_colorbar_ticks(colorbar, image, max_ticks)
    # set_ticks 会重建 Tick，字号在限制刻度之后再设，保证水平刻度仍 >= 8pt。
    colorbar.ax.tick_params(labelsize=8)
    return colorbar_ax, colorbar


def _axis_rect(axis: plt.Axes | None) -> list[float] | None:
    """返回 [left, bottom, right, top]，坐标均为 figure 分数；axis 为 None 时返回 None。"""
    if axis is None:
        return None
    left, bottom, width, height = axis.get_position().bounds
    return [float(left), float(bottom), float(left + width), float(bottom + height)]


def _layout_audit(
    fig: plt.Figure,
    renderer: Any,
    heat_ax: plt.Axes,
    dendrogram_ax: plt.Axes | None,
    label_ax: plt.Axes,
    colorbar_ax: plt.Axes,
    legend: Any,
    group_bar_ax: plt.Axes | None = None,
    colorbar_horizontal: bool = False,
) -> dict[str, Any]:
    """记录实际 axes/legend 几何并给出无重叠判定（供测试独立核对真实布局）。"""
    tolerance = 1e-3
    heat_rect = _axis_rect(heat_ax)
    dendro_rect = _axis_rect(dendrogram_ax)
    label_rect = _axis_rect(label_ax)
    colorbar_rect = _axis_rect(colorbar_ax)
    group_bar_rect = _axis_rect(group_bar_ax)
    fig_height = float(fig.bbox.height)
    tick_bottoms: list[float] = []
    for tick in heat_ax.get_xticklabels():
        if not tick.get_text():
            continue
        tick_bottoms.append(float(tick.get_window_extent(renderer=renderer).y0) / fig_height)
    x_tick_bottom = min(tick_bottoms) if tick_bottoms else None
    legend_rect = None
    if legend is not None:
        bbox = legend.get_window_extent(renderer=renderer).transformed(fig.transFigure.inverted())
        legend_rect = [float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1)]
    # 色标可竖直放在行标签右侧，小行数紧凑页则水平放在 x 刻度/图例下方；两者都不压住行标签。
    colorbar_clears_row_labels = True
    if colorbar_rect is not None and label_rect is not None:
        colorbar_clears_row_labels = (
            colorbar_rect[0] >= label_rect[2] - tolerance  # 右侧
            or colorbar_rect[3] <= label_rect[1] + tolerance  # 下方
            or colorbar_rect[1] >= label_rect[3] - tolerance  # 上方
        )
    checks = {
        "dendrogram_left_of_heatmap": dendro_rect is None or dendro_rect[2] <= heat_rect[0] + tolerance,
        "row_labels_right_of_heatmap": label_rect[0] >= heat_rect[2] - tolerance,
        "colorbar_right_of_row_labels": colorbar_clears_row_labels,
        "colorbar_clears_row_labels": colorbar_clears_row_labels,
        "group_legend_below_x_tick_labels": (
            legend_rect is None or x_tick_bottom is None or legend_rect[3] <= x_tick_bottom + tolerance
        ),
        "sample_group_bar_above_heatmap": (
            group_bar_rect is None or group_bar_rect[1] >= heat_rect[3] - tolerance
        ),
        "sample_group_bar_within_figure": (
            group_bar_rect is None or group_bar_rect[3] <= 1.0 + tolerance
        ),
    }
    if colorbar_horizontal:
        checks["colorbar_below_heatmap"] = (
            colorbar_rect is None or colorbar_rect[3] <= heat_rect[1] + tolerance
        )
        checks["colorbar_below_x_tick_labels"] = (
            colorbar_rect is None
            or x_tick_bottom is None
            or colorbar_rect[3] <= x_tick_bottom + tolerance
        )
    return {
        "axes": {
            "hca_dendrogram": dendro_rect,
            "heatmap": heat_rect,
            "row_labels": label_rect,
            "colorbar": colorbar_rect,
            "sample_group_bar": group_bar_rect,
        },
        "legend": legend_rect,
        "x_tick_label_bottom": x_tick_bottom,
        "colorbar_orientation": "horizontal" if colorbar_horizontal else "vertical",
        "checks": checks,
    }


def _draw_heatmap_page(
    png_path: Path,
    *,
    title: str,
    display_matrix: np.ndarray,
    ordered_ids: list[str],
    row_labels: list[str],
    display_samples: list[str],
    group_of: Any,
    sample_colors: dict[str, str],
    group_order: list[str],
    cmap: str,
    vmin: float | None,
    vmax: float | None,
    colorbar_label: str,
    z: Any,
    sample_group_bar: bool,
    row_label_mode: str = "annotated",
    language: str = "en",
    layout_scale: float = 1.,
) -> dict[str, Any]:
    """绘制单页热图；只改显示行集合与版式，不改写矩阵数值或其他页的判定。

    ``row_label_mode="feature_id"`` 使用紧凑发表版式（ID >= 8pt、ID 区约 15-20mm、
    15 列热图主体约 105-120mm、行高约 3.5-4.5mm）；旧 ``annotated`` 富标签版式不变。
    当紧凑页行数太少、竖直色标放不下旋转长标签时，改用热图下方的水平色标（完整
    ``colorbar_label`` 作为水平标签保留），并把刻度密度限制到可用宽度，避免越界/重叠。
    """
    compact = row_label_mode == "feature_id"
    max_label_chars = max((len(label) for label in row_labels), default=1)
    if compact:
        label_fontsize = 8
        label_width_in = float(min(0.787, max(0.669, 0.05 * max_label_chars)))
        heat_width_in = max(1.6, min(4.43, 0.295 * len(display_samples)))
    else:
        label_fontsize = 7
        label_width_in = float(min(3.2, max(1.6, 0.030 * max_label_chars)))
        heat_width_in = max(2.4, min(9.0, 0.34 * len(display_samples)))
    # Every sample retains a vertical 8pt label. A fixed heatmap-width cap can
    # squeeze those labels onto less than their glyph height (e.g. 51 samples
    # in 4.43in). Grow the canvas rather than hiding IDs or shrinking the font.
    sample_label_pitch_in = 10.0 / 72.0
    heat_width_in = max(heat_width_in, sample_label_pitch_in * len(display_samples))
    approx_char_in = label_fontsize * 0.80 / 72.0
    chars_per_line = max(10, int(label_width_in / approx_char_in))
    wrapped_labels = [_wrap_text_to_width(label, chars_per_line) for label in row_labels]
    max_label_lines = max((len(lines) for lines in wrapped_labels), default=1)

    # 行高先于色标方向确定：紧凑页竖直色标可用高度约等于行高 × 行数。
    if compact:
        row_height_in = 0.16 if max_label_lines == 1 else 0.20 * max_label_lines
    else:
        row_height_in = max(0.30, 0.20 * max_label_lines)

    heat_width_in *= layout_scale
    row_height_in *= layout_scale
    # 小行数紧凑页放不下旋转长色标标签，改为页内水平色标；完整标签文本仍保留。
    colorbar_horizontal = False
    if compact:
        colorbar_capacity_in = row_height_in * len(ordered_ids)
        rotated_label_in = len(colorbar_label) * 0.62 * 8.0 / 72.0
        colorbar_horizontal = colorbar_capacity_in < (rotated_label_in + 0.30)

    dendro_width_in = 1.5 if z is not None else 0.0
    colorbar_width_in = 0.22
    width_ratios = [heat_width_in, label_width_in]
    if not colorbar_horizontal:
        width_ratios.append(colorbar_width_in)
    if z is not None:
        width_ratios = [dendro_width_in] + width_ratios
    left_margin, right_margin = 0.055, 0.02
    span = 1.0 - left_margin - right_margin
    wspace = 0.03
    total_ratio = float(sum(width_ratios))
    if compact:
        # width_ratios 直接取目标英寸；按 wspace 补偿后实际轴宽等于目标值，
        # 保证 ID 区 15-20mm、15 列热图主体 105-120mm 可核对。
        axis_count = len(width_ratios)
        width = total_ratio * (1.0 + wspace * (axis_count - 1) / axis_count) / span
        width = max(3.5, width)
    else:
        width = max(7.5, total_ratio / span)
    if compact:
        top_overhead_in = 0.34 if sample_group_bar else 0.28
        # 水平色标放在 x 刻度标签与图例之下，额外保留色带 + 刻度 + 标签空间。
        bottom_overhead_in = 0.80 + (0.80 if colorbar_horizontal else 0.0)
        height = max(1.2, min(48.0, row_height_in * len(ordered_ids)
                              + top_overhead_in + bottom_overhead_in))
        bottom_margin = bottom_overhead_in / height
        top_margin = 1.0 - top_overhead_in / height
    else:
        height = max(3.0, min(48.0, row_height_in * len(ordered_ids) + 1.4))
        bottom_margin = min(0.30, max(0.08, 0.6 / height))
        top_margin = 0.88 if sample_group_bar else 0.94

    fig = plt.figure(figsize=(width, height))
    gridspec = fig.add_gridspec(
        1,
        len(width_ratios),
        width_ratios=width_ratios,
        wspace=wspace,
        left=left_margin,
        right=1.0 - right_margin,
        top=top_margin,
        bottom=bottom_margin,
    )

    column = 0
    dendrogram_ax = None
    if z is not None:
        dendrogram_ax = fig.add_subplot(gridspec[0, column])
        dendrogram_ax.set_gid("hca_dendrogram")
        column += 1
    heat_ax = fig.add_subplot(gridspec[0, column])
    heat_ax.set_gid("heatmap")
    column += 1
    label_ax = fig.add_subplot(gridspec[0, column])
    label_ax.set_gid("row_labels")
    column += 1
    colorbar_ax = None
    if not colorbar_horizontal:
        colorbar_ax = fig.add_subplot(gridspec[0, column])
        colorbar_ax.set_gid("colorbar")

    dendrogram_drawn = False
    if z is not None:
        from scipy.cluster.hierarchy import dendrogram

        dendrogram(
            z,
            orientation="left",
            no_labels=True,
            ax=dendrogram_ax,
            color_threshold=0.0,
            above_threshold_color="#666666",
        )
        y_low, y_high = sorted(float(value) for value in dendrogram_ax.get_ylim())
        tick_positions = [float(value) for value in dendrogram_ax.get_yticks()]
        if len(tick_positions) != len(ordered_ids):
            tick_positions = [
                y_low + (index + 0.5) * (y_high - y_low) / len(ordered_ids)
                for index in range(len(ordered_ids))
            ]
        dendrogram_ax.set_axis_off()
        dendrogram_drawn = True
        image = heat_ax.imshow(
            display_matrix,
            aspect="auto",
            origin="lower",
            extent=[-0.5, len(display_samples) - 0.5, y_low, y_high],
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
        )
        heat_ax.set_ylim(y_low, y_high)
    else:
        tick_positions = [float(index) for index in range(len(ordered_ids))]
        image = heat_ax.imshow(display_matrix, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)

    heat_ax.set_xticks(range(len(display_samples)))
    heat_ax.set_xticklabels(display_samples, rotation=90, fontsize=8)
    for tick, sample in zip(heat_ax.get_xticklabels(), display_samples):
        tick.set_color(sample_colors[group_of(sample)])
    heat_ax.tick_params(axis="y", left=False, labelleft=False, right=False, labelright=False)

    label_ax.set_ylim(heat_ax.get_ylim())
    label_ax.set_xlim(0.0, 1.0)
    label_ax.set_axis_off()
    for position, lines in zip(tick_positions, wrapped_labels):
        label_ax.text(
            0.0,
            position,
            "\n".join(lines),
            ha="left",
            va="center",
            fontsize=label_fontsize,
            # PDF glyph bounds include ascenders/descenders beyond matplotlib's
            # nominal line height. Keep wrapped IDs legible as separate lines.
            linespacing=1.5,
        )

    colorbar = None
    if not colorbar_horizontal:
        colorbar = fig.colorbar(image, cax=colorbar_ax)
        colorbar.set_label(colorbar_label, labelpad=18 if language == "zh" else 4)
        if compact:
            # 刻度密度随竖直可用高度收缩，避免短色标上相邻数字互相压住。
            vertical_capacity_in = row_height_in * len(ordered_ids)
            max_vertical_ticks = max(3, int(vertical_capacity_in / 0.20))
            if max_vertical_ticks < 12:
                _limit_colorbar_ticks(colorbar, image, max_vertical_ticks)

    legend = None
    labels_bottom = None
    if 2 <= len(group_order) <= 12:
        handles = [Patch(facecolor=sample_colors[group], label=group) for group in group_order]
        legend, labels_bottom = _add_group_legend_below_ticks(
            fig,
            heat_ax,
            handles,
            title=pl.text("group", language),
            ncol=max(1, min(4, len(group_order))),
            fontsize=8,
        )

    group_bar_drawn = False
    group_bar_ax = None
    if sample_group_bar and display_samples:
        # 顶部组色条：用离散颜色条给出样本分组，不改变列顺序或数值。
        from matplotlib.colors import ListedColormap

        heat_position = heat_ax.get_position()
        bar_height = min(0.02, max(0.008, heat_position.height * 0.05))
        bar_bottom = min(1.0 - bar_height, heat_position.y1 + 0.004)
        group_bar_ax = fig.add_axes([heat_position.x0, bar_bottom, heat_position.width, bar_height])
        group_bar_ax.set_gid("sample_group_bar")
        bar_colors = [sample_colors[group_of(sample)] for sample in display_samples]
        group_bar_ax.imshow(
            np.arange(len(bar_colors)).reshape(1, -1),
            aspect="auto",
            cmap=ListedColormap(bar_colors),
            interpolation="nearest",
        )
        group_bar_ax.set_xticks([])
        group_bar_ax.set_yticks([])
        for spine in group_bar_ax.spines.values():
            spine.set_visible(False)
        group_bar_ax.set_title(title, fontsize=12, fontweight="bold", pad=18)
        group_bar_drawn = True
    else:
        heat_ax.set_title(title)

    if colorbar_horizontal:
        # 图例/组色条定位完成后再放水平色标，色标落在 x 刻度与图例下方，互不覆盖。
        colorbar_ax, colorbar = _add_horizontal_heatmap_colorbar(
            fig, image, colorbar_label, heat_ax, legend, labels_bottom
        )

    # 最终布局审计在组色条加入之后执行，量测真实完成几何（含 sample_group_bar rect）。
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    layout_audit = _layout_audit(
        fig, renderer, heat_ax, dendrogram_ax, label_ax, colorbar_ax, legend, group_bar_ax,
        colorbar_horizontal=colorbar_horizontal,
    )
    # Auxiliary dendrogram/labels/colorbar keep separate layout checks.
    layout_manifest, panel_report = _panel_alignment_audit(fig, [heat_ax], exemptions=[])

    tick_axis = colorbar.ax.xaxis if colorbar_horizontal else colorbar.ax.yaxis
    colorbar_tick_labels = [
        tick.get_text() for tick in tick_axis.get_ticklabels() if tick.get_text().strip()
    ]
    if not colorbar_tick_labels:
        # 某些 matplotlib 版本在 draw 后才填充 Text；退回同一 formatter 保证记录真实刻度文本。
        tick_formatter = tick_axis.get_major_formatter()
        colorbar_tick_labels = [
            str(tick_formatter(float(value))) for value in colorbar.get_ticks()
        ]
    colorbar_orientation = "horizontal" if colorbar_horizontal else "vertical"
    sizing = {
        "layout_mode": "id" if compact else "annotated",
        "label_fontsize_pt": int(label_fontsize),
        "heat_width_mm": round(float(heat_ax.get_position().width * fig.get_figwidth() * 25.4), 3),
        "label_width_mm": round(float(label_ax.get_position().width * fig.get_figwidth() * 25.4), 3),
        "row_height_mm": round(float(
            heat_ax.get_position().height * fig.get_figheight() * 25.4 / max(1, len(ordered_ids))), 3),
        "sample_label_pitch_pt": round(float(
            heat_ax.get_position().width * fig.get_figwidth() * 72.0 / max(1, len(display_samples))), 3),
        "row_label_linespacing": 1.5,
        "sample_ids": list(display_samples),
        "wrapped_row_labels": wrapped_labels,
        "figure_width_in": round(float(fig.get_figwidth()), 3),
        "figure_height_in": round(float(fig.get_figheight()), 3),
        "rows": len(ordered_ids),
        "colorbar_orientation": colorbar_orientation,
        "colorbar_tick_count": len(colorbar_tick_labels),
        "colorbar_tick_labels": colorbar_tick_labels,
        "colorbar_label": colorbar_label,
    }
    png, svg, pdf = _save_figure(fig, png_path)
    return {
        "row_order": list(ordered_ids),
        "row_labels": list(row_labels),
        "n_rows": len(ordered_ids),
        "n_samples": len(display_samples),
        "dendrogram_drawn": dendrogram_drawn,
        "sample_group_bar_drawn": group_bar_drawn,
        "layout": layout_audit,
        "layout_manifest": layout_manifest,
        "panel_alignment": panel_report,
        "sizing": sizing,
        "outputs": {"png": png, "svg": svg, "pdf": pdf},
    }


def render_annotated_heatmap(
    data_dir: Path,
    output_path: Path,
    plot_config: dict[str, Any],
    *,
    reviewed=None,
    attempt=1,
    check_cancelled=None,
) -> dict[str, Any]:
    cfg = dict(plot_config or {})
    root = Path(data_dir)
    png_path = _primary_png_path(output_path)
    plot_type = "annotated_heatmap"
    title, title_audit, language = _localized_title(
        plot_type, cfg, "annotated_heatmap_default_title"
    )
    row_label_mode = _resolve_row_label_mode(cfg)

    abundance_path = root / "annotated_abundance.csv"
    annotations_path = root / "feature_annotations.csv"
    sample_path = root / "sample_annotations.csv"
    abundance = _read_csv(abundance_path)
    if abundance.shape[1] == 0:
        raise ValueError("annotated_abundance.csv has no columns.")
    feature_column = abundance.columns[0]
    if feature_column != "feature_id":
        raise ValueError(
            f"annotated_abundance.csv first column must be 'feature_id', found {feature_column!r}."
        )
    annotations_frame = _read_csv(annotations_path)
    _require_columns(
        annotations_frame, ["feature_id", "compound_name", "VIP", "annotation_source", "candidate_count"], annotations_path
    )
    sample_frame = _read_csv(sample_path)
    _require_columns(sample_frame, ["Sample", "Group"], sample_path)

    data_audit, audit_limitation = _load_data_audit(root)
    if len(abundance) == 0:
        return _empty_selection_result(
            plot_type,
            png_path,
            title,
            pl.text("no_heatmap_rows", language),
            data_audit,
        )

    from agent_c.annotation_evidence import annotation_evidence

    evidence = annotation_evidence(data_audit, data_dir)

    limitations: list[str] = []
    facts: list[str] = []

    sample_columns = [col for col in abundance.columns if col != feature_column]
    if not sample_columns:
        raise ValueError("annotated_abundance.csv has no sample columns besides feature_id.")
    abundance = _dedupe_or_reject(
        abundance, feature_column, sample_columns, "annotated_abundance.csv", limitations
    )

    matrix_frame = abundance.set_index(feature_column)[sample_columns]
    numeric = matrix_frame.apply(pd.to_numeric, errors="coerce")
    finite_mask = np.isfinite(numeric.to_numpy(dtype=float))
    if not finite_mask.all():
        bad_features = [str(idx) for idx in numeric.index[~finite_mask.any(axis=1)]][:5]
        raise ValueError(
            f"annotated_abundance.csv has non-numeric/non-finite abundance value(s) for features: {bad_features}"
        )
    matrix = numeric.to_numpy(dtype=float)
    feature_ids = [str(item) for item in numeric.index]

    annotations_frame = _dedupe_or_reject(
        annotations_frame,
        "feature_id",
        ["compound_name", "VIP", "annotation_source", "candidate_count"],
        "feature_annotations.csv",
        limitations,
    )
    annotations = _build_feature_annotations(annotations_frame)
    ambiguous = sum(1 for rec in annotations.values() if (rec["candidate_count"] or 0) > 1)
    missing_annotations = [fid for fid in feature_ids if fid not in annotations]
    if missing_annotations:
        limitations.append(
            f"{len(missing_annotations)} feature(s) have no feature_annotations.csv row; "
            "feature_id used as label with VIP=NA (no fabricated annotation)."
        )
    unannotated = [fid for fid in feature_ids
                   if fid in annotations and not annotations[fid]["is_annotated"]]
    unused_annotations = [fid for fid in annotations if fid not in set(feature_ids)]
    if unused_annotations:
        facts.append(
            f"{len(unused_annotations)} annotated feature(s) are not present in the abundance matrix and were ignored."
        )

    # sample -> group mapping (arbitrary group names supported)
    sample_frame = sample_frame.copy()
    sample_frame["Sample"] = sample_frame["Sample"].astype(str)
    sample_frame = _dedupe_or_reject(
        sample_frame, "Sample", ["Group"], "sample_annotations.csv", limitations
    )
    group_map: dict[str, str] = {}
    for rec in sample_frame.to_dict("records"):
        group_map[str(rec["Sample"])] = _clean_text(rec.get("Group"), _UNKNOWN_LABEL)
    missing_groups = [str(col) for col in sample_columns if str(col) not in group_map]
    if missing_groups:
        limitations.append(
            f"{len(missing_groups)} sample(s) lack sample_annotations.csv row; grouped as Unknown: {missing_groups[:5]}."
        )

    def group_of(sample: Any) -> str:
        return group_map.get(str(sample), _UNKNOWN_LABEL)

    display_samples = [str(col) for col in sample_columns]
    column_order = list(range(len(display_samples)))
    if bool(cfg.get("group_samples", True)):
        first_seen: dict[str, int] = {}
        for sample in display_samples:
            first_seen.setdefault(group_of(sample), len(first_seen))
        column_order = sorted(column_order, key=lambda i: first_seen[group_of(display_samples[i])])
    matrix = matrix[:, column_order]
    display_samples = [display_samples[i] for i in column_order]

    cluster_method = str(cfg.get("cluster_method") or "average").lower()
    if cluster_method not in _LINKAGE_METHODS:
        raise ValueError(
            f"Unsupported cluster_method {cluster_method!r}; allowed: {sorted(_LINKAGE_METHODS)}."
        )
    n_rows = matrix.shape[0]
    cluster_info: dict[str, Any] = {
        "method": cluster_method,
        "metric": "euclidean",
        "applied": False,
        "dendrogram_drawn": False,
    }
    z = None
    cluster_rows = _resolve_bool_flag(cfg.get("cluster_rows"), default=True)
    if _resolve_bool_flag(cfg.get("cluster_columns"), default=False):
        raise ValueError("cluster_columns=True is not supported by the heatmap renderer")
    if n_rows >= 2 and cluster_rows:
        try:
            from scipy.cluster.hierarchy import cophenet, leaves_list, linkage
            from scipy.spatial.distance import pdist
        except ImportError as exc:
            raise RuntimeError("scipy is required for row clustering in annotated_heatmap.") from exc
        condensed = pdist(matrix, metric="euclidean")
        try:
            z = linkage(condensed, method=cluster_method)
        except Exception as exc:
            raise ValueError(f"Row clustering failed with method {cluster_method!r}: {exc}") from exc
        row_order = [int(i) for i in leaves_list(z)]
        cluster_info["applied"] = True
        cluster_info["leaf_indices"] = row_order
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                cophenetic = float(cophenet(z, condensed)[0])
            cluster_info["cophenetic_correlation"] = cophenetic if math.isfinite(cophenetic) else None
        except Exception:
            cluster_info["cophenetic_correlation"] = None
    else:
        row_order = list(range(n_rows))
        if n_rows == 1:
            limitations.append("Only one feature present; row clustering and row dendrogram skipped.")
    cluster_info["requested"] = cluster_rows

    global_order = [int(index) for index in row_order]
    ordered_ids_all = [feature_ids[index] for index in global_order]
    cluster_info["leaf_order"] = ordered_ids_all

    data_min = float(matrix.min())
    data_max = float(matrix.max())
    if cfg.get("cmap"):
        cmap = str(cfg["cmap"])
        vmin = _to_float(cfg.get("vmin"))
        vmax = _to_float(cfg.get("vmax"))
        diverging = False
    elif data_min < 0 < data_max:
        cmap = "RdBu_r"
        limit = max(abs(data_min), abs(data_max))
        vmin, vmax = -limit, limit
        diverging = True
    else:
        cmap = "viridis"
        vmin, vmax = None, None
        diverging = False

    sample_colors, group_order = _color_map_for(
        [group_of(sample) for sample in display_samples],
        cfg.get("palette") if isinstance(cfg.get("palette"), dict) else None,
    )
    # A source-scale label can survive the generic adapter after row scaling.
    # The final displayed values, already materialized in the view, own the label.
    if data_audit.get("row_scale") == "zscore":
        transform_label = {"log2p1": "log2(x+1)", "log10": "log10(x)"}.get(data_audit.get("transform"))
        colorbar_label = pl.text("row_zscore", language) + (
            f" ({transform_label})" if transform_label else ""
        )
    else:
        colorbar_label = str(cfg.get("colorbar_label") or (
            "log2(x+1)" if data_audit.get("transform") == "log2p1" else
            "log10(x)" if data_audit.get("transform") == "log10" else
            pl.text("display_value_provided", language)
        ))

    complete = cfg.get("display_top_n") == "all"
    display_top_n = None if complete else _to_int(cfg.get("display_top_n"))
    if not complete and "display_top_n" in cfg and display_top_n is None:
        raise ValueError(f"display_top_n must be a positive integer, got {cfg.get('display_top_n')!r}.")
    if display_top_n is not None and display_top_n < 1:
        raise ValueError(f"display_top_n must be a positive integer, got {display_top_n!r}.")
    page_size = _to_int(cfg.get("page_size"))
    if "page_size" in cfg and page_size is None:
        raise ValueError(f"page_size must be a positive integer, got {cfg.get('page_size')!r}.")
    if page_size is not None and page_size < 1:
        raise ValueError(f"page_size must be a positive integer, got {page_size!r}.")
    if "sample_group_bar" in cfg:
        sample_group_bar = bool(cfg.get("sample_group_bar"))
    else:
        sample_group_bar = any(key in cfg for key in _NEW_HEATMAP_KEYS)

    # Readability default: a caller that gives neither display_top_n nor page_size
    # used to get every selected row squeezed into one figure. For large selections
    # that compresses labels below readability. Instead page the complete selection
    # at the default rows-per-page (all rows kept, shared order and color limits).
    auto_page = _resolve_bool_flag(cfg.get("auto_page"), default=True)
    if page_size is not None:
        page_size_source = "explicit"
    elif auto_page and n_rows > _DEFAULT_HEATMAP_PAGE_ROWS:
        page_size = _DEFAULT_HEATMAP_PAGE_ROWS
        page_size_source = "auto_default"
    else:
        page_size_source = "none"
    auto_page_applied = page_size_source == "auto_default"

    ranked = []
    if display_top_n is not None:
        ranked = [i for i, fid in enumerate(feature_ids) if annotations.get(fid, {}).get("vip") is not None]
        if len(ranked) < min(display_top_n, n_rows):
            raise ValueError(f"Requested VIP Top {display_top_n}, only {len(ranked)} of {n_rows} rows have VIP")
        if len(ranked) != n_rows:
            limitations.append(f"VIP ranking covers {len(ranked)} of {n_rows} rows with measured VIP.")
        ranked.sort(key=lambda i: (-annotations[feature_ids[i]]["vip"], feature_ids[i]))
        top_indices = set(ranked[:display_top_n])
        main_indices = [index for index in global_order if index in top_indices]
    elif page_size is not None:
        main_indices = global_order[:page_size]
    else:
        main_indices = list(global_order)

    page_plan: list[tuple[int, list[int]]] = []
    if page_size is not None:
        for page_index, start in enumerate(range(0, n_rows, page_size), start=1):
            page_plan.append((page_index, global_order[start:start + page_size]))

    def _render_page(indices, page_path, *, draw_tree, page_title):
        page_ids = [feature_ids[index] for index in indices]
        page_labels = [_heatmap_row_label(fid, annotations.get(fid), row_label_mode)
                       for fid in page_ids]
        return _draw_heatmap_page(
            page_path,
            title=page_title,
            display_matrix=matrix[indices, :],
            ordered_ids=page_ids,
            row_labels=page_labels,
            display_samples=display_samples,
            group_of=group_of,
            sample_colors=sample_colors,
            group_order=group_order,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
            colorbar_label=colorbar_label,
            z=z if draw_tree else None,
            sample_group_bar=sample_group_bar,
            row_label_mode=row_label_mode,
            language=language,
            layout_scale=1 + .12 * (attempt - 1),
        )

    if reviewed is not None:
        if not complete or cfg.get("annotation_scope") != "all_selected":
            raise ValueError("完整 VIP 分页需要所有入选特征")
        # Freeze the global scale before drawing any slice, including one-sided data.
        if vmin is None:
            vmin = data_min
        if vmax is None:
            vmax = data_max
        if vmin == vmax:
            vmax += max(.01, abs(vmin) * .01)
        pages = []
        plan = page_plan or [(1, global_order)]
        for number, indices in plan:
            if check_cancelled:
                check_cancelled()
            image = png_path if number == 1 else png_path.parent / f"page_{number:03d}" / png_path.name
            ids = [feature_ids[i] for i in indices]
            if number in reviewed:
                if reviewed[number][2] != ids:
                    raise ValueError("VIP 热图重试时行序变化，需要重新审核")
            else:
                heading = pl.page_title(title, page=number, total=len(plan), rows=len(ids),
                                        language=language) if len(plan) > 1 else title
                _render_page(indices, image, draw_tree=len(plan) == 1, page_title=heading)
            pages.append(dict(page=number, feature_ids=ids, n_rows=len(ids),
                              rel=image.relative_to(png_path.parent).as_posix()))
        view = dict(features=pages[0]["n_rows"], total_selected=n_rows, collection_features=n_rows,
                    sample_ids=display_samples, samples=len(display_samples), row_order=ordered_ids_all,
                    row_clustering=cluster_info["applied"], cluster_method=cluster_method,
                    color_scale=[vmin, vmax], colormap=cmap, colorbar_label=colorbar_label)
        if len(pages) > 1:
            view.update(page_count=len(pages), pages=pages)
        return view

    total_pages = len(page_plan)
    # Top-N 主图标题必须显式写出显示行数与完整选集行数；默认可读性分页同样要
    # 在标题里说明主图只是第 1/N 页，避免读者把首页误当作完整选集。
    if display_top_n is not None:
        main_title = pl.text(
            "heatmap_top_n_title", language, title=title, shown=len(main_indices), total=len(ranked)
        )
    elif auto_page_applied:
        main_title = pl.page_scope_note(
            title, total=total_pages, selected=n_rows, language=language
        )
    else:
        main_title = title
    main_audit = _render_page(
        main_indices, png_path, draw_tree=(len(main_indices) == n_rows), page_title=main_title)
    ordered_ids = main_audit["row_order"]
    row_labels = main_audit["row_labels"]
    layout_audit = main_audit["layout"]
    layout_manifest = main_audit["layout_manifest"]
    panel_report = main_audit["panel_alignment"]
    sizing_audit = main_audit["sizing"]
    png, svg, pdf = (main_audit["outputs"]["png"], main_audit["outputs"]["svg"],
                     main_audit["outputs"]["pdf"])
    cluster_info["dendrogram_drawn"] = main_audit["dendrogram_drawn"]

    page_results: list[dict[str, Any]] = []
    for page_index, page_indices in page_plan:
        page_path = png_path.with_name(f"{png_path.stem}_page{page_index:02d}{png_path.suffix}")
        page_audit = _render_page(
            page_indices, page_path, draw_tree=(len(page_indices) == n_rows),
            page_title=pl.page_title(
                title,
                page=page_index,
                total=total_pages,
                rows=len(page_indices),
                language=language,
            ))
        page_results.append({
            "page": page_index,
            "n_rows": page_audit["n_rows"],
            "feature_ids": page_audit["row_order"],
            "title": pl.page_title(
                title,
                page=page_index,
                total=total_pages,
                rows=page_audit["n_rows"],
                language=language,
            ),
            "sizing": page_audit["sizing"],
            "outputs": page_audit["outputs"],
            "layout_checks": page_audit["layout"]["checks"],
        })
    pagination_audit = {
        "enabled": display_top_n is not None or page_size is not None,
        "display_top_n": display_top_n,
        "page_size": page_size,
        "page_size_source": page_size_source,
        "auto_page": auto_page,
        "auto_page_applied": auto_page_applied,
        "default_page_rows": _DEFAULT_HEATMAP_PAGE_ROWS,
        "row_label": row_label_mode,
        "sample_group_bar": sample_group_bar and bool(display_samples),
        "total_selected_rows": n_rows,
        "rows_with_vip_for_ranking": len(ranked) if display_top_n is not None else None,
        "main_page_rows": len(ordered_ids),
        "main_page_feature_ids": list(ordered_ids),
        "main_page_title": main_title,
        "global_row_order": ordered_ids_all,
        "n_pages": len(page_results),
        "shared_color_limits": {
            "vmin": None if vmin is None else float(vmin),
            "vmax": None if vmax is None else float(vmax),
            "diverging": diverging,
        },
        "pages": page_results,
    }
    if display_top_n is not None:
        facts.append(
            f"Main view shows the Top {len(ordered_ids)} of {len(ranked)} VIP-ranked features by VIP "
            "(stable feature_id tie-break); the full selected matrix is retained unchanged."
        )
    if auto_page_applied:
        if display_top_n is None:
            scope_note = f"the main view is page 1/{total_pages}"
        else:
            scope_note = (
                f"the main view shows the Top {len(ordered_ids)} rows while the page set covers "
                f"all {n_rows}"
            )
        facts.append(
            f"Selection of {n_rows} rows exceeds the readable per-page default of "
            f"{_DEFAULT_HEATMAP_PAGE_ROWS} rows; {scope_note} in the shared global row order, "
            "and all pages keep identical color limits and every selected row."
        )
        limitations.append(
            f"Default readability paging applied ({_DEFAULT_HEATMAP_PAGE_ROWS} rows/page, no rows "
            "dropped or reselected); set an explicit page_size/display_top_n, or auto_page=False, "
            "to render the whole selection as one figure."
        )
    if page_results:
        facts.append(
            f"Complete selection ({n_rows} rows) is paged {page_size} rows/page into "
            f"{len(page_results)} page(s); pages share one global row order and identical color limits."
        )
        if any(int(page["n_rows"]) < n_rows for page in page_results):
            limitations.append(
                "Complete selection is split across pages; each page follows the global overview row "
                "order and does not draw a truncated dendrogram."
            )
    if row_label_mode == "feature_id":
        facts.append(
            "Heatmap rows are labeled by feature_id only; compound names/VIP/annotation status are "
            "listed in the separate feature_id_annotation_map.csv."
        )

    transform_note = (
        f"upstream transform={data_audit.get('transform', 'none')}; "
        f"row_scale={data_audit.get('row_scale', 'none')}; renderer leaves matrix unchanged"
        if data_audit.get("transform") or data_audit.get("row_scale") else
        "none: abundance values plotted exactly as provided (no log/z-score or scaling)"
    )
    color_note = (
        f"diverging {cmap} centered at 0 (limits {vmin:g} to {vmax:g})"
        if diverging
        else f"{cmap} on provided values"
    )
    facts.extend(
        [
            f"{len(ordered_ids)} unique features x {len(display_samples)} samples plotted as provided.",
            f"Row clustering: {cluster_method} / euclidean applied={cluster_info['applied']}"
            + (
                f", cophenetic correlation={cluster_info['cophenetic_correlation']:.3f}."
                if cluster_info.get("cophenetic_correlation") is not None
                else "."
            ),
            (
                "Annotation candidates and their ambiguity are unknown; no verified annotation evidence is provided."
                if evidence["status"] != "observed" else
                f"Rows labeled by feature_id only; {ambiguous} feature(s) retain multi-candidate "
                "ambiguity (details in feature_id_annotation_map.csv)."
                if row_label_mode == "feature_id" else
                f"Rows annotated with feature_id, compound name and VIP; {ambiguous} feature(s) "
                "retain multi-candidate ambiguity."
            ),
            f"Matrix value range: {data_min:.4g} to {data_max:.4g}; color scale: {color_note}.",
            f"Colorbar labels the displayed value ('{colorbar_label}'); value transform: {transform_note}.",
            f"Sample groups (arbitrary labels): {group_order}.",
        ]
    )
    candidate_rows = evidence["candidate_rows"]
    selection_facts = {
        "selection": data_audit.get("selection"),
        "n_selected": data_audit.get("selected_ids"),
        "n_annotated": evidence["candidate_features"],
        "n_unannotated": len(unannotated) if evidence["status"] == "observed" else None,
        "candidate_rows": candidate_rows,
    }
    if selection_facts["selection"]:
        facts.append("Selection: " + json.dumps(selection_facts, ensure_ascii=False))
    _merge_data_audit(data_audit, audit_limitation, facts, limitations)
    semantic_audit = {
        "plot_type": plot_type,
        "language": language,
        "title_audit": title_audit,
        "input_files": ["annotated_abundance.csv", "feature_annotations.csv", "sample_annotations.csv"],
        "counts": {
            "n_unique_features": len(ordered_ids),
            "n_selected_features": n_rows,
            "n_samples": len(display_samples),
            "n_ambiguous_features": ambiguous if evidence["status"] == "observed" else None,
            "n_missing_annotations": len(missing_annotations) if evidence["status"] == "observed" else None,
            "n_unannotated_features": len(unannotated) if evidence["status"] == "observed" else None,
            "n_annotation_placeholder_rows": len(annotations) if evidence["status"] != "observed" else 0,
        },
        "row_order": ordered_ids,
        "sample_order": display_samples,
        "column_ordering": "group" if cfg.get("group_samples", True) else "input",
        "column_clustering": {"applied": False},
        "sample_ordering": {"group_samples": bool(cfg.get("group_samples", True)),
                            "rule": "first-seen group, stable sample order within group"
                            if cfg.get("group_samples", True) else "input sample order",
                            "column_clustering": False},
        "row_labels": row_labels,
        "row_label_mode": row_label_mode,
        "title": main_title,
        "groups": group_order,
        "group_colors": sample_colors,
        "matrix": {
            "transform": transform_note,
            "value_range": [data_min, data_max],
            "cmap": cmap,
            "vmin": None if vmin is None else float(vmin),
            "vmax": None if vmax is None else float(vmax),
            "diverging": diverging,
            "centered_at_zero": diverging,
            "colorbar_label": colorbar_label,
        },
        "row_clustering": cluster_info,
        "pagination": pagination_audit,
        "sizing": sizing_audit,
        "annotation_status": {
            "status": evidence["status"],
            "source": evidence["source"],
            "n_annotated": evidence["candidate_features"],
            "n_unannotated": len(unannotated) if evidence["status"] == "observed" else None,
            "unannotated_feature_ids": unannotated[:20] if evidence["status"] == "observed" else None,
        },
        "layout": layout_audit,
        "layout_manifest": layout_manifest,
        "panel_alignment": panel_report,
        "annotations": {
            "missing_feature_ids": missing_annotations[:20],
            "candidate_rows": candidate_rows,
            "ambiguous_candidate_counts": {
                fid: rec["candidate_count"] for fid, rec in annotations.items() if (rec["candidate_count"] or 0) > 1
            } if evidence["status"] == "observed" else None,
        },
        "checks": {"unique_feature_rows": len(ordered_ids) == len(set(ordered_ids))},
        "data_audit": data_audit,
    }
    result = _finalize(plot_type, png_path, svg, facts, limitations, semantic_audit, pdf)
    if page_results:
        # 兼容扩展：主输出保持不变，完整分页放在 outputs["pages"] 与 semantic_audit["pagination"]。
        result["outputs"]["pages"] = page_results
        result["semantic_audit"].setdefault("outputs", {})["pages"] = page_results
        _write_json(_render_audit_path(png_path), result)
    return result


# --------------------------------------------------------------------------- annotated_network


def _load_rdkit() -> tuple[Any, Any] | None:
    try:
        from agent_c.plotting.rdkit_runtime import load_rdkit_drawing
        Chem, Draw = load_rdkit_drawing()
    except Exception:
        return None
    return Chem, Draw


def _node_is_annotated(record: dict[str, Any]) -> bool:
    """真实候选判定：优先显式 annotation_status，否则要求非 ID 名称或已命名类别。"""
    feature_id = str(record.get("feature_id", ""))
    status = _clean_text(record.get("annotation_status"), "").casefold()
    if status == "annotated":
        return True
    if status == "unannotated":
        return False
    name = _clean_text(record.get("compound_name"), "")
    has_name = bool(name) and name != feature_id
    known_class = _normalize_class_label(record.get("chemical_class")) != _UNKNOWN_LABEL
    return has_name or known_class


_FOCUS_METRICS = frozenset({"auto", "degree", "annotation", "vip"})
_FOCUS_SORT_DESCRIPTIONS = {
    "auto": "annotated first, then edge degree desc, then VIP desc, then feature_id asc",
    "annotation": "annotated first, then VIP desc, then edge degree desc, then feature_id asc",
    "degree": "edge degree desc, then feature_id asc",
    "vip": "VIP desc, then edge degree desc, then feature_id asc",
}


def _normalize_focus_metric(value: Any) -> str:
    metric = str(value or "auto").strip().casefold()
    if metric not in _FOCUS_METRICS:
        raise ValueError(
            f"Unsupported focus_metric {value!r}; allowed: {sorted(_FOCUS_METRICS)}."
        )
    return metric


def _focus_sort_key(record: dict[str, Any], metric: str) -> tuple:
    annotated_rank = 0 if record["is_annotated"] else 1
    vip_rank = -(record["vip"] or 0.0)
    degree_rank = -record["degree"]
    if metric == "degree":
        return (degree_rank, record["feature_id"])
    if metric == "vip":
        return (vip_rank, degree_rank, record["feature_id"])
    if metric == "annotation":
        return (annotated_rank, vip_rank, degree_rank, record["feature_id"])
    return (annotated_rank, degree_rank, vip_rank, record["feature_id"])


def _select_focus_nodes(
    node_ids: list[str],
    degrees: dict[str, int],
    nodes: pd.DataFrame,
    plot_config: dict[str, Any],
    limitations: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """选确定性代表性节点：显式列表或按记录在案的排序键取前 N。"""
    requested_metric = plot_config.get("focus_metric")
    metric = _normalize_focus_metric(requested_metric)
    vip_present = "vip" in nodes.columns and bool(
        nodes["vip"].astype("string").fillna("").str.strip().ne("").any()
    )
    if metric == "vip" and not vip_present:
        limitations.append(
            "focus_metric='vip' requested but network_nodes.csv has no usable 'vip' column; "
            "falling back to deterministic 'auto' ranking without inventing VIP values."
        )
        metric = "auto"
    records: list[dict[str, Any]] = []
    for index, node_id in enumerate(node_ids):
        row = nodes.iloc[index]
        records.append(
            {
                "feature_id": str(node_id),
                "degree": int(degrees.get(str(node_id), 0)),
                "is_annotated": _node_is_annotated(row.to_dict()),
                "vip": _to_float(row.get("vip")) if vip_present else None,
            }
        )

    explicit = plot_config.get("focus_nodes")
    top_n: int | None = None
    if explicit is not None:
        if not isinstance(explicit, (list, tuple)):
            raise ValueError("focus_nodes must be a list/tuple of feature_id values.")
        wanted = [str(item) for item in explicit]
        unknown = [item for item in wanted if item not in set(node_ids)]
        if unknown:
            raise ValueError(f"focus_nodes contains feature_id(s) absent from the network: {unknown[:5]}.")
        by_id = {record["feature_id"]: record for record in records}
        chosen: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in wanted:
            if item not in seen:
                seen.add(item)
                chosen.append(by_id[item])
        selection_mode = "explicit_focus_nodes"
    else:
        configured_top_n = plot_config.get("focus_top_n")
        if configured_top_n is None:
            top_n = min(len(records), 10)
        else:
            top_n = _to_int(configured_top_n)
            if top_n is None or top_n < 0:
                raise ValueError(
                    f"focus_top_n must be a non-negative integer, got {configured_top_n!r}."
                )
        ordered = sorted(records, key=lambda record: _focus_sort_key(record, metric))
        chosen = ordered[:top_n]
        selection_mode = "ranking"

    for rank, record in enumerate(chosen, start=1):
        record["focus_rank"] = rank
    focus_selection = {
        "mode": selection_mode,
        "requested_metric": str(requested_metric) if requested_metric is not None else "auto",
        "metric": metric,
        "vip_column_available": bool(vip_present),
        "requested_top_n": top_n if selection_mode == "ranking" else None,
        "n_focus": len(chosen),
        "feature_ids": [record["feature_id"] for record in chosen],
        "sort_key": (
            _FOCUS_SORT_DESCRIPTIONS[metric] if selection_mode == "ranking"
            else "explicit focus_nodes order as provided"
        ),
        "records": [
            {
                "feature_id": record["feature_id"],
                "focus_rank": record["focus_rank"],
                "degree": record["degree"],
                "is_annotated": record["is_annotated"],
                "vip": record["vip"],
            }
            for record in chosen
        ],
    }
    return chosen, focus_selection


def _select_structures(
    nodes: pd.DataFrame,
    candidate_ids: list[str],
    plot_config: dict[str, Any],
    limitations: list[str],
    rdkit: tuple[Any, Any] | None,
) -> tuple[list[dict[str, Any]], int]:
    """在重点候选顺序内取通过 RDKit 解析的真实结构，绝不生成占位结构。"""
    max_structures = _to_int(plot_config.get("max_structures"))
    if max_structures is None:
        max_structures = 4
    max_structures = max(0, min(max_structures, 12))

    if max_structures == 0:
        limitations.append("max_structures=0 configured; structure insets were skipped.")
        return [], 0

    smiles_series = nodes["smiles"].astype("string").fillna("").str.strip()
    if not bool(smiles_series.ne("").any()):
        limitations.append("No SMILES values present in network_nodes.csv; no structures rendered.")
        return [], 0
    if rdkit is None:
        limitations.append(
            "RDKit is not available; real structures were not rendered (no placeholder structures fabricated)."
        )
        return [], 0

    Chem, Draw = rdkit
    records_by_id = {str(rec["feature_id"]): rec for rec in nodes.to_dict("records")}
    structures: list[dict[str, Any]] = []
    invalid_smiles = 0
    skipped_without_smiles = 0
    for node_id in candidate_ids:
        if len(structures) >= max_structures:
            break
        rec = records_by_id.get(str(node_id))
        if rec is None:
            continue
        smiles = _clean_text(rec.get("smiles"), "")
        if not smiles:
            skipped_without_smiles += 1
            continue
        try:
            mol = Chem.MolFromSmiles(smiles)
        except Exception:
            mol = None
        if mol is None:
            invalid_smiles += 1
            continue
        try:
            image = Draw.MolToImage(mol, size=(240, 180))
        except Exception:
            invalid_smiles += 1
            continue
        structures.append(
            {
                "node_id": str(rec["feature_id"]),
                "smiles": smiles,
                "compound_name": _clean_text(rec.get("compound_name"), str(rec["feature_id"])),
                "chemical_class": _normalize_class_label(rec.get("chemical_class")),
                "is_annotated": _node_is_annotated(rec),
                "image": image,
            }
        )
    if invalid_smiles:
        limitations.append(
            f"{invalid_smiles} representative SMILES value(s) could not be parsed by RDKit and were not drawn."
        )
    if skipped_without_smiles:
        limitations.append(
            f"{skipped_without_smiles} representative node(s) had no SMILES; no structure was fabricated for them."
        )
    if not structures:
        limitations.append("RDKit found no parseable structure among the representative candidates; no structure insets rendered.")
    return structures, invalid_smiles


def _draw_network_class_panel(
    ax: plt.Axes,
    class_totals: dict[str, int],
    class_colors: dict[str, str],
    n_nodes: int,
    top_n: int,
    evidence_counts: dict[str, int],
    *,
    compact: bool = False,
    language: str = "en",
) -> dict[str, Any]:
    """类别分布面板：按唯一 feature 计数，保留 Unknown 并标注证据分组。

    ``displayed_classes``/``displayed_counts`` 始终记录含 ``Unknown`` 在内的真实计数。
    但当 ``Unknown`` 远大于任一命名类别时，不再把它画进共享 x 尺度（否则命名类别会被压成
    不可读的细线），而是仅在文字里显式标注其真实计数与占比（不伪造 off-scale 柱条）；命名
    类别保留独立可读尺度。``compact`` 模式下过长类别标签在轴刻度上换行（至多两行）并对超长
    部分加省略号；非紧凑（整行）模式用更宽预算保留完整类别名（至多三行），完整名称始终保留
    在审计中。
    """
    known_sorted = sorted(
        [name for name in class_totals if name != _UNKNOWN_LABEL],
        key=lambda name: (-class_totals[name], name),
    )
    shown = known_sorted[:top_n]
    aggregated_other = known_sorted[top_n:]
    unknown_count = int(class_totals.get(_UNKNOWN_LABEL, 0))
    classified = n_nodes - unknown_count

    bar_labels = [str(name) for name in shown]
    bar_values = [int(class_totals[name]) for name in shown]
    bar_colors = [class_colors.get(name, "#B0B0B0") for name in shown]
    if aggregated_other:
        bar_labels.append(
            pl.text("others_classes", language, count=len(aggregated_other))
        )
        bar_values.append(int(sum(class_totals[name] for name in aggregated_other)))
        bar_colors.append("#C9C9C9")

    # Audit-facing lists keep Unknown with its real count regardless of the plotting choice.
    displayed_labels = list(bar_labels)
    displayed_values = list(bar_values)
    if _UNKNOWN_LABEL in class_totals:
        displayed_labels.append(_UNKNOWN_LABEL)
        displayed_values.append(unknown_count)

    max_known = max(bar_values) if bar_values else 0
    # Only break Unknown out when it would genuinely suppress every named bar.
    unknown_split = bool(unknown_count > 0 and max_known > 0 and unknown_count > 2.0 * max_known)

    plot_labels = list(bar_labels)
    plot_values = list(bar_values)
    plot_colors = list(bar_colors)
    if _UNKNOWN_LABEL in class_totals and not unknown_split:
        plot_labels.append(_UNKNOWN_LABEL)
        plot_values.append(unknown_count)
        plot_colors.append("#B0B0B0")

    # Long labels wrap on the axis; the full-width (non-compact) row keeps complete class names
    # (up to three lines) while the compact mode caps at two lines with an explicit ellipsis.
    label_budget = 12 if compact else 40
    max_label_lines = 2 if compact else 3
    truncated_labels: dict[str, str] = {}
    tick_labels: list[str] = []
    for label in plot_labels:
        lines = _wrap_text_to_width(label, label_budget)
        if len(lines) <= max_label_lines:
            tick_labels.append("\n".join(lines))
            continue
        kept = lines[:max_label_lines]
        kept[-1] = kept[-1][: max(1, label_budget - 1)] + "\u2026"
        tick_labels.append("\n".join(kept))
        truncated_labels[label] = tick_labels[-1]

    unknown_share = (unknown_count / n_nodes) if n_nodes else 0.0
    y = np.arange(len(plot_labels))
    ax.barh(y, plot_values, color=plot_colors, edgecolor="white", linewidth=0.4)
    value_pad = max(plot_values + [1]) * 0.02
    value_fontsize = 6.0 if compact else 6.5
    for yi, value in zip(y, plot_values):
        ax.text(value + value_pad, yi, str(value), ha="left", va="center", fontsize=value_fontsize)

    axis_max = (max_known * 1.30) if unknown_split else ((max(plot_values) if plot_values else 1) * 1.28)
    axis_max = max(float(axis_max), 1.0)
    ax.set_yticks([int(position) for position in y])
    ax.set_yticklabels(tick_labels, fontsize=6.0 if compact else 7)
    ax.tick_params(axis="y", length=0, pad=1)
    ax.set_ylim(len(plot_labels) - 0.5, -0.5)
    ax.set_xlim(0, axis_max)
    ax.set_xlabel(pl.text("unique_features", language), fontsize=7)
    ax.set_title(pl.text("chemical_classes", language), fontsize=9, fontweight="bold", pad=6)
    ax.tick_params(axis="x", labelsize=7, length=2)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)

    coverage_text = "\n".join(
        [
            pl.text("classified_count", language, classified=classified, total=n_nodes),
            pl.text(
                "unknown_of_all",
                language,
                count=unknown_count,
                share=f"{unknown_share:.0%}",
            ),
            pl.text(
                "evidence_short",
                language,
                direct=int(evidence_counts.get("direct", 0)),
                inferred=int(evidence_counts.get("inferred", 0)),
                unlabeled=int(evidence_counts.get("unlabeled", 0)),
            ),
        ]
    )
    if unknown_split:
        # Text-only disclosure: no fabricated off-scale bar and no fake shared scale.
        coverage_text = (
            pl.text("unknown_exceeds_named", language, count=unknown_count) + "\n" + coverage_text
        )
    ax.text(
        0.0,
        -0.20,
        coverage_text,
        transform=ax.transAxes,
        ha="left",
        va="top",
        fontsize=6,
        color="#555555",
        linespacing=1.15,
    )
    return {
        "displayed_classes": displayed_labels,
        "displayed_counts": displayed_values,
        "aggregated_classes": aggregated_other,
        "aggregated_count": int(sum(class_totals[name] for name in aggregated_other)),
        "shown_top_n": int(top_n),
        "unknown_count": unknown_count,
        "classified_count": classified,
        "unknown_share": round(float(unknown_share), 4),
        "unknown_scale_split": unknown_split,
        "axis_max": round(float(axis_max), 4),
        "truncated_class_labels": truncated_labels,
        "evidence_counts": {
            key: int(evidence_counts.get(key, 0))
            for key in ("direct", "inferred", "unlabeled", "unknown")
        },
    }


def _render_network_publication(
    *,
    cfg: dict[str, Any],
    title: str,
    png_path: Path,
    plot_type: str,
    node_ids: list[str],
    nodes: pd.DataFrame,
    edges: pd.DataFrame,
    pos: dict[str, tuple[float, float]],
    degrees: dict[str, int],
    class_values: list[str],
    class_colors: dict[str, str],
    class_order: list[str],
    class_totals: dict[str, int],
    evidence_counts: dict[str, int],
    focus_records: list[dict[str, Any]],
    focus_selection: dict[str, Any],
    structures: list[dict[str, Any]],
    invalid_smiles: int,
    rdkit_available: bool,
    structure_nodes: set[str],
    layout_source: str,
    missing_layout: list[str],
    show_class_distribution: bool,
    class_panel_top_n: int,
    data_audit: dict[str, Any],
    audit_limitation: str | None,
    limitations: list[str],
    facts: list[str],
) -> dict[str, Any]:
    """紧凑论文版式：结构顶行 + 全量上下文 + 确定性圆形重点邻域（+ 可选整行类别覆盖）。

    * 完整网络（全部节点与边）绘制在 ``network_context``，保留原始 ``network_layout.csv``
      坐标；重点节点只用选中标记高亮，不再叠加 ``#n`` 黄色浮标，避免压住边。
    * ``network_focus`` 使用确定性圆形布局（``focus_layout="deterministic circular; not
      chemical distances"``）展示真实诱导子图：重点是显示子集而非化学距离，因此不复用拥挤的
      原始坐标。节点尺寸统一，ID 标签放在圆外侧，结构编号以 ``#n`` 只在标签内出现一次。
    * 类别覆盖默认不嵌入出版图（独立类别图已给出完整计数）；仅当显式
      ``show_class_distribution=True`` 时，在底部新增整行独立面板并保留完整类别名与
      ``class_distribution`` gid 及全部覆盖计数。
    """
    node_count = len(node_ids)
    language = pl.language_of(cfg)
    node_set = set(node_ids)
    class_by_id = {node_id: value for node_id, value in zip(node_ids, class_values)}
    focus_ids = [record["feature_id"] for record in focus_records]
    focus_set = set(focus_ids)
    focus_edges = [
        rec for rec in edges[["source", "target", "_cosine"]].to_dict("records")
        if rec["source"] in focus_set and rec["target"] in focus_set
    ]
    background_ids = [node_id for node_id in node_ids if node_id not in focus_set]
    # Assign one deterministic 1-based number per drawn structure before any title/audit/callout
    # reads it. The legacy (non-publication) branch below applies the same enumeration so the
    # in-figure labels, the focus CSV and the render audit agree one-to-one.
    for number, structure in enumerate(structures, start=1):
        structure["number"] = number
    structure_number = {st["node_id"]: int(st["number"]) for st in structures}
    structure_label = {st["node_id"]: f"#{st['number']} {st['node_id']}" for st in structures}

    # Publication figure omits the embedded class bars by default; the standalone
    # chemical-class figure already carries the full counts. An explicit
    # show_class_distribution=True adds a separate full-width bottom row instead.
    if "show_class_distribution" in cfg:
        show_class_distribution = bool(cfg.get("show_class_distribution"))
    else:
        show_class_distribution = False

    requested_size = cfg.get("figure_size")
    if isinstance(requested_size, (list, tuple)) and len(requested_size) == 2:
        width_in, height_in = float(requested_size[0]), float(requested_size[1])
    else:
        width_in, height_in = 7.2, 5.5
    width_in = max(6.0, min(9.0, width_in))
    height_in = max(4.5, min(8.0, height_in))

    has_structures = bool(structures)
    has_focus = bool(focus_ids)

    # Focus nodes are a display subset, not chemical coordinates: place them evenly on a unit
    # circle so crowded original coordinates cannot stack several nodes on one point.
    focus_pos: dict[str, tuple[float, float]] = {}
    if has_focus:
        for index, node_id in enumerate(focus_ids):
            angle = math.pi / 2.0 + 2.0 * math.pi * index / len(focus_ids)
            focus_pos[node_id] = (float(math.cos(angle)), float(math.sin(angle)))

    figure = plt.figure(figsize=(width_in, height_in))
    figure.suptitle(title, fontsize=9, y=0.985)

    if has_structures:
        n_struct = len(structures)
        left_edge, right_edge, gap = 0.055, 0.975, 0.012
        slot = (right_edge - left_edge - gap * (n_struct - 1)) / n_struct
        for index, structure in enumerate(structures, start=1):
            structure_ax = figure.add_axes(
                [left_edge + (index - 1) * (slot + gap), 0.68, slot, 0.22]
            )
            structure_ax.set_gid(f"structure_{index}")
            structure_ax.imshow(np.asarray(structure["image"]))
            structure_ax.axis("off")
            # 编号 + feature_id（不放大长化合物名），字号 >= 7pt。
            structure_ax.set_title(
                f"#{structure['number']} {structure['node_id']}", fontsize=7, pad=3
            )

    # The structure band occupies y 0.68-0.90; when no structure was drawn the network row
    # reclaims that space instead of leaving a large empty strip.
    network_top = 0.62 if has_structures else 0.88
    if show_class_distribution:
        network_bottom = 0.27
        class_bottom, class_top = 0.05, 0.23
    else:
        network_bottom = 0.10
        class_bottom = class_top = None
    network_height = network_top - network_bottom

    # Full context keeps the source coordinates and highlights the focus nodes with markers
    # only; no '#n' callout is drawn over the edges (the mapping lives in the focus panel/csv).
    context_ax = figure.add_axes([0.06, network_bottom, 0.36, network_height])
    context_ax.set_gid("network_context")
    for rec in edges[["source", "target", "_cosine"]].to_dict("records"):
        x1, y1 = pos[rec["source"]]
        x2, y2 = pos[rec["target"]]
        context_ax.plot(
            [x1, x2], [y1, y2], color="#CFCFCF", alpha=0.35,
            linewidth=0.25 + 0.5 * min(abs(float(rec["_cosine"])), 1.0), zorder=1,
        )
    if background_ids:
        context_ax.scatter(
            [pos[node_id][0] for node_id in background_ids],
            [pos[node_id][1] for node_id in background_ids],
            s=9.0, c="#C4C4C4", edgecolors="none", zorder=1,
        )
    if focus_ids:
        context_ax.scatter(
            [pos[node_id][0] for node_id in focus_ids],
            [pos[node_id][1] for node_id in focus_ids],
            s=34.0,
            c=[class_colors[class_by_id[node_id]] for node_id in focus_ids],
            edgecolors="#1A1A1A", linewidths=0.8, zorder=2,
        )
    context_ax.set_title(
        pl.text("full_network", language, nodes=node_count, edges=len(edges)), fontsize=8
    )
    context_ax.axis("off")
    context_ax.set_aspect("equal", adjustable="datalim")

    focus_ax = None
    if has_focus:
        focus_ax = figure.add_axes([0.55, network_bottom, 0.41, network_height])
        focus_ax.set_gid("network_focus")
        for rec in focus_edges:
            x1, y1 = focus_pos[rec["source"]]
            x2, y2 = focus_pos[rec["target"]]
            focus_ax.plot(
                [x1, x2], [y1, y2], color="#8A8A8A", alpha=0.8,
                linewidth=0.6 + 1.2 * min(abs(float(rec["_cosine"])), 1.0), zorder=1,
            )
        focus_ax.scatter(
            [focus_pos[node_id][0] for node_id in focus_ids],
            [focus_pos[node_id][1] for node_id in focus_ids],
            s=110.0,
            c=[class_colors[class_by_id[node_id]] for node_id in focus_ids],
            edgecolors="white", linewidths=0.7, zorder=2,
        )
        for node_id in focus_ids:
            x, y = focus_pos[node_id]
            angle = math.atan2(y, x)
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            ha = "left" if cos_a > 0.2 else ("right" if cos_a < -0.2 else "center")
            va = "bottom" if sin_a > 0.2 else ("top" if sin_a < -0.2 else "center")
            # Structure nodes carry '#n id' exactly once; plain focus nodes carry the id only.
            focus_ax.text(
                1.26 * cos_a,
                1.26 * sin_a,
                structure_label.get(node_id, _shorten(node_id, 16)),
                ha=ha, va=va, fontsize=7, color="#222222", zorder=4,
            )
        focus_ax.set_xlim(-1.75, 1.75)
        focus_ax.set_ylim(-1.55, 1.75)
        focus_ax.set_aspect("equal", adjustable="datalim")
        focus_ax.axis("off")
        focus_ax.set_title(
            pl.text(
                "selected_subgraph",
                language,
                nodes=len(focus_ids),
                edges=len(focus_edges),
            ),
            fontsize=8,
        )

    class_ax = None
    class_distribution_audit = None
    if show_class_distribution:
        class_ax = figure.add_axes([0.07, class_bottom, 0.90, class_top - class_bottom])
        class_ax.set_gid("class_distribution")
        class_distribution_audit = _draw_network_class_panel(
            class_ax,
            class_totals,
            class_colors,
            node_count,
            class_panel_top_n,
            evidence_counts,
            language=language,
        )

    panel_axes = [axis for axis in (context_ax, focus_ax, class_ax) if axis is not None]
    side_gids = [str(axis.get_gid()) for axis in (focus_ax, class_ax) if axis is not None]
    panel_exemptions = ([{
        "panels": side_gids,
        "checks": ["panel-width", "horizontal-gutter"],
        "reason": "publication layout uses a wider focus panel and a separate full-width class row",
    }] if side_gids else [])
    layout_manifest, panel_report = _panel_alignment_audit(
        fig=figure, axes=panel_axes, exemptions=panel_exemptions
    )
    png, svg, pdf = _save_figure(figure, png_path)

    focus_rows = []
    node_meta = {str(rec["feature_id"]): rec for rec in nodes.to_dict("records")}
    for record in focus_records:
        feature_id = record["feature_id"]
        meta = node_meta.get(feature_id, {})
        focus_rows.append({
            "feature_id": feature_id,
            "focus_rank": record["focus_rank"],
            "degree": record["degree"],
            "is_annotated": record["is_annotated"],
            "vip": record["vip"] if record["vip"] is not None else "",
            "chemical_class": _normalize_class_label(meta.get("chemical_class")),
            "compound_name": _clean_text(meta.get("compound_name"), ""),
            "has_structure": feature_id in structure_nodes,
            "structure_number": structure_number.get(feature_id, ""),
        })
    focus_csv_path = png_path.with_name(f"{png_path.stem}.focus_nodes.csv")
    focus_csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        focus_rows,
        columns=["feature_id", "focus_rank", "degree", "is_annotated", "vip",
                 "chemical_class", "compound_name", "has_structure", "structure_number"],
    ).to_csv(focus_csv_path, index=False)
    focus_edges_path = png_path.with_name(f"{png_path.stem}.focus_edges.csv")
    pd.DataFrame(
        [{"source": rec["source"], "target": rec["target"], "cosine": float(rec["_cosine"])}
         for rec in focus_edges],
        columns=["source", "target", "cosine"],
    ).to_csv(focus_edges_path, index=False)

    focus_edges_induced = all(
        rec["source"] in focus_set and rec["target"] in focus_set for rec in focus_edges
    )
    publication_layout = {
        "enabled": True,
        "style": "compact_publication",
        "figure_size_in": [round(width_in, 3), round(height_in, 3)],
        "structure_title_fontsize_pt": 7,
        "focus_layout": "deterministic circular; not chemical distances",
        "focus_positions": {
            node_id: [round(float(x), 4), round(float(y), 4)]
            for node_id, (x, y) in focus_pos.items()
        },
        "focus_node_labels": {
            node_id: structure_label.get(node_id, node_id) for node_id in focus_ids
        },
        "layout_fractions": {
            "structures": [0.055, 0.68, 0.975, 0.90] if has_structures else None,
            "network_context": [0.06, network_bottom, 0.42, network_top],
            "network_focus": [0.55, network_bottom, 0.96, network_top] if has_focus else None,
            "class_distribution": (
                [0.07, class_bottom, 0.97, class_top] if class_ax is not None else None
            ),
        },
        "class_row": "separate_full_width" if class_ax is not None else None,
        "panels": (
            [f"structure_{index}" for index in range(1, len(structures) + 1)]
            + ["network_context"]
            + (["network_focus"] if has_focus else [])
            + (["class_distribution"] if class_ax is not None else [])
        ),
        "counts": {
            "full_nodes": node_count,
            "full_edges": int(len(edges)),
            "context_nodes": node_count,
            "context_edges": int(len(edges)),
            "focus_nodes": len(focus_ids),
            "focus_edges": len(focus_edges),
            "background_only_nodes": len(background_ids),
            "structures": len(structures),
            "unknown_class": class_values.count(_UNKNOWN_LABEL),
        },
        "focus_selection": focus_selection,
        "background_only_feature_ids": background_ids,
        "focus_edges": [
            {"source": rec["source"], "target": rec["target"], "cosine": float(rec["_cosine"])}
            for rec in focus_edges
        ],
        "structure_labels": [
            {"number": st["number"], "feature_id": st["node_id"]} for st in structures
        ],
        "focus_nodes_csv": str(focus_csv_path),
        "focus_edges_csv": str(focus_edges_path),
        "background_note": (
            "The focus zoom excludes background-only nodes; every one of them is still drawn in "
            "the full-context panel and their count/IDs are disclosed, so the full network is "
            "never hidden."
        ),
    }

    structure_summary = [
        {
            "number": st["number"],
            "node_id": st["node_id"],
            "smiles": st["smiles"],
            "compound_name": st["compound_name"],
            "chemical_class": st["chemical_class"],
            "is_annotated": st["is_annotated"],
        }
        for st in structures
    ]
    facts.extend(
        [
            f"Publication layout: full context of {node_count} nodes / {len(edges)} edges plus a "
            f"{len(focus_ids)}-node / {len(focus_edges)}-edge focus neighbourhood.",
            "Focus panel uses a deterministic circular layout (not chemical distances); the "
            "full-context panel keeps the source coordinates and only highlights the focus nodes "
            "with markers, so no '#n' callout covers the edges.",
            "Structure '#n' association is disclosed once in the focus-panel labels and in "
            f"{focus_csv_path.name}; no overlay callouts are drawn on the full context.",
            f"Focus zoom shows only real induced focus nodes/edges; {len(background_ids)} "
            "background-only node(s) remain drawn in the full-context panel and are exported to CSV.",
            f"Structures drawn: {len(structures)} (titles are '#n feature_id'); "
            f"RDKit available: {rdkit_available}; unparsed SMILES: {invalid_smiles}.",
            f"Unknown class count retained: {class_values.count(_UNKNOWN_LABEL)}.",
            f"Representative focus selection: {focus_selection['metric']} ({focus_selection['sort_key']}).",
            f"Layout source: {layout_source}.",
        ]
    )
    if class_ax is not None:
        facts.append(
            "Chemical-class coverage is drawn as a separate full-width bottom row (not embedded "
            "between the network panels); the standalone class figure keeps the complete counts."
        )
    else:
        facts.append(
            "Chemical-class bars are omitted from the publication figure by default; the "
            "standalone class figure provides the complete counts."
        )
    if focus_ids and not structures:
        facts.append("No representative node provided a parseable SMILES; no structure was drawn.")
    _merge_data_audit(data_audit, audit_limitation, facts, limitations)
    semantic_audit = {
        "plot_type": plot_type,
        "language": language,
        "title": title,
        "title_audit": pl.title_audit(
            plot_type, cfg.get("title"), language, default=title
        ),
        "input_files": ["network_nodes.csv", "network_edges.csv", "network_layout.csv"],
        "counts": {
            "n_nodes": node_count,
            "n_edges": int(len(edges)),
            "n_classes": len(class_order),
            "n_unknown_class": class_values.count(_UNKNOWN_LABEL),
            "n_focus": len(focus_ids),
            "n_structures": len(structures),
        },
        "network": {
            "n_nodes": node_count,
            "n_edges": int(len(edges)),
            "n_structures": len(structures),
            "structures": structure_summary,
            "node_ids": node_ids,
            "focus": focus_selection,
            "focus_feature_ids": focus_ids,
            "focus_n": len(focus_ids),
            "publication_layout": publication_layout,
            "class_distribution": class_distribution_audit,
            "classification_evidence": {
                "grouping_basis": "declared classification_source token match; display grouping only",
                "counts": {key: int(evidence_counts[key]) for key in ("direct", "inferred", "unlabeled", "unknown")},
                "unknown_class": class_values.count(_UNKNOWN_LABEL),
            },
            "invalid_smiles": invalid_smiles,
            "rdkit_available": rdkit_available,
            "edge_cosine_range": [float(edges["_cosine"].min()), float(edges["_cosine"].max())],
            "degree_range": [min(degrees.values()) if degrees else 0, max(degrees.values()) if degrees else 0],
            "layout_source": layout_source,
            "missing_layout_nodes": missing_layout,
        },
        "class_counts": {value: class_values.count(value) for value in class_order},
        "class_colors": class_colors,
        "transformations": [
            "all nodes and edges drawn in the full-context panel with source coordinates; focus "
            "panel is a real induced subgraph on a deterministic circular layout (not chemical "
            "distances); class colors from chemical_class",
            "compact publication canvas (7.2x5.5 in default); structures on the top row, network "
            "row with context/focus, optional separate full-width class row",
        ],
        "layout_manifest": layout_manifest,
        "panel_alignment": panel_report,
        "checks": {
            "all_nodes_drawn": all(node_id in pos for node_id in node_ids),
            "drawn_nodes": node_count,
            "drawn_edges": int(len(edges)),
            "structure_nodes_in_network": structure_nodes.issubset(node_set),
            "focus_nodes_in_network": focus_set.issubset(node_set),
            "structures_from_focus_nodes": (
                structure_nodes.issubset(focus_set) if focus_ids else True
            ),
            "focus_edges_are_induced_subgraph": focus_edges_induced,
            "focus_layout_is_deterministic_circular": bool(has_focus),
            "context_has_no_overlay_callouts": len(context_ax.texts) == 0,
            "class_row_is_separate_full_width": (
                class_ax is None or float(class_ax.get_position().width) >= 0.80
            ),
            "background_only_nodes_disclosed": len(background_ids) == node_count - len(focus_ids),
            "compact_canvas": width_in <= 8.0 and height_in <= 6.5,
        },
        "data_audit": data_audit,
    }
    result = _finalize(plot_type, png_path, svg, facts, limitations, semantic_audit, pdf)
    result["outputs"]["focus_nodes_csv"] = str(focus_csv_path)
    result["outputs"]["focus_edges_csv"] = str(focus_edges_path)
    result["semantic_audit"].setdefault("outputs", {}).update({
        "focus_nodes_csv": str(focus_csv_path),
        "focus_edges_csv": str(focus_edges_path),
    })
    _write_json(_render_audit_path(png_path), result)
    return result


def render_annotated_network(
    data_dir: Path,
    output_path: Path,
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    cfg = dict(plot_config or {})
    root = Path(data_dir)
    png_path = _primary_png_path(output_path)
    plot_type = "annotated_network"
    title, title_audit, language = _localized_title(
        plot_type, cfg, "annotated_network_default_title"
    )

    nodes_path = root / "network_nodes.csv"
    edges_path = root / "network_edges.csv"
    layout_path = root / "network_layout.csv"
    nodes = _read_csv(nodes_path)
    _require_columns(
        nodes,
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        nodes_path,
    )
    edges = _read_csv(edges_path)
    _require_columns(edges, ["source", "target", "cosine"], edges_path)
    layout = _read_csv(layout_path)
    _require_columns(layout, ["node_id", "x", "y"], layout_path)

    data_audit, audit_limitation = _load_data_audit(root)
    limitations: list[str] = []
    facts: list[str] = []

    if len(nodes) == 0:
        if len(edges) != 0:
            raise ValueError("network_edges.csv has edges while network_nodes.csv has no nodes.")
        return _empty_selection_result(
            plot_type,
            png_path,
            title,
            pl.text("no_network_nodes", language),
            data_audit,
        )

    nodes = nodes.copy()
    nodes["feature_id"] = nodes["feature_id"].astype(str)
    nodes = _dedupe_or_reject(
        nodes,
        "feature_id",
        ["chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        "network_nodes.csv",
        limitations,
    )
    node_ids = nodes["feature_id"].tolist()
    node_set = set(node_ids)

    edges = edges.copy()
    edges["source"] = edges["source"].astype(str)
    edges["target"] = edges["target"].astype(str)
    missing_endpoints = ~(edges["source"].isin(node_set) & edges["target"].isin(node_set))
    if missing_endpoints.any():
        bad = edges.loc[missing_endpoints, ["source", "target"]].head(5).to_dict("records")
        raise ValueError(
            f"network_edges.csv has {int(missing_endpoints.sum())} edge(s) referencing nodes absent from "
            f"network_nodes.csv, e.g. {bad}."
        )
    edges = edges.assign(_cosine=_require_finite(edges["cosine"], "network_edges.csv cosine"))

    layout = layout.copy()
    layout["node_id"] = layout["node_id"].astype(str)
    layout = _dedupe_or_reject(layout, "node_id", ["x", "y"], "network_layout.csv", limitations)
    layout_x = _require_finite(layout["x"], "network_layout.csv x")
    layout_y = _require_finite(layout["y"], "network_layout.csv y")
    pos = {
        str(node_id): (float(x), float(y))
        for node_id, x, y in zip(layout["node_id"], layout_x, layout_y)
    }
    missing_layout = [node_id for node_id in node_ids if node_id not in pos]
    layout_source = "network_layout.csv"
    if missing_layout:
        pos.update(_fallback_positions(missing_layout))
        layout_source = "network_layout.csv + fallback circle"
        limitations.append(
            f"{len(missing_layout)} node(s) missing from network_layout.csv; placed on a fallback circle."
        )

    from collections import Counter

    degree_counter: Counter[str] = Counter()
    for source, target in zip(edges["source"], edges["target"]):
        degree_counter[source] += 1
        degree_counter[target] += 1
    degrees = {node_id: int(degree_counter.get(node_id, 0)) for node_id in node_ids}

    class_values: list[str] = [_normalize_class_label(value) for value in nodes["chemical_class"].tolist()]
    class_colors, class_order = _color_map_for(
        class_values, cfg.get("palette") if isinstance(cfg.get("palette"), dict) else None
    )
    class_colors.setdefault(_UNKNOWN_LABEL, "#B0B0B0")
    if _UNKNOWN_LABEL not in (cfg.get("palette") or {}):
        class_colors[_UNKNOWN_LABEL] = "#B0B0B0"
    if len(class_order) > 20:
        limitations.append(f"{len(class_order)} classes exceed the 20-color palette; some classes share colors.")

    focus_nodes, focus_selection = _select_focus_nodes(node_ids, degrees, nodes, cfg, limitations)
    focus_ids = [record["feature_id"] for record in focus_nodes]
    focus_set = set(focus_ids)

    rdkit = _load_rdkit()
    rdkit_available = rdkit is not None
    # 结构候选来自重点节点；focus_top_n=0 时退回按度数排序的全量候选，仍不删任何节点。
    structure_candidates = focus_ids or sorted(
        node_ids, key=lambda node_id: (-degrees.get(node_id, 0), node_id)
    )
    structures, invalid_smiles = _select_structures(
        nodes, structure_candidates, cfg, limitations, rdkit
    )
    structure_nodes = {st["node_id"] for st in structures}

    class_totals: dict[str, int] = {}
    for value in class_values:
        class_totals[value] = class_totals.get(value, 0) + 1
    evidence_counts = {"direct": 0, "inferred": 0, "unlabeled": 0, "unknown": 0}
    for class_value, source_value in zip(class_values, nodes["classification_source"].tolist()):
        if class_value == _UNKNOWN_LABEL:
            evidence_counts["unknown"] += 1
        else:
            group = _source_evidence_group(source_value)
            evidence_counts[group if group != "unknown" else "unlabeled"] += 1

    node_count = len(node_ids)
    fig_width = max(7.0, min(20.0, 4.5 + 0.09 * node_count))
    fig_height = max(6.0, min(18.0, 4.0 + 0.07 * node_count))
    show_class_distribution = cfg.get("show_class_distribution")
    if show_class_distribution is None:
        show_class_distribution = True
    show_class_distribution = bool(show_class_distribution)
    class_panel_top_n = _to_int(cfg.get("class_panel_top_n"))
    if class_panel_top_n is None:
        class_panel_top_n = 12
    if class_panel_top_n < 1:
        raise ValueError(f"class_panel_top_n must be a positive integer, got {class_panel_top_n!r}.")

    if bool(cfg.get("publication_style", False)):
        return _render_network_publication(
            cfg=cfg,
            title=title,
            png_path=png_path,
            plot_type=plot_type,
            node_ids=node_ids,
            nodes=nodes,
            edges=edges,
            pos=pos,
            degrees=degrees,
            class_values=class_values,
            class_colors=class_colors,
            class_order=class_order,
            class_totals=class_totals,
            evidence_counts=evidence_counts,
            focus_records=focus_nodes,
            focus_selection=focus_selection,
            structures=structures,
            invalid_smiles=invalid_smiles,
            rdkit_available=rdkit_available,
            structure_nodes=structure_nodes,
            layout_source=layout_source,
            missing_layout=missing_layout,
            show_class_distribution=show_class_distribution,
            class_panel_top_n=class_panel_top_n,
            data_audit=data_audit,
            audit_limitation=audit_limitation,
            limitations=limitations,
            facts=facts,
        )

    if structures or show_class_distribution:
        figure = plt.figure(figsize=(fig_width + 2.6, fig_height))
        outer = figure.add_gridspec(1, 2, width_ratios=[3.4, 1.15], wspace=0.02)
        ax = figure.add_subplot(outer[0, 0])
        ax.set_gid("network")
        structure_ax = None
        class_ax = None
        if structures and show_class_distribution:
            right = outer[0, 1].subgridspec(
                2, 1, height_ratios=[max(1.0, 0.5 * len(structures)), 1.0], hspace=0.10
            )
            structure_ax = figure.add_subplot(right[0, 0])
            class_ax = figure.add_subplot(right[1, 0])
        elif structures:
            structure_ax = figure.add_subplot(outer[0, 1])
        else:
            class_ax = figure.add_subplot(outer[0, 1])
        if structure_ax is not None:
            structure_ax.set_gid("structure_insets")
            structure_ax.axis("off")
        if class_ax is not None:
            class_ax.set_gid("class_distribution")
    else:
        figure, ax = plt.subplots(figsize=(fig_width, fig_height))
        ax.set_gid("network")
        structure_ax = None
        class_ax = None

    for rec in edges[["source", "target", "_cosine"]].to_dict("records"):
        x1, y1 = pos[rec["source"]]
        x2, y2 = pos[rec["target"]]
        ax.plot(
            [x1, x2],
            [y1, y2],
            color=str(cfg.get("edge_color") or "#B0B0B0"),
            alpha=0.45,
            linewidth=0.4 + 1.6 * min(abs(float(rec["_cosine"])), 1.0),
            zorder=1,
        )

    sizes = np.clip([40.0 + 22.0 * degrees[node_id] for node_id in node_ids], 30.0, 900.0)
    ax.scatter(
        [pos[node_id][0] for node_id in node_ids],
        [pos[node_id][1] for node_id in node_ids],
        s=sizes,
        c=[class_colors[value] for value in class_values],
        edgecolors="white",
        linewidths=0.6,
        zorder=2,
    )

    # 重点节点加描边环；只标真实节点，不代表额外数据。
    if focus_nodes:
        size_by_id = {node_id: float(size) for node_id, size in zip(node_ids, sizes)}
        ax.scatter(
            [pos[node_id][0] for node_id in focus_ids],
            [pos[node_id][1] for node_id in focus_ids],
            s=[size_by_id[node_id] * 1.7 for node_id in focus_ids],
            facecolors="none",
            edgecolors="#1A1A1A",
            linewidths=0.9,
            zorder=3,
        )

    show_labels = cfg.get("show_node_labels")
    if show_labels is None:
        show_labels = node_count <= 40
    if bool(show_labels):
        for node_id in node_ids:
            x, y = pos[node_id]
            ax.annotate(
                _shorten(node_id, 16),
                (x, y),
                textcoords="offset points",
                xytext=(0, 7),
                ha="center",
                fontsize=6,
                color="#333333",
                zorder=4,
            )

    focus_labels = cfg.get("focus_labels")
    if focus_labels is None:
        focus_labels = bool(show_labels)
    if bool(focus_labels) and not bool(show_labels):
        for node_id in focus_ids:
            if node_id in structure_nodes:
                continue
            x, y = pos[node_id]
            ax.annotate(
                _shorten(node_id, 16),
                (x, y),
                textcoords="offset points",
                xytext=(0, 7),
                ha="center",
                fontsize=6,
                color="#333333",
                zorder=4,
            )

    rasterize_graph = bool(cfg.get("rasterize_graph", len(nodes) > 500))
    if rasterize_graph:
        # Dense graph marks form a preview layer; labels remain vector/editable.
        # Node/edge tables and coordinates retain the complete editable graph.
        ax.set_rasterization_zorder(3)
    figure.canvas.draw()
    label_centers: list[np.ndarray] = []
    for number, structure in enumerate(structures, start=1):
        structure["number"] = number
        x, y = pos[structure["node_id"]]
        anchor = ax.transData.transform((x, y))
        # Keep numbered callouts apart in display units regardless of graph scale.
        offset = (0, 0)
        for radius in (0, 24, 40, 56, 72):
            candidates = [(0, 0)] if radius == 0 else [
                (radius * np.cos(angle), radius * np.sin(angle))
                for angle in np.linspace(0, 2 * np.pi, 12, endpoint=False)]
            found = False
            for dx, dy in candidates:
                center = anchor + np.array([dx, dy]) * figure.dpi / 72
                if all(np.linalg.norm(center - prior) >= 24 * figure.dpi / 72
                       for prior in label_centers):
                    offset = (dx, dy)
                    found = True
                    break
            if found:
                break
        label_centers.append(anchor + np.array(offset) * figure.dpi / 72)
        if offset != (0, 0):
            target = ax.transData.inverted().transform(label_centers[-1])
            ax.plot([x, target[0]], [y, target[1]], color="#555555", lw=0.5, zorder=2)
        ax.annotate(
            f"#{number}", (x, y), xytext=offset, textcoords="offset points",
            ha="center",
            va="center",
            fontsize=9,
            fontweight="bold",
            zorder=5,
            bbox={"boxstyle": "circle,pad=0.55", "facecolor": "#FFF3B0", "edgecolor": "#333333", "linewidth": 0.6},
        )

    if structure_ax is not None:
        per_slot = 1.0 / len(structures)
        for index, structure in enumerate(structures):
            bottom = 1.0 - (index + 1) * per_slot
            inset = structure_ax.inset_axes([0.02, bottom + 0.01, 0.96, per_slot - 0.02])
            inset.imshow(np.asarray(structure["image"]))
            inset.axis("off")
            inset_label = f"#{structure['number']} {_shorten(structure['compound_name'], 18)}"
            if structure.get("chemical_class"):
                inset_label += f" [{_shorten(structure['chemical_class'], 14)}]"
            inset.set_title(inset_label, fontsize=7)

    class_distribution_audit = None
    if class_ax is not None:
        class_distribution_audit = _draw_network_class_panel(
            class_ax,
            class_totals,
            class_colors,
            node_count,
            class_panel_top_n,
            evidence_counts,
            language=language,
        )

    ax.set_title(title)
    ax.axis("off")
    if len(class_order) <= 15:
        handles = [Patch(facecolor=class_colors[value], label=value) for value in class_order]
        ax.legend(
            handles=handles,
            title=pl.text("chemical_class", language),
            loc="upper center",
            bbox_to_anchor=(0.5, -0.02),
            ncol=max(1, min(4, len(class_order))),
            fontsize=8,
            frameon=False,
        )
    panel_axes = [axis for axis in (ax, structure_ax, class_ax) if axis is not None]
    side_panel_gids = [
        str(axis.get_gid()) for axis in (structure_ax, class_ax) if axis is not None
    ]
    panel_exemptions = ([{
        "panels": side_panel_gids,
        "checks": ["panel-width", "horizontal-gutter"],
        "reason": "structure/class side panels are intentionally narrower than the network panel",
    }] if side_panel_gids else [])
    layout_manifest, panel_report = _panel_alignment_audit(
        fig=figure, axes=panel_axes, exemptions=panel_exemptions
    )
    png, svg, pdf = _save_figure(figure, png_path)

    structure_summary = [
        {
            "number": st["number"],
            "node_id": st["node_id"],
            "smiles": st["smiles"],
            "compound_name": st["compound_name"],
            "chemical_class": st["chemical_class"],
            "is_annotated": st["is_annotated"],
        }
        for st in structures
    ]
    facts.extend(
        [
            f"{node_count} nodes and {len(edges)} edges drawn without truncation; "
            "the full node/edge tables remain auditable.",
            f"Nodes colored by {len(class_order)} chemical class(es); Unknown nodes: {class_values.count(_UNKNOWN_LABEL)}.",
            f"Representative focus panel: {len(focus_ids)} node(s) by metric {focus_selection['metric']} "
            f"({focus_selection['sort_key']}); node/edge counts are unchanged by this display selection.",
            f"RDKit available: {rdkit_available}; structures drawn: {len(structures)}"
            + (f" -> nodes {[st['node_id'] for st in structures]}." if structures else "."),
            f"Degree range (from edges): {min(degrees.values()) if degrees else 0} to {max(degrees.values()) if degrees else 0}.",
            f"Layout source: {layout_source}.",
            "Classification evidence grouping is a display split from classification_source, "
            f"not a re-identification: direct={evidence_counts['direct']}, "
            f"inferred/heuristic={evidence_counts['inferred']}, "
            f"source-unlabeled={evidence_counts['unlabeled']}, unknown-class={evidence_counts['unknown']}.",
        ]
    )
    if focus_ids and not structures:
        facts.append("No representative node provided a parseable SMILES; no structure was drawn.")
    _merge_data_audit(data_audit, audit_limitation, facts, limitations)
    semantic_audit = {
        "plot_type": plot_type,
        "input_files": ["network_nodes.csv", "network_edges.csv", "network_layout.csv"],
        "counts": {
            "n_nodes": node_count,
            "n_edges": int(len(edges)),
            "n_classes": len(class_order),
            "n_unknown_class": class_values.count(_UNKNOWN_LABEL),
            "n_focus": len(focus_ids),
            "n_structures": len(structures),
        },
        "network": {
            "n_nodes": node_count,
            "n_edges": int(len(edges)),
            "n_structures": len(structures),
            "structures": structure_summary,
            "node_ids": node_ids,
            "focus": focus_selection,
            "focus_feature_ids": focus_ids,
            "focus_n": len(focus_ids),
            "publication_layout": {"enabled": False},
            "class_distribution": class_distribution_audit,
            "classification_evidence": {
                "grouping_basis": "declared classification_source token match; display grouping only",
                "counts": {key: int(evidence_counts[key]) for key in ("direct", "inferred", "unlabeled", "unknown")},
                "unknown_class": class_values.count(_UNKNOWN_LABEL),
            },
            "invalid_smiles": invalid_smiles,
            "rdkit_available": rdkit_available,
            "edge_cosine_range": [float(edges["_cosine"].min()), float(edges["_cosine"].max())],
            "degree_range": [min(degrees.values()) if degrees else 0, max(degrees.values()) if degrees else 0],
            "layout_source": layout_source,
            "missing_layout_nodes": missing_layout,
        },
        "class_counts": {value: class_values.count(value) for value in class_order},
        "class_colors": class_colors,
        "transformations": ["all nodes and edges drawn; class colors from chemical_class; layout as provided",
                            f"dense graph raster layer={rasterize_graph}; labels remain editable vectors"],
        "layout_manifest": layout_manifest,
        "panel_alignment": panel_report,
        "checks": {
            "all_nodes_drawn": all(node_id in pos for node_id in node_ids),
            "drawn_nodes": node_count,
            "drawn_edges": int(len(edges)),
            "structure_nodes_in_network": structure_nodes.issubset(node_set),
            "focus_nodes_in_network": focus_set.issubset(node_set),
            "structures_from_focus_nodes": (
                structure_nodes.issubset(focus_set) if focus_ids else True
            ),
        },
        "language": language,
        "title": title,
        "title_audit": title_audit,
        "data_audit": data_audit,
    }
    return _finalize(plot_type, png_path, svg, facts, limitations, semantic_audit, pdf)


# --------------------------------------------------------------------------- public entry point


def render_scientific_plot(
    plot_type: str,
    data_dir: str | Path,
    output_path: str | Path,
    plot_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按通用数据契约渲染科研图, 返回 facts/limitations/semantic_audit。"""
    if plot_type not in SCIENTIFIC_PLOT_TYPES:
        raise ValueError(
            f"Unknown scientific plot_type {plot_type!r}; supported types: {sorted(SCIENTIFIC_PLOT_TYPES)}."
        )
    from agent_c.feature_abundance import render_feature_abundance

    dispatch = {
        "feature_abundance": render_feature_abundance,
        "hca_dendrogram": render_hca_dendrogram,
        "annotated_heatmap": render_annotated_heatmap,
        "annotated_network": render_annotated_network,
        "chemical_class_bar": render_chemical_class_bar,
    }
    return dispatch[plot_type](Path(data_dir), Path(output_path), dict(plot_config or {}))


__all__ = [
    "SCIENTIFIC_PLOT_TYPES",
    "render_scientific_plot",
    "render_chemical_class_bar",
    "render_hca_dendrogram",
    "render_annotated_heatmap",
    "render_annotated_network",
]
