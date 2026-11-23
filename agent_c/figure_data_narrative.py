"""从 B 侧 CSV 生成图下「数据支撑句」（Package E）。"""
from __future__ import annotations

import json
from functools import partial
from pathlib import Path
from typing import Any, Callable

from agent_c.plotting.plot_edit_registry import (
    get_plot_spec,
    plot_type_from_stem,
    resolve_plot_data_file,
)

_PLOT_TYPE_ALIASES = {
    "kegg_bar": "kegg_barplot",
}


def _t(zh: bool, zh_text: str, en_text: str) -> str:
    """Stable bilingual template; the report language is resolved once upstream."""
    return zh_text if zh else en_text


def normalize_plot_type(plot_type: str) -> str:
    pt = str(plot_type or "").strip()
    return _PLOT_TYPE_ALIASES.get(pt, pt)


def resolve_figure_plot_type(fig: dict[str, Any]) -> str:
    """从 figure 字段或 PNG 文件名推断 plot_type。"""
    pt = normalize_plot_type(str(fig.get("plot_type") or ""))
    if pt:
        return pt
    png = fig.get("png")
    if not png:
        return ""
    stem = Path(str(png)).stem
    for part in stem.replace("-", "_").split("__"):
        hit = plot_type_from_stem(part)
        if hit:
            return hit
    return plot_type_from_stem(stem) or ""


def find_plot_data_file(results_root: Path, filename: str) -> Path | None:
    """在结果目录（含一级子目录）中定位 CSV。"""
    root = Path(results_root)
    if not root.is_dir():
        return None
    direct = resolve_plot_data_file(root, filename)
    if direct:
        return direct
    try:
        for sub in sorted(root.iterdir()):
            if not sub.is_dir() or sub.name.startswith("."):
                continue
            hit = resolve_plot_data_file(sub, filename)
            if hit:
                return hit
    except OSError:
        pass
    return None


def plot_data_files_available(results_root: Path, plot_type: str) -> bool:
    """结果目录中是否具备该图型所需的全部 CSV（含一级子目录）。"""
    pt = normalize_plot_type(plot_type)
    spec = get_plot_spec(pt)
    if not spec or not spec.data_files:
        return False
    root = Path(results_root)
    return all(find_plot_data_file(root, name) is not None for name in spec.data_files)


def resolve_figure_data_dir(
    fig: dict[str, Any],
    *,
    results_dir: str | Path,
    plot_type: str = "",
) -> Path:
    """解析用于读 CSV 的目录（优先 figure.data_dir，再按 spec 搜 results）。"""
    root = Path(results_dir)
    data_dir = fig.get("data_dir")
    if data_dir:
        p = Path(str(data_dir))
        if p.is_dir():
            return p
    pt = normalize_plot_type(plot_type or resolve_figure_plot_type(fig))
    spec = get_plot_spec(pt) if pt else None
    if spec and spec.data_files:
        hit = find_plot_data_file(root, spec.data_files[0])
        if hit:
            return hit.parent
    return root


