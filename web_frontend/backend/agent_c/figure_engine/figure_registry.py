"""把已有结果表收成 FigureFacts。类型识别沿用 PlotSpec。"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from web_frontend.backend.agent_c.figure_data_narrative import (
    _locate_table,
    resolve_figure_plot_type,
)
from web_frontend.backend.agent_c.figure_engine.figure_facts import make_fact, make_figure_facts
from web_frontend.backend.plot_edit_registry import get_plot_spec


def _read_rows(path: Path | None) -> list[dict[str, str]]:
    if path is None or not path.is_file():
        return []
    try:
        with path.open(encoding="utf-8", errors="ignore", newline="") as handle:
            return list(csv.DictReader(handle))
    except OSError:
        return []


def _rel(results_dir: Path, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return str(path.resolve().relative_to(results_dir.resolve())).replace("\\", "/")
    except ValueError:
        return path.name


def _axis_columns(rows: list[dict[str, str]], kind: str) -> list[str]:
    if not rows:
        return []
    found = []
    for name in rows[0]:
        text = str(name or "")
        if kind == "pca" and text.upper().startswith("PC") and len(text) > 2 and text[2:3].isdigit():
            found.append(text)
        elif kind == "plsda" and text.lower().startswith("comp"):
            found.append(text)
    return found[:4]


def _group_counts(rows: list[dict[str, str]]) -> dict[str, int]:
    if not rows:
        return {}
    key = next((name for name in rows[0] if str(name).lower() == "group"), "")
    if not key:
        return {}
    counts: dict[str, int] = {}
    for row in rows:
        label = str(row.get(key) or "").strip()
        if label:
            counts[label] = counts.get(label, 0) + 1
    return counts


def _row_labels(rows: list[dict[str, str]]) -> list[str]:
    if not rows:
        return []
    key = next(iter(rows[0]))
    return [str(row.get(key) or "").strip() for row in rows if str(row.get(key) or "").strip()]


def _feature_ids(rows: list[dict[str, str]]) -> list[str]:
    if not rows:
        return []
    key = next((name for name in rows[0] if str(name).lower() in {"feature_id", "feature", "name"}), "")
    if not key:
        key = next(iter(rows[0]))
    return [str(row.get(key) or "").strip() for row in rows if str(row.get(key) or "").strip()]


def _variance_value(path: Path | None, limit: int = 2) -> dict[str, float]:
    values: dict[str, float] = {}
    for row in _read_rows(path)[:limit]:
        component = str(row.get("component") or "").strip()
        try:
            share = float(row.get("explained_variance") or "")
        except ValueError:
            continue
        if component:
            values[component] = share
    return values


class _Adapter:
    figure_type = ""

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class PcaAdapter(_Adapter):
    figure_type = "pca"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        scores = _locate_table(results_dir, results_dir, "pca_scores.csv")
        variance = _locate_table(results_dir, results_dir, "pca_explained_variance.csv")
        rows = _read_rows(scores)
        facts = []
        limitations = []
        files = [item for item in (_rel(results_dir, scores), _rel(results_dir, variance)) if item]
        if rows:
            facts.append(make_fact("F001", "sample_count", len(rows), _rel(results_dir, scores), "measured"))
            groups = _group_counts(rows)
            if groups:
                facts.append(make_fact("F002", "groups", groups, _rel(results_dir, scores), "measured"))
            else:
                limitations.append("得分表没有分组列，不能从这张图确认样本分组。")
            axes = _axis_columns(rows, "pca")
            if len(axes) >= 2:
                facts.append(make_fact("F004", "axis_columns", axes[:2], _rel(results_dir, scores), "measured"))
            sample_ids = _row_labels(rows)
            if sample_ids:
                facts.append(make_fact("F005", "sample_ids", sample_ids, _rel(results_dir, scores), "measured"))
        else:
            limitations.append("未找到 pca_scores.csv，不能报告样本数。")
        shares = _variance_value(variance)
        if shares:
            facts.append(make_fact(
                "F003", "variance_explained", shares, _rel(results_dir, variance), "computed",
            ))
        else:
            limitations.append("未找到 pca_explained_variance.csv，不写主成分解释比例。")
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=files,
            metadata={"sample_count": len(rows), "groups": sorted(_group_counts(rows))},
            facts=facts,
            limitations=limitations,
        )


class PlsdaAdapter(_Adapter):
    figure_type = "plsda"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        scores = _locate_table(results_dir, results_dir, "plsda_scores.csv")
        variance = _locate_table(results_dir, results_dir, "plsda_explained_variance.csv")
        metrics = _locate_table(results_dir, results_dir, "plsda_metrics.csv")
        audit = _locate_table(results_dir, results_dir, "plsda_validation_audit.txt")
        rows = _read_rows(scores)
        metric_rows = _read_rows(metrics)
        facts = []
        limitations = []
        files = [
            item for item in (
                _rel(results_dir, scores),
                _rel(results_dir, variance),
                _rel(results_dir, metrics),
                _rel(results_dir, audit),
            ) if item
        ]
        if rows:
            facts.append(make_fact("F001", "sample_count", len(rows), _rel(results_dir, scores), "measured"))
            axes = _axis_columns(rows, "plsda")
            if len(axes) >= 2:
                facts.append(make_fact("F005", "axis_columns", axes[:2], _rel(results_dir, scores), "measured"))
            sample_ids = _row_labels(rows)
            if sample_ids:
                facts.append(make_fact("F006", "sample_ids", sample_ids, _rel(results_dir, scores), "measured"))
        else:
            limitations.append("未找到 plsda_scores.csv，不能报告样本数。")
        shares = _variance_value(variance)
        if shares:
            facts.append(make_fact(
                "F002", "component_coordinate_variance", shares,
                _rel(results_dir, variance), "computed",
            ))
        else:
            limitations.append("未找到 plsda_explained_variance.csv，不写成分坐标解释比例。")
        if metric_rows:
            last = metric_rows[-1]
            facts.append(make_fact(
                "F003",
                "model_fit",
                {
                    "component": last.get("component") or "",
                    "R2Y": last.get("R2Y") or "",
                    "Q2": last.get("Q2") or "",
                },
                _rel(results_dir, metrics),
                "statistical",
            ))
        else:
            limitations.append("未找到 plsda_metrics.csv，不写 R2Y 或 Q2。")
        permutations = _permutation_count(audit)
        if permutations is not None:
            facts.append(make_fact(
                "F004", "n_permutations", permutations, _rel(results_dir, audit), "measured",
            ))
        else:
            limitations.append("未找到置换次数，不能把得分分离写成模型已经验证。")
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=files,
            metadata={"sample_count": len(rows)},
            facts=facts,
            limitations=limitations,
        )


class VipAdapter(_Adapter):
    figure_type = "vip_bar"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        path = _locate_table(results_dir, results_dir, "vip_scores.csv")
        rows = _read_rows(path)
        source = _rel(results_dir, path)
        facts = []
        limitations = []
        if not rows:
            limitations.append("未找到 vip_scores.csv，不写 VIP 数值。")
            return make_figure_facts(
                figure_id=str(figure.get("figure_id") or ""),
                figure_type=self.figure_type,
                files=[source] if source else [],
                limitations=limitations,
            )
        facts.append(make_fact("F001", "row_count", len(rows), source, "measured"))
        name_key = next((key for key in rows[0] if key.lower() in {"feature", "name"}), "")
        value_key = next((key for key in rows[0] if key.lower() == "vip"), "")
        ranked = []
        if value_key:
            for row in rows:
                try:
                    score = float(row.get(value_key) or "")
                except ValueError:
                    continue
                ranked.append((str(row.get(name_key) or ""), score))
            ranked.sort(key=lambda item: item[1], reverse=True)
            above = sum(1 for _, score in ranked if score > 1)
            facts.append(make_fact("F002", "vip_gt_1_count", above, source, "computed"))
            facts.append(make_fact(
                "F003",
                "top_vip",
                [{"feature": name, "vip": score} for name, score in ranked[:5]],
                source,
                "measured",
            ))
        else:
            limitations.append("vip_scores.csv 没有 VIP 列，不写阈值计数。")
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=[source] if source else [],
            metadata={"feature_count": len(rows)},
            facts=facts,
            limitations=limitations,
        )


class HeatmapAdapter(_Adapter):
    figure_type = "heatmap_vip"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        matrix = _locate_table(results_dir, results_dir, "heatmap_top_vip_matrix.csv")
        if matrix is None:
            matrix = _locate_table(results_dir, results_dir, "heatmap_differential_matrix.csv")
        config = _locate_table(results_dir, results_dir, "heatmap_top_vip.plot_config.json")
        summary = _locate_table(results_dir, results_dir, "statistical_analysis_mixomics_summary.txt")
        rows = _read_rows(matrix)
        source = _rel(results_dir, matrix)
        facts = []
        limitations = []
        files = [item for item in (source, _rel(results_dir, config), _rel(results_dir, summary)) if item]
        if rows:
            facts.append(make_fact(
                "F001",
                "matrix_shape",
                {"rows": len(rows), "columns": len(rows[0])},
                source,
                "measured",
            ))
            feature_ids = _feature_ids(rows)
            if feature_ids:
                facts.append(make_fact("F004", "feature_ids", feature_ids, source, "measured"))
        else:
            limitations.append("未找到热图矩阵，不写行列数。")
        transform = _summary_value(summary, "heatmap_matrix_transform")
        if transform:
            facts.append(make_fact(
                "F002", "matrix_transform", transform, _rel(results_dir, summary), "measured",
            ))
        cluster = _cluster_setting(config)
        if cluster:
            facts.append(make_fact("F003", "cluster", cluster, _rel(results_dir, config), "measured"))
        else:
            limitations.append("聚类距离和连接方法未记录。")
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=files,
            facts=facts,
            limitations=limitations,
        )


class VolcanoAdapter(_Adapter):
    figure_type = "volcano"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        path = _locate_table(results_dir, results_dir, "volcano_results.csv")
        rows = _read_rows(path)
        source = _rel(results_dir, path)
        if not rows:
            return make_figure_facts(
                figure_id=str(figure.get("figure_id") or ""),
                figure_type=self.figure_type,
                files=[source] if source else [],
                limitations=["未找到 volcano_results.csv，不写上调或下调个数，也不补画火山图。"],
            )
        facts = [make_fact("F001", "row_count", len(rows), source, "measured")]
        sig_key = _column(rows, ("significant",))
        if sig_key:
            sig = sum(1 for row in rows if str(row.get(sig_key) or "").strip().lower() in {"true", "1", "yes"})
            facts.append(make_fact("F002", "significant_count", sig, source, "computed"))
        fc_key = _column(rows, ("log2fc", "log2foldchange"))
        if fc_key:
            up = down = filled = 0
            for row in rows:
                raw = str(row.get(fc_key) or "").strip()
                if not raw:
                    continue
                try:
                    value = float(raw)
                except ValueError:
                    continue
                filled += 1
                if value > 0:
                    up += 1
                elif value < 0:
                    down += 1
            if filled:
                facts.append(make_fact(
                    "F003", "log2fc_direction_counts", {"positive": up, "negative": down, "filled": filled},
                    source, "computed",
                ))
            else:
                return make_figure_facts(
                    figure_id=str(figure.get("figure_id") or ""),
                    figure_type=self.figure_type,
                    files=[source],
                    facts=facts,
                    limitations=["volcano_results.csv 的 log2FC 列为空，不写上调或下调个数。"],
                )
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=[source],
            facts=facts,
            limitations=[],
        )


class KeggAdapter(_Adapter):
    def __init__(self, figure_type: str) -> None:
        self.figure_type = figure_type

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        path = _locate_table(results_dir, results_dir, "kegg_compound_enrich.csv")
        rows = _read_rows(path)
        source = _rel(results_dir, path)
        if not rows:
            return make_figure_facts(
                figure_id=str(figure.get("figure_id") or ""),
                figure_type=self.figure_type,
                files=[source] if source else [],
                limitations=["未找到 kegg_compound_enrich.csv，不写通路富集数字，也不补画 KEGG 图。"],
            )
        facts = [make_fact("F001", "pathway_count", len(rows), source, "measured")]
        p_key = _column(rows, ("padj", "fdr", "p_value", "pvalue", "adj_p_value"))
        if p_key:
            below = 0
            for row in rows:
                try:
                    if float(row.get(p_key) or "") < 0.05:
                        below += 1
                except ValueError:
                    continue
            facts.append(make_fact("F002", "pathway_p_lt_0.05", {"column": p_key, "count": below}, source, "computed"))
        name_key = _column(rows, ("pathway", "description", "term", "id"))
        if name_key:
            names = [str(row.get(name_key) or "").strip() for row in rows[:3] if str(row.get(name_key) or "").strip()]
            if names:
                facts.append(make_fact("F003", "top_pathways", names, source, "measured"))
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=[source],
            facts=facts,
        )


class GroupPlotAdapter(_Adapter):
    figure_type = "feature_group_plot"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        path = _locate_table(results_dir, results_dir, "differential_metabolites_abundance.csv")
        rows = _read_rows(path)
        source = _rel(results_dir, path)
        if not rows:
            return make_figure_facts(
                figure_id=str(figure.get("figure_id") or ""),
                figure_type=self.figure_type,
                files=[],
                limitations=["未找到 differential_metabolites_abundance.csv，不写分组分布，也不补画箱线图。"],
            )
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=[source],
            metadata={"feature_count": len(rows), "column_count": len(rows[0])},
            facts=[make_fact(
                "F001", "group_plot_shape", {"rows": len(rows), "columns": len(rows[0])}, source, "measured",
            )],
        )


class RocAdapter(_Adapter):
    figure_type = "roc_auc_hist"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        path = _locate_table(results_dir, results_dir, "statistical_analysis_metax_roc.csv")
        rows = _read_rows(path)
        source = _rel(results_dir, path)
        if not rows:
            return make_figure_facts(
                figure_id=str(figure.get("figure_id") or ""),
                figure_type=self.figure_type,
                files=[],
                limitations=["未找到 statistical_analysis_metax_roc.csv，不写 AUC，也不补画 ROC 图。"],
            )
        facts = [make_fact("F001", "row_count", len(rows), source, "measured")]
        auc_key = _column(rows, ("auc", "roc_auc", "auc_value"))
        if auc_key:
            values = []
            for row in rows:
                try:
                    values.append(float(row.get(auc_key) or ""))
                except ValueError:
                    continue
            if values:
                facts.append(make_fact(
                    "F002",
                    "auc_summary",
                    {"column": auc_key, "min": min(values), "max": max(values), "n": len(values)},
                    source,
                    "computed",
                ))
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=[source],
            facts=facts,
            limitations=["该表只记录已有的 ROC 数值，不能写成模型具有泛化能力。"],
        )


class NetworkAdapter(_Adapter):
    figure_type = "network_topology"

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        nodes = _locate_table(results_dir, results_dir, "network_nodes.csv")
        if nodes is None:
            nodes = _locate_table(results_dir, results_dir, "network_layout.csv")
        edges = _locate_table(results_dir, results_dir, "network_edges.csv")
        node_rows = _read_rows(nodes)
        edge_rows = _read_rows(edges)
        files = [item for item in (_rel(results_dir, nodes), _rel(results_dir, edges)) if item]
        if not node_rows and not edge_rows:
            return make_figure_facts(
                figure_id=str(figure.get("figure_id") or ""),
                figure_type=self.figure_type,
                files=[],
                limitations=["未找到 network_nodes.csv 或 network_edges.csv，不写网络规模，也不补画网络图。"],
            )
        facts = []
        if node_rows:
            facts.append(make_fact("F001", "node_count", len(node_rows), _rel(results_dir, nodes), "measured"))
        if edge_rows:
            facts.append(make_fact("F002", "edge_count", len(edge_rows), _rel(results_dir, edges), "measured"))
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=self.figure_type,
            files=files,
            facts=facts,
            limitations=["网络的边只表示文件中的连接，不能写成因果关系。"],
        )


def _column(rows: list[dict[str, str]], names: tuple[str, ...]) -> str:
    if not rows:
        return ""
    lookup = {str(key).lower(): key for key in rows[0]}
    for name in names:
        if name in lookup:
            return str(lookup[name])
    return ""


def _permutation_count(path: Path | None) -> int | None:
    if path is None or not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("n_permutations="):
            raw = line.split("=", 1)[1].strip()
            return int(raw) if raw.isdigit() else None
    return None


def _summary_value(path: Path | None, key: str) -> str:
    if path is None or not path.is_file():
        return ""
    prefix = key + ":"
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith(prefix):
            return line.split(":", 1)[1].strip()
    return ""


def _cluster_setting(path: Path | None) -> Any:
    if path is None or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("cluster")
    except (OSError, ValueError):
        return None


_ADAPTERS: dict[str, _Adapter] = {
    "pca": PcaAdapter(),
    "plsda": PlsdaAdapter(),
    "vip_bar": VipAdapter(),
    "heatmap_vip": HeatmapAdapter(),
    "volcano": VolcanoAdapter(),
    "kegg_bubble": KeggAdapter("kegg_bubble"),
    "kegg_dotplot": KeggAdapter("kegg_dotplot"),
    "kegg_barplot": KeggAdapter("kegg_barplot"),
    "feature_group_plot": GroupPlotAdapter(),
    "roc_auc_hist": RocAdapter(),
    "network_topology": NetworkAdapter(),
}


def render_bullets(facts: dict[str, Any] | None) -> list[str]:
    """图下数据支撑只转写 FigureFacts，不再读结果表。"""
    if not facts:
        return []
    by_type = {item.get("fact_type"): item for item in facts.get("facts") or []}
    kind = str(facts.get("figure_type") or "")
    lines: list[str] = []
    sample = by_type.get("sample_count")
    if sample:
        lines.append(f"得分表含 **{sample['value']}** 个样本点。来源 `{sample.get('source') or ''}`。")
    groups = by_type.get("groups")
    if isinstance(groups, dict) and groups.get("value"):
        text = "、".join(f"{name}×{count}" for name, count in groups["value"].items())
        lines.append(f"分组样本数：{text}。")
    axes = by_type.get("axis_columns")
    if isinstance(axes, dict) and axes.get("value"):
        pair = axes["value"]
        lines.append(f"坐标轴使用 {pair[0]} 与 {pair[1]}（列存在于表中）。")
    variance = by_type.get("variance_explained") or by_type.get("component_coordinate_variance")
    if isinstance(variance, dict) and variance.get("value"):
        bits = []
        for name, share in variance["value"].items():
            try:
                bits.append(f"{name} {float(share) * 100:.1f}%")
            except (TypeError, ValueError):
                continue
        if bits:
            lines.append(f"`{Path(str(variance.get('source') or '')).name}` 前两个成分的解释比例：" + "，".join(bits) + "。")
    fit = by_type.get("model_fit")
    if isinstance(fit, dict) and fit.get("value"):
        value = fit["value"]
        lines.append(
            f"模型拟合来自 `{Path(str(fit.get('source') or '')).name}`："
            f"R2Y {value.get('R2Y') or '未记录'}，Q2 {value.get('Q2') or '未记录'}。"
            "这不是上面的成分坐标解释比例，也不是 PCA 的方差解释率。"
        )
    permutations = by_type.get("n_permutations")
    if permutations is not None and "value" in permutations:
        lines.append(f"置换次数 {permutations['value']}。")
    rows = by_type.get("row_count")
    if rows:
        lines.append(f"VIP 表共 {rows['value']} 行。来源 `{rows.get('source') or ''}`。")
    above = by_type.get("vip_gt_1_count")
    if above:
        lines.append(f"VIP>1 的特征 **{above['value']}** 个。")
    top = by_type.get("top_vip")
    if isinstance(top, dict) and top.get("value"):
        pairs = [f"{item.get('feature')}（VIP {float(item.get('vip')):.3f}）" for item in top["value"]]
        lines.append("VIP 最高若干特征：" + "、".join(pairs) + "。")
    shape = by_type.get("matrix_shape")
    if isinstance(shape, dict) and shape.get("value"):
        value = shape["value"]
        lines.append(f"热图矩阵规模约 **{value.get('rows')}** 行 × **{value.get('columns')}** 列。")
    transform = by_type.get("matrix_transform")
    if transform:
        lines.append(f"统计摘要记录的热图矩阵变换是 {transform.get('value')}。")
    cluster = by_type.get("cluster")
    if cluster and cluster.get("value"):
        lines.append(f"绘图配置中的聚类设置为 {cluster.get('value')}。")
    lines.extend(str(item) for item in facts.get("limitations") or [])
    if kind == "pca":
        lines.append("PCA 只描述样本在主成分上的分布，不证明生物标志物，也不等于已鉴定代谢物。")
    elif kind == "plsda":
        lines.append("PLS-DA 展示监督模型里的协方差结构，不是组间差异的显著性，也不能代替交叉验证或置换检验。")
    elif kind == "vip_bar":
        lines.append("VIP 表示变量对监督模型的贡献，不等于统计显著性，也不表示该行已经鉴定为代谢物。")
    elif kind == "heatmap_vip":
        lines.append("热图颜色是这些特征的相对水平。某一组在若干特征上均值最高，不等于该组整体丰度更高。没有统计检验时，不能把颜色写成显著。")
    elif kind == "volcano":
        sig = by_type.get("significant_count")
        if sig:
            lines.append(f"表中 Significant 为真的行有 **{sig['value']}** 个。")
        direction = by_type.get("log2fc_direction_counts")
        if isinstance(direction, dict) and direction.get("value"):
            value = direction["value"]
            lines.append(f"log2FC 为正的 {value.get('positive')} 行，为负的 {value.get('negative')} 行。")
        lines.append("log2FC 的正负不是统计显著性。没有显著性列时，不把效应量大写成显著。")
    elif kind in {"kegg_bubble", "kegg_dotplot", "kegg_barplot"}:
        count = by_type.get("pathway_count")
        if count:
            lines.append(f"KEGG 表共 {count['value']} 行。")
        below = by_type.get("pathway_p_lt_0.05")
        if isinstance(below, dict) and below.get("value"):
            value = below["value"]
            lines.append(f"`{value.get('column')}` < 0.05 的有 {value.get('count')} 行。这不是通路激活。")
        names = by_type.get("top_pathways")
        if isinstance(names, dict) and names.get("value"):
            lines.append("表内前几行：" + "、".join(names["value"]) + "。")
    elif kind == "feature_group_plot":
        shape = by_type.get("group_plot_shape")
        if isinstance(shape, dict) and shape.get("value"):
            value = shape["value"]
            lines.append(f"分组图数据 {value.get('rows')} 行、{value.get('columns')} 列。箱体是否重叠不能代替统计检验。")
    elif kind == "roc_auc_hist":
        summary = by_type.get("auc_summary")
        if isinstance(summary, dict) and summary.get("value"):
            value = summary["value"]
            lines.append(
                f"AUC 列 `{value.get('column')}` 有 {value.get('n')} 个数值，"
                f"最小 {value.get('min')}，最大 {value.get('max')}。"
            )
        count = by_type.get("row_count")
        if count and "auc_summary" not in by_type:
            lines.append(f"ROC 表共 {count['value']} 行。")
        lines.append("这些数值不能写成模型具有泛化能力。")
    elif kind == "network_topology":
        nodes = by_type.get("node_count")
        edges = by_type.get("edge_count")
        if nodes:
            lines.append(f"网络节点 {nodes['value']} 个。")
        if edges:
            lines.append(f"网络边 {edges['value']} 条。")
        lines.append("边只表示文件中的连接，不能写成因果关系。")
    return lines


def compact_figure_facts(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Short records for report and biological interpretation. Long id lists stay as counts."""
    compact = []
    for figure in records:
        facts = []
        for item in figure.get("facts") or []:
            value = item.get("value")
            if item.get("fact_type") in {"sample_ids", "feature_ids"} and isinstance(value, list):
                value = {"n": len(value)}
            facts.append({
                "fact_id": item.get("fact_id"),
                "fact_type": item.get("fact_type"),
                "value": value,
                "source": item.get("source"),
                "level": item.get("level"),
            })
        compact.append({
            "figure_id": figure.get("figure_id"),
            "figure_type": figure.get("figure_type"),
            "facts": facts,
            "limitations": figure.get("limitations") or [],
        })
    return compact


def extract_figure_facts(results_dir: str | Path, figure: dict[str, Any]) -> dict[str, Any] | None:
    plot_type = resolve_figure_plot_type(figure)
    if get_plot_spec(plot_type) is None and plot_type not in _ADAPTERS:
        return None
    adapter = _ADAPTERS.get(plot_type)
    if adapter is None:
        return make_figure_facts(
            figure_id=str(figure.get("figure_id") or ""),
            figure_type=plot_type,
            files=[],
            limitations=["当前阶段没有该图的适配器，不提取数值。"],
        )
    return adapter.extract_facts(Path(results_dir), figure)


def collect_figure_facts(
    results_dir: str | Path,
    figures: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []
    for figure in figures:
        item = extract_figure_facts(results_dir, figure)
        if item is not None:
            out.append(item)
    return out


def write_figure_facts(
    figures: list[dict[str, Any]],
    results_dir: str | Path,
    output_dir: str | Path,
) -> Path:
    path = Path(output_dir) / "figure_facts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = collect_figure_facts(results_dir, figures)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
