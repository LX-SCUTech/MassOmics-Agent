# 共享 helper 模块：Rscript 定位、GNPS modified cosine 谱图工具、网络可视化。
import fnmatch
import json
import math
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

from src.platform_utils import _find_rscript

import matplotlib
import matplotlib.patches as mpatches
import networkx as nx
import numpy as np
import pandas as pd
from src.network_plot_data import (
    classification_sources, displayed_mass_differences, family_counts, fbmn_group_stats,
    motif_peaks, recorded_limit, pearson_mask,
)

matplotlib.use("Agg")  # 非交互后端，服务器环境安全

import matplotlib.pyplot as plt


# ===================== runtime resource resolution =====================
_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _resolve_r_libs(*repository_candidates: str) -> list[str]:
    """Return ordered, existing R library directories for this deployment."""
    candidates: list[str] = []
    configured = os.environ.get("MOA_R_LIBS", "")
    if configured:
        candidates.extend(configured.split(os.pathsep))
    for env_key in ("MOA_RLIB_B", "R_LIBS_USER"):
        value = os.environ.get(env_key, "")
        if value:
            candidates.extend(value.split(os.pathsep))
    candidates.extend(str(_PROJECT_ROOT / name) for name in repository_candidates)
    candidates.append(str(_PROJECT_ROOT / "rlib_B"))

    resolved: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        raw_path = candidate.strip()
        if not raw_path:
            continue
        path = os.path.abspath(os.path.expanduser(raw_path))
        if os.path.isdir(path) and path not in seen:
            seen.add(path)
            resolved.append(path)
    return resolved


def _r_libpaths_prefix(*repository_candidates: str) -> str:
    """Render an R ``.libPaths`` statement for configured/existing libraries."""
    libraries = _resolve_r_libs(*repository_candidates)
    if not libraries:
        return ""
    quoted = ", ".join(json.dumps(Path(path).as_posix()) for path in libraries)
    return f".libPaths(c({quoted}, .libPaths()))"


# ===================== Rscript resolution =====================
# cached Rscript path (resolved once at first use)
_RSCRIPT_PATH = None


def _get_rscript():
    """Return cached Rscript path, resolving on first call."""
    global _RSCRIPT_PATH
    if _RSCRIPT_PATH is None:
        _RSCRIPT_PATH = _find_rscript()
    return _RSCRIPT_PATH


# ===================== MS/MS 谱图解析与余弦相似度（GNPS modified cosine） =====================
# GNPS 经典网络和 FBMN 共用相同的谱图预处理和网络过滤。
# 强度处理遵循 GNPS 官方 modified cosine：sqrt 变换 + 全谱 L2 归一化。

def _parse_mgf(mgf_path: str, min_intensity: float = 0.0) -> list[dict]:
    """按原始强度过滤，再进行平方根变换和全谱 L2 归一化。"""
    from .mgf import read_spectra

    spectra = []
    for spectrum in read_spectra(mgf_path, unique_ids=True):
        raw_peaks = [peak for peak in spectrum.peaks if peak[1] >= min_intensity]
        if not raw_peaks:
            continue
        peaks = np.asarray(raw_peaks, dtype=np.float64)
        intensity = np.sqrt(peaks[:, 1])
        try:
            rt = float(spectrum.headers.get("RTINSECONDS", ""))
        except ValueError:
            rt = None
        spectra.append({
            "feature_id": spectrum.feature_id, "precursor_mz": spectrum.precursor_mz,
            "rt": rt if rt is not None and math.isfinite(rt) else None,
            "charge": spectrum.headers.get("CHARGE") or None,
            "peaks": raw_peaks,
            "mz_array": peaks[:, 0], "intensity_array": intensity / np.linalg.norm(intensity),
        })
    return spectra


# ============================= 余弦相似度计算 =============================

def _greedy_match_candidates(
    mz1: np.ndarray,
    int1: np.ndarray,
    mz2: np.ndarray,
    int2: np.ndarray,
    fragment_tol: float,
    precursor_shift: float | None = None,
) -> tuple[float, int]:
    """
    联合「直接匹配 + 前体位移匹配」的单次 greedy modified cosine。

    与旧实现（先单独算直接余弦、再单独算平移余弦、最后取较大者）不同：这里把所有
    (query_peak, reference_peak) 候选——直接匹配，以及启用位移时满足
    ``|(mz1 - mz2) - precursor_shift| <= fragment_tol`` 的位移匹配——放进同一个按
    强度积降序排序的候选池，贪心一对一无重复地接受。这样得到标准 modified cosine
    语义：每个峰最多参与一次匹配，`matched_peaks` 就是被接受的唯一峰对数，不会因
    直接候选与位移候选重叠而重复计数，也不会漏掉「一部分峰直接匹配、另一部分峰位移
    匹配」的联合情形。

    GNPS 约定：强度已按 sqrt 变换 + 全谱 L2 归一化（见 _parse_mgf），故每张谱图
    |v| = 1，余弦 = 匹配峰点积，不再对匹配子集二次归一化。

    Parameters
    ----------
    mz1, int1 : np.ndarray
        谱图1的 m/z 和（sqrt + L2 归一化后的）强度数组。
    mz2, int2 : np.ndarray
        谱图2的 m/z 和（sqrt + L2 归一化后的）强度数组。
    fragment_tol : float
        碎片离子匹配的 m/z 容差（FIMT，Da）。
    precursor_shift : float or None, default=None
        前体位移 ``precursor_mz1 - precursor_mz2``（Da）。None 或 0 表示只做直接匹配。

    Returns
    -------
    tuple of (cosine_score, matched_peaks)
        cosine_score: float, 范围 [0, 1]
        matched_peaks: int, 唯一匹配峰对数
    """
    # 候选池：score = 两个（已 sqrt+L2 归一化的）峰强度之积。
    candidates: list[tuple[float, int, int]] = []
    for i in range(len(mz1)):
        diff = float(mz1[i]) - mz2
        mask = np.abs(diff) <= fragment_tol
        if precursor_shift:
            mask = mask | (np.abs(diff - precursor_shift) <= fragment_tol)
        for j in np.nonzero(mask)[0]:
            candidates.append((float(int1[i]) * float(int2[j]), i, int(j)))

    if not candidates:
        return 0.0, 0

    # 明确定序（分数降序，再按峰索引），保证结果可复现。
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    used1: set[int] = set()
    used2: set[int] = set()
    matched_score = 0.0
    matched_peaks = 0
    for score, i, j in candidates:
        if i in used1 or j in used2:
            continue
        used1.add(i)
        used2.add(j)
        matched_score += score
        matched_peaks += 1
    return float(np.clip(matched_score, 0.0, 1.0)), matched_peaks


def _apply_network_topk(edges_df: pd.DataFrame, top_k: int, mode: str = "mutual") -> pd.DataFrame:
    if mode not in {"mutual", "and", "or"}:
        raise ValueError(f"top_k_mode 必须是 'mutual'/'and' 或 'or'，收到: {mode!r}")
    if top_k <= 0 or edges_df.empty:
        return edges_df.copy()
    incident = {}
    for position, row in enumerate(edges_df.itertuples(index=False)):
        for node in (row.source, row.target):
            incident.setdefault(node, []).append((float(row.cosine), position))
    selections = Counter()
    for candidates in incident.values():
        for _, position in sorted(candidates, key=lambda item: (-item[0], item[1]))[:top_k]:
            selections[position] += 1
    required = 1 if mode == "or" else 2
    return edges_df.iloc[[position for position in range(len(edges_df))
                          if selections[position] >= required]].copy()


def _apply_precursor_window_filter(
    spectra: list[dict],
    window_da: float = 17.0,
) -> int:
    """删除前体窗口内的碎片峰，重新归一化并返回删除数。"""
    removed = 0
    for sp in spectra:
        pmz = sp["precursor_mz"]
        if pmz is None or pmz <= 0:
            continue
        keep = np.abs(sp["mz_array"] - pmz) > window_da
        n_removed = int(np.sum(~keep))
        if n_removed > 0:
            sp["mz_array"] = sp["mz_array"][keep]
            sp["intensity_array"] = sp["intensity_array"][keep]
            # 重新 L2 归一化剩余碎片峰
            norm = np.linalg.norm(sp["intensity_array"])
            if norm > 0:
                sp["intensity_array"] = sp["intensity_array"] / norm
            removed += n_removed
    return removed


