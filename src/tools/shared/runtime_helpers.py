# 共享 helper 模块：Rscript 定位、run 目录文件搜索、GNPS modified cosine 谱图工具、网络可视化。
import glob
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import matplotlib
import matplotlib.patches as mpatches
import networkx as nx
import numpy as np
import pandas as pd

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
def _find_rscript():
    """Find the Rscript binary on the system.

    Searches the configured/current Python environment and system PATH.
    Raises FileNotFoundError if no Rscript is found.
    """
    configured = os.environ.get("R_B_SCRIPT", "").strip()
    if configured:
        configured = os.path.expanduser(configured)
        if os.path.isfile(configured) and os.access(configured, os.X_OK):
            return configured
        raise FileNotFoundError(f"R_B_SCRIPT is not an executable file: {configured}")

    executable_prefix = str(Path(sys.executable).resolve().parent.parent)
    environment_prefixes = [
        os.environ.get("CONDA_PREFIX", ""),
        sys.prefix,
        executable_prefix,
    ]
    for prefix in environment_prefixes:
        if not prefix:
            continue
        p = os.path.join(prefix, "bin", "Rscript")
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p

    project_env = _PROJECT_ROOT.name
    for distribution in ("anaconda", "anaconda3", "miniconda3", "miniforge3"):
        p = Path.home() / distribution / "envs" / project_env / "bin" / "Rscript"
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)

    found = shutil.which("Rscript")
    if found:
        return found

    raise FileNotFoundError(
        "Rscript not found. Please install R and required packages: "
        "conda install -c conda-forge r-base r-clusterprofiler r-dose r-pathview r-ggplot2"
    )


# cached Rscript path (resolved once at first use)
_RSCRIPT_PATH = None


def _get_rscript():
    """Return cached Rscript path, resolving on first call."""
    global _RSCRIPT_PATH
    if _RSCRIPT_PATH is None:
        _RSCRIPT_PATH = _find_rscript()
    return _RSCRIPT_PATH


def _find_file_in_run(anchor_dir, filename, max_up=6, max_down=3):
    """从 anchor_dir 向上逐层搜索 filename（V3.7）。

    替代此前硬编码 dirname 层数反推 outputspace_root 的做法——目录嵌套一旦
    与假设不符（例如计划用了不同的 category 名），反推会算到 outputspace 之外
    （严重时算到账户数据根目录），随后 os.walk 遍历整棵树。

    本实现：
      - 从 anchor 逐层上溯，每层做有界深度（max_down）的 os.walk
      - 一旦搜到 run 根（basename 以 run_ 开头）就停止，绝不越出当前 run
    返回找到的完整路径；未找到返回 None。
    """
    if not anchor_dir:
        return None
    anchor = os.path.abspath(anchor_dir)
    d = anchor
    run_root = None
    for _ in range(max_up):
        if os.path.isdir(d) and os.path.basename(d).startswith("run_"):
            run_root = d
            break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent

    # Without an explicit run root, never walk sibling directories (for
    # example all of /tmp); this prevents stale artifacts from other runs.
    search_root = run_root or anchor
    if not os.path.isdir(search_root):
        return None
    prefix = search_root
    for root, dirs, files in os.walk(search_root):
        rel = root[len(prefix):]
        depth = len([p for p in rel.split(os.sep) if p])
        if depth >= max_down:
            dirs[:] = []  # 不再下探
        if filename in files:
            return os.path.join(root, filename)
    return None
# ===================== MS/MS 谱图解析与余弦相似度（GNPS modified cosine） =====================
# 自 step12_molecular_networking.py 迁出（M17），GNPS 经典分子网络 / FBMN 共用。
# 强度处理遵循 GNPS 官方 modified cosine：sqrt 变换 + 全谱 L2 归一化。