def enrich_figures_data_narrative(
    figures: list[dict[str, Any]],
    *,
    results_dir: str | Path,
    metadata_csv: str | Path | None = None,
    zh: bool = True,
) -> None:
    """就地写入 figure['data_narrative']，并回填缺失的 plot_type。"""
    root = Path(results_dir)
    for fig in figures:
        if fig.get("status") not in {"rendered", "copied_existing", "missing_data", "incomplete"}:
            continue
        pt = resolve_figure_plot_type(fig)
        if pt and not fig.get("plot_type"):
            fig["plot_type"] = pt
        if fig.get("status") in {"missing_data", "incomplete"} and not fig.get("data_dir"):
            fig["data_narrative"] = {
                "plot_type": pt, "sentences": ["未绑定唯一数据来源，无法给出本图数据事实。"],
                "bullets": ["未绑定唯一数据来源，无法给出本图数据事实。"], "stats": {},
            }
            continue
        if fig.get("status") in {"missing_data", "incomplete"} and not fig.get("data_dir"):
            message = _t(
                zh,
                "未绑定唯一数据来源，无法给出本图数据事实。",
                "No single bound data source; this figure's data facts cannot be stated.",
            )
            fig["data_narrative"] = {
                "plot_type": pt, "sentences": [message],
                "bullets": [message], "stats": {},
                "template_language": "zh" if zh else "en",
            }
            continue
        data_dir = resolve_figure_data_dir(fig, results_dir=root, plot_type=pt)
        adapter_view = (fig.get("adapter_audit") or {}).get("view_dir")
        if (pt == "heatmap_vip" and fig.get("render_plot_type") == "annotated_heatmap"
                and adapter_view):
            # The display adapter may select the complete joint/VIP set rather than the
            # producer's historical top-50 table. Describe the exact consumed view.
            fig["data_narrative"] = build_figure_data_narrative(
                "annotated_heatmap", Path(adapter_view), metadata_csv=metadata_csv,
                results_root=root)
            fig["data_narrative"]["plot_type"] = pt
            continue
        adapter_view = (fig.get("adapter_audit") or {}).get("view_dir")
        if (pt == "heatmap_vip" and fig.get("render_plot_type") == "annotated_heatmap"
                and adapter_view):
            # The display adapter may select the complete joint/VIP set rather than the
            # producer's historical top-50 table. Describe the exact consumed view.
            fig["data_narrative"] = build_figure_data_narrative(
                "annotated_heatmap", Path(adapter_view), metadata_csv=metadata_csv,
                results_root=root, zh=zh)
            fig["data_narrative"]["plot_type"] = pt
            continue
        source_file = (fig.get("plot_config_hint") or {}).get("source_file")
        if pt == "heatmap_vip" and source_file == "heatmap_differential_matrix.csv":
            from agent_c.plotting.volcano_data import load_heatmap_frame

            frame = load_heatmap_frame(data_dir, {"source_file": source_file})
            count, samples = frame.shape
            bullets = [
                _t(zh,
                   f"联合筛选后的差异矩阵包含 **{count}** 个特征、**{samples}** 个生物样本。",
                   f"The joint-selection differential matrix contains **{count}** features and "
                   f"**{samples}** biological samples.")
            ]
            if count == 0:
                bullets.append(_t(
                    zh,
                    "当前统计显著性与 VIP 联合阈值下无特征入选，因此展示零命中说明。",
                    "No feature passed the joint significance/VIP thresholds, so the zero-hit "
                    "statement is shown instead of a heatmap."))
            else:
                bullets.append(_t(
                    zh,
                    f"热图显示入选特征的 {frame.attrs.get('value_label', '未声明尺度')} 强度。",
                    f"The heatmap shows the {frame.attrs.get('value_label', 'undeclared')} intensity "
                    f"of the selected features."))
            fig["data_narrative"] = {
                "plot_type": pt, "sentences": list(bullets), "bullets": bullets,
                "stats": {"selection": "joint", "n_selected": count, "n_samples": samples,
                          "source_file": source_file},
                "template_language": "zh" if zh else "en",
            }
            continue
        fig["data_narrative"] = build_figure_data_narrative(
            pt,
            data_dir,
            metadata_csv=metadata_csv,
            results_root=root,
            zh=zh,
        )
        if pt == "volcano":
            from agent_c.report_execution_facts import figure_execution_facts, axis_sentence

            actual = figure_execution_facts(fig)
            fig["data_narrative"]["stats"]["axes"] = actual.get("axes") or {}
            fig["data_narrative"]["bullets"].append(axis_sentence(actual))
            fig["data_narrative"]["sentences"] = list(fig["data_narrative"]["bullets"])
        if pt == "volcano":
            from agent_c.report_execution_facts import figure_execution_facts, axis_sentence

            actual = figure_execution_facts(fig)
            fig["data_narrative"]["stats"]["axes"] = actual.get("axes") or {}
            fig["data_narrative"]["bullets"].append(axis_sentence(actual, zh=zh))
            fig["data_narrative"]["sentences"] = list(fig["data_narrative"]["bullets"])



def build_figure_data_narrative(
    plot_type: str,
    data_dir: str | Path,
    *,
    metadata_csv: str | Path | None = None,
    results_root: str | Path | None = None,
    zh: bool = True,
) -> dict[str, Any]:
    """按 plot_type 读取结果 CSV，产出可写入报告的结构化数据解读（不臆造）。"""
    pt = normalize_plot_type(plot_type)
    root = Path(data_dir)
    search_root = Path(results_root) if results_root else root
    spec = get_plot_spec(pt) if pt else None
    out: dict[str, Any] = {
        "plot_type": pt or plot_type,
        "sentences": [],
        "bullets": [],
        "stats": {},
        "template_language": "zh" if zh else "en",
    }
    if not pt or not spec:
        if pt:
            out["bullets"].append(_t(
                zh,
                f"（plot_type `{pt}` 暂无专用数据支撑模板）",
                f"(no dedicated data-support template for plot_type `{pt}` yet)"))
            out["language_gaps"] = [pt]
        return out
    if not root.is_dir() and search_root.is_dir():
        root = resolve_figure_data_dir({"plot_type": pt}, results_dir=search_root, plot_type=pt)

    try:
        import pandas as pd
    except ImportError:
        out["bullets"].append(_t(
            zh, "（未安装 pandas，无法读取 CSV 统计）", "(pandas is unavailable; CSV statistics were not read)"))
        return out

    handler = _NARRATIVE_HANDLERS.get(pt, _narrative_generic)
    try:
        import inspect

        kwargs: dict[str, Any] = {"search_root": search_root, "zh": zh}
        if "metadata_csv" in inspect.signature(handler).parameters:
            kwargs["metadata_csv"] = metadata_csv
        handler(root, spec, out, pd, **kwargs)
    except Exception as exc:
        out["bullets"].append(_t(zh, f"读取数据时出错：{exc}", f"Reading the source table failed: {exc}"))

    if out["bullets"] and not out["sentences"]:
        out["sentences"] = list(out["bullets"])
    return out


def format_data_narrative_markdown(narr: dict[str, Any] | None, *, zh: bool = True) -> str:
    if not narr:
        return ""
    bullets = narr.get("bullets") or narr.get("sentences") or []
    if not bullets:
        return ""
    head = "#### 数据支撑\n\n" if zh else "#### Data support\n\n"
    return head + "\n".join(f"- {b}" for b in bullets if str(b).strip()) + "\n"


def _read_csv(root: Path, spec, pd, filename: str | None = None, *, search_root: Path | None = None):
    name = filename or (spec.data_files[0] if spec.data_files else "")
    if not name:
        return None, None
    path = resolve_plot_data_file(root, name)
    if not path and search_root:
        found = find_plot_data_file(search_root, name)
        if found:
            path = found
    if not path or not path.is_file():
        return None, name
    return pd.read_csv(path), path.name