def _enforce_max_connected_size(
    G: nx.Graph,
    max_connected_size: int,
    weight_attr: str = "cosine",
) -> int:
    """
    打破"毛球"网络（GNPS 官方 Maximum Connected Component Size 策略）：
    只要存在节点数 > max_connected_size 的连通分量，就移除该最大分量中
    余弦最低的一条边（提高该子网的最低边阈值），直到全部分量 ≤ 上限。

    max_connected_size <= 0 表示不限（官方 docs：Use 0 to allow unlimited）。

    Returns
    -------
    int
        被移除的边数。
    """
    removed = 0
    if max_connected_size and max_connected_size > 0:
        while True:
            oversized = [c for c in nx.connected_components(G)
                         if len(c) > max_connected_size]
            if not oversized:
                break
            largest = max(oversized, key=len)
            sub = G.subgraph(largest)
            u, v, data = min(
                sub.edges(data=True),
                key=lambda e: e[2].get(weight_attr, 0.0),
            )
            G.remove_edge(u, v)
            removed += 1
    return removed


def _edges_df_from_graph(
    G: nx.Graph,
    columns: list[str],
) -> pd.DataFrame:
    """从实际保留的图边重建边表（max_connected_size 拆边后 edges_df 需与图一致）。"""
    rows = [
        {**data, "source": u, "target": v, "precursor_delta_ppm": data["delta_ppm"]}
        for u, v, data in G.edges(data=True)
    ]
    aliases = {
        "source": lambda u, v, d: u, "target": lambda u, v, d: v,
        "precursor_delta_ppm": lambda u, v, d: d.get("delta_ppm", np.nan),
        "pearson_r": lambda u, v, d: d.get("pearson_r", np.nan),
        "pearson_status": lambda u, v, d: d.get("pearson_status", "not_computed"),
    }
    for row, (u, v, data) in zip(rows, G.edges(data=True)):
        for column, getter in aliases.items():
            if column in columns and column not in row:
                row[column] = getter(u, v, data)
    out = pd.DataFrame(rows, columns=columns)
    return out


def _compute_all_vs_all_similarity(
    spectra: list[dict],
    fragment_tol: float,
    *,
    allow_shifted_fragment_matching: bool = False,
    max_precursor_shift: float | None = None,
) -> list[dict]:
    """
    全对全谱图余弦相似度计算（GNPS modified cosine）。

    对每对谱图 (i, j) (i < j)：
    1. 计算前体质量差 |Δprecursor|（Da）；仅当显式给出 ``max_precursor_shift > 0``
       且 |Δprecursor| 超限时跳过该谱对。这是「最大前体质量差」候选上限。
    2. 用 ``_greedy_match_candidates`` 做联合直接+位移 greedy modified cosine；
       ``allow_shifted_fragment_matching`` 开启且两前体均可解析时，位移量取
       ``precursor_mz_i - precursor_mz_j``。
    3. 记录匹配峰数（唯一峰对数，不重复计数）与前体差 ppm。

    Parameters
    ----------
    spectra : list of dict
        谱图列表（来自 _parse_mgf）。
    fragment_tol : float
        碎片离子匹配容差（FIMT，Da）。
    allow_shifted_fragment_matching : bool, default=False
        是否启用前体位移 analog matching（modified cosine 的位移部分）。
    max_precursor_shift : float or None, default=None
        允许成对比较的最大前体质量差（Da）。> 0 时超限谱对跳过；
        None 或 <= 0 表示不设上限。默认上限由调用方传入；具体方法来源由计划记录。

    Returns
    -------
    list of dict
        每条记录: source, target, cosine, matched_peaks, precursor_delta_ppm
    """
    n = len(spectra)
    edges: list[dict] = []
    total_pairs = n * (n - 1) // 2
    report_interval = max(1, total_pairs // 10)

    print(f"  开始全对全比较: {n} 个谱图, 共 {total_pairs} 对")
    pair_count = 0
    skipped_by_shift = 0

    for i in range(n):
        for j in range(i + 1, n):
            pair_count += 1

            if pair_count % report_interval == 0:
                print(f"    进度: {pair_count}/{total_pairs} 对 "
                      f"({100 * pair_count / total_pairs:.1f}%), "
                      f"已找到 {len(edges)} 条边")

            pmz1 = spectra[i]["precursor_mz"]
            pmz2 = spectra[j]["precursor_mz"]
            valid_precursors = (
                pmz1 is not None and pmz2 is not None
                and np.isfinite(pmz1) and np.isfinite(pmz2)
                and pmz1 > 0 and pmz2 > 0
            )
            precursor_delta_da = abs(pmz1 - pmz2) if valid_precursors else 0.0

            # 独立的最大前体质量差候选上限。
            if (max_precursor_shift is not None and max_precursor_shift > 0
                    and precursor_delta_da > max_precursor_shift):
                skipped_by_shift += 1
                continue

            precursor_shift = (
                float(pmz1 - pmz2)
                if allow_shifted_fragment_matching and valid_precursors
                and precursor_delta_da > 0
                else None
            )
            cosine, matched_peaks = _greedy_match_candidates(
                mz1=spectra[i]["mz_array"], int1=spectra[i]["intensity_array"],
                mz2=spectra[j]["mz_array"], int2=spectra[j]["intensity_array"],
                fragment_tol=fragment_tol, precursor_shift=precursor_shift,
            )

            # 计算前体离子差值 (ppm)
            if valid_precursors:
                delta_ppm = abs(pmz1 - pmz2) / pmz1 * 1e6
            else:
                delta_ppm = 0.0

            edges.append({
                "source": spectra[i]["feature_id"],
                "target": spectra[j]["feature_id"],
                "cosine": cosine,
                "matched_peaks": matched_peaks,
                "precursor_delta_ppm": round(delta_ppm, 2),
            })

    if skipped_by_shift:
        print(f"    max_precursor_shift={max_precursor_shift} Da: "
              f"跳过 {skipped_by_shift} 对前体差超限的谱图")
    print(f"  全对全比较完成, 共生成 {len(edges)} 条候选边")
    return edges

# ═══════════════════════════════════════════════════════════════════════════════
# 网络分析可视化 — 生成出版物级图表
# ═══════════════════════════════════════════════════════════════════════════════
# 为四种网络分析方法（GNPS / FBMN / MS2LDA / MolNetEnhancer）生成标准图表，
# 包括网络拓扑图、分子家族分布、相似度分布、度数分布、
# 化学类别分布、Mass2Motif 碎片图等。
#
# 所有图均使用 matplotlib 渲染，项目中已通过 BLINK 引入 matplotlib。
# 输出 300 DPI PNG，适合直接用于论文发表。

# 全局绘图风格
plt.rcParams.update({
    "figure.dpi": 300,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
    "font.size": 10,
    "axes.titlesize": 13,
    "axes.labelsize": 11,
})

# 分子家族着色调色板（高对比度，最多 20 个）
FAMILY_PALETTE = [
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
    "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
    "#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00",
    "#a65628", "#f781bf", "#999999", "#66c2a5", "#fc8d62",
]

# 化学类别专用调色板
CHEM_CLASS_PALETTE = {
    "Carbohydrates and carbohydrate conjugates": "#1b9e77",
    "Amino acids, peptides, and analogues":      "#d95f02",
    "Lipids and lipid-like molecules":            "#7570b3",
    "Flavonoids":                                 "#e7298a",
    "Terpenoids":                                 "#66a61e",
    "Alkaloids and derivatives":                  "#e6ab02",
    "Phenylpropanoids and polyketides":           "#a6761d",
    "Nucleosides, nucleotides, and analogues":    "#666666",
    "Benzenoids":                                 "#8dd3c7",
    "unknown":                                    "#bdbdbd",
}


# ======================== 底层绘图函数 ========================

def _get_family_color(family_id, family_list):
    """为分子家族分配颜色，singleton 用浅灰。"""
    if family_id == "singleton":
        return "#cccccc"
    try:
        idx = family_list.index(family_id)
        return FAMILY_PALETTE[idx % len(FAMILY_PALETTE)]
    except (ValueError, IndexError):
        return "#cccccc"


# ---------- 网络拓扑图 ----------

def _plot_network_topology(
    G,
    output_path,
    title="Molecular Network Topology",
    color_by="molecular_family",
    figsize=(14, 10),
    *,
    save_figure=None,
):
    """
    渲染分子网络拓扑图，节点按分子家族着色，节点大小反映度数。

    小型网络（≤200 节点）使用 Kamada-Kawai 布局，大型网络使用 Spring 布局。
    """
    n_nodes = G.number_of_nodes()
    n_edges = G.number_of_edges()
    if n_nodes == 0:
        print("    ⚠️ 图为空，跳过拓扑图渲染")
        return

    fig, ax = plt.subplots(figsize=figsize)

    # 布局选择
    if n_nodes <= 200:
        try:
            pos = nx.kamada_kawai_layout(G, weight=None)
        except Exception:
            pos = nx.spring_layout(G, k=2 / max(1, n_nodes ** 0.3), seed=42, iterations=50)
    else:
        pos = nx.spring_layout(G, k=1.5 / max(1, n_nodes ** 0.3), seed=42, iterations=30)

    family_label = ""
    if all(a.get("molecular_family") for _, a in G.nodes(data=True)):
        families, singletons = family_counts(a["molecular_family"] for _, a in G.nodes(data=True))
        family_label = f", {len(families)} families, {singletons} singletons"
    by_family = color_by == "molecular_family"
    groups = {}
    for node, attrs in G.nodes(data=True):
        label = attrs.get(color_by) or "unknown"
        if by_family and G.degree(node) == 0:
            label = "singleton"
        groups.setdefault(label, []).append(node)
    singleton_nodes = groups.pop("singleton", []) if by_family else []
    sorted_fams = sorted(groups, key=lambda key: len(groups[key]), reverse=True)

    # 边（透明度按余弦相似度）
    edge_alphas = []
    for _u, _v, d in G.edges(data=True):
        cosine = d.get("cosine", 0.5)
        edge_alphas.append(max(0.05, min(0.5, cosine * 0.5)))
    if not edge_alphas:
        edge_alphas = [0.2]

    nx.draw_networkx_edges(
        G, pos, ax=ax,
        edge_color="#888888", alpha=edge_alphas, width=0.3,
    )

    # 着色分组和家族统计相互独立
    for fam in sorted_fams:
        fam_nodes = groups[fam]
        if not fam_nodes:
            continue
        fam_color = _get_family_color(fam, sorted_fams)
        sizes = [max(15, min(200, G.degree(n) * 25 + 15)) for n in fam_nodes]
        nx.draw_networkx_nodes(
            G, pos, ax=ax, nodelist=fam_nodes,
            node_color=[fam_color] * len(fam_nodes),
            node_size=sizes, alpha=0.85,
            edgecolors="white", linewidths=0.3,
        )

    # singletons 最后画（灰色小点）
    if singleton_nodes:
        nx.draw_networkx_nodes(
            G, pos, ax=ax, nodelist=singleton_nodes,
            node_color="#cccccc", node_size=10, alpha=0.4, edgecolors="none",
        )

    # 图例（top 10 家族 + singletons）
    legend_items = []
    for fam in sorted_fams[:10]:
        legend_items.append(mpatches.Patch(
            color=_get_family_color(fam, sorted_fams), alpha=0.85,
            label=f"{fam} (n={len(groups[fam])})",
        ))
    if singleton_nodes:
        legend_items.append(mpatches.Patch(
            color="#cccccc", alpha=0.5,
            label=f"singleton (n={len(singleton_nodes)})",
        ))
    if len(sorted_fams) > 10:
        legend_items.append(mpatches.Patch(
            color="none", label=f"... +{len(sorted_fams) - 10} more groups",
        ))

    ax.legend(
        handles=legend_items, loc="upper left",
        fontsize=7, framealpha=0.8, ncol=1,
        title="Molecular Families" if by_family else "Chemical categories", title_fontsize=8,
    )

    ax.set_title(
        f"{title}\n{n_nodes} nodes, {n_edges} edges{family_label}",
        fontsize=13, fontweight="bold",
    )
    ax.axis("off")
    fig.tight_layout()
    try:
        if save_figure is None:
            fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
        else:
            save_figure(fig, output_path)
    finally:
        plt.close(fig)
    print(f"    ✅ 网络拓扑图: {output_path}")
    return True


# ---------- 分子家族大小分布 ----------

def _plot_family_size_distribution(
    G,
    output_path,
    title="Molecular Family Size Distribution",
    color_by="molecular_family",  # Legacy callers may pass the topology color column. Ignore it here.
    figsize=(10, 5),
):
    """绘制分子家族大小分布柱状图，singleton 在最右侧单独标注。"""
    if any(not a.get("molecular_family") for _, a in G.nodes(data=True)):
        print("缺少家族编号，跳过家族规模图")
        return
    sorted_fams, n_singletons = family_counts(a["molecular_family"] for _, a in G.nodes(data=True))
    if not sorted_fams and n_singletons == 0:
        print("    ⚠️ 无分子家族数据，跳过分布图")
        return

    fig, ax = plt.subplots(figsize=figsize)
    labels, sizes, colors = [], [], []
    for i, (fam, size) in enumerate(sorted_fams):
        labels.append(fam)
        sizes.append(size)
        colors.append(FAMILY_PALETTE[i % len(FAMILY_PALETTE)])

    # 超过 30 个家族则合并其余
    max_display = 30
    if len(sizes) > max_display:
        others = sum(sizes[max_display:])
        labels = labels[:max_display] + [f"others ({len(sizes) - max_display} families)"]
        sizes = sizes[:max_display] + [others]
        colors = colors[:max_display] + ["#999999"]

    if n_singletons > 0:
        labels.append("singleton")
        sizes.append(n_singletons)
        colors.append("#cccccc")

    bars = ax.bar(range(len(labels)), sizes, color=colors, edgecolor="white", linewidth=0.5)
    for bar, val in zip(bars, sizes):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + max(sizes) * 0.01,
                    str(val), ha="center", va="bottom", fontsize=7)

    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=7)
    ax.set_ylabel("Number of Nodes", fontsize=11)
    ax.set_xlabel("Molecular Family", fontsize=11)
    ax.set_title(
        f"{title}\n({len(sorted_fams)} families, {n_singletons} singletons)",
        fontsize=13, fontweight="bold",
    )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 家族大小分布图: {output_path}")
    return True