def _parse_mgf(mgf_path: str, min_intensity: float = 0.0) -> list[dict]:
    """
    解析 MGF 文件，返回谱图列表（GNPS modified cosine 强度预处理）。

    MGF 格式（与 xcms data_preprocessing 输出一致）：
        BEGIN IONS
        TITLE=feature_id
        PEPMASS=precursor_mz
        RTINSECONDS=retention_time_seconds
        CHARGE=1+
        mz1 intensity1
        mz2 intensity2
        ...
        END IONS

    强度处理（GNPS 官方 modified cosine，见 docs/networking.md）：
      1. min_intensity 过滤：原始峰强度低于该值的峰在 sqrt 前剔除
         （对应 GNPS "Minimum Fragment Ion Intensity"，默认 0 即不过滤）。
      2. sqrt 变换：intensity -> sqrt(intensity)。
      3. 全谱 L2 归一化：每张谱图 |v| = 1，使余弦 = 匹配峰点积
         （见 _compute_cosine_greedy，不再对匹配子集二次归一化）。

    Parameters
    ----------
    mgf_path : str
        MGF 文件路径。
    min_intensity : float, default=0.0
        最小碎片峰强度阈值，低于该值的原始峰在 sqrt 前剔除。

    Returns
    -------
    list of dict
        每个谱图包含: feature_id, precursor_mz, rt, charge, mz_array, intensity_array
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
                    "peaks": []  # list of (mz, intensity) tuples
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
                    # GNPS modified cosine：sqrt 强度变换 + 全谱 L2 归一化
                    int_array = np.sqrt(np.maximum(int_array, 0.0))
                    norm = np.linalg.norm(int_array)
                    if norm > 0:
                        int_array = int_array / norm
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
                        current["precursor_mz"] = float(line_strip.replace("PEPMASS=", "").strip().split()[0])
                    except (ValueError, IndexError):
                        pass
                elif line_strip.startswith("RTINSECONDS="):
                    try:
                        current["rt"] = float(line_strip.replace("RTINSECONDS=", "").strip())
                    except ValueError:
                        pass
                elif line_strip.startswith("CHARGE="):
                    current["charge"] = line_strip.replace("CHARGE=", "").strip()
                elif line_strip and not line_strip.startswith(("TITLE", "PEPMASS", "RTINSECONDS", "CHARGE")):
                    # 峰数据行: mz intensity
                    parts = line_strip.split()
                    if len(parts) >= 2:
                        try:
                            mz = float(parts[0])
                            intensity = float(parts[1])
                            if mz > 0 and intensity > 0:
                                if min_intensity > 0 and intensity < min_intensity:
                                    continue
                                current["peaks"].append((mz, intensity))
                        except ValueError:
                            continue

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


def _compute_cosine_greedy(
    mz1: np.ndarray,
    int1: np.ndarray,
    mz2: np.ndarray,
    int2: np.ndarray,
    fragment_tol: float,
    mz2_shift: float = 0.0,
) -> tuple[float, int]:
    """
    兼容包装：保留旧签名 ``mz2_shift``，内部委托给联合 greedy modified cosine。

    旧语义 ``mz2_shift`` 表示把 reference 峰平移后与 query 匹配，等价于
    ``precursor_shift = -mz2_shift``；``mz2_shift == 0`` 时退化为纯直接匹配。
    """
    precursor_shift = -float(mz2_shift) if mz2_shift else None
    return _greedy_match_candidates(
        mz1, int1, mz2, int2, fragment_tol, precursor_shift
    )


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


def _compute_all_vs_all_similarity(
    spectra: list[dict],
    fragment_tol: float,
    precursor_ppm: float,
    precursor_tol_da: float = 0.0,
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

    参数审计（与旧实现的关键语义差异）：
    - ``precursor_tol_da`` 是历史 PIMT 参数，仅为兼容旧调用保留在签名中，
      **不再用于限制谱对或网络边**；网络候选改由 ``max_precursor_shift`` 控制。
    - ``fragment_tol`` 才是谱图质量匹配容差（FIMT），与最大质量差是两个独立概念。

    Parameters
    ----------
    spectra : list of dict
        谱图列表（来自 _parse_mgf）。
    fragment_tol : float
        碎片离子匹配容差（FIMT，Da）。
    precursor_ppm : float
        前体离子容差（ppm），仅记录在边属性中做参考。
    precursor_tol_da : float, default=0.0
        历史 PIMT 参数；保留以兼容旧调用，不再参与候选/边过滤。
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
    # precursor_tol_da 仅为向后兼容保留：不在此处或调用方用作前体质量差过滤。
    del precursor_tol_da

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

            # 独立的最大前体质量差候选上限（不是 precursor_tol_da）。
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
                "cosine": round(cosine, 4),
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

    # 统计家族大小
    family_sizes = {}
    for _node, attrs in G.nodes(data=True):
        fam = attrs.get(color_by, "singleton")
        family_sizes[fam] = family_sizes.get(fam, 0) + 1
    sorted_fams = sorted(
        [f for f in family_sizes if f != "singleton"],
        key=lambda f: family_sizes[f], reverse=True,
    )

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

    # 按家族分组画节点
    for fam in sorted_fams:
        fam_nodes = [n for n, a in G.nodes(data=True) if a.get(color_by) == fam]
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
    singleton_nodes = [n for n, a in G.nodes(data=True) if a.get(color_by) == "singleton"]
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
            label=f"{fam} (n={family_sizes[fam]})",
        ))
    if singleton_nodes:
        legend_items.append(mpatches.Patch(
            color="#cccccc", alpha=0.5,
            label=f"singleton (n={len(singleton_nodes)})",
        ))
    if len(sorted_fams) > 10:
        legend_items.append(mpatches.Patch(
            color="none", label=f"... +{len(sorted_fams) - 10} more families",
        ))

    ax.legend(
        handles=legend_items, loc="upper left",
        fontsize=7, framealpha=0.8, ncol=1,
        title="Molecular Families", title_fontsize=8,
    )

    ax.set_title(
        f"{title}\n{n_nodes} nodes, {n_edges} edges, "
        f"{len(sorted_fams)} families, {len(singleton_nodes)} singletons",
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


# ---------- 分子家族大小分布 ----------

def _plot_family_size_distribution(
    G,
    output_path,
    title="Molecular Family Size Distribution",
    color_by="molecular_family",
    figsize=(10, 5),
):
    """绘制分子家族大小分布柱状图，singleton 在最右侧单独标注。"""
    families = {}
    for _node, attrs in G.nodes(data=True):
        fam = attrs.get(color_by, "singleton")
        families[fam] = families.get(fam, 0) + 1

    n_singletons = families.pop("singleton", 0)
    sorted_fams = sorted(families.items(), key=lambda x: x[1], reverse=True)
    if not sorted_fams and n_singletons == 0:
        print("    ⚠️ 无分子家族数据，跳过分布图")
        return

    fig, ax = plt.subplots(figsize=figsize)
    labels, sizes, colors = [], [], []
    for i, (fam, size) in enumerate(sorted_fams):
        labels.append(fam)
        sizes.append(size)
        colors.append(FAMILY_PALETTE[i % len(FAMILY_PALETTE)])

    if n_singletons > 0:
        labels.append("singleton")
        sizes.append(n_singletons)
        colors.append("#cccccc")

    # 超过 30 个家族则合并其余
    max_display = 30
    if len(sizes) > max_display:
        others = sum(sizes[max_display:])
        labels = labels[:max_display] + [f"others ({len(sizes) - max_display} families)"]
        sizes = sizes[:max_display] + [others]
        colors = colors[:max_display] + ["#999999"]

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


# ---------- 余弦相似度分布 ----------

def _plot_cosine_distribution(
    edges_df,
    output_path,
    title="Cosine Similarity Distribution",
    cosine_col="cosine",
    figsize=(8, 5),
):
    """
    绘制 MS² 谱图间余弦相似度分布直方图，标注 GNPS 默认阈值 (0.7) 和中位数。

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
    ax.axvline(x=0.7, color="#d62728", linestyle="--", linewidth=1.5,
               label="GNPS default threshold (0.7)")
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
    右侧：Cosine vs Pearson r 散点图，标注四个象限的边数
    """
    if len(edges_df) == 0 or "pearson_r" not in edges_df.columns:
        return
    pearson_vals = edges_df["pearson_r"].dropna().values
    nonzero = pearson_vals[pearson_vals != 0]
    if len(nonzero) == 0:
        print("    ⚠️ 无可计算 Pearson r 的有效边（需样本共用非零值 ≥ 3）")
        return

    fig, axes = plt.subplots(1, 2, figsize=figsize)

    # 左图：直方图
    ax1 = axes[0]
    ax1.hist(nonzero, bins=30, color="#9467bd", edgecolor="white",
             alpha=0.8, linewidth=0.5)
    ax1.axvline(x=0, color="#333333", linestyle="-", linewidth=1)
    ax1.axvline(x=0.5, color="#d62728", linestyle="--", linewidth=1, label="r = 0.5")
    med = np.median(nonzero)
    ax1.axvline(x=med, color="#ff7f0e", linestyle=":", linewidth=1.5,
                label=f"Median ({med:.3f})")
    ax1.set_xlabel("Pearson r", fontsize=11)
    ax1.set_ylabel("Frequency", fontsize=11)
    ax1.set_title(
        f"Pearson r Distribution\nn={len(nonzero):,} edges, mean={np.mean(nonzero):.3f}",
        fontsize=11, fontweight="bold",
    )
    ax1.legend(fontsize=8)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # 右图：散点图
    ax2 = axes[1]
    if "cosine" in edges_df.columns:
        mask = edges_df["pearson_r"] != 0
        cos = edges_df.loc[mask, "cosine"].values
        pr = edges_df.loc[mask, "pearson_r"].values
        ax2.scatter(cos, pr, c="#4c72b0", alpha=0.3, s=8, edgecolors="none")
        ax2.set_xlabel("Cosine Similarity", fontsize=11)
        ax2.set_ylabel("Pearson r", fontsize=11)
        ax2.set_title(
            f"Cosine vs Pearson r\nn={len(cos):,} edges",
            fontsize=11, fontweight="bold",
        )
        ax2.axhline(y=0.5, color="#d62728", linestyle="--", linewidth=1, alpha=0.5)
        ax2.axvline(x=0.7, color="#d62728", linestyle="--", linewidth=1, alpha=0.5)
        ax2.spines["top"].set_visible(False)
        ax2.spines["right"].set_visible(False)
        if len(cos) > 0:
            q1 = ((cos >= 0.7) & (pr >= 0.5)).sum()
            q2 = ((cos >= 0.7) & (pr < 0.5)).sum()
            ax2.text(0.95, 0.95,
                     f"cos≥0.7, r≥0.5: {q1}\ncos≥0.7, r<0.5: {q2}",
                     transform=ax2.transAxes, ha="right", va="top", fontsize=8,
                     bbox=dict(boxstyle="round,pad=0.3", facecolor="white", alpha=0.8))

    fig.suptitle(title, fontsize=13, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Pearson 相关性图: {output_path}")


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
    if "category_confidence" in nodes_df.columns:
        direct_counts = Counter(
            nodes_df[nodes_df["category_confidence"].isin(["medium", "high"])][category_col].dropna()
        )
        prop_counts = Counter(
            nodes_df[nodes_df["category_confidence"] == "propagated"][category_col].dropna()
        )
    else:
        direct_counts, prop_counts = Counter(), Counter()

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


# ---------- MS2LDA 专用：Mass2Motif 碎片图 ----------

# 常见中性丢失（Da），用于标注
COMMON_NEUTRAL_LOSSES = {
    "H₂O": 18.0106,
    "NH₃": 17.0265,
    "CO": 27.9949,
    "CO₂": 43.9898,
    "HCOOH": 46.0055,
    "CH₃COOH": 60.0211,
    "CH₃OH": 32.0262,
    "C₂H₄": 28.0313,
    "SO₃": 79.9568,
    "H₃PO₄": 97.9769,
    "Hexose": 162.0528,
    "Deoxyhexose": 146.0579,
    "Pentose": 132.0423,
    "GlcA": 176.0321,
    "Malonyl": 86.0004,
}


def _plot_mass2motif_top_fragments(
    motif_df,
    output_path,
    title="Top Mass2Motifs — Fragment & Neutral Loss Patterns",
    top_motifs=9,
    top_frags_per_motif=15,
    precursor_mz_values=None,
    figsize=(18, 16),
):
    """
    MS2LDA 专用：多子图展示 top Mass2Motif 的碎片模式（mirror plot 风格）。

    上半部分（红色 ↑）= 碎片离子 m/z，表示质谱碎裂产生的离子
    下半部分（绿色 ↓）= 中性丢失，即 precursor_mz - fragment_mz，
                         揭示从分子离去的化学基团

    这个设计与官方 MS2LDA PDF 报告一致：
    - 碎片峰 (red, pointing up)
    - 中性丢失 (green, pointing down)

    Parameters
    ----------
    precursor_mz_values : list of float or None
        所有输入谱图的前体离子 m/z 列表。用于计算中性丢失。
        如果为 None，使用碎片 m/z 的 3 倍作为近似前体质量。
    """
    if motif_df is None or len(motif_df) == 0:
        print("    ⚠️ 无 Mass2Motif 数据")
        return

    n_show = min(top_motifs, len(motif_df))
    if "top_fragments" not in motif_df.columns:
        print("    ⚠️ motif 表缺少 top_fragments 列")
        return

    # 确定参考前体质量（用于计算中性丢失）
    if precursor_mz_values and len(precursor_mz_values) > 0:
        ref_precursor = np.median(precursor_mz_values)
    else:
        ref_precursor = None  # 将从碎片最大 m/z 推断

    n_cols = 3
    n_rows = int(np.ceil(n_show / n_cols))
    fig, axes = plt.subplots(n_rows, n_cols, figsize=figsize)
    axes = axes.flatten() if n_rows * n_cols > 1 else [axes]

    for idx in range(n_show):
        ax = axes[idx]
        row = motif_df.iloc[idx]
        try:
            frags = json.loads(row["top_fragments"]) if isinstance(row["top_fragments"], str) else row["top_fragments"]
        except (json.JSONDecodeError, TypeError, KeyError):
            ax.set_visible(False)
            continue
        if not frags:
            ax.set_visible(False)
            continue

        frags = frags[:top_frags_per_motif]
        mz_vals = np.array([f["mz"] for f in frags])
        prob_vals = np.array([f["probability"] for f in frags])
        max_prob = prob_vals.max() if len(prob_vals) > 0 else 1.0

        # 确定该 motif 的前体质量参考值
        if ref_precursor is not None:
            p_mz = ref_precursor
        else:
            # 推测：碎片中最大 m/z 的 1.2 倍
            p_mz = mz_vals.max() * 1.2

        # 计算中性丢失
        neutral_losses = p_mz - mz_vals
        # 仅保留正的中性丢失（碎片 m/z 小于前体质量）
        valid_nl = neutral_losses > 0

        # ---- 上半部分：碎片离子（红色 ↑）----
        for mz_val, prob in zip(mz_vals, prob_vals):
            norm_prob = prob / max_prob
            ax.vlines(mz_val, 0, norm_prob, color="#c0392b",
                      linewidth=max(0.8, norm_prob * 4), alpha=max(0.5, norm_prob))

        # 标注 top 3 碎片 m/z
        sorted_frags = sorted(frags, key=lambda x: x["probability"], reverse=True)
        for frag in sorted_frags[:3]:
            ax.annotate(
                f"{frag['mz']:.2f}",
                xy=(frag["mz"], frag["probability"] / max_prob),
                xytext=(0, 6), textcoords="offset points",
                fontsize=5.5, ha="center", rotation=90, color="#c0392b",
            )

        # ---- 下半部分：中性丢失（绿色 ↓）----
        if valid_nl.any():
            nl_vals = neutral_losses[valid_nl]
            nl_probs = prob_vals[valid_nl]
            nl_max = nl_probs.max() if len(nl_probs) > 0 else 1.0

            for nl_val, prob in zip(nl_vals, nl_probs):
                norm_prob = prob / nl_max
                ax.vlines(nl_val, 0, -norm_prob, color="#27ae60",
                          linewidth=max(0.8, norm_prob * 4), alpha=max(0.5, norm_prob))

            # 标注已知中性丢失
            xlim = ax.get_xlim()
            nl_tolerance = (xlim[1] - xlim[0]) * 0.02
            for loss_name, loss_mass in COMMON_NEUTRAL_LOSSES.items():
                if xlim[0] <= loss_mass <= xlim[1]:
                    # 检查是否有实际中性丢失接近此值
                    nearby = np.abs(nl_vals - loss_mass) < nl_tolerance
                    if nearby.any():
                        ax.axvline(x=loss_mass, color="#27ae60", linestyle=":",
                                   linewidth=0.5, alpha=0.6)
                        ax.annotate(loss_name, xy=(loss_mass, -0.85),
                                    fontsize=5, ha="center", color="#27ae60",
                                    rotation=90)

        # 零线
        ax.axhline(y=0, color="#333333", linewidth=0.8)

        # 标注参考前体质量
        ax.annotate(f"precursor ~{p_mz:.1f} Da",
                    xy=(0.95, 0.95), xycoords="axes fraction",
                    ha="right", va="top", fontsize=5.5,
                    bbox=dict(boxstyle="round,pad=0.2", facecolor="#f5f5f5", alpha=0.7))

        motif_id = row.get("motif_id", f"Motif_{idx + 1}")
        load_val = row.get("total_load", 0)
        nspec = row.get("n_top_spectra", 0)
        ax.set_title(
            f"{motif_id}  load={load_val:.1f}, N={nspec}",
            fontsize=7, fontweight="bold",
        )
        ax.set_xlabel("m/z or Δm/z (Da)", fontsize=6)
        ax.set_ylabel("↑ frag  ↓ loss", fontsize=6)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.tick_params(labelsize=5.5)
        ax.set_ylim(-1.15, 1.15)

        # 图例（仅第一个子图）
        if idx == 0:
            from matplotlib.lines import Line2D
            legend_elements = [
                Line2D([0], [0], color="#c0392b", lw=2, label="Fragment ions"),
                Line2D([0], [0], color="#27ae60", lw=2, label="Neutral losses"),
            ]
            ax.legend(handles=legend_elements, fontsize=5.5, loc="upper left")

    for idx in range(n_show, len(axes)):
        axes[idx].set_visible(False)

    fig.suptitle(
        f"{title}\nTop {n_show} Mass2Motifs — Fragment Ions (red↑) & Neutral Losses (green↓)",
        fontsize=14, fontweight="bold", y=1.01,
    )
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Mass2Motif 碎片图 (mirror plot): {output_path}")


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

    sm_df = pd.read_csv(spectra_motif_scores_csv, index_col=0)
    if sm_df.empty:
        return

    motif_cols = [c for c in sm_df.columns if c.startswith("Motif_")]
    if not motif_cols:
        return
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

    if len(mass_diffs) < 5:
        print("    ⚠️ 不足 5 个有效前体质量差，跳过")
        return

    mass_diffs = np.array(mass_diffs)
    # 仅关注有意义的质量差范围 (0–600 Da)
    mass_diffs = mass_diffs[(mass_diffs >= 0.1) & (mass_diffs <= 600)]

    if len(mass_diffs) == 0:
        print("    ⚠️ 过滤后无有效前体质量差，跳过")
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


# ---------- FBMN 专用：样本组强度对比 ----------

def _plot_fbmn_group_intensity(
    G,
    output_path,
    title="FBMN — Group Intensity Comparison",
    top_families=8,
    figsize=(14, 8),
):
    """
    FBMN 专用：对 top 分子家族，展示每个家族在两组间的平均强度对比。

    使用分组柱状图（grouped bar chart），展示各家族在实验组和对照组的
    mean ± 范围，帮助识别在特定条件下共调控的代谢物家族。
    """
    # 提取组信息
    group_keys = set()
    for node, attrs in G.nodes(data=True):
        for k in attrs:
            if k.startswith("mean_"):
                group_keys.add(k.replace("mean_", ""))

    if len(group_keys) < 2:
        print("    ⚠️ 需要至少 2 个样本组才能生成组强度对比图")
        return

    group_keys = sorted(group_keys)

    # 按家族聚合
    family_groups = {}
    family_sizes = {}
    for node, attrs in G.nodes(data=True):
        fam = attrs.get("molecular_family", "singleton")
        if fam == "singleton":
            continue
        family_sizes[fam] = family_sizes.get(fam, 0) + 1
        if fam not in family_groups:
            family_groups[fam] = {g: [] for g in group_keys}
        for g in group_keys:
            val = attrs.get(f"mean_{g}", 0)
            if val is not None and val > 0:
                family_groups[fam][g].append(val)

    if not family_groups:
        print("    ⚠️ 无有效分子家族数据")
        return

    # 计算每个家族的组均值
    family_stats = {}
    for fam, group_data in family_groups.items():
        stats = {}
        for g, vals in group_data.items():
            if vals:
                stats[g] = {
                    "mean": np.mean(vals),
                    "std": np.std(vals) if len(vals) > 1 else 0,
                    "n": len(vals),
                }
            else:
                stats[g] = {"mean": 0, "std": 0, "n": 0}
        # 计算组间差值（用于排序）
        means = [stats[g]["mean"] for g in group_keys[:2]]
        fold_change = abs(means[0] - means[1]) if len(means) >= 2 else 0
        family_stats[fam] = {"stats": stats, "fold_change": fold_change}

    # 按组间差异降序取 top 家族
    sorted_fams = sorted(family_stats.items(),
                         key=lambda x: x[1]["fold_change"], reverse=True)
    show_fams = sorted_fams[:top_families]

    fig, ax = plt.subplots(figsize=figsize)
    n_fams = len(show_fams)
    n_groups = len(group_keys[:2])  # 比较前两组
    bar_width = 0.35
    x = np.arange(n_fams)

    for g_idx, g in enumerate(group_keys[:2]):
        means = [fs[1]["stats"][g]["mean"] for fs in show_fams]
        stds = [fs[1]["stats"][g]["std"] for fs in show_fams]
        offset = (g_idx - n_groups / 2 + 0.5) * bar_width
        color = "#4c72b0" if g_idx == 0 else "#c44e52"
        ax.bar(x + offset, means, bar_width, yerr=stds,
               color=color, alpha=0.85, edgecolor="white",
               linewidth=0.5, capsize=3, label=g,
               error_kw={"linewidth": 0.8})

    # 标注 log2FC
    for i, (fam, fs) in enumerate(show_fams):
        m0 = fs["stats"][group_keys[0]]["mean"]
        m1 = fs["stats"][group_keys[1]]["mean"]
        if m0 > 0 and m1 > 0:
            log2fc = np.log2((m1 + 1) / (m0 + 1))
            direction = "↑" if log2fc > 0 else "↓"
            max_h = max(m0, m1) + max(fs["stats"][group_keys[0]]["std"],
                                       fs["stats"][group_keys[1]]["std"])
            ax.text(i, max_h + max(means) * 0.02,
                    f"FC{direction}{2 ** abs(log2fc):.1f}",
                    ha="center", fontsize=7, fontweight="bold",
                    color="#c44e52" if log2fc > 0 else "#4c72b0")

    family_labels = [f"{fam}\n(n={family_sizes.get(fam, '?')})"
                     for fam, _ in show_fams]
    ax.set_xticks(x)
    ax.set_xticklabels(family_labels, fontsize=7)
    ax.set_ylabel("Mean Intensity", fontsize=11)
    ax.set_xlabel("Molecular Family", fontsize=11)
    ax.set_title(
        f"{title}\nTop {n_fams} families by group difference, "
        f"{len(family_groups)} total families",
        fontsize=12, fontweight="bold",
    )
    ax.legend(fontsize=9, loc="upper right")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ FBMN 组强度对比图: {output_path}")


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
    颜色表示关联的谱图数 (n_top_spectra)，帮助快速识别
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
                f"load={load:.1f}, N={nsp}",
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
    cbar.set_label("N associated spectra", fontsize=9)

    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ Mass2Motif 总览图: {output_path}")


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

    sm_df = pd.read_csv(spectra_motif_scores_csv, index_col=0)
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
    sm_sub = sm_df[valid_motif_cols]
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
    print(f"    ✅ Motif-谱图关联网络图: {output_path}")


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

    # 标注共识分数
    for i, fam in enumerate(sorted_fams):
        total = fam_sizes[fam]
        cats_in_fam = families_data[fam]
        if cats_in_fam:
            consensus_cat = max(cats_in_fam, key=cats_in_fam.get)
            consensus_n = cats_in_fam[consensus_cat]
            score = consensus_n / total  # CF_subclass_score 类比
            ax.text(i, total + max(fam_sizes.values()) * 0.02,
                    f"score={score:.2f}\n({consensus_cat})",
                    ha="center", fontsize=6, fontweight="bold",
                    color="#333333")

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

    n_direct = 0
    n_propagated = 0
    n_unknown = 0

    if "category_confidence" in nodes_df.columns:
        n_direct = (nodes_df["category_confidence"].isin(["medium", "high"])).sum()
        n_propagated = (nodes_df["category_confidence"] == "propagated").sum()
    elif "has_direct_annotation" in nodes_df.columns:
        n_direct = nodes_df["has_direct_annotation"].sum()
        n_propagated = ((~nodes_df["has_direct_annotation"]) &
                        (nodes_df["chemical_category"] != "unknown")).sum()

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
    cat_direct = Counter()
    cat_prop = Counter()

    for _, row in nodes_df.iterrows():
        cat = row.get("chemical_category", "unknown")
        if pd.isna(cat):
            cat = "unknown"

        if "category_confidence" in nodes_df.columns:
            conf = row["category_confidence"]
            if conf in ("medium", "high"):
                cat_direct[cat] += 1
            elif conf == "propagated":
                cat_prop[cat] += 1
        elif "has_direct_annotation" in nodes_df.columns:
            if row["has_direct_annotation"]:
                cat_direct[cat] += 1
            elif cat != "unknown":
                cat_prop[cat] += 1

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
    precursor_mz_values : list of float or None
        所有输入谱图的前体 m/z 列表（ms2lda 中性丢失计算需要）。
    """
    os.makedirs(output_dir, exist_ok=True)

    print(f"\n{'=' * 60}")
    print(f"  📊 生成 {title_prefix or method.upper()} 网络分析图表...")
    print(f"{'=' * 60}")

    # ════════════════════════════════════════════════════════
    # ---- 通用图（GNPS / FBMN / MolNetEnhancer 共用）----
    # ════════════════════════════════════════════════════════

    if G is not None and G.number_of_nodes() > 0:
        _plot_network_topology(
            G,
            output_path=os.path.join(output_dir, "network_topology.png"),
            title=f"{title_prefix} — Network Topology",
            color_by=color_by,
        )

        _plot_family_size_distribution(
            G,
            output_path=os.path.join(output_dir, "family_size_distribution.png"),
            title=f"{title_prefix} — Molecular Family Size Distribution",
            color_by=color_by,
        )

        if G.number_of_edges() > 0:
            _plot_degree_distribution(
                G,
                output_path=os.path.join(output_dir, "degree_distribution.png"),
                title=f"{title_prefix} — Node Degree Distribution",
            )
            # 前体质量差分布（GNPS / FBMN / MolNetEnhancer 共用）
            _plot_precursor_mass_difference(
                G,
                output_path=os.path.join(output_dir, "precursor_mass_diff.png"),
                title=f"{title_prefix} — Precursor Mass Differences",
            )

    if edges_df is not None and len(edges_df) > 0 and "cosine" in edges_df.columns:
        _plot_cosine_distribution(
            edges_df,
            output_path=os.path.join(output_dir, "cosine_distribution.png"),
            title=f"{title_prefix} — Cosine Similarity Distribution",
        )

    # ════════════════════════════════════════════════════════
    # ---- FBMN 专用图 ----
    # ════════════════════════════════════════════════════════

    if method == "fbmn":
        if edges_df is not None and "pearson_r" in edges_df.columns:
            _plot_pearson_r_distribution(
                edges_df,
                output_path=os.path.join(output_dir, "pearson_distribution.png"),
                title=f"{title_prefix} — Pearson Correlation (FBMN)",
            )
        # 样本组强度对比
        if G is not None and G.number_of_nodes() > 0:
            _plot_fbmn_group_intensity(
                G,
                output_path=os.path.join(output_dir, "fbmn_group_intensity.png"),
                title=f"{title_prefix} — Group Intensity Comparison",
            )

    # ════════════════════════════════════════════════════════
    # ---- MS2LDA 专用图 ----
    # ════════════════════════════════════════════════════════

    if method == "ms2lda":
        if motif_df is not None and len(motif_df) > 0:
            # Mass2Motif 总览柱状图
            _plot_mass2motif_overview(
                motif_df,
                output_path=os.path.join(output_dir, "mass2motif_overview.png"),
                title=f"{title_prefix} — Mass2Motif Load Overview",
            )
            # Motif 碎片 mirror plot（含中性丢失）
            _plot_mass2motif_top_fragments(
                motif_df,
                output_path=os.path.join(output_dir, "mass2motif_fragments.png"),
                title=f"{title_prefix} — Mass2Motif Fragment & Neutral Loss Patterns",
                precursor_mz_values=precursor_mz_values,
            )
        if spectra_motif_scores_csv:
            # 谱图-Motif 关联热图
            _plot_motif_spectrum_association_heatmap(
                spectra_motif_scores_csv,
                output_path=os.path.join(output_dir, "motif_spectrum_heatmap.png"),
                title=f"{title_prefix} — Spectrum–Motif Association",
            )
            # Motif-谱图关联网络图
            if motif_df is not None and len(motif_df) > 0:
                _plot_mass2motif_network(
                    motif_df,
                    spectra_motif_scores_csv,
                    output_path=os.path.join(output_dir, "mass2motif_network.png"),
                    title=f"{title_prefix} — Motif–Spectrum Network",
                )

    # ════════════════════════════════════════════════════════
    # ---- MolNetEnhancer 专用图 ----
    # ════════════════════════════════════════════════════════

    if method == "molnetenhancer":
        if nodes_df is not None and len(nodes_df) > 0:
            _plot_chemical_class_distribution(
                nodes_df,
                output_path=os.path.join(output_dir, "chemical_class_distribution.png"),
                title=f"{title_prefix} — Chemical Class Distribution",
            )
            # 分子家族化学一致性
            if "chemical_category" in nodes_df.columns and G is not None:
                _plot_family_chemical_consensus(
                    nodes_df,
                    G,
                    output_path=os.path.join(output_dir, "family_chemical_consensus.png"),
                    title=f"{title_prefix} — Family Chemical Consensus",
                )
            # 注释传播总结
            if "category_confidence" in nodes_df.columns or "has_direct_annotation" in nodes_df.columns:
                _plot_annotation_propagation_summary(
                    nodes_df,
                    output_path=os.path.join(output_dir, "annotation_propagation_summary.png"),
                    title=f"{title_prefix} — Annotation Propagation Summary",
                )

    print(f"\n✅ 所有图表已生成到: {output_dir}/")
    print(f"{'=' * 60}\n")