def _pick_col(df, candidates: tuple[str, ...]) -> str | None:
    lower = {str(c).lower(): c for c in df.columns}
    for cand in candidates:
        if cand.lower() in lower:
            return str(lower[cand.lower()])
    return None


def _count_groups(df, col: str, zh: bool = True) -> str | None:
    vc = df[col].astype(str).value_counts()
    separator = "、" if zh else ", "
    return separator.join(f"{k}×{int(v)}" for k, v in vc.items())


def _read_metadata_groups(metadata_csv: str | Path | None, pd, zh: bool = True) -> str | None:
    if not metadata_csv:
        return None
    path = Path(metadata_csv)
    if not path.is_file():
        return None
    try:
        mdf = pd.read_csv(path)
    except Exception:
        return None
    gcol = _pick_col(mdf, ("Group", "group", "class", "Condition"))
    if not gcol:
        return None
    vc = mdf[gcol].astype(str).value_counts()
    separator = "、" if zh else ", "
    return separator.join(f"{k}×{int(v)}" for k, v in vc.items())


def _narrative_scores(
    root: Path,
    spec,
    out: dict,
    pd,
    *,
    label: str,
    search_root: Path | None = None,
    metadata_csv: str | Path | None = None,
    zh: bool = True,
) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        out["bullets"].append(_t(
            zh,
            f"未找到 `{spec.data_files[0]}`，无法描述样本分布。",
            f"`{spec.data_files[0]}` was not found; the sample distribution cannot be described."))
        meta_groups = _read_metadata_groups(metadata_csv, pd, zh=zh)
        if meta_groups:
            out["bullets"].append(_t(zh, f"metadata 分组：{meta_groups}。", f"Metadata groups: {meta_groups}."))
        return
    out["stats"]["n_samples"] = len(df)
    out["bullets"].append(_t(
        zh,
        f"{label} 得分分析包含 **{len(df)}** 个样本。",
        f"The {label} score table contains **{len(df)}** sample points."))
    gcol = _pick_col(df, ("OriginalGroup", "Group", "group", "class") if label == "PCA"
                     else ("Group", "group", "class"))
    if not gcol and metadata_csv:
        sample_col = _pick_col(df, ("Sample", "sample", "SampleID", "sample_id", "Unnamed: 0"))
        if sample_col:
            from agent_c.plotting.metadata_csv import resolve_color_labels

            groups, _, _ = resolve_color_labels(
                df[sample_col].astype(str).tolist(), metadata_csv, color_by="Group")
            df = df.assign(Group=groups)
            gcol = "Group"
    if gcol:
        out["stats"]["groups"] = {str(k): int(v) for k, v in df[gcol].astype(str).value_counts().items()}
        out["bullets"].append(_t(
            zh,
            f"分组样本数：{_count_groups(df, gcol, zh=zh)}。",
            f"Samples per group: {_count_groups(df, gcol, zh=zh)}."))
    pc_cols = [c for c in df.columns if str(c).upper().startswith("PC") and str(c)[2:3].isdigit()]
    comp_cols = [c for c in df.columns if str(c).startswith("Comp") or str(c).startswith("comp")]
    axis_cols = [c for c in ("t1", "to1") if c in df] if label == "OPLS-DA" else (pc_cols or comp_cols)
    if len(axis_cols) >= 2:
        out["bullets"].append(_t(
            zh,
            f"坐标轴使用 {axis_cols[0]} 与 {axis_cols[1]}（列存在于表中）。",
            f"The plotted axes are {axis_cols[0]} and {axis_cols[1]}, both present in the table."))
        out["stats"]["axis_columns"] = axis_cols[:4]
        if label == "OPLS-DA":
            out["bullets"].append(_t(
                zh,
                "t1 为真实预测得分，to1 为真实正交得分；不是两个 PLS 预测成分。",
                "t1 is the predictive score and to1 the orthogonal score, not two PLS predictive components.",
            ))
        if label == "PCA":
            variance_path = root / "pca_explained_variance.csv"
            if variance_path.is_file():
                variance = pd.read_csv(variance_path)
                component = _pick_col(variance, ("component", "Component", "PC"))
                ratio = _pick_col(variance, ("explained_variance", "explained_variance_ratio", "variance_ratio"))
                if component and ratio:
                    values = {str(row[component]): float(row[ratio]) for _, row in variance.iterrows()
                              if pd.notna(row[ratio])}
                    out["stats"]["explained_variance"] = values
                    first = [values.get(str(c)) for c in axis_cols[:2]]
                    if all(v is not None and 0 <= v <= 1 for v in first):
                        total = sum(first) * 100
                        out["bullets"].append(_t(
                            zh, f"所示前两个主成分合计解释 {total:.1f}% 的变异。",
                            f"The two displayed components explain {total:.1f}% of variance."
                        ))
            if gcol and df[gcol].nunique() > 1:
                scores = df[axis_cols[:2]].apply(pd.to_numeric, errors="coerce")
                if not scores.isna().any().any():
                    centers = scores.groupby(df[gcol].astype(str)).mean()
                    pairs = [(float(((centers.loc[a] - centers.loc[b]) ** 2).sum()) ** 0.5, a, b)
                             for i, a in enumerate(centers.index) for b in centers.index[i + 1:]]
                    distance, a, b = min(pairs)
                    out["stats"]["closest_displayed_centroids"] = {
                        "groups": [a, b], "distance": distance, "axes": axis_cols[:2],
                        "scope": "descriptive displayed PCA plane"
                    }
                    out["bullets"].append(_t(
                        zh, f"在所示 PCA 平面中，{a} 与 {b} 的组质心距离最小（{distance:.3g}，描述性距离）。",
                        f"In the displayed PCA plane, {a} and {b} have the closest group centroids "
                        f"(distance {distance:.3g}; descriptive)."
                    ))
        if label == "OPLS-DA":
            out["bullets"].append(_t(
                zh,
                "t1 为真实预测得分，to1 为真实正交得分；不是两个 PLS 预测成分。",
                "t1 is the actual predictive score and to1 the actual orthogonal score; "
                "these are not two PLS predictive components."))


