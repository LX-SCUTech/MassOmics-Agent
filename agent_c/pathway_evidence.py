"""M05 views of saved enrichment outputs. No enrichment fitting or B calls."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from agent_c.identification_evidence import choose_table, read_frame
from agent_c.plotting import plot_language as pl
from agent_c.plotting.rank_axis import apply_rank_axis
from src.tools.shared.pathway_resources.names import kegg_compound_names, kegg_pathway_names

KINDS = {
    "pathway_coverage": ("KEGG pathway coverage", "M05 · KEGG 通路覆盖", "各通路命中了多少个不同的候选化合物？"),
    "pathway_ora": ("KEGG ORA enrichment", "M05 · KEGG 富集气泡图", "已有 ORA 中通路的富集比例与显著性如何？"),
    "pathway_impact": ("Recorded pathway impact", "M05 · 通路拓扑分析", "已保存拓扑中心性与富集显著性如何结合？"),
    "pathway_da": (
        "Pathway differential abundance direction", "M05 · DA Score", "明确组对中通路成员丰度方向是否一致？"
    ),
    "pathway_gsea": ("Saved MSEA / GSEA enrichment", "M05 · MSEA/GSEA", "已保存的代谢物集合富集结果是什么？"),
    "pathway_association": (
        "Compound–pathway associations", "M05 · 代谢物–通路网络", "已有命中化合物与通路有哪些多对多归属？"
    ),
}
KEGG_TABLES = ("pathway_analysis_kegg_result.csv", "kegg_compound_enrich.csv", "pathway_ora.csv")
METABO = "enrichment_analysis_metaboanalyst_result.csv"
MAPPING = "pathway_mapping_audit.csv"
SOURCES = {
    "pathway_ora": (*KEGG_TABLES, METABO),
    "pathway_association": (MAPPING, *KEGG_TABLES),
    "pathway_coverage": (MAPPING, *KEGG_TABLES, METABO),
    "pathway_impact": ("pathway_analysis_reactome_result.csv", "pathway_topology_result.csv", "pathway_impact.csv", "pathway_topology_results.csv"),
    "pathway_da": ("pathway_da_scores.csv",),
    "pathway_gsea": ("enrichment_analysis_gsea_result.csv", "gsea_results.csv", "msea_results.csv"),
}


class NoPathwayData(ValueError):
    """Published results cannot support this particular plot."""


def pathway_name(identity, description):
    identity = str(identity).strip()
    name = "" if pd.isna(description) else str(description).strip()
    if name and name != identity:
        return name
    return kegg_pathway_names().get(identity.removeprefix("path:"), identity)


def _column(frame, *names, required=True):
    lookup = {str(c).casefold(): c for c in frame}
    key = next((lookup[n.casefold()] for n in names if n.casefold() in lookup), None)
    if key is None and required:
        raise ValueError("M05 结果缺少字段：" + " / ".join(names))
    return key


def _number(frame, *names):
    key = _column(frame, *names)
    values = pd.to_numeric(frame[key], errors="coerce")
    if not np.isfinite(values).all():
        raise ValueError(f"M05 字段 {key} 含缺失或非有限值，不能替换成零")
    return values


def _context(frame, config, notes, *, required=False):
    key = _column(frame, "comparison", required=False)
    if key:
        if frame[key].isna().any() or frame[key].astype(str).str.strip().eq("").any():
            raise ValueError("通路结果存在未记录的比较对象")
        frame = frame.copy()
        frame["comparison"] = frame[key].astype(str).str.strip()
        key = "comparison"
        values = frame[key].unique()
        chosen = config.get("comparison")
        if chosen:
            frame = frame[frame[key].astype(str).eq(str(chosen))].copy()
            if frame.empty:
                raise ValueError("请求的比较不在当前通路结果中")
        elif len(values) != 1:
            raise ValueError("通路结果包含多个比较，请在绘图配置 comparison 中明确选择")
        notes.append("比较对象：" + str(frame[key].iloc[0]) + "；方向沿用上游记录。")
    elif required:
        raise ValueError("DA Score 需要明确 comparison 及分子/参照方向，不能从多组 ANOVA 或 PCA 簇猜测")
    elif config.get("comparison"):
        raise ValueError("此通路表没有 comparison，不能指定比较对象")
    else:
        notes.append("上游未在此表记录比较标签；不推断两组方向，研究范围以该生产步骤为准。")
    return frame


def _identity(frame):
    key = _column(frame, "pathway_id", "ID", "pathway")
    frame = frame.copy()
    if frame[key].isna().any() or frame[key].astype(str).str.strip().eq("").any():
        raise ValueError("通路标识缺失")
    frame["pathway_id"] = frame[key].astype(str).str.strip()
    label = _column(frame, "pathway_name", "Description", "name", required=False)
    descriptions = frame[label] if label else frame.pathway_id
    frame["pathway_name"] = [pathway_name(i, d) for i, d in zip(frame.pathway_id, descriptions)]
    if frame.pathway_id.duplicated().any():
        raise ValueError("同一比较存在重复通路，请先核对来源；不能重复计数")
    return frame


def _probability(frame, *, raw=False):
    names = (("pvalue", "p_value", "pval", "p", "raw_p", "Raw p") if raw
             else ("padj", "p.adjust", "p_adjust", "FDR", "qvalue"))
    key = _column(frame, *names, required=raw)
    if key is None and not raw:
        key = _column(frame, "pvalue", "p_value", "pval", "p", "raw_p", "Raw p")
    values = pd.to_numeric(frame[key], errors="coerce")
    if not np.isfinite(values).all() or not values.between(0, 1).all():
        raise ValueError(f"{key} 必须为 0–1 内的有限概率")
    frame["probability"] = values
    frame["probability_source"] = key
    raw_names = {"pvalue", "p_value", "pval", "p", "raw_p", "raw p"}
    frame["probability_kind"] = {"padj": "adjusted P", "p.adjust": "adjusted P", "p_adjust": "adjusted P",
                                 "qvalue": "q-value"}.get(
        str(key).casefold(), "p" if str(key).casefold() in raw_names else "FDR")
    return frame


def _counts(frame, *columns):
    frame = _identity(frame)
    frame["count"] = _number(frame, *columns)
    if (frame["count"] < 0).any() or (frame["count"] % 1 != 0).any():
        raise ValueError("命中数必须为非负整数")
    return frame


def _ora(frame, *, require_ratio=True):
    frame = _probability(_counts(frame, "Count", "hit_count", "hits"))
    if "hits" in frame and "total" in frame and "Count" not in frame:
        size = _number(frame, "total")
        if (size % 1 != 0).any() or (size <= 0).any() or (size < frame["count"]).any():
            raise ValueError("通路总数必须为正整数，且不能小于命中数")
        frame["pathway_size"] = size
        frame["rich_factor"] = frame["count"] / size
        return frame
    query = _column(frame, "GeneRatio", required=False)
    if query and frame[query].notna().any():
        pair = frame[query].astype(str).str.extract(r"^\s*(\d+)\s*/\s*(\d+)\s*$").astype(float)
        if (not np.isfinite(pair).all().all() or (pair[0] != frame["count"]).any()
                or (pair[1] <= 0).any() or (pair[0] > pair[1]).any() or pair[1].nunique() != 1):
            raise ValueError("GeneRatio 的命中数或查询集分母不一致，请核对原始 ORA 结果")
        frame["query_size"] = pair[1].astype(int)
    rich = _column(frame, "RichFactor", "rich_factor", required=False)
    recorded = _number(frame, rich) if rich else None
    background = _column(frame, "BgRatio", required=False)
    if background:
        pair = frame[background].astype(str).str.extract(r"^\s*(\d+)\s*/\s*(\d+)\s*$").astype(float)
        if (not np.isfinite(pair).all().all() or (pair[0] <= 0).any() or (pair[0] > pair[1]).any()
                or (frame["count"] > pair[0]).any() or pair[1].nunique() != 1):
            raise ValueError("BgRatio 应为通路背景数/统一背景总数，且命中数不能超过通路背景数")
        frame["background_size"] = pair[1].astype(int)
        if "query_size" in frame and (frame.query_size > frame.background_size).any():
            raise ValueError("查询集分母超过 ORA 背景总数")
        frame["pathway_size"] = pair[0].astype(int)
        frame["rich_factor"] = frame["count"] / pair[0]
        if rich and not np.allclose(recorded, frame.rich_factor, rtol=1e-4, atol=5e-6):
            raise ValueError("RichFactor 与 Count / BgRatio 分子不一致，请核对背景和命中数")
    elif rich:
        frame["rich_factor"] = recorded
    elif require_ratio:
        raise ValueError("ORA 需要 RichFactor 或 BgRatio 的通路背景命中数；GeneRatio 不等于 Rich Factor")
    else:
        return frame
    if not frame.rich_factor.between(0, 1).all():
        raise ValueError("Rich Factor 必须为 0–1；不把 FoldEnrichment 当成 Rich Factor")
    return frame


def make_view(kind, paths, config, *, valid_zero_hits=False, impact_rows=None):
    names = SOURCES[kind]
    matches = [p for p in paths if p.name in names]
    if len({p.name for p in matches}) > 1:
        raise ValueError("有多个通路结果，请明确指定当前分析步骤和结果表")
    path = choose_table(matches, names)
    if path is None:
        raise ValueError("需要已保存的 " + " / ".join(names) + "；本补图入口不会重新执行 B")
    if impact_rows and (kind != "pathway_impact" or path.name != "pathway_analysis_reactome_result.csv"):
        raise ValueError("联合通路记录与所选主表不符")
    frame = pd.DataFrame(impact_rows) if impact_rows else read_frame(path)
    if frame.empty:
        if valid_zero_hits:
            raise NoPathwayData("B 已确认当前通路结果为零命中，无可绘制数据")
        raise ValueError("当前通路表为空，缺少有效零命中记录")
    # A filtered enrichment result can be empty while the mapping still has hits.
    if valid_zero_hits and path.name not in {MAPPING, "pathway_da_scores.csv"}:
        raise ValueError("通路表与 B 的零命中记录不符")
    notes = []
    sources = [path]
    frame = _context(frame, config, notes, required=kind == "pathway_da")
    if "species" in frame and frame.species.nunique(dropna=False) > 1:
        raise ValueError("通路表包含多个物种，请选择同一物种的结果")
    limit = int(config.get("top_n", 20))
    if not 1 <= limit <= 50:
        raise ValueError("通路图 top_n 须为 1–50")
    if kind == "pathway_coverage":
        audit = path.name == MAPPING
        columns = ("hits_unique_identities",) if audit else ("Count", "hit_count", "hits")
        frame = _counts(frame, *columns)
        frame = frame[frame["count"] > 0].copy()
        if frame.empty:
            raise NoPathwayData("当前记录中没有命中化合物的通路")
        frame["coverage_scope"] = "mapping" if audit else "reported"
        frame["covered"] = len(frame)
        frame = frame.sort_values(["count", "pathway_id"], ascending=[False, True]).head(limit)
        notes.append(("按映射表中的去重结构数统计。" if audit else "仅统计所选结果表列出的通路。")
                     + "通路间可共享化合物，命中数不能跨通路相加。")
        return frame, sources, notes
    if kind in {"pathway_ora", "pathway_association"}:
        if kind == "pathway_ora":
            frame = _ora(frame)
            frame["set_method"] = "MetaboAnalyst ORA" if path.name == METABO else "KEGG ORA"
        else:
            frame = _counts(frame, "Count", "hit_count", "hits", "query_hits")
            if path.name == MAPPING:
                notes.append("描述性映射，仅表示已记录的通路归属，不代表显著富集。")
            if _column(frame, "padj", "p.adjust", "p_adjust", "FDR", "qvalue", "pvalue", "p_value",
                       "pval", "p", "raw_p", "Raw p", required=False):
                frame = _probability(frame)
        if "probability_source" in frame:
            metric = frame.probability_source.iloc[0]
            frame = frame.sort_values(["probability", "pathway_id"], kind="stable")
        else:
            metric = "上游顺序"
        frame = frame.head(limit)
        if kind == "pathway_ora":
            notes.append(f"按 {metric} 升序展示。Rich Factor=命中化合物数/通路背景化合物数，"
                         f"颜色为 −log10({metric})，气泡面积与命中数成正比。未重新检验或校正。")
            if "query_size" in frame and "background_size" in frame:
                notes.append(f"GeneRatio 查询分母为 {frame.query_size.iloc[0]}，"
                             f"BgRatio 背景总数为 {frame.background_size.iloc[0]}。"
                             "通路间可能共享化合物，不能直接累加命中数。")
        if kind == "pathway_association":
            members = _column(frame, "geneID", "compound_ids", "hit_compounds")
            edges = []
            compound_names = kegg_compound_names()
            for _, row in frame.iterrows():
                ids = set(re.findall(r"(?<![A-Za-z0-9])C\d{5}(?![A-Za-z0-9])", str(row[members])))
                if len(ids) != int(row["count"]):
                    raise ValueError("ORA 命中数与可追溯 KEGG compound ID 数不一致，不能构造关联网络")
                edges.extend({"pathway_id": row.pathway_id, "pathway_name": row.pathway_name,
                              "compound_id": compound, "compound_name": compound_names.get(compound, [compound])[0],
                              **{key: row[key] for key in ("probability", "probability_source", "probability_kind")
                                 if key in row}} for compound in sorted(ids))
            if not edges:
                raise ValueError("没有已记录的化合物–通路连线")
            labels = {key: frame[key].iloc[0] for key in ("comparison", "species", "background")
                      if key in frame and frame[key].nunique(dropna=False) == 1}
            frame = pd.DataFrame(edges).assign(**labels)
            notes.append(f"按 {metric} 选取通路。从 {members} 核实 {frame.compound_id.nunique()} 个化合物、"
                         f"{frame.pathway_id.nunique()} 条通路和 {len(frame)} 条归属关系。颜色区分通路。"
                         "名称仅用于识别编号，连线不代表上调、通量或因果关系。")
            input_path = path.with_name("kegg_compound_enrich_input.csv")
            if path.name == "kegg_compound_enrich.csv" and input_path in paths:
                inputs = read_frame(input_path)
                if {"kegg_id", "cosine_score"}.issubset(inputs):
                    ids = inputs.kegg_id.astype(str).str.strip().str.removeprefix("cpd:")
                    scores = pd.to_numeric(inputs.cosine_score, errors="coerce")
                    recorded = set(ids[scores.between(0, 1)])
                    sources.append(input_path)
                    frame["cosine_recorded"] = frame.compound_id.isin(recorded)
                    missing = frame.loc[~frame.cosine_recorded, "compound_id"].nunique()
                    notes.append(f"按化合物 ID 核对同目录输入表，{missing} 个图中编号未查到有效余弦分数。"
                                 "有分数也不能据此确认结构或 MSI 等级。")
    elif kind == "pathway_impact":
        if path.name == "pathway_analysis_reactome_result.csv" and not impact_rows:
            raise NoPathwayData("没有与该 Reactome 富集结果同源且通路成员一致的拓扑结果")
        if impact_rows:
            notes.append("只展示同一物种、版本、比较、背景及成员均核实的 Reactome 通路。")
        if _column(frame, "pvalue", "p_value", "pval", "p", "raw_p", "Raw p", required=False) is None:
            raise NoPathwayData("所选拓扑结果没有原始 P 值，不能画影响程度与显著性的关系")
        frame = _probability(_identity(frame), raw=True)
        frame["impact"] = _number(frame, "impact", "pathway_impact")
        method = _column(frame, "topology_method", "centrality_method", "centrality_definition")
        if frame[method].isna().any() or frame[method].astype(str).str.strip().eq("").any():
            raise ValueError("拓扑方法未记录，不能用命中比例替代节点中心性")
        if frame[method].astype(str).str.strip().nunique() != 1:
            raise ValueError("存在多种拓扑方法，不可共用同一 Impact 横轴")
        if not frame.impact.between(0, 1).all():
            raise ValueError("Pathway Impact 必须为 0–1 的已保存归一化中心性指标")
        frame = frame.sort_values("probability", kind="stable").head(limit)
        notes.append("横轴采用已保存 Pathway Impact，纵轴为 −log10(p)。拓扑方法："
                     + ", ".join(sorted(frame[method].unique()))
                     + "。不把 ORA Rich Factor 或谱相似度替代 Impact。")
    elif kind == "pathway_da":
        comparison = str(frame.comparison.iloc[0])
        groups = re.split(r"\s*(?:/|_vs_|\s+vs\.?\s+|\s+versus\s+|对比|\s+对\s+)\s*", comparison, flags=re.I)
        if len(groups) == 1:
            groups = re.split(r"\s*对(?!照)\s*", comparison)
        if len(groups) != 2 or not all(groups) or groups[0].casefold() == groups[1].casefold():
            raise ValueError("DA comparison 须明确两个不同组及方向，例如 Treatment / Control")
        frame = _identity(frame)
        frame["n_up"] = _number(frame, "n_up")
        frame["n_down"] = _number(frame, "n_down")
        frame["n_total"] = _number(frame, "n_total")
        counts = frame[["n_up", "n_down", "n_total"]]
        if (counts < 0).any().any() or (counts % 1 != 0).any().any() or (frame.n_total <= 0).any() \
                or (frame.n_up + frame.n_down > frame.n_total).any():
            raise ValueError("DA 计数须为有效整数，分母>0，且上调数+下调数不能大于已记录总数")
        score = (frame.n_up - frame.n_down) / frame.n_total
        if "da_score" in frame and not np.allclose(_number(frame, "da_score"), score):
            raise ValueError("保存的 DA Score 与 (n_up−n_down)/n_total 不一致")
        frame["da_score"] = score
        frame = frame.assign(_abs=score.abs()).sort_values("_abs", ascending=False, kind="stable").head(limit)
        if {"n_conflict", "n_missing"}.issubset(frame):
            notes.append("分母为方向明确的实测去重结构总数，分子仅计入选结构。方向冲突和缺失均排除。")
        notes.append("DA=(n_up−n_down)/n_total，分母沿用上游记录；+1/−1 表示所统计成员丰度方向一致，"
                     "不足以证明通路激活、抑制或代谢通量改变。未开展新两两检验。")
    else:
        frame = _probability(_identity(frame))
        score = _column(frame, "NES", "ES", required=False)
        if score is None and path.name != "msea_results.csv":
            raise ValueError("GSEA 需要保存的 NES/ES，不能用 ORA p 值或 VIP 替代")
        frame["score"] = _number(frame, score) if score else -np.log10(frame.probability.clip(lower=1e-300))
        frame["score_kind"] = score or "-log10(" + frame.probability_kind.iloc[0] + ")"
        frame["set_method"] = "MSEA" if path.name == "msea_results.csv" else "GSEA"
        frame = frame.sort_values("probability", kind="stable").head(limit)
        notes.append("仅显示保存的 MSEA/GSEA 结果，不重拟合或置换，不以 ORA 冒充 GSEA。"
                     "是否为全量无阈值排名、基因集/代谢物集与比较方向需核对原生产步骤的分析审计。")
    if (frame.get("probability", pd.Series(dtype=float)) == 0).any():
        notes.append("保存概率中的 0 仅在对数显示时截至 1e−300；不解释成真实概率恰好为零。")
    return frame, sources, notes


def _network(fig, frame, fs, zh):
    import textwrap

    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as Curve

    pathways = frame.drop_duplicates("pathway_id").set_index("pathway_id")
    compounds = frame.drop_duplicates("compound_id").set_index("compound_id")
    # Keep disconnected pathways together instead of crossing unrelated bundles.
    membership = frame.groupby("pathway_id").compound_id.agg(set)
    remaining, sequence = list(pathways.index), []
    linked = set()
    while remaining:
        chosen = max(remaining, key=lambda p: len(membership[p] & linked))
        remaining.remove(chosen)
        sequence.append(chosen)
        linked.update(membership[chosen])
    pathways = pathways.loc[sequence]
    index = {key: i for i, key in enumerate(pathways.index)}
    # Order by the mean rank of the connected pathways to reduce edge crossings.
    order = frame.pathway_id.map(index).groupby(frame.compound_id).mean().sort_values(kind="stable").index
    palette = ["#087F80", "#D56B35", "#5765A8", "#A24E79", "#538344", "#897244", "#477FA3"]
    labels = [textwrap.fill(str(c), 32) for c in compounds.compound_name]
    names = [textwrap.fill(str(p), 33) for p in pathways.pathway_name]
    pitch = max(.40, (.18 * max(s.count("\n") + 1 for s in labels + names) + .20)) * fs / 10
    span = max(2.1, pitch * len(order), (pitch + .23) * len(pathways))
    if span > 64:
        raise ValueError("网络过密，无法在一页内清晰展示全部标签。请调低 top_n 后重新预览")
    fig.set_size_inches(10.8, span + 1.54)
    ax = fig.add_axes([.02, .27 / (span + 1.54), .96, span / (span + 1.54)])
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.axis("off")
    left, right = .325, .65
    def positions(n):
        return 1 - (np.arange(n) + .5) / n

    ys = dict(zip(order, positions(len(order))))
    targets = dict(zip(pathways.index, positions(len(pathways))))
    for x, text, align in [(left, ("KEGG 注释" if zh else "KEGG annotations") + f"  ({len(order)})", "right"),
                           (right, ("通路" if zh else "Pathways") + f"  ({len(pathways)})", "left")]:
        ax.text(x, 1 + .07 / span, text, ha=align, va="bottom", color="#485F72", fontsize=fs, weight="bold")
    for row in frame.itertuples():
        y, target = ys[row.compound_id], targets[row.pathway_id]
        color = palette[index[row.pathway_id] % len(palette)]
        path = Curve([(left, y), (.46, y), (.515, target), (right, target)],
                     [Curve.MOVETO, Curve.CURVE4, Curve.CURVE4, Curve.CURVE4])
        ax.add_patch(PathPatch(path, fill=False, color=color, lw=1.4 if len(frame) < 35 else .8, alpha=.66))
    for key, y in ys.items():
        label = str(compounds.loc[key, "compound_name"])
        marker = "  †" if "cosine_recorded" in compounds and not compounds.loc[key, "cosine_recorded"] else ""
        ax.scatter(left, y, s=49, c="#314B62", ec="white", zorder=3)
        ax.text(left - .014, y, textwrap.fill(label, 32) + marker, ha="right", va="center", fontsize=fs,
                color="#1D3345")
        if label != key:
            ax.text(left - .014, y - (.09 * (textwrap.fill(label, 32).count("\n") + 1)) / span,
                    key, va="top", ha="right", fontsize=fs - 1.5, color="#536A7A")
    if "cosine_recorded" in compounds and not compounds.cosine_recorded.all():
        fig.text(.033, .07 / fig.get_figheight(), "† 输入表中此编号无有效余弦分数" if zh else "†  No valid cosine score found for this ID in the saved input.",
                 fontsize=fs - 1, color="#536A7A")
    for i, (key, y) in enumerate(targets.items()):
        color = palette[i % len(palette)]
        ax.scatter(right, y, s=115, c=color, ec="white", zorder=3)
        ax.text(right + .017, y, names[i], va="center", fontsize=fs, weight="bold", color="#1D3345")
        count = int((frame.pathway_id == key).sum())
        detail = (f"{key}   ·   " if names[i] != key else "") + (f"命中 {count} 个" if zh else f"{count} hit" + ("s" if count != 1 else ""))
        ax.text(right + .017, y - .10 * (1 + names[i].count("\n")) / span, detail,
                va="top", color="#536A7A", fontsize=fs - 1)


def _impact(fig, frame, fs, zh):
    import textwrap

    # Number the plotted coordinates; exactly coincident pathways share a key.
    groups = list(frame.groupby(["impact", "probability"], sort=False))
    lines = []
    for i, (_, rows) in enumerate(groups, 1):
        names = " / ".join(rows.pathway_name.astype(str))
        lines.append(textwrap.fill(f"{i}.  {names}", 42, subsequent_indent="    "))
    height = max(4, sum(.12 + .18 * (1 + line.count("\n")) for line in lines) + 1.6)
    fig.set_size_inches(10.6, height)
    ax = fig.add_axes([.085, .65 / height, .45, 1 - 1.52 / height])
    y = -np.log10(frame.probability.clip(lower=1e-300))
    ax.scatter(frame.impact, y, s=100, c="#087F80", edgecolor="white", zorder=3)
    ax.set(xlabel="通路影响程度" if zh else "Pathway impact", ylabel="−log₁₀(p)", xlim=(-.05, 1.05))
    ax.set_ylim(-.04 * max(1, y.max()), max(1, y.max()) * 1.14)
    ax.spines[["right", "top"]].set_visible(False)
    ax.grid(color="#E3EBF0", lw=.7)
    method = _column(frame, "topology_method", "centrality_method", "centrality_definition")
    label = str(frame[method].iloc[0])
    if label == "directed_unweighted_shortest_path_betweenness_normalized_endpoints_excluded":
        label = "标准化有向介数中心性" if zh else "Normalized directed betweenness"
    ax.set_title(label, loc="left", fontsize=fs, color="#536A7A")
    cursor = height - .85
    grid_x = ax.transData.transform([(v, 0) for v in ax.get_xticks()])[:, 0] * 72 / fig.dpi
    grid_y = ax.transData.transform([(0, v) for v in ax.get_yticks()])[:, 1] * 72 / fig.dpi
    placed = []
    for i, ((x, p), _) in enumerate(groups, 1):
        value = -np.log10(max(p, 1e-300))
        anchor = ax.transData.transform((x, value)) * 72 / fig.dpi
        for radius in range(12, 140, 12):
            for angle in np.arange(8) * np.pi / 4 + np.pi / 4:
                offset = radius * np.array([np.cos(angle), np.sin(angle)])
                point = anchor + offset
                if (ax.bbox.contains(*(point * fig.dpi / 72))
                        and min(abs(grid_x - point[0])) > fs * .65
                        and min(abs(grid_y - point[1])) > fs * .65
                        and all(np.linalg.norm(point - other) > 15 for other in placed)):
                    break
            else:
                continue
            break
        else:
            raise ValueError("拓扑图编号空间不足，请减少展示通路数量")
        placed.append(point)
        ax.annotate(str(i), (x, value), xytext=offset, textcoords="offset points", ha="center", va="center",
                    fontsize=fs - 1, color="#173146", weight="bold",
                    arrowprops={"arrowstyle": "-", "color": "#7C92A2", "lw": .65, "shrinkB": 5})
        fig.text(.57, cursor / height, lines[i-1], va="top", fontsize=fs - .5, color="#1D3345")
        cursor -= .12 + .18 * (1 + lines[i-1].count("\n"))


def metric_label(metric, zh):
    return str(metric).replace("adjusted P", "校正 P") if zh else str(metric)


def _draw(fig, kind, frame, config, zh):
    import textwrap

    from matplotlib.colors import LinearSegmentedColormap, Normalize
    from matplotlib.ticker import MaxNLocator, PercentFormatter

    size = config.get("font_size", 9)
    fs = max(9, float(size.get("axis", 9) if isinstance(size, dict) else size) + 1)
    if kind == "pathway_coverage":
        _coverage(fig, frame, zh)
        return
    ink, muted = "#183347", "#50677A"
    teal, orange = "#087F80", "#C45329"
    cmap = LinearSegmentedColormap.from_list("enrichment", ["#7ACBC5", "#267C96", "#38386D"])
    if kind == "pathway_association":
        _network(fig, frame, fs, zh)
        return
    if kind == "pathway_impact":
        _impact(fig, frame, fs, zh)
        return

    ora = kind == "pathway_ora"
    da = kind == "pathway_da"
    labels = [textwrap.fill(str(name), 34) for name in frame.pathway_name]
    show_id = frame.pathway_name.ne(frame.pathway_id).any()
    pitch = max(.42, .18 * max(1 + s.count("\n") for s in labels) + (.24 if show_id else .09)) * fs / 10
    span = max(1.25, len(frame) * pitch)
    height = span + 2.10
    fig.set_size_inches(11, height)
    ax = fig.add_axes([.33, .82 / height, .418, span / height])
    y = np.arange(len(frame))
    ax.set_ylim(len(frame) - .5, -.5)
    ax.set_yticks([])
    ax.tick_params(axis="x", labelsize=fs - 1, colors=muted, length=3)
    ax.spines[:].set_visible(False)
    ax.grid(axis="x", color="#DAE5EB", lw=.7)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
    coords = ax.get_yaxis_transform()
    for i, label in enumerate(labels):
        if i % 2 == 0:
            ax.axhspan(i - .5, i + .5, xmin=-.74, xmax=1.54, color="#F1F6F8", lw=0, clip_on=False, zorder=-2)
        identifier = frame.pathway_id.iloc[i]
        extra = show_id and identifier != frame.pathway_name.iloc[i]
        dy = .08 * len(frame) / span if extra else 0
        ax.text(-.71, i - dy, label, va="center", fontsize=fs, transform=coords, color=ink)
        if extra:
            ax.text(-.71, i + dy * (1 + label.count("\n")), identifier, va="center", fontsize=fs - 1.6,
                    transform=coords, color=muted)

    def column(x, heading, values):
        ax.text(x, 1 + .07 / span, heading, ha="center", va="bottom", transform=ax.transAxes,
                fontsize=fs - 1, color=muted, weight="bold")
        for i, val in enumerate(values):
            ax.text(x, i, val, transform=coords, va="center", ha="center", fontsize=fs, color=ink)

    ax.text(-.71, 1 + .07 / span, "通路" if zh else "Pathway", va="bottom", transform=ax.transAxes,
            fontsize=fs - 1, color=muted, weight="bold")
    if da:
        ax.barh(y, frame.da_score, height=.43, color=np.where(frame.da_score >= 0, orange, teal))
        ax.axvline(0, color=ink, lw=.9)
        ax.set_xlim(-1.05, 1.05)
        ax.set_xlabel("DA 得分   (上调数 − 下调数) / 总数" if zh else "DA score   (up − down) / total", fontsize=fs, color=ink, labelpad=9)
        column(1.12, "DA", [f"{v:+.2f}" if v else "0" for v in frame.da_score])
        column(1.37, "上调 / 下调 / 总数" if zh else "Up / Down / Total", [f"{r.n_up:g} / {r.n_down:g} / {r.n_total:g}" for r in frame.itertuples()])
        return

    metric = metric_label(frame.probability_kind.iloc[0], zh)
    values = -np.log10(frame.probability.clip(lower=1e-300))
    norm = Normalize(vmin=0, vmax=max(float(values.max()), 1.0))
    score_only = not ora and str(frame.score_kind.iloc[0]).startswith("-log10")
    if ora:
        sizes = 235 * frame["count"] / max(1, frame["count"].max())
        ax.scatter(frame.rich_factor, y, c=values, s=sizes, cmap=cmap, norm=norm, ec="white", lw=.8, zorder=3, clip_on=False)
        ax.set_xlim(0, min(1, max(.01, frame.rich_factor.max() * 1.10)))
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 5, 10]))
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=1 if frame.rich_factor.max() < .05 else 0))
        ax.set_xlabel("富集比例（命中数 / 通路大小）" if zh else "Rich factor   (hits / pathway size)", fontsize=fs, color=ink)
        has_size = "pathway_size" in frame
        counts = [f"{int(n)} / {int(k)}" for n, k in zip(frame["count"], frame.pathway_size)] if has_size else [
            str(int(n)) for n in frame["count"]]
        column(1.11, ("命中数 / 总数" if has_size else "命中数") if zh else ("Hits / Size" if has_size else "Hits"), counts)
    else:
        ax.axvline(0, lw=.8, color=muted)
        ax.hlines(y, 0, frame.score, color="#90ABB6", lw=1.6)
        ax.scatter(frame.score, y, color=teal if score_only else cmap(norm(values)), s=95, zorder=3)
        ax.margins(x=.09)
        ax.set_xlabel(metric_label(frame.score_kind.iloc[0], zh), fontsize=fs, color=ink)
        if score_only:
            apply_rank_axis(ax, frame.score, config)
        else:
            axes = config.get("axes") or {}
            ax.set_xlim(left=axes.get("x_min"), right=axes.get("x_max"))
        column(1.11, "得分" if zh else "Score", [f"{v:.2f}" for v in frame.score])
    column(1.38, metric, [f"{p:.3g}" if p else "0*" for p in frame.probability])
    if not score_only:
        bar = fig.add_axes([.527, (height - .89) / height, .15, .085 / height])
        from matplotlib.colorbar import ColorbarBase
        colorbar = ColorbarBase(bar, norm=norm, cmap=cmap, orientation="horizontal", ticks=[])
        colorbar.outline.set_visible(False)
        ax.text(.45, 1 + .08 / span, "0", transform=ax.transAxes, ha="right", fontsize=fs - 1, color=muted)
        ax.text(.85, 1 + .08 / span, f"{norm.vmax:.2f}", transform=ax.transAxes, fontsize=fs - 1, color=muted)
        ax.text(0, 1 + .08 / span, f"−log₁₀({metric})", transform=ax.transAxes, fontsize=fs - 1, color=muted)
    if ora:
        ax.text(-.71, -.60 / span, "气泡面积与命中数成正比" if zh else "Bubble area ∝ hit count", transform=ax.transAxes, fontsize=fs - 1, color=muted)
    if (frame.probability == 0).any():
        ax.text(1.48, -.60 / span, "* 上游记录为零" if zh else "* Reported zero", transform=ax.transAxes, fontsize=fs - 1, color=muted, ha="right")



def _coverage(fig, rows, zh):
    import textwrap

    from matplotlib.ticker import MaxNLocator

    names = [textwrap.fill(r.pathway_id if r.pathway_name == r.pathway_id else
                           f"{r.pathway_name}  ·  {r.pathway_id}", 44) for r in rows.itertuples()]
    count = len(rows)
    height = 1.80 + max(1.0, count * max(0.45, 0.21 * max(s.count("\n")+1 for s in names)))
    fig.set_size_inches(10.2, height)
    ax = fig.add_axes([.422, .52/height, .535, (height-1.61)/height])
    ink = "#153447"
    y = np.arange(count)
    ax.set_yticks(y, names, fontsize=9)
    ax.set_ylim(count-.5, -.5)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, colors=ink, pad=8, labelsize=9)
    ax.grid(axis="x", color="#e1ebef", lw=.8)
    ax.set_axisbelow(True)
    ax.barh(y, rows["count"], height=.51, color="#267d83")
    ax.set_xlim(0, rows["count"].max()*1.12)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=6))
    for i, n in enumerate(rows["count"]):
        ax.annotate(str(n), (n, i), xytext=(6,0), textcoords="offset points",
                    va="center", color=ink, weight="bold", fontsize=9)
    caption = "去重候选结构数" if zh else "Distinct candidate structures"
    if rows.coverage_scope.iloc[0] == "reported":
        caption = "命中数" if zh else "Hit count"
    ax.set_title(caption, loc="left", fontsize=9, weight="bold", color=ink, pad=6)


def _heading(kind, frame, config, zh):
    title = KINDS[kind][1].split(" · ")[-1] if zh else KINDS[kind][0]
    details = []
    if "comparison" in frame:
        details.append(str(frame.comparison.iloc[0]))
    for key in ("species", "background"):
        if key in frame and frame[key].notna().all() and frame[key].nunique() == 1:
            value = str(frame[key].iloc[0])
            if key == "background":
                value = ("背景 " if zh else "Background ") + value
            details.append(value)
    if kind == "pathway_coverage":
        scope = frame.coverage_scope.iloc[0] == "mapping"
        details.append(("映射记录" if zh else "Mapping audit") if scope else
                       ("仅结果表内" if zh else "Reported pathways only"))
        covered = frame.covered.iloc[0]
        details.append(f"展示 {len(frame)}/{covered} 条命中通路，通路间可重复" if zh else
                       f"{len(frame)} of {covered} hit pathways shown, counts may overlap")
    elif kind == "pathway_association":
        shared = int((frame.groupby("compound_id").pathway_id.nunique() > 1).sum())
        details.append(f"{len(frame)} 条关联，{shared} 个跨通路化合物" if zh else
                       f"{len(frame)} links, {shared} compounds shared across pathways shown")
    elif kind == "pathway_ora":
        if frame.set_method.iloc[0] == "MetaboAnalyst ORA":
            title = "MetaboAnalyst ORA"
        if "query_size" in frame and "background_size" in frame:
            q, b = frame.query_size.iloc[0], frame.background_size.iloc[0]
            details.append(f"查询集 {q}，背景 {b}" if zh else f"Query {q}, background {b}")
        metric = metric_label(frame.probability_kind.iloc[0], zh)
        details.append(f"展示 {len(frame)} 条通路，按 {metric} 排序" if zh else
                       f"{len(frame)} pathways shown, ranked by {metric}")
    elif kind == "pathway_gsea":
        title = f"{frame.set_method.iloc[0]} · {metric_label(frame.score_kind.iloc[0], zh)}"
    return config.get("title") or title, "  ·  ".join(details)


def draw(fig, kind, frame, config):
    import matplotlib as mpl
    from agent_c.plotting.plot_fonts import configure_matplotlib_cjk

    if frame.empty:
        raise ValueError("缺少可绘制的通路记录")
    zh = pl.language_of(config) == "zh"
    title, detail = _heading(kind, frame, config, zh)
    with mpl.rc_context():
        fonts = ["DejaVu Sans"]
        if zh or pl.has_cjk(title + detail) or any(pl.has_cjk(v) for v in frame.pathway_name):
            fonts.append(configure_matplotlib_cjk())
        mpl.rcParams["font.family"] = fonts
        _draw(fig, kind, frame, config, zh)
        height = fig.get_figheight()
        fig.text(.033, 1 - .14 / height, title, fontsize=config.get("title_size", 14), weight="bold",
                 va="top", color="#183347")
        if detail:
            fig.text(.033, 1 - .44 / height, detail, fontsize=10, va="top", color="#50677A")


def render(job, inputs, facts, output):
    """Render one explicitly selected artifact through the standard Agent C exporter."""
    from pathlib import Path

    from matplotlib.figure import Figure

    from agent_c.plotting.paper_plot_helpers import save_figure_png_svg
    from src.table_contracts import table_sha256

    kind = job["kind"]
    item = inputs[0]
    source = Path(item["path"])
    if source.name not in SOURCES[kind]:
        raise ValueError("所选数据表与通路图类型不匹配")
    for entry in inputs:
        path = Path(entry["path"])
        if path.name != entry["name"] or (entry.get("sha256") and table_sha256(path) != entry["sha256"]):
            raise ValueError("通路表在 B 交接后已变化")
    call = next((c for c in facts["calls"] if c["id"] == item["owner"]), None)
    if not call:
        raise ValueError("通路表缺少原始执行记录")
    record = next((r for r in facts["pathways"] if r["owner"] == item["owner"]), None)
    paired = None
    if source.name == MAPPING:
        if not record or item["id"] != record.get("mapping_table") or call.get("selection", {}).get("database") != "kegg":
            raise ValueError("覆盖图需要同一次 KEGG 分析登记的映射表")
    elif kind == "pathway_da" and record:
        if item["id"] != record.get("da_table", record["sources"][0]):
            raise ValueError("DA 表与当前通路分析记录不一致")
    elif source.name in {*KEGG_TABLES, METABO, "enrichment_analysis_gsea_result.csv"} and not record:
        raise ValueError("缺少当前分析的富集结果记录")
    elif record and item["id"] != record["sources"][0]:
        raise ValueError("所选通路表与已核实的 B 结果表不一致")
    if kind == "pathway_impact" and record:
        paired = record.get("impact_rows")
    expected = [item["id"]]
    if paired:
        expected.extend([record["mapping_table"], *[r["topology_table"] for r in paired]])
    if [entry["id"] for entry in inputs] != expected:
        raise ValueError("通路图来源与已核实的结果不符")
    zero = bool(record and record["valid_zero_hits"])
    frame, _, notes = make_view(kind, [source], job, valid_zero_hits=zero, impact_rows=paired)
    fig = Figure()
    draw(fig, kind, frame, job)
    save_figure_png_svg(fig, output, dpi=240, bbox_inches="tight")
    # Record the displayed values only. Other producer columns may be empty or contain long lists.
    fields = ("topology_table", "release", "n_conflict", "n_missing", "pathway_id", "pathway_name", "comparison", "species", "background", "count", "pathway_size",
              "query_size", "background_size", "coverage_scope", "covered", "probability", "probability_source",
              "probability_kind", "rich_factor", "set_method", "score_kind", "score", "n_up", "n_down", "n_total",
              "da_score", "impact", "centrality_definition", "topology_method", "centrality_method",
              "compound_id", "compound_name", "cosine_recorded")
    shown = frame[[key for key in fields if key in frame]].astype(object)
    return kind, {"table": item["id"], "pathways_shown": frame.pathway_id.nunique(),
                  "notes": notes, "rows": shown.where(shown.notna(), None).to_dict("records")}