# ======================== 综合仪表板 ========================

def generate_network_dashboard(
    G,
    edges_df,
    nodes_df,
    output_path,
    method_label="GNPS",
    additional_info=None,
):
    """
    生成单张综合仪表板图 (2×2 面板)，适合论文组合图或快速预览。

    面板布局：
    ┌─────────────────┬──────────────────┐
    │  网络拓扑缩略图   │  余弦相似度分布    │
    ├─────────────────┼──────────────────┤
    │  家族大小分布    │  化学类别/网络统计  │
    └─────────────────┴──────────────────┘

    Parameters
    ----------
    G : nx.Graph — 网络图
    edges_df : pd.DataFrame — 边表
    nodes_df : pd.DataFrame or None — 节点表（可选化学类别信息）
    output_path : str — 输出 PNG 路径
    method_label : str — 方法标签
    additional_info : dict or None — 额外统计信息
    """
    info = additional_info or {}
    n_nodes = info.get("nodes", G.number_of_nodes())
    n_edges = info.get("edges", G.number_of_edges())
    n_families = info.get("families", "?")
    n_singletons = info.get("singletons", "?")

    fig, axes = plt.subplots(2, 2, figsize=(16, 12))

    # -- (0,0) 网络拓扑缩略图 --
    ax1 = axes[0, 0]
    if n_nodes > 0:
        pos = nx.spring_layout(G, k=1.5 / max(1, n_nodes ** 0.3), seed=42, iterations=30)
        families = {}
        for _, a in G.nodes(data=True):
            fam = a.get("molecular_family", "singleton")
            families[fam] = families.get(fam, 0) + 1
        sorted_fams = sorted(
            [f for f in families if f != "singleton"],
            key=lambda f: families[f], reverse=True,
        )
        nx.draw_networkx_edges(G, pos, ax=ax1, edge_color="#cccccc",
                               alpha=0.15, width=0.2)
        for fam in sorted_fams[:10]:
            fam_nodes = [n for n, a in G.nodes(data=True) if a.get("molecular_family") == fam]
            fam_color = _get_family_color(fam, sorted_fams)
            nx.draw_networkx_nodes(G, pos, ax=ax1, nodelist=fam_nodes,
                                   node_color=[fam_color] * len(fam_nodes),
                                   node_size=20, alpha=0.8, edgecolors="none")
        singletons = [n for n, a in G.nodes(data=True) if a.get("molecular_family") == "singleton"]
        if singletons:
            nx.draw_networkx_nodes(G, pos, ax=ax1, nodelist=singletons,
                                   node_color="#dddddd", node_size=8, alpha=0.3)
        ax1.set_title(
            f"Network Topology\n{n_nodes} nodes, {n_edges} edges, {n_families} families",
            fontsize=11, fontweight="bold",
        )
    ax1.axis("off")

    # -- (0,1) 余弦相似度直方图 --
    ax2 = axes[0, 1]
    if len(edges_df) > 0 and "cosine" in edges_df.columns:
        cosines = edges_df["cosine"].dropna().values
        ax2.hist(cosines, bins=40, color="#4c72b0", edgecolor="white", alpha=0.8)
        ax2.axvline(x=0.7, color="#d62728", linestyle="--", label="threshold=0.7")
        ax2.set_xlabel("Cosine Similarity")
        ax2.set_ylabel("Frequency")
        ax2.set_title(f"Cosine Similarity (n={len(cosines):,})", fontsize=11, fontweight="bold")
        ax2.legend(fontsize=8)
        ax2.spines["top"].set_visible(False)
        ax2.spines["right"].set_visible(False)

    # -- (1,0) 分子家族大小分布 --
    ax3 = axes[1, 0]
    families = {}
    for _, a in G.nodes(data=True):
        fam = a.get("molecular_family", "singleton")
        families[fam] = families.get(fam, 0) + 1
    n_sing = families.pop("singleton", 0)
    sorted_f = sorted(families.items(), key=lambda x: x[1], reverse=True)
    if sorted_f:
        show_n = min(20, len(sorted_f))
        f_labels = [f"MF_{i + 1}" for i in range(show_n)]
        f_sizes = [s for _, s in sorted_f[:show_n]]
        f_colors = [FAMILY_PALETTE[i % len(FAMILY_PALETTE)] for i in range(show_n)]
        ax3.bar(range(show_n), f_sizes, color=f_colors, edgecolor="white", linewidth=0.5)
        ax3.set_xticks(range(show_n))
        ax3.set_xticklabels(f_labels, rotation=45, ha="right", fontsize=6)
        if n_sing > 0:
            ax3.text(0.98, 0.95, f"Singletons: {n_sing}",
                     transform=ax3.transAxes, ha="right", va="top", fontsize=8,
                     bbox=dict(boxstyle="round", facecolor="white", alpha=0.8))
        ax3.set_ylabel("Node Count")
        ax3.set_title(f"Family Sizes (Top {show_n} of {len(sorted_f)})",
                      fontsize=11, fontweight="bold")
        ax3.spines["top"].set_visible(False)
        ax3.spines["right"].set_visible(False)

    # -- (1,1) 化学类别或网络统计 --
    ax4 = axes[1, 1]
    if nodes_df is not None and "chemical_category" in nodes_df.columns:
        cat_counts = Counter(nodes_df["chemical_category"].dropna())
        if cat_counts:
            labels = list(cat_counts.keys())
            sizes = list(cat_counts.values())
            colors_pie = [CHEM_CLASS_PALETTE.get(lbl, "#bdbdbd") for lbl in labels]
            ax4.pie(sizes, labels=[f"{lbl}\n({s})" for lbl, s in zip(labels, sizes)],
                    colors=colors_pie, startangle=90, textprops={"fontsize": 7})
            ax4.set_title("Chemical Class Composition", fontsize=11, fontweight="bold")
    else:
        stats_text = (
            f"Network Statistics:\n"
            f"{'─' * 30}\n"
            f"  Nodes: {n_nodes}\n"
            f"  Edges: {n_edges}\n"
            f"  Families: {n_families}\n"
            f"  Singletons: {n_singletons}\n"
            f"  Density: {nx.density(G):.6f}\n"
        )
        if n_edges > 0:
            degrees = [d for _, d in G.degree()]
            stats_text += (
                f"  Avg degree: {np.mean(degrees):.2f}\n"
                f"  Max degree: {np.max(degrees)}\n"
                f"  Avg clustering coeff: {nx.average_clustering(G):.4f}\n"
            )
        ax4.text(0.1, 0.9, stats_text, transform=ax4.transAxes,
                 fontsize=10, fontfamily="monospace", va="top",
                 bbox=dict(boxstyle="round,pad=0.5", facecolor="#f5f5f5", alpha=0.9))
        ax4.set_title("Network Summary", fontsize=11, fontweight="bold")
        ax4.axis("off")

    fig.suptitle(
        f"Molecular Network Analysis Dashboard — {method_label}",
        fontsize=15, fontweight="bold", y=1.01,
    )
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"    ✅ 综合仪表板: {output_path}")


