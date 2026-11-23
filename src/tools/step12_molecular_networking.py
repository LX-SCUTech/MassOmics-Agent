# 网络分析工具族（M17 修订归位）：FBMN / MS2LDA / MolNetEnhancer 3 工具。
# GNPS 经典分子网络工具已随 M17 迁出至独立软件脚本 src/tools/GNPS.py
# （与谱库匹配 spectral_annotation 组成 GNPS 软件平台族）；网络可视化函数族
# （generate_network_figures 等）随共享 helper 并入 src/tools/_shared.py，
# 本模块与 GNPS.py 均从 _shared 导入，二者无交叉依赖。
# 本族为本地算法实现（不调用外部软件平台），按 D-10 归为独狼工具，留在原步骤脚本 step12。
# 供 src/mcp_server/server.py 注册层引用 3 个 *_impl 工具实现。

import json
import math
import os
import re
import time
import warnings
from collections import Counter
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd

from src.annotation_contracts import best_annotations, normalize_annotations
from src.table_contracts import normalize_feature_table, read_table
from src.table_contracts import sample_name as normalize_sample_name
from src.tools._shared import (
    _apply_network_topk,
    _compute_all_vs_all_similarity,
    _find_file_in_run,
    _parse_mgf,
    generate_network_figures,
)

# ═══════════════════════════════════════════════════════════════════════════════
# FBMN — 特征基分子网络 (Feature-Based Molecular Networking)
# ═══════════════════════════════════════════════════════════════════════════════
# 参考: Nothias et al. Nature Methods, 2020, 17(9), 905–908
#       https://doi.org/10.1038/s41592-020-0933-6
#
# FBMN 在经典 GNPS 基础上的核心改进：
#   1. 以特征定量表为锚点 — 每个节点同时携带谱图和定量信息
#   2. 节点属性增强 — m/z, RT, 各样本强度, log2FC, VIP 等
#   3. 边属性增强 — 在余弦相似度外增加样本间强度 Pearson 相关性
#   4. 区分 MS/MS 相似但不同源的节点 — 定量轮廓不一致的节点不会被错误连接


def _compute_intensity_correlation(
    intensities1: np.ndarray,
    intensities2: np.ndarray,
) -> float:
    """
    计算两个特征在样本间强度轮廓的 Pearson 相关系数。

    需要在至少 3 个共有非零值样本上计算，否则返回 0。
    （与 step12_molecular_networking.py 旧版同名函数一致；合并阶段可二选一保留。）
    """
    mask = (intensities1 > 0) & (intensities2 > 0)
    if mask.sum() < 3:
        return 0.0
    try:
        from scipy.stats import pearsonr
        corr, _ = pearsonr(intensities1[mask], intensities2[mask])
        if np.isnan(corr):
            return 0.0
        return float(corr)
    except Exception:
        return 0.0


def _apply_precursor_window_filter(
    spectra: list[dict],
    window_da: float = 17.0,
) -> int:
    """
    过滤前体 ±window_da 窗口内的碎片峰（GNPS 官方 Filter Precursor Window，默认 ±17 Da）。

    去噪语义审计（两条独立的去噪路径，作用层次不同）：
      - `min_fragment_intensity`：在 `_shared._parse_mgf` 内按 **raw 绝对强度** 于
        sqrt 变换前剔除低峰；本函数不再重复。
      - 本函数：在 sqrt + L2 归一化之后的峰数组上剔除前体 ±window_da 内的残余前体/
        同位素峰，并对剩余峰重新 L2 归一化。

    已知局限：窗口过滤发生在预处理的“去噪 + 归一化”之后（_shared._parse_mgf 内部已做
    sqrt+L2），理想的官方顺序是 raw 强度去噪 → 前体窗口过滤 → sqrt → L2；GNPS.py 同此
    取舍，为保持跨工具一致性沿用，详见 fbmn_plan.md 局限说明。真正的前体质量差候选
    上限由 max_precursor_shift 在相似度阶段独立控制，与此处去噪无耦合。

    Parameters
    ----------
    spectra : list of dict
        _parse_mgf 输出（就地修改 mz_array / intensity_array）。
    window_da : float, default=17.0
        前体 m/z 两侧的排除窗口（Da）。

    Returns
    -------
    int
        被剔除的碎片峰总数。
    """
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


def _build_precursor_map(spectra: list[dict]) -> dict[str, float]:
    """feature_id → precursor_mz 映射（非 None 前体的谱图）。"""
    return {
        sp["feature_id"]: sp["precursor_mz"]
        for sp in spectra
        if sp["precursor_mz"] is not None
    }


def _compute_precursor_delta_da(
    edges_df: pd.DataFrame,
    precursor_map: dict[str, float],
) -> np.ndarray:
    """为每条边计算前体 m/z 差（Da）；缺前体信息时记 0.0。"""
    src_pmz = edges_df["source"].map(precursor_map)
    tgt_pmz = edges_df["target"].map(precursor_map)
    delta = (src_pmz - tgt_pmz).abs().fillna(0.0).to_numpy(dtype=np.float64)
    return delta


def _filter_edges_by_precursor_tol(
    edges_df: pd.DataFrame,
    precursor_map: dict[str, float],
    precursor_tol_da: float,
) -> pd.DataFrame:
    """
    前体质量差（Da）列标注 + 可选过滤 helper（保留供显式审计/兼容调用）。

    行为保持不变：把每条边的前体 m/z 差写入 `precursor_delta_da` 列，
    且 `precursor_tol_da > 0` 时丢弃超限边。

    ⚠️ FBMN 主流程**不再**用本函数限制网络：最大前体质量差候选上限改由
    `max_precursor_shift` 在相似度计算阶段独立控制；主流程只以 `precursor_tol_da=0`
    调用本函数来补充 `precursor_delta_da` 审计列。`precursor_tol_da`（历史 PIMT）
    仍保留在签名中仅为兼容旧调用。
    返回的新 DataFrame 追加 precursor_delta_da 列。
    """
    out = edges_df.copy()
    out["precursor_delta_da"] = np.round(
        _compute_precursor_delta_da(out, precursor_map), 4
    )
    if precursor_tol_da and precursor_tol_da > 0 and len(out) > 0:
        out = out[out["precursor_delta_da"] <= precursor_tol_da].copy()
    return out


def _apply_topk(
    edges_df: pd.DataFrame,
    top_k: int,
    mode: str = "mutual",
) -> pd.DataFrame:
    """
    GNPS 官方 TopK 过滤。

    mode="mutual"（默认，官方 MUTUAL 语义）：边须同时落入 source 与 target 各自的
    TopK（"both nodes are within each other's 'TopK' most similar nodes"）。
    mode="or"（旧实现语义，兼容逃生门）：任一端落入 TopK 即保留。
    top_k <= 0 表示不限制（官方 Maximum Connected Component 有关参数语义，见 docs）。
    基于余弦相似度的 rank（降序，method="first" 与旧实现一致；rank 列用完即删）。
    """
    return _apply_network_topk(edges_df, top_k, mode)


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
    rows = []
    for u, v, d in G.edges(data=True):
        rows.append({
            "source": u,
            "target": v,
            "cosine": d.get("cosine"),
            "matched_peaks": d.get("matched_peaks"),
            "precursor_delta_ppm": d.get("delta_ppm", 0.0),
            "precursor_delta_da": d.get("precursor_delta_da", 0.0),
            "pearson_r": d.get("pearson_r", 0.0),
        })
    out = pd.DataFrame(rows, columns=columns)
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# 网络布局（确定性；供 FBMN 导出与 Agent C 复用）
# ═══════════════════════════════════════════════════════════════════════════════
_LAYOUT_METHODS: tuple[str, ...] = ("auto", "spring", "kamada_kawai", "component")
_LAYOUT_SEED = 42
_LAYOUT_CELL = 1.25


def _layout_scale(n_nodes: int) -> float:
    return 1.5 / max(1, n_nodes ** 0.3)


def _spring_layout_all(
    G: nx.Graph, n_nodes: int, seed: int = _LAYOUT_SEED,
) -> dict[str, tuple[float, float]]:
    pos = nx.spring_layout(
        G, k=_layout_scale(n_nodes), seed=seed, iterations=50,
    )
    return {n: (float(x), float(y)) for n, (x, y) in pos.items()}


def _auto_layout(G: nx.Graph, n_nodes: int) -> dict[str, tuple[float, float]]:
    """保留既有默认行为：≤200 节点 Kamada-Kawai，否则 spring（seed=42）。"""
    if n_nodes <= 200:
        try:
            pos = nx.kamada_kawai_layout(G, weight=None)
        except Exception:
            pos = nx.spring_layout(
                G, k=2 / max(1, n_nodes ** 0.3), seed=_LAYOUT_SEED, iterations=50,
            )
    else:
        pos = nx.spring_layout(
            G, k=_layout_scale(n_nodes), seed=_LAYOUT_SEED, iterations=30,
        )
    return {n: (float(x), float(y)) for n, (x, y) in pos.items()}


def _ordered_subgraph(G: nx.Graph, nodes) -> nx.Graph:
    """按排序后的节点/边重建子图，去掉原图插入顺序对布局随机种子的影响。"""
    ordered_nodes = sorted(nodes)
    sub = nx.Graph()
    sub.add_nodes_from(ordered_nodes)
    node_set = set(ordered_nodes)
    edges = sorted(
        tuple(sorted((u, v)))
        for u, v in G.subgraph(ordered_nodes).edges()
        if u in node_set and v in node_set
    )
    sub.add_edges_from(edges)
    return sub


def _normalize_component(
    positions: dict[str, tuple[float, float]],
) -> dict[str, tuple[float, float]]:
    if not positions:
        return {}
    xs = [p[0] for p in positions.values()]
    ys = [p[1] for p in positions.values()]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    dx = (xmax - xmin) or 1.0
    dy = (ymax - ymin) or 1.0
    return {n: ((x - xmin) / dx, (y - ymin) / dy) for n, (x, y) in positions.items()}


def _component_layout(
    G: nx.Graph, seed: int = _LAYOUT_SEED,
) -> dict[str, tuple[float, float]]:
    """按连通分量分别布局，再稳定排布；孤点进入单独区域。

    分量按 (大小降序, 最小节点ID) 排序，网格列数固定；分量间留 gap 避免包围盒
    重叠。所有节点顺序显式排序，坐标只依赖分子图，保证同一输入可复现。
    """
    components = [sorted(c) for c in nx.connected_components(G)]
    singles = sorted(n for c in components if len(c) == 1 for n in c)
    multi = sorted(
        (c for c in components if len(c) > 1), key=lambda c: (-len(c), c[0]),
    )
    pos: dict[str, tuple[float, float]] = {}
    sides = [max(1.0, math.sqrt(len(nodes))) for nodes in multi]
    gap = _LAYOUT_CELL
    width = max(max(sides, default=1.0) + gap,
                math.sqrt(sum((side + gap) ** 2 for side in sides)))
    cursor_x = 0.0
    cursor_y = 0.0
    row_height = 0.0
    for nodes, side in zip(multi, sides):
        if cursor_x and cursor_x + side > width:
            cursor_x = 0.0
            cursor_y -= row_height + gap
            row_height = 0.0
        local = _normalize_component(
            _spring_layout_all(_ordered_subgraph(G, nodes), len(nodes), seed=seed)
        )
        for node, (x, y) in local.items():
            pos[node] = (cursor_x + x * side, cursor_y - y * side)
        cursor_x += side + gap
        row_height = max(row_height, side)
    if singles:
        base_y = (min(y for _, y in pos.values()) if pos else 0.0) - gap
        spacing = 0.45
        single_cols = max(1, int(width / spacing))
        for i, node in enumerate(singles):
            row, col = divmod(i, single_cols)
            pos[node] = (col * spacing, base_y - row * spacing)
    return pos


def _compute_layout_positions(
    G: nx.Graph, method: str = "auto",
) -> tuple[dict[str, tuple[float, float]], dict[str, Any]]:
    """计算节点坐标，返回 ``(positions, meta)``。

    method:
      - ``auto``: 旧行为（≤200 Kamada-Kawai，否则 spring seed=42）
      - ``spring`` / ``kamada_kawai``: 全图单一布局
      - ``component``: 连通分量分别布局，孤点单独网格区域（确定性 seed）
    只读取图结构，不增删节点或边。
    """
    name = str(method if method is not None else "auto").strip().casefold()
    if name not in _LAYOUT_METHODS:
        raise ValueError(
            f"不支持的 layout_method: {method}（可选 {_LAYOUT_METHODS}）"
        )
    n_nodes = G.number_of_nodes()
    try:
        n_components = nx.number_connected_components(G) if n_nodes else 0
    except Exception:
        n_components = 0

    if name == "auto":
        pos = _auto_layout(G, n_nodes)
        meta: dict[str, Any] = {"method": "auto", "seed": None}
    elif name == "kamada_kawai":
        try:
            pos = {
                n: (float(x), float(y))
                for n, (x, y) in nx.kamada_kawai_layout(G, weight=None).items()
            }
        except Exception:
            pos = _spring_layout_all(G, n_nodes)
        meta = {"method": "kamada_kawai", "seed": None}
    elif name == "spring":
        pos = _spring_layout_all(G, n_nodes)
        meta = {"method": "spring", "seed": _LAYOUT_SEED}
    else:
        pos = _component_layout(G)
        meta = {"method": "component", "seed": _LAYOUT_SEED}
    meta["n_components"] = n_components
    meta["n_singletons"] = sum(
        1 for c in nx.connected_components(G) if len(c) == 1
    ) if n_nodes else 0
    for node in G.nodes():
        if node not in pos:
            pos[node] = (0.0, 0.0)
    return pos, meta


# ═══════════════════════════════════════════════════════════════════════════════
# FBMN 主实现（M18 官方对齐版）
# ═══════════════════════════════════════════════════════════════════════════════


