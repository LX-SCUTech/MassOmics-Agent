"""双表关联总览。按总权重选模式，再逐个模式选代表特征。"""
from pathlib import Path

import pandas as pd

from . import plot_language as pl
from .plot_edit_registry import resolve_plot_data_file


def association_spec(data_dir, plot_config):
    from agent_c.identification_evidence import read_frame
    from agent_c.motif_panels import scores
    from .semantic_plot_renderer import _axis, _base_spec, _legend

    root = Path(data_dir)
    sources = []
    for name in ("spectra_motif_scores.csv", "mass2motifs.csv"):
        path = resolve_plot_data_file(root, name)
        if path is None or path.is_symlink() or path.name != name:
            raise ValueError(f"缺少本次 Mass2Motif 总览的输入表 {name}")
        sources.append(path)
    values = scores(sources[0])
    table = read_frame(sources[1])
    if "motif_id" not in table or table.motif_id.isna().any():
        raise ValueError("缺少模式编号")
    table = table.set_index(table.motif_id.astype(str).str.strip())
    marks = plot_config.get("marks") or {}
    n = marks.get("top_motifs", marks.get("top_n", 8))
    k = marks.get("top_spectra", 2)
    if any(type(x) is not int or x < 1 for x in (n, k)):
        raise ValueError("模式数和每个模式的代表行数必须是正整数")
    totals = values.sum()
    motifs = totals[totals > 0].nlargest(n).index.tolist()
    if not motifs:
        raise ValueError("没有正权重的 Mass2Motif 关联")
    if table.index.has_duplicates or "" in table.index or not set(motifs).issubset(table.index):
        raise ValueError("模式表编号重复、为空或未覆盖所选模式")
    features = list(dict.fromkeys(
        fid for mid in motifs for fid in values.loc[values[mid] > 0, mid].nlargest(k).index
    ))
    zh = pl.language_of(plot_config) == "zh"
    missing = "未记录" if zh else "not recorded"

    def recorded(mid, key):
        value = table.at[mid, key] if key in table else None
        return missing if pd.isna(value) or not str(value).strip() else str(value)

    rows = [{"feature": fid, "motif": mid, "weight": float(values.at[fid, mid]),
             "fragments": recorded(mid, "top_frag_mz"), "neutral_losses": recorded(mid, "top_loss_mz")}
            for fid in features for mid in motifs]
    peak = max(rows, key=lambda row: row["weight"])
    pair = f"{peak['feature']} / {peak['motif']} ({peak['weight']:.3g})"
    ions = ", ".join(peak["fragments"].split("|")[:2])
    losses = ", ".join(peak["neutral_losses"].split("|")[:2])
    spectrum = values.index.name == "spectrum_id"
    if zh:
        y_label = "谱图编号" if spectrum else "实测特征编号"
        subtitles = [
            f"按总权重选取 {len(motifs)} 个模式，每个模式最多 {k} 行，去重后共 {len(features)} 行",
            "按模式入选顺序排列，对角分块与选取方式有关。",
            f"最高关联权重  {pair}", f"{peak['motif']} 碎片 (m/z)  {ions} · 中性丢失 (Da)  {losses}",
            "模型学习到的关联不能作为谱库匹配或结构确证依据。",
        ]
        labels = [y_label, "模式", "关联权重", "碎片 (m/z)", "中性丢失 (Da)"]
    else:
        y_label = "Spectrum ID" if spectrum else "Measured feature ID"
        subtitles = [
            f"{len(motifs)} motifs by total weight · {len(features)} rows selected (up to {k} per motif)",
            "Rows follow motif selection order. Diagonal blocks reflect sampling.",
            f"Highest weight  {pair}", f"{peak['motif']} fragments (m/z)  {ions} · Neutral losses (Da)  {losses}",
            "Learned associations do not establish library matches or confirmed structures.",
        ]
        labels = [y_label, "Learned Mass2Motif", "Association weight", "Fragments (m/z)", "Neutral losses (Da)"]
    cfg = {"plot_type": "mass2motif_association", **plot_config}
    spec = _base_spec(cfg, rows)
    spec["title"].update(subtitle=subtitles, subtitleFontSize=(cfg.get("font_size") or {}).get("label", 11))
    if not cfg.get("figure_size"):
        spec.update(width=max(390, 67 * len(motifs)), height=max(150, 21 * len(features)))
    cmap = cfg.get("cmap") or "blues"
    scheme = {"RdBu_r": "redblue", "YlOrRd": "yelloworangered"}.get(cmap, cmap.lower())
    spec["mark"] = {"type": "rect", "stroke": "white", "strokeWidth": .4, "opacity": marks.get("opacity", 1)}
    spec["encoding"] = {
        "x": {"field": "motif", **_axis(cfg, "x", labels[1], axis_type="nominal"), "sort": motifs},
        "y": {"field": "feature", **_axis(cfg, "y", y_label, axis_type="nominal"), "sort": features},
        "color": {"field": "weight", "type": "quantitative",
                  "scale": {"scheme": scheme, "zero": True, "reverse": cmap == "RdBu_r"},
                  "legend": _legend(cfg, title=labels[2])},
        "tooltip": [{"field": field, "title": title} for field, title in zip(rows[0], labels, strict=True)],
    }
    return spec