# ═══════════════════════════════════════════════════════════════════════════════
# 输入文件匹配 — 大小写不敏感回退
# ═══════════════════════════════════════════════════════════════════════════════

def glob_ci(directory, pattern: str) -> list:
    """按 pattern 在 directory 下匹配文件；精确匹配为空时回退大小写不敏感匹配。

    动机（run_20260917_113745 实测）：规划模型给 MZmine 写了
    ``file_pattern="*.mzml"``（小写），而 msconvert 的产物扩展名是 ``.mzML``；
    Linux 上 ``glob`` 大小写敏感 → 匹配为空 → 工具抛
    "未找到匹配 *.mzml 的 .mzML 文件"，第 2 步失败、下游全部跳过。
    文件扩展名的大小写不是科学语义：同一次运行里 `.mzML` 与 `.mzml`
    指同一类文件，不该因此中断流程。

    行为：
      1. 先做精确匹配（保持既有行为，不改任何现有成功路径）；
      2. 精确匹配为空时，用 ``casefold()`` 做大小写不敏感匹配；
      3. 两者皆空则返回空列表，由调用方照常抛错（不掩盖真实缺文件）。
    """
    matched = sorted(glob.glob(os.path.join(directory, pattern)))
    if matched:
        return matched
    import fnmatch

    target = pattern.casefold()
    fallback: list = []
    try:
        entries = os.listdir(directory)
    except OSError:
        return []
    for name in entries:
        if fnmatch.fnmatch(name.casefold(), target):
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                fallback.append(path)
    return sorted(fallback)