def _narrative_volcano(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                       zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        out["bullets"].append(_t(
            zh, f"未找到 `{spec.data_files[0]}`。", f"`{spec.data_files[0]}` was not found."))
        return
    n = len(df)
    out["stats"]["n_features"] = n
    out["bullets"].append(_t(
        zh,
        f"火山图数据 `{fname}` 共 **{n}** 个特征。",
        f"The volcano source table contains **{n}** features."))
    if "Significant" in df.columns:
        sig = int(df["Significant"].fillna(False).astype(bool).sum())
        out["stats"]["n_significant"] = sig
        out["bullets"].append(_t(
            zh,
            f"其中 Significant=True **{sig}** 个。",
            f"Of these, **{sig}** are flagged as significant by the producer."))
    for col, thr, label in (("p_value", 0.05, "p<0.05"), ("adj_p_value", 0.05, "FDR<0.05")):
        if col in df.columns:
            cnt = int((pd.to_numeric(df[col], errors="coerce") < thr).sum())
            out["stats"][f"n_{col}_lt_{thr}"] = cnt
            out["bullets"].append(_t(
                zh,
                f"{label} 约 **{cnt}** 个（按 `{col}` 列计数）。",
                f"About **{cnt}** features meet {label}, counted from the `{col}` column."))
    from agent_c.report_execution_facts import figure_execution_facts, execution_sentence, direction_sentence

    execution = figure_execution_facts({"data_dir": str(root), "plot_type": "volcano"})
    receipt = execution_sentence(execution, zh=zh)
    if receipt:
        out["bullets"].append(receipt)
        out["stats"]["differential_statistics"] = execution["statistics"]
    out["stats"]["direction_scopes"] = execution.get("direction_scopes") or {}
    directions = direction_sentence(execution, zh=zh)
    if directions:
        out["bullets"].append(directions)


def _narrative_vip(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                   zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"VIP 重要性分析覆盖 {len(df)} 个特征。", f"The VIP source table has {len(df)} rows."))
    vcol = _pick_col(df, ("VIP", "vip"))
    if vcol:
        high = df[pd.to_numeric(df[vcol], errors="coerce") > 1]
        out["stats"]["n_vip_gt1"] = len(high)
        method_path = root / "method_audit.json"
        selected_path = root / "vip_selected_features.csv"
        if method_path.is_file() and selected_path.is_file():
            method_audit = json.loads(method_path.read_text(encoding="utf-8"))
            rule = method_audit.get("differential_statistics") or {}
            threshold, operator = rule.get("vip_threshold"), rule.get("vip_operator")
            selected_count = len(pd.read_csv(selected_path))
            out["stats"].update(n_vip_selected=selected_count, vip_threshold=threshold, vip_operator=operator)
            out["bullets"].append(_t(zh,
                f"实际 VIP 筛选条件为 {operator} {threshold}，保存的入选集合包含 **{selected_count}** 个特征。",
                f"The actual VIP gate is {operator} {threshold}; the saved selection contains **{selected_count}** features."))
        else:
            out["bullets"].append(_t(zh, f"VIP>1 的描述性计数为 **{len(high)}**，不替代实际筛选集合。",
                f"The descriptive count for VIP > 1 is **{len(high)}**; it does not replace the actual selection."))
        name_col = _pick_col(df, ("Feature", "feature", "name", "metabolite", "compound"))
        if name_col and len(high):
            top = high.sort_values(vcol, ascending=False).head(5)
            names = [str(x) for x in top[name_col].tolist()]
            out["stats"]["top_vip_names"] = names
            out["bullets"].append(_t(
                zh, "VIP 最高若干特征：" + "、".join(names[:5]) + "。",
                "Highest-VIP features: " + ", ".join(names[:5]) + "."))


def _narrative_kegg(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                    zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh,
        f"KEGG 富集表 `{fname}` 共 {len(df)} 条通路/条目。",
        f"The KEGG enrichment table has {len(df)} pathways/entries."))
    pcol = _pick_col(df, ("p_value", "pvalue", "PValue", "padj", "fdr", "adj_p_value"))
    if pcol:
        sig = int((pd.to_numeric(df[pcol], errors="coerce") < 0.05).sum())
        out["bullets"].append(_t(
            zh, f"{pcol}<0.05 约 **{sig}** 条。",
            f"About **{sig}** entries have {pcol} < 0.05."))
    name_col = _pick_col(df, ("pathway", "Pathway", "Description", "term", "ID"))
    if name_col and len(df):
        top = df.head(3)[name_col].astype(str).tolist()
        out["bullets"].append(_t(
            zh, "表内前列条目示例：" + "；".join(top) + "。",
            "First rows in the table: " + "; ".join(top) + "."))