def molecular_networking_fbmn_impl(
    input_mgf: str,
    input_feature_table: str,
    output_dir: str,
    metadata_csv: str | None = None,
    min_cosine: float = 0.7,
    min_matched_peaks: int = 4,
    fragment_tol: float = 0.02,
    top_k: int = 10,
    min_correlation: float = 0.0,
    # ── M18 新增可选参数（仅追加在尾部，不改动上面的历史参数顺序/默认值）──
    top_k_mode: str = "mutual",                # G1: 官方 MUTUAL（AND）语义
    max_connected_size: int = 100,             # G2: 官方 Maximum Connected Component Size 默认 100
    filter_precursor_window: bool = True,      # G4: 官方默认开启（±17 Da）
    min_fragment_intensity: float = 0.0,       # G5: 官方默认 0（不过滤）
    precursor_tol_da: float = 0.02,            # 历史 PIMT 参数：仅为旧调用兼容保留，不再限制网络
    allow_shifted_fragment_matching: bool = False,
    max_precursor_shift: float = 500.0,        # 独立最大前体质量差候选上限（独立最大质量差；论文要求须由Skill引用来源）
    layout_method: str = "auto",               # T6: auto/spring/kamada_kawai/component（仅影响 network_layout.csv）
):
    """
    基于 FBMN（Feature-Based Molecular Networking）方法构建带定量信息的分子网络（M18 官方对齐版）。

    与经典 GNPS 的关键区别：
    - 输入包含特征定量表（feature_table.csv），节点携带完整的定量和统计信息
    - 边同时包含谱图余弦相似度 + 样本间强度 Pearson 相关性
    - 适合识别在特定实验条件下共调控的代谢物

    算法流程（对齐 GNPS 官方 FBMN/经典 networking 共享参数）:
    1. 解析 MGF：GNPS modified cosine 强度预处理（sqrt + 全谱 L2 归一化，
       _shared._parse_mgf）；min_fragment_intensity > 0 时先按 raw 强度剔除低峰
    2. filter_precursor_window 开启时剔除前体 ±17 Da 窗口内碎片峰（去噪后重归一化）
    3. 全对全 modified cosine：直接匹配 + 前体位移匹配放入同一候选池做联合 greedy，
       唯一峰匹配、不重复计数；仅 max_precursor_shift 限制成对比较的前体质量差
    4. 按 min_cosine / min_matched_peaks 过滤边（不再用 precursor_tol_da 限制网络）
    5. 计算样本间强度 Pearson 相关系数（FBMN 定量属性），按 min_correlation 过滤
    6. MUTUAL TopK（top_k_mode）过滤：边须同时落入两端各自 TopK
    7. max_connected_size 超限连通分量迭代移除最低余弦边（打破 hairball 网络）
    8. NetworkX 构建网络 → 连通分量 → 分子家族 → 导出五件套 + 图表

    算法/参数参考:
        Nothias et al. "Feature-based molecular networking in the GNPS
        analysis environment." Nature Methods, 2020, 17(9), 905-908.
        GNPS 官方 FBMN 文档:
        https://ccms-ucsd.github.io/GNPSDocumentation/featurebasedmolecularnetworking/

    Parameters
    ----------
    input_mgf : str
        差异代谢物 MS/MS 谱图 MGF 文件路径。
    input_feature_table : str
        特征定量表 CSV 路径。需要包含 feature_id, mz, rt_med 列，
        其余列为各样本的定量强度值。
    output_dir : str
        输出目录。
    metadata_csv : str, optional
        样本元数据 CSV（Sample, Group 列）。提供后，节点表会额外包含
        各组的平均强度和 log2 fold change 信息。
    min_cosine : float, default=0.7
        最小余弦相似度阈值。FBMN 官方默认 0.7。
    min_matched_peaks : int, default=4
        最小匹配碎片峰数。官方默认 6；FBMN 因有定量信息做二次过滤，
        本实现沿用历史默认 4（见 fbmn_plan.md）。
    fragment_tol : float, default=0.02
        碎片离子匹配容差（Da，官方 FIMT 高分辨推荐 ±0.02 Da）。
    top_k : int, default=10
        每节点保留的最强边数（官方 Network TopK 默认 10）。
    min_correlation : float, default=0.0
        最小样本间强度 Pearson 相关系数。默认 0 表示不禁用此过滤。
        设为 0.5 表示仅保留定量轮廓相关 (r ≥ 0.5) 的边。
    top_k_mode : str, default="mutual"
        TopK 语义："mutual"/"and" = 官方 MUTUAL（边须同时落入两端各自 TopK）；
        "or" = 旧实现语义（任一端落入 TopK 即保留，兼容逃生门）。
        top_k <= 0 时两者均不生效。
    max_connected_size : int, default=100
        最大连通分量大小（官方 "Maximum Connected Component Size" 默认 100）。
        超限分量迭代移除余弦最低的边直到全部分量 ≤ 上限；0 表示不限。
    filter_precursor_window : bool, default=True
        是否过滤前体 ±17 Da 窗口内的碎片峰（官方默认开启，去除残留前体离子峰）。
    min_fragment_intensity : float, default=0.0
        最小碎片峰强度（raw 强度，sqrt 前剔除）。官方默认 0（不过滤）。
    precursor_tol_da : float, default=0.02
        历史 PIMT 参数，仅为兼容旧调用保留在签名中；**不再用于限制网络边**。
        最大前体质量差改由 max_precursor_shift 独立控制。
    allow_shifted_fragment_matching : bool, default=False
        是否启用前体位移 analog matching（GNPS modified cosine 的位移部分）。
        开启后直接匹配与位移匹配在同一 greedy 候选池内联合求解。
    max_precursor_shift : float, default=500.0
        允许成对比较的最大前体质量差（Da）：|Δprecursor| 超限的谱对不成候选。
        <=0 表示不设上限。默认上限500 Da；具体方法来源由计划记录，不能只凭采用默认值宣称复现。
    layout_method : str, default="auto"
        network_layout.csv 的布局算法，**不改变节点/边集合**：
        "auto"（旧行为：≤200 节点 Kamada-Kawai，否则 spring seed=42）、
        "spring"、"kamada_kawai"，或 "component"（连通分量分别布局，孤点进入
        单独网格区域，确定性 seed=42/固定排序）。旧布局文件仍可被下游显式选用。

    Outputs
    -------
    {output_dir}/
    ├── fbmn_network.graphml        — 带定量信息的分子网络图
    ├── fbmn_edges.csv              — 边表 (cosine + pearson_r + precursor_delta_da)
    ├── fbmn_nodes.csv              — 节点表 (mz, rt, log2FC, 组均值...)
    ├── fbmn_clusters.csv           — 分子家族汇总
    ├── network_layout.csv          — 节点布局坐标 (node_id, x, y)，供 Agent C 拓扑图消费
    └── fbmn_summary.txt            — 统计摘要（含 layout_method/seed/覆盖节点数）
    """
    print("\n[FBMN] 开始特征基分子网络分析 ...")
    print(f"  MGF: {input_mgf}")
    print(f"  特征表: {input_feature_table}")
    print(f"  min_cosine={min_cosine}, min_matched_peaks={min_matched_peaks}, "
          f"min_correlation={min_correlation}")
    print(f"  top_k={top_k} ({top_k_mode}), max_connected_size={max_connected_size}, "
          f"filter_precursor_window={filter_precursor_window}, "
          f"min_fragment_intensity={min_fragment_intensity}, "
          f"max_precursor_shift={max_precursor_shift}")
    print(f"  precursor_tol_da={precursor_tol_da} (legacy, 不限制网络), "
          f"allow_shifted_fragment_matching={allow_shifted_fragment_matching}, "
          f"layout_method={layout_method}")

    t_start = time.time()

    # ========== 输入验证 ==========
    if not os.path.isfile(input_mgf):
        raise FileNotFoundError(f"MGF 文件未找到: {input_mgf}")
    if not os.path.isfile(input_feature_table):
        raise FileNotFoundError(f"特征表未找到: {input_feature_table}")

    os.makedirs(output_dir, exist_ok=True)

    # ========== 1. 解析输入（GNPS modified cosine 预处理 + 官方高级过滤） ==========
    print("\n  [Step 1/7] 解析输入数据（sqrt + L2 归一化，min_fragment_intensity 过滤）...")
    spectra = _parse_mgf(input_mgf, min_intensity=min_fragment_intensity)
    if len(spectra) < 2:
        raise ValueError(f"MGF 中仅有 {len(spectra)} 个谱图，至少需要 2 个")

    # --- 前体窗口过滤：剔除前体 ±17 Da 内碎片峰，随后重新归一化（官方默认开启） ---
    removed_window = 0
    if filter_precursor_window:
        removed_window = _apply_precursor_window_filter(spectra, window_da=17.0)
        if removed_window > 0:
            print(f"    前体窗口过滤: 剔除 {removed_window} 个前体 ±17 Da 内碎片峰")

    # FBMN can obtain precursor m/z and RT from MGF when the table is quantitative only.
    feat_df, sample_cols = normalize_feature_table(read_table(input_feature_table), require_coordinates=False)

    input_spectrum_count = len(spectra)
    quantified_ids = set(feat_df["feature_id"].astype(str))
    spectra = [s for s in spectra if str(s["feature_id"]) in quantified_ids]
    excluded_spectra_count = input_spectrum_count - len(spectra)
    if not spectra:
        raise ValueError("FBMN MGF 谱图与特征定量表 feature_id 无交集，不能构建无定量信息的网络")
    if len(spectra) < 2:
        raise ValueError(f"FBMN 仅 {len(spectra)} 个谱图有对应定量记录，至少需要 2 个")
    missing_spectra_count = len(quantified_ids - {str(s["feature_id"]) for s in spectra})
    print(f"    MGF 输入谱图: {input_spectrum_count}; 缺少定量记录而排除: {excluded_spectra_count}; "
          f"保留: {len(spectra)}; 定量特征无 MS2: {missing_spectra_count}")

    group_map = {}
    correlation_cols = sample_cols
    if metadata_csv:
        meta = read_table(metadata_csv)
        if "Sample" not in meta or "Group" not in meta:
            raise ValueError("FBMN metadata 必须包含 Sample 和 Group")
        meta["Sample"] = meta["Sample"].map(normalize_sample_name)
        if meta["Sample"].duplicated().any():
            raise ValueError("FBMN metadata 样本名重复")
        role_col = next((c for c in ("SampleType", "sample_type") if c in meta), None)
        if role_col:
            roles = meta[role_col].astype(str).str.strip().str.casefold()
            meta = meta.loc[~roles.isin({"qc", "quality control", "pool", "blank", "solvent"})].copy()
        meta = meta.loc[meta["Sample"].isin(sample_cols)].dropna(subset=["Group"])
        group_map = dict(zip(meta["Sample"], meta["Group"].astype(str)))
        if role_col:
            correlation_cols = [c for c in sample_cols if c in group_map]
            if not correlation_cols:
                raise ValueError("FBMN metadata 未提供匹配的生物样本用于强度相关性")
        print(f"    加载元数据: {len(group_map)} 个匹配样本, {len(set(group_map.values()))} 个生物分组")

    print(f"    谱图: {len(spectra)} 个, 特征表: {feat_df.shape[0]} 行 × "
          f"{len(sample_cols)} 个样本列")

    # ========== 2. 谱图 modified cosine 相似度 ==========
    print("\n  [Step 2/7] 全对全 modified cosine（直接+位移联合 greedy）...")
    all_edges = _compute_all_vs_all_similarity(
        spectra=spectra, fragment_tol=fragment_tol, precursor_ppm=5,
        precursor_tol_da=precursor_tol_da,
        allow_shifted_fragment_matching=allow_shifted_fragment_matching,
        max_precursor_shift=max_precursor_shift,
    )

    # ========== 3. 余弦/匹配峰过滤（不再用 precursor_tol_da 限制网络） ==========
    print("\n  [Step 3/7] 边过滤（cosine / matched_peaks）...")
    edges_df = pd.DataFrame(all_edges, columns=[
        "source", "target", "cosine", "matched_peaks",
        "precursor_delta_ppm",
    ])
    edges_df = edges_df[
        (edges_df["cosine"] >= min_cosine) &
        (edges_df["matched_peaks"] >= min_matched_peaks)
    ].copy()
    print(f"    min_cosine >= {min_cosine} & matched_peaks >= {min_matched_peaks}: "
          f"{len(edges_df)} 条边")

    # 最大前体质量差候选上限已在相似度阶段（max_precursor_shift）独立应用；
    # precursor_tol_da 是历史 PIMT 参数，保留仅为兼容旧调用，此处只补充审计列。
    precursor_map = _build_precursor_map(spectra)
    edges_df = _filter_edges_by_precursor_tol(edges_df, precursor_map, 0.0)
    if max_precursor_shift and max_precursor_shift > 0:
        print(f"    最大前体质量差 max_precursor_shift={max_precursor_shift} Da "
              f"(候选上限，已在相似度阶段应用)")
    if precursor_tol_da and precursor_tol_da > 0:
        print(f"    precursor_tol_da={precursor_tol_da} Da 为 legacy PIMT 参数，"
              f"不限制网络边")

    # ========== 4. 强度相关性计算（FBMN 定量属性） ==========
    print("\n  [Step 4/7] 计算样本间强度 Pearson 相关性...")

    # 构建 feature_id → 强度向量映射
    feat_intensity = {}
    for _, row in feat_df.iterrows():
        fid = str(row["feature_id"])
        intensities = row[correlation_cols].values.astype(np.float64)
        intensities = np.nan_to_num(intensities, nan=0.0)
        feat_intensity[fid] = intensities

    pearson_values = []
    for _, row in edges_df.iterrows():
        src = str(row["source"])
        tgt = str(row["target"])
        if src in feat_intensity and tgt in feat_intensity:
            r = _compute_intensity_correlation(
                feat_intensity[src], feat_intensity[tgt]
            )
        else:
            r = 0.0
        pearson_values.append(round(r, 4))

    edges_df["pearson_r"] = pearson_values

    # 相关性过滤
    if min_correlation > 0:
        before = len(edges_df)
        edges_df = edges_df[edges_df["pearson_r"] >= min_correlation].copy()
        print(f"    相关性过滤 (r >= {min_correlation}): {before} → {len(edges_df)} 条边")

    calcd = (edges_df["pearson_r"] != 0).sum()
    print(f"    TopK 前非零 Pearson r 边: {calcd}/{len(edges_df)}")

    # ========== 5. TopK 过滤（官方 MUTUAL） ==========
    print(f"\n  [Step 5/7] TopK 过滤 (top_k={top_k}, mode={top_k_mode})...")
    edges_df = _apply_topk(edges_df, top_k=top_k, mode=top_k_mode)
    print(f"    Top-{top_k} 过滤后: {len(edges_df)} 条边")

    # ========== 6. 构建 FBMN 网络 ==========
    print("\n  [Step 6/7] 构建 FBMN 网络...")

    G = nx.Graph()

    # 构建 feature 信息字典
    feat_info: dict[str, dict[str, Any]] = {}
    for _, row in feat_df.iterrows():
        fid = str(row["feature_id"])
        info: dict[str, float | None] = {"mz": None, "rt": None}
        for col in ["mz", "mz_med"]:
            if col in feat_df.columns and pd.notna(row.get(col)):
                info["mz"] = round(float(row[col]), 4)
                break
        for col in ["rt_med", "rt"]:
            if col in feat_df.columns and pd.notna(row.get(col)):
                info["rt"] = round(float(row[col]), 2)
                break

        # 直接从特征表读取 log2FC（优先于后续组均值重算）
        for col in ["log2FC", "logFC"]:
            if col in feat_df.columns:
                val = row.get(col)
                if pd.notna(val):
                    try:
                        info["log2FC"] = round(float(val), 3)
                    except (ValueError, TypeError):
                        pass
                break

        # 组均值
        group_means: dict[str, list[float]] = {}
        if group_map and info["mz"] is not None:
            for sample_name, group in group_map.items():
                if sample_name in feat_df.columns:
                    try:
                        val = float(row[sample_name])
                        if pd.notna(val):
                            group_means.setdefault(group, []).append(val)
                    except (ValueError, TypeError):
                        pass
        group_avg = {g: round(np.mean(vals), 2) for g, vals in group_means.items()} if group_means else {}

        feat_info[fid] = {
            "mz": info["mz"],
            "rt": info["rt"],
            "group_means": group_avg,
            "log2FC": info.get("log2FC"),
        }

    # 添加节点
    for sp in spectra:
        fid = sp["feature_id"]
        fi = feat_info.get(fid, {})
        # RT: 特征表优先（0.0 视为占位，跳过），fallback MGF RTINSECONDS，绝不写 None
        _rt = fi.get("rt")
        if not _rt:
            _rt = round(sp["rt"], 2) if sp.get("rt") else 0.0
        # precursor_mz: 特征表优先（0.0 视为占位），fallback MGF PEPMASS
        _pmz = fi.get("mz")
        if not _pmz:
            _pmz = round(sp["precursor_mz"], 4) if sp.get("precursor_mz") else 0.0
        G.add_node(
            fid,
            precursor_mz=_pmz,
            rt=_rt,
            charge=sp.get("charge", "1+"),
            num_peaks=len(sp["mz_array"]),
        )
        # 添加组均值信息
        for grp, val in fi.get("group_means", {}).items():
            G.nodes[fid][f"mean_{grp}"] = val
        # log2FC 优先从特征表读取
        fi_log2fc = fi.get("log2FC")
        if fi_log2fc is not None:
            G.nodes[fid]["log2FC"] = fi_log2fc

    # 添加边
    for _, row in edges_df.iterrows():
        src, tgt = str(row["source"]), str(row["target"])
        if src in G and tgt in G:
            G.add_edge(
                src, tgt,
                cosine=row["cosine"],
                matched_peaks=int(row["matched_peaks"]),
                pearson_r=row.get("pearson_r", 0.0),
                delta_ppm=row.get("precursor_delta_ppm", 0.0),
                precursor_delta_da=row.get("precursor_delta_da", 0.0),
            )

    # ========== 7. max_connected_size：超限连通分量迭代移除最低余弦边（官方策略） ==========
    print("\n  [Step 7/7] max_connected_size 打破大团 + 导出...")
    removed_size = _enforce_max_connected_size(G, max_connected_size=max_connected_size)
    if removed_size > 0:
        print(f"    max_connected_size={max_connected_size}: "
              f"移除 {removed_size} 条最低余弦边打破大团")

    # 边表同步为打破后实际保留的边（保持输出列序：老列在前，新列追加末尾）
    output_edge_cols = [
        "source", "target", "cosine", "matched_peaks",
        "precursor_delta_ppm", "pearson_r", "precursor_delta_da",
    ]
    if removed_size > 0:
        edges_df = _edges_df_from_graph(G, columns=output_edge_cols)
    else:
        edges_df = edges_df[output_edge_cols].copy()

    # 分子家族
    connected_components = list(nx.connected_components(G))
    family_map = {}
    for i, comp in enumerate(connected_components):
        for node in comp:
            family_map[node] = f"MF_{i + 1:04d}"

    for node in G.nodes():
        G.nodes[node]["molecular_family"] = family_map.get(node, "singleton")
        G.nodes[node]["degree"] = G.degree(node)

    # 计算 log2FC（fallback：仅对尚未从特征表获取到的节点，尝试组均值重算）
    if len(group_map) > 0:
        groups = sorted(set(group_map.values()))
        if len(groups) == 2:
            for node in G.nodes():
                # 特征表已有 log2FC 的节点跳过重算
                if "log2FC" in G.nodes[node] and G.nodes[node]["log2FC"] is not None:
                    continue
                key1 = f"mean_{groups[0]}"
                key2 = f"mean_{groups[1]}"
                v1 = G.nodes[node].get(key1) or 0
                v2 = G.nodes[node].get(key2) or 0
                if v1 > 0 and v2 > 0:
                    G.nodes[node]["log2FC"] = round(np.log2((v2 + 1) / (v1 + 1)), 3)
                # 算不出的节点不写入 log2FC，避免 None 值污染 GraphML

    n_nodes = G.number_of_nodes()
    n_edges = G.number_of_edges()
    n_families = len(connected_components)
    n_singletons = sum(1 for c in connected_components if len(c) == 1)

    print(f"    节点: {n_nodes}, 边: {n_edges}, 分子家族: {n_families}, 孤立节点: {n_singletons}")

    # ========== 导出 ==========
    print("\n  导出 FBMN 文件...")

    # GraphML（防御清理：移除所有 None 值属性，GraphML 不支持 NoneType）
    graphml_path = os.path.join(output_dir, "fbmn_network.graphml")
    for node, attrs in list(G.nodes(data=True)):
        for k, v in list(attrs.items()):
            if v is None:
                del G.nodes[node][k]
    for u, v, attrs in list(G.edges(data=True)):
        for k, val in list(attrs.items()):
            if val is None:
                del G.edges[u, v][k]
    nx.write_graphml(G, graphml_path)
    print(f"    ✅ {graphml_path}")

    # 边表
    edges_out = os.path.join(output_dir, "fbmn_edges.csv")
    edges_df.to_csv(edges_out, index=False)
    print(f"    ✅ {edges_out}")

    # 节点表
    nodes_data = []
    for node, attrs in G.nodes(data=True):
        row = {
            "feature_id": node,
            "precursor_mz": attrs.get("precursor_mz"),
            "rt": attrs.get("rt"),
            "charge": attrs.get("charge"),
            "num_peaks": attrs.get("num_peaks"),
            "degree": attrs.get("degree", 0),
            "molecular_family": attrs.get("molecular_family", "singleton"),
        }
        if "log2FC" in attrs:
            row["log2FC"] = attrs["log2FC"]
        for grp in sorted(set(group_map.values())):
            k = f"mean_{grp}"
            if k in attrs:
                row[k] = attrs[k]
        nodes_data.append(row)
    nodes_df = pd.DataFrame(nodes_data)
    nodes_out = os.path.join(output_dir, "fbmn_nodes.csv")
    nodes_df.to_csv(nodes_out, index=False)
    print(f"    ✅ {nodes_out}")

    # 节点布局坐标（供 Agent C 的语义拓扑图直接消费，避免 C 侧重算得到不同布局）
    pos, layout_meta = _compute_layout_positions(G, method=layout_method)
    layout_out = os.path.join(output_dir, "network_layout.csv")
    pd.DataFrame(
        [{"node_id": node, "x": float(xy[0]), "y": float(xy[1])} for node, xy in pos.items()]
    ).to_csv(layout_out, index=False)
    print(f"    ✅ {layout_out}  (layout_method={layout_meta['method']}, "
          f"nodes={len(pos)}, components={layout_meta.get('n_components')}, "
          f"singletons={layout_meta.get('n_singletons')})")

    # 分子家族
    cluster_rows = []
    for i, comp in enumerate(connected_components):
        subg = G.subgraph(comp)
        cos_vals = [d.get("cosine", 0) for _, _, d in subg.edges(data=True)]
        r_vals = [d.get("pearson_r", 0) for _, _, d in subg.edges(data=True) if d.get("pearson_r", 0) != 0]
        mzs = [G.nodes[n].get("precursor_mz", 0) or 0 for n in comp]
        mzs = [m for m in mzs if m > 0]
        cluster_rows.append({
            "molecular_family": f"MF_{i + 1:04d}",
            "size": len(comp),
            "members": "|".join(sorted(comp)),
            "avg_cosine": round(np.mean(cos_vals), 4) if cos_vals else 0.0,
            "avg_pearson_r": round(np.mean(r_vals), 4) if r_vals else 0.0,
            "min_mz": round(min(mzs), 4) if mzs else None,
            "max_mz": round(max(mzs), 4) if mzs else None,
        })
    cluster_df = pd.DataFrame(cluster_rows)
    if len(cluster_df) > 0:
        cluster_df = cluster_df.sort_values("size", ascending=False).reset_index(drop=True)
    clusters_out = os.path.join(output_dir, "fbmn_clusters.csv")
    cluster_df.to_csv(clusters_out, index=False)
    print(f"    ✅ {clusters_out}")

    # 摘要
    t_elapsed = time.time() - t_start
    summary = [
        "=" * 60,
        "  FBMN 特征基分子网络 — 统计摘要",
        "=" * 60,
        f"  MGF: {input_mgf}",
        f"  特征表: {input_feature_table}",
        f"  MGF 输入谱图: {input_spectrum_count}; 缺少定量记录而排除: {excluded_spectra_count}",
        f"  定量特征无 MS2 而不建节点: {missing_spectra_count}",
        f"  强度相关性样本数: {len(correlation_cols)}; 生物分组数: {len(set(group_map.values()))}",
        f"  谱图: {len(spectra)}, 节点: {n_nodes}, 边: {n_edges}",
        f"  分子家族: {n_families}, 孤立节点: {n_singletons}",
        f"  最大分子家族: {cluster_df.iloc[0]['size'] if len(cluster_df) > 0 else 0} 个节点",
        "",
        "  参数:",
        f"    min_cosine={min_cosine}, min_matched_peaks={min_matched_peaks}",
        f"    fragment_tol={fragment_tol} Da, min_correlation={min_correlation}",
        f"    top_k={top_k} ({top_k_mode})",
        f"    max_connected_size={max_connected_size}",
        f"    filter_precursor_window={filter_precursor_window} (±17 Da)",
        f"    min_fragment_intensity={min_fragment_intensity}",
        f"    max_precursor_shift={max_precursor_shift} Da (前体质量差候选上限)",
        f"    precursor_tol_da={precursor_tol_da} Da (legacy PIMT, 不限制网络)",
        f"    allow_shifted_fragment_matching={allow_shifted_fragment_matching}",
        f"    layout_method={layout_meta['method']} (seed={layout_meta.get('seed')}, "
        f"覆盖节点={len(pos)}, 分量={layout_meta.get('n_components')}, "
        f"孤点={layout_meta.get('n_singletons')})",
        "    最大前体质量差与前体匹配容差为独立参数；方法来源见计划证据。",
        "    network_layout.csv 仅承载坐标，不改变节点/边集合。",
        "",
    ]
    if removed_window > 0:
        summary.append(f"  前体窗口剔除碎片峰: {removed_window}")
    if n_edges > 0:
        degrees = [d for _, d in G.degree()]
        summary.extend([
            "  连通性:",
            f"    平均度: {np.mean(degrees):.2f}, 最大度: {np.max(degrees)}",
            f"    网络密度: {nx.density(G):.6f}",
            f"    平均聚类系数: {nx.average_clustering(G):.4f}",
        ])
    if removed_size > 0:
        summary.append(f"  max_connected_size 打破移除边数: {removed_size}")
    if len(edges_df) > 0:
        final_nonzero_r = int(edges_df["pearson_r"].fillna(0).ne(0).sum())
        summary.append(f"  最终网络非零 Pearson r 边: {final_nonzero_r}/{len(edges_df)}")
    summary.extend([
        f"  运行时间: {t_elapsed:.1f} 秒",
        "=" * 60,
    ])

    summary_out = os.path.join(output_dir, "fbmn_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary))
    for line in summary:
        print(line)

    print("\n✅ [FBMN] 特征基分子网络分析完成!")

    # --- 生成图表 ---
    generate_network_figures(
        method="fbmn",
        output_dir=output_dir,
        G=G,
        edges_df=edges_df,
        title_prefix="FBMN",
        group_map=group_map,
    )
# ═══════════════════════════════════════════════════════════════════════════════
# MS2LDA — 质谱潜在 Dirichlet 分配 (Mass2Motif 发现)
# ═══════════════════════════════════════════════════════════════════════════════
# 参考: van der Hooft et al. PNAS, 2016, 113(48), 13738–13743
#       https://doi.org/10.1073/pnas.1608041113
#
# MS2LDA 的核心思想：
#   - 将 MS/MS 碎片模式视为"文本"，每个谱图是一个"文档"，每个碎片是一个"词"
#   - 使用 LDA 主题模型发现反复出现的共现碎片模式 → Mass2Motifs
#   - 每个 Mass2Motif 代表一种保守的化学子结构或碎片模式
#   - 不依赖任何谱库，能发现全新未知化合物的结构特征


def _parse_mgf_raw(mgf_path: str) -> list[dict]:
    """
    解析 MGF 文件，返回**原始峰强度**的谱图列表。

    ⚠️ 本地副本：解析逻辑复制自 `src/tools/_shared._parse_mgf`（第 121-219 行），
    唯一差异是不做 sqrt 变换与全谱 L2 归一化 —— MS2LDA 特征构建需要原始强度
    （相对强度过滤 + 强度加权词袋），而 _shared 的归一化无法通过参数绕过。
    本副本标注为本地实现，避免修改 _shared（该文件面向 GNPS modified cosine，
    其强度语义与 MS2LDA 不同）。同步维护：若 _shared._parse_mgf 的 MGF
    语法支持变化，需同步本副本。

    Returns
    -------
    list of dict
        每个谱图包含: feature_id, precursor_mz, rt, charge,
        mz_array, intensity_array（原始强度，未经归一化）。
    """
    spectra = []
    with open(mgf_path) as f:
        inside_block = False
        current: dict[str, Any] = {}

        for line in f:
            line_strip = line.strip()

            if line_strip == "BEGIN IONS":
                inside_block = True
                current = {
                    "feature_id": None,
                    "precursor_mz": None,
                    "rt": None,
                    "charge": "1+",
                    "peaks": [],  # list of (mz, intensity) tuples, 原始强度
                }

            elif line_strip == "END IONS" and inside_block:
                inside_block = False
                title = current.pop("title", None)
                scans = current.pop("scans", None)
                current["feature_id"] = current["feature_id"] or title or scans
                if current["peaks"] and current["precursor_mz"] is not None:
                    peaks_arr = np.array(current["peaks"], dtype=np.float64)
                    mz_mask = peaks_arr[:, 0] > 0
                    mz_array = peaks_arr[mz_mask, 0]
                    int_array = peaks_arr[mz_mask, 1]
                    # 与 _shared 的差异点：不 sqrt、不 L2 归一化，保留原始强度
                    current["mz_array"] = mz_array
                    current["intensity_array"] = int_array
                    spectra.append(current)

            elif inside_block:
                if line_strip.startswith("TITLE="):
                    current["title"] = line_strip.replace("TITLE=", "").strip()
                elif line_strip.startswith("FEATURE_ID="):
                    current["feature_id"] = line_strip.split("=", 1)[1].strip()
                elif line_strip.startswith("SCANS="):
                    current["scans"] = line_strip.split("=", 1)[1].strip()
                elif line_strip.startswith("PEPMASS="):
                    try:
                        current["precursor_mz"] = float(
                            line_strip.replace("PEPMASS=", "").strip().split()[0]
                        )
                    except (ValueError, IndexError):
                        pass
                elif line_strip.startswith("RTINSECONDS="):
                    try:
                        current["rt"] = float(line_strip.replace("RTINSECONDS=", "").strip())
                    except ValueError:
                        pass
                elif line_strip.startswith("CHARGE="):
                    current["charge"] = line_strip.replace("CHARGE=", "").strip()
                elif line_strip and not line_strip.startswith(
                        ("TITLE", "PEPMASS", "RTINSECONDS", "CHARGE")):
                    # 峰数据行: mz intensity
                    parts = line_strip.split()
                    if len(parts) >= 2:
                        try:
                            mz = float(parts[0])
                            intensity = float(parts[1])
                            if mz > 0 and intensity > 0:
                                current["peaks"].append((mz, intensity))
                        except ValueError:
                            continue

    return spectra


# ═══════════════════════════════════════════════════════════════════════════════
# 2. 特征矩阵构建（官方预处理对齐：相对强度过滤 + 最大峰数 + 最小峰数 + 分箱）
# ═══════════════════════════════════════════════════════════════════════════════

def _bin_precision(tol: float) -> int:
    """根据 m/z 容差（Da）确定分箱保留的小数位数（沿用原实现逻辑）。"""
    if tol >= 0.01:
        return 2
    elif tol >= 0.001:
        return 3
    else:
        return 4


def _feature_id(feature_type: str, mz_bin: float) -> str:
    """特征词 ID：frag_<mz> / loss_<mz>。"""
    tag = "frag" if feature_type == "fragment" else "loss"
    return f"{tag}_{float(mz_bin):.4f}"


def _build_feature_matrix(
    spectra: list[dict],
    fragment_tol: float = 0.005,
    min_fragment_intensity: float = 0.01,
    max_peaks_per_spectrum: int = 100,
    min_peaks_per_spectrum: int = 3,
    use_neutral_losses: bool = True,
    neutral_loss_tol: float | None = None,
) -> dict:
    """
    将谱图（原始强度）离散化为官方风格的"双类特征"词袋矩阵。

    预处理（官方对齐，见 ms2lda_plan.md / api/preprocessing：
    min_frags=3, max_frags=500, min_intensity=0.001 以及原版
    min_peaks≈3-6、max_peaks=100、fragment_tol=0.005 的建议值）：
      1. 相对强度过滤：保留 intensity >= min_fragment_intensity × 谱内最大强度
         （官方 normalize_intensities 后按相对强度过滤，语义一致）；
      2. 每谱最大峰数：按强度降序保留 max_peaks_per_spectrum 个峰；
      3. 每谱最小峰数：过滤后峰数 < min_peaks_per_spectrum 的谱图**丢弃**
         （官方 require_minimum_number_of_peaks），并记录被丢弃的 feature_id；
      4. 特征分箱：
         - 碎片词：round(fragment_mz, decimals)
         - 中性丢失词（use_neutral_losses=True）：loss = precursor_mz − fragment_mz
           对 fragment_mz < precursor_mz 的每个峰生成，round(loss, decimals_loss)
           —— 与官方 combine_features(dataset_frag, dataset_loss) 一致，
           每个峰既贡献一个碎片词也贡献一个对应的丢失词；
      5. 词汇表 = 碎片 bins（升序）拼接 丢失 bins（升序）。

    词权重：沿用现有实现的**强度加权伪计数**（LDA 词袋计数）。
    官方原版以特征出现计数/伪计数进行推断（变分推断接受非负权重），
    sklearn LDA 亦接受非负浮点伪计数，语义对齐近似的说明见 plan.md。

    Returns
    -------
    dict with keys:
        doc_term            : np.ndarray (n_kept × n_vocab) 文档-词矩阵
        feature_bins        : np.ndarray (n_vocab,) 每个词的 m/z bin 值
        feature_types       : np.ndarray (n_vocab,) 'fragment' | 'neutral_loss'
        feature_ids         : list[str] 保留谱图的 feature_id（顺序与行一致）
        dropped_spectra     : list[str] 因峰数不足被丢弃的谱图 feature_id
        total_counts        : float  词袋总计数（供摘要）
        frag_bin_count      : int
        loss_bin_count      : int
    """
    decimals = _bin_precision(fragment_tol)
    if neutral_loss_tol is None:
        decimals_loss = decimals
    else:
        decimals_loss = _bin_precision(neutral_loss_tol)

    # ── 第一遍：逐谱过滤 + 收集 (type, bin) 构建词汇表 ──
    kept, dropped = [], []
    all_words: list[tuple[str, float]] = []  # (feature_type, mz_bin)
    for sp in spectra:
        mz = sp["mz_array"]
        intensity = sp["intensity_array"]
        max_int = float(intensity.max()) if len(intensity) > 0 else 1.0
        if max_int <= 0:
            max_int = 1.0
        keep = intensity >= (min_fragment_intensity * max_int)
        mz_filt = mz[keep]
        int_filt = intensity[keep]
        if len(mz_filt) > max_peaks_per_spectrum:
            top_idx = np.argsort(int_filt)[-max_peaks_per_spectrum:]
            mz_filt = mz_filt[top_idx]
            int_filt = int_filt[top_idx]

        if len(mz_filt) < min_peaks_per_spectrum:
            dropped.append(sp["feature_id"])
            continue

        kept.append({"mz": mz_filt, "intensity": int_filt,
                     "precursor_mz": sp.get("precursor_mz"),
                     "feature_id": sp["feature_id"]})

        for m in mz_filt:
            all_words.append(("fragment", round(float(m), decimals)))
        if use_neutral_losses and sp.get("precursor_mz"):
            pmz = float(sp["precursor_mz"])
            for m in mz_filt:
                loss = pmz - float(m)
                if loss > 0:
                    loss_bin = round(loss, decimals_loss)
                    if loss_bin > 0:
                        all_words.append(("neutral_loss", loss_bin))

    # ── 词汇表：碎片升序 + 丢失升序 ──
    frag_bins = sorted({w for t, w in all_words if t == "fragment"})
    loss_bins = sorted({w for t, w in all_words if t == "neutral_loss"})
    vocab: list[tuple[str, float]] = ([("fragment", b) for b in frag_bins]
                                      + [("neutral_loss", b) for b in loss_bins])
    n_vocab = len(vocab)
    if n_vocab < 5:
        raise ValueError(
            f"特征词汇表过小 ({n_vocab} 个唯一 bins)，请降低 fragment_tol 或 "
            f"min_fragment_intensity"
        )
    vocab_to_idx = {w: i for i, w in enumerate(vocab)}

    # ── 第二遍：构建文档-词矩阵 ──
    n_kept = len(kept)
    doc_term = np.zeros((n_kept, n_vocab), dtype=np.float64)
    feature_ids = []
    for i, rec in enumerate(kept):
        feature_ids.append(rec["feature_id"])
        pmz = rec["precursor_mz"]
        for m, val in zip(rec["mz"], rec["intensity"]):
            idx = vocab_to_idx.get(("fragment", round(float(m), decimals)))
            if idx is not None:
                doc_term[i, idx] += float(val)
            if use_neutral_losses and pmz:
                loss = float(pmz) - float(m)
                if loss > 0:
                    loss_bin = round(loss, decimals_loss)
                    if loss_bin > 0:
                        idx_l = vocab_to_idx.get(("neutral_loss", loss_bin))
                        if idx_l is not None:
                            doc_term[i, idx_l] += float(val)

    feature_bins = np.array([b for _t, b in vocab], dtype=np.float64)
    feature_types = np.array([t for t, _b in vocab], dtype=object)

    return {
        "doc_term": doc_term,
        "feature_bins": feature_bins,
        "feature_types": feature_types,
        "feature_ids": feature_ids,
        "dropped_spectra": dropped,
        "total_counts": float(doc_term.sum()),
        "frag_bin_count": len(frag_bins),
        "loss_bin_count": len(loss_bins),
        "n_kept": n_kept,
        "n_dropped": len(dropped),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 3. 常见中性丢失自动注释（本地字典，近似）
# ═══════════════════════════════════════════════════════════════════════════════

# 官方注释依据：ms2lda.org 平台支持对 Mass2Motif 存储/编辑注释
# （Rogers et al. 2019, btx582），并维护 MotifDB 预注释库
# （van der Hooft et al. Faraday Discuss. 2019, 10.1039/C8FD00235E）。
# 此处实现一个**本地近似**：基于常见中性丢失单同位素质量字典，
# 按容差匹配 motif 的 top 丢失特征给出化学注释。
# key: 单同位素质量（Da）；value: (通用名, 元素组成)
# 质量按单同位素元素 mass: H=1.007825, C=12.000000, N=14.003074,
# O=15.994915, S=31.972071, P=30.973762 计算。
NEUTRAL_LOSS_ANNOTATIONS: dict[float, tuple[str, str]] = {
    15.9949: ("oxygen", "O"),
    17.0265: ("ammonia", "NH3"),
    18.0106: ("water", "H2O"),
    28.0062: ("carbon monoxide", "CO"),
    28.0313: ("ethylene", "C2H4"),
    30.0106: ("formaldehyde", "CH2O"),
    32.0262: ("methanol", "CH4O"),
    42.0106: ("ketene", "C2H2O"),
    44.0262: ("acetaldehyde", "C2H4O"),
    44.9977: ("carbon dioxide", "CO2"),
    46.0055: ("formic acid", "CH2O2"),
    46.0419: ("ethanol", "C2H6O"),
    56.0262: ("acrolein", "C3H4O"),
    58.0419: ("acetone", "C3H6O"),
    60.0211: ("acetic acid", "C2H4O2"),
    62.0368: ("ethylene glycol", "C2H6O2"),
    68.0262: ("furan", "C4H4O"),
    74.0368: ("hydroxyacetaldehyde/lactic acid", "C3H6O2"),
    79.9568: ("sulfur trioxide", "SO3"),
    79.9663: ("metaphosphoric acid", "HPO3"),
    84.0211: ("methylglyoxal", "C4H4O2"),
    88.0524: ("butyric acid", "C4H8O2"),
    91.0548: ("tropylium", "C7H7"),
    97.9674: ("sulfuric acid", "H2SO4"),
    97.9769: ("phosphoric acid", "H3PO4"),
    102.0317: ("acetic anhydride residue", "C4H6O3"),
    105.0340: ("benzoyl", "C7H5O"),
    120.0575: ("acetylbenzene/styrene oxide", "C8H8O"),
    132.0423: ("pentose", "C5H8O4"),
    146.0579: ("deoxyhexose", "C6H10O4"),
    162.0528: ("hexose", "C6H10O5"),
    176.0321: ("hexuronic acid", "C6H8O6"),
}

_DEFAULT_ANNOTATION_TOL = 0.005


def _annotate_neutral_losses(
    loss_mz_values: list[float],
    tol: float = _DEFAULT_ANNOTATION_TOL,
    max_annotations: int = 3,
) -> str:
    """
    对 motif 的 top 中性丢失做本地字典注释（**近似**，官方为 MotifDB/MAG）。

    Parameters
    ----------
    loss_mz_values : list of float
        按概率降序的丢失特征 m/z 列表。
    tol : float
        注释匹配容差（Da），默认 0.005，与 fragment_tol 默认一致。
    max_annotations : int
        最多返回几条注释。

    Returns
    -------
    str
        "162.053 Da≈hexose (C6H10O5); 18.011 Da≈water (H2O)" 形式；
        无匹配时返回空字符串。
    """
    matched: list[str] = []
    used_names: set[str] = set()
    for loss in loss_mz_values:
        for exact_mass, (name, comp) in sorted(
                NEUTRAL_LOSS_ANNOTATIONS.items(), key=lambda kv: abs(kv[0] - loss)):
            if abs(loss - exact_mass) <= tol and name not in used_names:
                used_names.add(name)
                matched.append(f"{loss:.3f} Da≈{name} ({comp})")
                break
        if len(matched) >= max_annotations:
            break
    return "; ".join(matched)


# ═══════════════════════════════════════════════════════════════════════════════
# 4. 主实现
# ═══════════════════════════════════════════════════════════════════════════════

def molecular_networking_ms2lda_impl(
    input_mgf: str,
    output_dir: str,
    n_motifs: int = 300,
    fragment_tol: float = 0.005,
    min_fragment_intensity: float = 0.01,
    n_iterations: int = 1000,
    random_seed: int = 42,
    # ── 以下为尾部追加的可选参数（默认值不改变现有行为）──
    *,
    use_neutral_losses: bool = True,
    min_peaks_per_spectrum: int = 3,
    max_peaks_per_spectrum: int = 100,
    neutral_loss_tol: float | None = None,
    min_spectra_hard_limit: int = 10,
    warn_min_spectra: int = 20,
    auto_annotate: bool = True,
    annotation_tol: float = _DEFAULT_ANNOTATION_TOL,
    max_annotations_per_motif: int = 3,
):
    """
    使用 MS2LDA（Latent Dirichlet Allocation）从 MS/MS 谱图中发现 Mass2Motifs。

    官方对齐改进（相对原实现）：
      - 特征 = 碎片离子 + 中性丢失两类"词"（官方核心设计，PNAS 2016）；
      - 官方预处理：相对强度过滤 → 每谱最大峰数截断 → 每谱最小峰数过滤
        （不足的谱图丢弃并记录）；
      - Mass2Motif 注释：基于常见中性丢失字典的本地自动注释（近似）；
      - 推断引擎：sklearn LatentDirichletAllocation（本项目决策，官方为
        NumPy/SciPy 变分推断，语义对齐近似，局限见 ms2lda_plan.md）。

    Parameters（既有参数含义不变）
    ----------
    input_mgf : str
        差异代谢物 MS/MS 谱图 MGF 文件路径。
    output_dir : str
        输出目录。
    n_motifs : int, default=300
        要发现的 Mass2Motif 数量（LDA 主题数）。官方建议与谱图数相关，
        谱少时下调（默认 300，谱图数小于 n_motifs 时自动取 max(10, n//2)）。
    fragment_tol : float, default=0.005
        碎片离散化 m/z 容差（Da）。0.005 Da 适合 Orbitrap 高分辨数据，
        0.01 Da 适合 TOF 数据。
    min_fragment_intensity : float, default=0.01
        最小碎片相对强度（相对于谱图最高峰）。低于此值的碎片被忽略。
    n_iterations : int, default=1000
        LDA 训练最大迭代次数（官方默认 1000）。
    random_seed : int, default=42
        随机种子，保证结果可重现。

    New parameters（尾部追加）
    -------------------------
    use_neutral_losses : bool, default=True
        是否生成中性丢失特征（loss = precursor_mz − fragment_mz）。
        官方核心设计；关闭则退化为仅碎片特征（与原实现一致）。
    min_peaks_per_spectrum : int, default=3
        每谱最小峰数（过滤后）。峰数不足的谱图丢弃（官方建议 3-6 个峰）。
    max_peaks_per_spectrum : int, default=100
        每谱最大峰数（按强度截断），官方默认 100（MS2LDA 2.0 默认 500）。
        对应原 _bin_fragments_for_lda 的 max_fragments_per_spectrum。
    neutral_loss_tol : float or None, default=None
        中性丢失分箱容差；None 时与 fragment_tol 一致（官方同源容差）。
    min_spectra_hard_limit : int, default=10
        硬性谱图数下限（保留原行为，低于此值抛 ValueError）。
    warn_min_spectra : int, default=20
        谱图数低于此值时打印警告（官方建议 >20 谱结果更可靠；仅警告不中断）。
    auto_annotate : bool, default=True
        是否对 motif 的 top 中性丢失做本地字典注释（近似 MotifDB）。
    annotation_tol : float, default=0.005
        注释匹配容差（Da）。
    max_annotations_per_motif : int, default=3
        每个 motif 最多注释条数。

    Outputs（文件名不变，字段只增不减）
    -----------------------------------
    {output_dir}/
    ├── mass2motifs.csv                 — Mass2Motif 详情
    │     原列: motif_id, total_load, n_top_spectra, top_spectra,
    │           top_fragments, top_frag_mz
    │     新增: top_losses, top_loss_mz, n_frag_features, n_loss_features,
    │           motif_annotation
    ├── spectra_motif_scores.csv        — 谱图 × Motif 概率矩阵（格式不变）
    ├── motif_fragment_distribution.csv — Motif × 特征概率分布
    │     原列: fragment_mz（碎片行保留；丢失去行为空）
    │     新增: feature_type, feature_id, loss_mz
    └── ms2lda_summary.txt              — 统计摘要（原段落 + 丢失词汇/
                                            谱图过滤/注释统计段落）
    """
    from sklearn.decomposition import LatentDirichletAllocation

    print("\n[MS2LDA] 开始 Mass2Motif 发现 (官方对齐改进版)...")
    print(f"  MGF: {input_mgf}")
    print(f"  n_motifs={n_motifs}, fragment_tol={fragment_tol}, "
          f"min_intensity={min_fragment_intensity}, n_iterations={n_iterations}, "
          f"seed={random_seed}, use_neutral_losses={use_neutral_losses}, "
          f"min_peaks={min_peaks_per_spectrum}")

    t_start = time.time()

    # ========== 输入验证 ==========
    if not os.path.isfile(input_mgf):
        raise FileNotFoundError(f"MGF 文件未找到: {input_mgf}")
    os.makedirs(output_dir, exist_ok=True)

    # ========== 1. 解析 MGF（原始强度，本地副本）==========
    print("\n  [Step 1/6] 解析 MGF 谱图（原始强度）...")
    spectra = _parse_mgf_raw(input_mgf)
    n_spectra = len(spectra)

    if n_spectra < min_spectra_hard_limit:
        raise ValueError(
            f"仅 {n_spectra} 个谱图，MS2LDA 需要至少 {min_spectra_hard_limit} 个谱图。"
            f"当前数据量不足以发现可靠的 Mass2Motif。"
        )
    if n_spectra < warn_min_spectra:
        print(f"    ⚠️ MS2LDA 官方建议 > {warn_min_spectra} 个谱图以获得可靠结果，"
              f"当前 {n_spectra} 个谱图仍可运行，但 Mass2Motif 统计意义有限。")

    # 自动调整 n_motifs
    if n_motifs >= n_spectra:
        n_motifs = max(10, n_spectra // 2)
        print(f"    ⚠️ n_motifs 自动调整: {n_motifs} (谱图数={n_spectra})")

    print(f"    谱图数: {n_spectra}, Mass2Motif 数: {n_motifs}")

    # ========== 2. 特征离散化（碎片 + 中性丢失，官方预处理）==========
    print("\n  [Step 2/6] 特征离散化（碎片 + 中性丢失）...")
    fm = _build_feature_matrix(
        spectra=spectra,
        fragment_tol=fragment_tol,
        min_fragment_intensity=min_fragment_intensity,
        max_peaks_per_spectrum=max_peaks_per_spectrum,
        min_peaks_per_spectrum=min_peaks_per_spectrum,
        use_neutral_losses=use_neutral_losses,
        neutral_loss_tol=neutral_loss_tol,
    )
    doc_term = fm["doc_term"]
    feature_bins = fm["feature_bins"]
    feature_types = fm["feature_types"]
    feature_ids = fm["feature_ids"]
    n_vocab = len(feature_bins)
    total_counts = fm["total_counts"]
    n_kept = fm["n_kept"]
    n_dropped = fm["n_dropped"]

    if n_kept < min_spectra_hard_limit:
        raise ValueError(
            f"经每谱最小峰数过滤后仅剩 {n_kept} 个谱图（丢弃 {n_dropped} 个），"
            f"低于硬下限 {min_spectra_hard_limit}。"
        )

    print(f"    特征词汇表: {n_vocab} bins "
          f"(碎片 {fm['frag_bin_count']} + 丢失 {fm['loss_bin_count']})")
    print(f"    文档-词矩阵: {n_kept} 谱图 × {n_vocab} features "
          f"(丢弃 {n_dropped} 个峰数不足的谱图)")
    print(f"    总特征计数: {total_counts:.1f}")

    # ========== 3. LDA 训练（sklearn 近似变分推断）==========
    print(f"\n  [Step 3/6] LDA 模型训练 (sklearn, {n_iterations} 次迭代)...")
    lda = LatentDirichletAllocation(
        n_components=n_motifs,
        max_iter=n_iterations,
        learning_method="batch",
        random_state=random_seed,
        n_jobs=1,
        verbose=0,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        lda.fit(doc_term)

    topic_word = lda.components_  # (n_motifs, n_vocab)
    doc_topic = lda.transform(doc_term)  # (n_kept, n_motifs)

    perpl = lda.perplexity(doc_term)
    print(f"    训练完成, 困惑度 (perplexity): {perpl:.2f}")

    # ========== 4. 提取 Mass2Motif 特征（碎片/丢失分别输出 + 注释）==========
    print("\n  [Step 4/6] 提取 Mass2Motif 特征...")
    is_frag = feature_types == "fragment"
    loss_bins = feature_bins[~is_frag]

    motif_details = []
    for motif_idx in range(n_motifs):
        frag_weights = topic_word[motif_idx]
        frag_prob = frag_weights / (frag_weights.sum() + 1e-10)

        # --- top 碎片（prob > 1e-6 全部保留，最多 20）---
        top_n = min(20, n_vocab)
        top_idx_all = np.argsort(frag_prob)[-top_n:][::-1]
        top_frags = []
        for idx in top_idx_all:
            if is_frag[idx] and frag_prob[idx] > 1e-6:
                top_frags.append({
                    "mz": round(float(feature_bins[idx]), 4),
                    "probability": round(float(frag_prob[idx]), 6),
                })
                if len(top_frags) >= 20:
                    break

        # --- top 中性丢失（prob > 1e-6 全部保留，最多 10）---
        top_losses = []
        if loss_bins.size > 0:
            loss_prob = np.where(is_frag, 0.0, frag_prob)
            top_idx_loss = np.argsort(loss_prob)[-10:][::-1]
            for idx in top_idx_loss:
                if not is_frag[idx] and frag_prob[idx] > 1e-6:
                    top_losses.append({
                        "mz": round(float(feature_bins[idx]), 4),
                        "probability": round(float(frag_prob[idx]), 6),
                    })
                    if len(top_losses) >= 10:
                        break

        # --- 天然丢失注释（本地字典，近似 MotifDB）---
        annotation = ""
        if auto_annotate and top_losses:
            annotation = _annotate_neutral_losses(
                [t["mz"] for t in top_losses],
                tol=annotation_tol,
                max_annotations=max_annotations_per_motif,
            )

        # --- 谱图载荷 / top 谱图（与原实现一致）---
        motif_load = doc_topic[:, motif_idx].sum()
        top_spectra_idx = np.argsort(doc_topic[:, motif_idx])[-5:][::-1]
        top_spectra = [feature_ids[i] for i in top_spectra_idx
                       if doc_topic[i, motif_idx] > 0.01]

        n_frag_features = int((is_frag & (frag_prob > 1e-6)).sum())
        n_loss_features = int(((~is_frag) & (frag_prob > 1e-6)).sum())

        motif_details.append({
            "motif_id": f"Motif_{motif_idx + 1:04d}",
            "total_load": round(float(motif_load), 4),
            "n_top_spectra": len(top_spectra),
            "top_spectra": "|".join(top_spectra[:5]),
            "top_fragments": json.dumps(top_frags, ensure_ascii=False),
            "top_frag_mz": "|".join(str(f["mz"]) for f in top_frags[:10]),
            # ── 新增列（G3/G4）──
            "top_losses": json.dumps(top_losses, ensure_ascii=False),
            "top_loss_mz": "|".join(str(_l["mz"]) for _l in top_losses[:10]),
            "n_frag_features": n_frag_features,
            "n_loss_features": n_loss_features,
            "motif_annotation": annotation,
        })

    motif_df = pd.DataFrame(motif_details)
    motif_df = motif_df.sort_values("total_load", ascending=False).reset_index(drop=True)

    n_active = (motif_df["n_top_spectra"] > 0).sum()
    n_annotated = (motif_df["motif_annotation"] != "").sum()
    print(f"    活跃 Mass2Motif: {n_active}/{n_motifs}, "
          f"含丢失特征 motif: {(motif_df['n_loss_features'] > 0).sum()}, "
          f"自动注释 motif: {n_annotated}")

    # ========== 5. 导出 ==========
    print("\n  [Step 5/6] 导出 MS2LDA 结果...")

    # --- Mass2Motif 详情 ---
    motifs_out = os.path.join(output_dir, "mass2motifs.csv")
    motif_df.to_csv(motifs_out, index=False)
    print(f"    ✅ {motifs_out}")

    # --- 谱图-Motif 矩阵（格式不变）---
    sm_df = pd.DataFrame(
        doc_topic,
        index=feature_ids,
        columns=[f"Motif_{i + 1:04d}" for i in range(n_motifs)],
    )
    sm_df.index.name = "feature_id"
    sm_out = os.path.join(output_dir, "spectra_motif_scores.csv")
    sm_df.to_csv(sm_out)
    print(f"    ✅ {sm_out}")

    # --- Motif × 特征全概率分布（保留 fragment_mz 列，新增特征类型列）---
    mf_data = {}
    for motif_idx in range(n_motifs):
        prob = topic_word[motif_idx] / (topic_word[motif_idx].sum() + 1e-10)
        mf_data[f"Motif_{motif_idx + 1:04d}"] = prob
    mf_df = pd.DataFrame(mf_data)
    mf_df.insert(0, "feature_type",
                 np.where(is_frag, "fragment", "neutral_loss"))
    frag_col = np.where(is_frag, feature_bins, np.nan)
    loss_col = np.where(~is_frag, feature_bins, np.nan)
    mf_df.insert(1, "feature_id",
                 [_feature_id(t, b) for t, b in zip(feature_types, feature_bins)])
    mf_df.insert(2, "fragment_mz", np.round(frag_col, 4))
    mf_df.insert(3, "loss_mz", np.round(loss_col, 4))
    # fragment_mz 列仍为首语义列，脚本按列名读取不受影响
    mf_out = os.path.join(output_dir, "motif_fragment_distribution.csv")
    mf_df.to_csv(mf_out, index=False)
    print(f"    ✅ {mf_out}  ({fm['frag_bin_count']} 碎片 + "
          f"{fm['loss_bin_count']} 丢失特征行)")

    # ========== 6. 摘要 ==========
    t_elapsed = time.time() - t_start
    summary = [
        "=" * 60,
        "  MS2LDA Mass2Motif 发现 — 统计摘要",
        "=" * 60,
        f"  MGF: {input_mgf}",
        f"  谱图数: {n_spectra} (过滤后 {n_kept}, 丢弃 {n_dropped})",
        f"  Mass2Motif 数: {n_motifs}",
        f"  活跃 Motif 数: {n_active}",
        f"  特征词汇表: {n_vocab} bins "
        f"(碎片 {fm['frag_bin_count']}, 中性丢失 {fm['loss_bin_count']})",
        f"  总特征计数: {total_counts:.1f}",
        f"  困惑度: {perpl:.2f}",
        f"  自动注释 motif 数: {n_annotated} (本地中性丢失字典, 近似)",
        f"  参数: fragment_tol={fragment_tol}, "
        f"min_intensity={min_fragment_intensity}, "
        f"n_iterations={n_iterations}, "
        f"use_neutral_losses={use_neutral_losses}, "
        f"min_peaks_per_spectrum={min_peaks_per_spectrum}",
        # 谱图过滤明细（G2 官方预处理）
        "",
        "  谱图过滤明细 (每谱最小峰数):",
        f"    丢弃谱图: {n_dropped}",
        f"    丢弃 feature_id: {','.join(fm['dropped_spectra'][:20])}"
        + ("..." if len(fm["dropped_spectra"]) > 20 else ""),
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    if n_active >= 5:
        summary.append("  Top 5 Mass2Motifs:")
        for _, row in motif_df.head(5).iterrows():
            summary.append(f"    {row['motif_id']}: "
                           f"载荷={row['total_load']:.1f}, "
                           f"碎片={row['top_frag_mz'][:60]}..., "
                           f"丢失={row['top_loss_mz'][:60]}..., "
                           f"注释={row['motif_annotation'][:60]}")
    summary.append("=" * 60)

    summary_out = os.path.join(output_dir, "ms2lda_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary))
    for line in summary:
        print(line)

    print("\n✅ [MS2LDA] Mass2Motif 发现完成!")
    print("   提示: 每个 Mass2Motif 的 top 碎片与 top 中性丢失模式可能对应特定子结构。")
    print("   例如: 持续出现的 162.053 Da 丢失 ≈ 己糖基团 (C6H10O5)。")

    # --- 生成图表（原有调用，字段兼容）---
    precursor_mz_vals = [sp["precursor_mz"] for sp in spectra if sp["precursor_mz"]]
    generate_network_figures(
        method="ms2lda",
        output_dir=output_dir,
        motif_df=motif_df,
        spectra_motif_scores_csv=os.path.join(output_dir, "spectra_motif_scores.csv"),
        title_prefix="MS2LDA",
        precursor_mz_values=precursor_mz_vals if precursor_mz_vals else None,
    )


# 向后兼容别名：若外部以旧名 _bin_fragments_for_lda 语义引用，提示改用新函数。
def _bin_fragments_for_lda(*args, **kwargs):
    """弃用占位：官方对齐版使用 `_build_feature_matrix`（含中性丢失特征）。"""
    raise NotImplementedError(
        "已由 _build_feature_matrix 取代（官方对齐版：碎片+中性丢失双类特征）。"
    )
# ═══════════════════════════════════════════════════════════════════════════════
# MolNetEnhancer — 分子网络增强注释与化学分类
# ═══════════════════════════════════════════════════════════════════════════════
# 参考: Ernst et al. Metabolites, 2019, 9(7), 144
#       https://doi.org/10.3390/metabo9070144
#
# MolNetEnhancer 的核心功能：
#   1. 整合网络拓扑 + 谱库注释 + 化学分类信息
#   2. 注释传播 — 已注释节点帮助推断同一分子家族中未注释节点的化学类别
#   3. 化学分类富集 — 在分子家族层面统计化学类别分布
#   4. 输出增强网络 → Cytoscape 可视化，用化学分类着色


CLASSYFIRE_LEVELS: tuple[str, ...] = (
    "kingdom",
    "superclass",
    "class",
    "subclass",
    "direct_parent",
)

# 层级 → 输出列名
LEVEL_COLUMNS: dict[str, str] = {
    "kingdom": "chemical_kingdom",
    "superclass": "chemical_superclass",
    "class": "chemical_class",
    "subclass": "chemical_subclass",
    "direct_parent": "chemical_direct_parent",
}

UNKNOWN = "unknown"


# ═══════════════════════════════════════════════════════════════════════════════
# 启发式类别 → ClassyFire 层级 映射表
# ═══════════════════════════════════════════════════════════════════════════════
# 依据（详见 molnetenhancer_plan.md §官方依据）：
#   - ClassyFire/ChemOnt 层级名取自 classyfire.wishartlab.com 的 taxonomy 页面与
#     Feunang et al. 2016 (J Cheminform 8:61)（GNPS MolNetEnhancer 文档引用）。
#   - 下表 kingdom 层对本项目可命中的代谢物几乎全部落在 "Organic compounds"；
#     无碳 SMILES 落在 "Inorganic compounds"（ClassyFire 四个 kingdom 之二，
#     其余 kingdom 在本数据集不命中）。
#   - superclass/class/subclass 取 ClassyFire 真实节点名；启发式无法可靠推断的
#     层级置 UNKNOWN —— 这是"离线近似"的本质，任何层级都不做臆造命名。
CLASSYFIRE_TAXONOMY_MAP: dict[str, dict[str, str]] = {
    # 现有启发式类别 → {level: ClassyFire 节点名}
    "Carbohydrates and carbohydrate conjugates": {
        "kingdom": "Organic compounds",
        "superclass": "Organic oxygen compounds",
        "class": "Organooxygen compounds",
        "subclass": "Carbohydrates and carbohydrate conjugates",
        "direct_parent": UNKNOWN,
    },
    "Amino acids, peptides, and analogues": {
        "kingdom": "Organic compounds",
        "superclass": "Organic acids and derivatives",
        "class": "Carboxylic acids and derivatives",
        "subclass": "Amino acids, peptides, and analogues",
        "direct_parent": UNKNOWN,
    },
    "Lipids and lipid-like molecules": {
        "kingdom": "Organic compounds",
        "superclass": "Lipids and lipid-like molecules",
        "class": UNKNOWN,       # 脂肪酸/甘油酯/鞘脂等类层不同，启发式不细分
        "subclass": UNKNOWN,
        "direct_parent": UNKNOWN,
    },
    "Flavonoids": {
        "kingdom": "Organic compounds",
        "superclass": "Phenylpropanoids and polyketides",
        "class": "Flavonoids",  # ClassyFire 中黄酮是 class 节点
        "subclass": UNKNOWN,    # 黄酮醇/黄烷酮等 subclass 不细分
        "direct_parent": UNKNOWN,
    },
    "Terpenoids": {
        "kingdom": "Organic compounds",
        "superclass": "Lipids and lipid-like molecules",
        "class": "Prenol lipids",  # ClassyFire 萜类所在 class
        "subclass": UNKNOWN,       # 单萜/倍半萜等位于 subclass，启发式不细分
        "direct_parent": UNKNOWN,
    },
    "Alkaloids and derivatives": {
        "kingdom": "Organic compounds",
        "superclass": "Alkaloids and derivatives",
        "class": UNKNOWN,
        "subclass": UNKNOWN,
        "direct_parent": UNKNOWN,
    },
    "Phenylpropanoids and polyketides": {
        "kingdom": "Organic compounds",
        "superclass": "Phenylpropanoids and polyketides",
        "class": UNKNOWN,
        "subclass": UNKNOWN,
        "direct_parent": UNKNOWN,
    },
    "Nucleosides, nucleotides, and analogues": {
        "kingdom": "Organic compounds",
        "superclass": "Nucleosides, nucleotides, and analogues",
        "class": UNKNOWN,
        "subclass": UNKNOWN,
        "direct_parent": UNKNOWN,
    },
    "Benzenoids": {
        "kingdom": "Organic compounds",
        "superclass": "Benzenoids",
        "class": UNKNOWN,
        "subclass": UNKNOWN,
        "direct_parent": UNKNOWN,
    },
    "Inorganic compounds": {
        "kingdom": "Inorganic compounds",
        "superclass": UNKNOWN,
        "class": UNKNOWN,
        "subclass": UNKNOWN,
        "direct_parent": UNKNOWN,
    },
}


def _empty_hierarchy() -> dict[str, Any]:
    """返回全部层级 UNKNOWN 的记录（含兼容键 category/confidence 与结构审计键）。"""
    rec: dict[str, Any] = {
        "category": UNKNOWN,
        "confidence": "low",
        "rule_id": "",
        "structure_evidence": "",
        "is_glycoside": False,
        "ambiguous": False,
        "alternative_categories": "",
        "smiles_valid": None,
        "smiles_canonical": "",
    }
    for lvl in CLASSYFIRE_LEVELS:
        rec[lvl] = UNKNOWN
    return rec


def _hierarchy_record(
    category: str,
    confidence: str = "low",
    *,
    rule_id: str = "",
    structure_evidence: str = "",
    is_glycoside: bool = False,
    ambiguous: bool = False,
    alternatives: str = "",
    overrides: dict[str, str] | None = None,
    smiles_valid: bool | None = None,
    smiles_canonical: str = "",
) -> dict[str, Any]:
    """把 category 映射为完整层级记录（category 列为最高可得层级名）。

    ``confidence`` 取 high/medium/low/propagated/external；结构特异骨架用 high，
    名称候选低置信兜底，外部可靠类别保留 external 来源。``overrides`` 允许在
    taxonomy 映射之上细化某一层（例如把黄酮 subclass 写成 Flavonols）。
    """
    rec = _empty_hierarchy()
    rec["category"] = category if category else UNKNOWN
    rec["confidence"] = confidence
    rec["rule_id"] = rule_id
    rec["structure_evidence"] = structure_evidence
    rec["is_glycoside"] = bool(is_glycoside)
    rec["ambiguous"] = bool(ambiguous)
    rec["alternative_categories"] = alternatives
    rec["smiles_valid"] = smiles_valid
    rec["smiles_canonical"] = smiles_canonical
    if category in CLASSYFIRE_TAXONOMY_MAP:
        for lvl in CLASSYFIRE_LEVELS:
            rec[lvl] = CLASSYFIRE_TAXONOMY_MAP[category][lvl]
    if overrides:
        for lvl, val in overrides.items():
            if lvl in CLASSYFIRE_LEVELS and val:
                rec[lvl] = val
    return rec


# 名称候选的苷元/糖修饰词：苷元类别优先，糖基只作为修饰（避免黄酮糖苷被判成糖）。
_GLYCOSIDE_NAME_TOKENS: tuple[str, ...] = (
    "glucoside", "galactoside", "glycoside", "rhamnoside", "rutinoside",
    "arabinoside", "glucuronide", "sambubioside", "neohesperidoside",
    "sophoroside", "oside",
)


def _hierarchy_record_from_label(label: str, source: str | None = None) -> dict[str, Any]:
    """把外部（库/ClassyFire）类别标签转成层级记录，保留来源证据。"""
    text = str(label).strip()
    matched = None
    lowered = text.casefold()
    for key in CLASSYFIRE_TAXONOMY_MAP:
        if key.casefold() == lowered:
            matched = key
            break
    if matched is None:
        for key in CLASSYFIRE_TAXONOMY_MAP:
            if key.casefold() in lowered or lowered in key.casefold():
                matched = key
                break
    rec = _hierarchy_record(
        matched or text,
        "external",
        rule_id="external:classyfire",
        structure_evidence=f"external:{source or 'classyfire'}",
    )
    rec["category"] = matched or text
    return rec


# ═══════════════════════════════════════════════════════════════════════════════
# 1. 名称启发式分类（苷元优先，返回层级 + 规则/置信/糖苷字段）
# ═══════════════════════════════════════════════════════════════════════════════
def _parse_compound_name(name: str) -> dict[str, Any]:
    """
    从化合物名称中提取初步的化学分类线索（ClassyFire 不可用时的低置信后备）。

    顺序修正：先判苷元骨架（黄酮/酚酸等），再判糖类词，因此
    "quercetin-3-O-glucoside" 归黄酮（糖基记为修饰）而不是糖。
    返回兼容键 category/confidence + 五层层级 + rule_id/is_glycoside 等。
    """
    if not name or pd.isna(name):
        return _empty_hierarchy()

    name_lower = str(name).lower()
    has_glycoside_token = any(g in name_lower for g in _GLYCOSIDE_NAME_TOKENS)

    def _name_record(category: str, confidence: str, rule_id: str, token: str):
        return _hierarchy_record(
            category, confidence, rule_id=rule_id,
            structure_evidence=f"name_token:{token}",
            is_glycoside=has_glycoside_token,
        )

    # 黄酮类（含黄烷醇/黄酮醇/黄酮/异黄酮等，苷元优先于糖修饰）
    flavonoid_patterns = [
        "flavone", "flavonol", "flavanol", "flavan-3-ol", "flavanone", "flavanonol",
        "flavonoid", "isoflavone", "anthocyanin", "anthocyanidin", "catechin",
        "epicatechin", "gallocatechin", "theaflavin", "quercetin", "kaempferol",
        "apigenin", "luteolin", "genistein", "daidzein", "naringenin",
        "hesperetin", "rutin", "proanthocyanidin", "procyanidin",
    ]
    for p in flavonoid_patterns:
        if p in name_lower:
            return _name_record("Flavonoids", "medium", "flavonoid:name", p)

    # 苯丙素/羟基肉桂酸类（绿原酸、咖啡酸等）
    pp_patterns = [
        "cinnamic", "caffeic", "ferulic", "chlorogenic", "rosmarinic",
        "coumarin", "lignan", "curcumin", "hydroxycinnamic", "phenolic acid",
    ]
    for p in pp_patterns:
        if p in name_lower:
            return _name_record(
                "Phenylpropanoids and polyketides", "medium", "phenolic_acid:name", p
            )

    # 羟基苯甲酸类（没食子酸、原儿茶酸等，ClassyFire 归 Benzenoids）
    benzoic_patterns = ["gallic", "protocatechuic", "hydroxybenzoic", "vanillic",
                        "syringic", "salicylic"]
    for p in benzoic_patterns:
        if p in name_lower:
            return _name_record("Benzenoids", "medium", "phenolic_acid:name", p)

    # 氨基酸和肽类
    aa_patterns = [
        "amino acid", "alanine", "arginine", "asparagine", "aspartate",
        "cysteine", "glutamine", "glutamate", "glycine", "histidine",
        "isoleucine", "leucine", "lysine", "methionine", "phenylalanine",
        "proline", "serine", "threonine", "tryptophan", "tyrosine", "valine",
        "theanine", "dipeptide", "tripeptide", "peptide", "cyclopeptide",
    ]
    for p in aa_patterns:
        if p in name_lower:
            return _name_record(
                "Amino acids, peptides, and analogues", "medium", "amino_acid:name", p
            )

    # 脂质
    lipid_patterns = [
        "fatty acid", "palmitic", "stearic", "oleic", "linoleic", "linolenic",
        "arachidonic", "glycerol", "phospholipid", "sphingolipid", "ceramide",
        "monoglyceride", "diglyceride", "triglyceride", "acylcarnitine",
        "lysophosphatidyl", "phosphatidyl", "lipid",
    ]
    for p in lipid_patterns:
        if p in name_lower:
            return _name_record("Lipids and lipid-like molecules", "medium", "lipid:name", p)

    # 萜类
    terpenoid_patterns = [
        "terpene", "terpenoid", "monoterpene", "sesquiterpene", "diterpene",
        "triterpene", "carotenoid", "sterol", "steroid", "cholesterol",
        "ergosterol", "saponin", "limonene", "menthol",
    ]
    for p in terpenoid_patterns:
        if p in name_lower:
            return _name_record("Terpenoids", "medium", "terpenoid:name", p)

    # 生物碱
    alkaloid_patterns = [
        "alkaloid", "morphine", "caffeine", "theobromine", "theophylline",
        "nicotine", "atropine", "quinine", "berberine", "vinblastine",
        "vincristine", "colchicine", "piperine", "capsaicin", "ergotamine",
    ]
    for p in alkaloid_patterns:
        if p in name_lower:
            return _name_record("Alkaloids and derivatives", "medium", "alkaloid:name", p)

    # 核苷类
    nucleo_patterns = [
        "nucleoside", "nucleotide", "adenosine", "guanosine", "cytidine",
        "thymidine", "uridine", "inosine", "adenine", "guanine", "cytosine",
        "thymine", "uracil",
    ]
    for p in nucleo_patterns:
        if p in name_lower:
            return _name_record(
                "Nucleosides, nucleotides, and analogues", "medium", "nucleoside:name", p
            )

    # 糖类（仅在没有任何苷元线索时；苷元优先已在上面处理）
    sugar_patterns = [
        "glucose", "fructose", "sucrose", "maltose", "lactose", "galactose",
        "mannose", "xylose", "ribose", "arabinose", "fucose", "rhamnose",
        "glucoside", "galactoside", "glycoside", "disaccharide", "trisaccharide",
        "oligosaccharide", "sugar", "mannan", "glucan",
    ]
    for p in sugar_patterns:
        if p in name_lower:
            return _name_record(
                "Carbohydrates and carbohydrate conjugates", "medium", "carbohydrate:name", p
            )

    # 苯环类（通用低置信兜底，不得覆盖上面的特异骨架）
    if any(p in name_lower for p in ["benzoic", "phenol", "benzene", "phenyl"]):
        return _name_record("Benzenoids", "low", "benzenoid:name", "phenyl")

    return _empty_hierarchy()


# ═══════════════════════════════════════════════════════════════════════════════
# 2. SMILES 结构分类（RDKit 分子图优先；RDKit 缺失时退回字符串规则）
# ═══════════════════════════════════════════════════════════════════════════════
_RDKIT_MODULE: Any = None
_RDKIT_CHECKED = False
_SMARTS_CACHE: dict[str, Any] = {}

# 骨架 SMARTS：只看分子图，不依赖名称、feature ID 或样本分组。
# flavan-3-ol 必须带 2-位 B 芳环（chroman-3-ol 只是色满醇，不是黄酮）。
_FLAVONOID_SKELETONS: tuple[tuple[str, str], ...] = (
    ("flavonol", "O=c1c(O)c(-c2ccccc2)oc2ccccc12"),
    ("flavanonol", "O=C1C(O)C(-c2ccccc2)Oc2ccccc21"),
    ("flavone", "O=c1cc(-c2ccccc2)oc2ccccc12"),
    ("isoflavone", "O=c1c(-c2ccccc2)coc2ccccc12"),
    ("flavanone", "O=C1CC(-c2ccccc2)Oc2ccccc21"),
    ("flavan-3-ol", "O1c2ccccc2CC(O)C1c1ccccc1"),
    ("anthocyanidin", "[o+]1c(-c2ccccc2)cc2ccccc12"),
    ("chalcone", "O=C(/C=C/c1ccccc1)c1ccccc1"),
)
_FLAVONOID_SUBCLASS: dict[str, str] = {
    "flavonol": "Flavonols",
    "flavanonol": "Flavanonols",
    "flavone": "Flavones",
    "isoflavone": "Isoflavonoids",
    "flavanone": "Flavanones",
    "flavan-3-ol": "Flavanols",
    "anthocyanidin": "Anthocyanidins",
    "chalcone": "Chalcones",
}
_HYDROXYCINNAMIC = "O=C(O)C=Cc1ccccc1"
_HYDROXYBENZOIC = "O=C(O)c1ccccc1"
_AROMATIC_OH = "[OX2H]c"
_ALPHA_AMINO_ACID = "[NX3;H1,H2;!$(NC=O)][CX4][CX3](=O)[OX2H1,OX1-]"
_AMIDE_NH = "[NX3;H1][CX3](=[OX1])"
_GLYCOSIDIC_O: tuple[str, ...] = (
    "[CX4;R]1([OX2H0][#6])[OX2;R][CX4;R][CX4;R][CX4;R][CX4;R]1",
    "[CX4;R]1([OX2H0][#6])[OX2;R][CX4;R][CX4;R][CX4;R]1",
)
_GLYCOSIDIC_C: tuple[str, ...] = (
    "[CX4;R]1([c])[OX2;R][CX4;R][CX4;R][CX4;R][CX4;R]1",
    "[CX4;R]1([c])[OX2;R][CX4;R][CX4;R][CX4;R]1",
)
_LIPID_CHAIN = "[CX4][CX4][CX4][CX4][CX4][CX4][CX4][CX4]"
_TERPENOID: tuple[str, ...] = (
    "[CX4]=[CX4]([CX4])[CX4]", "CC(C)CCC", "C1CCC2(C)CCCC(C)(C)C2C1",
)
_RING_NITROGEN = "[#7;R]"
_ARENE = "c1ccccc1"
_CARBON_ATOM = "[#6]"
_SPECIFIC_RULE_PREFIXES = (
    "flavonoid:", "phenolic_acid:", "amino_acid:", "peptide:", "nucleoside:",
    "alkaloid:", "carbohydrate:", "lipid:", "terpenoid:",
)
# 仅凭一个含氮环不足以高置信判生物碱；降为 low，保留宽类。
_RING_NITROGEN_CONFIDENCE = "low"


def _load_rdkit():
    """延迟导入 RDKit；离线/缺少依赖时返回 None，由字符串规则后备。"""
    global _RDKIT_MODULE, _RDKIT_CHECKED
    if not _RDKIT_CHECKED:
        _RDKIT_CHECKED = True
        try:
            from rdkit import Chem
            _RDKIT_MODULE = Chem
        except Exception:
            _RDKIT_MODULE = None
    return _RDKIT_MODULE


def _compiled_smarts(pattern: str):
    Chem = _load_rdkit()
    if Chem is None:
        return None
    if pattern not in _SMARTS_CACHE:
        try:
            _SMARTS_CACHE[pattern] = Chem.MolFromSmarts(pattern)
        except Exception:
            _SMARTS_CACHE[pattern] = None
    return _SMARTS_CACHE[pattern]


def _has_smarts(mol, pattern: str) -> bool:
    smarts = _compiled_smarts(pattern)
    if smarts is None:
        return False
    try:
        return bool(mol.HasSubstructMatch(smarts))
    except Exception:
        return False


def _count_smarts(mol, pattern: str) -> int:
    smarts = _compiled_smarts(pattern)
    if smarts is None:
        return 0
    try:
        return len(mol.GetSubstructMatches(smarts))
    except Exception:
        return 0


def _has_nucleobase(mol) -> bool:
    """嘌呤/嘧啶类核碱基：六元芳环 ≥2 个 N，或含 ≥4 个 N 的稠合双环。"""
    try:
        rings = [set(r) for r in mol.GetRingInfo().AtomRings()]
    except Exception:
        return False

    def _n_count(atom_ids):
        return sum(
            mol.GetAtomWithIdx(i).GetAtomicNum() == 7 for i in atom_ids
        )

    for ring in rings:
        if len(ring) == 6 and _n_count(ring) >= 2:
            return True
    for i, r1 in enumerate(rings):
        for r2 in rings[i + 1:]:
            if len(r1 & r2) >= 2 and len(r1 | r2) >= 8 and _n_count(r1 | r2) >= 4:
                return True
    return False


def _has_sugar_moiety(mol) -> bool:
    """糖环判定：五/六元环恰好 1 个环 O，且 ≥3 个环碳带环外氧取代。

    仅一个含氧环（如四氢吡喃 O1CCCCC1）证据不足，不判为糖；游离糖/糖苷的
    羟基、CH2OH、糖苷键氧可满足该证据。
    """
    try:
        rings = [list(r) for r in mol.GetRingInfo().AtomRings()]
    except Exception:
        return False
    for ring in rings:
        if len(ring) not in (5, 6):
            continue
        ring_atoms = [mol.GetAtomWithIdx(i) for i in ring]
        if sum(atom.GetAtomicNum() == 8 for atom in ring_atoms) != 1:
            continue
        oxygenated = 0
        for atom in ring_atoms:
            if atom.GetAtomicNum() != 6:
                continue
            if any(
                nb.GetAtomicNum() == 8 and not nb.IsInRing()
                for nb in atom.GetNeighbors()
            ):
                oxygenated += 1
        if oxygenated >= 3:
            return True
    return False


def _specific_structure_hits(
    mol,
) -> list[tuple[str, str, str, str]]:
    """返回按优先级排序的 (rule_id, category, subclass, confidence) 特异骨架命中。

    只在有具体骨架证据时给高置信；仅凭含氮环等宽泛特征降为 low。
    """
    hits: list[tuple[str, str, str, str]] = []
    for name, pattern in _FLAVONOID_SKELETONS:
        if _has_smarts(mol, pattern):
            hits.append((
                f"flavonoid:{name}", "Flavonoids",
                _FLAVONOID_SUBCLASS.get(name, ""), "high",
            ))
    if _has_smarts(mol, _HYDROXYCINNAMIC) and _has_smarts(mol, _AROMATIC_OH):
        hits.append((
            "phenolic_acid:hydroxycinnamic", "Phenylpropanoids and polyketides",
            "Hydroxycinnamic acids and derivatives", "high",
        ))
    if _has_smarts(mol, _HYDROXYBENZOIC) and _has_smarts(mol, _AROMATIC_OH):
        hits.append((
            "phenolic_acid:hydroxybenzoic", "Benzenoids",
            "Benzoic acids and derivatives", "high",
        ))
    if _has_smarts(mol, _ALPHA_AMINO_ACID):
        hits.append((
            "amino_acid:alpha", "Amino acids, peptides, and analogues", "", "medium",
        ))
    if _count_smarts(mol, _AMIDE_NH) >= 2:
        hits.append((
            "peptide:amide_bonds", "Amino acids, peptides, and analogues", "", "medium",
        ))
    sugar = _has_sugar_moiety(mol)
    if sugar and _has_nucleobase(mol):
        hits.append((
            "nucleoside:base_sugar", "Nucleosides, nucleotides, and analogues", "",
            "medium",
        ))
    if _has_smarts(mol, _RING_NITROGEN):
        hits.append((
            "alkaloid:ring_nitrogen", "Alkaloids and derivatives", "",
            _RING_NITROGEN_CONFIDENCE,
        ))
    if _has_smarts(mol, _LIPID_CHAIN):
        hits.append((
            "lipid:long_chain", "Lipids and lipid-like molecules", "", "medium",
        ))
    for pattern in _TERPENOID:
        if _has_smarts(mol, pattern):
            hits.append((
                "terpenoid:isoprene", "Terpenoids", "", "low",
            ))
            break
    return hits


def _structure_classification(smiles: str) -> dict[str, Any] | None:
    """RDKit 分子图分类；RDKit 不可用时返回 None 交给字符串后备。"""
    Chem = _load_rdkit()
    if Chem is None:
        return None
    text = str(smiles).strip()
    if not text:
        return None
    try:
        from rdkit import rdBase

        # Invalid library structures are an expected input state, recorded
        # below as smiles_valid=False. Scope RDKit diagnostics to this parse
        # so optional candidate data do not emit application error traces.
        with rdBase.BlockLogs():
            mol = Chem.MolFromSmiles(text)
    except Exception:
        mol = None
    if mol is None:
        return _hierarchy_record(
            UNKNOWN, "low", rule_id="invalid_smiles",
            structure_evidence="rdkit_parse_failed", smiles_valid=False,
        )
    canonical = ""
    try:
        canonical = Chem.MolToSmiles(mol)
    except Exception:
        pass

    sugar = _has_sugar_moiety(mol)
    glycoside = any(
        _has_smarts(mol, p) for p in (_GLYCOSIDIC_O + _GLYCOSIDIC_C)
    )
    hits = _specific_structure_hits(mol)

    if hits:
        rule_id, category, subclass, confidence = hits[0]
        alt_categories: list[str] = []
        for _r, cat, _s, _c in hits[1:]:
            if cat != category and cat not in alt_categories:
                alt_categories.append(cat)
        overrides = {"subclass": subclass} if subclass else None
        rec = _hierarchy_record(
            category, confidence, rule_id=rule_id,
            structure_evidence=f"smarts:{rule_id}",
            is_glycoside=bool(sugar and glycoside),
            ambiguous=bool(alt_categories),
            alternatives="|".join(alt_categories),
            overrides=overrides,
            smiles_valid=True, smiles_canonical=canonical,
        )
        if sugar and glycoside:
            rec["rule_id"] = f"{rule_id}+glycoside"
            rec["structure_evidence"] = f"smarts:{rule_id};smarts:glycosidic_linkage"
        return rec

    # 无特异骨架：糖、长链之外的宽泛兜底
    if sugar:
        rec = _hierarchy_record(
            "Carbohydrates and carbohydrate conjugates", "medium",
            rule_id="carbohydrate:sugar_ring",
            structure_evidence="smarts:sugar_ring",
            is_glycoside=bool(glycoside),
            smiles_valid=True, smiles_canonical=canonical,
        )
        if glycoside:
            rec["rule_id"] = "carbohydrate:sugar_ring+glycoside"
            rec["structure_evidence"] = "smarts:sugar_ring;smarts:glycosidic_linkage"
        return rec
    if _has_smarts(mol, _ARENE):
        return _hierarchy_record(
            "Benzenoids", "low", rule_id="benzenoid:arene",
            structure_evidence="smarts:arene", is_glycoside=bool(glycoside),
            smiles_valid=True, smiles_canonical=canonical,
        )
    if _has_smarts(mol, _CARBON_ATOM):
        rec = _empty_hierarchy()
        rec["kingdom"] = "Organic compounds"
        rec["rule_id"] = "organic:no_specific_skeleton"
        rec["smiles_valid"] = True
        rec["smiles_canonical"] = canonical
        return rec
    return _hierarchy_record(
        "Inorganic compounds", "low", rule_id="inorganic:no_carbon",
        structure_evidence="smarts:no_carbon", smiles_valid=True,
        smiles_canonical=canonical,
    )


def _classify_by_smiles(smiles: str) -> dict[str, Any]:
    """SMILES 结构分类入口：RDKit 分子图优先，不可用时退回字符串规则。

    无效 SMILES 返回 Unknown（不臆造类别）；等价 SMILES（环编号/原子顺序不同）
    走同一分子图规则，因此类别一致。返回兼容键 category/confidence 与层级键。
    """
    if not smiles or pd.isna(smiles):
        return _empty_hierarchy()
    text = str(smiles).strip()
    if not text:
        return _empty_hierarchy()
    # 明显的非法字符（如中文/下划线）在无 RDKit 时也不能被字符串规则误判
    if not re.fullmatch(r"[A-Za-z0-9@+\-\[\]\(\)=#$:\\.\\/%*]+", text):
        return _hierarchy_record(
            UNKNOWN, "low", rule_id="invalid_smiles",
            structure_evidence="invalid_characters", smiles_valid=False,
        )
    structure = _structure_classification(text)
    if structure is not None:
        return structure
    return _classify_by_smiles_legacy(text)


def _classify_by_smiles_legacy(smiles: str) -> dict[str, Any]:
    """RDKit 不可用时的字符串规则后备（保留旧行为，降低确定性预期）。"""
    s = str(smiles)
    # 去除环闭合编号的版本，用于线性片段匹配
    s_nodigits = re.sub(r"\d", "", s)

    # --- 苯丙素类（必须在黄酮类之前，避免肉桂酸被误判）---
    if bool(re.search(r"C=C[/\\]?c\dccc\(O", s)) or bool(re.search(r"C=C[/\\]?c\dcc\(O\)c", s)):
        return _hierarchy_record(
            "Phenylpropanoids and polyketides", "medium",
            rule_id="phenolic_acid:hydroxycinnamic",
            structure_evidence="string_pattern:legacy",
        )

    # --- 黄酮类: C6-C3-C6 骨架 ---
    has_b_ring = bool(re.search(r"c\dccc\(O", s)) or bool(re.search(r"c\dcc\(O\)c", s))
    has_carbonyl = "=O" in s or "O=" in s
    if has_b_ring and has_carbonyl:
        return _hierarchy_record(
            "Flavonoids", "medium", rule_id="flavonoid:legacy",
            structure_evidence="string_pattern:legacy",
        )

    # --- 脂质类: 长碳氢链 ---
    if "CCCCCCCC" in s:
        return _hierarchy_record(
            "Lipids and lipid-like molecules", "medium", rule_id="lipid:legacy",
            structure_evidence="string_pattern:legacy",
        )

    # --- 氨基酸/肽类 ---
    if any(p in s_nodigits for p in ["NC(C)C(=O)O", "NC(Cc", "NC(CO)C(=O)O"]):
        return _hierarchy_record(
            "Amino acids, peptides, and analogues", "low",
            rule_id="amino_acid:legacy", structure_evidence="string_pattern:legacy",
        )

    # --- 糖类: 多羟基特征 ---
    if s_nodigits.count("C(O)") >= 3:
        return _hierarchy_record(
            "Carbohydrates and carbohydrate conjugates", "medium",
            rule_id="carbohydrate:legacy", structure_evidence="string_pattern:legacy",
        )

    # --- 萜类/甾体 ---
    if "CC(C)CCC" in s_nodigits or "CC(C)=C" in s:
        return _hierarchy_record(
            "Terpenoids", "low", rule_id="terpenoid:legacy",
            structure_evidence="string_pattern:legacy",
        )

    # --- 核苷类 ---
    if any(p in s for p in ["n1cnc", "N1C=NC", "n1c(=O)"]) or \
       any(p in s_nodigits for p in ["ncnc", "nc(=O)n"]):
        return _hierarchy_record(
            "Nucleosides, nucleotides, and analogues", "low",
            rule_id="nucleoside:legacy", structure_evidence="string_pattern:legacy",
        )

    # --- 生物碱 ---
    if any(p in s for p in ["[nH]", "n1cc", "c1ncc", "ncn1", "cnc"]) or \
       "[nH]" in s_nodigits:
        return _hierarchy_record(
            "Alkaloids and derivatives", "low", rule_id="alkaloid:legacy",
            structure_evidence="string_pattern:legacy",
        )

    # --- 苯环衍生物（通用兜底）---
    if "c1ccccc1" in s or "c1ccc" in s:
        return _hierarchy_record(
            "Benzenoids", "low", rule_id="benzenoid:legacy",
            structure_evidence="string_pattern:legacy",
        )

    # --- 无碳原子 → 无机 ---
    has_carbon = bool(re.search(r"(?<![A-Z])C(?![a-z])|c", s))
    if not has_carbon:
        return _hierarchy_record(
            "Inorganic compounds", "low", rule_id="inorganic:legacy",
            structure_evidence="string_pattern:legacy",
        )

    rec = _empty_hierarchy()
    rec["kingdom"] = "Organic compounds"
    rec["rule_id"] = "organic:no_specific_skeleton"
    return rec


def _classification_is_specific(rec: dict[str, Any] | None) -> bool:
    """类别是否来自特异骨架（结构或名称候选），用于决定与宽泛兜底的优先级。"""
    if not rec:
        return False
    if rec.get("category") in (None, "", UNKNOWN):
        return False
    return str(rec.get("rule_id", "")).startswith(_SPECIFIC_RULE_PREFIXES)


def _classify_compound(
    name: Any = None,
    smiles: Any = None,
    external_class: Any = None,
) -> tuple[dict[str, Any], str, bool]:
    """统一分类入口：可靠外部类别 > 结构特异骨架 > 名称候选 > 宽泛兜底 > Unknown。

    返回 ``(record, source, conflict)``，source ∈ external/name/smiles/unknown。
    ``conflict`` 表示外部类别与结构/名称推断不一致（保留外部结论并记录冲突），
    或在只有直接注释时结构与名称给出不同类别（保留结构结论并记录歧义）。
    """
    def _clean_text(value: Any) -> str:
        if value is None:
            return ""
        try:
            if pd.isna(value):
                return ""
        except (TypeError, ValueError):
            pass
        return str(value).strip()

    name_text = _clean_text(name)
    smiles_text = _clean_text(smiles)
    external_text = _clean_text(external_class)

    structure = _classify_by_smiles(smiles_text) if smiles_text else None
    name_rec = _parse_compound_name(name_text) if name_text else _empty_hierarchy()
    external_rec = None
    if external_text and external_text.casefold() not in {
            "unknown", "unclassified", "none", "nan", "na", "n/a"}:
        external_rec = _hierarchy_record_from_label(external_text)

    def _cat(rec: dict[str, Any] | None) -> str:
        return str(rec.get("category")) if rec and rec.get("category") else UNKNOWN

    if external_rec is not None:
        chosen, source = external_rec, "external"
    elif structure is not None and _classification_is_specific(structure):
        chosen, source = structure, "smiles"
    elif _classification_is_specific(name_rec):
        chosen, source = name_rec, "name"
    elif structure is not None and _cat(structure) != UNKNOWN:
        chosen, source = structure, "smiles"
    elif _cat(name_rec) != UNKNOWN:
        chosen, source = name_rec, "name"
    else:
        chosen, source = (structure or name_rec or _empty_hierarchy()), UNKNOWN

    conflict = False
    alternatives: list[str] = []
    primary_cat = _cat(chosen)
    if external_rec is not None:
        for other in (structure, name_rec):
            oc = _cat(other)
            if oc not in (UNKNOWN, "") and oc != primary_cat and oc not in alternatives:
                alternatives.append(oc)
        conflict = bool(alternatives)
    elif (
        structure is not None and _classification_is_specific(structure)
        and _classification_is_specific(name_rec)
        and _cat(name_rec) != primary_cat
    ):
        alternatives.append(_cat(name_rec))

    if alternatives:
        rec = dict(chosen)
        existing = [a for a in str(rec.get("alternative_categories", "")).split("|") if a]
        for alt in alternatives:
            if alt and alt not in existing and alt != rec.get("category"):
                existing.append(alt)
        rec["alternative_categories"] = "|".join(existing)
        rec["ambiguous"] = True
        chosen = rec

    if _cat(chosen) == UNKNOWN:
        source = UNKNOWN
    if structure is not None and structure.get("smiles_valid") is False:
        chosen = dict(chosen)
        chosen["input_smiles_valid"] = False
        chosen["input_structure_validation"] = structure.get("structure_evidence", "rdkit_parse_failed")
    return chosen, source, conflict


# ═══════════════════════════════════════════════════════════════════════════════
# 3. MS2LDA 集成（新增可选输入）
# ═══════════════════════════════════════════════════════════════════════════════
def _resolve_ms2lda_paths(ms2lda_dir, spectra_motif_scores_csv, mass2motifs_csv):
    """解析 MS2LDA 输入路径：显式文件参数优先，否则从 ms2lda_dir 查找。"""
    if ms2lda_dir:
        if os.path.isdir(ms2lda_dir):
            cand_scores = os.path.join(ms2lda_dir, "spectra_motif_scores.csv")
            cand_motifs = os.path.join(ms2lda_dir, "mass2motifs.csv")
            spectra_motif_scores_csv = spectra_motif_scores_csv or (
                cand_scores if os.path.isfile(cand_scores) else None
            )
            mass2motifs_csv = mass2motifs_csv or (
                cand_motifs if os.path.isfile(cand_motifs) else None
            )
        else:
            print(f"    ⚠️ ms2lda_dir 不存在: {ms2lda_dir}")
    return spectra_motif_scores_csv, mass2motifs_csv


def _load_ms2lda_data(spectra_motif_scores_csv, mass2motifs_csv):
    """
    加载 MS2LDA 输出：
      - spectra_motif_scores.csv: 宽表，首列 feature_id（或 spectrum_id），
        其余列为 motif（Motif_XXXX）的 overlap score；
      - mass2motifs.csv: motif 元数据（motif_id, total_load, top_fragments …）。
    返回 (node_motif_scores, motif_meta), node_motif_scores: dict[fid][motif_id] = score
    """
    node_motif_scores: dict[str, dict[str, float]] = {}
    motif_meta: dict[str, dict[str, Any]] = {}

    if spectra_motif_scores_csv and os.path.isfile(spectra_motif_scores_csv):
        df = read_table(spectra_motif_scores_csv)
        id_col = "feature_id" if "feature_id" in df.columns else (
            "spectrum_id" if "spectrum_id" in df.columns else df.columns[0]
        )
        motif_cols = [c for c in df.columns if c != id_col]
        for _, row in df.iterrows():
            fid = str(row[id_col])
            scores = {}
            for mc in motif_cols:
                v = row[mc]
                if pd.notna(v):
                    try:
                        scores[mc] = float(v)
                    except (TypeError, ValueError):
                        pass
            if scores:
                node_motif_scores[fid] = scores
        print(f"    MS2LDA spectra_motif_scores: {len(node_motif_scores)} 个节点, "
              f"{len(motif_cols)} 个 motif")
    else:
        print("    ⚠️ spectra_motif_scores.csv 未找到，跳过谱图-motif 分数")

    if mass2motifs_csv and os.path.isfile(mass2motifs_csv):
        df = pd.read_csv(mass2motifs_csv)
        id_col = "motif_id" if "motif_id" in df.columns else df.columns[0]
        for _, row in df.iterrows():
            mid = str(row[id_col])
            meta = {}
            for c in ["total_load", "n_top_spectra", "top_spectra",
                      "top_fragments", "top_frag_mz"]:
                if c in df.columns:
                    v = row[c]
                    if pd.notna(v):
                        meta[c] = str(v)[:500]
            motif_meta[mid] = meta
        print(f"    MS2LDA mass2motifs: {len(motif_meta)} 个 motif 元数据")
    else:
        print("    ⚠️ mass2motifs.csv 未找到，motif 元数据为空（仅保留分数）")

    return node_motif_scores, motif_meta


# ═══════════════════════════════════════════════════════════════════════════════
# 4. 主实现
# ═══════════════════════════════════════════════════════════════════════════════
def molecular_networking_molnetenhancer_impl(
    network_edges_csv: str,
    network_nodes_csv: str,
    annotation_csv: str | None,
    output_dir: str,
    annotation_col: str = "compound_name",
    id_mapping_csv: str | None = None,
    # ── V2 新增可选参数（仅尾部追加，缺省 None/默认值不改变原有行为）──
    ms2lda_dir: str | None = None,
    spectra_motif_scores_csv: str | None = None,
    mass2motifs_csv: str | None = None,
    top_motifs_per_node: int = 5,
    motif_overlap_threshold: float = 0.3,
) -> dict[str, Any]:
    """
    基于 MolNetEnhancer 思路对分子网络进行增强注释（V2，ClassyFire 层级对齐版）。

    核心操作（对齐官方设计，Ernst et al. Metabolites 2019, 9(7), 144）:
    1. 将谱库注释（compound_name + 可选 SMILES）映射到网络节点（支持 ID 桥接）
    2. 为每个直接注释节点推断 ClassyFire 对齐的五层层级化学分类
       （chemical_kingdom … chemical_direct_parent）
    3. 在每个分子家族内做 family-level 注释传播 + 计算各层级家族化学类别共识
       （family_classification.csv，对应官方 CF_*_score 语义）
    4. 可选：集成 MS2LDA Mass2Motif（overlap score），为节点附加 top motifs 数据
       字段并输出 motif_node_annotations.csv（官方饼图可视化的数据层近似）
    5. 导出增强网络 GraphML + 增强节点表 + 类别分布 + 摘要

    参考:
        Ernst et al. "MolNetEnhancer: Enhanced Molecular Networks by
        Integrating Metabolome Mining and Annotation." Metabolites, 2019.
        GNPS 官方文档: https://ccms-ucsd.github.io/GNPSDocumentation/molnetenhancer/

    Parameters（前 6 个与旧版完全一致，向后兼容）
    ----------
    network_edges_csv : str
        GNPS 或 FBMN 输出的边表 (network_edges.csv / fbmn_edges.csv)。
    network_nodes_csv : str
        GNPS 或 FBMN 输出的节点表 (network_nodes.csv / fbmn_nodes.csv)。
    annotation_csv : str or None
        谱库或结构鉴定结果。需要 feature_id/Feature/Feature_ID，以及名称
        （compound_name/match）或结构（smiles/ref_smiles/SMILES/CanonicalSMILES）。
        多候选按排名或同来源分数选优；若为 None，使用节点表已有的名称或结构。
    output_dir : str
        输出目录。
    annotation_col : str, default="compound_name"
        注释表中化合物名称所在列名。
    id_mapping_csv : str or None, default=None
        可选特征ID→化合物ID映射表，桥接网络节点ID（FT00073）与注释表ID
        （RAMClust C0044）。通常是 ramclust_clusters.csv（feature_id, cluster）；
        缺省时自动在 run 目录向上搜索该文件。

    Parameters（V2 尾部追加，可选）
    ----------
    ms2lda_dir : str or None, default=None
        MS2LDA 输出目录，包含 spectra_motif_scores.csv 与/或 mass2motifs.csv。
        提供后节点将附加 top motifs 属性并输出 motif_node_annotations.csv。
    spectra_motif_scores_csv : str or None, default=None
        显式指定谱图-motif 分数表（宽表：feature_id/spectrum_id 列 + motif 列）。
        优先于 ms2lda_dir 内的同名文件。
    mass2motifs_csv : str or None, default=None
        显式指定 Mass2Motif 元数据表（motif_id + 描述列）。优先于 ms2lda_dir。
    top_motifs_per_node : int, default=5
        每节点保留的 top motifs 数量（官方参数 "x most shared motifs"，
        快照中 MS2LDA TopX 默认 5）。
    motif_overlap_threshold : float, default=0.3
        overlap score 阈值，低于该值的 motif 视为不存在
        （快照中 MS2LDA 官方默认 overlap score threshold = 0.3）。

    Returns
    -------
    dict
        运行摘要（节点/边/家族数、注释与传播计数、MS2LDA 计数、输出文件列表）。

    Outputs
    -------
    {output_dir}/
    ├── enhanced_network.graphml          — 增强网络（节点含层级分类属性）
    ├── enhanced_nodes.csv                — 增强节点表（旧字段 + 新层级/motif 字段）
    ├── chemical_class_distribution.csv   — 化学类别各家族分布（含层级列）
    ├── family_classification.csv         — 各家族各层级化学类别共识 + 分数 (新增)
    ├── annotation_propagation_log.csv    — 注释传播记录（含层级列）
    ├── motif_node_annotations.csv        — 节点-Motif 归属表 (新增，仅当提供 MS2LDA)
    └── molnetenhancer_summary.txt        — 统计摘要
    """
    print("\n[MolNetEnhancer V2] 开始分子网络增强注释...")
    print(f"  边表: {network_edges_csv}")
    print(f"  节点表: {network_nodes_csv}")
    print(f"  注释表: {annotation_csv}")

    t_start = time.time()

    # ========== 输入验证 ==========
    for path, desc in [(network_edges_csv, "边表"), (network_nodes_csv, "节点表")]:
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{desc}未找到: {path}")
    if not os.path.isdir(output_dir):
        os.makedirs(output_dir, exist_ok=True)

    # ========== 1. 加载网络数据 ==========
    print("\n  [Step 1/6] 加载网络数据...")
    edges_df = read_table(network_edges_csv)
    nodes_df = normalize_annotations(read_table(network_nodes_csv))

    if "feature_id" not in nodes_df.columns:
        raise ValueError("节点表必须包含 feature_id 列")

    print(f"    边: {len(edges_df)}, 节点: {len(nodes_df)}")

    # 确定边表的 source/target 列
    src_col = "source" if "source" in edges_df.columns else "Source"
    tgt_col = "target" if "target" in edges_df.columns else "Target"

    # ========== 2. 加载 ID 映射并加载注释 ==========
    print("\n  [Step 2/6] 加载谱库注释...")
    annotation_map: dict[str, str] = {}    # feature_id → compound_name
    annotation_smiles: dict[str, str] = {}  # feature_id → SMILES (化学分类后备)
    network_node_ids = set(nodes_df["feature_id"].astype(str).values)

    # --- 2a. 自动尝试 id_mapping（保持旧版行为）---
    feature_to_compound: dict[str, str] = {}
    compound_to_features: dict[str, list[str]] = {}

    if not id_mapping_csv or not os.path.isfile(id_mapping_csv):
        ref_path = network_edges_csv or network_nodes_csv
        found = _find_file_in_run(os.path.dirname(ref_path), "ramclust_clusters.csv")
        if found:
            id_mapping_csv = found

    if id_mapping_csv and os.path.isfile(id_mapping_csv):
        mapping_df = normalize_annotations(read_table(id_mapping_csv))
        print(f"    ID 映射表: {id_mapping_csv} ({len(mapping_df)} 行)")
        if "feature_id" in mapping_df.columns:
            if "cluster" in mapping_df.columns:
                # RAMClust 格式: feature_id, cluster → compound_id = C + 4-digit
                for _, row in mapping_df.iterrows():
                    fid = str(row["feature_id"])
                    cluster_num = row["cluster"]
                    if pd.notna(cluster_num) and int(cluster_num) >= 0:
                        cid = f"C{int(cluster_num):04d}"
                        feature_to_compound[fid] = cid
                        compound_to_features.setdefault(cid, []).append(fid)
            elif "compound_id" in mapping_df.columns:
                for _, row in mapping_df.iterrows():
                    fid = str(row["feature_id"])
                    cid = str(row["compound_id"])
                    feature_to_compound[fid] = cid
                    compound_to_features.setdefault(cid, []).append(fid)
        if feature_to_compound:
            print(f"    构建 ID 映射: {len(feature_to_compound)} 个 feature → "
                  f"{len(compound_to_features)} 个 compound")
        else:
            print("    ⚠️ ID 映射表缺少 feature_id 和 cluster/compound_id 列")
    elif id_mapping_csv:
        print(f"    ⚠️ ID 映射表未找到: {id_mapping_csv}")

    # 可靠外部类别字段（例如已算好的 ClassyFire class）单独保留来源证据
    external_class_map: dict[str, str] = {}

    # --- 2b. 节点已有的名称或结构注释（含已有化学类别）---
    node_class_col = next(
        (c for c in ("chemical_class", "chemical_category", "classyfire_class")
         if c in nodes_df.columns), None
    )
    for _, row in nodes_df.iterrows():
        fid = str(row["feature_id"])
        for column, target in (("compound_name", annotation_map), ("smiles", annotation_smiles)):
            value = row.get(column)
            if pd.notna(value) and str(value).strip():
                target[fid] = str(value).strip()
        if node_class_col is not None:
            cls = row.get(node_class_col)
            if pd.notna(cls) and str(cls).strip():
                external_class_map[fid] = str(cls).strip()

    # --- 2c. 独立注释优先；先选候选，再按 feature/compound ID 桥接 ---
    count_direct = count_bridged = count_skipped = 0
    if annotation_csv:
        anno_df = read_table(annotation_csv)
        if annotation_col != "compound_name":
            if annotation_col not in anno_df:
                raise ValueError(f"Annotation table lacks requested column: {annotation_col}")
            anno_df = anno_df.copy()
            anno_df["compound_name"] = anno_df[annotation_col]
            # Explicit annotation_col takes precedence over automatic name aliases.
            anno_df = anno_df.drop(columns=[c for c in (annotation_col, "match", "name")
                                           if c in anno_df and c != "compound_name"])
        anno_df = best_annotations(anno_df)
        if "compound_name" not in anno_df and "smiles" not in anno_df:
            raise ValueError("Annotation table requires compound_name / match or smiles / ref_smiles / SMILES")
        available = [column for column in ("compound_name", "smiles") if column in anno_df]
        if not anno_df.empty and not anno_df[available].notna().any().any():
            raise ValueError("Annotation table has no usable compound name or SMILES; "
                             "formula alone cannot classify nodes")
        anno_class_col = next(
            (c for c in ("chemical_class", "chemical_category", "classyfire_class")
             if c in anno_df.columns), None
        )
        for _, row in anno_df.iterrows():
            raw_id = str(row["feature_id"])
            name, smiles = row.get("compound_name"), row.get("smiles")
            ext_class = row.get(anno_class_col) if anno_class_col else None
            has_name = pd.notna(name) and bool(str(name).strip())
            has_smiles = pd.notna(smiles) and bool(str(smiles).strip())
            has_ext = pd.notna(ext_class) and bool(str(ext_class).strip())
            if not has_name and not has_smiles:
                continue
            if raw_id in network_node_ids:
                targets = [raw_id]
                count_direct += 1
            else:
                targets = [fid for fid in compound_to_features.get(raw_id, []) if fid in network_node_ids]
                count_bridged += len(targets)
                count_skipped += int(not targets)
            for fid in targets:
                # Name, SMILES and external class must come from the same selected candidate.
                annotation_map.pop(fid, None)
                annotation_smiles.pop(fid, None)
                external_class_map.pop(fid, None)
                if has_name:
                    annotation_map[fid] = str(name).strip()
                if has_smiles:
                    annotation_smiles[fid] = str(smiles).strip()
                if has_ext:
                    external_class_map[fid] = str(ext_class).strip()
        print(f"    从注释表加载: {count_direct} 个直接匹配 + {count_bridged} 个 ID 桥接; "
              f"跳过 {count_skipped} 个无法匹配")
        if count_skipped and not count_direct and not count_bridged:
            raise ValueError("Annotation IDs do not match network nodes; provide id_mapping_csv to bridge IDs")

    annotated_ids = set(annotation_map) | set(annotation_smiles)
    total_annotated = len(annotated_ids & network_node_ids)
    print(f"    总计注释节点: {total_annotated}/{len(nodes_df)} "
          f"({100 * total_annotated / max(1, len(nodes_df)):.1f}%)")

    # ========== 3. 化学分类推断（五层层级）==========
    print("\n  [Step 3/6] 化学分类推断 (ClassyFire 层级对齐)...")
    # 每节点层级记录: fid → {category, confidence, kingdom, superclass, class,
    #                        subclass, direct_parent, rule_id, ...}
    node_hier: dict[str, dict[str, Any]] = {}
    # 分类来源: "external" / "name" / "smiles" / "propagated" / "unknown"
    node_source: dict[str, str] = {}
    # 外部类别与结构/名称推断冲突标记
    node_conflict: dict[str, bool] = {}

    n_external_classified = n_name_classified = n_smiles_classified = 0
    for fid in annotated_ids:
        # 统一入口：可靠外部类别 > 结构特异骨架 > 名称候选 > 宽泛兜底 > Unknown
        hier, source, conflict = _classify_compound(
            name=annotation_map.get(fid, ""),
            smiles=annotation_smiles.get(fid),
            external_class=external_class_map.get(fid),
        )
        node_hier[fid] = hier
        node_source[fid] = source
        node_conflict[fid] = conflict
        if source == "external":
            n_external_classified += 1
        elif source == "name":
            n_name_classified += 1
        elif source == "smiles":
            n_smiles_classified += 1

    n_classified = sum(
        1 for v in node_hier.values() if v["category"] != UNKNOWN
    )
    parts = []
    if n_external_classified:
        parts.append(f"{n_external_classified} 个按外部类别")
    if n_name_classified:
        parts.append(f"{n_name_classified} 个按名称")
    if n_smiles_classified:
        parts.append(f"{n_smiles_classified} 个按 SMILES")
    suffix = f" — {' + '.join(parts)}" if parts else ""
    print(f"    直接分类: {n_classified}/{len(node_hier)} "
          f"({100 * n_classified / max(1, len(node_hier)):.1f}%){suffix}")
    n_glycoside = sum(1 for v in node_hier.values() if v.get("is_glycoside"))
    n_ambiguous = sum(1 for v in node_hier.values() if v.get("ambiguous"))
    n_invalid_smiles = sum(1 for v in node_hier.values() if v.get("smiles_valid") is False)
    if n_glycoside or n_ambiguous or n_invalid_smiles:
        print(f"    糖苷修饰: {n_glycoside}; 类别歧义/冲突: {n_ambiguous}; "
              f"无效 SMILES: {n_invalid_smiles}")

    for lvl in CLASSYFIRE_LEVELS:
        n_lvl = sum(
            1 for v in node_hier.values() if v[lvl] != UNKNOWN
        )
        print(f"      层级 {lvl}: {n_lvl} 个节点已分类")

    # ========== 4. 网络注释传播 + 家族层级共识 ==========
    print("\n  [Step 4/6] 分子家族内注释传播与家族化学共识...")

    G = nx.Graph()
    for _, row in nodes_df.iterrows():
        G.add_node(str(row["feature_id"]))
    for _, row in edges_df.iterrows():
        s_, t_ = str(row[src_col]), str(row[tgt_col])
        if s_ in G and t_ in G:
            G.add_edge(s_, t_)

    components = list(nx.connected_components(G))
    print(f"    分子家族数: {len(components)}")

    propagation_log = []
    family_consensus_rows = []  # family_classification.csv 行

    # family → per-level consensus（供节点属性）
    family_level_consensus: dict[str, dict[str, tuple[str, float, int]]] = {}

    for comp_idx, comp in enumerate(components):
        family_id = f"MF_{comp_idx + 1:04d}"

        # 家族内已分类节点（按 category，仅直接注释）
        family_categories: dict[str, int] = {}
        for node in comp:
            cat = node_hier.get(node, {}).get("category", UNKNOWN)
            if cat != UNKNOWN:
                family_categories[cat] = family_categories.get(cat, 0) + 1

        # ---- 各层级家族共识（官方 CF_* / CF_*_score 语义）----
        # 官方定义（Ernst 2019 / GNPS 文档）：对家族内各层级，统计直接注释节点
        # 在某化学类别的占比，取最丰类别为该层级共识，分数 = 该类别节点数/家族
        # 大小（官方示例：6 节点家族 2.25/6 = 0.375 → flavonoids）。注意共识须
        # 基于传播前的直接注释计算，与官方"structural matches"口径一致。
        per_level: dict[str, Counter] = {lvl: Counter() for lvl in CLASSYFIRE_LEVELS}
        for node in comp:
            rec = node_hier.get(node)
            if rec is None:
                continue
            for lvl in CLASSYFIRE_LEVELS:
                val = rec[lvl]
                if val != UNKNOWN:
                    per_level[lvl][val] += 1

        lvl_consensus: dict[str, tuple[str, float, int]] = {}
        for lvl in CLASSYFIRE_LEVELS:
            lvl_count = per_level[lvl]
            if lvl_count:
                top_val, top_n = lvl_count.most_common(1)[0]
                score = round(top_n / max(1, len(comp)), 4)
                lvl_consensus[lvl] = (top_val, score, top_n)
                family_consensus_rows.append({
                    "molecular_family": family_id,
                    "taxonomy_level": lvl,
                    "consensus_class": top_val,
                    "consensus_score": score,
                    "n_classified_at_level": top_n,
                    "family_size": len(comp),
                })
            else:
                lvl_consensus[lvl] = (UNKNOWN, 0.0, 0)
        family_level_consensus[family_id] = lvl_consensus

        # ---- G4: 保持旧版传播 —— 家族最频类别传播到未分类节点 ----
        if family_categories:
            consensus_cat = max(family_categories, key=lambda c: family_categories[c])
            n_known = family_categories[consensus_cat]
            n_family = len(comp)

            for node in comp:
                rec = node_hier.get(node)
                if rec is None or rec["category"] == UNKNOWN:
                    node_hier[node] = _hierarchy_record(
                        consensus_cat, confidence="propagated"
                    )
                    node_source[node] = "propagated"
                    rec = node_hier[node]
                    propagation_log.append({
                        "family_id": family_id,
                        "feature_id": node,
                        "inferred_category": consensus_cat,
                        "based_on_known": n_known,
                        "family_size": n_family,
                        # 新增层级列（与节点 chemical_* 对应）
                        **{LEVEL_COLUMNS[lvl]: rec[lvl] for lvl in CLASSYFIRE_LEVELS},
                    })

    prop_df = pd.DataFrame(propagation_log)
    n_prop = len(prop_df)
    print(f"    传播注释: {n_prop} 个节点")

    final_classified = sum(
        1 for v in node_hier.values() if v["category"] != UNKNOWN
    )
    coverage = 100 * final_classified / max(1, len(G.nodes()))
    print(f"    最终分类覆盖率: {final_classified}/{len(G.nodes())} ({coverage:.1f}%)")

    # ========== 5. MS2LDA 集成（可选）==========
    print("\n  [Step 5/6] MS2LDA Mass2Motif 集成 (可选)...")
    node_motif_scores: dict[str, dict[str, float]] = {}
    motif_meta: dict[str, dict[str, Any]] = {}
    use_ms2lda = bool(ms2lda_dir or spectra_motif_scores_csv or mass2motifs_csv)
    if use_ms2lda:
        sm_csv, mm_csv = _resolve_ms2lda_paths(
            ms2lda_dir, spectra_motif_scores_csv, mass2motifs_csv
        )
        node_motif_scores, motif_meta = _load_ms2lda_data(sm_csv, mm_csv)
    else:
        print("    未提供 MS2LDA 输入，跳过 (ms2lda_dir / spectra_motif_scores_csv)")

    # 每节点 motif 数据: fid → {top motifs 列表, max score, count above threshold}
    node_motif_attr: dict[str, dict[str, Any]] = {}
    motif_rows = []  # motif_node_annotations.csv 行

    family_of: dict[str, str] = {}
    for comp_idx, comp in enumerate(components):
        for node in comp:
            family_of[node] = f"MF_{comp_idx + 1:04d}"

    if use_ms2lda and node_motif_scores:
        n_motif_annotated = 0
        n_motif_hits = 0
        for fid, scores in node_motif_scores.items():
            present = {
                mid: sc for mid, sc in scores.items()
                if sc >= motif_overlap_threshold
            }
            ranked = sorted(present.items(), key=lambda kv: kv[1], reverse=True)
            top = ranked[:top_motifs_per_node]
            attr: dict[str, Any] = {}
            if top:
                n_motif_annotated += 1
                n_motif_hits += len(top)
                attr["has_motif_annotation"] = True
                attr["motif_overlap_max"] = round(top[0][1], 4)
                attr["motif_n_above_threshold"] = len(present)
                attr["motifs_top"] = json.dumps(
                    [{"motif_id": mid, "overlap_score": round(sc, 4)}
                     for mid, sc in top],
                    ensure_ascii=False,
                )
                for rank_i, (mid, sc) in enumerate(top, start=1):
                    attr[f"motif_top{rank_i}_id"] = mid
                    attr[f"motif_top{rank_i}_score"] = round(sc, 4)
                # motif 节点-家族汇总行
                for rank_i, (mid, sc) in enumerate(top, start=1):
                    meta = motif_meta.get(mid, {})
                    if fid in network_node_ids:  # 仅保留网络内节点的 motif 归属
                        motif_rows.append({
                            "feature_id": fid,
                            "molecular_family": family_of.get(fid, UNKNOWN),
                            "motif_id": mid,
                            "overlap_score": round(sc, 4),
                            "rank_in_node": rank_i,
                            "motif_total_load": meta.get("total_load", ""),
                            "motif_top_fragments": meta.get("top_fragments", ""),
                        })
            node_motif_attr[fid] = attr
        print(f"    motif 注释节点: {n_motif_annotated}/{len(node_motif_scores)} "
              f"(top {top_motifs_per_node} 个 motif, 阈值 {motif_overlap_threshold}), "
              f"共 {n_motif_hits} 条 motif 命中")
    elif use_ms2lda:
        print("    ⚠️ 未加载到有效的 spectra_motif_scores 数据")

    # ========== 6. 导出增强结果 ==========
    print("\n  [Step 6/6] 导出增强结果...")

    # --- 增强节点表 ---
    enhanced_nodes = []
    for _, row in nodes_df.iterrows():
        fid = str(row["feature_id"])
        node_data = row.to_dict()
        rec = node_hier.get(fid, _empty_hierarchy())
        node_data["chemical_category"] = rec["category"]
        node_data["category_confidence"] = rec["confidence"]
        node_data["has_direct_annotation"] = (
            fid in annotated_ids and rec["confidence"] != "propagated"
        )
        # V2: ClassyFire 五层层级列
        for lvl in CLASSYFIRE_LEVELS:
            node_data[LEVEL_COLUMNS[lvl]] = rec[lvl]
        # V2: 分类来源（external / name / smiles / propagated / unknown）
        node_data["chemical_classification_source"] = node_source.get(fid, UNKNOWN)
        # T4: 规则/结构/置信/糖苷/歧义审计（外部类别冲突单独标记）
        node_data["classification_rule"] = rec.get("rule_id", "")
        node_data["classification_confidence"] = rec.get("confidence", "low")
        node_data["structure_evidence"] = rec.get("structure_evidence", "")
        node_data["is_glycoside"] = bool(rec.get("is_glycoside", False))
        node_data["classification_ambiguous"] = bool(rec.get("ambiguous", False))
        node_data["classification_alternatives"] = rec.get("alternative_categories", "")
        node_data["smiles_valid"] = rec.get("smiles_valid")
        node_data["smiles_canonical"] = rec.get("smiles_canonical", "")
        node_data["classification_external_conflict"] = bool(node_conflict.get(fid, False))
        # V2: 家族层级共识（官方 CF_*_score 对应）
        fam = family_of.get(fid)
        if fam and fam in family_level_consensus:
            for lvl in CLASSYFIRE_LEVELS:
                val, score, _n = family_level_consensus[fam][lvl]
                node_data[f"family_chemical_{lvl}"] = val
                node_data[f"family_{lvl}_consensus_score"] = score
        else:
            for lvl in CLASSYFIRE_LEVELS:
                node_data[f"family_chemical_{lvl}"] = UNKNOWN
                node_data[f"family_{lvl}_consensus_score"] = 0.0
        # V2: MS2LDA motif 属性（仅当提供 MS2LDA 输入时）
        if use_ms2lda:
            attr = node_motif_attr.get(fid, {})
            node_data["has_motif_annotation"] = attr.get("has_motif_annotation", False)
            node_data["motif_overlap_max"] = attr.get("motif_overlap_max", 0.0)
            node_data["motif_n_above_threshold"] = attr.get("motif_n_above_threshold", 0)
            for rank_i in range(1, top_motifs_per_node + 1):
                node_data[f"motif_top{rank_i}_id"] = attr.get(f"motif_top{rank_i}_id", "")
                node_data[f"motif_top{rank_i}_score"] = attr.get(
                    f"motif_top{rank_i}_score", 0.0
                )
            node_data["motifs_top"] = attr.get("motifs_top", "[]")
        enhanced_nodes.append(node_data)

    enh_nodes_df = pd.DataFrame(enhanced_nodes)
    nodes_out = os.path.join(output_dir, "enhanced_nodes.csv")
    enh_nodes_df.to_csv(nodes_out, index=False)
    print(f"    ✅ {nodes_out}")

    # --- 增强网络 GraphML（节点属性同步）---
    G_attrs = set(enh_nodes_df.columns) - set(nodes_df.columns)
    for idx, row in enh_nodes_df.iterrows():
        fid = str(row["feature_id"])
        if fid not in G:
            continue
        for col in G_attrs:
            v = row[col]
            if pd.isna(v):
                continue
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            G.nodes[fid][col] = v

    graphml_out = os.path.join(output_dir, "enhanced_network.graphml")
    nx.write_graphml(G, graphml_out)
    # Keep a real edge artifact for another enhancement consumer; GraphML alone
    # cannot satisfy the CSV edge contract advertised by the type graph.
    enhanced_edges = edges_df.rename(columns={src_col: "source", tgt_col: "target"}).copy()
    enhanced_edges = enhanced_edges[
        enhanced_edges["source"].astype(str).isin(network_node_ids)
        & enhanced_edges["target"].astype(str).isin(network_node_ids)
    ]
    enhanced_edges.to_csv(os.path.join(output_dir, "enhanced_edges.csv"), index=False)
    print(f"    ✅ {graphml_out}")

    # --- 化学类别分布（legacy 列保留 + 层级列）---
    cat_dist: dict[str, list[dict[str, Any]]] = {}
    for comp_idx, comp in enumerate(components):
        family_id = f"MF_{comp_idx + 1:04d}"
        family_cats: dict[str, int] = {}
        for node in comp:
            cat = node_hier.get(node, {}).get("category", UNKNOWN)
            family_cats[cat] = family_cats.get(cat, 0) + 1
        for cat, cnt in family_cats.items():
            rec = _hierarchy_record(cat)
            cat_dist.setdefault(cat, []).append({
                "molecular_family": family_id,
                "count_in_family": cnt,
                "family_size": len(comp),
                "fraction_in_family": round(cnt / len(comp), 3),
                **{LEVEL_COLUMNS[lvl]: rec[lvl] for lvl in CLASSYFIRE_LEVELS},
            })
    dist_rows = []
    for cat, entries in cat_dist.items():
        for e in entries:
            dist_rows.append({"chemical_category": cat, **e})
    dist_df = pd.DataFrame(dist_rows)
    if len(dist_df) > 0:
        dist_df = dist_df.sort_values(
            ["chemical_category", "fraction_in_family"], ascending=[True, False]
        )
    dist_out = os.path.join(output_dir, "chemical_class_distribution.csv")
    dist_df.to_csv(dist_out, index=False)
    print(f"    ✅ {dist_out} ({len(dist_df)} 行)")

    # --- 家族层级共识表（新增，官方 CF_*_score 对应）---
    fam_df = pd.DataFrame(family_consensus_rows)
    fam_out = os.path.join(output_dir, "family_classification.csv")
    fam_df.to_csv(fam_out, index=False)
    print(f"    ✅ {fam_out} ({len(fam_df)} 行)")

    # --- 传播日志（legacy 列保留 + 层级列）---
    if n_prop > 0:
        prop_out = os.path.join(output_dir, "annotation_propagation_log.csv")
        prop_df.to_csv(prop_out, index=False)
        print(f"    ✅ {prop_out}")

    # --- motif 节点-家族汇总（新增，仅当 MS2LDA 输入产生命中）---
    motif_out = None
    if motif_rows:
        m_df = pd.DataFrame(motif_rows)
        motif_out = os.path.join(output_dir, "motif_node_annotations.csv")
        m_df.to_csv(motif_out, index=False)
        print(f"    ✅ {motif_out} ({len(m_df)} 行)")
    elif use_ms2lda:
        print("    ℹ️ 无 motif 命中（阈值过高或谱图 ID 无重叠），不输出 motif 表")

    # --- 摘要 ---
    t_elapsed = time.time() - t_start
    cat_counts: dict[str, int] = {}
    for v in node_hier.values():
        cat_counts[v["category"]] = cat_counts.get(v["category"], 0) + 1
    top_cats = sorted(cat_counts.items(), key=lambda x: x[1], reverse=True)

    lvl_coverage = {}
    for lvl in CLASSYFIRE_LEVELS:
        n_lvl = sum(1 for v in node_hier.values() if v[lvl] != UNKNOWN)
        lvl_coverage[lvl] = n_lvl

    summary = [
        "=" * 60,
        "  MolNetEnhancer V2 分子网络增强注释 — 统计摘要",
        "  (ClassyFire 层级对齐 · 离线启发式近似)",
        "=" * 60,
        f"  节点数: {len(G.nodes())}",
        f"  边数: {len(G.edges())}",
        f"  分子家族数: {len(components)}",
        f"  直接注释节点: {total_annotated}",
        f"  传播注释节点: {n_prop}",
        f"  总分类覆盖率: {coverage:.1f}%",
        f"  直接分类来源: 外部类别 {n_external_classified}, 名称 {n_name_classified}, "
        f"结构 {n_smiles_classified}, 未分类 "
        f"{sum(1 for v in node_hier.values() if v['category'] == UNKNOWN)}",
        f"  糖苷修饰节点: {n_glycoside}; 类别歧义/外部冲突: {n_ambiguous}; "
        f"无效 SMILES: {n_invalid_smiles}",
        "",
        "  层级覆盖 (ClassyFire 对齐):",
    ]
    for lvl in CLASSYFIRE_LEVELS:
        summary.append(
            f"    {LEVEL_COLUMNS[lvl]}: {lvl_coverage[lvl]} 节点 "
            f"({100 * lvl_coverage[lvl] / max(1, len(G.nodes())):.1f}%)"
        )
    summary.append("")
    summary.append("  化学类别分布 (chemical_category):")
    for cat, cnt in top_cats:
        pct = 100 * cnt / max(1, len(G.nodes()))
        summary.append(f"    {cat}: {cnt} ({pct:.1f}%)")

    # 家族共识摘要（class 层 Top5 分数）
    if len(fam_df) > 0:
        fam_class = fam_df[fam_df["taxonomy_level"] == "class"]
        if len(fam_class) > 0:
            fam_class = fam_class.sort_values("consensus_score", ascending=False)
            summary.append("")
            summary.append("  家族化学共识 Top 5 (class 层级, 见 family_classification.csv):")
            for _, r in fam_class.head(5).iterrows():
                summary.append(
                    f"    {r['molecular_family']}: {r['consensus_class']} "
                    f"(score={r['consensus_score']}, {r['n_classified_at_level']}/"
                    f"{r['family_size']})"
                )

    # MS2LDA 摘要
    if use_ms2lda:
        n_motif_nodes = sum(
            1 for v in node_motif_attr.values() if v.get("has_motif_annotation")
        )
        summary.append("")
        summary.append("  MS2LDA Mass2Motif 集成:")
        summary.append(f"    有 motif 注释的节点: {n_motif_nodes}")
        summary.append(f"    谱图-motif 分数行: {len(node_motif_scores)}")
        summary.append(f"    motif 元数据条目: {len(motif_meta)}")
        summary.append(
            f"    参数: threshold={motif_overlap_threshold}, "
            f"top_per_node={top_motifs_per_node}"
        )
        # 家族共享 motif Top3
        if motif_rows:
            mdf = pd.DataFrame(motif_rows)
            fam_motif = (
                mdf.groupby(["molecular_family", "motif_id"])
                .size()
                .reset_index(name="n_nodes")
                .sort_values(["molecular_family", "n_nodes"], ascending=[True, False])
            )
            summary.append("    家族共享 motif Top 3 (family × motif):")
            for _, r in fam_motif.head(3).iterrows():
                summary.append(
                    f"      {r['molecular_family']} × {r['motif_id']}: "
                    f"{r['n_nodes']} 节点共享"
                )

    summary.extend([
        "",
        "  已知局限 (如实记录):",
        "    1. 化学分类为本地名称/RDKit 结构规则，是 ClassyFire Web 服务的离线近似；",
        "       结构特异骨架优先于名称兜底，层级字段按 ClassyFire taxonomy 命名对齐，",
        "       无法可靠推断的层级为 unknown；可靠外部类别字段保留 external 来源并记录冲突。",
        "    2. 未集成 in-silico 结构注释 (NAP / Dereplicator / SIRIUS)。",
        "    3. MS2LDA 仅输出节点 motif 数据字段 (motif_node_annotations.csv)，",
        "       未渲染官方饼图，也未插入 motif 共享边。",
        "",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "=" * 60,
    ])

    summary_out = os.path.join(output_dir, "molnetenhancer_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary))
    for line in summary:
        print(line)

    print("\n✅ [MolNetEnhancer V2] 分子网络增强注释完成!")
    print("   提示: 在 Cytoscape 中打开 enhanced_network.graphml，")
    print("   按 chemical_category 或 chemical_class 列着色查看类别分布。")

    # --- 生成图表（与旧版一致，颜色列保持 chemical_category）---
    generate_network_figures(
        method="molnetenhancer",
        output_dir=output_dir,
        G=G,
        nodes_df=enh_nodes_df,
        title_prefix="MolNetEnhancer",
        color_by="chemical_category",
    )

    result: dict[str, Any] = {
        "n_nodes": len(G.nodes()),
        "n_edges": len(G.edges()),
        "n_families": len(components),
        "n_direct_annotated": total_annotated,
        "n_direct_matched": count_direct,
        "n_bridged": count_bridged,
        "n_skipped": count_skipped,
        "n_propagated": n_prop,
        "classification_coverage_pct": round(coverage, 2),
        "n_external_classified": n_external_classified,
        "n_name_classified": n_name_classified,
        "n_smiles_classified": n_smiles_classified,
        "n_glycoside_classified": n_glycoside,
        "n_ambiguous_classified": n_ambiguous,
        "n_invalid_smiles": n_invalid_smiles,
        "n_motif_annotated_nodes": (
            sum(1 for v in node_motif_attr.values() if v.get("has_motif_annotation"))
            if use_ms2lda else 0
        ),
        "output_dir": output_dir,
        "output_files": [
            nodes_out, graphml_out, dist_out, fam_out, summary_out,
        ] + ([prop_out] if n_prop > 0 else []) + ([motif_out] if motif_out else []),
    }
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# 独立运行入口
# ═══════════════════════════════════════════════════════════════════════════════