# ---------- 余弦相似度分布 ----------

def _plot_cosine_distribution(
    edges_df,
    output_path,
    title="Cosine Similarity Distribution",
    cosine_col="cosine",
    figsize=(8, 5),
):
    """
    绘制 MS² 谱图间余弦相似度分布直方图，标注有记录的阈值和中位数。

    用于评估过滤阈值的合理性：
    - 高峰在低值区 → 大部分代谢物结构不相似，网络稀疏是合理的
    - 高峰在高值区 → 数据中可能存在大量同系物/衍生物
    """
    if len(edges_df) == 0:
        print("    ⚠️ 无边数据，跳过相似度分布图")
        return
    cosines = edges_df[cosine_col].dropna().values
    if len(cosines) == 0:
        print("    ⚠️ 无有效余弦值，跳过")
        return

    fig, ax = plt.subplots(figsize=figsize)
    ax.hist(cosines, bins=40, color="#4c72b0", edgecolor="white",
            alpha=0.8, linewidth=0.5)

    median = np.median(cosines)
    limit = recorded_limit(edges_df, "min_cosine")
    if limit is not None:
        ax.axvline(x=limit, color="#d62728", linestyle="--", linewidth=1.5,
                   label=f"Minimum cosine ({limit:g})")
    ax.axvline(x=median, color="#ff7f0e", linestyle=":", linewidth=1.5,
               label=f"Median ({median:.3f})")

    ax.set_xlabel("Cosine Similarity", fontsize=11)
    ax.set_ylabel("Frequency", fontsize=11)
    ax.set_title(
        f"{title}\nn={len(cosines):,} edges, mean={np.mean(cosines):.3f}, "
        f"median={median:.3f}",
        fontsize=13, fontweight="bold",
    )
    ax.legend(fontsize=9, loc="upper left")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 余弦相似度分布图: {output_path}")
    return True


# ---------- 节点度数分布 ----------

def _plot_degree_distribution(
    G,
    output_path,
    title="Node Degree Distribution",
    figsize=(8, 5),
):
    """
    绘制节点度数分布直方图，标注平均度数。
    度数分布反映网络连通性特征：
    - 大量低度节点 + 少量 hub → scale-free 网络
    - 集中在某一区间 → 均匀网络
    """
    degrees = [d for _, d in G.degree()]
    if not degrees:
        print("    ⚠️ 无度数数据，跳过")
        return

    fig, ax = plt.subplots(figsize=figsize)
    max_deg = max(degrees)
    bins = range(0, max_deg + 2) if max_deg <= 20 else min(30, max_deg)

    ax.hist(degrees, bins=bins, color="#2ca02c", edgecolor="white",
            alpha=0.8, linewidth=0.5)

    avg_deg = np.mean(degrees)
    ax.axvline(x=avg_deg, color="#d62728", linestyle="--", linewidth=1.5,
               label=f"Mean degree ({avg_deg:.1f})")

    ax.set_xlabel("Degree (number of connections)", fontsize=11)
    ax.set_ylabel("Number of Nodes", fontsize=11)
    ax.set_title(
        f"{title}\nn={G.number_of_nodes()} nodes, "
        f"mean={avg_deg:.2f}, max={max_deg}, isolated={degrees.count(0)}",
        fontsize=13, fontweight="bold",
    )
    ax.legend(fontsize=9)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 度数分布图: {output_path}")
    return True