def _narrative_heatmap(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                       zh: bool = True) -> None:
    if read_scientific_data_audit(root).get("selection"):
        _narrative_scientific_selection(root, spec, out, pd, search_root=search_root, zh=zh)
        return
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh,
        f"热图矩阵 `{fname}` 规模约 **{len(df)}** 行 × **{len(df.columns)}** 列。",
        f"The heatmap matrix has about **{len(df)}** rows × **{len(df.columns)}** columns."))


def _narrative_network(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                       zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"网络布局表 `{fname}` 共 **{len(df)}** 个节点。",
        f"The network layout table has **{len(df)}** nodes."))
    fam_col = _pick_col(df, ("Family", "family", "molecular_family"))
    if fam_col:
        out["bullets"].append(_t(
            zh, f"节点 `{fam_col}` 类别 **{df[fam_col].nunique()}** 种。",
            f"Nodes fall into **{df[fam_col].nunique()}** `{fam_col}` classes."))
    edges = resolve_plot_data_file(root, "network_edges.csv") or (
        find_plot_data_file(search_root, "network_edges.csv") if search_root else None
    )
    if edges and edges.is_file():
        edf = pd.read_csv(edges)
        out["bullets"].append(_t(
            zh, f"边表 `network_edges.csv` 共 **{len(edf)}** 条边。",
            f"The edge table has **{len(edf)}** edges."))


def _narrative_network_nodes(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                             zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"网络节点表 `{fname}` 共 **{len(df)}** 个节点。",
        f"The network node table has **{len(df)}** nodes."))
    fam_col = _pick_col(df, ("Family", "family", "molecular_family"))
    if fam_col:
        vc = df[fam_col].astype(str).value_counts()
        out["bullets"].append(_t(
            zh, f"分子家族 **{len(vc)}** 类；最大类 **{int(vc.max())}** 个节点。",
            f"**{len(vc)}** molecular families; the largest holds **{int(vc.max())}** nodes."))
    deg_col = _pick_col(df, ("degree", "Degree", "node_degree"))
    if deg_col:
        deg = pd.to_numeric(df[deg_col], errors="coerce").dropna()
        if len(deg):
            out["bullets"].append(_t(
                zh,
                f"节点度：最小 **{int(deg.min())}**，最大 **{int(deg.max())}**，均值 **{deg.mean():.1f}**。",
                f"Node degree: minimum **{int(deg.min())}**, maximum **{int(deg.max())}**, "
                f"mean **{deg.mean():.1f}**."))


def _narrative_edges_distribution(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                                  zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"边表 `{fname}` 共 **{len(df)}** 条边。", f"The edge table has **{len(df)}** edges."))
    wcol = _pick_col(
        df,
        ("cosine", "Cosine", "similarity", "correlation", "pearson", "weight", "Weight"),
    )
    if wcol:
        vals = pd.to_numeric(df[wcol], errors="coerce").dropna()
        if len(vals):
            out["bullets"].append(_t(
                zh,
                f"`{wcol}`：范围 **[{vals.min():.3f}, {vals.max():.3f}]**，均值 **{vals.mean():.3f}**。",
                f"`{wcol}` ranges **[{vals.min():.3f}, {vals.max():.3f}]** with mean **{vals.mean():.3f}**."))


def _narrative_mass2motifs(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                           zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"Mass2Motif 表 `{fname}` 共 **{len(df)}** 条。",
        f"The Mass2Motif table has **{len(df)}** entries."))
    name_col = _pick_col(df, ("motif", "Motif", "name", "mass2motif"))
    if name_col:
        top = df.head(3)[name_col].astype(str).tolist()
        out["bullets"].append(_t(
            zh, "前列 motif：" + "、".join(top) + "。",
            "First motifs: " + ", ".join(top) + "."))


def _narrative_spectra_motif(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                             zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh,
        f"谱图–Motif 关联矩阵 `{fname}` 约 **{len(df)}** 行 × **{len(df.columns)}** 列。",
        f"The spectrum–motif matrix has about **{len(df)}** rows × **{len(df.columns)}** columns."))


def _narrative_chemical_class(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                              zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"化学类别表 `{fname}` 共 **{len(df)}** 行。",
        f"The chemical-class table has **{len(df)}** rows."))
    cls_col = _pick_col(df, ("class", "Class", "chemical_class", "superclass"))
    if cls_col:
        vc = df[cls_col].astype(str).value_counts()
        out["bullets"].append(_t(
            zh,
            f"化学类别 **{len(vc)}** 种；前列：" + "、".join(vc.head(3).index.astype(str)) + "。",
            f"**{len(vc)}** chemical classes; first classes: "
            + ", ".join(vc.head(3).index.astype(str)) + "."))


def _narrative_annotation_propagation(root: Path, spec, out: dict, pd, *,
                                      search_root: Path | None = None, zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"注释传播节点表 `{fname}` 共 **{len(df)}** 个节点。",
        f"The annotation-propagation node table has **{len(df)}** nodes."))
    src_col = _pick_col(df, ("annotation_source", "source", "propagation", "type"))
    if src_col:
        vc = df[src_col].astype(str).value_counts()
        separator = "、" if zh else ", "
        parts = separator.join(f"{k}×{int(v)}" for k, v in vc.items())
        out["bullets"].append(_t(
            zh, f"注释来源分布：{parts}。", f"Annotation sources: {parts}."))


def _narrative_mass2motif_network(root: Path, spec, out: dict, pd, *,
                                  search_root: Path | None = None, zh: bool = True) -> None:
    nodes, nf = _read_csv(root, spec, pd, spec.data_files[0], search_root=search_root)
    if nodes is not None:
        out["bullets"].append(_t(
            zh, f"Motif 网络节点 `{nf}` 共 **{len(nodes)}** 个。",
            f"The motif network has **{len(nodes)}** nodes."))
    if len(spec.data_files) > 1:
        edges, ef = _read_csv(root, spec, pd, spec.data_files[1], search_root=search_root)
        if edges is not None:
            out["bullets"].append(_t(
                zh, f"Motif 网络边 `{ef}` 共 **{len(edges)}** 条。",
                f"The motif network has **{len(edges)}** edges."))


def _narrative_fbmn_group(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                          zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"FBMN 分组强度表 `{fname}` 共 **{len(df)}** 行。",
        f"The FBMN group-intensity table has **{len(df)}** rows."))
    grp_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    if grp_cols:
        separator = "、" if zh else ", "
        out["bullets"].append(_t(
            zh, f"数值列 **{len(grp_cols)}** 列：" + separator.join(map(str, grp_cols[:6])) + "。",
            f"**{len(grp_cols)}** numeric columns: " + separator.join(map(str, grp_cols[:6])) + "."))


def _narrative_constituent_bar(root: Path, spec, out: dict, pd, *,
                               search_root: Path | None = None, zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"成分含量表 `{fname}` 共 **{len(df)}** 行。",
        f"The constituent table has **{len(df)}** rows."))
    mcol = _pick_col(df, ("metric", "Metric", "constituent"))
    gcol = _pick_col(df, ("grade", "Grade", "group", "Group"))
    separator = "、" if zh else ", "
    if mcol:
        out["bullets"].append(_t(
            zh, "指标：" + separator.join(df[mcol].astype(str).unique()[:8]) + "。",
            "Measured metrics: " + separator.join(df[mcol].astype(str).unique()[:8]) + "."))
    if gcol:
        out["bullets"].append(_t(
            zh, f"等级/分组 **{df[gcol].nunique()}** 档。",
            f"**{df[gcol].nunique()}** grade/group levels."))


def _narrative_relative_abundance(root: Path, spec, out: dict, pd, *,
                                  search_root: Path | None = None, zh: bool = True) -> None:
    used = None
    for fname in spec.data_files:
        df, name = _read_csv(root, spec, pd, fname, search_root=search_root)
        if df is not None:
            used = (df, name)
            break
    if not used:
        out["bullets"].append(_t(
            zh, "未找到差异代谢物丰度表。", "The differential metabolite abundance table was not found."))
        return
    df, fname = used
    out["bullets"].append(_t(
        zh,
        f"相对丰度矩阵 `{fname}`：**{len(df)}** 个特征 × **{len(df.columns)}** 列。",
        f"The relative abundance matrix has **{len(df)}** features × **{len(df.columns)}** columns."))


def _narrative_correlation(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                           zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"相关矩阵 `{fname}` 规模 **{len(df)}×{len(df.columns)}**。",
        f"The correlation matrix has size **{len(df)}×{len(df.columns)}**."))


def _narrative_bioactivity(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                           zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"生物活性表 `{fname}` 共 **{len(df)}** 行。",
        f"The bioactivity table has **{len(df)}** rows."))
    acol = _pick_col(df, ("assay", "Assay", "activity"))
    if acol:
        separator = "、" if zh else ", "
        out["bullets"].append(_t(
            zh, "测定项目：" + separator.join(df[acol].astype(str).unique()[:6]) + "。",
            "Assays: " + separator.join(df[acol].astype(str).unique()[:6]) + "."))


def _narrative_sensory(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                       zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"感官评分表 `{fname}` 共 **{len(df)}** 行。",
        f"The sensory score table has **{len(df)}** rows."))
    acol = _pick_col(df, ("attribute", "Attribute", "descriptor"))
    scol = _pick_col(df, ("score", "Score", "value"))
    if acol:
        separator = "、" if zh else ", "
        out["bullets"].append(_t(
            zh, "感官属性：" + separator.join(df[acol].astype(str).unique()[:8]) + "。",
            "Sensory attributes: " + separator.join(df[acol].astype(str).unique()[:8]) + "."))
    if scol:
        vals = pd.to_numeric(df[scol], errors="coerce").dropna()
        if len(vals):
            out["bullets"].append(_t(
                zh, f"评分范围 **{vals.min():.2f}–{vals.max():.2f}**。",
                f"Scores range **{vals.min():.2f}–{vals.max():.2f}**."))