# ---------- FBMN 专用：Pearson 相关性 ----------

def _plot_pearson_r_distribution(
    edges_df,
    output_path,
    title="Pearson Correlation Distribution (FBMN)",
    figsize=(14, 5),
):
    """
    FBMN 专用：样本间强度 Pearson 相关系数分布 + Cosine vs Pearson r 散点图。

    左侧：Pearson r 分布直方图
    右侧：Cosine vs Pearson r 散点图
    """
    if len(edges_df) == 0 or "pearson_r" not in edges_df.columns:
        return
    mask = pearson_mask(edges_df)
    valid_r = edges_df.loc[mask, "pearson_r"].values
    if len(valid_r) == 0:
        print("    ⚠️ 无可计算 Pearson r 的有效边（需样本共用非零值 ≥ 3）")
        return

    fig, axes = plt.subplots(1, 2, figsize=figsize)

    # 左图：直方图
    ax1 = axes[0]
    ax1.hist(valid_r, bins=30, color="#9467bd", edgecolor="white",
             alpha=0.8, linewidth=0.5)
    ax1.axvline(x=0, color="#333333", linestyle="-", linewidth=1)
    minimum = recorded_limit(edges_df, "min_correlation")
    if minimum is not None:
        ax1.axvline(x=minimum, color="#d62728", linestyle="--", linewidth=1, label=f"r = {minimum:g}")
    med = np.median(valid_r)
    ax1.axvline(x=med, color="#ff7f0e", linestyle=":", linewidth=1.5,
                label=f"Median ({med:.3f})")
    ax1.set_xlabel("Pearson r", fontsize=11)
    ax1.set_ylabel("Frequency", fontsize=11)
    ax1.set_title(
        f"Pearson r Distribution\nn={len(valid_r):,} edges, mean={np.mean(valid_r):.3f}",
        fontsize=11, fontweight="bold",
    )
    ax1.legend(fontsize=8)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # 右图：散点图
    ax2 = axes[1]
    if "cosine" in edges_df.columns:
        cos = edges_df.loc[mask, "cosine"].values
        pr = edges_df.loc[mask, "pearson_r"].values
        ax2.scatter(cos, pr, c="#4c72b0", alpha=0.3, s=8, edgecolors="none")
        ax2.set_xlabel("Cosine Similarity", fontsize=11)
        ax2.set_ylabel("Pearson r", fontsize=11)
        ax2.set_title(
            f"Cosine vs Pearson r\nn={len(cos):,} edges",
            fontsize=11, fontweight="bold",
        )
        if minimum is not None:
            ax2.axhline(y=minimum, color="#d62728", linestyle="--", linewidth=1, alpha=0.5)
        cosine_minimum = recorded_limit(edges_df, "min_cosine")
        if cosine_minimum is not None:
            ax2.axvline(x=cosine_minimum, color="#d62728", linestyle="--", linewidth=1, alpha=0.5)
        if minimum is not None and cosine_minimum is not None:
            high = cos >= cosine_minimum
            ax2.text(0.95, 0.95,
                     f"cos ≥ {cosine_minimum:g}, r ≥ {minimum:g}: {(high & (pr >= minimum)).sum()}\n"
                     f"cos ≥ {cosine_minimum:g}, r < {minimum:g}: {(high & (pr < minimum)).sum()}",
                     transform=ax2.transAxes, ha="right", va="top", fontsize=8,
                     bbox=dict(boxstyle="round,pad=0.3", facecolor="white", alpha=0.8))
        ax2.spines["top"].set_visible(False)
        ax2.spines["right"].set_visible(False)

    fig.suptitle(title, fontsize=13, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Pearson 相关性图: {output_path}")
    return True


# ---------- MolNetEnhancer 专用：化学类别分布 ----------

def _plot_chemical_class_distribution(
    nodes_df,
    output_path,
    title="Chemical Class Distribution (MolNetEnhancer)",
    category_col="chemical_category",
    figsize=(12, 6),
):
    """
    MolNetEnhancer 专用：化学类别饼图 + 柱状图（区分直接注释 vs 传播注释）。

    左侧：饼图 — 各类别占比
    右侧：柱状图 — 各类别绝对数量，深浅色区分注释来源
    """
    if category_col not in nodes_df.columns:
        print(f"    ⚠️ 节点表缺少 '{category_col}' 列，跳过化学类别分布图")
        return

    cat_counts = Counter(nodes_df[category_col].dropna().values)
    if not cat_counts:
        print("    ⚠️ 无有效化学类别数据")
        return

    sorted_cats = sorted(cat_counts.items(), key=lambda x: (x[0] == "unknown", -x[1]))
    labels = [c[0] for c in sorted_cats]
    sizes = [c[1] for c in sorted_cats]
    colors = [CHEM_CLASS_PALETTE.get(lbl, "#bdbdbd") for lbl in labels]

    fig, axes = plt.subplots(1, 2, figsize=figsize)

    # --- 左图：饼图 ---
    ax1 = axes[0]
    total = sum(sizes)
    threshold_pct = 2.0
    main_labels, main_sizes, main_colors = [], [], []
    other_size = 0
    for lbl, s, c in zip(labels, sizes, colors):
        if s / total * 100 >= threshold_pct:
            main_labels.append(f"{lbl}\n({s}, {s / total * 100:.1f}%)")
            main_sizes.append(s)
            main_colors.append(c)
        else:
            other_size += s
    if other_size > 0:
        main_labels.append(f"Other ({other_size}, {other_size / total * 100:.1f}%)")
        main_sizes.append(other_size)
        main_colors.append("#d9d9d9")

    ax1.pie(
        main_sizes, labels=main_labels, colors=main_colors,
        autopct="", startangle=90, pctdistance=0.75,
        textprops={"fontsize": 7},
    )
    ax1.set_title(f"Chemical Class Composition\n(n={total} nodes)",
                  fontsize=12, fontweight="bold")

    # --- 右图：柱状图（直接 vs 传播）---
    ax2 = axes[1]
    direct, propagated = classification_sources(nodes_df)
    direct_counts = Counter(nodes_df.loc[direct, category_col])
    prop_counts = Counter(nodes_df.loc[propagated, category_col])

    top_n = min(15, len(sorted_cats))
    plot_cats = sorted_cats[:top_n]
    x_labels = [c[0] for c in plot_cats]
    direct_vals = [direct_counts.get(c[0], 0) for c in plot_cats]
    prop_vals = [prop_counts.get(c[0], 0) for c in plot_cats]

    x = range(len(x_labels))
    ax2.bar(x, direct_vals, 0.6, color="#4c72b0", label="Direct annotation",
            edgecolor="white", linewidth=0.5)
    ax2.bar(x, prop_vals, 0.6, bottom=direct_vals, color="#f0ad4e",
            label="Propagated", edgecolor="white", linewidth=0.5)

    for i, (d, p) in enumerate(zip(direct_vals, prop_vals)):
        total_bar = d + p
        if total_bar > 0:
            ax2.text(i, total_bar + max(1, max(direct_vals + prop_vals or [0])) * 0.02,
                     str(total_bar), ha="center", va="bottom", fontsize=7)

    ax2.set_xticks(list(x))
    ax2.set_xticklabels(x_labels, rotation=45, ha="right", fontsize=7)
    ax2.set_ylabel("Number of Nodes", fontsize=11)
    ax2.set_title("Chemical Class by Annotation Type", fontsize=12, fontweight="bold")
    ax2.legend(fontsize=9, loc="upper right")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(title, fontsize=14, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 化学类别分布图: {output_path}")
    return True


# ---------- MS2LDA 专用：Mass2Motif 碎片图 ----------

def _plot_mass2motif_top_fragments(
    motif_df,
    output_path,
    title="Top Mass2Motifs — Fragment & Neutral Loss Patterns",
    top_motifs=9,
    top_frags_per_motif=15,
    precursor_mz_values=None,
    figsize=(18, 16),
):
    """Plot only fragments and losses recorded by MS2LDA, each scaled separately."""
    if motif_df is None or motif_df.empty or "top_fragments" not in motif_df:
        return
    panels = []
    for _, row in motif_df.head(top_motifs).iterrows():
        frags = motif_peaks(row["top_fragments"])[:top_frags_per_motif]
        losses = motif_peaks(row.get("top_losses"))
        if frags or losses:
            panels.append((row, frags, losses))
    n_show = len(panels)
    if not n_show:
        return
    has_losses = any(losses for _, _, losses in panels)
    n_cols = min(n_show, 3)
    n_rows = int(np.ceil(n_show / n_cols))
    fig, axes = plt.subplots(n_rows, n_cols, figsize=figsize)
    axes = np.atleast_1d(axes).ravel()

    for idx, (row, frags, losses) in enumerate(panels):
        ax = axes[idx]
        for peaks, sign, color in [(frags, 1, "#c0392b"), (losses, -1, "#27ae60")]:
            for rank, (mass, prob) in enumerate(peaks):
                height = prob / peaks[0][1]
                ax.vlines(mass, 0, sign * height, color=color,
                          linewidth=max(0.8, height * 4), alpha=max(0.5, height))
                if rank < 3:
                    ax.annotate(f"{mass:.2f}", xy=(mass, sign * height),
                                xytext=(0, 6 * sign), textcoords="offset points",
                                va="bottom" if sign > 0 else "top", fontsize=5.5,
                                ha="center", rotation=90, color=color)
        ax.axhline(y=0, color="#333333", linewidth=0.8)
        caption = str(row["motif_id"])
        if pd.notna(row.get("total_load")):
            caption += f"  load={row['total_load']:.1f}"
        if pd.notna(row.get("n_top_spectra")):
            caption += f", representative spectra={row['n_top_spectra']}"
        ax.set_title(caption, fontsize=7, fontweight="bold")
        ax.set_xlabel("m/z or Δm/z (Da)" if has_losses else "m/z", fontsize=6)
        ax.set_ylabel("↑ frag  ↓ loss" if has_losses else "↑ frag", fontsize=6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(labelsize=5.5)
        ax.set_ylim(-1.28 if has_losses else -0.05, 1.28)
        if idx == 0:
            from matplotlib.lines import Line2D
            legend = [Line2D([0], [0], color="#c0392b", lw=2, label="Fragment ions")]
            if has_losses:
                legend.append(Line2D([0], [0], color="#27ae60", lw=2, label="Neutral losses"))
            ax.legend(handles=legend, fontsize=5.5, loc="upper left")

    for idx in range(n_show, len(axes)):
        axes[idx].set_visible(False)

    fig.suptitle(
        f"{title}\n{n_show} Mass2Motifs — Fragment ions (red↑)" + (" & neutral losses (green↓)" if has_losses else ""),
        fontsize=14, fontweight="bold", y=1.01,
    )
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Mass2Motif 碎片图 (mirror plot): {output_path}")
    return True


# ---------- MS2LDA 专用：谱图-Motif 关联热图 ----------

def _plot_motif_spectrum_association_heatmap(
    spectra_motif_scores_csv,
    output_path,
    title="Spectrum–Mass2Motif Association",
    top_spectra=50,
    top_motifs=20,
    figsize=(16, 10),
):
    """
    MS2LDA 专用：谱图 × Mass2Motif 关联概率热图。

    行 = top 谱图（按 motif 总得分排序），列 = top motif（按总载荷排序）。
    颜色深浅 = P(motif | spectrum)。
    """
    if not os.path.isfile(spectra_motif_scores_csv):
        print(f"    ⚠️ 谱图-Motif 分数文件未找到: {spectra_motif_scores_csv}")
        return

    sm_df = pd.read_csv(spectra_motif_scores_csv, dtype=str)
    sm_df = sm_df.set_index(sm_df.columns[0], verify_integrity=True)
    if sm_df.empty:
        return

    motif_cols = [c for c in sm_df.columns if c.startswith("Motif_")]
    if not motif_cols:
        return
    sm_df[motif_cols] = sm_df[motif_cols].apply(pd.to_numeric, errors="raise")
    motif_sums = sm_df[motif_cols].sum(axis=0).sort_values(ascending=False)
    top_m_cols = motif_sums.head(top_motifs).index.tolist()

    sm_df["_score"] = sm_df[top_m_cols].sum(axis=1)
    top_s_df = sm_df.nlargest(top_spectra, "_score")
    sm_df.drop(columns=["_score"], inplace=True, errors="ignore")

    data = top_s_df[top_m_cols].values

    fig, ax = plt.subplots(figsize=figsize)
    im = ax.imshow(data, aspect="auto", cmap="YlOrRd", interpolation="nearest")
    ax.set_xticks(range(len(top_m_cols)))
    ax.set_xticklabels([c.replace("Motif_", "M") for c in top_m_cols],
                       rotation=90, fontsize=6)
    ax.set_yticks(range(min(top_spectra, len(top_s_df))))
    ax.set_yticklabels(top_s_df.index[:top_spectra], fontsize=5)
    ax.set_xlabel("Mass2Motif", fontsize=11)
    ax.set_ylabel("Feature / Spectrum", fontsize=11)
    ax.set_title(
        f"{title}\n{min(top_spectra, len(top_s_df))} spectra × {len(top_m_cols)} motifs",
        fontsize=13, fontweight="bold",
    )
    cbar = fig.colorbar(im, ax=ax, shrink=0.8)
    cbar.set_label("P(motif | spectrum)", fontsize=9)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Motif 关联热图: {output_path}")
    return True


# ---------- 前体质量差分布（GNPS / FBMN 共用）----------

# 常见化学变换对应的 Δm/z（用于标注）
KNOWN_TRANSFORMATIONS = {
    # 甲基化/去甲基化
    "±CH₂": 14.0157,
    # 羟基化
    "±O": 15.9949,
    # 氨失
    "−NH₃": 17.0265,
    # 水失
    "−H₂O": 18.0106,
    # CO 失
    "−CO": 27.9949,
    # CO₂ 失
    "−CO₂": 43.9898,
    # 甲酸失
    "−HCOOH": 46.0055,
    # 乙酸失
    "−CH₃COOH": 60.0211,
    # 甘氨酸
    "±C₂H₃NO": 57.0215,
    # 丙氨酸
    "±C₃H₅NO": 71.0371,
    # 硫酸化
    "±SO₃": 79.9568,
    # 磷酸化
    "±H₃PO₄": 97.9769,
    # 半胱氨酸
    "±C₃H₅NOS": 103.0092,
    # 己糖（葡萄糖/半乳糖）
    "±Hexose": 162.0528,
    # 脱氧己糖（鼠李糖/岩藻糖）
    "±Deoxyhexose": 146.0579,
    # 戊糖
    "±Pentose": 132.0423,
    # 葡萄糖醛酸
    "±GlcA": 176.0321,
    # 丙二酰
    "±Malonyl": 86.0004,
    # 乙酰基
    "±Acetyl": 42.0106,
    # 香豆酰
    "±Coumaroyl": 146.0368,
    # 咖啡酰
    "±Caffeoyl": 162.0317,
    # 阿魏酰
    "±Feruloyl": 176.0473,
    # 二糖
    "±Disaccharide": 324.1056,
    # 谷胱甘肽
    "±Glutathione": 305.0682,
    # 牛磺酸
    "±Taurine": 107.0035,
    # 肉碱
    "±Carnitine": 161.1049,
}


def _plot_precursor_mass_difference(
    G,
    output_path,
    title="Precursor Mass Difference Distribution",
    figsize=(14, 6),
):
    """
    绘制连接节点间前体离子质量差（Δm/z）分布直方图。

    质量差反映了可能的化学变换关系（如糖基化 +162 Da、甲基化 +14 Da 等），
    是 GNPS 分子网络分析中识别代谢物结构关联的重要手段。

    标注已知的常见化学变换位置，帮助快速识别数据中的主要代谢转化模式。
    """
    mass_diffs = []
    for u, v in G.edges():
        mz_u = G.nodes[u].get("precursor_mz")
        mz_v = G.nodes[v].get("precursor_mz")
        if mz_u and mz_v and mz_u > 0 and mz_v > 0:
            mass_diffs.append(abs(mz_u - mz_v))

    try:
        mass_diffs = np.asarray(displayed_mass_differences(mass_diffs))
    except ValueError as exc:
        print(f"跳过质量差图：{exc}")
        return

    fig, axes = plt.subplots(1, 2, figsize=figsize)

    # --- 左图：全范围直方图 ---
    ax1 = axes[0]
    ax1.hist(mass_diffs, bins=60, color="#4c72b0", edgecolor="white",
             alpha=0.8, linewidth=0.5)
    ax1.set_xlabel("Δm/z (Da)", fontsize=11)
    ax1.set_ylabel("Frequency", fontsize=11)
    ax1.set_title(
        f"Precursor Mass Differences\nn={len(mass_diffs)} edges, "
        f"median={np.median(mass_diffs):.2f} Da",
        fontsize=11, fontweight="bold",
    )
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # --- 右图：标注已知化学变换 ---
    ax2 = axes[1]
    # 找到数据范围内的已知变换
    nearby_transforms = {}
    for name, delta in KNOWN_TRANSFORMATIONS.items():
        if 0 <= delta <= mass_diffs.max():
            count = ((mass_diffs >= delta - 0.5) & (mass_diffs <= delta + 0.5)).sum()
            if count > 0:
                nearby_transforms[name] = (delta, count)

    # 按 Δm/z 排序的 top 转换
    sorted_transforms = sorted(nearby_transforms.items(),
                               key=lambda x: x[1][1], reverse=True)[:15]

    ax2.hist(mass_diffs, bins=80, color="#888888", edgecolor="white",
             alpha=0.3, linewidth=0.3)
    ax2.set_xlabel("Δm/z (Da)", fontsize=11)
    ax2.set_ylabel("Frequency", fontsize=11)
    ax2.set_title(
        "Annotated with Known Transformations",
        fontsize=11, fontweight="bold",
    )

    colors_transform = plt.cm.tab10.colors
    y_max = np.histogram(mass_diffs, bins=80)[0].max()
    for i, (name, (delta, count)) in enumerate(sorted_transforms):
        color = colors_transform[i % len(colors_transform)]
        ax2.axvline(x=delta, color=color, linestyle="--", linewidth=1.2, alpha=0.8)
        ax2.annotate(
            f"  {name}\n  ({delta:.1f} Da, n={count})",
            xy=(delta, y_max * 0.95),
            xytext=(delta + 5, y_max * (0.95 - i * 0.07)),
            fontsize=6, color=color,
            arrowprops=dict(arrowstyle="->", color=color, lw=0.5),
        )

    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(title, fontsize=13, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 前体质量差分布图: {output_path}")
    return True


# ---------- FBMN 专用：样本组强度对比 ----------

def _plot_fbmn_group_intensity(
    G,
    output_path,
    title="FBMN — Group Intensity Comparison",
    top_families=8,
    figsize=(14, 8),
):
    """Display every recorded biological group, ranked by range across groups."""
    stats = fbmn_group_stats(pd.DataFrame([a for _, a in G.nodes(data=True)]), top_families)
    if stats.empty:
        print("缺少可比较的家族组强度，跳过组间对比图")
        return
    families = stats.drop_duplicates("molecular_family")
    n_fams = len(families)
    group_keys = sorted(stats.group.unique())
    width = min(0.35, 0.8 / len(group_keys))
    x = np.arange(n_fams)
    fig, ax = plt.subplots(figsize=figsize)
    for i, group in enumerate(group_keys):
        part = stats[stats.group == group]
        offset = (i - (len(group_keys) - 1) / 2) * width
        color = ["#4c72b0", "#c44e52"][i] if len(group_keys) == 2 else plt.cm.tab20(i % 20)
        ax.bar(part["rank"] + offset, part.mean_intensity, width, yerr=part.std_intensity,
               color=color, alpha=0.85, edgecolor="white", linewidth=0.5, capsize=3,
               label=group, error_kw={"linewidth": 0.8})
    if len(group_keys) == 2:
        for i, pair in stats.groupby("rank"):
            first, second = pair.mean_intensity
            if min(first, second) > 0 and first != second:
                ratio = second / first
                ax.annotate(f"FC={ratio:.3g}",
                            (i, (pair.mean_intensity + pair.std_intensity).max()),
                            xytext=(0, 4), textcoords="offset points", ha="center", fontsize=7,
                            color="#c44e52" if ratio > 1 else "#4c72b0")
    family_labels = [f"{r.molecular_family}\n(n={r.size})" for r in families.itertuples()]
    ax.set_xticks(x)
    ax.set_xticklabels(family_labels, fontsize=7)
    ax.set_ylabel("Mean Intensity", fontsize=11)
    ax.set_xlabel("Molecular Family", fontsize=11)
    ax.set_title(
        f"{title}\nTop {n_fams} families by group difference, "
        f"{len(group_keys)} groups" + (f" (FC: {group_keys[1]} / {group_keys[0]})" if len(group_keys) == 2 else ""),
        fontsize=12, fontweight="bold",
    )
    ax.legend(fontsize=9, loc="upper right")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ FBMN 组强度对比图: {output_path}")
    return True


# ---------- MS2LDA 专用：Mass2Motif 总览 ----------

def _plot_mass2motif_overview(
    motif_df,
    output_path,
    title="Mass2Motif Overview — Load & Spectrum Coverage",
    top_motifs=30,
    figsize=(14, 6),
):
    """
    MS2LDA 专用：Mass2Motif 总览柱状图。

    展示 top N Motif 的 total_load（所有谱图中的累计概率质量），
    颜色表示代表谱图数 (n_top_spectra)，帮助快速识别
    最重要的、广泛存在的亚结构模式。
    """
    if motif_df is None or len(motif_df) == 0:
        print("    ⚠️ 无 Mass2Motif 数据，跳过总览图")
        return

    show_n = min(top_motifs, len(motif_df))
    sub = motif_df.head(show_n).copy()
    # 反转使最大的在顶部
    sub = sub.iloc[::-1]

    fig, ax = plt.subplots(figsize=figsize)

    loads = sub["total_load"].values
    n_spec = sub["n_top_spectra"].values
    motif_ids = [row["motif_id"].replace("Motif_", "M")
                 for _, row in sub.iterrows()]

    # 按 n_top_spectra 着色
    norm = plt.Normalize(vmin=n_spec.min(), vmax=n_spec.max())
    cmap = plt.cm.YlOrRd
    colors_bar = cmap(norm(n_spec))

    ax.barh(range(len(sub)), loads, color=colors_bar,
            edgecolor="white", linewidth=0.5)

    # 数值标注
    for i, (load, nsp) in enumerate(zip(loads, n_spec)):
        ax.text(load + loads.max() * 0.01, i,
                f"load={load:.1f}, top N={nsp}",
                va="center", fontsize=6)

    ax.set_yticks(range(len(sub)))
    ax.set_yticklabels(motif_ids, fontsize=7)
    ax.set_xlabel("Total Load (sum of P(motif | spectrum))", fontsize=11)
    ax.set_title(
        f"{title}\nTop {show_n} Mass2Motifs by total load "
        f"({len(motif_df)} total, {motif_df['n_top_spectra'].gt(0).sum()} active)",
        fontsize=12, fontweight="bold",
    )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    # colorbar
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, shrink=0.6)
    cbar.set_label("N representative spectra", fontsize=9)

    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Mass2Motif 总览图: {output_path}")
    return True


# ---------- MS2LDA 专用：Motif-谱图关联网络图 ----------

def _plot_mass2motif_network(
    motif_df,
    spectra_motif_scores_csv,
    output_path,
    title="Mass2Motif–Spectrum Association Network",
    top_motifs=15,
    score_threshold=0.1,
    figsize=(16, 12),
):
    """
    MS2LDA 专用：Mass2Motif × 谱图 的关联网络图。

    圆形节点 = Mass2Motif（大小 ∝ total_load，颜色 = 不同 motif）
    方形节点 = 谱图（小方块，仅显示与 top motif 有强关联的）
    边 = P(motif | spectrum) > score_threshold

    这个可视化帮助理解哪些谱图共享哪些亚结构模式。
    """
    if motif_df is None or len(motif_df) == 0:
        print("    ⚠️ 无 Mass2Motif 数据，跳过网络图")
        return
    if not spectra_motif_scores_csv or not os.path.isfile(spectra_motif_scores_csv):
        print("    ⚠️ 谱图-Motif 分数文件未找到，跳过网络图")
        return

    sm_df = pd.read_csv(spectra_motif_scores_csv, dtype=str)
    sm_df = sm_df.set_index(sm_df.columns[0], verify_integrity=True)
    if sm_df.empty:
        return

    motif_cols = [c for c in sm_df.columns if c.startswith("Motif_")]
    if not motif_cols:
        return

    # 选出 top motifs
    top_motif_ids = motif_df.head(top_motifs)["motif_id"].tolist()
    # 确保列名匹配
    valid_motif_cols = [c for c in motif_cols if c in top_motif_ids]
    if not valid_motif_cols:
        return

    # 找出与这些 motif 有强关联的谱图
    sm_sub = sm_df[valid_motif_cols].apply(pd.to_numeric, errors="raise")
    sm_sub["_max_score"] = sm_sub.max(axis=1)
    active_spectra = sm_sub[sm_sub["_max_score"] >= score_threshold]

    if len(active_spectra) == 0:
        print(f"    ⚠️ 无谱图满足 score ≥ {score_threshold}，跳过网络图")
        return

    # 限制节点数
    max_spectra = 100
    if len(active_spectra) > max_spectra:
        active_spectra = active_spectra.nlargest(max_spectra, "_max_score")

    # 构建 bipartite 网络布局
    motif_nodes = []
    spectrum_nodes = []
    pos = {}

    # Motif 节点分布在大圆上
    n_m = len(valid_motif_cols)
    radius_m = 1.5
    for i, mcol in enumerate(valid_motif_cols):
        angle = 2 * np.pi * i / n_m - np.pi / 2
        node_id = f"motif:{mcol}"
        motif_nodes.append(node_id)
        pos[node_id] = (radius_m * np.cos(angle), radius_m * np.sin(angle))

    # 谱图节点分布在更大的圆上
    n_s = len(active_spectra)
    radius_s = 3.5
    for i, spec_id in enumerate(active_spectra.index):
        angle = 2 * np.pi * i / n_s - np.pi / 2
        node_id = f"spec:{spec_id}"
        spectrum_nodes.append(node_id)
        pos[node_id] = (radius_s * np.cos(angle), radius_s * np.sin(angle))

    fig, ax = plt.subplots(figsize=figsize)

    # 计算 motif 节点大小
    motif_loads = {}
    for mcol in valid_motif_cols:
        motif_id = mcol
        match = motif_df[motif_df["motif_id"] == motif_id]
        if len(match) > 0:
            motif_loads[motif_id] = match.iloc[0]["total_load"]
        else:
            motif_loads[motif_id] = 1
    max_load = max(motif_loads.values()) if motif_loads else 1

    # 绘制边（从谱图到 motif）
    edge_count = 0
    for spec_idx, spec_id in enumerate(active_spectra.index):
        spec_node = f"spec:{spec_id}"
        for mcol in valid_motif_cols:
            score = active_spectra.loc[spec_id, mcol]
            if score >= score_threshold:
                motif_node = f"motif:{mcol}"
                alpha = max(0.1, min(0.6, score * 0.8))
                ax.plot([pos[spec_node][0], pos[motif_node][0]],
                        [pos[spec_node][1], pos[motif_node][1]],
                        color="#aaaaaa", alpha=alpha, linewidth=0.3, zorder=1)
                edge_count += 1

    # 绘制谱图节点（小方块）
    spec_x = [pos[n][0] for n in spectrum_nodes]
    spec_y = [pos[n][1] for n in spectrum_nodes]
    ax.scatter(spec_x, spec_y, c="#4c72b0", s=15, marker="s",
               alpha=0.6, edgecolors="none", zorder=2, label="Spectra")

    # 绘制 motif 节点（圆）
    motif_colors = plt.cm.Set3.colors
    for i, mcol in enumerate(valid_motif_cols):
        node_id = f"motif:{mcol}"
        size = max(80, min(800, motif_loads.get(mcol, 1) / max_load * 600))
        motif_label = mcol.replace("Motif_", "M")
        ax.scatter(pos[node_id][0], pos[node_id][1],
                   c=[motif_colors[i % len(motif_colors)]],
                   s=size, marker="o", alpha=0.9, edgecolors="white",
                   linewidths=1, zorder=3)
        ax.annotate(motif_label, xy=pos[node_id], fontsize=6,
                    ha="center", va="center", fontweight="bold")

    ax.set_title(
        f"{title}\n{len(valid_motif_cols)} motifs, {len(spectrum_nodes)} spectra, "
        f"{edge_count} edges (score ≥ {score_threshold})",
        fontsize=12, fontweight="bold",
    )
    ax.legend(fontsize=8, loc="upper left")
    ax.axis("equal")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    Path(output_path).with_name("motif_network_display.json").write_text(json.dumps({
        "motifs": valid_motif_cols, "spectra": active_spectra.index.tolist(),
        "score_threshold": score_threshold,
    }, allow_nan=False), encoding="utf-8")
    print(f"    ✅ Motif-谱图关联网络图: {output_path}")
    return True


# ---------- MolNetEnhancer 专用：分子家族化学一致性 ----------

def _plot_family_chemical_consensus(
    nodes_df,
    G,
    output_path,
    title="Molecular Family Chemical Consensus (MolNetEnhancer)",
    top_families=12,
    figsize=(16, 8),
):
    """
    MolNetEnhancer 专用：top 分子家族的化学类别堆叠柱状图。

    每个柱子 = 一个分子家族，颜色 = 化学类别，高度 = 节点数。
    在柱顶标注共识类别比例（类似 MolNetEnhancer 的 CF_subclass_score）。

    这个可视化直接对应 MolNetEnhancer 的核心输出——
    展示每个分子家族中化学分类的一致程度。
    """
    if nodes_df is None or len(nodes_df) == 0:
        print("    ⚠️ 无节点数据，跳过化学一致性图")
        return

    if "chemical_category" not in nodes_df.columns:
        print("    ⚠️ 缺少 chemical_category 列")
        return

    # 按家族聚合
    family_col = "molecular_family" if "molecular_family" in nodes_df.columns else None
    if family_col is None:
        print("    ⚠️ 缺少 molecular_family 列")
        return

    # 排除 singletons
    families_data = {}
    for _, row in nodes_df.iterrows():
        fam = row[family_col]
        if fam == "singleton" or pd.isna(fam):
            continue
        cat = row.get("chemical_category", "unknown")
        if pd.isna(cat):
            cat = "unknown"
        families_data.setdefault(fam, {}).setdefault(cat, 0)
        families_data[fam][cat] += 1

    if not families_data:
        print("    ⚠️ 无有效分子家族数据")
        return

    # 按家族大小排序，取 top
    fam_sizes = {fam: sum(cats.values()) for fam, cats in families_data.items()}
    sorted_fams = sorted(fam_sizes, key=fam_sizes.get, reverse=True)[:top_families]

    # 收集所有出现的类别
    all_cats = set()
    for fam in sorted_fams:
        all_cats.update(families_data[fam].keys())
    all_cats = sorted(all_cats, key=lambda c: (
        c == "unknown",
        -sum(families_data.get(fam, {}).get(c, 0) for fam in sorted_fams)
    ))

    fig, ax = plt.subplots(figsize=figsize)

    x = np.arange(len(sorted_fams))
    bar_width = 0.7
    bottom = np.zeros(len(sorted_fams))

    for cat in all_cats:
        vals = [families_data[fam].get(cat, 0) for fam in sorted_fams]
        color = CHEM_CLASS_PALETTE.get(cat, "#bdbdbd")
        ax.bar(x, vals, bar_width, bottom=bottom, color=color,
               edgecolor="white", linewidth=0.5, label=cat)
        bottom += np.array(vals)

    # 分类色块包括传播结果。柱顶仅显示 B 在传播前记录的 class 层级共识。
    if {"family_chemical_class", "family_class_consensus_score"} <= set(nodes_df):
        for i, fam in enumerate(sorted_fams):
            records = nodes_df.loc[nodes_df[family_col] == fam,
                                   ["family_chemical_class", "family_class_consensus_score"]].drop_duplicates()
            if len(records) != 1:
                print(f"家族 {fam} 的共识记录不一致，省略分数")
                continue
            label, score = records.iloc[0]
            if pd.notna(label) and str(label).strip().lower() not in ("unknown", "") and pd.notna(score):
                if not 0 <= float(score) <= 1:
                    raise ValueError(f"家族 {fam} 共识分数无效")
                ax.text(i, fam_sizes[fam] + max(fam_sizes.values()) * 0.02,
                        f"class score={float(score):.2f}\n({label})",
                        ha="center", fontsize=6, fontweight="bold", color="#333333")

    family_labels = [f"{fam}\n(n={fam_sizes[fam]})" for fam in sorted_fams]
    ax.set_xticks(x)
    ax.set_xticklabels(family_labels, fontsize=7)
    ax.set_ylabel("Number of Nodes", fontsize=11)
    ax.set_xlabel("Molecular Family", fontsize=11)
    ax.set_title(
        f"{title}\nTop {len(sorted_fams)} families, "
        f"{len(all_cats)} chemical classes",
        fontsize=12, fontweight="bold",
    )
    ax.legend(fontsize=7, loc="upper right", ncol=2)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 分子家族化学一致性图: {output_path}")
    return True


# ---------- MolNetEnhancer 专用：注释传播总结 ----------

def _plot_annotation_propagation_summary(
    nodes_df,
    output_path,
    title="Annotation Propagation Summary (MolNetEnhancer)",
    figsize=(14, 6),
):
    """
    MolNetEnhancer 专用：注释传播总结图。

    左侧饼图：direct annotation vs propagated vs unknown 的占比。
    右侧柱状图：每个化学类别的注释来源分解（direct vs propagated）。

    对应 MolNetEnhancer 官方输出中的 annotation coverage 统计。
    """
    if nodes_df is None or len(nodes_df) == 0:
        print("    ⚠️ 无节点数据")
        return

    if "chemical_category" not in nodes_df.columns:
        print("    ⚠️ 缺少 chemical_category 列")
        return

    fig, axes = plt.subplots(1, 2, figsize=figsize)

    # --- 左图：注释来源饼图 ---
    ax1 = axes[0]
    total = len(nodes_df)

    direct, propagated = classification_sources(nodes_df)
    n_direct = int(direct.sum())
    n_propagated = int(propagated.sum())
    n_unknown = total - n_direct - n_propagated

    pie_sizes = []
    pie_labels = []
    pie_colors = []
    if n_direct > 0:
        pie_sizes.append(n_direct)
        pie_labels.append(f"Direct annotation\n({n_direct}, {n_direct/total*100:.1f}%)")
        pie_colors.append("#2ca02c")
    if n_propagated > 0:
        pie_sizes.append(n_propagated)
        pie_labels.append(f"Propagated\n({n_propagated}, {n_propagated/total*100:.1f}%)")
        pie_colors.append("#ff7f0e")
    if n_unknown > 0:
        pie_sizes.append(n_unknown)
        pie_labels.append(f"Unknown\n({n_unknown}, {n_unknown/total*100:.1f}%)")
        pie_colors.append("#bdbdbd")

    if pie_sizes:
        ax1.pie(pie_sizes, labels=pie_labels, colors=pie_colors,
                startangle=90, textprops={"fontsize": 8})
    ax1.set_title(
        f"Annotation Coverage\nn={total} total nodes",
        fontsize=12, fontweight="bold",
    )

    # --- 右图：按类别分解 ---
    ax2 = axes[1]
    cat_direct = Counter(nodes_df.loc[direct, "chemical_category"])
    cat_prop = Counter(nodes_df.loc[propagated, "chemical_category"])

    # 合并所有类别，按总数排序
    all_cats_set = set(list(cat_direct.keys()) + list(cat_prop.keys()))
    cat_totals = {c: cat_direct.get(c, 0) + cat_prop.get(c, 0) for c in all_cats_set}
    sorted_cats = sorted(cat_totals, key=cat_totals.get, reverse=True)
    top_cats = sorted_cats[:12]

    x = np.arange(len(top_cats))
    bar_w = 0.6
    direct_vals = [cat_direct.get(c, 0) for c in top_cats]
    prop_vals = [cat_prop.get(c, 0) for c in top_cats]

    ax2.bar(x, direct_vals, bar_w, color="#2ca02c", label="Direct",
            edgecolor="white", linewidth=0.5)
    ax2.bar(x, prop_vals, bar_w, bottom=direct_vals, color="#ff7f0e",
            label="Propagated", edgecolor="white", linewidth=0.5)

    for i, (d, p) in enumerate(zip(direct_vals, prop_vals)):
        if d + p > 0:
            ax2.text(i, d + p + max(1, max(direct_vals + prop_vals or [0])) * 0.02,
                     str(d + p), ha="center", fontsize=7)

    ax2.set_xticks(x)
    ax2.set_xticklabels(top_cats, rotation=45, ha="right", fontsize=7)
    ax2.set_ylabel("Number of Nodes", fontsize=11)
    ax2.set_title(
        "Annotation Source by Chemical Class",
        fontsize=12, fontweight="bold",
    )
    ax2.legend(fontsize=9)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(title, fontsize=13, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 注释传播总结图: {output_path}")
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# 统一入口函数
# ═══════════════════════════════════════════════════════════════════════════════

def generate_network_figures(
    method,
    output_dir,
    G=None,
    edges_df=None,
    nodes_df=None,
    motif_df=None,
    spectra_motif_scores_csv=None,
    color_by="molecular_family",
    title_prefix="",
    group_map=None,
    precursor_mz_values=None,
):
    """
    根据网络分析方法类型，生成对应的全套出版物级图表。

    统一入口，根据 method 参数调用适当的绘图函数组合。

    Parameters
    ----------
    method : str
        "gnps", "fbmn", "ms2lda", "molnetenhancer"
    output_dir : str
        输出目录，所有 PNG 文件保存在此目录下。
    G : nx.Graph, optional
        NetworkX 图对象（gnps/fbmn/molnetenhancer 需要）。
    edges_df : pd.DataFrame, optional
        边表（需包含 cosine 列）。
    nodes_df : pd.DataFrame, optional
        节点表（molnetenhancer 需 chemical_category 列）。
    motif_df : pd.DataFrame, optional
        Mass2Motif 详情表（ms2lda 需要）。
    spectra_motif_scores_csv : str, optional
        谱图-Motif 分数路径（ms2lda 需要）。
    color_by : str
        节点着色属性名，默认 "molecular_family"。
    title_prefix : str
        标题前缀，如 "GNPS"、"FBMN"。
    group_map : dict or None
        样本到分组的映射 {sample_name: group_name}（fbmn 需要）。
    precursor_mz_values : 旧调用参数，绘图只读取实际记录的 top_losses。
    """
    os.makedirs(output_dir, exist_ok=True)

    print(f"\n{'=' * 60}")
    print(f"  📊 生成 {title_prefix or method.upper()} 网络分析图表...")
    print(f"{'=' * 60}")

    generated, skipped = [], []

    def emit(plot, filename, label, *inputs, **options):
        ok = plot(*inputs, output_path=os.path.join(output_dir, filename),
                  title=f"{title_prefix} — {label}", **options)
        (generated if ok else skipped).append(filename)

    if G is not None and G.number_of_nodes():
        if method == "molnetenhancer" and nodes_df is not None and {"feature_id", "molecular_family"} <= set(nodes_df):
            # Enhancement builds a fresh graph carrying only newly added properties.
            G = G.copy()
            for column in ("molecular_family", "precursor_mz"):
                if column in nodes_df:
                    values = nodes_df.set_index(nodes_df.feature_id.astype(str))[column].dropna()
                    nx.set_node_attributes(G, values.to_dict(), column)
        emit(_plot_network_topology, "network_topology.png", "Network Topology", G, color_by=color_by)
        emit(_plot_family_size_distribution, "family_size_distribution.png", "Molecular Family Size Distribution", G)
        if G.number_of_edges():
            emit(_plot_degree_distribution, "degree_distribution.png", "Node Degree Distribution", G)
            emit(_plot_precursor_mass_difference, "precursor_mass_diff.png", "Precursor Mass Differences", G)
        else:
            skipped.extend(["degree_distribution.png", "precursor_mass_diff.png"])
    if edges_df is not None and "cosine" in edges_df:
        emit(_plot_cosine_distribution, "cosine_distribution.png", "Cosine Similarity Distribution", edges_df)
    if method == "fbmn":
        if edges_df is not None and "pearson_r" in edges_df:
            emit(_plot_pearson_r_distribution, "pearson_distribution.png", "Pearson Correlation (FBMN)", edges_df)
        if G is not None:
            emit(_plot_fbmn_group_intensity, "fbmn_group_intensity.png", "Group Intensity Comparison", G)
    if method == "ms2lda":
        emit(_plot_mass2motif_overview, "mass2motif_overview.png", "Mass2Motif Load Overview", motif_df)
        emit(_plot_mass2motif_top_fragments, "mass2motif_fragments.png", "Mass2Motif Fragment & Neutral Loss Patterns", motif_df)
        if spectra_motif_scores_csv:
            emit(_plot_motif_spectrum_association_heatmap, "motif_spectrum_heatmap.png",
                 "Spectrum–Motif Association", spectra_motif_scores_csv)
        else:
            skipped.append("motif_spectrum_heatmap.png")
        emit(_plot_mass2motif_network, "mass2motif_network.png", "Motif–Spectrum Network",
             motif_df, spectra_motif_scores_csv)
    if method == "molnetenhancer" and nodes_df is not None and not nodes_df.empty:
        emit(_plot_chemical_class_distribution, "chemical_class_distribution.png", "Chemical Class Distribution", nodes_df)
        emit(_plot_family_chemical_consensus, "family_chemical_consensus.png", "Family Chemical Consensus", nodes_df, G)
        emit(_plot_annotation_propagation_summary, "annotation_propagation_summary.png",
             "Annotation Propagation Summary", nodes_df)

    print(f"本次生成 {len(generated)} 张图，跳过 {len(skipped)} 张。输出目录 {output_dir}")
    if skipped:
        print("跳过 " + ", ".join(skipped))
    print(f"{'=' * 60}\n")


# ═══════════════════════════════════════════════════════════════════════════════
# 输入文件匹配 — 大小写不敏感匹配
# ═══════════════════════════════════════════════════════════════════════════════

def glob_ci(directory, pattern: str) -> list[str]:
    """在指定目录中一次收齐大小写不同的匹配文件，排除同名目录。"""
    target = pattern.casefold()
    try:
        with os.scandir(directory) as entries:
            return sorted(entry.path for entry in entries
                          if fnmatch.fnmatchcase(entry.name.casefold(), target) and entry.is_file())
    except (FileNotFoundError, NotADirectoryError):
        return []