def _narrative_plsda_permutation(root: Path, spec, out: dict, pd, *,
                                 search_root: Path | None = None, zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None:
        return
    out["bullets"].append(_t(
        zh, f"PLS-DA 内部验证包含 **{len(df)}** 次置换记录。",
        f"The PLS-DA permutation table holds **{len(df)}** permutation records."))
    pcol = _pick_col(df, ("permutation", "Permutation", "perm"))
    if pcol and "R2" in df.columns and "Q2" in df.columns:
        real = df[pd.to_numeric(df[pcol], errors="coerce") == 0]
        if len(real):
            out["bullets"].append(_t(
                zh,
                f"真实模型 R²=**{float(real['R2'].iloc[0]):.3f}**，Q²=**{float(real['Q2'].iloc[0]):.3f}**。",
                f"Observed model R²=**{float(real['R2'].iloc[0]):.3f}**, "
                f"Q²=**{float(real['Q2'].iloc[0]):.3f}**."))


def _narrative_oplsda_permutation(root: Path, spec, out: dict, pd, *,
                                  search_root: Path | None = None, zh: bool = True) -> None:
    df, fname = _read_csv(root, spec, pd, search_root=search_root)
    if df is None or df.empty:
        return
    out["bullets"].append(_t(
        zh,
        f"OPLS-DA 真实 ropls 置换表 `{fname}`：首行为原模型，其余 **{len(df) - 1}** 行为置换模型。",
        f"The native ropls OPLS-DA permutation table `{fname}` has the observed model in the "
        f"first row and **{len(df) - 1}** permuted models."))
    if {"sim", "R2Y(cum)", "Q2(cum)"} <= set(df):
        row = df.iloc[0]
        out["bullets"].append(_t(
            zh,
            f"原模型累计 R²Y=**{float(row['R2Y(cum)']):.3f}**，累计 Q²=**{float(row['Q2(cum)']):.3f}**；"
            f"横轴为响应相似度 sim，不是置换序号。",
            f"Observed cumulative R²Y=**{float(row['R2Y(cum)']):.3f}**, "
            f"cumulative Q²=**{float(row['Q2(cum)']):.3f}**; the x axis is the response similarity "
            f"sim, not a permutation index."))
    out["bullets"].append(_t(
        zh,
        "置换分布不单独证明没有过拟合；本图不估计 SIMCA 回归截距。",
        "The permutation distribution alone does not prove the absence of overfitting; "
        "no SIMCA regression intercept is estimated here."))


def _narrative_precursor_mass_diff(root: Path, spec, out: dict, pd, *,
                                   search_root: Path | None = None, zh: bool = True) -> None:
    _narrative_network_nodes(root, spec, out, pd, search_root=search_root, zh=zh)
    if len(spec.data_files) > 1:
        edges, ef = _read_csv(root, spec, pd, spec.data_files[1], search_root=search_root)
        if edges is not None:
            out["bullets"].append(_t(
                zh, f"前体质量差边表 `{ef}` **{len(edges)}** 条。",
                f"The precursor mass-difference edge table has **{len(edges)}** edges."))


def _narrative_generic(root: Path, spec, out: dict, pd, *, search_root: Path | None = None,
                       zh: bool = True) -> None:
    for fname in spec.data_files:
        df, name = _read_csv(root, spec, pd, fname, search_root=search_root)
        if df is not None:
            out["bullets"].append(_t(
                zh,
                f"结果表 `{name}` 共 **{len(df)}** 行、**{len(df.columns)}** 列。",
                f"The result table has **{len(df)}** rows and **{len(df.columns)}** columns."))
            return
    out["bullets"].append(_t(
        zh, f"未找到数据文件：{', '.join(spec.data_files)}。",
        f"Data files not found: {', '.join(spec.data_files)}."))


def read_scientific_data_audit(root: Path) -> dict[str, Any]:
    """读取科学图上游 data_audit.json（选择口径/计数事实的唯一来源）。"""
    path = Path(root) / "data_audit.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _narrative_scientific_selection(root: Path, spec, out: dict, pd, *,
                                    search_root: Path | None = None, zh: bool = True) -> None:
    """注释热图/网络：绑定选择口径、入选特征数、注释数与候选行数，空交集如实说明。"""
    audit = read_scientific_data_audit(root)
    if audit.get("plot_type") == "hca_dendrogram":
        samples = audit.get("samples")
        count = len(samples) if isinstance(samples, list) else samples
        out["stats"] = {"n_samples": count, "components_used": audit.get("components_used")}
        out["bullets"].append(_t(zh, f"描述性层次聚类包含 {count} 个样本，使用 {audit.get('components_used')} 个实际成分。",
                                f"Descriptive clustering includes {count} samples and {audit.get('components_used')} observed components."))
        return
    if audit.get("plot_type") in {"annotated_network", "chemical_class_bar"}:
        out["stats"] = {key: audit.get(key) for key in ("nodes", "classes", "annotated_nodes", "nodes_with_smiles")}
        categories = root / "chemical_class_counts.csv"
        if categories.is_file():
            frame = pd.read_csv(categories)
            if {"chemical_class", "count", "classification_source"}.issubset(frame.columns):
                out["stats"]["category_records"] = frame[
                    ["chemical_class", "count", "classification_source"]
                ].to_dict(orient="records")
        out["bullets"].append(_t(zh,
            f"网络口径包含 {audit.get('nodes')} 个特征节点；其中 {audit.get('annotated_nodes')} 个附有候选注释，{audit.get('nodes_with_smiles')} 个具有候选结构记录。",
            f"The network scope contains {audit.get('nodes')} feature nodes; {audit.get('annotated_nodes')} carry candidate annotations and {audit.get('nodes_with_smiles')} have candidate structure records."))
        out["bullets"].append(_t(zh, "候选分类采用启发式规则，未分类部分保留；谱相似关系不证明因果机制。",
            "Candidate classification uses heuristic rules and retains unclassified features; spectral similarity does not establish a causal mechanism."))
        return
    selection = audit.get("selection")
    selection_label = ""
    if isinstance(selection, str):
        selection_label = selection.strip()
    elif isinstance(selection, dict):
        selection_label = str(
            selection.get("scope") or selection.get("name") or selection.get("selection") or "").strip()
    selected_ids = audit.get("selected_ids")
    annotated_ids = audit.get("annotated_selected_ids")
    n_selected = len(selected_ids) if isinstance(selected_ids, list) else selected_ids
    n_annotated = len(annotated_ids) if isinstance(annotated_ids, list) else annotated_ids
    from agent_c.annotation_evidence import annotation_evidence

    evidence = annotation_evidence(audit, root)
    if evidence["status"] != "observed":
        n_annotated = None
    else:
        n_annotated = evidence["candidate_features"]
    candidate_rows = evidence["candidate_rows"]

    stats: dict[str, Any] = {}
    if selection_label:
        stats["selection"] = selection_label
        out["bullets"].append(_t(
            zh, f"本图展示口径：**{dict(vip_only='仅按 VIP 选入', joint='显著性与 VIP 联合选入', all_selected='完整入选集合').get(selection_label, selection_label)}**。",
            f"Selection scope of this figure: **{selection_label}**."))
    if n_selected is not None:
        stats["n_selected"] = n_selected
        out["bullets"].append(_t(
            zh, f"该口径下入选特征 **{n_selected}** 个。",
            f"**{n_selected}** features passed this selection."))
    if audit.get("n_samples") is not None:
        stats["n_samples"] = audit["n_samples"]
        out["bullets"].append(_t(
            zh, f"展示矩阵包含 **{audit['n_samples']}** 个样本。",
            f"The displayed matrix contains **{audit['n_samples']}** samples."))
    stats["annotation_evidence"] = evidence
    if evidence["status"] != "observed":
        stats["candidate_rows"] = None
        out["bullets"].append(_t(
            zh,
            "未提供鉴定候选证据；候选数量 unknown，不能据此声称零命中。",
            "No verifiable annotation candidates were provided; the candidate count is unknown, "
            "not zero, and identification is not claimed."))
    if n_annotated is not None:
        stats["n_annotated"] = n_annotated
        out["bullets"].append(_t(
            zh, f"其中 **{n_annotated}** 个有注释候选，未注释特征不伪装成已鉴定。",
            f"**{n_annotated}** of them have annotation candidates; unannotated features are not "
            f"presented as identified."))
    if candidate_rows is not None:
        stats["candidate_rows"] = candidate_rows
        out["bullets"].append(_t(
            zh, f"谱库候选行 **{candidate_rows}** 条（候选行数不等于化合物数）。",
            f"**{candidate_rows}** library candidate rows (candidate rows are not compound counts)."))
    if n_selected == 0:
        stats["empty_selection"] = True
        out["bullets"].append(_t(
            zh,
            "该筛选口径下零命中，空交集如实展示，不伪造热图。",
            "No feature passed this selection; the empty intersection is shown as such and no "
            "heatmap content is fabricated."))
    if not out["bullets"]:
        out["bullets"].append(_t(
            zh,
            "上游 data_audit.json 未提供选择口径计数，无法绑定分母。",
            "The upstream data_audit.json provides no selection counts, so no denominator can be bound."))
    out["stats"] = stats


_NARRATIVE_HANDLERS: dict[str, Callable[..., None]] = {
    "pca": partial(_narrative_scores, label="PCA"),
    "plsda": partial(_narrative_scores, label="PLS-DA"),
    "oplsda": partial(_narrative_scores, label="OPLS-DA"),
    "volcano": _narrative_volcano,
    "vip_bar": _narrative_vip,
    "heatmap_vip": _narrative_heatmap,
    "kegg_bubble": _narrative_kegg,
    "kegg_dotplot": _narrative_kegg,
    "kegg_barplot": _narrative_kegg,
    "network_topology": _narrative_network,
    "family_size": _narrative_network_nodes,
    "degree_hist": _narrative_network_nodes,
    "cosine_hist": _narrative_edges_distribution,
    "pearson_hist": _narrative_edges_distribution,
    "precursor_mass_diff": _narrative_precursor_mass_diff,
    "mass2motif_overview": _narrative_mass2motifs,
    "mass2motif_fragments": _narrative_mass2motifs,
    "motif_spectrum_heatmap": _narrative_spectra_motif,
    "chemical_class_distribution": _narrative_chemical_class,
    "family_chemical_consensus": _narrative_chemical_class,
    "annotation_propagation": _narrative_annotation_propagation,
    "mass2motif_network": _narrative_mass2motif_network,
    "fbmn_group_intensity": _narrative_fbmn_group,
    "constituent_bar": _narrative_constituent_bar,
    "relative_abundance_heatmap": _narrative_relative_abundance,
    "hca_heatmap": _narrative_heatmap,
    "correlation_heatmap": _narrative_correlation,
    "bioactivity_bar": _narrative_bioactivity,
    "sensory_scores": _narrative_sensory,
    "plsda_permutation": _narrative_plsda_permutation,
    "oplsda_permutation": _narrative_oplsda_permutation,
    "annotated_heatmap": _narrative_scientific_selection,
    "annotated_network": _narrative_scientific_selection,
    "chemical_class_bar": _narrative_scientific_selection,
    "hca_dendrogram": _narrative_scientific_selection,
}


__all__ = [
    "build_figure_data_narrative",
    "enrich_figures_data_narrative",
    "format_data_narrative_markdown",
    "find_plot_data_file",
    "normalize_plot_type",
    "plot_data_files_available",
    "read_scientific_data_audit",
    "resolve_figure_data_dir",
    "resolve_figure_plot_type",
]
